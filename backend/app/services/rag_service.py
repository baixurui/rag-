from __future__ import annotations

import asyncio
import json
import logging
import time
from dataclasses import dataclass, field
from datetime import datetime, timezone
from uuid import uuid4

from fastapi import HTTPException, status
from sqlalchemy import select

from app.api.v1.serializers import serialize_message, serialize_session
from app.db.base import import_models
from app.db.session import session_scope
from app.models.chat import ChatMessage, ChatSession, Citation, MessageRole, MessageStatus
from app.models.document import Document
from app.models.feedback import Feedback
from app.models.user import User, UserRole
from app.schemas.chat import ChatMessageCreate, ChatMessageResponse, ChatSessionCreate, ChatSessionUpdate
from app.services.audit_service import write_log
from app.services.rag_components import get_llm_client, get_retriever
from app.services.rag_context import build_rag_messages
from app.services.conversation_context import (
    RETRIEVAL_MAX_CHARS,
    RETRIEVAL_MAX_MESSAGES,
    get_history,
)
from app.services.knowledge_base_service import get_kb
from app.core.config import get_settings
from app.clients.reranker_client import Reranked

logger = logging.getLogger(__name__)

# Compatibility hooks for tests and legacy monkeypatches; production components use these via adapters.
async def _embed(texts: list[str]) -> list[list[float]]:
    return await get_retriever().embedding_client.embed(texts)


async def _rerank(query: str, documents: list[str]) -> list[dict]:
    ranked = await get_retriever().reranker_client.rerank(query, documents)
    return [{"index": item.index, "score": item.score} for item in ranked]


async def _stream_llm(messages: list[dict], max_tokens: int = 1024):
    async for token in get_llm_client().stream(messages, []):
        yield token


class _EmbeddingAdapter:
    async def embed(self, texts: list[str]) -> list[list[float]]:
        return await _embed(texts)


def _normalize_rerank_results(raw_ranked, item_count: int) -> list[dict]:
    ranked: list[dict] = []
    for item in raw_ranked or []:
        if isinstance(item, dict):
            raw_index = item.get("index")
            raw_score = item.get("score")
        else:
            raw_index = getattr(item, "index", None)
            raw_score = getattr(item, "score", None)
        try:
            index = int(raw_index)
            score = float(raw_score)
        except (TypeError, ValueError):
            continue
        if 0 <= index < item_count:
            ranked.append({"index": index, "score": score})
    ranked.sort(key=lambda item: item["score"], reverse=True)
    if ranked:
        return ranked
    return [{"index": i, "score": 1.0} for i in range(item_count)]


class _RerankerAdapter:
    async def rerank(self, query: str, documents: list[str]) -> list[Reranked]:
        raw = await _rerank(query, documents)
        return [
            Reranked(
                index=item["index"],
                score=item["score"],
                text=documents[item["index"]],
            )
            for item in _normalize_rerank_results(raw, len(documents))
        ]


def _get_retriever():
    retriever = get_retriever()
    retriever.embedding_client = _EmbeddingAdapter()
    retriever.reranker_client = _RerankerAdapter()
    return retriever

from app.services.admin_question_service import question_records  # noqa: F401
from app.services.feedback_service import set_feedback  # noqa: F401

async def reset_rag_store() -> None:
    from app.db.session import ensure_tables, require_test_database_for_reset
    from sqlalchemy import delete as sqla_delete

    require_test_database_for_reset()
    await ensure_tables()
    async with session_scope() as db:
        await db.execute(sqla_delete(Feedback))
        await db.execute(sqla_delete(Citation))
        await db.execute(sqla_delete(ChatMessage))
        await db.execute(sqla_delete(ChatSession))


async def create_session(payload: ChatSessionCreate, user: User) -> ChatSession:
    import_models()
    for kb_id in payload.kb_ids or []:
        await get_kb(kb_id, user)
    async with session_scope() as db:
        item = ChatSession(
            id=str(uuid4()),
            owner_id=str(user.id),
            title=payload.title if payload.title != "新会话" else "新的知识问答",
            kb_ids=payload.kb_ids,
        )
        db.add(item)
        await db.flush()
        db.expunge(item)
        return item


async def list_sessions(user: User) -> list[ChatSession]:
    import_models()
    async with session_scope() as db:
        stmt = select(ChatSession).order_by(ChatSession.updated_at.desc())
        if user.role != UserRole.ADMIN:
            stmt = stmt.where(ChatSession.owner_id == str(user.id))
        result = await db.execute(stmt)
        items = list(result.scalars().all())
        for item in items:
            db.expunge(item)
        return items


async def get_session(session_id: str, user: User) -> ChatSession:
    import_models()
    async with session_scope() as db:
        item = await db.get(ChatSession, session_id)
        if not item:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail="会话不存在",
            )
        if user.role != UserRole.ADMIN and str(item.owner_id) != str(user.id):
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="无权访问该会话",
            )
        db.expunge(item)
        return item


async def update_session(
    session_id: str,
    payload: ChatSessionUpdate,
    user: User,
) -> ChatSession:
    import_models()
    async with session_scope() as db:
        item = await db.get(ChatSession, session_id)
        if not item:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail="会话不存在",
            )
        if user.role != UserRole.ADMIN and str(item.owner_id) != str(user.id):
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="无权访问该会话",
            )
        item.title = payload.title
        item.updated_at = datetime.now(timezone.utc)
        await db.flush()
        db.expunge(item)
        return item


async def delete_session(session_id: str, user: User) -> None:
    await get_session(session_id, user)
    async with session_scope() as db:
        item = await db.get(ChatSession, session_id)
        if item:
            await db.delete(item)


async def list_messages(session_id: str, user: User) -> list[ChatMessage]:
    await get_session(session_id, user)
    import_models()
    async with session_scope() as db:
        result = await db.execute(
            select(ChatMessage)
            .where(ChatMessage.session_id == session_id)
            .order_by(ChatMessage.created_at)
        )
        items = list(result.scalars().all())
        message_ids = [str(message.id) for message in items]

        if message_ids:
            citation_result = await db.execute(
                select(Citation).where(Citation.message_id.in_(message_ids))
            )
            citations = list(citation_result.scalars().all())
            feedback_result = await db.execute(
                select(Feedback).where(Feedback.message_id.in_(message_ids))
            )
            feedback_items = list(feedback_result.scalars().all())
        else:
            citations = []
            feedback_items = []

        citation_map: dict[str, list[Citation]] = {
            message_id: [] for message_id in message_ids
        }
        for citation in citations:
            citation_map.setdefault(str(citation.message_id), []).append(citation)
        feedback_map = {
            str(item.message_id): item.value for item in feedback_items
        }

        for message in items:
            message.citations = citation_map.get(str(message.id), [])
            message.feedback = feedback_map.get(str(message.id))

        db.expunge_all()
        return items

_CHAT_PATTERNS = frozenset({
    "你好", "您好", "谢谢", "再见", "好的", "ok", "hi", "hello",
    "在吗", "你是谁", "你好吗", "早上好", "下午好", "晚上好",
})

NO_CONTEXT_ANSWER = "未在当前知识库中检索到与该问题相关的资料，无法基于当前知识库回答。请切换知识库或补充相关文档后再试。"


@dataclass
class CitationPayload:
    document_id: str
    chunk_id: str
    document_name: str
    snippet: str
    score: float


@dataclass
class AnswerResult:
    user_message_id: str
    assistant_message_id: str
    answer: str
    citations: list[CitationPayload] = field(default_factory=list)


@dataclass
class _StreamTrace:
    session_id: str
    user_id: str
    question_chars: int
    stream_id: str = field(default_factory=lambda: str(uuid4()))
    user_message_id: str = ""
    assistant_message_id: str = ""
    started_at: float = field(default_factory=time.perf_counter)
    last_step_at: float = 0.0
    last_token_at: float | None = None
    token_count: int = 0

    def __post_init__(self) -> None:
        self.last_step_at = self.started_at

    def attach_messages(self, user_message_id: str, assistant_message_id: str) -> None:
        self.user_message_id = user_message_id
        self.assistant_message_id = assistant_message_id

    def step(self, event: str, **fields: object) -> None:
        now = time.perf_counter()
        self._emit(event, now, fields)
        self.last_step_at = now

    def token_received(self, token: str, answer_chars: int) -> None:
        now = time.perf_counter()
        self.token_count += 1
        fields: dict[str, object] = {
            "token_index": self.token_count,
            "token_chars": len(token),
            "answer_chars": answer_chars,
        }
        if self.last_token_at is None:
            fields["first_token_ms"] = round((now - self.started_at) * 1000, 1)
        else:
            fields["token_gap_ms"] = round((now - self.last_token_at) * 1000, 1)
        self._emit("llm_token_received", now, fields)
        self.last_token_at = now
        self.last_step_at = now

    def _emit(self, event: str, now: float, fields: dict[str, object]) -> None:
        payload: dict[str, object] = {
            "event": event,
            "stream_id": self.stream_id,
            "session_id": self.session_id,
            "user_id": self.user_id,
            "question_chars": self.question_chars,
            "elapsed_ms": round((now - self.started_at) * 1000, 1),
            "step_ms": round((now - self.last_step_at) * 1000, 1),
        }
        if self.user_message_id:
            payload["user_message_id"] = self.user_message_id
        if self.assistant_message_id:
            payload["assistant_message_id"] = self.assistant_message_id
        payload.update(fields)
        logger.info(
            "rag_stream_trace %s",
            json.dumps(payload, ensure_ascii=False, sort_keys=True, default=str),
        )


def _is_conversational(content: str) -> bool:
    normalized = content.strip().casefold().strip("，。！？!?,. ")
    return not normalized or normalized in _CHAT_PATTERNS


def _should_refuse_without_context(session: ChatSession, content: str) -> bool:
    kb_ids = getattr(session, "kb_ids", []) or []
    return (
        get_settings().rag_mode == "real"
        and bool(kb_ids)
        and not _is_conversational(content)
    )


async def _create_pending_messages(session_id: str, content: str, user: User) -> tuple[str, str]:
    user_msg_id = str(uuid4())
    assistant_msg_id = str(uuid4())
    async with session_scope() as db:
        db.add_all([
            ChatMessage(
                id=user_msg_id,
                session_id=session_id,
                owner_id=str(user.id),
                role=MessageRole.USER,
                content=content,
                status=MessageStatus.COMPLETED,
            ),
            ChatMessage(
                id=assistant_msg_id,
                session_id=session_id,
                owner_id=str(user.id),
                role=MessageRole.ASSISTANT,
                content="",
                status=MessageStatus.PENDING,
            ),
        ])
        await db.flush()
    return user_msg_id, assistant_msg_id


async def _mark_answer_failed(
    assistant_message_id: str,
    error_message: str,
    partial_answer: str = "",
) -> None:
    async with session_scope() as db:
        message = await db.get(ChatMessage, assistant_message_id)
        if message is not None and message.status == MessageStatus.PENDING:
            message.content = partial_answer
            message.status = MessageStatus.FAILED
            message.error_message = error_message[:2000]


def _sse(event: str, payload: dict) -> str:
    data = json.dumps(payload, ensure_ascii=False)
    return f"event: {event}\ndata: {data}\n\n"


def _public_stream_error(stage: str) -> str:
    return {
        "retrieval": "知识检索失败，请稍后重试",
        "llm": "回答生成失败，请稍后重试",
        "persistence": "回答保存失败，请稍后重试",
    }.get(stage, "请求处理失败，请稍后重试")


def _preview_text(text: str, limit: int) -> str:
    normalized = " ".join((text or "").split())
    if len(normalized) <= limit:
        return normalized
    return normalized[: max(limit - 3, 0)] + "..."


async def _record_chat_audit(
    session: ChatSession,
    user: User,
    user_message_id: str,
    assistant_message_id: str,
    content: str,
    answer: str,
    citations: list[CitationPayload],
    status_value: str,
    error_message: str | None = None,
    stage: str | None = None,
) -> None:
    kb_ids = [str(kb_id) for kb_id in (getattr(session, "kb_ids", []) or [])]
    detail = {
        "session_id": str(session.id),
        "user_message_id": user_message_id,
        "assistant_message_id": assistant_message_id,
        "kb_ids": kb_ids,
        "question": _preview_text(content, 300),
        "answer_preview": _preview_text(answer, 500),
        "citation_count": len(citations),
        "status": status_value,
    }
    if stage:
        detail["stage"] = stage
    if error_message:
        detail["error"] = _preview_text(error_message, 500)

    try:
        async with session_scope() as db:
            await write_log(
                db,
                user,
                action="chat",
                detail=detail,
                kb_id=kb_ids[0] if len(kb_ids) == 1 else None,
            )
    except Exception:
        logger.exception("Failed to write chat audit log")


async def _build_context(
    session: ChatSession,
    content: str,
    user: User,
    exclude_message_ids: set[str] | None = None,
) -> tuple[list[dict], list[CitationPayload]]:
    kb_ids = [] if _is_conversational(content) else (getattr(session, "kb_ids", []) or [])
    if not kb_ids:
        return [], []

    await asyncio.gather(*(get_kb(str(kb_id), user) for kb_id in kb_ids))

    history: list[dict[str, str]] = []
    session_id = str(getattr(session, "id", "") or "")
    if session_id:
        async with session_scope() as db:
            history = await get_history(
                session_id,
                db,
                exclude_message_ids=exclude_message_ids,
                max_messages=RETRIEVAL_MAX_MESSAGES,
                max_chars=RETRIEVAL_MAX_CHARS,
            )

    try:
        chunks = await _get_retriever().retrieve(
            content,
            kb_ids,
            owner_id=None,
            history=history,
        )
    except Exception:
        if get_settings().rag_mode == "real":
            raise
        chunks = []

    context_chunks: list[dict] = []
    citations: list[CitationPayload] = []
    limit = max(get_settings().rerank_top_k, 0)
    for chunk in chunks[:limit]:
        text = (chunk.context_text or chunk.content)[:900]
        context_chunks.append({"content": text, "document_name": chunk.document_id})
        citations.append(
            CitationPayload(
                document_id=chunk.document_id,
                chunk_id=chunk.chunk_id,
                document_name=chunk.document_id,
                snippet=chunk.content[:800],
                score=chunk.score,
            )
        )
    return context_chunks, citations


async def _save_answer(
    session_id: str,
    assistant_message_id: str,
    answer: str,
    citations: list[CitationPayload],
) -> None:
    async with session_scope() as db:
        msg = await db.get(ChatMessage, assistant_message_id)
        if msg:
            msg.content = answer
            msg.status = MessageStatus.COMPLETED
            msg.error_message = ""
            await db.flush()

        for cite in citations:
            doc_name = cite.document_name
            if cite.document_id and cite.document_id == doc_name:
                doc_row = await db.get(Document, cite.document_id)
                if doc_row:
                    doc_name = doc_row.filename

            db.add(Citation(
                id=str(uuid4()),
                message_id=assistant_message_id,
                document_name=doc_name,
                document_id=cite.document_id,
                chunk_id=cite.chunk_id,
                snippet=cite.snippet,
                score=cite.score,
            ))

        session_row = await db.get(ChatSession, session_id)
        if session_row:
            session_row.updated_at = datetime.now(timezone.utc)
        await db.flush()


async def generate_answer(session_id: str, content: str, user: User) -> AnswerResult:
    session = await get_session(session_id, user)
    import_models()
    user_msg_id, assistant_msg_id = await _create_pending_messages(
        session_id,
        content,
        user,
    )
    full_answer = ""
    try:
        context_chunks, citations = await _build_context(
            session,
            content,
            user,
            exclude_message_ids={user_msg_id, assistant_msg_id},
        )
        if not context_chunks and _should_refuse_without_context(session, content):
            full_answer = NO_CONTEXT_ANSWER
            await _save_answer(
                session_id,
                assistant_msg_id,
                full_answer,
                citations,
            )
            await _record_chat_audit(
                session,
                user,
                user_msg_id,
                assistant_msg_id,
                content,
                full_answer,
                citations,
                "completed",
            )
            return AnswerResult(
                user_msg_id,
                assistant_msg_id,
                full_answer,
                citations,
            )
        async with session_scope() as db:
            messages = await build_rag_messages(
                session_id,
                content,
                context_chunks,
                db,
                exclude_message_ids={user_msg_id, assistant_msg_id},
            )

        async for token in _stream_llm(messages):
            full_answer += token

        await _save_answer(
            session_id,
            assistant_msg_id,
            full_answer,
            citations,
        )
        await _record_chat_audit(
            session,
            user,
            user_msg_id,
            assistant_msg_id,
            content,
            full_answer,
            citations,
            "completed",
        )
        return AnswerResult(
            user_msg_id,
            assistant_msg_id,
            full_answer,
            citations,
        )
    except asyncio.CancelledError:
        await asyncio.shield(
            _mark_answer_failed(
                assistant_msg_id,
                "request cancelled",
                full_answer,
            )
        )
        raise
    except Exception as exc:
        error_message = f"{type(exc).__name__}: {exc}"
        await _mark_answer_failed(
            assistant_msg_id,
            error_message,
            full_answer,
        )
        await _record_chat_audit(
            session,
            user,
            user_msg_id,
            assistant_msg_id,
            content,
            full_answer,
            [],
            "failed",
            error_message=error_message,
        )
        raise


async def stream_chat(session_id: str, content: str, user: User):
    trace = _StreamTrace(
        session_id=session_id,
        user_id=str(user.id),
        question_chars=len(content or ""),
    )
    trace.step("request_start")
    session = await get_session(session_id, user)
    trace.step(
        "session_loaded",
        kb_count=len(getattr(session, "kb_ids", []) or []),
    )
    import_models()
    trace.step("models_imported")
    user_msg_id, assistant_msg_id = await _create_pending_messages(
        session_id,
        content,
        user,
    )
    trace.attach_messages(user_msg_id, assistant_msg_id)
    trace.step("pending_messages_created")
    full_answer = ""
    stage = "retrieval"

    try:
        trace.step("sse_status", status="analyzing")
        yield _sse("status", {"status": "analyzing"})
        trace.step("sse_status", status="retrieving")
        yield _sse("status", {"status": "retrieving"})
        trace.step("context_build_started", stage=stage)
        context_chunks, citations = await _build_context(
            session,
            content,
            user,
            exclude_message_ids={user_msg_id, assistant_msg_id},
        )
        trace.step(
            "context_built",
            stage=stage,
            context_chunk_count=len(context_chunks),
            citation_count=len(citations),
        )
        if context_chunks:
            trace.step("sse_status", status="reranking")
            yield _sse("status", {"status": "reranking"})
        if not context_chunks and _should_refuse_without_context(session, content):
            full_answer = NO_CONTEXT_ANSWER
            trace.step(
                "no_context_refusal",
                answer_chars=len(full_answer),
                citation_count=len(citations),
            )
            yield _sse("delta", {"text": full_answer})
            trace.step("sse_delta_yielded", token_index=0, answer_chars=len(full_answer))
            stage = "persistence"
            trace.step(
                "answer_save_started",
                stage=stage,
                answer_chars=len(full_answer),
                citation_count=len(citations),
            )
            await _save_answer(
                session_id,
                assistant_msg_id,
                full_answer,
                citations,
            )
            trace.step("answer_saved", stage=stage)
            trace.step("audit_write_started", stage=stage, status="completed")
            await _record_chat_audit(
                session,
                user,
                user_msg_id,
                assistant_msg_id,
                content,
                full_answer,
                citations,
                "completed",
                stage=stage,
            )
            trace.step("audit_write_finished", stage=stage, status="completed")
            trace.step("sse_done", citation_count=0, answer_chars=len(full_answer))
            yield _sse(
                "done",
                {
                    "message_id": assistant_msg_id,
                    "citations": [],
                },
            )
            trace.step("stream_completed", answer_chars=len(full_answer))
            return

        stage = "context"
        trace.step("messages_build_started", stage=stage)
        async with session_scope() as db:
            messages = await build_rag_messages(
                session_id,
                content,
                context_chunks,
                db,
                exclude_message_ids={user_msg_id, assistant_msg_id},
            )
        trace.step(
            "messages_built",
            stage=stage,
            message_count=len(messages),
            prompt_chars=sum(len(message.get("content", "")) for message in messages),
        )

        stage = "llm"
        trace.step("sse_status", status="generating")
        yield _sse("status", {"status": "generating"})
        trace.step("llm_stream_started", stage=stage, message_count=len(messages))
        async for token in _stream_llm(messages):
            full_answer += token
            trace.token_received(token, len(full_answer))
            yield _sse("delta", {"text": token})
            trace.step(
                "sse_delta_yielded",
                token_index=trace.token_count,
                answer_chars=len(full_answer),
            )
        trace.step(
            "llm_stream_completed",
            stage=stage,
            token_count=trace.token_count,
            answer_chars=len(full_answer),
        )

        stage = "persistence"
        trace.step(
            "answer_save_started",
            stage=stage,
            answer_chars=len(full_answer),
            citation_count=len(citations),
        )
        await _save_answer(
            session_id,
            assistant_msg_id,
            full_answer,
            citations,
        )
        trace.step("answer_saved", stage=stage)
        trace.step("audit_write_started", stage=stage, status="completed")
        await _record_chat_audit(
            session,
            user,
            user_msg_id,
            assistant_msg_id,
            content,
            full_answer,
            citations,
            "completed",
            stage=stage,
        )
        trace.step("audit_write_finished", stage=stage, status="completed")
        for citation_index, citation in enumerate(citations, start=1):
            trace.step(
                "sse_citation",
                citation_index=citation_index,
                citation_count=len(citations),
                snippet_chars=len(citation.snippet or ""),
            )
            yield _sse("citation", citation.__dict__)
        trace.step(
            "sse_done",
            citation_count=len(citations),
            answer_chars=len(full_answer),
        )
        yield _sse(
            "done",
            {
                "message_id": assistant_msg_id,
                "citations": [citation.__dict__ for citation in citations],
            },
        )
        trace.step("stream_completed", answer_chars=len(full_answer))
    except asyncio.CancelledError:
        trace.step(
            "stream_cancelled",
            stage=stage,
            token_count=trace.token_count,
            answer_chars=len(full_answer),
        )
        await asyncio.shield(
            _mark_answer_failed(
                assistant_msg_id,
                "stream cancelled",
                full_answer,
            )
        )
        trace.step("answer_marked_failed", stage=stage)
        raise
    except Exception as exc:
        trace.step(
            "stream_failed",
            stage=stage,
            error_type=type(exc).__name__,
            token_count=trace.token_count,
            answer_chars=len(full_answer),
        )
        error_message = f"{type(exc).__name__}: {exc}"
        await _mark_answer_failed(
            assistant_msg_id,
            error_message,
            full_answer,
        )
        trace.step("answer_marked_failed", stage=stage)
        trace.step("audit_write_started", stage=stage, status="failed")
        await _record_chat_audit(
            session,
            user,
            user_msg_id,
            assistant_msg_id,
            content,
            full_answer,
            [],
            "failed",
            error_message=error_message,
            stage=stage,
        )
        trace.step("audit_write_finished", stage=stage, status="failed")
        trace.step(
            "sse_error",
            stage=stage,
            error_type=type(exc).__name__,
        )
        yield _sse(
            "error",
            {
                "message_id": assistant_msg_id,
                "stage": stage,
                "code": type(exc).__name__,
                "message": _public_stream_error(stage),
            },
        )


async def send_message(session_id: str, payload: ChatMessageCreate, user: User) -> ChatMessageResponse:
    result = await generate_answer(session_id, payload.content, user)

    async with session_scope() as db:
        msgs = []
        for message_id in (result.user_message_id, result.assistant_message_id):
            msg = await db.get(ChatMessage, message_id)
            if msg:
                msgs.append(msg)
        if msgs:
            cite_result = await db.execute(select(Citation).where(Citation.message_id == result.assistant_message_id))
            cite_map = {result.assistant_message_id: list(cite_result.scalars().all())}
            for msg in msgs:
                msg.citations = cite_map.get(str(msg.id), [])
        db.expunge_all()

    session_row = await get_session(session_id, user)
    user_msg = msgs[0] if msgs else None
    assistant_msg = msgs[1] if len(msgs) > 1 else None

    return ChatMessageResponse(
        session=serialize_session(session_row),
        userMessage=serialize_message(user_msg, lowercase_role=True) if user_msg else None,
        assistantMessage=serialize_message(assistant_msg, lowercase_role=True) if assistant_msg else None,
    )
