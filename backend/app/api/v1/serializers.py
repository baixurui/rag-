from __future__ import annotations

from datetime import datetime, timezone

from app.models.chat import ChatMessage, ChatSession, Citation, MessageRole
from app.models.document import Document, DocumentChunk, DocumentStatus
from app.models.document_job import DocumentJob
from app.models.knowledge_base import KnowledgeBase
from app.schemas.chat import ChatMessageRead, ChatSessionRead, CitationRead
from app.schemas.document import (
    DocumentAccepted,
    DocumentChunkRead,
    DocumentDiagnosticChunk,
    DocumentDiagnostics,
    DocumentPreview,
    DocumentJobRead,
    DocumentRead,
    FigmaChunkRead,
    FigmaDocumentRead,
)
from app.schemas.knowledge_base import KnowledgeBaseRead


# --- Knowledge Base ---

_KB_NAME_ALIASES = {
    "研究知识中心库": "研究中心知识库",
}


def _normalize_kb_name(name: str) -> str:
    return _KB_NAME_ALIASES.get(name, name)


def serialize_kb(kb: KnowledgeBase) -> KnowledgeBaseRead:
    scenarios = getattr(kb, "scenarios", None) or ["knowledge_base", "general_qa", "customer_service"]
    return KnowledgeBaseRead(
        id=str(kb.id),
        owner_id=str(kb.owner_id),
        name=_normalize_kb_name(kb.name),
        description=kb.description,
        document_count=kb.document_count or 0,
        count=kb.document_count or 0,
        scenario=scenarios[0] if scenarios else "knowledge_base",
        scenarios=scenarios,
    )


# --- Document ---

def _status_label(status: DocumentStatus) -> str:
    if status in {
        DocumentStatus.PENDING,
        DocumentStatus.PROCESSING,
        DocumentStatus.PARSING,
        DocumentStatus.CHUNKING,
        DocumentStatus.INDEXING,
        DocumentStatus.RETRYING,
    }:
        return "parsing"
    if status in {DocumentStatus.FAILED, DocumentStatus.MISSING}:
        return "failed"
    if status == DocumentStatus.DUPLICATE:
        return "duplicate"
    if status in {DocumentStatus.DELETING, DocumentStatus.DELETED}:
        return "deleted"
    return "ready"


def _type_label(content_type: str) -> str:
    if "pdf" in content_type:
        return "pdf"
    if "image" in content_type:
        return "image"
    if "word" in content_type or "officedocument" in content_type:
        return "word"
    return "text"


def serialize_doc(doc: Document) -> DocumentRead:
    return DocumentRead(
        id=str(doc.id),
        kb_id=str(doc.kb_id),
        owner_id=str(doc.owner_id),
        filename=doc.filename,
        content_type=doc.content_type,
        storage_key=doc.storage_key,
        content_hash=doc.content_hash,
        index_version=doc.index_version,
        parse_status=doc.parse_status,
        parse_error=doc.parse_error,
        chunk_count=doc.chunk_count,
        tags=getattr(doc, "tags", []) or [],
    )


def serialize_job(job: DocumentJob) -> DocumentJobRead:
    return DocumentJobRead(
        id=str(job.id),
        document_id=str(job.document_id),
        status=job.status,
        stage=job.stage,
        target_version=job.target_version,
        attempts=job.attempts,
        max_attempts=job.max_attempts,
        chunk_strategy=job.chunk_strategy,
        chunk_strategy_version=job.chunk_strategy_version,
        chunk_metrics=job.chunk_metrics or {},
        error_code=job.error_code,
        error_message=job.error_message,
    )


def serialize_accepted(item) -> DocumentAccepted:
    return DocumentAccepted(
        document=serialize_doc(item.document),
        job=serialize_job(item.job),
    )


def serialize_doc_figma(doc: Document) -> FigmaDocumentRead:
    return FigmaDocumentRead(
        id=str(doc.id),
        knowledgeBaseId=str(doc.kb_id),
        name=doc.filename,
        type=_type_label(doc.content_type),
        size="已上传",
        uploadedAt=datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M:%S"),
        status=_status_label(doc.parse_status),
        tags=getattr(doc, "tags", []) or [],
    )


def serialize_chunk(chunk: DocumentChunk) -> DocumentChunkRead:
    return DocumentChunkRead(
        id=str(chunk.id),
        document_id=str(chunk.document_id),
        chunk_index=chunk.chunk_index,
        title_path=chunk.title_path,
        content=chunk.content,
        context_text=chunk.context_text,
    )


def serialize_chunk_figma(chunk: DocumentChunk) -> FigmaChunkRead:
    return FigmaChunkRead(id=chunk.chunk_index + 1, tokens=chunk.token_count, text=chunk.content)


def serialize_diagnostics(doc: Document, chunks: list[DocumentChunk]) -> DocumentDiagnostics:
    return DocumentDiagnostics(
        document=serialize_doc_figma(doc),
        parseError=doc.parse_error or None,
        storageBucket="local",
        storageKey=doc.storage_key,
        storageUri=doc.storage_path,
        checksumSha256=doc.content_hash or None,
        chunkCount=len(chunks),
        chunks=[
            DocumentDiagnosticChunk(
                id=c.chunk_index + 1,
                tokens=c.token_count,
                text=c.content,
                source=doc.filename,
                contentType=doc.content_type,
                contextPrefix=c.context_text,
                metadata={"title_path": c.title_path},
            )
            for c in chunks
        ],
    )


# --- Chat ---

def serialize_session(session: ChatSession) -> ChatSessionRead:
    kb_ids = list(getattr(session, "kb_ids", []) or [])
    return ChatSessionRead(
        id=str(session.id),
        owner_id=str(session.owner_id),
        ownerId=str(session.owner_id),
        title=session.title,
        kb_ids=kb_ids,
        knowledgeBaseId=kb_ids[0] if kb_ids else None,
        updatedAt=(session.updated_at.isoformat()
                   if getattr(session, "updated_at", None)
                   else datetime.now(timezone.utc).isoformat()),
    )


def _serialize_citation(c: Citation) -> CitationRead:
    chunk_id = getattr(c, "chunk_id", None)
    return CitationRead(
        id=1,
        source=c.document_name,
        chunkId=chunk_id,
        chunk_id=chunk_id,
        text=c.snippet,
        document_name=c.document_name,
        document_id=c.document_id,
        snippet=c.snippet,
        score=c.score,
    )


def serialize_message(msg: ChatMessage, lowercase_role: bool = False) -> ChatMessageRead:
    role = str(msg.role)
    if lowercase_role:
        role = "assistant" if msg.role == MessageRole.ASSISTANT else "user"

    cites = [_serialize_citation(c) for c in getattr(msg, "citations", [])]
    feedback = getattr(msg, "feedback", None)

    return ChatMessageRead(
        id=str(msg.id),
        session_id=str(msg.session_id),
        sessionId=str(msg.session_id),
        role=role,
        content=msg.content,
        text=msg.content,
        status=str(msg.status),
        citations=cites,
        feedback=str(feedback) if feedback else None,
        createdAt=(msg.created_at.isoformat()
                   if getattr(msg, "created_at", None)
                   else datetime.now(timezone.utc).isoformat()),
    )


# --- Preview ---

def serialize_preview(doc: Document, preview_text: str) -> DocumentPreview:
    return DocumentPreview(id=str(doc.id), filename=doc.filename, content=preview_text)
