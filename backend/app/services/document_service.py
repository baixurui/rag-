from __future__ import annotations

import asyncio
from dataclasses import dataclass
from datetime import datetime
from hashlib import sha256
from pathlib import Path
from uuid import uuid4

from fastapi import HTTPException, UploadFile, status
from sqlalchemy import select

from app.core.config import get_settings
from app.db.base import import_models
from app.db.session import session_scope
from app.models.document import Document, DocumentChunk, DocumentStatus
from app.models.document_job import DocumentJob, DocumentJobStatus
from app.models.kb_admin import KbAdmin
from app.models.knowledge_base import KnowledgeBase
from app.models.user import User, UserRole
from app.schemas.document import ProcessRequest
from app.services.knowledge_base_service import get_kb


@dataclass(frozen=True)
class CreatedDocument:
    document: Document
    job: DocumentJob


def _guess_type(filename: str) -> str:
    suffix = (filename or "").rsplit(".", 1)[-1].lower() if "." in (filename or "") else ""
    return {
        "pdf": "application/pdf",
        "docx": "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
        "doc": "application/msword",
        "xlsx": "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        "png": "image/png",
        "jpg": "image/jpeg",
        "jpeg": "image/jpeg",
        "txt": "text/plain",
        "md": "text/markdown",
        "csv": "text/csv",
    }.get(suffix, "application/octet-stream")



async def _save_upload(upload: UploadFile, path: Path) -> str:
    digest = sha256()
    stream = await asyncio.to_thread(path.open, "wb")
    try:
        while chunk := await upload.read(1024 * 1024):
            digest.update(chunk)
            await asyncio.to_thread(stream.write, chunk)
    finally:
        await asyncio.to_thread(stream.close)
    return digest.hexdigest()


async def _read_text(path: Path) -> str:
    try:
        return await asyncio.to_thread(path.read_text, encoding="utf-8")
    except UnicodeDecodeError:
        data = await asyncio.to_thread(path.read_bytes)
        return data.decode("utf-8", errors="ignore")



def _get_vector_store():
    from app.services.document_pipeline import get_document_vector_store

    return get_document_vector_store()


async def reset_doc_store() -> None:
    from app.db.session import ensure_tables, require_test_database_for_reset
    require_test_database_for_reset()
    await ensure_tables()
    from sqlalchemy import delete as sqla_delete

    async with session_scope() as db:
        await db.execute(sqla_delete(DocumentJob))
        await db.execute(sqla_delete(DocumentChunk))
        await db.execute(sqla_delete(Document))


async def list_docs(kb_id: str, user: User) -> list[Document]:
    await get_kb(kb_id, user)
    import_models()
    async with session_scope() as db:
        result = await db.execute(
            select(Document).where(
                Document.kb_id == kb_id,
                Document.parse_status.not_in((DocumentStatus.DELETING, DocumentStatus.DELETED)),
            )
        )
        items = list(result.scalars().all())
        for item in items:
            db.expunge(item)
        return items


async def create_docs(
    kb_id: str,
    files: list[UploadFile],
    user: User,
) -> list[CreatedDocument]:
    await get_kb(kb_id, user)
    import_models()
    settings = get_settings()
    storage_dir = Path(settings.file_storage_dir)
    await asyncio.to_thread(storage_dir.mkdir, parents=True, exist_ok=True)

    pending: list[tuple[Document, Path]] = []
    try:
        for upload in files:
            doc_id = str(uuid4())
            filename = Path(upload.filename or "未命名文件").name
            filepath = (storage_dir / f"{doc_id}-{filename}").resolve()
            content_hash = await _save_upload(upload, filepath)
            document = Document(
                id=doc_id,
                kb_id=kb_id,
                owner_id=str(user.id),
                filename=filename,
                content_type=upload.content_type or _guess_type(filename),
                storage_path=str(filepath),
                storage_key=str(filepath),
                content_hash=content_hash,
                parse_status=DocumentStatus.PENDING,
            )
            pending.append((document, filepath))

        async with session_scope() as db:
            kb = await db.get(KnowledgeBase, kb_id)
            if not kb:
                raise HTTPException(
                    status_code=status.HTTP_404_NOT_FOUND,
                    detail="知识库不存在",
                )

            created: list[CreatedDocument] = []
            for document, _filepath in pending:
                db.add(document)
                await db.flush()
                job = DocumentJob(
                    document_id=str(document.id),
                    target_version=1,
                    max_attempts=settings.document_job_max_attempts,
                )
                db.add(job)
                await db.flush()
                created.append(CreatedDocument(document=document, job=job))

            kb.document_count = (kb.document_count or 0) + len(created)
            for item in created:
                db.expunge(item.document)
                db.expunge(item.job)
    except Exception:
        for _document, filepath in pending:
            await asyncio.to_thread(filepath.unlink, missing_ok=True)
        raise

    from app.services.document_job_service import notify_document_jobs

    notify_document_jobs(item.job.id for item in created)
    return created


async def schedule_doc(document_id: str, user: User) -> CreatedDocument:
    import_models()
    active_statuses = {
        DocumentJobStatus.PENDING,
        DocumentJobStatus.RUNNING,
        DocumentJobStatus.RETRYING,
    }
    async with session_scope() as db:
        document = await _get_doc_for_user(db, document_id, user)
        latest = (
            await db.execute(
                select(DocumentJob)
                .where(DocumentJob.document_id == document_id)
                .order_by(DocumentJob.target_version.desc())
                .limit(1)
            )
        ).scalar_one_or_none()

        if latest is not None and latest.status in active_statuses:
            result = CreatedDocument(document=document, job=latest)
        elif (
            latest is not None
            and latest.target_version > document.index_version
            and latest.status
            in {DocumentJobStatus.FAILED, DocumentJobStatus.CANCELLED}
        ):
            latest.status = DocumentJobStatus.PENDING
            latest.stage = "QUEUED"
            latest.attempts = 0
            latest.available_at = datetime.utcnow()
            latest.lease_expires_at = None
            latest.worker_id = ""
            latest.error_code = ""
            latest.error_message = ""
            latest.started_at = None
            latest.finished_at = None
            document.parse_status = DocumentStatus.PENDING
            document.parse_error = ""
            result = CreatedDocument(document=document, job=latest)
        else:
            target_version = max(
                document.index_version,
                latest.target_version if latest is not None else 0,
            ) + 1
            job = DocumentJob(
                document_id=document_id,
                target_version=target_version,
                max_attempts=get_settings().document_job_max_attempts,
            )
            db.add(job)
            document.parse_status = DocumentStatus.PENDING
            document.parse_error = ""
            await db.flush()
            result = CreatedDocument(document=document, job=job)

        await db.flush()
        db.expunge(result.document)
        db.expunge(result.job)

    from app.services.document_job_service import notify_document_jobs

    notify_document_jobs([str(result.job.id)])
    return result


async def get_latest_job(document_id: str, user: User) -> DocumentJob:
    import_models()
    async with session_scope() as db:
        await _get_doc_for_user(
            db,
            document_id,
            user,
            include_kb_grants=True,
        )
        job = (
            await db.execute(
                select(DocumentJob)
                .where(DocumentJob.document_id == document_id)
                .order_by(DocumentJob.target_version.desc())
                .limit(1)
            )
        ).scalar_one_or_none()
        if job is None:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail="文档任务不存在",
            )
        db.expunge(job)
        return job


async def get_doc(document_id: str, user: User) -> Document:
    import_models()
    async with session_scope() as db:
        doc = await _get_doc_for_user(
            db,
            document_id,
            user,
            include_kb_grants=True,
        )
        db.expunge(doc)
        return doc


async def delete_doc(document_id: str, user: User) -> None:
    import_models()
    active_jobs = {
        DocumentJobStatus.PENDING,
        DocumentJobStatus.RUNNING,
        DocumentJobStatus.RETRYING,
    }
    async with session_scope() as db:
        doc = await _get_doc_for_user(db, document_id, user)
        first_attempt = doc.parse_status != DocumentStatus.DELETING
        doc.parse_status = DocumentStatus.DELETING
        jobs = list(
            (
                await db.execute(
                    select(DocumentJob).where(
                        DocumentJob.document_id == document_id,
                        DocumentJob.status.in_(active_jobs),
                    )
                )
            ).scalars()
        )
        for job in jobs:
            job.status = DocumentJobStatus.CANCELLED
            job.stage = "CANCELLED"
            job.finished_at = datetime.utcnow()
        if first_attempt:
            kb = await db.get(KnowledgeBase, doc.kb_id)
            if kb:
                kb.document_count = max((kb.document_count or 0) - 1, 0)

    await _get_vector_store().remove_document(document_id)

    async with session_scope() as db:
        doc = await db.get(Document, document_id)
        if doc is not None:
            doc.parse_status = DocumentStatus.DELETED
            doc.parse_error = ""


async def get_preview_text(document_id: str, user: User) -> str:
    doc = await get_doc(document_id, user)
    for path_value in (doc.parsed_text_path, doc.storage_path):
        if path_value:
            p = Path(path_value)
            if p.exists():
                return await _read_text(p)
    return ""


async def get_chunks_for_doc(document_id: str, user: User) -> list[DocumentChunk]:
    await get_doc(document_id, user)
    import_models()
    async with session_scope() as db:
        result = await db.execute(
            select(DocumentChunk)
            .where(DocumentChunk.document_id == document_id)
            .order_by(DocumentChunk.chunk_index)
        )
        chunks = list(result.scalars().all())
        for c in chunks:
            db.expunge(c)
        return chunks


async def process_doc(
    document_id: str,
    payload: ProcessRequest,
    user: User,
) -> Document:
    del payload
    import_models()
    async with session_scope() as db:
        document = await _get_doc_for_user(db, document_id, user)
        db.expunge(document)
    target_version = max(document.index_version + 1, 1)

    from app.services.document_pipeline import process_document

    try:
        await process_document(document_id, target_version)
    except Exception as exc:
        async with session_scope() as db:
            failed = await db.get(Document, document_id)
            if failed is not None:
                failed.parse_status = DocumentStatus.FAILED
                failed.parse_error = str(exc)
    return await get_doc(document_id, user)


async def _get_doc_for_user(
    db,
    document_id: str,
    user: User,
    *,
    include_kb_grants: bool = False,
) -> Document:
    doc = await db.get(Document, document_id)
    if not doc or doc.parse_status == DocumentStatus.DELETED:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="文档不存在")
    if user.role in {UserRole.SUPER_ADMIN, UserRole.ADMIN}:
        return doc
    if str(doc.owner_id) == str(user.id):
        return doc

    if include_kb_grants:
        kb = await db.get(KnowledgeBase, str(doc.kb_id))
        if kb is not None and str(kb.owner_id) == str(user.id):
            return doc
        grant = await db.get(KbAdmin, (str(user.id), str(doc.kb_id)))
        if grant is not None:
            return doc

    raise HTTPException(
        status_code=status.HTTP_403_FORBIDDEN,
        detail="无权访问该文档",
    )


 
