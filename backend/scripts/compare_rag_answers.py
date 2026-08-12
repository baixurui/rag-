"""Compare baseline and candidate RAG answers against expected answers."""

from __future__ import annotations

import argparse
import asyncio
import json
from pathlib import Path
from statistics import median
from typing import Any

import httpx


def _cosine(left: list[float], right: list[float]) -> float:
    dot = sum(a * b for a, b in zip(left, right, strict=True))
    left_norm = sum(value * value for value in left) ** 0.5
    right_norm = sum(value * value for value in right) ** 0.5
    return dot / (left_norm * right_norm) if left_norm and right_norm else 0.0


async def _embed_all(
    texts: list[str],
    *,
    base_url: str,
    model: str,
    batch_size: int,
    concurrency: int,
) -> list[list[float]]:
    semaphore = asyncio.Semaphore(concurrency)
    client = httpx.AsyncClient(timeout=300)

    async def embed_batch(offset: int, batch: list[str]) -> tuple[int, list[list[float]]]:
        async with semaphore:
            response = await client.post(
                f"{base_url.rstrip('/')}/v1/embeddings",
                json={"model": model, "input": batch},
            )
            response.raise_for_status()
            data = sorted(response.json()["data"], key=lambda item: item.get("index", 0))
            vectors = [item["embedding"] for item in data]
            if len(vectors) != len(batch):
                raise RuntimeError("embedding response count mismatch")
            return offset, vectors

    try:
        tasks = [
            embed_batch(offset, texts[offset : offset + batch_size])
            for offset in range(0, len(texts), batch_size)
        ]
        batches = await asyncio.gather(*tasks)
    finally:
        await client.aclose()
    ordered: list[list[float]] = []
    for _, vectors in sorted(batches, key=lambda item: item[0]):
        ordered.extend(vectors)
    return ordered


async def compare(args: argparse.Namespace) -> dict[str, Any]:
    payload = json.loads(args.report.read_text(encoding="utf-8"))
    results = payload.get("results") or []
    texts: list[str] = []
    for item in results:
        texts.extend([
            str(item.get("expected_answer") or ""),
            str(item.get("baseline_answer") or ""),
            str(item.get("answer") or ""),
        ])
    vectors = await _embed_all(
        texts,
        base_url=args.embedding_base_url,
        model=args.model,
        batch_size=args.batch_size,
        concurrency=args.concurrency,
    )

    items: list[dict[str, Any]] = []
    deltas: list[float] = []
    for position, item in enumerate(results):
        expected, baseline, candidate = vectors[position * 3 : position * 3 + 3]
        baseline_similarity = _cosine(expected, baseline)
        candidate_similarity = _cosine(expected, candidate)
        delta = candidate_similarity - baseline_similarity
        deltas.append(delta)
        items.append({
            "index": item.get("index"),
            "question": item.get("question"),
            "expected_source": item.get("expected_source"),
            "baseline_similarity": round(baseline_similarity, 6),
            "candidate_similarity": round(candidate_similarity, 6),
            "delta": round(delta, 6),
            "baseline_length": len(str(item.get("baseline_answer") or "")),
            "candidate_length": len(str(item.get("answer") or "")),
            "expected_source_hit": bool(item.get("expected_source_hit")),
        })

    baseline_average = sum(item["baseline_similarity"] for item in items) / len(items)
    candidate_average = sum(item["candidate_similarity"] for item in items) / len(items)
    return {
        "method": "BGE-M3 cosine similarity; screening metric only, not a factual correctness judgment",
        "summary": {
            "total": len(items),
            "baseline_average": round(baseline_average, 6),
            "candidate_average": round(candidate_average, 6),
            "average_delta": round(candidate_average - baseline_average, 6),
            "median_delta": round(median(deltas), 6),
            "improved": sum(delta > 0 for delta in deltas),
            "unchanged": sum(delta == 0 for delta in deltas),
            "regressed": sum(delta < 0 for delta in deltas),
            "material_regressions_delta_below_minus_0_05": sum(
                delta < -0.05 for delta in deltas
            ),
            "expected_source_hits": sum(item["expected_source_hit"] for item in items),
        },
        "items": items,
    }


def _parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser()
    parser.add_argument("--report", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--embedding-base-url", default="http://127.0.0.1:8001")
    parser.add_argument("--model", default="bge-m3")
    parser.add_argument("--batch-size", type=int, default=16)
    parser.add_argument("--concurrency", type=int, default=2)
    return parser.parse_args()


def main() -> int:
    args = _parse_args()
    result = asyncio.run(compare(args))
    args.output.parent.mkdir(parents=True, exist_ok=True)
    temporary = args.output.with_suffix(args.output.suffix + ".tmp")
    temporary.write_text(json.dumps(result, ensure_ascii=False, indent=2), encoding="utf-8")
    temporary.replace(args.output)
    print(json.dumps(result["summary"], ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
