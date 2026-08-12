from datetime import datetime

import pytest
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError

from app.db.session import session_scope
from app.models.document import Document, DocumentStatus
from app.models.document_job import DocumentJob, DocumentJobStatus
from app.models.knowledge_base import KnowledgeBase
from app.models.user import User


def test_document_statuses_cover_the_processing_lifecycle():
    assert {
        "PENDING",
        "PARSING",
        "CHUNKING",
        "INDEXING",
        "READY",
        "RETRYING",
        "FAILED",
        "MISSING",
        "DUPLICATE",
        "DELETING",
        "DELETED",
    } <= {status.value for status in DocumentStatus}


@pytest.mark.asyncio
async def test_document_job_is_persistent_and_defaults_to_pending():
    async with session_scope() as db:
        db.add(User(id="user-1", username="alice", email="alice@example.com"))
        await db.flush()
        db.add(KnowledgeBase(id="kb-1", owner_id="user-1", name="KB"))
        await db.flush()
        db.add(
            Document(
                id="doc-1",
                kb_id="kb-1",
                owner_id="user-1",
                filename="guide.pdf",
                storage_path="storage/files/guide.pdf",
                storage_key="files/guide.pdf",
                content_hash="a" * 64,
            )
        )
        await db.flush()
        db.add(DocumentJob(id="job-1", document_id="doc-1", target_version=1))

    async with session_scope() as db:
        job = (await db.execute(select(DocumentJob).where(DocumentJob.id == "job-1"))).scalar_one()

    assert job.status is DocumentJobStatus.PENDING
    assert job.stage == "QUEUED"
    assert job.attempts == 0
    assert job.max_attempts == 3
    assert job.target_version == 1
    assert isinstance(job.available_at, datetime)


@pytest.mark.asyncio
async def test_document_job_target_version_is_idempotent():
    async with session_scope() as db:
        db.add(User(id="user-1", username="alice", email="alice@example.com"))
        await db.flush()
        db.add(KnowledgeBase(id="kb-1", owner_id="user-1", name="KB"))
        await db.flush()
        db.add(
            Document(
                id="doc-1",
                kb_id="kb-1",
                owner_id="user-1",
                filename="guide.pdf",
            )
        )
        await db.flush()
        db.add(DocumentJob(id="job-1", document_id="doc-1", target_version=1))

    with pytest.raises(IntegrityError):
        async with session_scope() as db:
            db.add(DocumentJob(id="job-2", document_id="doc-1", target_version=1))
