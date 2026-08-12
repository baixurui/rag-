from __future__ import annotations

from app.vector_stores.base import SearchFilters, VectorChunk


class MilvusStore:
    name = "milvus"

    def __init__(self, host: str = "localhost", port: int = 19530, collection: str = "rag_chunks") -> None:
        self._host = host
        self._port = port
        self._collection = collection

    async def upsert(self, chunks: list[VectorChunk]) -> None:
        raise NotImplementedError("MilvusStore is not implemented yet")

    async def activate_document_version(self, document_id: str, version: int) -> None:
        raise NotImplementedError("MilvusStore is not implemented yet")

    async def search(self, query_vector: list[float], filters: SearchFilters, top_k: int) -> list[VectorChunk]:
        raise NotImplementedError("MilvusStore is not implemented yet")

    async def remove_document(self, document_id: str) -> None:
        raise NotImplementedError("MilvusStore is not implemented yet")

    async def close(self) -> None:
        return None


def register(registry, _key_fn) -> None:
    return None
