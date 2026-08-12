import inspect

import pytest

from app.core.config import get_settings
from app.retrievers.hybrid_retriever import HybridRetriever
from app.vector_stores.base import SearchFilters, VectorChunk
from app.vector_stores.qdrant_store import MemoryStore, QdrantStore


def _chunk(version: int) -> VectorChunk:
    return VectorChunk(
        id=f"vector-{version}",
        chunk_id=f"chunk-{version}",
        owner_id="owner-1",
        kb_id="kb-1",
        document_id="doc-1",
        content=f"version {version}",
        vector=[1.0, 0.0],
        index_version=version,
    )


def test_qdrant_store_contract_is_fully_async():
    assert inspect.iscoroutinefunction(QdrantStore.ensure_ready)
    assert inspect.iscoroutinefunction(QdrantStore.upsert)
    assert inspect.iscoroutinefunction(QdrantStore.activate_document_version)
    assert inspect.iscoroutinefunction(QdrantStore.search)
    assert inspect.iscoroutinefunction(QdrantStore.remove_document)
    assert inspect.iscoroutinefunction(QdrantStore.close)


@pytest.mark.asyncio
async def test_memory_store_exposes_only_the_active_document_version():
    store = MemoryStore()
    await store.upsert([_chunk(1)])
    await store.activate_document_version("doc-1", 1)
    await store.upsert([_chunk(2)])

    before = await store.search(
        [1.0, 0.0],
        SearchFilters(owner_id="owner-1", kb_ids=["kb-1"]),
        10,
    )
    await store.activate_document_version("doc-1", 2)
    after = await store.search(
        [1.0, 0.0],
        SearchFilters(owner_id="owner-1", kb_ids=["kb-1"]),
        10,
    )

    assert [chunk.index_version for chunk in before] == [1]
    assert [chunk.index_version for chunk in after] == [2]


@pytest.mark.asyncio
async def test_real_retrieval_does_not_fall_back_when_vector_store_fails(monkeypatch):
    class Embedding:
        async def embed(self, _texts):
            return [[1.0, 0.0]]

    class Reranker:
        async def rerank(self, _query, _documents):
            return []

    class FailingStore:
        async def search(self, _query, _filters, _top_k):
            raise RuntimeError("qdrant unavailable")

    monkeypatch.setattr(get_settings(), "rag_mode", "real")
    retriever = HybridRetriever(
        Embedding(),
        Reranker(),
        FailingStore(),
        query_rewriter=object(),
    )

    with pytest.raises(RuntimeError, match="qdrant unavailable"):
        await retriever._semantic_child_hits("query", ["kb-1"], "owner-1")
