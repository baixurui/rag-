import asyncio

import pytest

from app.clients.llm_client import LLMClient
from app.clients.reranker_client import RerankerClient


class _Response:
    def raise_for_status(self):
        return None

    def json(self):
        return {"results": [{"index": 0, "score": 0.9}]}


class _RerankerHttpClient:
    def __init__(self):
        self.active = 0
        self.maximum = 0

    async def post(self, *_args, **_kwargs):
        self.active += 1
        self.maximum = max(self.maximum, self.active)
        try:
            await asyncio.sleep(0.01)
            return _Response()
        finally:
            self.active -= 1


@pytest.mark.asyncio
async def test_reranker_uses_injected_client_with_bounded_concurrency():
    http_client = _RerankerHttpClient()
    client = RerankerClient(
        "http://reranker",
        "model",
        client=http_client,
        concurrency=2,
    )

    results = await asyncio.gather(
        *(client.rerank("query", [f"doc-{index}"]) for index in range(6))
    )

    assert all(result[0].score == 0.9 for result in results)
    assert http_client.maximum == 2


class _LLMStreamResponse:
    def __init__(self, client):
        self.client = client

    def raise_for_status(self):
        return None

    async def aiter_lines(self):
        await asyncio.sleep(0.01)
        yield 'data: {"choices":[{"delta":{"content":"answer"}}]}'
        yield "data: [DONE]"


class _LLMStreamContext:
    def __init__(self, client):
        self.client = client

    async def __aenter__(self):
        self.client.active += 1
        self.client.maximum = max(
            self.client.maximum,
            self.client.active,
        )
        return _LLMStreamResponse(self.client)

    async def __aexit__(self, exc_type, exc, tb):
        self.client.active -= 1
        return False


class _LLMHttpClient:
    def __init__(self):
        self.active = 0
        self.maximum = 0

    def stream(self, *_args, **_kwargs):
        return _LLMStreamContext(self)


@pytest.mark.asyncio
async def test_llm_uses_injected_client_with_bounded_concurrency():
    http_client = _LLMHttpClient()
    client = LLMClient(
        "http://llm",
        "model",
        client=http_client,
        concurrency=2,
    )

    async def collect():
        return [
            token
            async for token in client.stream(
                [{"role": "user", "content": "question"}],
                [],
            )
        ]

    results = await asyncio.gather(*(collect() for _ in range(6)))

    assert results == [["answer"]] * 6
    assert http_client.maximum == 2


def test_rag_components_cache_real_service_clients(monkeypatch):
    from app.core.config import get_settings
    from app.services import rag_components

    settings = get_settings()
    monkeypatch.setattr(settings, "rag_mode", "real")
    monkeypatch.setattr(settings, "rerank_enabled", True)
    monkeypatch.setattr(
        rag_components,
        "get_document_http_client",
        lambda: object(),
    )
    rag_components.reset_rag_components()

    assert rag_components.get_llm_client() is rag_components.get_llm_client()
    assert (
        rag_components.get_reranker_client()
        is rag_components.get_reranker_client()
    )
