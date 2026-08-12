from __future__ import annotations

from collections.abc import Callable
from typing import Any

from app.clients.embedding_client import EmbeddingClient, MockEmbeddingClient
from app.clients.llm_client import LLMClient, MockLLMClient
from app.clients.reranker_client import MockRerankerClient, RerankerClient
from app.core.config import get_settings
from app.registries import llm_registry
from app.retrievers.hybrid_retriever import HybridRetriever
from app.services.document_pipeline import (
    get_document_http_client,
    get_document_vector_store,
)
from app.services.query_rewriter import PROMPT_VERSION, QueryRewriter


_component_cache: dict[tuple, Any] = {}


def _cached(key: tuple, factory: Callable[[], Any]):
    component = _component_cache.get(key)
    if component is None:
        component = factory()
        _component_cache[key] = component
    return component


def reset_rag_components() -> None:
    _component_cache.clear()


def get_embedding_client():
    settings = get_settings()
    if settings.rag_mode == "mock":
        return _cached(("embedding", "mock"), MockEmbeddingClient)
    key = (
        "embedding",
        "real",
        settings.vllm_embedding_base_url,
        settings.vllm_embedding_model,
        settings.vllm_api_key,
        settings.embedding_concurrency,
    )
    return _cached(
        key,
        lambda: EmbeddingClient(
            base_url=settings.vllm_embedding_base_url,
            model=settings.vllm_embedding_model,
            api_key=settings.vllm_api_key,
            client=get_document_http_client(),
            concurrency=settings.embedding_concurrency,
        ),
    )


def get_reranker_client():
    settings = get_settings()
    if not settings.rerank_enabled or settings.rag_mode == "mock":
        return _cached(("reranker", "mock"), MockRerankerClient)
    key = (
        "reranker",
        "real",
        settings.vllm_reranker_base_url,
        settings.vllm_reranker_model,
        settings.vllm_api_key,
        settings.rerank_concurrency,
    )
    return _cached(
        key,
        lambda: RerankerClient(
            base_url=settings.vllm_reranker_base_url,
            model=settings.vllm_reranker_model,
            api_key=settings.vllm_api_key,
            client=get_document_http_client(),
            concurrency=settings.rerank_concurrency,
        ),
    )


def get_llm_client():
    settings = get_settings()
    if settings.rag_mode == "mock":
        return _cached(("llm", "mock"), MockLLMClient)
    key = (
        "llm",
        "real",
        settings.vllm_llm_base_url,
        settings.vllm_llm_model,
        settings.vllm_api_key,
        settings.llm_request_concurrency,
    )

    def create():
        llm_cls = llm_registry.get("vllm") or LLMClient
        return llm_cls(
            base_url=settings.vllm_llm_base_url,
            model=settings.vllm_llm_model,
            api_key=settings.vllm_api_key,
            client=get_document_http_client(),
            concurrency=settings.llm_request_concurrency,
        )

    return _cached(key, create)


def get_vector_store():
    return get_document_vector_store()


def get_retriever():
    query_rewriter = _cached(
        ("query_rewriter", PROMPT_VERSION),
        lambda: QueryRewriter(get_llm_client()),
    )
    return HybridRetriever(
        embedding_client=get_embedding_client(),
        reranker_client=get_reranker_client(),
        vector_store=get_vector_store(),
        query_rewriter=query_rewriter,
    )
