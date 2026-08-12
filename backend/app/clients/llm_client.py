from __future__ import annotations

from collections.abc import AsyncIterable
import json
import logging
import re
from typing import Any

import httpx

from app.clients.concurrency import AsyncConcurrencyGate

logger = logging.getLogger(__name__)


_CONTEXT_OVERFLOW_RE = re.compile(
    rb"maximum context length is (\d+) tokens.*?prompt contains at least (\d+) input tokens",
    flags=re.IGNORECASE | re.DOTALL,
)
_CONTEXT_SAFETY_MARGIN = 32


def _context_overflow_budget(error_body: bytes, current_budget: int) -> int | None:
    match = _CONTEXT_OVERFLOW_RE.search(error_body)
    if match is None:
        return None
    max_context, input_tokens = map(int, match.groups())
    reduced = max_context - input_tokens - _CONTEXT_SAFETY_MARGIN
    reduced = min(
        reduced,
        max(current_budget // 2, 1),
    )
    if reduced <= 0 or reduced >= current_budget:
        return None
    return reduced


class LLMClient:
    backend = "vllm"
    max_completion_tokens = 1024

    def __init__(
        self,
        base_url: str,
        model: str,
        api_key: str = "",
        timeout: int = 120,
        client: Any | None = None,
        concurrency: int = 4,
    ) -> None:
        self.base_url = base_url.rstrip("/")
        self.model = model
        self.api_key = api_key
        self.timeout = timeout
        self._client = client
        self._gate = AsyncConcurrencyGate(concurrency)

    async def stream(
        self,
        messages: list[dict[str, str]],
        context: list[Any],
    ) -> AsyncIterable[str]:
        del context
        async with self._gate.slot():
            if self._client is not None:
                async for token in self._stream_with_client(
                    self._client,
                    messages,
                ):
                    yield token
                return
            async with httpx.AsyncClient(timeout=self.timeout) as client:
                async for token in self._stream_with_client(client, messages):
                    yield token

    async def _stream_with_client(
        self,
        client: Any,
        messages: list[dict[str, str]],
        *,
        max_tokens: int | None = None,
        allow_context_retry: bool = True,
    ) -> AsyncIterable[str]:
        headers = {"Content-Type": "application/json"}
        if self.api_key:
            headers["Authorization"] = f"Bearer {self.api_key}"
        completion_budget = max_tokens or self.max_completion_tokens
        payload = {
            "model": self.model,
            "messages": messages,
            "temperature": 0.2,
            "max_tokens": completion_budget,
            "stream": True,
        }

        async with client.stream(
            "POST",
            f"{self.base_url}/v1/chat/completions",
            json=payload,
            headers=headers,
        ) as response:
            try:
                response.raise_for_status()
            except httpx.HTTPStatusError:
                error_body = await response.aread()
                reduced = _context_overflow_budget(
                    error_body,
                    completion_budget,
                )
                logger.warning(
                    "LLM request failed: status=%s body=%s",
                    response.status_code,
                    error_body[:1000].decode("utf-8", errors="replace"),
                )
                if allow_context_retry and reduced is not None:
                    logger.info(
                        "Retrying LLM context overflow with max_tokens=%s (was %s)",
                        reduced,
                        completion_budget,
                    )
                    async for token in self._stream_with_client(
                        client,
                        messages,
                        max_tokens=reduced,
                        allow_context_retry=False,
                    ):
                        yield token
                    return
                raise
            async for line in response.aiter_lines():
                if not line.startswith("data: "):
                    continue
                data = line[6:]
                if data == "[DONE]":
                    return
                try:
                    chunk = json.loads(data)
                    delta = chunk["choices"][0].get("delta", {})
                    if "content" in delta:
                        yield delta["content"]
                except (json.JSONDecodeError, KeyError, IndexError):
                    continue


class MockLLMClient:
    backend = "mock"

    def __init__(self, **kwargs: Any) -> None:
        pass

    async def stream(self, messages: list[dict[str, str]], context: list[Any]) -> AsyncIterable[str]:
        yield "这是基于知识库生成的回答。"


def register(registry, _key_fn) -> None:
    registry.register(LLMClient.backend, LLMClient)
    registry.register(MockLLMClient.backend, MockLLMClient)
