# 任务 3 简报：文档、切块与预览持久化

## 项目位置
项目路径：`D:/myproject/RAG搭建/my-rag`。

## 全局约束
- 只实现文档、切块与预览持久化，不接真实 RAG、向量召回或 UI 重构。
- 遵循 TDD：先写失败测试，运行看到预期失败，再写最少实现，最后运行验证。
- 当前目录不是 git 仓库，不能 commit，也不能依赖 git diff。
- 保持现有 API 合同和项目风格。
- 任务 1/2 已完成：Alembic、数据库 session、用户和知识库持久化可用。

## 目标
把文档上传、文档记录、解析状态、解析文本路径、切块结果和预览从内存字典改为数据库/文件系统持久化。

## 文件
- 修改：`backend/app/services/document_service.py`
- 修改：`backend/tests/test_documents.py`
- 新建：`backend/tests/test_document_persistence.py`

## TDD 步骤
1. 新建 `backend/tests/test_document_persistence.py`，增加重启后文档预览和切块仍可读取测试：

```python
from importlib import reload
from io import BytesIO

from fastapi.testclient import TestClient

from app.main import app
from app.services import document_service
from app.services.auth_service import reset_user_store
from app.services.knowledge_base_service import reset_knowledge_base_store
from tests.test_documents import auth_headers, create_kb


def test_document_preview_and_chunks_survive_restart() -> None:
    reset_user_store()
    reset_knowledge_base_store()
    client = TestClient(app)
    headers = auth_headers(client, "alice")
    kb_id = create_kb(client, headers)
    upload = client.post(
        f"/api/v1/knowledge-bases/{kb_id}/documents",
        headers=headers,
        files=[
            (
                "files",
                (
                    "a.docx",
                    BytesIO(b"hello"),
                    "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
                ),
            )
        ],
    )
    document_id = upload.json()[0]["id"]

    processed = client.post(
        f"/api/v1/documents/{document_id}/process",
        json={"force_error": False},
        headers=headers,
    )
    assert processed.status_code == 200
    assert processed.json()["parse_status"] == "PARSED"

    reload(document_service)
    fresh_client = TestClient(app)
    preview = fresh_client.get(f"/api/v1/documents/{document_id}/preview", headers=headers)
    chunks = fresh_client.get(f"/api/v1/documents/{document_id}/chunks", headers=headers)

    assert preview.status_code == 200
    assert "hello" in preview.json()["content"]
    assert chunks.status_code == 200
    assert chunks.json()["chunks"]
```

2. 运行红灯：`cd backend && python -m pytest tests/test_documents.py tests/test_document_persistence.py -q`。
   - 预期：新增测试失败，因为文档、切块和预览仍依赖模块级内存。

3. 实现最少代码：
   - `document_service.py` 用 `session_scope()` 读写 `Document` 和 `DocumentChunk`。
   - `create_documents()` 保存上传文件到 `file_storage_dir`，创建 `Document` 记录，并保存初始预览文本到 `parsed_storage_dir` 或从原文件路径恢复。
   - `process_document()` 更新 `parse_status`，清理旧切块，创建新 `DocumentChunk`，写入 `parsed_text_path`，更新 `chunk_count`。
   - `get_preview()` 从 `parsed_text_path` 或 `storage_path` 读取内容。
   - `get_chunks()` 从数据库按 `chunk_index` 排序读取。
   - `delete_document()` 删除文档记录并尽量清理关联文件。
   - 保持权限规则：普通用户只能访问自己的文档，管理员可访问全部。

4. 运行绿灯：`cd backend && python -m pytest tests/test_documents.py tests/test_document_persistence.py -q`。
   - 预期：全部通过。

## 报告要求
把完整报告写入：`D:/myproject/RAG搭建/my-rag/docs/superpowers/plans/2026-07-24-core-business-data-persistence-task-3-report.md`。

报告必须包含：
- 状态：DONE / DONE_WITH_CONCERNS / NEEDS_CONTEXT / BLOCKED
- 修改文件清单
- 红灯测试命令和失败摘要
- 绿灯测试命令和通过摘要
- 自审结果
- 未解决疑虑