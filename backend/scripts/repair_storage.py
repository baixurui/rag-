from __future__ import annotations

import argparse
import asyncio
from dataclasses import dataclass
from datetime import datetime
from hashlib import sha256
import json
from mimetypes import guess_type
from pathlib import Path
import sys
from uuid import NAMESPACE_URL, uuid5

BACKEND_ROOT = Path(__file__).resolve().parents[1]
PROJECT_ROOT = BACKEND_ROOT.parent
if str(BACKEND_ROOT) not in sys.path:
    sys.path.insert(0, str(BACKEND_ROOT))

from sqlalchemy import func, select

from app.db.session import session_scope
from app.models.chat import Citation
from app.models.document import Document, DocumentChunk, DocumentStatus
from app.models.kb_admin import KbAdmin
from app.models.knowledge_base import KnowledgeBase
from app.models.user import User

ARCHIVE_NAME = "待归档资料"


@dataclass(frozen=True)
class RepairDocument:
    document_id: str
    owner_id: str
    kb_id: str
    status: str
    storage_path: str
    storage_key: str
    content_hash: str
    parse_error: str
    created_at: datetime
    exists: bool
    sha256: str


@dataclass(frozen=True)
class RepairUser:
    user_id: str
    username: str


@dataclass(frozen=True)
class RepairKnowledgeBase:
    kb_id: str
    owner_id: str
    name: str


@dataclass(frozen=True)
class OrphanChunk:
    chunk_id: str
    document_id: str
    owner_id: str
    kb_id: str
    index_version: int
    created_at: datetime


@dataclass(frozen=True)
class OrphanCitation:
    document_id: str
    document_name: str


@dataclass(frozen=True)
class OrphanKbAdmin:
    kb_id: str
    user_id: str

def _archive_id(owner_id: str) -> str:
    return str(uuid5(NAMESPACE_URL, f"my-rag:archive:{owner_id}"))

def build_integrity_repair_plan(
    orphan_chunks: list[OrphanChunk],
    orphan_citations: list[OrphanCitation],
    orphan_kb_admins: list[OrphanKbAdmin],
    users: list[RepairUser],
    knowledge_bases: list[RepairKnowledgeBase],
    archive_by_owner: dict[str, str],
    existing_admin_pairs: set[tuple[str, str]] | None = None,
) -> dict:
    users_by_id = {user.user_id: user for user in users}
    user_ids_by_name: dict[str, list[str]] = {}
    for user in users:
        user_ids_by_name.setdefault(user.username, []).append(user.user_id)

    knowledge_bases_by_id = {
        knowledge_base.kb_id: knowledge_base
        for knowledge_base in knowledge_bases
    }
    knowledge_bases_by_owner_and_name: dict[tuple[str, str], list[str]] = {}
    for knowledge_base in knowledge_bases:
        key = (knowledge_base.owner_id, knowledge_base.name)
        knowledge_bases_by_owner_and_name.setdefault(key, []).append(
            knowledge_base.kb_id
        )

    archives: dict[str, dict] = {}

    def archive_for(owner_id: str) -> str:
        archive_id = archive_by_owner.get(owner_id, _archive_id(owner_id))
        if owner_id not in archives:
            archives[owner_id] = {
                "id": archive_id,
                "owner_id": owner_id,
                "name": ARCHIVE_NAME,
                "create": owner_id not in archive_by_owner,
            }
        return archive_id

    citations_by_document: dict[str, set[str]] = {}
    for citation in orphan_citations:
        filename = Path(citation.document_name).name
        if filename and filename not in {".", ".."}:
            citations_by_document.setdefault(citation.document_id, set()).add(
                filename
            )

    chunks_by_document: dict[str, list[OrphanChunk]] = {}
    for chunk in orphan_chunks:
        chunks_by_document.setdefault(chunk.document_id, []).append(chunk)

    recovered_documents: list[dict] = []
    chunk_reassignments: list[dict] = []
    unresolved_documents = {
        citation.document_id for citation in orphan_citations
    }
    for document_id in sorted(chunks_by_document):
        chunks = chunks_by_document[document_id]
        owner_ids = {chunk.owner_id for chunk in chunks}
        if len(owner_ids) != 1:
            unresolved_documents.add(document_id)
            continue
        owner_id = next(iter(owner_ids))
        if owner_id not in users_by_id:
            unresolved_documents.add(document_id)
            continue

        archive_id = archive_for(owner_id)
        filenames = sorted(citations_by_document.get(document_id, set()))
        filename = (
            filenames[0]
            if len(filenames) == 1
            else f"recovered-{document_id}.bin"
        )
        storage_path = f"backend/storage/recovered/{document_id}/{filename}"
        recovered_documents.append(
            {
                "id": document_id,
                "owner_id": owner_id,
                "kb_id": archive_id,
                "filename": filename,
                "content_type": guess_type(filename)[0]
                or "application/octet-stream",
                "storage_path": storage_path,
                "storage_key": storage_path,
                "parse_status": DocumentStatus.MISSING.value,
                "parse_error": f"Storage file missing: {storage_path}",
                "chunk_count": len(chunks),
                "index_version": max(chunk.index_version for chunk in chunks),
                "created_at": min(chunk.created_at for chunk in chunks).isoformat(),
            }
        )
        chunk_reassignments.append(
            {
                "document_id": document_id,
                "chunk_ids": sorted(chunk.chunk_id for chunk in chunks),
                "kb_id": archive_id,
            }
        )
        unresolved_documents.discard(document_id)

    occupied_admin_pairs = set(existing_admin_pairs or ())
    occupied_admin_pairs.update(
        (admin.kb_id, admin.user_id) for admin in orphan_kb_admins
    )
    kb_admin_remappings: list[dict] = []
    unresolved_admins: list[dict[str, str]] = []
    for admin in sorted(
        orphan_kb_admins,
        key=lambda item: (item.user_id, item.kb_id),
    ):
        if admin.user_id in users_by_id:
            target_user_id = admin.user_id
        else:
            matches = user_ids_by_name.get(admin.user_id, [])
            if len(matches) != 1:
                unresolved_admins.append(
                    {"kb_id": admin.kb_id, "user_id": admin.user_id}
                )
                continue
            target_user_id = matches[0]

        if admin.kb_id in knowledge_bases_by_id:
            target_kb_id = admin.kb_id
        else:
            matches = knowledge_bases_by_owner_and_name.get(
                (target_user_id, admin.kb_id),
                [],
            )
            if len(matches) > 1:
                unresolved_admins.append(
                    {"kb_id": admin.kb_id, "user_id": admin.user_id}
                )
                continue
            target_kb_id = (
                matches[0] if matches else archive_for(target_user_id)
            )

        source_pair = (admin.kb_id, admin.user_id)
        target_pair = (target_kb_id, target_user_id)
        if target_pair != source_pair and target_pair in occupied_admin_pairs:
            unresolved_admins.append(
                {"kb_id": admin.kb_id, "user_id": admin.user_id}
            )
            continue

        occupied_admin_pairs.add(target_pair)
        kb_admin_remappings.append(
            {
                "source_kb_id": admin.kb_id,
                "source_user_id": admin.user_id,
                "target_kb_id": target_kb_id,
                "target_user_id": target_user_id,
            }
        )

    return {
        "summary": {
            "recovered_documents": len(recovered_documents),
            "chunks_reassigned": sum(
                len(item["chunk_ids"]) for item in chunk_reassignments
            ),
            "kb_admins_remapped": len(kb_admin_remappings),
            "unresolved_orphan_documents": len(unresolved_documents),
            "unresolved_kb_admins": len(unresolved_admins),
        },
        "archive_knowledge_bases": list(archives.values()),
        "recovered_documents": recovered_documents,
        "chunk_reassignments": chunk_reassignments,
        "kb_admin_remappings": kb_admin_remappings,
        "unresolved_orphan_document_ids": sorted(unresolved_documents),
        "unresolved_kb_admins": unresolved_admins,
    }


def _storage_key(value: str) -> str:
    path = Path(value)
    if not path.is_absolute():
        return path.as_posix()
    try:
        return path.resolve().relative_to(PROJECT_ROOT.resolve()).as_posix()
    except ValueError:
        return path.as_posix()


def _set_if_changed(
    changes: dict[str, dict[str, str | int]],
    document_id: str,
    field: str,
    current: str | int,
    target: str | int,
) -> None:
    if current != target:
        changes.setdefault(document_id, {})[field] = target


def build_repair_plan(
    documents: list[RepairDocument],
    valid_kb_ids: set[str],
    archive_by_owner: dict[str, str],
    valid_owner_ids: set[str] | None = None,
) -> dict:
    changes: dict[str, dict[str, str | int]] = {}
    archives: list[dict] = []
    unresolved_orphans: list[str] = []

    orphan_owners = sorted(
        {
            document.owner_id
            for document in documents
            if document.kb_id not in valid_kb_ids
        }
    )
    archive_ids = dict(archive_by_owner)
    for owner_id in orphan_owners:
        if valid_owner_ids is not None and owner_id not in valid_owner_ids:
            unresolved_orphans.extend(
                document.document_id
                for document in documents
                if document.owner_id == owner_id and document.kb_id not in valid_kb_ids
            )
            continue
        archive_id = archive_ids.get(owner_id, _archive_id(owner_id))
        archive_ids[owner_id] = archive_id
        archives.append(
            {
                "id": archive_id,
                "owner_id": owner_id,
                "name": ARCHIVE_NAME,
                "create": owner_id not in archive_by_owner,
            }
        )

    for document in documents:
        if document.kb_id not in valid_kb_ids and document.owner_id in archive_ids:
            _set_if_changed(
                changes,
                document.document_id,
                "kb_id",
                document.kb_id,
                archive_ids[document.owner_id],
            )

        storage_key = _storage_key(document.storage_path)
        _set_if_changed(
            changes,
            document.document_id,
            "storage_key",
            document.storage_key,
            storage_key,
        )
        if document.exists:
            _set_if_changed(
                changes,
                document.document_id,
                "content_hash",
                document.content_hash,
                document.sha256,
            )
        else:
            error = f"Storage file missing: {document.storage_path}"
            _set_if_changed(
                changes,
                document.document_id,
                "parse_status",
                document.status,
                DocumentStatus.MISSING.value,
            )
            _set_if_changed(
                changes,
                document.document_id,
                "parse_error",
                document.parse_error,
                error,
            )

    by_hash: dict[str, list[RepairDocument]] = {}
    for document in documents:
        if document.exists and document.sha256:
            by_hash.setdefault(document.sha256, []).append(document)

    for duplicate_documents in by_hash.values():
        if len(duplicate_documents) < 2:
            continue
        canonical = min(
            duplicate_documents,
            key=lambda document: (
                document.status not in {DocumentStatus.READY.value, DocumentStatus.PARSED.value},
                document.kb_id not in valid_kb_ids,
                document.created_at,
                document.document_id,
            ),
        )
        for document in duplicate_documents:
            if document.document_id == canonical.document_id:
                continue
            error = f"Duplicate content of {canonical.document_id}"
            _set_if_changed(
                changes,
                document.document_id,
                "parse_status",
                document.status,
                DocumentStatus.DUPLICATE.value,
            )
            _set_if_changed(
                changes,
                document.document_id,
                "parse_error",
                document.parse_error,
                error,
            )

    action_counts: dict[str, int] = {}
    for document_changes in changes.values():
        for field in document_changes:
            action_counts[field] = action_counts.get(field, 0) + 1

    return {
        "summary": {
            "documents_changed": len(changes),
            "archive_knowledge_bases_created": sum(item["create"] for item in archives),
            "orphan_documents_reassigned": action_counts.get("kb_id", 0),
            "storage_keys_populated": action_counts.get("storage_key", 0),
            "content_hashes_populated": action_counts.get("content_hash", 0),
            "statuses_changed": action_counts.get("parse_status", 0),
            "errors_changed": action_counts.get("parse_error", 0),
            "unresolved_orphans": len(unresolved_orphans),
        },
        "archive_knowledge_bases": archives,
        "documents": {key: changes[key] for key in sorted(changes)},
        "unresolved_orphan_document_ids": sorted(unresolved_orphans),
    }


def _sha256_file(path: Path, block_size: int = 1024 * 1024) -> str:
    digest = sha256()
    with path.open("rb") as stream:
        while block := stream.read(block_size):
            digest.update(block)
    return digest.hexdigest()


def _inspect_files(rows: list[dict]) -> list[RepairDocument]:
    cache: dict[Path, tuple[bool, str]] = {}
    documents: list[RepairDocument] = []
    for row in rows:
        storage_path = Path(row["storage_path"])
        path = storage_path if storage_path.is_absolute() else PROJECT_ROOT / storage_path
        path = path.resolve()
        if path not in cache:
            cache[path] = (path.is_file(), _sha256_file(path) if path.is_file() else "")
        exists, digest = cache[path]
        documents.append(
            RepairDocument(
                document_id=row["document_id"],
                owner_id=row["owner_id"],
                kb_id=row["kb_id"],
                status=row["status"],
                storage_path=row["storage_path"],
                storage_key=row["storage_key"],
                content_hash=row["content_hash"],
                parse_error=row["parse_error"],
                created_at=row["created_at"],
                exists=exists,
                sha256=digest,
            )
        )
    return documents


async def load_repair_state() -> tuple[list[RepairDocument], set[str], dict[str, str], set[str]]:
    async with session_scope() as db:
        document_rows = list((await db.execute(select(Document))).scalars())
        knowledge_bases = list((await db.execute(select(KnowledgeBase))).scalars())
        owner_ids = {str(value) for value in (await db.execute(select(User.id))).scalars()}
        rows = [
            {
                "document_id": str(document.id),
                "owner_id": str(document.owner_id),
                "kb_id": str(document.kb_id),
                "status": document.parse_status.value,
                "storage_path": document.storage_path,
                "storage_key": document.storage_key,
                "content_hash": document.content_hash,
                "parse_error": document.parse_error,
                "created_at": document.created_at,
            }
            for document in document_rows
        ]
        valid_kb_ids = {str(knowledge_base.id) for knowledge_base in knowledge_bases}
        archive_by_owner = {
            str(knowledge_base.owner_id): str(knowledge_base.id)
            for knowledge_base in knowledge_bases
            if knowledge_base.name == ARCHIVE_NAME
        }
    documents = await asyncio.to_thread(_inspect_files, rows)
    return documents, valid_kb_ids, archive_by_owner, owner_ids

async def load_integrity_state() -> tuple[
    list[OrphanChunk],
    list[OrphanCitation],
    list[OrphanKbAdmin],
    list[RepairUser],
    list[RepairKnowledgeBase],
    dict[str, str],
    set[tuple[str, str]],
]:
    async with session_scope() as db:
        document_ids = {
            str(value)
            for value in (await db.execute(select(Document.id))).scalars()
        }
        chunk_rows = list(
            (await db.execute(select(DocumentChunk))).scalars()
        )
        citation_rows = list(
            (
                await db.execute(
                    select(Citation).where(Citation.document_id.is_not(None))
                )
            ).scalars()
        )
        user_rows = list((await db.execute(select(User))).scalars())
        knowledge_base_rows = list(
            (await db.execute(select(KnowledgeBase))).scalars()
        )
        kb_admin_rows = list((await db.execute(select(KbAdmin))).scalars())

    users = [
        RepairUser(user_id=str(user.id), username=user.username)
        for user in user_rows
    ]
    knowledge_bases = [
        RepairKnowledgeBase(
            kb_id=str(knowledge_base.id),
            owner_id=str(knowledge_base.owner_id),
            name=knowledge_base.name,
        )
        for knowledge_base in knowledge_base_rows
    ]
    valid_user_ids = {user.user_id for user in users}
    valid_kb_ids = {
        knowledge_base.kb_id for knowledge_base in knowledge_bases
    }
    orphan_chunks = [
        OrphanChunk(
            chunk_id=str(chunk.id),
            document_id=str(chunk.document_id),
            owner_id=str(chunk.owner_id),
            kb_id=str(chunk.kb_id),
            index_version=chunk.index_version,
            created_at=chunk.created_at,
        )
        for chunk in chunk_rows
        if str(chunk.document_id) not in document_ids
    ]
    orphan_citations = [
        OrphanCitation(
            document_id=str(citation.document_id),
            document_name=citation.document_name,
        )
        for citation in citation_rows
        if str(citation.document_id) not in document_ids
    ]
    orphan_admins = [
        OrphanKbAdmin(
            kb_id=str(admin.kb_id),
            user_id=str(admin.user_id),
        )
        for admin in kb_admin_rows
        if (
            str(admin.kb_id) not in valid_kb_ids
            or str(admin.user_id) not in valid_user_ids
        )
    ]
    archive_by_owner = {
        knowledge_base.owner_id: knowledge_base.kb_id
        for knowledge_base in knowledge_bases
        if knowledge_base.name == ARCHIVE_NAME
    }
    admin_pairs = {
        (str(admin.kb_id), str(admin.user_id))
        for admin in kb_admin_rows
    }
    return (
        orphan_chunks,
        orphan_citations,
        orphan_admins,
        users,
        knowledge_bases,
        archive_by_owner,
        admin_pairs,
    )


def summarize_integrity_state(
    orphan_chunks: list[OrphanChunk],
    orphan_citations: list[OrphanCitation],
    orphan_admins: list[OrphanKbAdmin],
) -> dict[str, int]:
    return {
        "orphan_chunks": len(orphan_chunks),
        "orphan_citations": len(orphan_citations),
        "orphan_kb_admins": len(orphan_admins),
    }


def summarize_state(documents: list[RepairDocument], valid_kb_ids: set[str]) -> dict:
    hashes: dict[str, int] = {}
    for document in documents:
        if document.exists and document.sha256:
            hashes[document.sha256] = hashes.get(document.sha256, 0) + 1
    return {
        "documents": len(documents),
        "orphan_documents": sum(document.kb_id not in valid_kb_ids for document in documents),
        "missing_files": sum(not document.exists for document in documents),
        "duplicate_hash_groups": sum(count > 1 for count in hashes.values()),
        "documents_with_content_hash": sum(bool(document.content_hash) for document in documents),
        "documents_with_storage_key": sum(bool(document.storage_key) for document in documents),
    }


async def apply_repair_plan(plan: dict) -> dict:
    async with session_scope() as db:
        existing_kb_ids = {
            str(value)
            for value in (await db.execute(select(KnowledgeBase.id))).scalars()
        }
        integrity = plan.get("integrity", {})
        archive_candidates = [
            *plan["archive_knowledge_bases"],
            *integrity.get("archive_knowledge_bases", []),
        ]
        created_kbs = 0
        for archive in archive_candidates:
            if archive["create"] and archive["id"] not in existing_kb_ids:
                db.add(
                    KnowledgeBase(
                        id=archive["id"],
                        owner_id=archive["owner_id"],
                        name=archive["name"],
                        description="自动收纳原知识库引用已丢失的历史资料；未删除原文件。",
                    )
                )
                existing_kb_ids.add(archive["id"])
                created_kbs += 1
        await db.flush()

        changed_documents = 0
        document_ids = list(plan["documents"])
        if document_ids:
            rows = list(
                (
                    await db.execute(
                        select(Document).where(Document.id.in_(document_ids))
                    )
                ).scalars()
            )
            for document in rows:
                document_changes = plan["documents"][str(document.id)]
                for field, value in document_changes.items():
                    if field == "parse_status":
                        value = DocumentStatus(value)
                    setattr(document, field, value)
                changed_documents += 1
            await db.flush()

        recovered_documents_created = 0
        existing_document_ids = {
            str(value)
            for value in (await db.execute(select(Document.id))).scalars()
        }
        for recovered in integrity.get("recovered_documents", []):
            if recovered["id"] in existing_document_ids:
                continue
            db.add(
                Document(
                    id=recovered["id"],
                    owner_id=recovered["owner_id"],
                    kb_id=recovered["kb_id"],
                    filename=recovered["filename"],
                    content_type=recovered["content_type"],
                    storage_path=recovered["storage_path"],
                    storage_key=recovered["storage_key"],
                    parse_status=DocumentStatus(recovered["parse_status"]),
                    parse_error=recovered["parse_error"],
                    chunk_count=recovered["chunk_count"],
                    index_version=recovered["index_version"],
                    created_at=datetime.fromisoformat(recovered["created_at"]),
                )
            )
            existing_document_ids.add(recovered["id"])
            recovered_documents_created += 1
        await db.flush()

        chunk_targets = {
            chunk_id: reassignment["kb_id"]
            for reassignment in integrity.get("chunk_reassignments", [])
            for chunk_id in reassignment["chunk_ids"]
        }
        chunks_reassigned = 0
        if chunk_targets:
            chunks = list(
                (
                    await db.execute(
                        select(DocumentChunk).where(
                            DocumentChunk.id.in_(chunk_targets)
                        )
                    )
                ).scalars()
            )
            for chunk in chunks:
                target_kb_id = chunk_targets[str(chunk.id)]
                if str(chunk.kb_id) != target_kb_id:
                    chunk.kb_id = target_kb_id
                    chunks_reassigned += 1
        await db.flush()

        kb_admins_remapped = 0
        for remapping in integrity.get("kb_admin_remappings", []):
            admin = (
                await db.execute(
                    select(KbAdmin).where(
                        KbAdmin.kb_id == remapping["source_kb_id"],
                        KbAdmin.user_id == remapping["source_user_id"],
                    )
                )
            ).scalar_one_or_none()
            if admin is None:
                continue
            admin.kb_id = remapping["target_kb_id"]
            admin.user_id = remapping["target_user_id"]
            kb_admins_remapped += 1
        await db.flush()

        counts = dict(
            (
                await db.execute(
                    select(Document.kb_id, func.count(Document.id))
                    .where(Document.parse_status != DocumentStatus.DELETED)
                    .group_by(Document.kb_id)
                )
            ).all()
        )
        knowledge_bases = list((await db.execute(select(KnowledgeBase))).scalars())
        kb_counts_updated = 0
        for knowledge_base in knowledge_bases:
            target = int(counts.get(knowledge_base.id, 0))
            if knowledge_base.document_count != target:
                knowledge_base.document_count = target
                kb_counts_updated += 1

    return {
        "knowledge_bases_created": created_kbs,
        "documents_changed": changed_documents,
        "recovered_documents_created": recovered_documents_created,
        "chunks_reassigned": chunks_reassigned,
        "kb_admins_remapped": kb_admins_remapped,
        "knowledge_base_counts_updated": kb_counts_updated,
    }


def _plan_loaded_integrity(state: tuple) -> dict:
    (
        orphan_chunks,
        orphan_citations,
        orphan_admins,
        users,
        knowledge_bases,
        archive_by_owner,
        admin_pairs,
    ) = state
    return build_integrity_repair_plan(
        orphan_chunks,
        orphan_citations,
        orphan_admins,
        users,
        knowledge_bases,
        archive_by_owner,
        admin_pairs,
    )


async def run_repair(execute: bool) -> dict:
    documents, kb_ids, archives, owner_ids = await load_repair_state()
    integrity_state = await load_integrity_state()
    plan = build_repair_plan(documents, kb_ids, archives, owner_ids)
    plan["integrity"] = _plan_loaded_integrity(integrity_state)
    plan["summary"].update(plan["integrity"]["summary"])

    before = summarize_state(documents, kb_ids)
    before.update(summarize_integrity_state(*integrity_state[:3]))
    report = {
        "mode": "execute" if execute else "dry-run",
        "before": before,
        "plan": plan,
    }
    if not execute:
        report["after"] = report["before"]
        return report

    report["applied"] = await apply_repair_plan(plan)
    after_documents, after_kb_ids, after_archives, after_owner_ids = (
        await load_repair_state()
    )
    after_integrity_state = await load_integrity_state()
    after = summarize_state(after_documents, after_kb_ids)
    after.update(summarize_integrity_state(*after_integrity_state[:3]))
    report["after"] = after

    remaining = build_repair_plan(
        after_documents,
        after_kb_ids,
        after_archives,
        after_owner_ids,
    )["summary"]
    remaining.update(_plan_loaded_integrity(after_integrity_state)["summary"])
    report["remaining_plan"] = remaining
    return report


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Repair RAG storage metadata without deleting documents or files."
    )
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--dry-run", action="store_true", help="Preview changes (default).")
    mode.add_argument("--execute", action="store_true", help="Apply the repair plan.")
    parser.add_argument(
        "--output",
        type=Path,
        default=PROJECT_ROOT / "backups" / "storage-repair.json",
    )
    return parser.parse_args(argv)


def main(argv: list[str] | None = None) -> int:
    args = parse_args(argv)
    report = asyncio.run(run_repair(args.execute))
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(
        json.dumps(report, ensure_ascii=False, indent=2),
        encoding="utf-8",
    )
    print(json.dumps({"mode": report["mode"], **report["plan"]["summary"]}, ensure_ascii=False))
    print(f"report={args.output}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
