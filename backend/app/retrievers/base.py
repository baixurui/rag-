from __future__ import annotations

from dataclasses import dataclass
from typing import Protocol, runtime_checkable


@dataclass
class RetrievedChunk:
    document_id: str
    chunk_id: str
    content: str
    context_text: str
    score: float = 0.0


@runtime_checkable
class Retriever(Protocol):
    async def retrieve(
        self,
        query: str,
        kb_ids: list[str],
        owner_id: str | None = None,
        history: list[dict[str, str]] | None = None,
    ) -> list[RetrievedChunk]: ...
