from __future__ import annotations

import asyncio
from uuid import NAMESPACE_URL, uuid5

try:
    from qdrant_client import AsyncQdrantClient
    from qdrant_client.http.models import (
        Distance,
        FieldCondition,
        Filter,
        MatchAny,
        MatchValue,
        PointStruct,
        VectorParams,
    )
except ModuleNotFoundError:
    AsyncQdrantClient = None

from app.core.config import get_settings
from app.vector_stores.base import SearchFilters, VectorChunk


class MemoryStore:
    name = "memory"

    def __init__(self) -> None:
        self._chunks: list[VectorChunk] = []
        self._active_versions: dict[str, int] = {}

    async def ensure_ready(self) -> None:
        return None

    async def upsert(self, chunks: list[VectorChunk]) -> None:
        ids = {chunk.id for chunk in chunks}
        self._chunks = [chunk for chunk in self._chunks if chunk.id not in ids]
        self._chunks.extend(chunks)

    async def activate_document_version(
        self,
        document_id: str,
        version: int,
    ) -> None:
        self._active_versions[document_id] = version
        self._chunks = [
            chunk
            for chunk in self._chunks
            if chunk.document_id != document_id or chunk.index_version == version
        ]

    async def search(
        self,
        query_vector: list[float],
        filters: SearchFilters,
        top_k: int,
    ) -> list[VectorChunk]:
        del query_vector
        results = [
            chunk
            for chunk in self._chunks
            if self._active_versions.get(chunk.document_id) == chunk.index_version
        ]
        if filters.owner_id:
            results = [
                chunk for chunk in results if chunk.owner_id == filters.owner_id
            ]
        if filters.kb_ids:
            allowed = set(filters.kb_ids)
            results = [chunk for chunk in results if chunk.kb_id in allowed]
        return results[:top_k]

    async def remove_document(self, document_id: str) -> None:
        self._chunks = [
            chunk for chunk in self._chunks if chunk.document_id != document_id
        ]
        self._active_versions.pop(document_id, None)

    async def close(self) -> None:
        self._chunks.clear()
        self._active_versions.clear()


class QdrantStore:
    name = "qdrant"

    def __init__(
        self,
        url: str | None = None,
        collection: str | None = None,
        dimension: int | None = None,
    ) -> None:
        settings = get_settings()
        self._url = url or settings.qdrant_url
        self._collection = collection or settings.qdrant_collection
        self._dimension = dimension or settings.embedding_dimension
        if AsyncQdrantClient is None:
            raise RuntimeError(
                "qdrant-client is required when VECTOR_STORE_MODE=qdrant"
            )
        self._client = AsyncQdrantClient(url=self._url)
        self._collection_ready = False
        self._collection_lock = asyncio.Lock()

    async def ensure_ready(self) -> None:
        await self._ensure_collection()

    async def upsert(self, chunks: list[VectorChunk]) -> None:
        if not chunks:
            return
        self._validate_vectors([chunk.vector for chunk in chunks])
        await self._ensure_collection()
        points = [
            PointStruct(
                id=self._point_id(chunk.id),
                vector=chunk.vector,
                payload={
                    "id": chunk.id,
                    "chunk_id": chunk.chunk_id or chunk.id,
                    "owner_id": chunk.owner_id,
                    "kb_id": chunk.kb_id,
                    "document_id": chunk.document_id,
                    "parent_id": chunk.parent_id,
                    "is_parent": chunk.is_parent,
                    "content": chunk.content,
                    "index_version": chunk.index_version,
                    "active": False,
                },
            )
            for chunk in chunks
        ]
        await self._client.upsert(
            collection_name=self._collection,
            points=points,
            wait=True,
        )

    async def activate_document_version(
        self,
        document_id: str,
        version: int,
    ) -> None:
        await self._ensure_collection()
        await self._client.set_payload(
            collection_name=self._collection,
            payload={"active": True},
            points=self._document_filter(document_id, version),
            wait=True,
        )
        await self._client.delete(
            collection_name=self._collection,
            points_selector=Filter(
                must=[
                    FieldCondition(
                        key="document_id",
                        match=MatchValue(value=document_id),
                    )
                ],
                must_not=[
                    FieldCondition(
                        key="index_version",
                        match=MatchValue(value=version),
                    )
                ],
            ),
            wait=True,
        )

    async def search(
        self,
        query_vector: list[float],
        filters: SearchFilters,
        top_k: int,
    ) -> list[VectorChunk]:
        self._validate_vectors([query_vector])
        await self._ensure_collection()
        hits = await self._client.search(
            collection_name=self._collection,
            query_vector=query_vector,
            query_filter=self._build_filter(filters),
            limit=top_k,
            with_payload=True,
        )
        results: list[VectorChunk] = []
        for hit in hits:
            payload = hit.payload or {}
            results.append(
                VectorChunk(
                    id=str(payload.get("id") or hit.id),
                    chunk_id=str(
                        payload.get("chunk_id")
                        or payload.get("id")
                        or hit.id
                    ),
                    owner_id=str(payload.get("owner_id") or ""),
                    kb_id=str(payload.get("kb_id") or ""),
                    document_id=str(payload.get("document_id") or ""),
                    parent_id=str(payload.get("parent_id") or ""),
                    is_parent=bool(payload.get("is_parent", False)),
                    content=str(payload.get("content") or ""),
                    vector=[],
                    index_version=int(payload.get("index_version") or 0),
                    score=float(hit.score or 0.0),
                )
            )
        return results

    async def remove_document(self, document_id: str) -> None:
        await self._ensure_collection()
        await self._client.delete(
            collection_name=self._collection,
            points_selector=self._document_filter(document_id),
            wait=True,
        )

    async def close(self) -> None:
        await self._client.close()

    def _validate_vectors(self, vectors: list[list[float]]) -> None:
        invalid = [len(vector) for vector in vectors if len(vector) != self._dimension]
        if invalid:
            raise RuntimeError(
                "Embedding dimension mismatch: "
                f"expected {self._dimension}, got {invalid[0]}"
            )

    async def _ensure_collection(self) -> None:
        if self._collection_ready:
            return
        async with self._collection_lock:
            if self._collection_ready:
                return
            collections = await self._client.get_collections()
            exists = any(
                item.name == self._collection
                for item in collections.collections
            )
            if exists:
                info = await self._client.get_collection(self._collection)
                self._validate_collection(info)
            else:
                try:
                    await self._client.create_collection(
                        collection_name=self._collection,
                        vectors_config=VectorParams(
                            size=self._dimension,
                            distance=Distance.COSINE,
                        ),
                    )
                except Exception as create_error:
                    try:
                        info = await self._client.get_collection(self._collection)
                    except Exception:
                        raise create_error
                    self._validate_collection(info)
            self._collection_ready = True

    def _validate_collection(self, info) -> None:
        vectors = info.config.params.vectors
        actual_size = getattr(vectors, "size", None)
        actual_distance = str(getattr(vectors, "distance", "")).lower()
        if actual_size != self._dimension:
            raise RuntimeError(
                "Qdrant collection vector size mismatch: "
                f"expected {self._dimension}, got {actual_size}"
            )
        if "cosine" not in actual_distance:
            raise RuntimeError(
                "Qdrant collection distance mismatch: "
                f"expected Cosine, got {actual_distance}"
            )

    @staticmethod
    def _document_filter(
        document_id: str,
        version: int | None = None,
    ) -> Filter:
        must = [
            FieldCondition(
                key="document_id",
                match=MatchValue(value=document_id),
            )
        ]
        if version is not None:
            must.append(
                FieldCondition(
                    key="index_version",
                    match=MatchValue(value=version),
                )
            )
        return Filter(must=must)

    @staticmethod
    def _build_filter(filters: SearchFilters) -> Filter:
        must = [
            FieldCondition(
                key="active",
                match=MatchValue(value=True),
            )
        ]
        if filters.owner_id:
            must.append(
                FieldCondition(
                    key="owner_id",
                    match=MatchValue(value=filters.owner_id),
                )
            )
        if filters.kb_ids:
            must.append(
                FieldCondition(
                    key="kb_id",
                    match=MatchAny(any=filters.kb_ids),
                )
            )
        return Filter(must=must)

    @staticmethod
    def _point_id(value: str) -> str:
        return str(uuid5(NAMESPACE_URL, value))


def register(registry, _key_fn) -> None:
    registry.register(MemoryStore.name, MemoryStore)
    registry.register(QdrantStore.name, QdrantStore)
