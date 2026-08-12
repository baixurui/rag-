from __future__ import annotations

import logging

from sqlalchemy import select

from app.core.config import get_settings
from app.db.session import session_scope
from app.models.document import Document, DocumentChunk
from app.retrievers.base import RetrievedChunk


logger = logging.getLogger(__name__)


def _cosine(a: list[float], b: list[float]) -> float:
    if len(a) != len(b):
        logger.warning("Embedding dimension mismatch: query=%s chunk=%s", len(a), len(b))
        return 0.0
    dot = sum(x * y for x, y in zip(a, b))
    na = sum(x * x for x in a) ** 0.5
    nb = sum(x * x for x in b) ** 0.5
    return dot / (na * nb) if na and nb else 0.0


class RerankingRetrieverBase:
    """Shared parent loading and reranking support for the V4+ retriever."""

    def __init__(self, embedding_client, reranker_client, vector_store=None) -> None:
        self.embedding_client = embedding_client
        self.reranker_client = reranker_client
        self.vector_store = vector_store

    async def _load_child_chunks(
        self,
        kb_ids: list[str],
        owner_id: str | None,
    ) -> list[DocumentChunk]:
        async with session_scope() as db:
            stmt = select(DocumentChunk).join(Document).where(
                DocumentChunk.is_parent == False,
                DocumentChunk.kb_id.in_(kb_ids),
                DocumentChunk.index_version == Document.index_version,
            )
            if owner_id:
                stmt = stmt.where(DocumentChunk.owner_id == owner_id)
            result = await db.execute(stmt.limit(1000))
            chunks = list(result.scalars().all())
            db.expunge_all()
            return chunks

    async def _load_parent_chunks(
        self,
        parent_ids: list[str],
        kb_ids: list[str],
    ) -> list[DocumentChunk]:
        if not parent_ids:
            return []
        async with session_scope() as db:
            result = await db.execute(
                select(DocumentChunk).join(Document).where(
                    DocumentChunk.is_parent == True,
                    DocumentChunk.kb_id.in_(kb_ids),
                    DocumentChunk.parent_id.in_(parent_ids),
                    DocumentChunk.index_version == Document.index_version,
                )
            )
            parent_by_id = {
                chunk.parent_id: chunk for chunk in result.scalars().all()
            }
            parents = [
                parent_by_id[parent_id]
                for parent_id in parent_ids
                if parent_id in parent_by_id
            ]
            db.expunge_all()
            return parents

    async def _load_parent_chunks_with_embeddings(
        self,
        kb_ids: list[str],
        owner_id: str | None,
    ) -> list[DocumentChunk]:
        async with session_scope() as db:
            stmt = select(DocumentChunk).join(Document).where(
                DocumentChunk.is_parent == True,
                DocumentChunk.kb_id.in_(kb_ids),
                DocumentChunk.index_version == Document.index_version,
            )
            if owner_id:
                stmt = stmt.where(DocumentChunk.owner_id == owner_id)
            result = await db.execute(stmt.limit(1000))
            chunks = list(result.scalars().all())
            db.expunge_all()
            return chunks

    async def _rerank_parents(
        self,
        query: str,
        parents: list[DocumentChunk],
        child_score_by_parent: dict[str, float],
    ) -> list[RetrievedChunk]:
        if not parents:
            return []
        docs = [parent.context_text or parent.content for parent in parents]
        try:
            ranked = await self.reranker_client.rerank(query, docs)
        except Exception:
            if get_settings().rag_mode == "real":
                raise
            logger.exception("Reranker failed in mock mode; preserving recall order")
            ranked = []

        if not ranked:
            ranked_items = [
                {
                    "index": index,
                    "score": child_score_by_parent.get(parent.parent_id, 0.0),
                }
                for index, parent in enumerate(parents)
            ]
        else:
            ranked_items = [
                {"index": int(item.index), "score": float(item.score)}
                for item in ranked
                if 0 <= int(item.index) < len(parents)
            ]
        ranked_items.sort(key=lambda item: item["score"], reverse=True)

        results: list[RetrievedChunk] = []
        for item in ranked_items[: get_settings().rerank_top_k]:
            parent = parents[item["index"]]
            results.append(
                RetrievedChunk(
                    document_id=str(parent.document_id),
                    chunk_id=str(parent.id),
                    content=parent.content,
                    context_text=parent.context_text or parent.content,
                    score=item["score"],
                )
            )
        return results
