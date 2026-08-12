from pathlib import Path
import asyncio

from app.db.session import session_scope
from app.models.kb_admin import KbAdmin
from app.models.knowledge_base import KnowledgeBase
from app.models.user import User, UserRole
from scripts.restore_from_storage import (
    RestoreOptions,
    ensure_restore_principals,
    original_filename,
    parse_args,
    prepare_runtime,
    restore_from_storage,
    scan_files,
)
from sqlalchemy import select


def _run(coro):
    return asyncio.run(coro)


def test_original_filename_strips_uuid_prefix():
    assert original_filename("20adec36-f6ef-4f24-b843-8df279c87b03-增氧片.docx") == "增氧片.docx"
    assert original_filename("普通文件.pdf") == "普通文件.pdf"


def test_scan_files_deduplicates_and_skips_missing_dirs(tmp_path):
    existing = tmp_path / "files"
    existing.mkdir()
    doc = existing / "a.docx"
    doc.write_bytes(b"x")
    ignored = existing / "a.tmp"
    ignored.write_bytes(b"x")

    result = scan_files([existing, existing, tmp_path / "missing"])

    assert result == [doc]


def test_prepare_runtime_discovers_document_parsers():
    from app.registries import parser_registry

    prepare_runtime()

    assert parser_registry.get("application/pdf") is not None
    assert parser_registry.get("application/vnd.openxmlformats-officedocument.wordprocessingml.document") is not None


def test_ensure_restore_principals_creates_users_kb_and_kb_admin():
    result = _run(ensure_restore_principals("历史文件恢复"))

    async def _load():
        async with session_scope() as db:
            users = {u.username: u for u in (await db.execute(select(User))).scalars().all()}
            kb = (await db.execute(select(KnowledgeBase).where(KnowledgeBase.name == "历史文件恢复"))).scalar_one()
            link = await db.get(KbAdmin, (users["kbadmin"].id, kb.id))
            return users, kb, link

    users, kb, link = _run(_load())
    assert users["admin"].role == UserRole.SUPER_ADMIN
    assert users["kbadmin"].role == UserRole.ADMIN
    assert users["auditor"].role == UserRole.AUDITOR
    assert users["normaluser"].role == UserRole.USER
    assert kb.owner_id == users["admin"].id
    assert link is not None
    assert result.kb_id == kb.id


def test_restore_dry_run_does_not_create_documents(tmp_path):
    from app.models.document import Document

    source = tmp_path / "files"
    source.mkdir()
    (source / "11111111-1111-1111-1111-111111111111-a.txt").write_text("hello", encoding="utf-8")

    summary = _run(restore_from_storage(RestoreOptions(sources=[source], execute=False, skip_processing=True)))

    async def _count_docs():
        async with session_scope() as db:
            return len((await db.execute(select(Document))).scalars().all())

    assert summary.scanned == 1
    assert summary.registered == 0
    assert _run(_count_docs()) == 0


def test_restore_execute_registers_document_once(tmp_path):
    from app.models.document import Document

    source = tmp_path / "files"
    source.mkdir()
    (source / "11111111-1111-1111-1111-111111111111-a.txt").write_text("hello", encoding="utf-8")

    first = _run(restore_from_storage(RestoreOptions(sources=[source], execute=True, skip_processing=True)))
    second = _run(restore_from_storage(RestoreOptions(sources=[source], execute=True, skip_processing=True)))

    async def _load_docs():
        async with session_scope() as db:
            docs = list((await db.execute(select(Document))).scalars().all())
            return len(docs), docs[0].filename, docs[0].storage_path

    count, filename, storage_path = _run(_load_docs())
    assert first.registered == 1
    assert second.skipped_existing == 1
    assert count == 1
    assert filename == "a.txt"
    assert storage_path.endswith("a.txt")


def test_restore_execute_processes_registered_documents(tmp_path, monkeypatch):
    from scripts import restore_from_storage as restore_script

    source = tmp_path / "files"
    source.mkdir()
    (source / "a.txt").write_text("hello", encoding="utf-8")
    processed = []

    async def fake_process_doc(document_id, payload, user):
        from app.models.document import DocumentStatus
        processed.append((document_id, user.username))
        class Doc:
            parse_status = DocumentStatus.PARSED
            parse_error = ""
        return Doc()

    monkeypatch.setattr(restore_script, "process_doc", fake_process_doc)

    summary = _run(restore_from_storage(RestoreOptions(sources=[source], execute=True, skip_processing=False)))

    assert summary.registered == 1
    assert summary.processed == 1
    assert len(processed) == 1
    assert processed[0][1] == "admin"


def test_restore_processes_existing_pending_documents(tmp_path, monkeypatch):
    from app.models.document import DocumentStatus
    from scripts import restore_from_storage as restore_script

    source = tmp_path / "files"
    source.mkdir()
    (source / "a.txt").write_text("hello", encoding="utf-8")
    _run(restore_from_storage(RestoreOptions(sources=[source], execute=True, skip_processing=True)))
    processed = []

    async def fake_process_doc(document_id, payload, user):
        processed.append(document_id)
        class Doc:
            parse_status = DocumentStatus.PARSED
            parse_error = ""
        return Doc()

    monkeypatch.setattr(restore_script, "process_doc", fake_process_doc)

    summary = _run(restore_from_storage(RestoreOptions(sources=[source], execute=True, skip_processing=False)))

    assert summary.skipped_existing == 1
    assert summary.processed == 1
    assert len(processed) == 1


def test_restore_counts_failed_process_results(tmp_path, monkeypatch):
    from app.models.document import DocumentStatus
    from scripts import restore_from_storage as restore_script

    source = tmp_path / "files"
    source.mkdir()
    (source / "a.txt").write_text("hello", encoding="utf-8")

    async def fake_process_doc(document_id, payload, user):
        class Doc:
            parse_status = DocumentStatus.FAILED
            parse_error = "bad file"
        return Doc()

    monkeypatch.setattr(restore_script, "process_doc", fake_process_doc)

    summary = _run(restore_from_storage(RestoreOptions(sources=[source], execute=True, skip_processing=False)))

    assert summary.processed == 0
    assert summary.failed == 1
    assert "bad file" in summary.errors[0]


def test_parse_args_defaults_to_dry_run():
    options = parse_args([])

    assert options.execute is False
    assert options.kb_name == "历史文件恢复"
    assert options.skip_processing is False
    assert options.sources
