from __future__ import annotations

from typing import Any

import httpx

from app.clients.concurrency import AsyncConcurrencyGate


class EmbeddingClient:
    backend = "vllm"

    def __init__(
        self,
        base_url: str,
        model: str,
        api_key: str = "",
        timeout: int = 30,
        client: Any | None = None,
        concurrency: int = 1,
    ) -> None:
        self.base_url = base_url.rstrip("/")
        self.model = model
        self.api_key = api_key
        self.timeout = timeout
        self._client = client
        self._gate = AsyncConcurrencyGate(concurrency)

    async def embed(self, texts: list[str]) -> list[list[float]]:
        if not texts:
            return []
        async with self._gate.slot():
            if self._client is not None:
                return await self._request(self._client, texts)
            async with httpx.AsyncClient(timeout=self.timeout) as client:
                return await self._request(client, texts)

    async def _request(
        self,
        client: Any,
        texts: list[str],
    ) -> list[list[float]]:
        headers = {"Content-Type": "application/json"}
        if self.api_key:
            headers["Authorization"] = f"Bearer {self.api_key}"
        response = await client.post(
            f"{self.base_url}/v1/embeddings",
            json={"model": self.model, "input": texts},
            headers=headers,
        )
        response.raise_for_status()
        data = sorted(
            response.json()["data"],
            key=lambda item: item.get("index", 0),
        )
        vectors = [item["embedding"] for item in data]
        if len(vectors) != len(texts):
            raise RuntimeError(
                f"Embedding count mismatch: expected={len(texts)}, "
                f"got={len(vectors)}"
            )
        return vectors


class MockEmbeddingClient:
    backend = "mock"

    def __init__(self, **kwargs: Any) -> None:
        pass

    async def embed(self, texts: list[str]) -> list[list[float]]:
        return [[float(len(t))] for t in texts]


def register(registry, _key_fn) -> None:
    registry.register(EmbeddingClient.backend, EmbeddingClient)
    registry.register(MockEmbeddingClient.backend, MockEmbeddingClient)
