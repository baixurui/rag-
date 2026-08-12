from __future__ import annotations

import asyncio
from dataclasses import dataclass
from typing import Any


@dataclass(frozen=True)
class ChunkingResult:
    candidates: list[Any]
    strategy: str
    strategy_version: str
    metrics: dict[str, Any]


def split_document(
    chunker_cls: Any,
    settings: Any,
    text: str,
    filename: str,
    knowledge_base_name: str,
    parser_metadata: dict[str, Any] | None = None,
) -> ChunkingResult:
    from_settings = getattr(chunker_cls, "from_settings", None)
    chunker = from_settings(settings) if from_settings is not None else chunker_cls()
    candidates = chunker.split(text, filename, knowledge_base_name)
    return _build_result(chunker, chunker_cls, candidates, parser_metadata)


def _validate_and_measure(
    candidates: list[Any],
    strategy: str,
    strategy_version: str,
    config: dict[str, Any],
) -> dict[str, Any]:
    if not candidates:
        raise ValueError("Chunker produced no chunks")

    parents = [candidate for candidate in candidates if getattr(candidate, "is_parent", False)]
    children = [candidate for candidate in candidates if not getattr(candidate, "is_parent", False)]
    if not children:
        raise ValueError("Chunker produced no retrievable child chunks")

    if strategy in {"parent_child", "v4_plus"}:
        if not parents:
            raise ValueError("Parent-child chunker produced no parent chunks")
        parent_ids = [str(getattr(parent, "parent_id", "")) for parent in parents]
        parent_id_set = set(parent_ids)
        if any(not parent_id for parent_id in parent_ids):
            raise ValueError("Parent chunk is missing parent_id")
        if len(parent_ids) != len(set(parent_ids)):
            raise ValueError("Parent chunk IDs are not unique")
        missing = [
            str(getattr(child, "parent_id", ""))
            for child in children
            if str(getattr(child, "parent_id", "")) not in parent_id_set
        ]
        if missing:
            raise ValueError("Child chunk points to a missing parent")

    token_counts = [int(getattr(candidate, "token_count", 0)) for candidate in candidates]
    parent_counts = [int(getattr(parent, "token_count", 0)) for parent in parents]
    child_counts = [int(getattr(child, "token_count", 0)) for child in children]
    _enforce_limit(parent_counts, config.get("parent_max_tokens"), "Parent")
    _enforce_limit(child_counts, config.get("child_max_tokens"), "Child")

    return {
        "strategy": strategy,
        "strategy_version": strategy_version,
        "config": config,
        "total_count": len(candidates),
        "parent_count": len(parents),
        "child_count": len(children),
        "min_tokens": min(token_counts),
        "max_tokens": max(token_counts),
        "average_tokens": round(sum(token_counts) / len(token_counts), 2),
        "parent_max_tokens": max(parent_counts, default=0),
        "child_max_tokens": max(child_counts, default=0),
    }


def _enforce_limit(counts: list[int], configured_limit: Any, label: str) -> None:
    if configured_limit is None or not counts:
        return
    actual = max(counts)
    limit = int(configured_limit)
    if actual > limit:
        raise ValueError(f"{label} chunk exceeds hard limit: {actual} > {limit}")


def _build_result(
    chunker: Any,
    chunker_cls: Any,
    candidates: list[Any],
    parser_metadata: dict[str, Any] | None,
) -> ChunkingResult:
    strategy = str(getattr(chunker, "name", chunker_cls.__name__))
    strategy_version = str(getattr(chunker, "strategy_version", strategy))
    config_snapshot = getattr(chunker, "config_snapshot", None)
    config = config_snapshot() if config_snapshot is not None else {}
    metrics = _validate_and_measure(candidates, strategy, strategy_version, config)
    extra_metrics = getattr(chunker, "extra_metrics", None)
    if extra_metrics is not None:
        metrics.update(extra_metrics())
    if parser_metadata:
        safe_metadata = dict(parser_metadata)
        metrics["parser_metadata"] = safe_metadata
        metrics["case_tables_linearized"] = int(
            safe_metadata.get("case_tables_linearized", 0)
        )
    return ChunkingResult(
        candidates=candidates,
        strategy=strategy,
        strategy_version=strategy_version,
        metrics=metrics,
    )


async def split_document_async(
    chunker_cls: Any,
    settings: Any,
    text: str,
    filename: str,
    knowledge_base_name: str,
    *,
    parser_metadata: dict[str, Any] | None = None,
    semantic_embedder: Any | None = None,
) -> ChunkingResult:
    from_settings = getattr(chunker_cls, "from_settings", None)
    chunker = from_settings(settings) if from_settings is not None else chunker_cls()
    split_async = getattr(chunker, "split_async", None)
    if split_async is None:
        candidates = await asyncio.to_thread(
            chunker.split,
            text,
            filename,
            knowledge_base_name,
        )
    else:
        candidates = await split_async(
            text,
            filename,
            knowledge_base_name,
            semantic_embedder=semantic_embedder,
        )
    return _build_result(chunker, chunker_cls, candidates, parser_metadata)
