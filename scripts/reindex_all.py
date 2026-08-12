"""Re-process all documents in the knowledge base."""
import asyncio
import httpx


async def main():
    async with httpx.AsyncClient(timeout=300) as cli:
        # Login
        r = await cli.post("http://localhost:8010/api/v1/auth/login",
                           json={"username": "admin", "password": "admin123"})
        token = r.json()["access_token"]
        headers = {"Authorization": f"Bearer {token}"}

        kb_id = "c47b3dc0-e812-42cb-8c12-8f6676c67178"
        r = await cli.get(f"http://localhost:8010/api/v1/knowledge-bases/{kb_id}/documents",
                          headers=headers)
        docs = r.json()
        total = len(docs)

        for i, doc in enumerate(docs, 1):
            name = doc["name"][:60]
            doc_id = doc["id"]
            try:
                r = await cli.post(
                    f"http://localhost:8010/api/v1/documents/{doc_id}/process",
                    headers=headers, json={},
                )
                data = r.json()
                chunks = data.get("chunk_count", 0)
                status = data.get("parse_status", "?")
                print(f"[{i}/{total}] {status:8s} {chunks:4d} chunks  {name}")
            except Exception as e:
                print(f"[{i}/{total}] ERROR  {name}: {e}")


asyncio.run(main())
