from __future__ import annotations

from dataclasses import dataclass
from typing import Protocol, runtime_checkable


@dataclass
class VectorChunk:
    id: str
    owner_id: str
    kb_id: str
    document_id: str
    content: str
    vector: list[float]
    chunk_id: str | None = None
    parent_id: str = ""
    is_parent: bool = False
    index_version: int = 0
    score: float = 0.0


@dataclass
class SearchFilters:
    owner_id: str | None = None
    kb_ids: list[str] | None = None


@runtime_checkable
class Store(Protocol):
    name: str

    async def ensure_ready(self) -> None: ...
    async def upsert(self, chunks: list[VectorChunk]) -> None: ...
    async def activate_document_version(
        self,
        document_id: str,
        version: int,
    ) -> None: ...
    async def search(
        self,
        query_vector: list[float],
        filters: SearchFilters,
        top_k: int,
    ) -> list[VectorChunk]: ...
    async def remove_document(self, document_id: str) -> None: ...
    async def close(self) -> None: ...
