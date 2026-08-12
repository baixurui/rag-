from __future__ import annotations

import argparse
import asyncio
from dataclasses import dataclass
from hashlib import sha256
import json
from pathlib import Path
import sys

BACKEND_ROOT = Path(__file__).resolve().parents[1]
PROJECT_ROOT = BACKEND_ROOT.parent
if str(BACKEND_ROOT) not in sys.path:
    sys.path.insert(0, str(BACKEND_ROOT))

from sqlalchemy import select

from app.db.session import session_scope
from app.models.document import Document
from app.models.knowledge_base import KnowledgeBase

DEFAULT_SOURCES = (
    PROJECT_ROOT / "storage" / "files",
    PROJECT_ROOT / "backend" / "storage" / "files",
)


@dataclass(frozen=True)
class DocumentRef:
    document_id: str
    kb_id: str
    filename: str
    storage_path: str


def sha256_file(path: Path, block_size: int = 1024 * 1024) -> str:
    digest = sha256()
    with path.open("rb") as stream:
        while block := stream.read(block_size):
            digest.update(block)
    return digest.hexdigest()


def _resolve_storage_path(value: str) -> Path:
    path = Path(value)
    return (path if path.is_absolute() else PROJECT_ROOT / path).resolve()


def _scan_files(sources: list[Path]) -> list[dict]:
    unique: dict[Path, dict] = {}
    for source in sources:
        if not source.exists():
            continue
        for path in source.rglob("*"):
            if not path.is_file():
                continue
            resolved = path.resolve()
            if resolved not in unique:
                unique[resolved] = {
                    "path": str(resolved),
                    "size": resolved.stat().st_size,
                    "sha256": sha256_file(resolved),
                }
    return [unique[path] for path in sorted(unique, key=str)]


def build_storage_audit(
    documents: list[DocumentRef],
    knowledge_base_ids: set[str],
    sources: list[Path],
) -> dict:
    files = _scan_files(sources)
    files_by_path = {item["path"]: item for item in files}
    referenced_paths: set[str] = set()
    document_items: list[dict] = []
    hash_to_documents: dict[str, list[str]] = {}

    for document in sorted(documents, key=lambda item: item.document_id):
        path = _resolve_storage_path(document.storage_path)
        path_value = str(path)
        referenced_paths.add(path_value)
        file_item = files_by_path.get(path_value)
        if file_item is None and path.is_file():
            file_item = {
                "path": path_value,
                "size": path.stat().st_size,
                "sha256": sha256_file(path),
            }
            files.append(file_item)
            files_by_path[path_value] = file_item

        if file_item is None:
            classification = "MISSING"
            digest = ""
            size = 0
        else:
            classification = (
                "ORPHAN_KB" if document.kb_id not in knowledge_base_ids else "VALID"
            )
            digest = file_item["sha256"]
            size = file_item["size"]
            hash_to_documents.setdefault(digest, []).append(document.document_id)

        document_items.append(
            {
                "document_id": document.document_id,
                "kb_id": document.kb_id,
                "filename": document.filename,
                "storage_path": document.storage_path,
                "resolved_path": path_value,
                "exists": file_item is not None,
                "size": size,
                "sha256": digest,
                "classification": classification,
            }
        )

    duplicate_groups = [
        {"sha256": digest, "document_ids": sorted(document_ids)}
        for digest, document_ids in sorted(hash_to_documents.items())
        if len(document_ids) > 1
    ]
    unreferenced_files = [
        item for item in sorted(files, key=lambda value: value["path"])
        if item["path"] not in referenced_paths
    ]

    return {
        "summary": {
            "documents": len(document_items),
            "files": len(files),
            "orphan_documents": sum(
                item["classification"] == "ORPHAN_KB" for item in document_items
            ),
            "missing_files": sum(
                item["classification"] == "MISSING" for item in document_items
            ),
            "duplicate_hash_groups": len(duplicate_groups),
            "unreferenced_files": len(unreferenced_files),
        },
        "sources": [str(path.resolve()) for path in sources],
        "documents": document_items,
        "duplicate_hash_groups": duplicate_groups,
        "unreferenced_files": unreferenced_files,
        "files": sorted(files, key=lambda value: value["path"]),
    }


async def load_database_refs() -> tuple[list[DocumentRef], set[str]]:
    async with session_scope() as db:
        document_rows = list((await db.execute(select(Document))).scalars().all())
        kb_ids = {
            str(value)
            for value in (await db.execute(select(KnowledgeBase.id))).scalars().all()
        }
        documents = [
            DocumentRef(
                document_id=str(row.id),
                kb_id=str(row.kb_id),
                filename=row.filename,
                storage_path=row.storage_path,
            )
            for row in document_rows
        ]
    return documents, kb_ids


async def run_audit(sources: list[Path]) -> dict:
    documents, kb_ids = await load_database_refs()
    return await asyncio.to_thread(build_storage_audit, documents, kb_ids, sources)


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Audit RAG database and storage consistency.")
    parser.add_argument("--source", action="append", default=[])
    parser.add_argument(
        "--output",
        type=Path,
        default=PROJECT_ROOT / "backups" / "storage-audit.json",
    )
    args = parser.parse_args(argv)
    args.sources = [Path(value) for value in args.source] or list(DEFAULT_SOURCES)
    return args


def main(argv: list[str] | None = None) -> int:
    args = parse_args(argv)
    report = asyncio.run(run_audit(args.sources))
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(
        json.dumps(report, ensure_ascii=False, indent=2),
        encoding="utf-8",
    )
    print(json.dumps(report["summary"], ensure_ascii=False))
    print(f"report={args.output}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
