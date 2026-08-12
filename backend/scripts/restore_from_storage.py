from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path
import argparse
import asyncio
import re
import sys
from uuid import uuid4

BACKEND_ROOT = Path(__file__).resolve().parents[1]
if str(BACKEND_ROOT) not in sys.path:
    sys.path.insert(0, str(BACKEND_ROOT))

from sqlalchemy import or_, select

from app.core.security import hash_password
from app.db.base import import_models
from app.db.session import ensure_tables, session_scope
from app.models.document import Document, DocumentStatus
from app.models.kb_admin import KbAdmin
from app.models.knowledge_base import KnowledgeBase
from app.models.user import User, UserRole
from app.registries import discover_all
from app.schemas.document import ProcessRequest
from app.services.document_service import _guess_type, process_doc

SUPPORTED_SUFFIXES = {".pdf", ".docx", ".doc", ".xlsx", ".txt", ".md", ".csv", ".png", ".jpg", ".jpeg"}
UUID_PREFIX = re.compile(r"^[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12}-")
PROJECT_ROOT = Path(__file__).resolve().parents[2]
DEFAULT_SOURCES = [PROJECT_ROOT / "storage" / "files", PROJECT_ROOT / "backend" / "storage" / "files"]


@dataclass
class RestorePrincipals:
    admin_id: str
    kbadmin_id: str
    auditor_id: str
    normaluser_id: str
    kb_id: str


@dataclass
class RestoreOptions:
    sources: list[Path]
    execute: bool = False
    limit: int | None = None
    kb_name: str = "历史文件恢复"
    skip_processing: bool = False


@dataclass
class RestoreSummary:
    scanned: int = 0
    registered: int = 0
    skipped_existing: int = 0
    processed: int = 0
    failed: int = 0
    errors: list[str] = field(default_factory=list)
    kb_id: str = ""


def original_filename(name: str) -> str:
    return UUID_PREFIX.sub("", name)


def scan_files(sources: list[Path]) -> list[Path]:
    seen: set[Path] = set()
    files: list[Path] = []
    for source in sources:
        if not source.exists():
            continue
        for path in sorted(source.iterdir()):
            resolved = path.resolve()
            if path.is_file() and path.suffix.lower() in SUPPORTED_SUFFIXES and resolved not in seen:
                seen.add(resolved)
                files.append(path)
    return files


def prepare_runtime() -> None:
    discover_all()
    import_models()


async def _upsert_user(db, username: str, email: str, password: str, role: UserRole) -> User:
    result = await db.execute(select(User).where(or_(User.username == username, User.email == email)))
    user = result.scalar()
    if user is None:
        user = User(
            id=str(uuid4()),
            username=username,
            email=email,
            password_hash=hash_password(password),
            role=role,
        )
        db.add(user)
        await db.flush()
        return user
    user.username = username
    user.email = email
    user.password_hash = hash_password(password)
    user.role = role
    await db.flush()
    return user


async def ensure_restore_principals(kb_name: str = "历史文件恢复") -> RestorePrincipals:
    prepare_runtime()
    await ensure_tables()
    async with session_scope() as db:
        admin = await _upsert_user(db, "admin", "admin@myrag.com", "admin123", UserRole.SUPER_ADMIN)
        kbadmin = await _upsert_user(db, "kbadmin", "kbadmin@test.com", "test123", UserRole.ADMIN)
        auditor = await _upsert_user(db, "auditor", "auditor@test.com", "test123", UserRole.AUDITOR)
        normaluser = await _upsert_user(db, "normaluser", "normaluser@test.com", "test123", UserRole.USER)

        result = await db.execute(
            select(KnowledgeBase).where(KnowledgeBase.name == kb_name, KnowledgeBase.owner_id == str(admin.id))
        )
        kb = result.scalar()
        if kb is None:
            kb = KnowledgeBase(
                id=str(uuid4()),
                owner_id=str(admin.id),
                name=kb_name,
                description="从历史 storage/files 安全恢复的文件",
                scenarios=["knowledge_base", "general_qa"],
                document_count=0,
            )
            db.add(kb)
            await db.flush()

        link = await db.get(KbAdmin, (str(kbadmin.id), str(kb.id)))
        if link is None:
            db.add(KbAdmin(user_id=str(kbadmin.id), kb_id=str(kb.id)))
            await db.flush()

        return RestorePrincipals(
            admin_id=str(admin.id),
            kbadmin_id=str(kbadmin.id),
            auditor_id=str(auditor.id),
            normaluser_id=str(normaluser.id),
            kb_id=str(kb.id),
        )


async def restore_from_storage(options: RestoreOptions) -> RestoreSummary:
    prepare_runtime()
    files = scan_files(options.sources)
    if options.limit is not None:
        files = files[: options.limit]
    summary = RestoreSummary(scanned=len(files))
    if not options.execute:
        return summary

    principals = await ensure_restore_principals(options.kb_name)
    summary.kb_id = principals.kb_id
    created_ids: list[str] = []
    process_ids: list[str] = []

    async with session_scope() as db:
        existing_docs = {
            str(doc.storage_path): doc
            for doc in (await db.execute(select(Document))).scalars().all()
        }
        for path in files:
            storage_path = str(path.resolve())
            existing_doc = existing_docs.get(storage_path)
            if existing_doc is not None:
                summary.skipped_existing += 1
                if existing_doc.parse_status in (DocumentStatus.PENDING, DocumentStatus.FAILED):
                    process_ids.append(str(existing_doc.id))
                continue
            doc = Document(
                id=str(uuid4()),
                kb_id=principals.kb_id,
                owner_id=principals.admin_id,
                filename=original_filename(path.name),
                content_type=_guess_type(path.name),
                storage_path=storage_path,
                parse_status=DocumentStatus.PENDING,
            )
            db.add(doc)
            existing_docs[storage_path] = doc
            created_ids.append(str(doc.id))
            process_ids.append(str(doc.id))
            summary.registered += 1

        kb = await db.get(KnowledgeBase, principals.kb_id)
        if kb:
            kb.document_count = len(
                (await db.execute(select(Document).where(Document.kb_id == principals.kb_id))).scalars().all()
            )

    if not options.skip_processing:
        admin = None
        async with session_scope() as db:
            admin = await db.get(User, principals.admin_id)
            if admin:
                db.expunge(admin)
        for document_id in process_ids:
            try:
                doc = await process_doc(document_id, ProcessRequest(), admin)
                if doc.parse_status == DocumentStatus.FAILED:
                    summary.failed += 1
                    summary.errors.append(f"{document_id}: {doc.parse_error}")
                else:
                    summary.processed += 1
            except Exception as exc:
                summary.failed += 1
                summary.errors.append(f"{document_id}: {type(exc).__name__}: {exc}")

    return summary


def parse_args(argv: list[str] | None = None) -> RestoreOptions:
    parser = argparse.ArgumentParser(description="Restore users, knowledge base, and documents from storage/files.")
    parser.add_argument("--execute", action="store_true", help="Write database rows and process documents")
    parser.add_argument("--limit", type=int, default=None, help="Limit number of files to scan")
    parser.add_argument("--source", action="append", default=[], help="Additional source directory; can be repeated")
    parser.add_argument("--kb-name", default="历史文件恢复", help="Target knowledge base name")
    parser.add_argument("--skip-processing", action="store_true", help="Only register documents; do not parse/chunk/index")
    args = parser.parse_args(argv)
    sources = list(DEFAULT_SOURCES)
    sources.extend(Path(item) for item in args.source)
    return RestoreOptions(
        sources=sources,
        execute=args.execute,
        limit=args.limit,
        kb_name=args.kb_name,
        skip_processing=args.skip_processing,
    )


def print_summary(summary: RestoreSummary, execute: bool) -> None:
    mode = "EXECUTE" if execute else "DRY RUN"
    print(
        f"[{mode}] scanned={summary.scanned} registered={summary.registered} "
        f"skipped_existing={summary.skipped_existing} processed={summary.processed} "
        f"failed={summary.failed} kb_id={summary.kb_id}"
    )
    for error in summary.errors:
        print(f"ERROR {error}")


def main(argv: list[str] | None = None) -> int:
    options = parse_args(argv)
    summary = asyncio.run(restore_from_storage(options))
    print_summary(summary, options.execute)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
