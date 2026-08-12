from __future__ import annotations

import asyncio
from dataclasses import dataclass
from pathlib import Path
from typing import Any
from uuid import NAMESPACE_URL, uuid5

import httpx
from sqlalchemy import delete, update

from app.chunking.factory import ChunkingResult, split_document_async
from app.chunking.markdown_chunker import MarkdownChunker
from app.core.config import get_settings
from app.db.session import session_scope
from app.models.document import Document, DocumentChunk, DocumentStatus
from app.models.document_job import DocumentJob, DocumentJobStatus
from app.models.knowledge_base import KnowledgeBase
from app.registries import (
    chunker_registry,
    discover_all,
    parser_registry,
    vector_store_registry,
)
from app.services.document_job_service import PermanentDocumentError
from app.services.qwen_vl_review import (
    QwenVLConfigurationError,
    SUPPORTED_CONTENT_TYPES,
    enhance_parsed_document,
)
from app.vector_stores.base import VectorChunk


@dataclass(frozen=True)
class DocumentSnapshot:
    document_id: str
    kb_id: str
    owner_id: str
    filename: str
    content_type: str
    storage_path: str
    knowledge_base_name: str


@dataclass(frozen=True)
class ChunkRecord:
    id: str
    chunk_index: int
    title_path: str
    content: str
    context_text: str
    token_count: int
    vector_id: str
    embedding: list[float]
    parent_id: str
    is_parent: bool


_http_client: httpx.AsyncClient | None = None
_vector_store: Any | None = None
_embedding_semaphores: dict[tuple[int, int], asyncio.Semaphore] = {}


async def start_document_pipeline_resources() -> None:
    global _http_client
    if _http_client is None:
        _http_client = httpx.AsyncClient(timeout=120)


async def stop_document_pipeline_resources() -> None:
    global _http_client, _vector_store
    if _vector_store is not None:
        close = getattr(_vector_store, "close", None)
        if close is not None:
            await close()
        _vector_store = None
    if _http_client is not None:
        await _http_client.aclose()
        _http_client = None
    _embedding_semaphores.clear()


def _get_http_client() -> httpx.AsyncClient:
    global _http_client
    if _http_client is None:
        _http_client = httpx.AsyncClient(timeout=120)
    return _http_client


def get_document_http_client() -> httpx.AsyncClient:
    return _get_http_client()


def _get_vector_store():
    global _vector_store
    if _vector_store is not None:
        return _vector_store
    discover_all()
    mode = get_settings().vector_store_mode
    store_cls = vector_store_registry.get(mode)
    if store_cls is None:
        raise RuntimeError(f"Vector store is not registered: {mode}")
    _vector_store = store_cls()
    return _vector_store


def get_document_vector_store():
    return _get_vector_store()


def _embedding_semaphore(limit: int) -> asyncio.Semaphore:
    loop = asyncio.get_running_loop()
    key = (id(loop), limit)
    semaphore = _embedding_semaphores.get(key)
    if semaphore is None:
        semaphore = asyncio.Semaphore(limit)
        _embedding_semaphores[key] = semaphore
    return semaphore


async def _request_embedding_batch(texts: list[str]) -> list[list[float]]:
    settings = get_settings()
    headers = {"Content-Type": "application/json"}
    if settings.vllm_api_key:
        headers["Authorization"] = f"Bearer {settings.vllm_api_key}"
    response = await _get_http_client().post(
        f"{settings.vllm_embedding_base_url.rstrip('/')}/v1/embeddings",
        json={"model": settings.vllm_embedding_model, "input": texts},
        headers=headers,
    )
    response.raise_for_status()
    payload = response.json()
    data = sorted(payload["data"], key=lambda item: item.get("index", 0))
    vectors = [item["embedding"] for item in data]
    if len(vectors) != len(texts):
        raise RuntimeError(
            f"Embedding count mismatch: expected={len(texts)}, got={len(vectors)}"
        )
    return vectors


async def _embed_texts(texts: list[str]) -> list[list[float]]:
    if not texts:
        return []
    settings = get_settings()
    batch_size = settings.embedding_batch_size
    semaphore = _embedding_semaphore(settings.embedding_concurrency)

    async def embed_batch(batch: list[str]) -> list[list[float]]:
        async with semaphore:
            return await _request_embedding_batch(batch)

    batches = [
        texts[offset : offset + batch_size]
        for offset in range(0, len(texts), batch_size)
    ]
    results = await asyncio.gather(*(embed_batch(batch) for batch in batches))
    return [vector for batch in results for vector in batch]


async def _load_snapshot(
    document_id: str,
    target_version: int,
) -> DocumentSnapshot | None:
    async with session_scope() as db:
        document = await db.get(Document, document_id)
        if document is None:
            raise PermanentDocumentError(f"Document does not exist: {document_id}")
        if target_version < document.index_version:
            return None
        knowledge_base = await db.get(KnowledgeBase, document.kb_id)
        if knowledge_base is None:
            raise PermanentDocumentError(
                f"Knowledge base does not exist: {document.kb_id}"
            )
        document.parse_status = DocumentStatus.PARSING
        document.parse_error = ""
        await db.execute(
            update(DocumentJob)
            .where(
                DocumentJob.document_id == document_id,
                DocumentJob.target_version == target_version,
                DocumentJob.status == DocumentJobStatus.RUNNING,
            )
            .values(stage="PARSING")
        )
        return DocumentSnapshot(
            document_id=str(document.id),
            kb_id=str(document.kb_id),
            owner_id=str(document.owner_id),
            filename=document.filename,
            content_type=document.content_type,
            storage_path=document.storage_path,
            knowledge_base_name=knowledge_base.name,
        )


async def _set_stage(
    document_id: str,
    target_version: int,
    document_status: DocumentStatus,
    job_stage: str,
) -> None:
    async with session_scope() as db:
        result = await db.execute(
            update(Document)
            .where(
                Document.id == document_id,
                Document.parse_status.not_in(
                    (DocumentStatus.DELETING, DocumentStatus.DELETED)
                ),
            )
            .values(parse_status=document_status)
        )
        if result.rowcount == 0:
            raise PermanentDocumentError(
                f"Document was deleted while processing: {document_id}"
            )
        await db.execute(
            update(DocumentJob)
            .where(
                DocumentJob.document_id == document_id,
                DocumentJob.target_version == target_version,
                DocumentJob.status == DocumentJobStatus.RUNNING,
            )
            .values(stage=job_stage)
        )


async def _parse_document(parser: Any, snapshot: DocumentSnapshot):
    parse_async = getattr(parser, "parse_async", None)
    if parse_async is not None:
        return await parse_async(snapshot.storage_path, snapshot.content_type)
    return await asyncio.to_thread(
        parser.parse,
        snapshot.storage_path,
        snapshot.content_type,
    )

def _chunking_parser_metadata(metadata: dict[str, Any] | None) -> dict[str, Any]:
    safe_metadata = dict(metadata or {})
    mineru_images = safe_metadata.pop("mineru_images", None)
    if isinstance(mineru_images, list):
        safe_metadata["mineru_image_count"] = len(mineru_images)
    return safe_metadata



async def _record_chunking_result(
    document_id: str,
    target_version: int,
    result: ChunkingResult,
) -> None:
    async with session_scope() as db:
        await db.execute(
            update(DocumentJob)
            .where(
                DocumentJob.document_id == document_id,
                DocumentJob.target_version == target_version,
                DocumentJob.status == DocumentJobStatus.RUNNING,
            )
            .values(
                chunk_strategy=result.strategy,
                chunk_strategy_version=result.strategy_version,
                chunk_metrics=result.metrics,
            )
        )


async def _write_parsed_text(document_id: str, text: str) -> Path:
    parsed_dir = Path(get_settings().parsed_storage_dir)
    await asyncio.to_thread(parsed_dir.mkdir, parents=True, exist_ok=True)
    parsed_path = parsed_dir / f"{document_id}.txt"
    await asyncio.to_thread(parsed_path.write_text, text, encoding="utf-8")
    return parsed_path


def _build_chunk_records(
    document_id: str,
    target_version: int,
    candidates: list[Any],
    embeddings: list[list[float]],
) -> list[ChunkRecord]:
    child_candidates = [
        candidate
        for candidate in candidates
        if not getattr(candidate, "is_parent", False)
    ]
    if len(embeddings) != len(child_candidates):
        raise RuntimeError(
            f"Embedding count mismatch: expected={len(child_candidates)}, "
            f"got={len(embeddings)}"
        )
    embeddings_by_candidate = {
        id(candidate): vector
        for candidate, vector in zip(child_candidates, embeddings, strict=True)
    }
    ids = {
        id(candidate): str(
            uuid5(
                NAMESPACE_URL,
                (
                    f"my-rag:chunk:{document_id}:{target_version}:"
                    f"{candidate.chunk_index}:{int(getattr(candidate, 'is_parent', False))}"
                ),
            )
        )
        for candidate in candidates
    }
    parent_ids = {
        str(getattr(candidate, "parent_id", "")): ids[id(candidate)]
        for candidate in candidates
        if getattr(candidate, "is_parent", False)
    }

    records: list[ChunkRecord] = []
    for candidate in candidates:
        chunk_id = ids[id(candidate)]
        original_parent_id = str(getattr(candidate, "parent_id", ""))
        is_parent = bool(getattr(candidate, "is_parent", False))
        parent_id = (
            chunk_id
            if is_parent
            else parent_ids.get(original_parent_id, original_parent_id)
        )
        records.append(
            ChunkRecord(
                id=chunk_id,
                chunk_index=candidate.chunk_index,
                title_path=candidate.title_path,
                content=candidate.content,
                context_text=candidate.context_text,
                token_count=candidate.token_count,
                vector_id=f"vector-{chunk_id}",
                embedding=embeddings_by_candidate.get(id(candidate), []),
                parent_id=parent_id,
                is_parent=is_parent,
            )
        )
    return records


def _vector_chunks(
    snapshot: DocumentSnapshot,
    target_version: int,
    records: list[ChunkRecord],
) -> list[VectorChunk]:
    return [
        VectorChunk(
            id=record.vector_id,
            chunk_id=record.id,
            owner_id=snapshot.owner_id,
            kb_id=snapshot.kb_id,
            document_id=snapshot.document_id,
            parent_id=record.parent_id,
            is_parent=False,
            content=record.context_text or record.content,
            vector=record.embedding,
            index_version=target_version,
        )
        for record in records
        if record.embedding
    ]


async def _stage_index(
    snapshot: DocumentSnapshot,
    target_version: int,
    records: list[ChunkRecord],
) -> None:
    async with session_scope() as db:
        document = await db.get(Document, snapshot.document_id)
        if document is None or document.parse_status in {
            DocumentStatus.DELETING,
            DocumentStatus.DELETED,
        }:
            raise PermanentDocumentError(
                f"Document was deleted while processing: {snapshot.document_id}"
            )
        if document.index_version > target_version:
            return
        await db.execute(
            delete(DocumentChunk).where(
                DocumentChunk.document_id == snapshot.document_id,
                DocumentChunk.index_version == target_version,
            )
        )
        db.add_all(
            [
                DocumentChunk(
                    id=record.id,
                    document_id=snapshot.document_id,
                    kb_id=snapshot.kb_id,
                    owner_id=snapshot.owner_id,
                    chunk_index=record.chunk_index,
                    title_path=record.title_path,
                    content=record.content,
                    context_text=record.context_text,
                    token_count=record.token_count,
                    vector_id=record.vector_id,
                    embedding=record.embedding,
                    parent_id=record.parent_id,
                    is_parent=record.is_parent,
                    index_version=target_version,
                )
                for record in records
            ]
        )


async def _activate_index(
    snapshot: DocumentSnapshot,
    target_version: int,
    parsed_path: Path,
    chunk_count: int,
) -> None:
    async with session_scope() as db:
        document = await db.get(Document, snapshot.document_id)
        if document is None or document.parse_status in {
            DocumentStatus.DELETING,
            DocumentStatus.DELETED,
        }:
            raise PermanentDocumentError(
                f"Document was deleted while processing: {snapshot.document_id}"
            )
        if document.index_version > target_version:
            return
        document.parsed_text_path = str(parsed_path)
        document.chunk_count = chunk_count
        document.index_version = target_version
        document.parse_status = DocumentStatus.READY
        document.parse_error = ""
        await db.execute(
            delete(DocumentChunk).where(
                DocumentChunk.document_id == snapshot.document_id,
                DocumentChunk.index_version != target_version,
            )
        )


async def process_document(document_id: str, target_version: int) -> None:
    snapshot = await _load_snapshot(document_id, target_version)
    if snapshot is None:
        return
    source = Path(snapshot.storage_path)
    if not await asyncio.to_thread(source.is_file):
        raise PermanentDocumentError(f"Storage file does not exist: {source}")

    settings = get_settings()
    chunker_key = settings.chunk_strategy or "v4_plus"
    parser_key = (
        f"structured:{snapshot.content_type}"
        if chunker_key == "v4_plus"
        else snapshot.content_type
    )
    parser_cls = parser_registry.get(parser_key) or parser_registry.get(snapshot.content_type)
    if parser_cls is None:
        raise PermanentDocumentError(
            f"Unsupported content type: {snapshot.content_type}"
        )
    try:
        parsed = await _parse_document(parser_cls(), snapshot)
    except ValueError as exc:
        raise PermanentDocumentError(str(exc)) from exc

    if (
        settings.qwen_vl_enabled
        and snapshot.content_type in SUPPORTED_CONTENT_TYPES
    ):
        await _set_stage(
            document_id,
            target_version,
            DocumentStatus.PARSING,
            "VISION_REVIEW",
        )
    try:
        parsed = await enhance_parsed_document(
            parsed,
            snapshot.storage_path,
            snapshot.content_type,
            http_client=_get_http_client(),
        )
    except QwenVLConfigurationError as exc:
        raise PermanentDocumentError(str(exc)) from exc

    await _set_stage(
        document_id,
        target_version,
        DocumentStatus.CHUNKING,
        "CHUNKING",
    )
    chunker_cls = (
        chunker_registry.get(chunker_key)
        or chunker_registry.get("markdown")
        or MarkdownChunker
    )
    try:
        chunking_result = await split_document_async(
            chunker_cls,
            settings,
            parsed.text,
            snapshot.filename,
            snapshot.knowledge_base_name,
            parser_metadata=_chunking_parser_metadata(
                getattr(parsed, "metadata", {})
            ),
            semantic_embedder=_embed_texts,
        )
    except ValueError as exc:
        raise PermanentDocumentError(str(exc)) from exc
    await _record_chunking_result(document_id, target_version, chunking_result)
    candidates = chunking_result.candidates
    parsed_path = await _write_parsed_text(document_id, parsed.text)

    await _set_stage(
        document_id,
        target_version,
        DocumentStatus.INDEXING,
        "EMBEDDING",
    )
    child_texts = [
        candidate.context_text or candidate.content
        for candidate in candidates
        if not getattr(candidate, "is_parent", False)
    ]
    embeddings = await _embed_texts(child_texts)
    records = _build_chunk_records(
        document_id,
        target_version,
        candidates,
        embeddings,
    )

    await _stage_index(snapshot, target_version, records)
    await _set_stage(
        document_id,
        target_version,
        DocumentStatus.INDEXING,
        "VECTOR_UPSERT",
    )
    vector_store = _get_vector_store()
    vector_chunks = _vector_chunks(snapshot, target_version, records)
    await vector_store.upsert(vector_chunks)

    await _set_stage(
        document_id,
        target_version,
        DocumentStatus.INDEXING,
        "VECTOR_ACTIVATE",
    )
    await vector_store.activate_document_version(document_id, target_version)
    await _activate_index(
        snapshot,
        target_version,
        parsed_path,
        len(records),
    )
