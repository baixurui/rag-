from __future__ import annotations

from dataclasses import dataclass
from typing import Any

import httpx

from app.clients.concurrency import AsyncConcurrencyGate


@dataclass
class Reranked:
    index: int
    score: float
    text: str


class RerankerClient:
    backend = "vllm"

    def __init__(
        self,
        base_url: str,
        model: str,
        api_key: str = "",
        timeout: int = 30,
        client: Any | None = None,
        concurrency: int = 2,
    ) -> None:
        self.base_url = base_url.rstrip("/")
        self.model = model
        self.api_key = api_key
        self.timeout = timeout
        self._client = client
        self._gate = AsyncConcurrencyGate(concurrency)

    async def rerank(self, query: str, documents: list[str]) -> list[Reranked]:
        if not documents:
            return []
        async with self._gate.slot():
            if self._client is not None:
                return await self._request(self._client, query, documents)
            async with httpx.AsyncClient(timeout=self.timeout) as client:
                return await self._request(client, query, documents)

    async def _request(
        self,
        client: Any,
        query: str,
        documents: list[str],
    ) -> list[Reranked]:
        headers = {"Content-Type": "application/json"}
        if self.api_key:
            headers["Authorization"] = f"Bearer {self.api_key}"
        response = await client.post(
            f"{self.base_url}/v1/rerank",
            json={
                "model": self.model,
                "query": query,
                "documents": documents,
            },
            headers=headers,
        )
        response.raise_for_status()
        results = []
        for item in response.json().get("results", []):
            index = int(item["index"])
            if 0 <= index < len(documents):
                results.append(
                    Reranked(
                        index=index,
                        score=float(item["score"]),
                        text=documents[index],
                    )
                )
        return results


class MockRerankerClient:
    backend = "mock"

    def __init__(self, **kwargs: Any) -> None:
        pass

    async def rerank(self, query: str, documents: list[str]) -> list[Reranked]:
        return [Reranked(index=i, score=1.0 / (i + 1), text=doc) for i, doc in enumerate(documents)]


def register(registry, _key_fn) -> None:
    registry.register(RerankerClient.backend, RerankerClient)
    registry.register(MockRerankerClient.backend, MockRerankerClient)
