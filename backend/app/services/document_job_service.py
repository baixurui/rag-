from __future__ import annotations

import asyncio
from collections.abc import Awaitable, Callable, Iterable
from contextlib import asynccontextmanager
from datetime import datetime, timedelta
import logging
from uuid import uuid4

from sqlalchemy import func, or_, select, update

from app.core.config import get_settings
from app.db.session import session_scope
from app.models.document import Document, DocumentStatus
from app.models.document_job import DocumentJob, DocumentJobStatus

logger = logging.getLogger(__name__)

DocumentProcessor = Callable[[str, int], Awaitable[None]]
_ACTIVE_STATUSES = (
    DocumentJobStatus.PENDING,
    DocumentJobStatus.RETRYING,
    DocumentJobStatus.RUNNING,
)


def _success_stage(chunk_metrics: object) -> str:
    if not isinstance(chunk_metrics, dict):
        return "DONE"
    parser_metadata = chunk_metrics.get("parser_metadata")
    if not isinstance(parser_metadata, dict):
        return "DONE"
    qwen_metadata = parser_metadata.get("qwen_vl")
    if not isinstance(qwen_metadata, dict):
        return "DONE"
    return (
        "DONE_WITH_WARNINGS"
        if qwen_metadata.get("status") in {"partial", "failed"}
        else "DONE"
    )


class PermanentDocumentError(RuntimeError):
    """A document failure that cannot succeed without changing its input."""


class DocumentJobRunner:
    def __init__(
        self,
        processor: DocumentProcessor,
        worker_count: int,
        poll_interval: float = 1.0,
        lease_seconds: int = 600,
        retry_base_seconds: float = 1.0,
    ) -> None:
        self._processor = processor
        self._worker_count = worker_count
        self._poll_interval = poll_interval
        self._lease_seconds = lease_seconds
        self._retry_base_seconds = retry_base_seconds
        self._queue: asyncio.Queue[str | None] = asyncio.Queue()
        self._scheduled: set[str] = set()
        self._tasks: list[asyncio.Task] = []
        self._wakeup = asyncio.Event()
        self._db_lock = asyncio.Lock()
        self._started = False

    @asynccontextmanager
    async def _session(self):
        async with self._db_lock:
            async with session_scope() as db:
                yield db

    async def start(self) -> None:
        if self._started:
            return
        self._started = True
        await self._recover_expired_jobs()
        self._tasks = [
            asyncio.create_task(self._worker(index), name=f"document-worker-{index}")
            for index in range(self._worker_count)
        ]
        self._tasks.append(
            asyncio.create_task(self._poll_due_jobs(), name="document-job-poller")
        )
        self.notify()

    async def stop(self) -> None:
        if not self._started:
            return
        self._started = False
        self._wakeup.set()
        for _index in range(self._worker_count):
            self._queue.put_nowait(None)
        await asyncio.gather(*self._tasks, return_exceptions=True)
        self._tasks.clear()
        self._scheduled.clear()

    def notify(self, job_ids: Iterable[str] = ()) -> None:
        if not self._started:
            return
        for job_id in job_ids:
            if job_id not in self._scheduled:
                self._scheduled.add(job_id)
                self._queue.put_nowait(job_id)
        self._wakeup.set()

    async def wait_until_idle(self, timeout: float = 30.0) -> None:
        async def _wait() -> None:
            while True:
                async with self._session() as db:
                    active = (
                        await db.execute(
                            select(func.count(DocumentJob.id)).where(
                                DocumentJob.status.in_(_ACTIVE_STATUSES)
                            )
                        )
                    ).scalar_one()
                if active == 0 and self._queue.empty():
                    return
                await asyncio.sleep(self._poll_interval)

        await asyncio.wait_for(_wait(), timeout=timeout)

    async def _recover_expired_jobs(self) -> None:
        now = datetime.utcnow()
        async with self._session() as db:
            await db.execute(
                update(DocumentJob)
                .where(
                    DocumentJob.status == DocumentJobStatus.RUNNING,
                    or_(
                        DocumentJob.lease_expires_at.is_(None),
                        DocumentJob.lease_expires_at <= now,
                    ),
                )
                .values(
                    status=DocumentJobStatus.RETRYING,
                    available_at=now,
                    lease_expires_at=None,
                    worker_id="",
                    error_code="WORKER_LEASE_EXPIRED",
                    error_message="Recovered after worker lease expired",
                )
            )

    async def _poll_due_jobs(self) -> None:
        try:
            while self._started:
                await self._enqueue_due_jobs()
                self._wakeup.clear()
                try:
                    await asyncio.wait_for(
                        self._wakeup.wait(),
                        timeout=self._poll_interval,
                    )
                except TimeoutError:
                    pass
        except asyncio.CancelledError:
            raise
        except Exception:
            logger.exception("Document job poller failed")
            if self._started:
                await asyncio.sleep(self._poll_interval)

    async def _enqueue_due_jobs(self) -> None:
        now = datetime.utcnow()
        async with self._session() as db:
            job_ids = list(
                (
                    await db.execute(
                        select(DocumentJob.id)
                        .where(
                            DocumentJob.status.in_(
                                (
                                    DocumentJobStatus.PENDING,
                                    DocumentJobStatus.RETRYING,
                                )
                            ),
                            DocumentJob.available_at <= now,
                        )
                        .order_by(DocumentJob.available_at, DocumentJob.created_at)
                        .limit(max(self._worker_count * 8, 16))
                    )
                ).scalars()
            )
        self.notify(str(job_id) for job_id in job_ids)

    async def _worker(self, index: int) -> None:
        worker_id = f"{uuid4()}:{index}"
        while True:
            job_id = await self._queue.get()
            if job_id is None:
                self._queue.task_done()
                return
            self._scheduled.discard(job_id)
            try:
                claim = await self._claim(job_id, worker_id)
                if claim is None:
                    continue
                document_id, target_version, attempts, max_attempts = claim
                try:
                    await self._processor(document_id, target_version)
                except asyncio.CancelledError:
                    await self._release_cancelled(job_id, document_id)
                    raise
                except Exception as exc:
                    await self._record_failure(
                        job_id,
                        document_id,
                        attempts,
                        max_attempts,
                        exc,
                    )
                else:
                    await self._record_success(job_id)
            finally:
                self._queue.task_done()

    async def _claim(
        self,
        job_id: str,
        worker_id: str,
    ) -> tuple[str, int, int, int] | None:
        now = datetime.utcnow()
        lease_expires_at = now + timedelta(seconds=self._lease_seconds)
        async with self._session() as db:
            row = (
                await db.execute(
                    update(DocumentJob)
                    .where(
                        DocumentJob.id == job_id,
                        DocumentJob.status.in_(
                            (
                                DocumentJobStatus.PENDING,
                                DocumentJobStatus.RETRYING,
                            )
                        ),
                        DocumentJob.available_at <= now,
                    )
                    .values(
                        status=DocumentJobStatus.RUNNING,
                        stage="CLAIMED",
                        attempts=DocumentJob.attempts + 1,
                        lease_expires_at=lease_expires_at,
                        worker_id=worker_id,
                        started_at=now,
                        finished_at=None,
                        error_code="",
                        error_message="",
                    )
                    .returning(
                        DocumentJob.document_id,
                        DocumentJob.target_version,
                        DocumentJob.attempts,
                        DocumentJob.max_attempts,
                    )
                )
            ).one_or_none()
        if row is None:
            return None
        return str(row[0]), int(row[1]), int(row[2]), int(row[3])

    async def _record_success(self, job_id: str) -> None:
        now = datetime.utcnow()
        async with self._session() as db:
            chunk_metrics = (
                await db.execute(
                    select(DocumentJob.chunk_metrics).where(
                        DocumentJob.id == job_id,
                        DocumentJob.status == DocumentJobStatus.RUNNING,
                    )
                )
            ).scalar_one_or_none()
            await db.execute(
                update(DocumentJob)
                .where(
                    DocumentJob.id == job_id,
                    DocumentJob.status == DocumentJobStatus.RUNNING,
                )
                .values(
                    status=DocumentJobStatus.SUCCEEDED,
                    stage=_success_stage(chunk_metrics),
                    lease_expires_at=None,
                    worker_id="",
                    finished_at=now,
                    error_code="",
                    error_message="",
                )
            )

    async def _record_failure(
        self,
        job_id: str,
        document_id: str,
        attempts: int,
        max_attempts: int,
        exc: Exception,
    ) -> None:
        permanent = isinstance(exc, PermanentDocumentError)
        retry = not permanent and attempts < max_attempts
        now = datetime.utcnow()
        delay = min(self._retry_base_seconds * (2 ** max(attempts - 1, 0)), 60.0)
        job_status = DocumentJobStatus.RETRYING if retry else DocumentJobStatus.FAILED
        document_status = DocumentStatus.RETRYING if retry else DocumentStatus.FAILED
        async with self._session() as db:
            await db.execute(
                update(DocumentJob)
                .where(DocumentJob.id == job_id)
                .values(
                    status=job_status,
                    stage="QUEUED" if retry else "FAILED",
                    available_at=now + timedelta(seconds=delay),
                    lease_expires_at=None,
                    worker_id="",
                    finished_at=None if retry else now,
                    error_code=type(exc).__name__,
                    error_message=str(exc)[:4000],
                )
            )
            await db.execute(
                update(Document)
                .where(Document.id == document_id)
                .values(
                    parse_status=document_status,
                    parse_error=str(exc)[:4000],
                )
            )
        self._wakeup.set()

    async def _release_cancelled(self, job_id: str, document_id: str) -> None:
        now = datetime.utcnow()
        async with self._session() as db:
            await db.execute(
                update(DocumentJob)
                .where(
                    DocumentJob.id == job_id,
                    DocumentJob.status == DocumentJobStatus.RUNNING,
                )
                .values(
                    status=DocumentJobStatus.RETRYING,
                    stage="QUEUED",
                    available_at=now,
                    lease_expires_at=None,
                    worker_id="",
                    error_code="WORKER_CANCELLED",
                    error_message="Worker stopped before completion",
                )
            )
            await db.execute(
                update(Document)
                .where(Document.id == document_id)
                .values(parse_status=DocumentStatus.RETRYING)
            )


_runner: DocumentJobRunner | None = None


async def _default_processor(document_id: str, target_version: int) -> None:
    from app.services.document_pipeline import process_document

    await process_document(document_id, target_version)


def get_document_job_runner() -> DocumentJobRunner:
    global _runner
    if _runner is None:
        settings = get_settings()
        _runner = DocumentJobRunner(
            processor=_default_processor,
            worker_count=settings.document_workers,
        )
    return _runner


async def start_document_job_runner() -> None:
    await get_document_job_runner().start()


async def stop_document_job_runner() -> None:
    global _runner
    if _runner is not None:
        await _runner.stop()
        _runner = None


def notify_document_jobs(job_ids: Iterable[str]) -> None:
    get_document_job_runner().notify(job_ids)
