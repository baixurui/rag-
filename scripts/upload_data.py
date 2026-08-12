"""Batch upload all files from /root/autodl-tmp/data to the RAG knowledge base."""
import asyncio, os, sys, time
from pathlib import Path

import httpx

BASE = "http://localhost:8010/api/v1"
DATA_DIR = Path("/root/autodl-tmp/data")
USERNAME = "admin"
PASSWORD = "admin123"
KB_NAME = "企业知识库"


async def main():
    async with httpx.AsyncClient(timeout=300) as cli:
        # 1. Login
        r = await cli.post(f"{BASE}/auth/login", json={"username": USERNAME, "password": PASSWORD})
        if r.status_code != 200:
            r = await cli.post(f"{BASE}/auth/register", json={"username": USERNAME, "email": f"{USERNAME}@myrag.com", "password": PASSWORD})
            r.raise_for_status()
        token = r.json()["access_token"]
        headers = {"Authorization": f"Bearer {token}"}
        print(f"✅ 登录成功")

        # 2. Create KB
        r = await cli.get(f"{BASE}/knowledge-bases", headers=headers)
        kbs = r.json()
        kb = next((k for k in kbs if k["name"] == KB_NAME), None)
        if not kb:
            r = await cli.post(f"{BASE}/knowledge-bases", headers=headers, json={"name": KB_NAME, "description": "企业产品文档"})
            kb = r.json()
        kb_id = kb["id"]
        print(f"✅ 知识库: {KB_NAME} ({kb_id})")

        # 3. Upload files
        files = sorted(DATA_DIR.iterdir())
        total = len(files)
        success, skip, fail = 0, 0, 0

        for i, fpath in enumerate(files, 1):
            if fpath.is_dir():
                continue
            name = fpath.name
            suffix = fpath.suffix.lower()
            if suffix not in (".docx", ".pdf", ".doc", ".doc", ".txt", ".md"):
                print(f"[{i}/{total}] ⏭ 跳过 {name} (不支持的类型)")
                skip += 1
                continue

            print(f"[{i}/{total}] ⬆ {name} ...", end=" ", flush=True)

            try:
                content_type = {
                    ".pdf": "application/pdf",
                    ".docx": "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
                    ".doc": "application/msword",
                    ".txt": "text/plain",
                }.get(suffix, "application/octet-stream")

                with open(fpath, "rb") as f:
                    r = await cli.post(
                        f"{BASE}/knowledge-bases/{kb_id}/documents",
                        headers=headers,
                        files={"file": (name, f, content_type)},
                    )
                if r.status_code == 201:
                    doc_id = r.json()["id"]
                    # Non-PDF files: process immediately
                    if suffix not in (".pdf",):
                        await cli.post(f"{BASE}/documents/{doc_id}/process", headers=headers, json={})
                    print("✅")
                    success += 1
                else:
                    print(f"❌ {r.status_code}")
                    fail += 1
            except Exception as e:
                print(f"❌ {e}")
                fail += 1

        # 4. Show stats
        print(f"\n📊 上传完成: 成功 {success} 个, 跳过 {skip} 个, 失败 {fail} 个")

        # Re-fetch KB to show document count
        r = await cli.get(f"{BASE}/knowledge-bases/{kb_id}", headers=headers)
        kb = r.json()
        print(f"📊 知识库文档总数: {kb['document_count']}")


if __name__ == "__main__":
    asyncio.run(main())
