"""V4+ retrieval: independent semantic and lexical recall fused with RRF."""
from __future__ import annotations
import asyncio
import logging
import math
import re
from collections import Counter
from dataclasses import dataclass
from sqlalchemy import select
from app.core.config import get_settings
from app.db.session import session_scope
from app.models.document import Document, DocumentChunk
from app.retrievers.base import RetrievedChunk
from app.retrievers.reranking_retriever import RerankingRetrieverBase, _cosine
from app.vector_stores.base import SearchFilters, VectorChunk
logger = logging.getLogger(__name__)
_LATIN_TERM_RE = re.compile(r"[a-z0-9][a-z0-9_.:/-]*", re.IGNORECASE)
_HAN_RE = re.compile(r"[\u3400-\u4dbf\u4e00-\u9fff\uf900-\ufaff]+")
_K1 = 1.2
_B = 0.75

def lexical_terms(text: str) -> list[str]:
    """Tokenize Chinese by overlapping bigrams and preserve exact identifiers."""
    lowered = (text or "").casefold()
    terms = [match.group(0) for match in _LATIN_TERM_RE.finditer(lowered)]
    for match in _HAN_RE.finditer(lowered):
        value = match.group(0)
        terms.extend([value] if len(value) == 1 else [value[i:i + 2] for i in range(len(value) - 1)])
    return [term for term in terms if term]

@dataclass(frozen=True)
class KeywordHit:
    chunk: DocumentChunk
    score: float

def reciprocal_rank_fusion(semantic_parent_ranks: dict[str, int], keyword_parent_ranks: dict[str, int], *, semantic_weight: float, keyword_weight: float, rrf_k: int) -> dict[str, float]:
    """Fuse ranks because raw scores from the two retrievers are incomparable."""
    parent_ids = set(semantic_parent_ranks) | set(keyword_parent_ranks)
    return {parent_id: (semantic_weight / (rrf_k + semantic_parent_ranks[parent_id]) if parent_id in semantic_parent_ranks else 0.0) + (keyword_weight / (rrf_k + keyword_parent_ranks[parent_id]) if parent_id in keyword_parent_ranks else 0.0) for parent_id in parent_ids}

class HybridRetriever(RerankingRetrieverBase):
    """Recall child chunks through Qdrant and a bounded lexical BM25 scan."""
    def __init__(
        self,
        embedding_client,
        reranker_client,
        vector_store=None,
        *,
        query_rewriter,
    ) -> None:
        if query_rewriter is None:
            raise ValueError("V4+ retrieval requires a query rewriter")
        super().__init__(embedding_client, reranker_client, vector_store)
        self.query_rewriter = query_rewriter
        self.last_rewrite = None
    async def retrieve(
        self,
        query: str,
        kb_ids: list[str],
        owner_id: str | None = None,
        history: list[dict[str, str]] | None = None,
    ) -> list[RetrievedChunk]:
        rewritten = await self.query_rewriter.rewrite(query, history=history)
        self.last_rewrite = rewritten
        # Keep the verbatim query in the semantic branch; rewriting is additive so
        # identifiers and constraints cannot disappear when the LLM summarizes.
        standalone_query = rewritten.semantic_query or query
        semantic_query = query
        if standalone_query != query:
            semantic_query = query + "\n" + standalone_query
        keyword_query = "\n".join(
            part
            for part in (query, standalone_query, " ".join(rewritten.keywords))
            if part
        )
        return await self.retrieve_with_queries(
            semantic_query,
            keyword_query,
            standalone_query,
            kb_ids,
            owner_id,
        )
    async def retrieve_with_queries(self, semantic_query: str, keyword_query: str, rerank_query: str, kb_ids: list[str], owner_id: str | None = None) -> list[RetrievedChunk]:
        if not kb_ids:
            return []
        settings = get_settings()
        semantic_result, keyword_hits = await asyncio.gather(
            self._semantic_child_hits(semantic_query, kb_ids, owner_id),
            self._keyword_child_hits(keyword_query, kb_ids, owner_id),
        )
        semantic_hits, semantic_vector = semantic_result
        fused = reciprocal_rank_fusion(self._parent_ranks(semantic_hits), self._parent_ranks(keyword_hits), semantic_weight=settings.hybrid_semantic_weight, keyword_weight=settings.hybrid_keyword_weight, rrf_k=settings.hybrid_rrf_k)
        if not fused:
            if settings.rag_mode == "real":
                return []
            return await self._mock_parent_fallback(
                semantic_vector,
                rerank_query,
                kb_ids,
                owner_id,
            )
        parent_ids = [parent_id for parent_id, _score in sorted(fused.items(), key=lambda item: (-item[1], item[0]))[:max(settings.retrieval_top_k, settings.rerank_top_k)]]
        parents = await self._load_parent_chunks(parent_ids, kb_ids)
        return await self._rerank_parents(rerank_query, parents, fused)
    async def _mock_parent_fallback(
        self,
        semantic_vector: list[float] | None,
        rerank_query: str,
        kb_ids: list[str],
        owner_id: str | None,
    ) -> list[RetrievedChunk]:
        if not semantic_vector:
            return []
        parents = await self._load_parent_chunks_with_embeddings(kb_ids, owner_id)
        scores = {
            parent.parent_id or str(parent.id): _cosine(semantic_vector, parent.embedding)
            for parent in parents
            if getattr(parent, "embedding", None)
        }
        parents.sort(key=lambda parent: scores.get(parent.parent_id or str(parent.id), 0.0), reverse=True)
        return await self._rerank_parents(rerank_query, parents[: get_settings().retrieval_top_k], scores)

    async def _semantic_child_hits(self, query: str, kb_ids: list[str], owner_id: str | None) -> tuple[list[VectorChunk | DocumentChunk], list[float] | None]:
        settings = get_settings()
        vectors = await self.embedding_client.embed([query])
        if not vectors:
            return [], None
        query_vector = vectors[0]
        if settings.rag_mode == "real" and self.vector_store is None:
            raise RuntimeError("A vector store is required when RAG_MODE=real")
        if self.vector_store is not None:
            try:
                hits = await self.vector_store.search(query_vector, SearchFilters(owner_id=owner_id, kb_ids=kb_ids), settings.retrieval_top_k)
                if hits:
                    return hits, query_vector
            except Exception:
                if settings.rag_mode == "real":
                    raise
                logger.exception("Semantic search failed in mock mode")
        if settings.rag_mode == "real":
            return [], query_vector
        children = await self._load_child_chunks(kb_ids, owner_id)
        scored = [(chunk, _cosine(query_vector, chunk.embedding)) for chunk in children if getattr(chunk, "embedding", None)]
        scored.sort(key=lambda item: item[1], reverse=True)
        return [chunk for chunk, _score in scored[:settings.retrieval_top_k]], query_vector
    async def _keyword_child_hits(self, query: str, kb_ids: list[str], owner_id: str | None) -> list[KeywordHit]:
        terms = lexical_terms(query)
        if not terms:
            return []
        settings = get_settings()
        async with session_scope() as db:
            stmt = select(DocumentChunk).join(Document).where(DocumentChunk.is_parent == False, DocumentChunk.kb_id.in_(kb_ids), DocumentChunk.index_version == Document.index_version)
            if owner_id:
                stmt = stmt.where(DocumentChunk.owner_id == owner_id)
            result = await db.execute(stmt.limit(settings.hybrid_keyword_scan_limit))
            chunks = list(result.scalars().all())
            db.expunge_all()
        if not chunks:
            return []
        term_counter = Counter(terms)
        documents = [lexical_terms(chunk.context_text or chunk.content) for chunk in chunks]
        df = Counter(term for doc in documents for term in set(doc))
        average_length = sum(len(doc) for doc in documents) / max(len(documents), 1)
        scored: list[KeywordHit] = []
        exact_terms = [term for term in terms if any(char.isdigit() for char in term)]
        for chunk, doc_terms in zip(chunks, documents, strict=True):
            counts = Counter(doc_terms)
            length = len(doc_terms) or 1
            score = 0.0
            for term, query_tf in term_counter.items():
                tf = counts.get(term, 0)
                if not tf:
                    continue
                idf = math.log(1 + (len(documents) - df[term] + 0.5) / (df[term] + 0.5))
                score += idf * ((tf * (_K1 + 1)) / (tf + _K1 * (1 - _B + _B * length / max(average_length, 1))))
                if query_tf > 1:
                    score *= 1.0 + min(query_tf - 1, 2) * 0.05
            if exact_terms and all(term in counts for term in exact_terms):
                score += 2.0
            if score > 0:
                scored.append(KeywordHit(chunk, score))
        scored.sort(key=lambda item: (-item.score, str(item.chunk.id)))
        return scored[:settings.hybrid_keyword_top_k]
    @staticmethod
    def _parent_ranks(hits: list[VectorChunk | DocumentChunk | KeywordHit]) -> dict[str, int]:
        ranks: dict[str, int] = {}
        for raw_hit in hits:
            hit = raw_hit.chunk if isinstance(raw_hit, KeywordHit) else raw_hit
            parent_id = str(getattr(hit, "parent_id", "") or getattr(hit, "id", ""))
            if parent_id and parent_id not in ranks:
                ranks[parent_id] = len(ranks) + 1
        return ranks
