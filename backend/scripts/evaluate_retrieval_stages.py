"""Reproducible, leakage-aware evaluation for the three RAG retrieval stages.

The evaluator deliberately changes one variable at a time:

1. chunking: dense retrieval only, comparing chunk configurations;
2. hybrid retrieval: freeze the selected chunks, tune BM25 + weighted RRF;
3. query rewriting: freeze chunks and hybrid settings, compare raw, naive
   history concatenation, and the production QueryRewriter.

It never mutates the application database or Qdrant collection.  Raw ranked
results and aggregate metrics are written as JSON so every reported number is
traceable to an individual query.
"""

from __future__ import annotations

import argparse
import asyncio
from collections import Counter
from dataclasses import asdict, dataclass, field
from datetime import datetime, timezone
import json
import math
import os
from pathlib import Path
import re
import sqlite3
import sys
import time
from typing import Any, Iterable

import httpx
import numpy as np


PROJECT_ROOT = Path(__file__).resolve().parents[2]
BACKEND_ROOT = PROJECT_ROOT / "backend"
if str(BACKEND_ROOT) not in sys.path:
    sys.path.insert(0, str(BACKEND_ROOT))

from app.chunking.parent_child_chunker import ParentChildChunker, PcChunk  # noqa: E402
from app.chunking.v4_plus_chunker import V4PlusChunker  # noqa: E402
from app.clients.llm_client import LLMClient  # noqa: E402
from app.core.config import get_settings  # noqa: E402
from app.parsers.structured_office_parser import StructuredOfficeParser  # noqa: E402
from app.retrievers.hybrid_retriever import lexical_terms  # noqa: E402
from app.services.query_rewriter import QueryRewriter, RewrittenQuery  # noqa: E402


_TITLE_RE = re.compile(r"^\s*文档标题[：:]\s*(.+?)\s*$", re.MULTILINE)
_TYPE_RE = re.compile(r"^\s*问题类型[：:].*$", re.MULTILINE)
_IDENTIFIER_RE = re.compile(
    r"[A-Za-z]{1,10}[\s/_-]?\d{1,6}(?:[A-Za-z0-9/_().&-]*)|"
    r"\b\d+(?:\.\d+)?(?:%|°C|℃|mm|cm|m|kg|kV|MPa|CBM/H|G)?\b",
    re.IGNORECASE,
)


@dataclass(frozen=True)
class EvalCase:
    case_id: str
    split: str
    question: str
    expected_answer: str
    expected_source: str
    history: list[dict[str, str]] = field(default_factory=list)
    expected_standalone_query: str = ""


@dataclass(frozen=True)
class SourceDocument:
    key: str
    filename: str
    text: str
    parsed_text_path: str
    override_reason: str = ""


@dataclass
class IndexedParent:
    key: str
    document_key: str
    filename: str
    content: str
    context_text: str
    token_count: int
    vector: np.ndarray | None = None


@dataclass
class IndexedChild:
    key: str
    parent_key: str
    document_key: str
    filename: str
    content: str
    context_text: str
    token_count: int
    vector: np.ndarray | None = None
    terms: list[str] = field(default_factory=list)
    term_counts: Counter[str] = field(default_factory=Counter)


@dataclass
class ChunkIndex:
    name: str
    config: dict[str, Any]
    parents: list[IndexedParent]
    children: list[IndexedChild]
    metrics: dict[str, Any]
    parent_by_key: dict[str, IndexedParent] = field(init=False)
    child_matrix: np.ndarray = field(init=False)
    parent_matrix: np.ndarray = field(init=False)
    document_frequency: Counter[str] = field(init=False)
    average_document_length: float = field(init=False)

    def __post_init__(self) -> None:
        self.parent_by_key = {parent.key: parent for parent in self.parents}
        self.child_matrix = _matrix([child.vector for child in self.children])
        self.parent_matrix = _matrix([parent.vector for parent in self.parents])
        for child in self.children:
            child.terms = lexical_terms(child.context_text or child.content)
            child.term_counts = Counter(child.terms)
        self.document_frequency = Counter(
            term for child in self.children for term in set(child.terms)
        )
        self.average_document_length = (
            sum(len(child.terms) for child in self.children) / len(self.children)
            if self.children
            else 0.0
        )


def _matrix(vectors: Iterable[np.ndarray | None]) -> np.ndarray:
    present = [vector for vector in vectors if vector is not None]
    if not present:
        return np.empty((0, 0), dtype=np.float32)
    return np.stack(present).astype(np.float32, copy=False)


def _normalize_vector(vector: list[float] | np.ndarray) -> np.ndarray:
    value = np.asarray(vector, dtype=np.float32)
    norm = float(np.linalg.norm(value))
    return value / norm if norm else value


def normalize_source(value: str) -> str:
    stem = Path((value or "").strip()).stem.casefold()
    return "".join(character for character in stem if character.isalnum())


def source_matches(expected: str, actual: str) -> bool:
    left = normalize_source(expected)
    right = normalize_source(actual)
    return bool(left and right) and (left == right or left in right or right in left)


def extract_question(raw_input: str) -> str:
    blocks = [block.strip() for block in raw_input.split("\n\n") if block.strip()]
    if blocks:
        return blocks[-1]
    without_metadata = _TYPE_RE.sub("", _TITLE_RE.sub("", raw_input))
    return without_metadata.strip()


def extract_source(raw_input: str) -> str:
    match = _TITLE_RE.search(raw_input)
    if match is None:
        raise ValueError(f"test row is missing 文档标题: {raw_input[:120]!r}")
    return match.group(1).strip()


def load_qa_cases(path: Path, split: str) -> list[EvalCase]:
    rows = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(rows, list) or not rows:
        raise ValueError(f"dataset must be a non-empty JSON list: {path}")
    cases: list[EvalCase] = []
    for index, row in enumerate(rows, 1):
        raw_input = str(row.get("input") or "")
        question = extract_question(raw_input)
        cases.append(
            EvalCase(
                case_id=f"{split}-{index:03d}",
                split=split,
                question=question,
                expected_answer=str(row.get("output") or ""),
                expected_source=extract_source(raw_input),
                expected_standalone_query=question,
            )
        )
    return cases


def load_rewrite_cases(path: Path) -> list[EvalCase]:
    rows = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(rows, list) or not rows:
        raise ValueError(f"rewrite dataset must be a non-empty JSON list: {path}")
    cases: list[EvalCase] = []
    for index, row in enumerate(rows, 1):
        cases.append(
            EvalCase(
                case_id=str(row.get("id") or f"rewrite-{index:03d}"),
                split=str(row.get("split") or "test"),
                question=str(row.get("current_query") or "").strip(),
                expected_answer=str(row.get("expected_answer") or ""),
                expected_source=str(row.get("expected_source") or "").strip(),
                history=list(row.get("history") or []),
                expected_standalone_query=str(
                    row.get("expected_standalone_query") or ""
                ).strip(),
            )
        )
    return cases


def _resolve_path(value: str | Path) -> Path:
    path = Path(value)
    return path if path.is_absolute() else PROJECT_ROOT / path


def _load_override_text(path: Path) -> str:
    if path.suffix.casefold() in {".doc", ".docx"}:
        content_type = (
            "application/vnd.openxmlformats-officedocument.wordprocessingml.document"
            if path.suffix.casefold() == ".docx"
            else "application/msword"
        )
        return StructuredOfficeParser().parse(str(path), content_type).text
    return path.read_text(encoding="utf-8")


def load_documents(
    database: Path,
    kb_name: str,
    overrides_path: Path | None,
) -> tuple[list[SourceDocument], list[dict[str, Any]]]:
    overrides: dict[str, Any] = {}
    if overrides_path is not None and overrides_path.exists():
        payload = json.loads(overrides_path.read_text(encoding="utf-8"))
        overrides = {
            normalize_source(key): value
            for key, value in dict(payload.get("documents") or payload).items()
        }

    connection = sqlite3.connect(database)
    connection.row_factory = sqlite3.Row
    try:
        rows = connection.execute(
            """
            SELECT d.filename, d.parsed_text_path
            FROM documents AS d
            JOIN knowledge_bases AS k ON k.id = d.kb_id
            WHERE k.name = ? AND d.parse_status = 'READY'
            ORDER BY d.filename
            """,
            (kb_name,),
        ).fetchall()
    finally:
        connection.close()

    documents: list[SourceDocument] = []
    applied: list[dict[str, Any]] = []
    for row in rows:
        filename = str(row["filename"])
        key = normalize_source(filename)
        parsed_path = Path(str(row["parsed_text_path"]))
        override = overrides.get(key)
        reason = ""
        if override:
            if isinstance(override, str):
                override_path = _resolve_path(override)
            else:
                override_path = _resolve_path(str(override["path"]))
                reason = str(override.get("reason") or "")
            text = _load_override_text(override_path)
            applied.append(
                {
                    "filename": filename,
                    "replacement": str(override_path),
                    "reason": reason,
                    "original_chars": parsed_path.stat().st_size,
                    "replacement_chars": len(text),
                }
            )
        else:
            text = parsed_path.read_text(encoding="utf-8", errors="replace")
        documents.append(
            SourceDocument(
                key=key,
                filename=filename,
                text=text,
                parsed_text_path=str(parsed_path),
                override_reason=reason,
            )
        )
    if not documents:
        raise RuntimeError(f"no READY documents found in knowledge base {kb_name!r}")
    return documents, applied


def validate_sources(cases: list[EvalCase], documents: list[SourceDocument]) -> None:
    filenames = [document.filename for document in documents]
    missing = [
        {"case_id": case.case_id, "source": case.expected_source}
        for case in cases
        if not any(source_matches(case.expected_source, name) for name in filenames)
    ]
    if missing:
        raise ValueError(f"expected sources missing from knowledge base: {missing}")


class EmbeddingGateway:
    def __init__(
        self,
        base_url: str,
        model: str,
        *,
        batch_size: int = 16,
        timeout: float = 300.0,
    ) -> None:
        self.base_url = base_url.rstrip("/")
        self.model = model
        self.batch_size = batch_size
        self.client = httpx.AsyncClient(timeout=timeout)
        self.cache: dict[str, np.ndarray] = {}
        self.requests = 0
        self.embedded_texts = 0

    async def close(self) -> None:
        await self.client.aclose()

    async def embed(self, texts: list[str]) -> list[np.ndarray]:
        missing = list(dict.fromkeys(text for text in texts if text not in self.cache))
        for offset in range(0, len(missing), self.batch_size):
            batch = missing[offset : offset + self.batch_size]
            response = await self.client.post(
                f"{self.base_url}/v1/embeddings",
                json={"model": self.model, "input": batch},
            )
            response.raise_for_status()
            data = sorted(response.json()["data"], key=lambda item: item.get("index", 0))
            vectors = [item["embedding"] for item in data]
            if len(vectors) != len(batch):
                raise RuntimeError(
                    f"embedding response mismatch: {len(vectors)} != {len(batch)}"
                )
            for text, vector in zip(batch, vectors, strict=True):
                self.cache[text] = _normalize_vector(vector)
            self.requests += 1
            self.embedded_texts += len(batch)
        return [self.cache[text] for text in texts]


class RerankGateway:
    def __init__(
        self,
        base_url: str,
        model: str,
        *,
        concurrency: int = 2,
        timeout: float = 300.0,
    ) -> None:
        self.base_url = base_url.rstrip("/")
        self.model = model
        self.client = httpx.AsyncClient(timeout=timeout)
        self.semaphore = asyncio.Semaphore(concurrency)
        self.requests = 0

    async def close(self) -> None:
        await self.client.aclose()

    async def rerank(
        self,
        query: str,
        parents: list[IndexedParent],
    ) -> list[tuple[IndexedParent, float]]:
        if not parents:
            return []
        async with self.semaphore:
            response = await self.client.post(
                f"{self.base_url}/v1/rerank",
                json={
                    "model": self.model,
                    "query": query,
                    "documents": [parent.context_text for parent in parents],
                },
            )
            response.raise_for_status()
            self.requests += 1
        ranked: list[tuple[IndexedParent, float]] = []
        for item in response.json().get("results", []):
            index = int(item["index"])
            if 0 <= index < len(parents):
                ranked.append((parents[index], float(item["score"])))
        return ranked


def chunk_configurations() -> dict[str, dict[str, Any]]:
    settings = get_settings()
    parent = {
        "parent_min_tokens": settings.parent_chunk_min_tokens,
        "parent_target_tokens": settings.parent_chunk_target_tokens,
        "parent_max_tokens": settings.parent_chunk_max_tokens,
    }
    current_child = {
        "child_min_tokens": settings.child_chunk_min_tokens,
        "child_target_tokens": settings.child_chunk_target_tokens,
        "child_max_tokens": settings.child_chunk_max_tokens,
        "child_overlap_tokens": settings.child_chunk_overlap_tokens,
    }
    current_semantic = {
        "semantic_unit_target_tokens": settings.semantic_unit_target_tokens,
        "semantic_unit_max_tokens": settings.semantic_unit_max_tokens,
        "semantic_max_units": max(settings.semantic_max_units, 512),
        "semantic_similarity_threshold": settings.semantic_similarity_threshold,
    }
    return {
        "parent_child_current": {
            "kind": "parent_child",
            **parent,
            **current_child,
        },
        "v4_current": {
            "kind": "v4_plus",
            **parent,
            **current_child,
            **current_semantic,
        },
        "v4_compact": {
            "kind": "v4_plus",
            "parent_min_tokens": 280,
            "parent_target_tokens": 760,
            "parent_max_tokens": 1100,
            "child_min_tokens": 72,
            "child_target_tokens": 176,
            "child_max_tokens": 288,
            "child_overlap_tokens": 40,
            "semantic_unit_target_tokens": 48,
            "semantic_unit_max_tokens": 72,
            "semantic_max_units": 512,
            "semantic_similarity_threshold": 0.72,
        },
        "v4_balanced": {
            "kind": "v4_plus",
            "parent_min_tokens": 320,
            "parent_target_tokens": 840,
            "parent_max_tokens": 1200,
            "child_min_tokens": 96,
            "child_target_tokens": 216,
            "child_max_tokens": 320,
            "child_overlap_tokens": 48,
            "semantic_unit_target_tokens": 56,
            "semantic_unit_max_tokens": 80,
            "semantic_max_units": 512,
            "semantic_similarity_threshold": 0.74,
        },
        "v4_wide": {
            "kind": "v4_plus",
            **parent,
            "child_min_tokens": 140,
            "child_target_tokens": 300,
            "child_max_tokens": 440,
            "child_overlap_tokens": 56,
            "semantic_unit_target_tokens": 80,
            "semantic_unit_max_tokens": 112,
            "semantic_max_units": 512,
            "semantic_similarity_threshold": 0.72,
        },
    }


def _build_chunker(config: dict[str, Any]) -> ParentChildChunker:
    settings = get_settings()
    values = dict(config)
    kind = values.pop("kind")
    values["tokenizer_path"] = settings.chunk_tokenizer_path
    if kind == "parent_child":
        return ParentChildChunker(**values)
    if kind == "v4_plus":
        return V4PlusChunker(**values)
    raise ValueError(f"unknown chunker kind: {kind}")


async def build_chunk_index(
    name: str,
    config: dict[str, Any],
    documents: list[SourceDocument],
    embedder: EmbeddingGateway,
    kb_name: str,
) -> ChunkIndex:
    started = time.perf_counter()
    parents: list[IndexedParent] = []
    children: list[IndexedChild] = []
    semantic_metrics: list[dict[str, Any]] = []
    for document in documents:
        chunker = _build_chunker(config)
        if isinstance(chunker, V4PlusChunker):
            async def semantic_embedder(texts: list[str]) -> list[list[float]]:
                vectors = await embedder.embed(texts)
                return [vector.tolist() for vector in vectors]

            candidates = await chunker.split_async(
                document.text,
                document.filename,
                kb_name,
                semantic_embedder=semantic_embedder,
            )
            semantic_metrics.append(
                {"filename": document.filename, **chunker.extra_metrics()}
            )
        else:
            candidates = chunker.split(document.text, document.filename, kb_name)
        _append_candidates(document, candidates, parents, children)

    child_vectors = await embedder.embed([child.context_text for child in children])
    parent_vectors = await embedder.embed([parent.context_text for parent in parents])
    for child, vector in zip(children, child_vectors, strict=True):
        child.vector = vector
    for parent, vector in zip(parents, parent_vectors, strict=True):
        parent.vector = vector

    child_tokens = [child.token_count for child in children]
    parent_tokens = [parent.token_count for parent in parents]
    metrics = {
        "documents": len(documents),
        "parents": len(parents),
        "children": len(children),
        "children_per_document": round(len(children) / len(documents), 3),
        "child_tokens": _distribution(child_tokens),
        "parent_tokens": _distribution(parent_tokens),
        "undersized_children": sum(
            token_count < int(config["child_min_tokens"])
            for token_count in child_tokens
        ),
        "oversized_children": sum(
            token_count > int(config["child_max_tokens"])
            for token_count in child_tokens
        ),
        "semantic_boundaries": sum(
            int(item.get("semantic_boundaries") or 0) for item in semantic_metrics
        ),
        "semantic_fallback_documents": sum(
            bool(item.get("semantic_error")) for item in semantic_metrics
        ),
        "semantic_errors": [
            {"filename": item["filename"], "error": item.get("semantic_error")}
            for item in semantic_metrics
            if item.get("semantic_error")
        ],
        "build_seconds": round(time.perf_counter() - started, 3),
    }
    return ChunkIndex(name, dict(config), parents, children, metrics)


def _append_candidates(
    document: SourceDocument,
    candidates: list[PcChunk],
    parents: list[IndexedParent],
    children: list[IndexedChild],
) -> None:
    parent_keys: dict[str, str] = {}
    for candidate in candidates:
        if not candidate.is_parent:
            continue
        key = f"{document.key}:{candidate.parent_id}"
        parent_keys[candidate.parent_id] = key
        parents.append(
            IndexedParent(
                key=key,
                document_key=document.key,
                filename=document.filename,
                content=candidate.content,
                context_text=candidate.context_text,
                token_count=candidate.token_count,
            )
        )
    for candidate in candidates:
        if candidate.is_parent:
            continue
        parent_key = parent_keys.get(candidate.parent_id)
        if parent_key is None:
            raise RuntimeError(
                f"child points to missing parent: {document.filename}:{candidate.parent_id}"
            )
        children.append(
            IndexedChild(
                key=f"{document.key}:child:{candidate.chunk_index}",
                parent_key=parent_key,
                document_key=document.key,
                filename=document.filename,
                content=candidate.content,
                context_text=candidate.context_text,
                token_count=candidate.token_count,
            )
        )


def _distribution(values: list[int]) -> dict[str, float | int]:
    if not values:
        return {"min": 0, "p10": 0, "median": 0, "p90": 0, "max": 0, "mean": 0}
    array = np.asarray(values, dtype=np.float32)
    return {
        "min": int(array.min()),
        "p10": round(float(np.percentile(array, 10)), 3),
        "median": round(float(np.median(array)), 3),
        "p90": round(float(np.percentile(array, 90)), 3),
        "max": int(array.max()),
        "mean": round(float(array.mean()), 3),
    }


def dense_parent_ranking(
    index: ChunkIndex,
    query_vector: np.ndarray,
    *,
    child_top_k: int = 40,
) -> list[tuple[IndexedParent, float]]:
    if index.child_matrix.size == 0:
        return []
    scores = index.child_matrix @ query_vector
    count = min(max(child_top_k, 1), len(scores))
    if count == len(scores):
        positions = np.argsort(-scores)
    else:
        candidates = np.argpartition(-scores, count - 1)[:count]
        positions = candidates[np.argsort(-scores[candidates])]
    ranked: list[tuple[IndexedParent, float]] = []
    seen: set[str] = set()
    for position in positions:
        child = index.children[int(position)]
        if child.parent_key in seen:
            continue
        seen.add(child.parent_key)
        ranked.append((index.parent_by_key[child.parent_key], float(scores[position])))
    return ranked


def semantic_parent_ranks(
    index: ChunkIndex,
    query_vector: np.ndarray,
    child_top_k: int,
) -> dict[str, int]:
    return {
        parent.key: rank
        for rank, (parent, _score) in enumerate(
            dense_parent_ranking(index, query_vector, child_top_k=child_top_k),
            1,
        )
    }


def keyword_parent_ranks(
    index: ChunkIndex,
    query: str,
    child_top_k: int,
) -> dict[str, int]:
    terms = lexical_terms(query)
    if not terms:
        return {}
    term_counter = Counter(terms)
    exact_terms = [term for term in terms if any(character.isdigit() for character in term)]
    scored: list[tuple[int, float]] = []
    total = len(index.children)
    average_length = max(index.average_document_length, 1.0)
    for position, child in enumerate(index.children):
        length = len(child.terms) or 1
        score = 0.0
        for term, query_tf in term_counter.items():
            tf = child.term_counts.get(term, 0)
            if not tf:
                continue
            df = index.document_frequency[term]
            idf = math.log(1 + (total - df + 0.5) / (df + 0.5))
            score += idf * (
                (tf * 2.2)
                / (tf + 1.2 * (1 - 0.75 + 0.75 * length / average_length))
            )
            if query_tf > 1:
                score *= 1.0 + min(query_tf - 1, 2) * 0.05
        if exact_terms and all(term in child.term_counts for term in exact_terms):
            score += 2.0
        if score > 0:
            scored.append((position, score))
    scored.sort(key=lambda item: (-item[1], index.children[item[0]].key))
    ranks: dict[str, int] = {}
    for position, _score in scored[:child_top_k]:
        parent_key = index.children[position].parent_key
        if parent_key not in ranks:
            ranks[parent_key] = len(ranks) + 1
    return ranks


def fused_parent_ranking(
    index: ChunkIndex,
    semantic_ranks: dict[str, int],
    keyword_ranks: dict[str, int],
    *,
    semantic_weight: float,
    keyword_weight: float,
    rrf_k: int,
    limit: int = 40,
) -> list[tuple[IndexedParent, float]]:
    parent_keys = set(semantic_ranks) | set(keyword_ranks)
    scores = {
        key: (
            semantic_weight / (rrf_k + semantic_ranks[key])
            if key in semantic_ranks
            else 0.0
        )
        + (
            keyword_weight / (rrf_k + keyword_ranks[key])
            if key in keyword_ranks
            else 0.0
        )
        for key in parent_keys
    }
    ordered = sorted(scores.items(), key=lambda item: (-item[1], item[0]))[:limit]
    return [(index.parent_by_key[key], score) for key, score in ordered]


def _ranked_case_payload(
    case: EvalCase,
    ranked: list[tuple[IndexedParent, float]],
    *,
    answer_vector: np.ndarray | None = None,
    latency_seconds: float = 0.0,
    extra: dict[str, Any] | None = None,
) -> dict[str, Any]:
    document_order: list[str] = []
    for parent, _score in ranked:
        if parent.filename not in document_order:
            document_order.append(parent.filename)
    rank = next(
        (
            position
            for position, filename in enumerate(document_order, 1)
            if source_matches(case.expected_source, filename)
        ),
        None,
    )
    top3 = ranked[:3]
    support = 0.0
    if answer_vector is not None and top3:
        support = max(
            float(parent.vector @ answer_vector)
            for parent, _score in top3
            if parent.vector is not None
        )
    expected_top3_parents = sum(
        source_matches(case.expected_source, parent.filename)
        for parent, _score in top3
    )
    payload = {
        "case_id": case.case_id,
        "split": case.split,
        "question": case.question,
        "expected_source": case.expected_source,
        "document_rank": rank,
        "hit_at_1": bool(rank and rank <= 1),
        "hit_at_3": bool(rank and rank <= 3),
        "hit_at_5": bool(rank and rank <= 5),
        "hit_at_10": bool(rank and rank <= 10),
        "reciprocal_rank_at_10": (1.0 / rank if rank and rank <= 10 else 0.0),
        "ndcg_at_10": (1.0 / math.log2(rank + 1) if rank and rank <= 10 else 0.0),
        "top3_parent_precision": expected_top3_parents / 3.0,
        "answer_support_at_3": support,
        "latency_seconds": latency_seconds,
        "ranked_parents": [
            {
                "rank": position,
                "filename": parent.filename,
                "parent_key": parent.key,
                "score": round(float(score), 8),
                "preview": parent.content[:240],
            }
            for position, (parent, score) in enumerate(ranked[:10], 1)
        ],
    }
    if extra:
        payload.update(extra)
    return payload


def aggregate_results(results: list[dict[str, Any]]) -> dict[str, Any]:
    if not results:
        return {"cases": 0}
    numeric = (
        "hit_at_1",
        "hit_at_3",
        "hit_at_5",
        "hit_at_10",
        "reciprocal_rank_at_10",
        "ndcg_at_10",
        "top3_parent_precision",
        "answer_support_at_3",
        "latency_seconds",
    )
    summary: dict[str, Any] = {"cases": len(results)}
    for key in numeric:
        values = [float(result.get(key) or 0.0) for result in results]
        summary[key] = round(sum(values) / len(values), 6)
    summary["misses_at_10"] = sum(not result.get("hit_at_10") for result in results)
    return summary


async def evaluate_dense_config(
    index: ChunkIndex,
    cases: list[EvalCase],
    query_vectors: dict[str, np.ndarray],
    answer_vectors: dict[str, np.ndarray],
) -> dict[str, Any]:
    results: list[dict[str, Any]] = []
    for case in cases:
        started = time.perf_counter()
        ranked = dense_parent_ranking(index, query_vectors[case.case_id], child_top_k=40)
        results.append(
            _ranked_case_payload(
                case,
                ranked,
                answer_vector=answer_vectors.get(case.case_id),
                latency_seconds=time.perf_counter() - started,
            )
        )
    return {
        "config": index.config,
        "chunk_metrics": index.metrics,
        "summary_by_split": {
            split: aggregate_results([result for result in results if result["split"] == split])
            for split in sorted({case.split for case in cases})
        },
        "results": results,
    }


def _selection_key(summary: dict[str, Any]) -> tuple[float, ...]:
    return (
        float(summary.get("reciprocal_rank_at_10") or 0.0),
        float(summary.get("hit_at_1") or 0.0),
        float(summary.get("hit_at_3") or 0.0),
        float(summary.get("ndcg_at_10") or 0.0),
        float(summary.get("answer_support_at_3") or 0.0),
        -float(summary.get("latency_seconds") or 0.0),
    )


def select_chunk_config(chunk_report: dict[str, Any]) -> str:
    candidates = chunk_report["configurations"]
    selection_split = "val" if any(
        "val" in payload["summary_by_split"] for payload in candidates.values()
    ) else "train"
    return max(
        candidates,
        key=lambda name: _selection_key(
            candidates[name]["summary_by_split"][selection_split]
        ),
    )


def precompute_routes(
    index: ChunkIndex,
    cases: list[EvalCase],
    query_vectors: dict[str, np.ndarray],
    *,
    semantic_top_ks: Iterable[int],
    keyword_top_ks: Iterable[int],
) -> dict[str, dict[str, dict[int, dict[str, int]]]]:
    routes: dict[str, dict[str, dict[int, dict[str, int]]]] = {}
    for case in cases:
        routes[case.case_id] = {
            "semantic": {
                top_k: semantic_parent_ranks(index, query_vectors[case.case_id], top_k)
                for top_k in semantic_top_ks
            },
            "keyword": {
                top_k: keyword_parent_ranks(index, case.question, top_k)
                for top_k in keyword_top_ks
            },
        }
    return routes


def evaluate_hybrid_setting(
    index: ChunkIndex,
    cases: list[EvalCase],
    routes: dict[str, dict[str, dict[int, dict[str, int]]]],
    answer_vectors: dict[str, np.ndarray],
    setting: dict[str, Any],
) -> tuple[dict[str, dict[str, Any]], list[dict[str, Any]]]:
    results: list[dict[str, Any]] = []
    for case in cases:
        started = time.perf_counter()
        case_routes = routes[case.case_id]
        ranked = fused_parent_ranking(
            index,
            case_routes["semantic"][setting["semantic_top_k"]],
            case_routes["keyword"][setting["keyword_top_k"]],
            semantic_weight=setting["semantic_weight"],
            keyword_weight=setting["keyword_weight"],
            rrf_k=setting["rrf_k"],
        )
        results.append(
            _ranked_case_payload(
                case,
                ranked,
                answer_vector=answer_vectors.get(case.case_id),
                latency_seconds=time.perf_counter() - started,
            )
        )
    summaries = {
        split: aggregate_results([result for result in results if result["split"] == split])
        for split in sorted({case.split for case in cases})
    }
    return summaries, results


def tune_hybrid(
    index: ChunkIndex,
    cases: list[EvalCase],
    routes: dict[str, dict[str, dict[int, dict[str, int]]]],
    answer_vectors: dict[str, np.ndarray],
) -> tuple[dict[str, Any], list[dict[str, Any]]]:
    train_cases = [case for case in cases if case.split == "train"]
    if not train_cases:
        train_cases = cases
    best_setting: dict[str, Any] | None = None
    best_key: tuple[float, ...] | None = None
    leaderboard: list[dict[str, Any]] = []
    for semantic_top_k in (20, 40):
        for keyword_top_k in (20, 40, 60):
            for rrf_k in (10, 30, 60, 100):
                for keyword_ratio in (0.1, 0.25, 1 / 3, 0.5, 0.75, 1.0, 1.5, 2.0):
                    setting = {
                        "semantic_top_k": semantic_top_k,
                        "keyword_top_k": keyword_top_k,
                        "rrf_k": rrf_k,
                        "semantic_weight": 1.0,
                        "keyword_weight": round(keyword_ratio, 6),
                    }
                    summaries, _ = evaluate_hybrid_setting(
                        index, train_cases, routes, answer_vectors, setting
                    )
                    summary = summaries[train_cases[0].split]
                    key = _selection_key(summary)
                    leaderboard.append({"setting": setting, "summary": summary})
                    if best_key is None or key > best_key:
                        best_key = key
                        best_setting = setting
    if best_setting is None:
        raise RuntimeError("hybrid tuning produced no candidate")
    leaderboard.sort(key=lambda item: _selection_key(item["summary"]), reverse=True)
    return best_setting, leaderboard[:10]


async def rerank_results(
    index: ChunkIndex,
    cases: list[EvalCase],
    routes: dict[str, dict[str, dict[int, dict[str, int]]]],
    setting: dict[str, Any],
    answer_vectors: dict[str, np.ndarray],
    reranker: RerankGateway,
    *,
    label: str,
) -> dict[str, Any]:
    async def run(case: EvalCase) -> dict[str, Any]:
        started = time.perf_counter()
        case_routes = routes[case.case_id]
        candidates = fused_parent_ranking(
            index,
            case_routes["semantic"][setting["semantic_top_k"]],
            case_routes["keyword"][setting["keyword_top_k"]],
            semantic_weight=setting["semantic_weight"],
            keyword_weight=setting["keyword_weight"],
            rrf_k=setting["rrf_k"],
        )
        ranked = await reranker.rerank(case.question, [parent for parent, _ in candidates])
        return _ranked_case_payload(
            case,
            ranked,
            answer_vector=answer_vectors.get(case.case_id),
            latency_seconds=time.perf_counter() - started,
        )

    results = await asyncio.gather(*(run(case) for case in cases))
    return {
        "label": label,
        "setting": setting,
        "summary_by_split": {
            split: aggregate_results([result for result in results if result["split"] == split])
            for split in sorted({case.split for case in cases})
        },
        "results": results,
    }


async def rewrite_queries(
    cases: list[EvalCase],
    rewriter: QueryRewriter,
    *,
    concurrency: int = 2,
) -> dict[str, tuple[RewrittenQuery, float]]:
    semaphore = asyncio.Semaphore(concurrency)

    async def run(case: EvalCase) -> tuple[str, RewrittenQuery, float]:
        async with semaphore:
            started = time.perf_counter()
            rewritten = await rewriter.rewrite(case.question, history=case.history)
            return case.case_id, rewritten, time.perf_counter() - started

    rows = await asyncio.gather(*(run(case) for case in cases))
    return {case_id: (rewritten, elapsed) for case_id, rewritten, elapsed in rows}


async def evaluate_rewrite_variant(
    *,
    label: str,
    index: ChunkIndex,
    cases: list[EvalCase],
    embedder: EmbeddingGateway,
    reranker: RerankGateway,
    hybrid_setting: dict[str, Any],
    answer_vectors: dict[str, np.ndarray],
    rewrites: dict[str, tuple[RewrittenQuery, float]] | None = None,
) -> dict[str, Any]:
    route_inputs: dict[str, tuple[str, str, str, float, dict[str, Any]]] = {}
    for case in cases:
        if label == "raw_query":
            route_inputs[case.case_id] = (
                case.question,
                case.question,
                case.question,
                0.0,
                {"used_fallback": False, "rewrite_error": "", "keywords": []},
            )
        elif label == "history_concat":
            history_text = "\n".join(
                str(message.get("content") or "") for message in case.history
            )
            combined = "\n".join(part for part in (history_text, case.question) if part)
            route_inputs[case.case_id] = (
                combined,
                combined,
                combined,
                0.0,
                {"used_fallback": False, "rewrite_error": "", "keywords": []},
            )
        elif label == "query_rewrite":
            if rewrites is None:
                raise ValueError("query_rewrite variant requires rewrite outputs")
            rewritten, rewrite_seconds = rewrites[case.case_id]
            standalone = rewritten.semantic_query or case.question
            semantic_query = (
                case.question
                if standalone == case.question
                else f"{case.question}\n{standalone}"
            )
            keyword_query = "\n".join(
                part
                for part in (
                    case.question,
                    standalone,
                    " ".join(rewritten.keywords),
                )
                if part
            )
            route_inputs[case.case_id] = (
                semantic_query,
                keyword_query,
                standalone,
                rewrite_seconds,
                {
                    "used_fallback": rewritten.used_fallback,
                    "rewrite_error": rewritten.error,
                    "keywords": rewritten.keywords,
                    "rewritten_query": standalone,
                },
            )
        else:
            raise ValueError(f"unknown rewrite variant: {label}")

    semantic_texts = [route_inputs[case.case_id][0] for case in cases]
    semantic_vectors = await embedder.embed(semantic_texts)
    expected_texts = [
        case.expected_standalone_query or case.question for case in cases
    ]
    expected_vectors = await embedder.embed(expected_texts)

    async def run(
        case: EvalCase,
        semantic_vector: np.ndarray,
        expected_vector: np.ndarray,
    ) -> dict[str, Any]:
        semantic_query, keyword_query, rerank_query, rewrite_seconds, extra = (
            route_inputs[case.case_id]
        )
        started = time.perf_counter()
        semantic = semantic_parent_ranks(
            index, semantic_vector, hybrid_setting["semantic_top_k"]
        )
        keyword = keyword_parent_ranks(
            index, keyword_query, hybrid_setting["keyword_top_k"]
        )
        candidates = fused_parent_ranking(
            index,
            semantic,
            keyword,
            semantic_weight=hybrid_setting["semantic_weight"],
            keyword_weight=hybrid_setting["keyword_weight"],
            rrf_k=hybrid_setting["rrf_k"],
        )
        ranked = await reranker.rerank(
            rerank_query, [parent for parent, _score in candidates]
        )
        identifiers = list(dict.fromkeys(
            match.group(0)
            for match in _IDENTIFIER_RE.finditer(
                "\n".join(
                    [
                        *(str(message.get("content") or "") for message in case.history),
                        case.question,
                    ]
                )
            )
        ))
        rewritten_text = str(extra.get("rewritten_query") or semantic_query)
        preserved = sum(
            identifier.casefold() in rewritten_text.casefold()
            or any(identifier.casefold() in keyword.casefold() for keyword in extra["keywords"])
            for identifier in identifiers
        )
        payload = _ranked_case_payload(
            case,
            ranked,
            answer_vector=answer_vectors.get(case.case_id),
            latency_seconds=rewrite_seconds + time.perf_counter() - started,
            extra={
                **extra,
                "semantic_query": semantic_query,
                "keyword_query": keyword_query,
                "rerank_query": rerank_query,
                "rewrite_seconds": rewrite_seconds,
                "standalone_similarity": round(float(
                    _normalize_vector(semantic_vector) @ expected_vector
                ), 6),
                "identifiers": identifiers,
                "identifier_retention": (
                    preserved / len(identifiers) if identifiers else 1.0
                ),
            },
        )
        return payload

    results = await asyncio.gather(*(
        run(case, semantic_vector, expected_vector)
        for case, semantic_vector, expected_vector in zip(
            cases, semantic_vectors, expected_vectors, strict=True
        )
    ))
    summary_by_split: dict[str, dict[str, Any]] = {}
    for split in sorted({case.split for case in cases}):
        split_results = [result for result in results if result["split"] == split]
        summary = aggregate_results(split_results)
        summary.update({
            "fallback_rate": round(
                sum(bool(result.get("used_fallback")) for result in split_results)
                / len(split_results),
                6,
            ),
            "standalone_similarity": round(
                sum(float(result["standalone_similarity"]) for result in split_results)
                / len(split_results),
                6,
            ),
            "identifier_retention": round(
                sum(float(result["identifier_retention"]) for result in split_results)
                / len(split_results),
                6,
            ),
            "average_rewrite_seconds": round(
                sum(float(result["rewrite_seconds"]) for result in split_results)
                / len(split_results),
                6,
            ),
        })
        summary_by_split[split] = summary
    return {"label": label, "summary_by_split": summary_by_split, "results": results}


def _atomic_json(payload: dict[str, Any], path: Path) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_name(f".{path.name}.tmp")
    temporary.write_text(
        json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    os.replace(temporary, path)


def _parse_args() -> argparse.Namespace:
    settings = get_settings()
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--database", type=Path, default=PROJECT_ROOT / "data/rag.db")
    parser.add_argument("--kb-name", default="运输风险案件知识库")
    parser.add_argument("--train-set", type=Path, default=PROJECT_ROOT / "测试集/train_set.json")
    parser.add_argument("--val-set", type=Path, default=PROJECT_ROOT / "测试集/val_set.json")
    parser.add_argument("--test-set", type=Path, default=PROJECT_ROOT / "测试集/test_set.json")
    parser.add_argument(
        "--rewrite-set",
        type=Path,
        default=PROJECT_ROOT / "测试集/query_rewrite_challenge.json",
    )
    parser.add_argument(
        "--document-overrides",
        type=Path,
        default=PROJECT_ROOT / "测试集/document_text_overrides.json",
    )
    parser.add_argument(
        "--output-dir",
        type=Path,
        default=PROJECT_ROOT / "测试集/stage_evaluation",
    )
    parser.add_argument("--embedding-url", default=settings.vllm_embedding_base_url)
    parser.add_argument("--embedding-model", default=settings.vllm_embedding_model)
    parser.add_argument("--reranker-url", default=settings.vllm_reranker_base_url)
    parser.add_argument("--reranker-model", default=settings.vllm_reranker_model)
    parser.add_argument("--llm-url", default=settings.vllm_llm_base_url)
    parser.add_argument("--llm-model", default=settings.vllm_llm_model)
    parser.add_argument("--embedding-batch-size", type=int, default=16)
    parser.add_argument("--rerank-concurrency", type=int, default=2)
    parser.add_argument(
        "--skip-rerank",
        action="store_true",
        help="Skip cross-encoder final ranking (useful for a fast dry run).",
    )
    parser.add_argument(
        "--skip-rewrite",
        action="store_true",
        help="Skip the LLM query-rewrite stage.",
    )
    parser.add_argument(
        "--chunk-configs",
        default="",
        help="Comma-separated subset; defaults to all built-in configurations.",
    )
    return parser.parse_args()


async def run(args: argparse.Namespace) -> dict[str, Any]:
    started = time.perf_counter()
    timestamp = datetime.now(timezone.utc).isoformat()
    cases = [
        *load_qa_cases(args.train_set, "train"),
        *load_qa_cases(args.val_set, "val"),
        *load_qa_cases(args.test_set, "test"),
    ]
    documents, overrides = load_documents(
        args.database, args.kb_name, args.document_overrides
    )
    validate_sources(cases, documents)
    embedder = EmbeddingGateway(
        args.embedding_url,
        args.embedding_model,
        batch_size=args.embedding_batch_size,
    )
    reranker = RerankGateway(
        args.reranker_url,
        args.reranker_model,
        concurrency=args.rerank_concurrency,
    )
    try:
        question_vectors_list = await embedder.embed([case.question for case in cases])
        answer_vectors_list = await embedder.embed([case.expected_answer for case in cases])
        question_vectors = {
            case.case_id: vector
            for case, vector in zip(cases, question_vectors_list, strict=True)
        }
        answer_vectors = {
            case.case_id: vector
            for case, vector in zip(cases, answer_vectors_list, strict=True)
        }

        available_configs = chunk_configurations()
        selected_names = (
            [name.strip() for name in args.chunk_configs.split(",") if name.strip()]
            if args.chunk_configs
            else list(available_configs)
        )
        unknown = [name for name in selected_names if name not in available_configs]
        if unknown:
            raise ValueError(f"unknown chunk configurations: {unknown}")

        indexes: dict[str, ChunkIndex] = {}
        chunk_config_reports: dict[str, Any] = {}
        for name in selected_names:
            print(f"[chunk] building {name}", flush=True)
            index = await build_chunk_index(
                name, available_configs[name], documents, embedder, args.kb_name
            )
            indexes[name] = index
            chunk_config_reports[name] = await evaluate_dense_config(
                index, cases, question_vectors, answer_vectors
            )
            print(
                f"[chunk] {name} val="
                f"{chunk_config_reports[name]['summary_by_split']['val']}",
                flush=True,
            )

        chunk_report = {
            "metadata": {
                "created_at": timestamp,
                "selection_rule": "val MRR@10, Hit@1, Hit@3, nDCG@10, answer support, latency",
                "query_policy": "question only; title and problem-type metadata removed",
                "document_overrides": overrides,
            },
            "configurations": chunk_config_reports,
        }
        selected_chunk = select_chunk_config(chunk_report)
        chunk_report["selected_configuration"] = selected_chunk
        _atomic_json(chunk_report, args.output_dir / "01_chunking_results.json")

        index = indexes[selected_chunk]
        semantic_top_ks = (20, 40)
        keyword_top_ks = (20, 40, 60)
        routes = precompute_routes(
            index,
            cases,
            question_vectors,
            semantic_top_ks=semantic_top_ks,
            keyword_top_ks=keyword_top_ks,
        )
        tuned_setting, leaderboard = tune_hybrid(
            index, cases, routes, answer_vectors
        )
        settings = get_settings()
        current_setting = {
            "semantic_top_k": settings.retrieval_top_k,
            "keyword_top_k": settings.hybrid_keyword_top_k,
            "rrf_k": settings.hybrid_rrf_k,
            "semantic_weight": settings.hybrid_semantic_weight,
            "keyword_weight": settings.hybrid_keyword_weight,
        }
        semantic_setting = {
            "semantic_top_k": settings.retrieval_top_k,
            "keyword_top_k": 60,
            "rrf_k": 60,
            "semantic_weight": 1.0,
            "keyword_weight": 0.0,
        }
        hybrid_variants: dict[str, Any] = {}
        for label, setting in (
            ("semantic_only", semantic_setting),
            ("current_hybrid", current_setting),
            ("tuned_hybrid", tuned_setting),
        ):
            summaries, results = evaluate_hybrid_setting(
                index, cases, routes, answer_vectors, setting
            )
            hybrid_variants[label] = {
                "setting": setting,
                "summary_by_split": summaries,
                "results": results,
            }

        reranked_variants: dict[str, Any] = {}
        if not args.skip_rerank:
            final_cases = [case for case in cases if case.split in {"val", "test"}]
            for label, setting in (
                ("semantic_only", semantic_setting),
                ("current_hybrid", current_setting),
                ("tuned_hybrid", tuned_setting),
            ):
                print(f"[hybrid] reranking {label}", flush=True)
                reranked_variants[label] = await rerank_results(
                    index,
                    final_cases,
                    routes,
                    setting,
                    answer_vectors,
                    reranker,
                    label=label,
                )
        hybrid_report = {
            "metadata": {
                "created_at": timestamp,
                "frozen_chunk_configuration": selected_chunk,
                "tuning_split": "train",
                "validation_splits": ["val", "test"],
            },
            "tuned_setting": tuned_setting,
            "tuning_leaderboard": leaderboard,
            "recall_variants": hybrid_variants,
            "reranked_variants": reranked_variants,
        }
        _atomic_json(hybrid_report, args.output_dir / "02_hybrid_results.json")

        rewrite_report: dict[str, Any] = {
            "metadata": {
                "created_at": timestamp,
                "frozen_chunk_configuration": selected_chunk,
                "frozen_hybrid_setting": tuned_setting,
            },
            "skipped": bool(args.skip_rewrite or args.skip_rerank),
            "variants": {},
        }
        if not args.skip_rewrite and not args.skip_rerank:
            rewrite_cases = load_rewrite_cases(args.rewrite_set)
            validate_sources(rewrite_cases, documents)
            rewrite_answer_list = await embedder.embed(
                [case.expected_answer or case.expected_standalone_query for case in rewrite_cases]
            )
            rewrite_answer_vectors = {
                case.case_id: vector
                for case, vector in zip(rewrite_cases, rewrite_answer_list, strict=True)
            }
            llm = LLMClient(
                args.llm_url,
                args.llm_model,
                timeout=max(int(settings.query_rewrite_timeout_seconds), 30),
                concurrency=2,
            )
            rewriter = QueryRewriter(
                llm,
                timeout_seconds=settings.query_rewrite_timeout_seconds,
                cache_size=0,
            )
            print("[rewrite] generating production rewrites", flush=True)
            rewrites = await rewrite_queries(rewrite_cases, rewriter, concurrency=2)
            for label in ("raw_query", "history_concat", "query_rewrite"):
                print(f"[rewrite] evaluating {label}", flush=True)
                rewrite_report["variants"][label] = await evaluate_rewrite_variant(
                    label=label,
                    index=index,
                    cases=rewrite_cases,
                    embedder=embedder,
                    reranker=reranker,
                    hybrid_setting=tuned_setting,
                    answer_vectors=rewrite_answer_vectors,
                    rewrites=rewrites,
                )
        _atomic_json(rewrite_report, args.output_dir / "03_query_rewrite_results.json")

        manifest = {
            "created_at": timestamp,
            "completed_at": datetime.now(timezone.utc).isoformat(),
            "elapsed_seconds": round(time.perf_counter() - started, 3),
            "knowledge_base": args.kb_name,
            "documents": len(documents),
            "cases": Counter(case.split for case in cases),
            "selected_chunk_configuration": selected_chunk,
            "selected_chunk_config": indexes[selected_chunk].config,
            "selected_hybrid_setting": tuned_setting,
            "embedding": {
                "base_url": args.embedding_url,
                "model": args.embedding_model,
                "requests": embedder.requests,
                "unique_texts": embedder.embedded_texts,
            },
            "reranker": {
                "base_url": args.reranker_url,
                "model": args.reranker_model,
                "requests": reranker.requests,
            },
            "outputs": [
                "01_chunking_results.json",
                "02_hybrid_results.json",
                "03_query_rewrite_results.json",
            ],
        }
        manifest["cases"] = dict(manifest["cases"])
        _atomic_json(manifest, args.output_dir / "manifest.json")
        return manifest
    finally:
        await embedder.close()
        await reranker.close()


def main() -> int:
    args = _parse_args()
    manifest = asyncio.run(run(args))
    print(json.dumps(manifest, ensure_ascii=False, indent=2), flush=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
