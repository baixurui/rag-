"""Authenticated production smoke test for preview and streaming RAG."""

from __future__ import annotations

import argparse
import asyncio
import json

import httpx


def _parse_sse(block: str) -> tuple[str, dict] | None:
    event = "message"
    data: list[str] = []
    for line in block.splitlines():
        if line.startswith("event:"):
            event = line[6:].strip()
        elif line.startswith("data:"):
            data.append(line[5:].strip())
    return (event, json.loads("\n".join(data))) if data else None


async def run(args: argparse.Namespace) -> dict:
    async with httpx.AsyncClient(base_url=args.base_url, timeout=args.timeout) as client:
        response = await client.post(
            "/api/v1/auth/login",
            json={"username": args.username, "password": args.password},
        )
        response.raise_for_status()
        headers = {"Authorization": f"Bearer {response.json()['access_token']}"}

        response = await client.get("/api/v1/knowledge-bases", headers=headers)
        response.raise_for_status()
        matches = [item for item in response.json() if item.get("name") == args.kb_name]
        if len(matches) != 1:
            raise RuntimeError(f"knowledge base match count: {len(matches)}")
        kb_id = str(matches[0]["id"])

        response = await client.get(
            f"/api/v1/knowledge-bases/{kb_id}/documents", headers=headers
        )
        response.raise_for_status()
        documents = response.json()
        document_names = {
            str(item.get("id") or ""): str(item.get("name") or item.get("id") or "")
            for item in documents
        }
        document = next(
            (
                item for item in documents
                if args.expected_source.casefold() in str(item.get("name") or "").casefold()
            ),
            documents[0] if documents else None,
        )
        if document is None:
            raise RuntimeError("knowledge base has no accessible documents")

        response = await client.get(
            f"/api/v1/documents/{document['id']}/preview", headers=headers
        )
        response.raise_for_status()
        preview = response.json()
        if not str(preview.get("content") or "").strip():
            raise RuntimeError("document preview is empty")

        response = await client.post(
            "/api/v1/chat/sessions",
            json={"title": "v4-plus-production-smoke", "kb_ids": [kb_id], "scenario": "knowledge_base"},
            headers=headers,
        )
        response.raise_for_status()
        session_id = str(response.json()["id"])
        answer: list[str] = []
        citations: list[dict] = []
        pending = ""
        try:
            async with client.stream(
                "POST",
                f"/api/v1/chat/sessions/{session_id}/messages/stream",
                json={"content": args.question, "scenario": "knowledge_base"},
                headers=headers,
            ) as stream:
                stream.raise_for_status()
                async for chunk in stream.aiter_text():
                    pending += chunk.replace("\r\n", "\n")
                    while "\n\n" in pending:
                        block, pending = pending.split("\n\n", 1)
                        parsed = _parse_sse(block)
                        if parsed is None:
                            continue
                        event, payload = parsed
                        if event == "delta":
                            answer.append(str(payload.get("text") or ""))
                        elif event == "citation":
                            citations.append(payload)
                        elif event == "done" and not citations:
                            citations.extend(payload.get("citations") or [])
                        elif event == "error":
                            raise RuntimeError(f"SSE error: {payload}")
        finally:
            delete_response = await client.delete(
                f"/api/v1/chat/sessions/{session_id}", headers=headers
            )
            delete_response.raise_for_status()

        final_answer = "".join(answer).strip()
        if not final_answer:
            raise RuntimeError("stream returned no answer")
        citation_names = [
            document_names.get(str(item.get("document_id") or ""), str(item.get("document_name") or ""))
            for item in citations
        ]
        return {
            "username": args.username,
            "knowledge_base_id": kb_id,
            "document_count": len(documents),
            "preview_document": preview.get("filename"),
            "preview_characters": len(str(preview.get("content") or "")),
            "answer_characters": len(final_answer),
            "citation_count": len(citations),
            "expected_source_hit": any(
                args.expected_source.casefold() in name.casefold()
                for name in citation_names
            ),
            "session_deleted": True,
        }


def _parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser()
    parser.add_argument("--base-url", default="http://127.0.0.1:8010")
    parser.add_argument("--username", required=True)
    parser.add_argument("--password", required=True)
    parser.add_argument("--kb-name", required=True)
    parser.add_argument("--expected-source", required=True)
    parser.add_argument("--question", required=True)
    parser.add_argument("--timeout", type=float, default=300)
    return parser.parse_args()


def main() -> int:
    result = asyncio.run(run(_parse_args()))
    print(json.dumps(result, ensure_ascii=False))
    return 0 if result["expected_source_hit"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
