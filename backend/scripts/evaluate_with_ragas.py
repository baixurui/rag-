from __future__ import annotations

import argparse
import asyncio
import csv
import hashlib
import json
import math
import os
import statistics
import sys
from dataclasses import asdict, dataclass
from datetime import datetime, timezone
from importlib.metadata import PackageNotFoundError, version
from pathlib import Path
from typing import Any, Iterable


PROJECT_ROOT = Path(__file__).resolve().parents[2]
CORE_METRICS = (
    "faithfulness",
    "answer_relevancy",
    "context_precision",
    "context_recall",
)
OPTIONAL_METRICS = (
    "factual_correctness",
    "semantic_similarity",
)
DEFAULT_METRICS = CORE_METRICS
SUPPORTED_METRICS = CORE_METRICS + OPTIONAL_METRICS
CONTEXT_METRICS = {"faithfulness", "context_precision", "context_recall"}
EMBEDDING_METRICS = {"answer_relevancy", "semantic_similarity"}


@dataclass(frozen=True)
class EvaluationSample:
    index: int
    question: str
    response: str
    reference: str
    retrieved_contexts: list[str]
    original_context_chars: int = 0
    contexts_truncated: bool = False
    expected_source: str = ""


@dataclass
class LoadStats:
    total_rows: int = 0
    loaded_rows: int = 0
    skipped_failed_rows: int = 0
    skipped_missing_question: int = 0
    skipped_missing_response: int = 0
    skipped_missing_reference: int = 0
    truncated_context_rows: int = 0
    rows_without_contexts: int = 0


def _utc_now() -> str:
    return datetime.now(timezone.utc).isoformat()


def _load_project_env(path: Path | None = None) -> None:
    env_path = path or PROJECT_ROOT / ".env"
    if not env_path.exists():
        return
    for raw_line in env_path.read_text(encoding="utf-8").splitlines():
        line = raw_line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, value = line.split("=", 1)
        key = key.strip()
        if not key or key in os.environ:
            continue
        value = value.strip()
        if len(value) >= 2 and value[0] == value[-1] and value[0] in {"'", '"'}:
            value = value[1:-1]
        os.environ[key] = value


def _normalize_openai_base_url(value: str) -> str:
    base = value.strip().rstrip("/")
    if not base:
        raise ValueError("model base URL must not be empty")
    if not base.endswith("/v1"):
        base += "/v1"
    return base


def _default_output(input_path: Path, suffix: str) -> Path:
    stem = input_path.stem
    if stem.endswith(".report"):
        stem = stem[: -len(".report")]
    return input_path.with_name(f"{stem}.ragas.{suffix}")


def _parse_metrics(value: str) -> list[str]:
    raw = [item.strip() for item in value.split(",") if item.strip()]
    if raw == ["core"]:
        metrics = list(CORE_METRICS)
    elif raw == ["all"]:
        metrics = list(SUPPORTED_METRICS)
    else:
        metrics = raw
    if not metrics:
        raise argparse.ArgumentTypeError("at least one metric is required")
    unknown = sorted(set(metrics) - set(SUPPORTED_METRICS))
    if unknown:
        raise argparse.ArgumentTypeError(
            f"unsupported metrics: {', '.join(unknown)}; "
            f"supported: {', '.join(SUPPORTED_METRICS)}"
        )
    return list(dict.fromkeys(metrics))


def _parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Score an evaluate_rag_dataset.py report with RAGAS 0.4.x."
    )
    parser.add_argument("--input-report", type=Path, required=True)
    parser.add_argument("--output-json", type=Path)
    parser.add_argument("--output-csv", type=Path)
    parser.add_argument(
        "--metrics",
        type=_parse_metrics,
        default=list(DEFAULT_METRICS),
        help="Comma-separated metrics, 'core' (default four), or 'all'.",
    )
    parser.add_argument(
        "--llm-base-url",
        default=os.getenv(
            "RAGAS_LLM_BASE_URL",
            os.getenv("VLLM_LLM_BASE_URL", "http://127.0.0.1:8000"),
        ),
    )
    parser.add_argument(
        "--llm-model",
        default=os.getenv(
            "RAGAS_LLM_MODEL",
            os.getenv("VLLM_LLM_MODEL", "qwen2.5-7B"),
        ),
    )
    parser.add_argument(
        "--llm-api-key",
        default=os.getenv(
            "RAGAS_LLM_API_KEY",
            os.getenv("VLLM_API_KEY", "EMPTY"),
        ),
    )
    parser.add_argument(
        "--embedding-base-url",
        default=os.getenv(
            "RAGAS_EMBEDDING_BASE_URL",
            os.getenv("VLLM_EMBEDDING_BASE_URL", "http://127.0.0.1:8001"),
        ),
    )
    parser.add_argument(
        "--embedding-model",
        default=os.getenv(
            "RAGAS_EMBEDDING_MODEL",
            os.getenv("VLLM_EMBEDDING_MODEL", "bge-m3"),
        ),
    )
    parser.add_argument(
        "--embedding-api-key",
        default=os.getenv("RAGAS_EMBEDDING_API_KEY", "EMPTY"),
    )
    parser.add_argument("--batch-size", type=int, default=1)
    parser.add_argument("--limit", type=int, default=0)
    parser.add_argument("--timeout", type=float, default=300.0)
    parser.add_argument("--max-context-chars", type=int, default=1800)
    parser.add_argument("--max-retries", type=int, default=2)
    parser.add_argument("--judge-max-tokens", type=int, default=1536)
    parser.add_argument("--context-recall-max-tokens", type=int, default=512)
    parser.add_argument("--answer-relevancy-strictness", type=int, default=1)
    parser.add_argument("--resume", action="store_true")
    parser.add_argument("--overwrite", action="store_true")
    parser.add_argument("--dry-run", action="store_true")
    parser.add_argument("--skip-preflight", action="store_true")
    parser.add_argument("--fail-on-error", action="store_true")
    args = parser.parse_args(argv)

    if args.resume and args.overwrite:
        parser.error("--resume and --overwrite cannot be used together")
    if args.batch_size < 1:
        parser.error("--batch-size must be at least 1")
    if args.limit < 0:
        parser.error("--limit must be non-negative")
    if args.timeout <= 0:
        parser.error("--timeout must be positive")
    if args.max_retries < 0:
        parser.error("--max-retries must be non-negative")
    if args.max_context_chars != 0 and args.max_context_chars < 500:
        parser.error("--max-context-chars must be 0 or at least 500")
    if args.judge_max_tokens < 128:
        parser.error("--judge-max-tokens must be at least 128")
    if args.context_recall_max_tokens < 128:
        parser.error("--context-recall-max-tokens must be at least 128")
    if args.answer_relevancy_strictness < 1:
        parser.error("--answer-relevancy-strictness must be at least 1")

    args.input_report = args.input_report.resolve()
    args.output_json = (
        args.output_json.resolve()
        if args.output_json
        else _default_output(args.input_report, "json")
    )
    args.output_csv = (
        args.output_csv.resolve()
        if args.output_csv
        else _default_output(args.input_report, "csv")
    )
    try:
        args.llm_base_url = _normalize_openai_base_url(args.llm_base_url)
        args.embedding_base_url = _normalize_openai_base_url(
            args.embedding_base_url
        )
    except ValueError as exc:
        parser.error(str(exc))
    return args


def _string(value: Any) -> str:
    return value.strip() if isinstance(value, str) else ""


def _extract_contexts(item: dict[str, Any]) -> list[str]:
    raw_contexts = item.get("retrieved_contexts")
    if not isinstance(raw_contexts, list):
        raw_contexts = []
        citations = item.get("citations")
        if isinstance(citations, list):
            for citation in citations:
                if not isinstance(citation, dict):
                    continue
                raw_contexts.append(
                    citation.get("snippet") or citation.get("text") or ""
                )

    contexts: list[str] = []
    seen: set[str] = set()
    for value in raw_contexts:
        text = _string(value)
        if not text or text in seen:
            continue
        contexts.append(text)
        seen.add(text)
    return contexts

def _limit_contexts(
    contexts: list[str],
    max_chars: int,
) -> tuple[list[str], bool, int]:
    original_chars = sum(len(context) for context in contexts)
    if not contexts or max_chars == 0 or original_chars <= max_chars:
        return contexts, False, original_chars

    base_budget, remainder = divmod(max_chars, len(contexts))
    limited = [
        context[: base_budget + (1 if index < remainder else 0)]
        for index, context in enumerate(contexts)
    ]
    return limited, True, original_chars



def load_samples(
    path: Path,
    *,
    limit: int = 0,
    max_context_chars: int = 0,
) -> tuple[list[EvaluationSample], LoadStats, dict[str, Any]]:
    if not path.exists():
        raise FileNotFoundError(f"input report not found: {path}")
    payload = json.loads(path.read_text(encoding="utf-8"))
    if isinstance(payload, dict):
        rows = payload.get("results")
        source_metadata = payload.get("metadata") or {}
    else:
        rows = payload
        source_metadata = {}
    if not isinstance(rows, list):
        raise ValueError("input report must be a JSON list or contain a results list")

    stats = LoadStats(total_rows=len(rows))
    samples: list[EvaluationSample] = []
    seen_indexes: set[int] = set()
    for position, item in enumerate(rows, start=1):
        if not isinstance(item, dict):
            stats.skipped_missing_question += 1
            continue
        if _string(item.get("error")):
            stats.skipped_failed_rows += 1
            continue
        question = _string(item.get("question") or item.get("user_input"))
        response = _string(item.get("answer") or item.get("response"))
        reference = _string(item.get("expected_answer") or item.get("reference"))
        if not question:
            stats.skipped_missing_question += 1
            continue
        if not response:
            stats.skipped_missing_response += 1
            continue
        if not reference:
            stats.skipped_missing_reference += 1
            continue
        raw_index = item.get("index", position)
        try:
            index = int(raw_index)
        except (TypeError, ValueError):
            index = position
        if index in seen_indexes:
            raise ValueError(f"duplicate result index: {index}")
        seen_indexes.add(index)
        contexts = _extract_contexts(item)
        contexts, contexts_truncated, original_context_chars = _limit_contexts(
            contexts, max_context_chars
        )
        if not contexts:
            stats.rows_without_contexts += 1
        if contexts_truncated:
            stats.truncated_context_rows += 1
        samples.append(
            EvaluationSample(
                index=index,
                question=question,
                response=response,
                reference=reference,
                retrieved_contexts=contexts,
                expected_source=_string(item.get("expected_source")),
                original_context_chars=original_context_chars,
                contexts_truncated=contexts_truncated,
            )
        )
        if limit and len(samples) >= limit:
            break
    stats.loaded_rows = len(samples)
    if not samples:
        raise ValueError("input report has no successful, complete rows to evaluate")
    return samples, stats, source_metadata


def _sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as source:
        for block in iter(lambda: source.read(1024 * 1024), b""):
            digest.update(block)
    return digest.hexdigest()


def _package_version(name: str) -> str:
    try:
        return version(name)
    except PackageNotFoundError:
        return "not-installed"


def _record_judge_max_tokens(metadata: dict[str, Any], value: int) -> None:
    history = metadata.get("judge_max_tokens_history")
    if not isinstance(history, list):
        history = []
    if not history:
        previous = metadata.get("judge_max_tokens")
        if isinstance(previous, int):
            history.append(previous)
    if not history or history[-1] != value:
        history.append(value)
    metadata["judge_max_tokens_history"] = history
    metadata["judge_max_tokens"] = value


def _record_context_recall_max_tokens(
    metadata: dict[str, Any], value: int
) -> None:
    history = metadata.get("context_recall_max_tokens_history")
    if not isinstance(history, list):
        history = []
    if not history:
        previous = metadata.get("context_recall_max_tokens")
        if isinstance(previous, int):
            history.append(previous)
    if not history or history[-1] != value:
        history.append(value)
    metadata["context_recall_max_tokens_history"] = history
    metadata["context_recall_max_tokens"] = value


def _initial_payload(
    args: argparse.Namespace,
    samples: list[EvaluationSample],
    stats: LoadStats,
    source_metadata: dict[str, Any],
    input_hash: str,
) -> dict[str, Any]:
    now = _utc_now()
    return {
        "metadata": {
            "started_at": now,
            "updated_at": now,
            "input_report": str(args.input_report),
            "input_sha256": input_hash,
            "source_metadata": source_metadata,
            "ragas_version": _package_version("ragas"),
            "python": sys.executable,
            "metrics": args.metrics,
            "llm_base_url": args.llm_base_url,
            "llm_model": args.llm_model,
            "embedding_base_url": args.embedding_base_url,
            "embedding_model": args.embedding_model,
            "batch_size": args.batch_size,
            "answer_relevancy_strictness": args.answer_relevancy_strictness,
            "judge_max_tokens": args.judge_max_tokens,
            "judge_max_tokens_history": [args.judge_max_tokens],
            "context_recall_max_tokens": args.context_recall_max_tokens,
            "context_recall_max_tokens_history": [args.context_recall_max_tokens],
            "timeout": args.timeout,
            "max_context_chars": args.max_context_chars,
            "load_stats": asdict(stats),
        },
        "summary": {},
        "results": [
            {
                "index": sample.index,
                "question": sample.question,
                "answer": sample.response,
                "expected_answer": sample.reference,
                "expected_source": sample.expected_source,
                "retrieved_contexts": sample.retrieved_contexts,
                "context_count": len(sample.retrieved_contexts),
                "original_context_chars": sample.original_context_chars,
                "contexts_truncated": sample.contexts_truncated,
                "metrics": {},
            }
            for sample in samples
        ],
    }


def _load_resume_payload(
    args: argparse.Namespace,
    samples: list[EvaluationSample],
    input_hash: str,
) -> dict[str, Any]:
    if not args.output_json.exists():
        raise FileNotFoundError(
            f"--resume requested but output does not exist: {args.output_json}"
        )
    payload = json.loads(args.output_json.read_text(encoding="utf-8"))
    metadata = payload.get("metadata") if isinstance(payload, dict) else None
    results = payload.get("results") if isinstance(payload, dict) else None
    if not isinstance(metadata, dict) or not isinstance(results, list):
        raise ValueError("resume output has an invalid structure")
    if metadata.get("input_sha256") != input_hash:
        raise ValueError("resume output belongs to a different input report")
    existing_indexes = {row.get("index") for row in results if isinstance(row, dict)}
    expected_indexes = {sample.index for sample in samples}
    if existing_indexes != expected_indexes:
        raise ValueError("resume output rows do not match the selected input rows")
    previous_context_budget = metadata.get(
        "max_context_chars", args.max_context_chars
    )
    if int(previous_context_budget) != args.max_context_chars:
        raise ValueError("--max-context-chars must match the original run when resuming")
    previous_metrics = metadata.get("metrics") or []
    if list(previous_metrics) != list(args.metrics):
        raise ValueError("--metrics must match the original run when using --resume")
    metadata["updated_at"] = _utc_now()
    metadata["resumed_at"] = _utc_now()
    _record_judge_max_tokens(metadata, args.judge_max_tokens)
    _record_context_recall_max_tokens(metadata, args.context_recall_max_tokens)
    metadata["timeout"] = args.timeout
    metadata["max_context_chars"] = args.max_context_chars
    return payload


def _metric_summary(payload: dict[str, Any], metrics: Iterable[str]) -> dict[str, Any]:
    result_rows = payload.get("results") or []
    summaries: dict[str, Any] = {}
    metric_means: list[float] = []
    for metric_name in metrics:
        scores: list[float] = []
        failed = 0
        pending = 0
        for row in result_rows:
            result = (row.get("metrics") or {}).get(metric_name)
            if not isinstance(result, dict):
                pending += 1
                continue
            score = result.get("score")
            if result.get("error") or not isinstance(score, (int, float)):
                failed += 1
                continue
            score = float(score)
            if not math.isfinite(score):
                failed += 1
                continue
            scores.append(score)
        summary: dict[str, Any] = {
            "scored": len(scores),
            "failed": failed,
            "pending": pending,
            "mean": None,
            "median": None,
            "min": None,
            "max": None,
        }
        if scores:
            summary.update(
                {
                    "mean": round(statistics.fmean(scores), 6),
                    "median": round(statistics.median(scores), 6),
                    "min": round(min(scores), 6),
                    "max": round(max(scores), 6),
                }
            )
            metric_means.append(statistics.fmean(scores))
        summaries[metric_name] = summary
    return {
        "total": len(result_rows),
        "completed_metrics": sum(
            summary["pending"] == 0 for summary in summaries.values()
        ),
        "failed_metric_scores": sum(
            summary["failed"] for summary in summaries.values()
        ),
        "macro_average": (
            round(statistics.fmean(metric_means), 6) if metric_means else None
        ),
        "metrics": summaries,
    }


def _atomic_write_json(payload: dict[str, Any], path: Path) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_name(f".{path.name}.tmp")
    temporary.write_text(
        json.dumps(payload, ensure_ascii=False, indent=2),
        encoding="utf-8",
    )
    os.replace(temporary, path)


def _write_csv(payload: dict[str, Any], path: Path, metrics: Iterable[str]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_name(f".{path.name}.tmp")
    metric_names = list(metrics)
    fieldnames = [
        "index",
        "question",
        "answer",
        "expected_answer",
        "expected_source",
        "context_count",
        "original_context_chars",
        "contexts_truncated",
    ]
    for metric_name in metric_names:
        fieldnames.extend([metric_name, f"{metric_name}_error"])
    with temporary.open("w", encoding="utf-8-sig", newline="") as target:
        writer = csv.DictWriter(target, fieldnames=fieldnames)
        writer.writeheader()
        for item in payload.get("results") or []:
            row = {name: item.get(name, "") for name in fieldnames[:8]}
            metric_results = item.get("metrics") or {}
            for metric_name in metric_names:
                result = metric_results.get(metric_name) or {}
                row[metric_name] = result.get("score", "")
                row[f"{metric_name}_error"] = result.get("error", "")
            writer.writerow(row)
    os.replace(temporary, path)


def _checkpoint(
    payload: dict[str, Any],
    args: argparse.Namespace,
) -> None:
    payload["metadata"]["updated_at"] = _utc_now()
    payload["summary"] = _metric_summary(payload, args.metrics)
    _atomic_write_json(payload, args.output_json)
    _write_csv(payload, args.output_csv, args.metrics)


def _create_http_embeddings(
    *,
    base_url: str,
    model: str,
    api_key: str,
    timeout: float,
):
    import httpx
    from ragas.embeddings.base import BaseRagasEmbedding

    class HttpEmbeddings(BaseRagasEmbedding):
        def __init__(self) -> None:
            super().__init__()
            self.model = model
            self.endpoint = f"{base_url.rstrip('/')}/embeddings"
            headers = {"Authorization": f"Bearer {api_key or 'EMPTY'}"}
            self._sync_client = httpx.Client(timeout=timeout, headers=headers)
            self._async_client = httpx.AsyncClient(timeout=timeout, headers=headers)

        @staticmethod
        def _parse(payload: dict[str, Any], expected: int) -> list[list[float]]:
            data = payload.get("data")
            if not isinstance(data, list):
                raise ValueError("embedding response does not contain a data list")
            ordered = sorted(
                data,
                key=lambda item: int(item.get("index", 0))
                if isinstance(item, dict)
                else 0,
            )
            vectors: list[list[float]] = []
            for item in ordered:
                vector = item.get("embedding") if isinstance(item, dict) else None
                if not isinstance(vector, list) or not vector:
                    raise ValueError("embedding response contains an invalid vector")
                vectors.append([float(value) for value in vector])
            if len(vectors) != expected:
                raise ValueError(
                    f"embedding response count mismatch: expected {expected}, got {len(vectors)}"
                )
            return vectors

        def embed_text(self, text: str, **kwargs: Any) -> list[float]:
            return self.embed_texts([text], **kwargs)[0]

        async def aembed_text(self, text: str, **kwargs: Any) -> list[float]:
            return (await self.aembed_texts([text], **kwargs))[0]

        def embed_texts(
            self, texts: list[str], **kwargs: Any
        ) -> list[list[float]]:
            del kwargs
            response = self._sync_client.post(
                self.endpoint,
                json={"model": self.model, "input": texts},
            )
            response.raise_for_status()
            return self._parse(response.json(), len(texts))

        async def aembed_texts(
            self, texts: list[str], **kwargs: Any
        ) -> list[list[float]]:
            del kwargs
            response = await self._async_client.post(
                self.endpoint,
                json={"model": self.model, "input": texts},
            )
            response.raise_for_status()
            return self._parse(response.json(), len(texts))

        async def aclose(self) -> None:
            await self._async_client.aclose()
            self._sync_client.close()

    return HttpEmbeddings()


def _build_metric_objects(
    args: argparse.Namespace,
    *,
    llms: dict[str, Any],
    embeddings: Any,
) -> dict[str, Any]:
    from ragas.metrics.collections import (
        AnswerRelevancy,
        ContextPrecisionWithReference,
        ContextRecall,
        FactualCorrectness,
        Faithfulness,
        SemanticSimilarity,
    )

    factories = {
        "faithfulness": lambda: Faithfulness(llm=llms["default"]),
        "answer_relevancy": lambda: AnswerRelevancy(
            llm=llms["default"],
            embeddings=embeddings,
            strictness=args.answer_relevancy_strictness,
        ),
        "context_precision": lambda: ContextPrecisionWithReference(
            llm=llms["default"]
        ),
        "context_recall": lambda: ContextRecall(llm=llms["context_recall"]),
        "factual_correctness": lambda: FactualCorrectness(llm=llms["default"], mode="f1"),
        "semantic_similarity": lambda: SemanticSimilarity(embeddings=embeddings),
    }
    return {name: factories[name]() for name in args.metrics}


def _metric_inputs(name: str, sample: EvaluationSample) -> dict[str, Any]:
    common = {
        "user_input": sample.question,
        "response": sample.response,
        "reference": sample.reference,
        "retrieved_contexts": sample.retrieved_contexts,
    }
    required = {
        "faithfulness": ("user_input", "response", "retrieved_contexts"),
        "answer_relevancy": ("user_input", "response"),
        "context_precision": ("user_input", "reference", "retrieved_contexts"),
        "context_recall": ("user_input", "reference", "retrieved_contexts"),
        "factual_correctness": ("response", "reference"),
        "semantic_similarity": ("response", "reference"),
    }[name]
    return {key: common[key] for key in required}


def _result_dict(result: Any) -> dict[str, Any]:
    value = getattr(result, "value", result)
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise ValueError(f"metric returned a non-numeric value: {value!r}")
    score = float(value)
    if not math.isfinite(score):
        raise ValueError(f"metric returned a non-finite value: {score!r}")
    reason = getattr(result, "reason", None)
    return {
        "score": round(score, 6),
        "reason": str(reason) if reason else "",
        "error": "",
    }


async def _score_one(metric_name: str, metric: Any, sample: EvaluationSample):
    if metric_name in CONTEXT_METRICS and not sample.retrieved_contexts:
        return {
            "score": 0.0,
            "reason": "No retrieved contexts were returned.",
            "error": "",
        }
    try:
        result = await metric.ascore(**_metric_inputs(metric_name, sample))
        return _result_dict(result)
    except Exception as exc:  # RAGAS/provider errors are recorded per row.
        return {
            "score": None,
            "reason": "",
            "error": f"{type(exc).__name__}: {exc}",
        }


async def _run_evaluation(
    args: argparse.Namespace,
    samples: list[EvaluationSample],
    payload: dict[str, Any],
) -> None:
    from openai import AsyncOpenAI
    from ragas.llms import llm_factory

    needs_embeddings = bool(set(args.metrics) & EMBEDDING_METRICS)
    llm_client = AsyncOpenAI(
        api_key=args.llm_api_key or "EMPTY",
        base_url=args.llm_base_url,
        timeout=args.timeout,
        max_retries=args.max_retries,
    )
    embeddings = (
        _create_http_embeddings(
            base_url=args.embedding_base_url,
            model=args.embedding_model,
            api_key=args.embedding_api_key,
            timeout=args.timeout,
        )
        if needs_embeddings
        else None
    )
    llms = {
        "default": llm_factory(
            args.llm_model,
            provider="openai",
            client=llm_client,
            temperature=0.0,
            max_tokens=args.judge_max_tokens,
        ),
        "context_recall": llm_factory(
            args.llm_model,
            provider="openai",
            client=llm_client,
            temperature=0.0,
            max_tokens=args.context_recall_max_tokens,
        ),
    }
    try:
        if not args.skip_preflight:
            await llm_client.models.list()
            if embeddings is not None:
                vector = await embeddings.aembed_text("RAGAS 连接检查")
                if not vector:
                    raise RuntimeError("embedding preflight returned an empty vector")
                payload["metadata"]["embedding_dimension"] = len(vector)

        metrics = _build_metric_objects(args, llms=llms, embeddings=embeddings)
        records = {row["index"]: row for row in payload["results"]}
        for metric_name in args.metrics:
            metric = metrics[metric_name]
            pending = [
                sample
                for sample in samples
                if not isinstance(
                    (records[sample.index].get("metrics") or {}).get(metric_name), dict
                )
                or (records[sample.index].get("metrics") or {})[metric_name].get("error")
            ]
            print(
                f"[{metric_name}] pending={len(pending)} total={len(samples)}",
                flush=True,
            )
            for offset in range(0, len(pending), args.batch_size):
                batch = pending[offset : offset + args.batch_size]
                scored = await asyncio.gather(
                    *(_score_one(metric_name, metric, sample) for sample in batch)
                )
                for sample, result in zip(batch, scored, strict=True):
                    records[sample.index].setdefault("metrics", {})[
                        metric_name
                    ] = result
                _checkpoint(payload, args)
                completed = min(offset + len(batch), len(pending))
                print(
                    f"[{metric_name}] completed={completed}/{len(pending)}",
                    flush=True,
                )
    finally:
        await llm_client.close()
        if embeddings is not None:
            await embeddings.aclose()


def _print_dry_run(
    args: argparse.Namespace,
    samples: list[EvaluationSample],
    stats: LoadStats,
) -> None:
    print("RAGAS input validation passed")
    print(f"input_report={args.input_report}")
    print(f"selected_rows={len(samples)}")
    print(f"rows_without_contexts={stats.rows_without_contexts}")
    print(f"truncated_context_rows={stats.truncated_context_rows}")
    print(f"metrics={','.join(args.metrics)}")
    print(f"llm={args.llm_model} @ {args.llm_base_url}")
    print(f"judge_max_tokens={args.judge_max_tokens}")
    print(f"context_recall_max_tokens={args.context_recall_max_tokens}")
    if set(args.metrics) & EMBEDDING_METRICS:
        print(
            f"embedding={args.embedding_model} @ {args.embedding_base_url}"
        )
    print(f"output_json={args.output_json}")
    print(f"output_csv={args.output_csv}")


def main(argv: list[str] | None = None) -> int:
    _load_project_env()
    args = _parse_args(argv)
    try:
        samples, stats, source_metadata = load_samples(
            args.input_report,
            limit=args.limit,
            max_context_chars=args.max_context_chars,
        )
        if args.dry_run:
            _print_dry_run(args, samples, stats)
            return 0

        if args.output_json.exists() and not (args.resume or args.overwrite):
            raise FileExistsError(
                f"output already exists: {args.output_json}; use --resume or --overwrite"
            )
        if args.output_csv.exists() and not (args.resume or args.overwrite):
            raise FileExistsError(
                f"output already exists: {args.output_csv}; use --resume or --overwrite"
            )

        input_hash = _sha256(args.input_report)
        payload = (
            _load_resume_payload(args, samples, input_hash)
            if args.resume
            else _initial_payload(
                args,
                samples,
                stats,
                source_metadata,
                input_hash,
            )
        )
        _checkpoint(payload, args)
        asyncio.run(_run_evaluation(args, samples, payload))
        _checkpoint(payload, args)
        failures = int(payload["summary"].get("failed_metric_scores") or 0)
        print(f"RAGAS JSON: {args.output_json}")
        print(f"RAGAS CSV:  {args.output_csv}")
        print(json.dumps(payload["summary"], ensure_ascii=False, indent=2))
        return 2 if args.fail_on_error and failures else 0
    except KeyboardInterrupt:
        print("RAGAS evaluation interrupted; use --resume to continue.", file=sys.stderr)
        return 130
    except Exception as exc:
        print(f"RAGAS evaluation failed: {type(exc).__name__}: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
