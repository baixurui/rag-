import asyncio
from datetime import datetime, timedelta
from io import BytesIO

import pytest
from sqlalchemy import select
from starlette.datastructures import UploadFile

from app.db.session import session_scope
from app.models.document import Document, DocumentStatus
from app.models.document_job import DocumentJob, DocumentJobStatus
from app.models.knowledge_base import KnowledgeBase
from app.models.user import User
from app.services.document_job_service import DocumentJobRunner, _success_stage
from app.services.document_service import create_docs


async def _seed_parent_rows() -> User:
    user = User(id="user-1", username="alice", email="alice@example.com")
    async with session_scope() as db:
        db.add(user)
        await db.flush()
        db.add(KnowledgeBase(id="kb-1", owner_id=user.id, name="KB"))
    return user


def test_success_stage_preserves_visual_review_warnings() -> None:
    assert _success_stage({}) == "DONE"
    assert (
        _success_stage(
            {
                "parser_metadata": {
                    "qwen_vl": {"status": "partial"},
                }
            }
        )
        == "DONE_WITH_WARNINGS"
    )
    assert (
        _success_stage(
            {
                "parser_metadata": {
                    "qwen_vl": {"status": "failed"},
                }
            }
        )
        == "DONE_WITH_WARNINGS"
    )


@pytest.mark.asyncio
async def test_upload_persists_document_and_job_before_processing(tmp_path, monkeypatch):
    from app.core.config import get_settings

    user = await _seed_parent_rows()
    monkeypatch.setattr(get_settings(), "file_storage_dir", str(tmp_path))
    upload = UploadFile(BytesIO(b"hello"), filename="guide.txt")

    created = await create_docs("kb-1", [upload], user)

    assert len(created) == 1
    assert created[0].document.parse_status is DocumentStatus.PENDING
    assert created[0].job.status is DocumentJobStatus.PENDING
    async with session_scope() as db:
        document = await db.get(Document, created[0].document.id)
        job = await db.get(DocumentJob, created[0].job.id)

    assert document is not None
    assert document.content_hash
    assert document.storage_key
    assert job is not None
    assert job.target_version == 1


@pytest.mark.asyncio
async def test_runner_recovers_expired_jobs_and_honors_worker_bound():
    await _seed_parent_rows()
    expired = datetime.utcnow() - timedelta(seconds=1)
    async with session_scope() as db:
        for index in range(4):
            document_id = f"doc-{index}"
            db.add(
                Document(
                    id=document_id,
                    kb_id="kb-1",
                    owner_id="user-1",
                    filename=f"{index}.txt",
                )
            )
            await db.flush()
            db.add(
                DocumentJob(
                    id=f"job-{index}",
                    document_id=document_id,
                    status=(
                        DocumentJobStatus.RUNNING
                        if index == 0
                        else DocumentJobStatus.PENDING
                    ),
                    lease_expires_at=expired if index == 0 else None,
                )
            )

    active = 0
    maximum = 0

    async def processor(_document_id: str, _target_version: int) -> None:
        nonlocal active, maximum
        active += 1
        maximum = max(maximum, active)
        await asyncio.sleep(0.02)
        active -= 1

    runner = DocumentJobRunner(
        processor=processor,
        worker_count=2,
        poll_interval=0.01,
        retry_base_seconds=0.01,
    )
    await runner.start()
    try:
        await runner.wait_until_idle(timeout=2)
    finally:
        await runner.stop()

    async with session_scope() as db:
        statuses = list((await db.execute(select(DocumentJob.status))).scalars())

    assert statuses == [DocumentJobStatus.SUCCEEDED] * 4
    assert maximum == 2


@pytest.mark.asyncio
async def test_runner_retries_transient_failure_to_terminal_success():
    await _seed_parent_rows()
    async with session_scope() as db:
        db.add(
            Document(
                id="doc-retry",
                kb_id="kb-1",
                owner_id="user-1",
                filename="retry.txt",
            )
        )
        await db.flush()
        db.add(DocumentJob(id="job-retry", document_id="doc-retry", max_attempts=3))

    calls = 0

    async def flaky_processor(_document_id: str, _target_version: int) -> None:
        nonlocal calls
        calls += 1
        if calls == 1:
            raise TimeoutError("temporary timeout")

    runner = DocumentJobRunner(
        processor=flaky_processor,
        worker_count=1,
        poll_interval=0.01,
        retry_base_seconds=0.01,
    )
    await runner.start()
    try:
        await runner.wait_until_idle(timeout=2)
    finally:
        await runner.stop()

    async with session_scope() as db:
        job = await db.get(DocumentJob, "job-retry")
        document = await db.get(Document, "doc-retry")

    assert calls == 2
    assert job.status is DocumentJobStatus.SUCCEEDED
    assert job.attempts == 2
    assert document.parse_status is not DocumentStatus.FAILED
