from __future__ import annotations

import argparse
import asyncio
import json
import os
import time
from dataclasses import asdict, dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import httpx
from openpyxl import load_workbook


@dataclass
class EvaluationResult:
    index: int
    input: str
    question: str
    expected_answer: str
    expected_source: str
    baseline_answer: str
    answer: str = ""
    citations: list[dict[str, Any]] = field(default_factory=list)
    cited_document_names: list[str] = field(default_factory=list)
    expected_source_hit: bool = False
    elapsed_seconds: float = 0.0
    attempts: int = 0
    error: str = ""


def _parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Run an RAG JSON test set through the chat SSE API."
    )
    parser.add_argument("--base-url", default="http://127.0.0.1:8011")
    parser.add_argument("--username", default="normaluser")
    parser.add_argument("--password", required=True)
    parser.add_argument("--kb-name", default="运输风险案件知识库")
    parser.add_argument("--kb-id", default="")
    parser.add_argument("--test-set", type=Path, required=True)
    parser.add_argument("--workbook", type=Path, required=True)
    parser.add_argument("--output-workbook", type=Path, required=True)
    parser.add_argument("--report", type=Path, required=True)
    parser.add_argument("--concurrency", type=int, default=2)
    parser.add_argument("--attempts", type=int, default=2)
    parser.add_argument("--timeout", type=float, default=300.0)
    parser.add_argument("--resume", action="store_true")
    return parser.parse_args()


def _normalize_source(value: str) -> str:
    stem = Path(value.strip()).stem.casefold()
    return "".join(character for character in stem if character.isalnum())


def _source_matches(expected: str, actual: str) -> bool:
    expected_value = _normalize_source(expected)
    actual_value = _normalize_source(actual)
    return bool(expected_value and actual_value) and (
        expected_value == actual_value
        or expected_value in actual_value
        or actual_value in expected_value
    )


def _load_inputs(args: argparse.Namespace) -> tuple[list[dict], Any, Any]:
    test_rows = json.loads(args.test_set.read_text(encoding="utf-8"))
    if not isinstance(test_rows, list) or not test_rows:
        raise ValueError("test set must be a non-empty JSON list")

    workbook_path = (
        args.output_workbook
        if args.resume and args.output_workbook.exists()
        else args.workbook
    )
    workbook = load_workbook(workbook_path)
    sheet = workbook.active
    if sheet.max_row - 1 != len(test_rows):
        raise ValueError(
            f"row mismatch: workbook={sheet.max_row - 1}, test_set={len(test_rows)}"
        )
    expected_header = "输出答案（模型回答）"
    if sheet.cell(1, 6).value != expected_header:
        raise ValueError(
            f"column F header mismatch: {sheet.cell(1, 6).value!r}"
        )
    return test_rows, workbook, sheet


def _load_checkpoint(path: Path) -> dict[int, EvaluationResult]:
    if not path.exists():
        return {}
    raw = json.loads(path.read_text(encoding="utf-8"))
    results = {}
    for item in raw.get("results", []):
        result = EvaluationResult(**item)
        result.expected_source_hit = any(
            _source_matches(result.expected_source, actual)
            for actual in result.cited_document_names
        )
        if not result.error and result.answer:
            results[result.index] = result
    return results


def _atomic_save_workbook(workbook: Any, output: Path) -> None:
    output.parent.mkdir(parents=True, exist_ok=True)
    temporary = output.with_name(f".{output.stem}.tmp{output.suffix}")
    workbook.save(temporary)
    os.replace(temporary, output)


def _atomic_save_json(payload: dict[str, Any], output: Path) -> None:
    output.parent.mkdir(parents=True, exist_ok=True)
    temporary = output.with_name(f".{output.name}.tmp")
    temporary.write_text(
        json.dumps(payload, ensure_ascii=False, indent=2),
        encoding="utf-8",
    )
    os.replace(temporary, output)


def _report_payload(
    *,
    args: argparse.Namespace,
    kb_id: str,
    results: dict[int, EvaluationResult],
    started_at: str,
    expected_total: int,
) -> dict[str, Any]:
    ordered = [asdict(results[index]) for index in sorted(results)]
    successful = [item for item in results.values() if not item.error and item.answer]
    return {
        "metadata": {
            "started_at": started_at,
            "updated_at": datetime.now(timezone.utc).isoformat(),
            "base_url": args.base_url,
            "username": args.username,
            "knowledge_base_id": kb_id,
            "knowledge_base_name": args.kb_name,
            "test_set": str(args.test_set.resolve()),
            "source_workbook": str(args.workbook.resolve()),
            "output_workbook": str(args.output_workbook.resolve()),
            "concurrency": args.concurrency,
            "max_attempts": args.attempts,
        },
        "summary": {
            "total": expected_total,
            "completed": len(ordered),
            "successful": len(successful),
            "failed": sum(bool(item.error) for item in results.values()),
            "expected_source_hits": sum(
                item.expected_source_hit for item in successful
            ),
            "expected_source_hit_rate": (
                sum(item.expected_source_hit for item in successful)
                / len(successful)
                if successful
                else 0.0
            ),
            "average_elapsed_seconds": (
                sum(item.elapsed_seconds for item in successful) / len(successful)
                if successful
                else 0.0
            ),
        },
        "results": ordered,
    }


def _parse_sse_block(block: str) -> tuple[str, dict[str, Any]] | None:
    event = "message"
    data_lines: list[str] = []
    for line in block.splitlines():
        if line.startswith("event:"):
            event = line[6:].strip()
        elif line.startswith("data:"):
            data_lines.append(line[5:].strip())
    if not data_lines:
        return None
    return event, json.loads("\n".join(data_lines))


async def _login(client: httpx.AsyncClient, args: argparse.Namespace) -> str:
    response = await client.post(
        "/api/v1/auth/login",
        json={"username": args.username, "password": args.password},
    )
    response.raise_for_status()
    return str(response.json()["access_token"])


async def _resolve_kb_id(
    client: httpx.AsyncClient,
    headers: dict[str, str],
    args: argparse.Namespace,
) -> str:
    if args.kb_id:
        return args.kb_id
    response = await client.get("/api/v1/knowledge-bases", headers=headers)
    response.raise_for_status()
    matches = [item for item in response.json() if item.get("name") == args.kb_name]
    if len(matches) != 1:
        raise RuntimeError(
            f"expected exactly one knowledge base named {args.kb_name!r}, "
            f"found {len(matches)}"
        )
    return str(matches[0]["id"])


async def _load_document_names(
    client: httpx.AsyncClient,
    headers: dict[str, str],
    kb_id: str,
) -> dict[str, str]:
    response = await client.get(
        f"/api/v1/knowledge-bases/{kb_id}/documents",
        headers=headers,
    )
    response.raise_for_status()
    return {
        str(item["id"]): str(item.get("name") or item["id"])
        for item in response.json()
    }


async def _stream_answer(
    client: httpx.AsyncClient,
    headers: dict[str, str],
    session_id: str,
    content: str,
) -> tuple[str, list[dict[str, Any]]]:
    answer_parts: list[str] = []
    citations: list[dict[str, Any]] = []
    pending = ""
    async with client.stream(
        "POST",
        f"/api/v1/chat/sessions/{session_id}/messages/stream",
        json={"content": content, "scenario": "knowledge_base"},
        headers=headers,
    ) as response:
        response.raise_for_status()
        async for chunk in response.aiter_text():
            pending += chunk.replace("\r\n", "\n")
            while "\n\n" in pending:
                block, pending = pending.split("\n\n", 1)
                parsed = _parse_sse_block(block)
                if parsed is None:
                    continue
                event, payload = parsed
                if event == "delta":
                    answer_parts.append(str(payload.get("text") or ""))
                elif event == "citation":
                    citations.append(payload)
                elif event == "done" and not citations:
                    citations.extend(payload.get("citations") or [])
                elif event == "error":
                    raise RuntimeError(
                        f"SSE {payload.get('stage', 'unknown')}: "
                        f"{payload.get('code', 'error')} - {payload.get('message', '')}"
                    )
    answer = "".join(answer_parts).strip()
    if not answer:
        raise RuntimeError("stream completed without an answer")
    return answer, citations


async def _run_one(
    *,
    client: httpx.AsyncClient,
    headers: dict[str, str],
    kb_id: str,
    item: dict[str, Any],
    row_number: int,
    expected_source: str,
    baseline_answer: str,
    document_names: dict[str, str],
    attempts: int,
) -> EvaluationResult:
    result = EvaluationResult(
        index=row_number - 1,
        input=str(item.get("input") or ""),
        question=str(item.get("input") or "").split("\n\n")[-1].strip(),
        expected_answer=str(item.get("output") or ""),
        expected_source=expected_source,
        baseline_answer=baseline_answer,
    )
    started = time.perf_counter()
    last_error = ""

    for attempt in range(1, attempts + 1):
        session_id = ""
        result.attempts = attempt
        try:
            response = await client.post(
                "/api/v1/chat/sessions",
                json={
                    "title": f"chunk-v2-eval-{result.index:02d}",
                    "kb_ids": [kb_id],
                    "scenario": "knowledge_base",
                },
                headers=headers,
            )
            response.raise_for_status()
            session_id = str(response.json()["id"])
            answer, citations = await _stream_answer(
                client,
                headers,
                session_id,
                result.input,
            )
            result.answer = answer
            for citation in citations:
                document_id = str(citation.get("document_id") or "")
                citation["document_name"] = document_names.get(
                    document_id,
                    str(citation.get("document_name") or document_id),
                )
            result.citations = citations
            result.cited_document_names = sorted(
                {
                    str(citation.get("document_name") or "")
                    for citation in citations
                    if citation.get("document_name")
                }
            )
            result.expected_source_hit = any(
                _source_matches(expected_source, actual)
                for actual in result.cited_document_names
            )
            result.error = ""
            break
        except Exception as exc:
            last_error = f"{type(exc).__name__}: {exc}"
            if attempt < attempts:
                await asyncio.sleep(min(2**attempt, 5))
        finally:
            if session_id:
                try:
                    await client.delete(
                        f"/api/v1/chat/sessions/{session_id}",
                        headers=headers,
                    )
                except Exception:
                    pass

    result.elapsed_seconds = round(time.perf_counter() - started, 3)
    if not result.answer:
        result.error = last_error or "evaluation failed"
    return result


async def _async_main(args: argparse.Namespace) -> int:
    if args.concurrency < 1:
        raise ValueError("concurrency must be at least 1")
    if args.attempts < 1:
        raise ValueError("attempts must be at least 1")
    if args.output_workbook.resolve() == args.workbook.resolve():
        raise ValueError("output workbook must differ from source workbook")
    if args.output_workbook.exists() and not args.resume:
        raise FileExistsError(
            f"output already exists: {args.output_workbook}; use --resume"
        )

    test_rows, workbook, sheet = await asyncio.to_thread(_load_inputs, args)
    source_rows = {
        index: {
            "expected_source": str(sheet.cell(index + 1, 8).value or ""),
            "baseline_answer": str(sheet.cell(index + 1, 6).value or ""),
        }
        for index in range(1, len(test_rows) + 1)
    }
    results = _load_checkpoint(args.report) if args.resume else {}
    started_at = datetime.now(timezone.utc).isoformat()
    lock = asyncio.Lock()
    semaphore = asyncio.Semaphore(args.concurrency)

    timeout = httpx.Timeout(args.timeout, connect=10.0)
    async with httpx.AsyncClient(
        base_url=args.base_url.rstrip("/"),
        timeout=timeout,
    ) as client:
        token = await _login(client, args)
        headers = {"Authorization": f"Bearer {token}"}
        kb_id = await _resolve_kb_id(client, headers, args)
        document_names = await _load_document_names(client, headers, kb_id)

        for index, result in results.items():
            sheet.cell(index + 1, 6).value = result.answer
        await asyncio.to_thread(
            _atomic_save_workbook,
            workbook,
            args.output_workbook,
        )

        async def evaluate(index: int, item: dict[str, Any]) -> None:
            if index in results:
                print(f"[{index:02d}/{len(test_rows)}] resumed", flush=True)
                return
            async with semaphore:
                result = await _run_one(
                    client=client,
                    headers=headers,
                    kb_id=kb_id,
                    item=item,
                    row_number=index + 1,
                    expected_source=source_rows[index]["expected_source"],
                    baseline_answer=source_rows[index]["baseline_answer"],
                    document_names=document_names,
                    attempts=args.attempts,
                )
            async with lock:
                results[index] = result
                if result.answer:
                    sheet.cell(index + 1, 6).value = result.answer
                await asyncio.to_thread(
                    _atomic_save_workbook,
                    workbook,
                    args.output_workbook,
                )
                payload = _report_payload(
                    args=args,
                    kb_id=kb_id,
                    results=results,
                    started_at=started_at,
                    expected_total=len(test_rows),
                )
                await asyncio.to_thread(_atomic_save_json, payload, args.report)
                status = "ok" if not result.error else result.error
                print(
                    f"[{index:02d}/{len(test_rows)}] {status}; "
                    f"source_hit={result.expected_source_hit}; "
                    f"elapsed={result.elapsed_seconds:.1f}s",
                    flush=True,
                )

        await asyncio.gather(
            *(evaluate(index, item) for index, item in enumerate(test_rows, 1))
        )

    final_payload = _report_payload(
        args=args,
        kb_id=kb_id,
        results=results,
        started_at=started_at,
        expected_total=len(test_rows),
    )
    await asyncio.to_thread(_atomic_save_json, final_payload, args.report)
    return 1 if final_payload["summary"]["failed"] else 0


def main() -> int:
    return asyncio.run(_async_main(_parse_args()))


if __name__ == "__main__":
    raise SystemExit(main())
