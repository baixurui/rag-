#!/usr/bin/env python3
"""Upload all files from /root/autodl-tmp/data to the enterprise KB."""
import asyncio, httpx
from pathlib import Path

BASE = "http://localhost:8010/api/v1"
DATA = Path("/root/autodl-tmp/data")
CT = {"pdf":"application/pdf","docx":"application/vnd.openxmlformats-officedocument.wordprocessingml.document","doc":"application/msword"}

async def main():
    async with httpx.AsyncClient(timeout=300) as c:
        r = await c.post(f"{BASE}/auth/login", json={"username":"admin","password":"admin123"})
        token = r.json()["access_token"]
        headers = {"Authorization": f"Bearer {token}"}

        r = await c.post(f"{BASE}/knowledge-bases", headers=headers, json={"name":"企业知识库","description":"企业产品文档库"})
        kb = r.json()
        kb_id = kb["id"]
        print(f"知识库: {kb_id[:8]}...")

        files = sorted(f for f in DATA.iterdir() if f.is_file() and f.suffix.lower().lstrip(".") in CT)
        ok = fail = 0
        for i, fp in enumerate(files, 1):
            mime = CT[fp.suffix.lower().lstrip(".")]
            try:
                with open(fp, "rb") as f:
                    r = await c.post(f"{BASE}/knowledge-bases/{kb_id}/documents", headers=headers, files={"file": (fp.name, f, mime)})
                if r.status_code == 201:
                    doc_id = r.json()["id"]
                    if fp.suffix.lower() != ".doc":
                        await c.post(f"{BASE}/documents/{doc_id}/process", headers=headers, json={})
                    ok += 1
                    if i % 5 == 0: print(f"  [{i}/{len(files)}] ok")
            except Exception as e:
                fail += 1
                print(f"  [{i}/{len(files)}] ERR: {fp.name} {e}")
        print(f"\nDone: {ok} ok, {fail} fail")
        r = await c.get(f"{BASE}/knowledge-bases/{kb_id}", headers=headers)
        print(f"Docs: {r.json()['document_count']}")

asyncio.run(main())
