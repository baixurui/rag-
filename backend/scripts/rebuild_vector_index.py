from __future__ import annotations

import argparse
import asyncio
from dataclasses import dataclass
from datetime import datetime
import json
from pathlib import Path
import sys
from time import monotonic

BACKEND_ROOT = Path(__file__).resolve().parents[1]
PROJECT_ROOT = BACKEND_ROOT.parent
if str(BACKEND_ROOT) not in sys.path:
    sys.path.insert(0, str(BACKEND_ROOT))

from sqlalchemy import select

from app.core.config import get_settings
from app.db.base import import_models
from app.db.session import session_scope
from app.models.document import Document, DocumentChunk, DocumentStatus
from app.models.document_job import DocumentJob, DocumentJobStatus
from app.registries import discover_all

_ACTIVE_STATUSES = {
    DocumentJobStatus.PENDING.value,
    DocumentJobStatus.RUNNING.value,
    DocumentJobStatus.RETRYING.value,
}
_RESETTABLE_STATUSES = {
    DocumentJobStatus.FAILED.value,
    DocumentJobStatus.CANCELLED.value,
}
_EXCLUDED_DOCUMENT_STATUSES = {
    DocumentStatus.DUPLICATE.value,
    DocumentStatus.MISSING.value,
    DocumentStatus.DELETING.value,
    DocumentStatus.DELETED.value,
}


@dataclass(frozen=True)
class RebuildDocument:
    document_id: str
    status: str
    index_version: int
    storage_exists: bool


@dataclass(frozen=True)
class RebuildJob:
    job_id: str
    status: str
    target_version: int

def compare_vector_state(
    expected: dict[str, tuple[str, int]],
    actual_payloads: list[dict],
) -> dict:
    actual = {
        str(payload.get("id")): payload
        for payload in actual_payloads
        if payload.get("id")
    }
    expected_ids = set(expected)
    actual_ids = set(actual)
    shared_ids = expected_ids & actual_ids
    inactive_ids = sorted(
        vector_id
        for vector_id, payload in actual.items()
        if payload.get("active") is not True
    )
    version_mismatch_ids = sorted(
        vector_id
        for vector_id in shared_ids
        if int(actual[vector_id].get("index_version", -1))
        != expected[vector_id][1]
    )
    document_mismatch_ids = sorted(
        vector_id
        for vector_id in shared_ids
        if str(actual[vector_id].get("document_id", ""))
        != expected[vector_id][0]
    )
    result = {
        "expected_points": len(expected_ids),
        "actual_points": len(actual_ids),
        "missing_ids": sorted(expected_ids - actual_ids),
        "unexpected_ids": sorted(actual_ids - expected_ids),
        "inactive_ids": inactive_ids,
        "version_mismatch_ids": version_mismatch_ids,
        "document_mismatch_ids": document_mismatch_ids,
    }
    result["ok"] = not any(
        result[key]
        for key in (
            "missing_ids",
            "unexpected_ids",
            "inactive_ids",
            "version_mismatch_ids",
            "document_mismatch_ids",
        )
    )
    return result


def build_rebuild_plan(
    documents: list[RebuildDocument],
    latest_jobs: dict[str, RebuildJob],
    reindex_ready: bool = False,
    document_ids: set[str] | None = None,
) -> dict:
    selected_documents = (
        [document for document in documents if document.document_id in document_ids]
        if document_ids
        else documents
    )
    actions: list[dict[str, str | int]] = []
    active_job_ids: list[str] = []
    summary = {
        "documents_scanned": len(selected_documents),
        "jobs_to_create": 0,
        "jobs_to_reset": 0,
        "active_jobs_kept": 0,
        "status_skipped": 0,
        "already_indexed": 0,
        "ready_reindexed": 0,
        "missing_storage": 0,
    }

    for document in sorted(selected_documents, key=lambda item: item.document_id):
        if document.status in _EXCLUDED_DOCUMENT_STATUSES:
            summary["status_skipped"] += 1
            continue
        should_reindex = (
            reindex_ready and document.status == DocumentStatus.READY.value
        )
        if document.index_version > 0 and not should_reindex:
            summary["already_indexed"] += 1
            continue
        if not document.storage_exists:
            summary["missing_storage"] += 1
            continue

        latest = latest_jobs.get(document.document_id)
        if latest is not None and latest.status in _ACTIVE_STATUSES:
            summary["active_jobs_kept"] += 1
            active_job_ids.append(latest.job_id)
            continue
        if (
            latest is not None
            and latest.status in _RESETTABLE_STATUSES
            and latest.target_version > document.index_version
        ):
            action = "reset"
            job_id = latest.job_id
            target_version = latest.target_version
            summary["jobs_to_reset"] += 1
        else:
            action = "create"
            job_id = ""
            target_version = max(
                document.index_version,
                latest.target_version if latest is not None else 0,
            ) + 1
            summary["jobs_to_create"] += 1

        summary["ready_reindexed"] += int(document.index_version > 0)

        actions.append(
            {
                "action": action,
                "document_id": document.document_id,
                "job_id": job_id,
                "target_version": target_version,
            }
        )

    return {
        "summary": summary,
        "actions": actions,
        "active_job_ids": sorted(active_job_ids),
    }


async def load_rebuild_state() -> tuple[
    list[RebuildDocument],
    dict[str, RebuildJob],
]:
    async with session_scope() as db:
        document_rows = list((await db.execute(select(Document))).scalars())
        job_rows = list((await db.execute(select(DocumentJob))).scalars())

    latest_jobs: dict[str, RebuildJob] = {}
    for job in job_rows:
        document_id = str(job.document_id)
        current = latest_jobs.get(document_id)
        if current is None or job.target_version > current.target_version:
            latest_jobs[document_id] = RebuildJob(
                job_id=str(job.id),
                status=job.status.value,
                target_version=job.target_version,
            )

    async def storage_exists(document: Document) -> bool:
        if not document.storage_path:
            return False
        return await asyncio.to_thread(Path(document.storage_path).is_file)

    existence = await asyncio.gather(
        *(storage_exists(document) for document in document_rows)
    )
    documents = [
        RebuildDocument(
            document_id=str(document.id),
            status=document.parse_status.value,
            index_version=document.index_version,
            storage_exists=exists,
        )
        for document, exists in zip(document_rows, existence, strict=True)
    ]
    return documents, latest_jobs


async def apply_rebuild_plan(plan: dict) -> list[str]:
    now = datetime.utcnow()
    settings = get_settings()
    job_ids: list[str] = list(plan.get("active_job_ids", []))
    async with session_scope() as db:
        for action in plan["actions"]:
            document = await db.get(Document, action["document_id"])
            if (
                document is None
                or int(action["target_version"]) <= document.index_version
            ):
                continue

            if action["action"] == "reset":
                job = await db.get(DocumentJob, action["job_id"])
                if job is None or job.status not in {
                    DocumentJobStatus.FAILED,
                    DocumentJobStatus.CANCELLED,
                }:
                    continue
                job.status = DocumentJobStatus.PENDING
                job.stage = "QUEUED"
                job.attempts = 0
                job.available_at = now
                job.lease_expires_at = None
                job.worker_id = ""
                job.error_code = ""
                job.error_message = ""
                job.started_at = None
                job.finished_at = None
            else:
                job = DocumentJob(
                    document_id=str(document.id),
                    target_version=action["target_version"],
                    max_attempts=settings.document_job_max_attempts,
                    available_at=now,
                )
                db.add(job)
                await db.flush()

            document.parse_status = DocumentStatus.PENDING
            document.parse_error = ""
            job_ids.append(str(job.id))
    return job_ids


async def wait_for_jobs(
    job_ids: list[str],
    timeout_seconds: float,
) -> dict:
    if not job_ids:
        return {"status_counts": {}, "failures": []}

    deadline = monotonic() + timeout_seconds
    previous_counts: dict[str, int] | None = None
    while True:
        async with session_scope() as db:
            jobs = list(
                (
                    await db.execute(
                        select(DocumentJob).where(DocumentJob.id.in_(job_ids))
                    )
                ).scalars()
            )

        counts: dict[str, int] = {}
        for job in jobs:
            counts[job.status.value] = counts.get(job.status.value, 0) + 1
        if counts != previous_counts:
            print(
                json.dumps(
                    {"rebuild_progress": counts},
                    ensure_ascii=False,
                ),
                flush=True,
            )
            previous_counts = counts

        if len(jobs) == len(job_ids) and not any(
            job.status.value in _ACTIVE_STATUSES for job in jobs
        ):
            return {
                "status_counts": counts,
                "failures": [
                    {
                        "job_id": str(job.id),
                        "document_id": str(job.document_id),
                        "error_code": job.error_code,
                        "error_message": job.error_message,
                    }
                    for job in jobs
                    if job.status == DocumentJobStatus.FAILED
                ],
            }
        if monotonic() >= deadline:
            raise TimeoutError(
                f"Vector rebuild did not finish within {timeout_seconds} seconds"
            )
        await asyncio.sleep(2)


async def audit_vector_index() -> dict:
    from qdrant_client import AsyncQdrantClient

    async with session_scope() as db:
        rows = list(
            (
                await db.execute(
                    select(
                        DocumentChunk.vector_id,
                        DocumentChunk.document_id,
                        DocumentChunk.index_version,
                        DocumentChunk.embedding,
                    )
                    .join(Document, Document.id == DocumentChunk.document_id)
                    .where(
                        Document.parse_status == DocumentStatus.READY,
                        DocumentChunk.index_version == Document.index_version,
                    )
                )
            ).all()
        )
    expected = {
        str(vector_id): (str(document_id), int(index_version))
        for vector_id, document_id, index_version, embedding in rows
        if embedding
    }

    settings = get_settings()
    client = AsyncQdrantClient(url=settings.qdrant_url)
    payloads: list[dict] = []
    offset = None
    try:
        while True:
            records, offset = await client.scroll(
                collection_name=settings.qdrant_collection,
                limit=256,
                offset=offset,
                with_payload=[
                    "id",
                    "document_id",
                    "index_version",
                    "active",
                ],
                with_vectors=False,
            )
            payloads.extend(dict(record.payload or {}) for record in records)
            if offset is None:
                break
    finally:
        await client.close()
    return compare_vector_state(expected, payloads)

async def execute_rebuild(plan: dict, timeout_seconds: float) -> dict:
    from app.services.document_job_service import (
        get_document_job_runner,
        start_document_job_runner,
        stop_document_job_runner,
    )
    from app.services.document_pipeline import (
        get_document_vector_store,
        start_document_pipeline_resources,
        stop_document_pipeline_resources,
    )

    discover_all()
    await start_document_pipeline_resources()
    try:
        vector_store = get_document_vector_store()
        await vector_store.ensure_ready()
        job_ids = await apply_rebuild_plan(plan)
        await start_document_job_runner()
        try:
            get_document_job_runner().notify(job_ids)
            outcome = await wait_for_jobs(job_ids, timeout_seconds)
        finally:
            await stop_document_job_runner()
        audit = await audit_vector_index()
    finally:
        await stop_document_pipeline_resources()
    return {"job_ids": job_ids, **outcome, "audit": audit}


async def run_rebuild(
    execute: bool,
    timeout_seconds: float,
    reindex_ready: bool = False,
    document_ids: list[str] | None = None,
) -> dict:
    import_models()
    documents, latest_jobs = await load_rebuild_state()
    selected_document_ids = set(document_ids or [])
    plan = build_rebuild_plan(
        documents,
        latest_jobs,
        reindex_ready=reindex_ready,
        document_ids=selected_document_ids or None,
    )
    report = {
        "mode": "execute" if execute else "dry-run",
        "vector_store_mode": get_settings().vector_store_mode,
        "qdrant_collection": get_settings().qdrant_collection,
        "reindex_ready": reindex_ready,
        "document_ids": sorted(selected_document_ids),
        "plan": plan,
    }
    if execute:
        report["result"] = await execute_rebuild(plan, timeout_seconds)
    return report


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Create resumable jobs for documents not yet indexed."
    )
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--dry-run", action="store_true", help="Preview only (default).")
    mode.add_argument("--execute", action="store_true", help="Create and run jobs.")
    parser.add_argument("--timeout", type=float, default=7200)
    parser.add_argument(
        "--reindex-ready",
        action="store_true",
        help="Create a higher index version for READY documents.",
    )
    parser.add_argument(
        "--document-id",
        dest="document_ids",
        action="append",
        help="Only rebuild this document ID; may be repeated.",
    )
    parser.add_argument(
        "--output",
        type=Path,
        default=PROJECT_ROOT / "backups" / "vector-rebuild.json",
    )
    return parser.parse_args(argv)


def main(argv: list[str] | None = None) -> int:
    args = parse_args(argv)
    report = asyncio.run(
        run_rebuild(
            args.execute,
            args.timeout,
            reindex_ready=args.reindex_ready,
            document_ids=args.document_ids,
        )
    )
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(
        json.dumps(report, ensure_ascii=False, indent=2),
        encoding="utf-8",
    )
    print(
        json.dumps(
            {
                "mode": report["mode"],
                **report["plan"]["summary"],
                **report.get("result", {}).get("status_counts", {}),
                "audit_ok": report.get("result", {}).get("audit", {}).get("ok"),
            },
            ensure_ascii=False,
        )
    )
    print(f"report={args.output}")
    failures = report.get("result", {}).get("failures", [])
    audit_ok = report.get("result", {}).get("audit", {}).get("ok", True)
    return 1 if failures or not audit_ok else 0


if __name__ == "__main__":
    raise SystemExit(main())
