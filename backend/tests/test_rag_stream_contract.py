import asyncio
import json
import logging

import pytest
from sqlalchemy import select

from app.core.config import get_settings
from app.main import app as _app  # noqa: F401 - initialize API modules in production order
from app.db.session import session_scope
from app.models.chat import ChatMessage, ChatSession, MessageRole, MessageStatus
from app.models.user import User
from app.services import rag_service


async def _seed_session(kb_ids: list[str]) -> tuple[User, str]:
    user = User(
        id="user-stream",
        username="stream-user",
        email="stream@example.com",
    )
    session_id = "session-stream"
    async with session_scope() as db:
        db.add(user)
        await db.flush()
        db.add(
            ChatSession(
                id=session_id,
                owner_id=str(user.id),
                title="stream",
                kb_ids=kb_ids,
            )
        )
    return user, session_id


async def _assistant_message() -> ChatMessage:
    async with session_scope() as db:
        message = (
            await db.execute(
                select(ChatMessage)
                .where(ChatMessage.role == MessageRole.ASSISTANT)
                .order_by(ChatMessage.created_at.desc())
                .limit(1)
            )
        ).scalar_one()
        db.expunge(message)
        return message


async def _collect_stream(session_id: str, user: User) -> list[str]:
    return [
        event
        async for event in rag_service.stream_chat(
            session_id,
            "请总结资料",
            user,
        )
    ]


@pytest.mark.asyncio
async def test_stream_marks_assistant_failed_and_emits_error_when_llm_fails(
    monkeypatch,
):
    user, session_id = await _seed_session([])

    async def fail_llm(_messages, max_tokens=1024):
        del max_tokens
        raise RuntimeError("llm unavailable")
        yield ""

    monkeypatch.setattr(rag_service, "_stream_llm", fail_llm)

    events = await _collect_stream(session_id, user)
    assistant = await _assistant_message()
    body = "".join(events)

    assert "event: error" in body
    assert '"stage": "llm"' in body
    assert "event: done" not in body
    assert "模型服务暂时不可用" not in body
    assert assistant.status == MessageStatus.FAILED
    assert "RuntimeError: llm unavailable" in assistant.error_message


@pytest.mark.asyncio
async def test_stream_marks_assistant_failed_when_retrieval_fails(monkeypatch):
    user, session_id = await _seed_session(["kb-1"])
    monkeypatch.setattr(get_settings(), "rag_mode", "real")

    async def allow_kb(*_args):
        return None

    monkeypatch.setattr(rag_service, "get_kb", allow_kb)

    class FailingRetriever:
        async def retrieve(self, *_args, **_kwargs):
            raise RuntimeError("qdrant unavailable")

    monkeypatch.setattr(
        rag_service,
        "_get_retriever",
        lambda: FailingRetriever(),
    )

    events = await _collect_stream(session_id, user)
    assistant = await _assistant_message()
    body = "".join(events)

    assert "event: error" in body
    assert '"stage": "retrieval"' in body
    assert "event: delta" not in body
    assert assistant.status == MessageStatus.FAILED
    assert "RuntimeError: qdrant unavailable" in assistant.error_message


@pytest.mark.asyncio
async def test_stream_cancellation_closes_pending_message(monkeypatch):
    user, session_id = await _seed_session([])

    async def cancel_llm(_messages, max_tokens=1024):
        del max_tokens
        raise asyncio.CancelledError
        yield ""

    monkeypatch.setattr(rag_service, "_stream_llm", cancel_llm)

    with pytest.raises(asyncio.CancelledError):
        await _collect_stream(session_id, user)

    assistant = await _assistant_message()
    assert assistant.status == MessageStatus.FAILED
    assert assistant.error_message == "stream cancelled"


@pytest.mark.asyncio
async def test_stream_emits_citation_before_done(monkeypatch):
    user, session_id = await _seed_session([])

    citation = rag_service.CitationPayload(
        document_id=None,  # type: ignore[arg-type]
        chunk_id=None,  # type: ignore[arg-type]
        document_name="guide.pdf",
        snippet="evidence",
        score=0.9,
    )

    async def build_context(_session, _content, _user, exclude_message_ids=None):
        return [{"content": "evidence", "document_name": "guide.pdf"}], [citation]

    async def stream_llm(_messages, max_tokens=1024):
        del max_tokens
        yield "answer"

    monkeypatch.setattr(rag_service, "_build_context", build_context)
    monkeypatch.setattr(rag_service, "_stream_llm", stream_llm)

    body = "".join(await _collect_stream(session_id, user))

    assert "event: delta" in body
    assert "event: citation" in body
    assert body.index("event: citation") < body.index("event: done")


@pytest.mark.asyncio
async def test_stream_logs_stage_and_token_timings(monkeypatch, caplog):
    user, session_id = await _seed_session([])

    async def build_context(_session, _content, _user, exclude_message_ids=None):
        del exclude_message_ids
        return [{"content": "evidence", "document_name": "guide.pdf"}], []

    async def stream_llm(_messages, max_tokens=1024):
        del max_tokens
        yield "hello"
        await asyncio.sleep(0)
        yield " world"

    monkeypatch.setattr(rag_service, "_build_context", build_context)
    monkeypatch.setattr(rag_service, "_stream_llm", stream_llm)
    caplog.set_level(logging.INFO, logger=rag_service.__name__)

    body = "".join(await _collect_stream(session_id, user))

    assert "event: done" in body
    payloads = [
        json.loads(record.getMessage().split("rag_stream_trace ", 1)[1])
        for record in caplog.records
        if "rag_stream_trace " in record.getMessage()
    ]
    events = [payload["event"] for payload in payloads]

    assert "context_built" in events
    assert "messages_built" in events
    assert "llm_stream_started" in events
    assert events.count("sse_delta_yielded") == 2
    assert "llm_stream_completed" in events
    assert "stream_completed" in events

    token_payloads = [
        payload for payload in payloads if payload["event"] == "llm_token_received"
    ]
    assert [payload["token_index"] for payload in token_payloads] == [1, 2]
    assert "first_token_ms" in token_payloads[0]
    assert "token_gap_ms" in token_payloads[1]
    assert token_payloads[1]["answer_chars"] == len("hello world")
