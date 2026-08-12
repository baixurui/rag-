import asyncio

import httpx
from fastapi.testclient import TestClient

from app.main import _check_http, _mask_url, app


def test_mask_url_hides_redis_password() -> None:
    masked = _mask_url("redis://user:secret@example.com:6379/0")

    assert "secret" not in masked
    assert "***" in masked
    assert "example.com" in masked


def test_check_http_falls_back_to_health_endpoint(monkeypatch) -> None:
    requested_urls = []

    class FakeAsyncClient:
        def __init__(self, timeout: int):
            self.timeout = timeout

        async def __aenter__(self):
            return self

        async def __aexit__(self, exc_type, exc, tb):
            return False

        async def get(self, url: str):
            requested_urls.append(url)
            status_code = 404 if url.endswith("/v1/models") else 200
            return httpx.Response(status_code)

    monkeypatch.setattr(httpx, "AsyncClient", FakeAsyncClient)

    result = asyncio.run(_check_http("embedding", "http://model.local", "/v1/models", fallback_path="/health"))

    assert requested_urls == ["http://model.local/v1/models", "http://model.local/health"]
    assert result == {"status": "ok", "detail": "http://model.local/health"}


def test_health_dependencies_returns_expected_shape() -> None:
    client = TestClient(app)

    response = client.get("/health/dependencies")

    assert response.status_code == 200
    body = response.json()
    assert body["status"] in {"ok", "degraded"}
    assert set(body["dependencies"]) == {"database", "redis", "qdrant", "llm", "embedding", "reranker"}
    for item in body["dependencies"].values():
        assert set(item) == {"status", "detail"}
        assert item["status"] in {"ok", "skipped", "error"}
