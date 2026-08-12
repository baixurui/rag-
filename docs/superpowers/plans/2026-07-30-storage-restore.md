# 历史文件与测试账号恢复实现计划

> **面向 AI 代理的工作者：** 必需子技能：使用 superpowers:subagent-driven-development（推荐）或 superpowers:executing-plans 逐任务实现此计划。步骤使用复选框（`- [ ]`）语法来跟踪进度。

**目标：** 编写安全、幂等的恢复脚本，从历史 storage 文件恢复当前数据库中的测试账号、知识库、文档记录、切块和 Qdrant 索引。

**架构：** 新增 `backend/scripts/restore_from_storage.py`，把文件扫描、账号 upsert、知识库 upsert、文档登记和批量处理拆成小函数。默认 dry-run 只输出计划，`--execute` 才写库和调用现有 `process_doc()`。

**技术栈：** Python 3.12、SQLAlchemy AsyncSession、FastAPI 既有模型与服务、pytest。

---

## 文件结构

- 创建：`backend/scripts/restore_from_storage.py` — CLI 恢复脚本和可测试 helper。
- 创建：`backend/tests/test_restore_from_storage.py` — 恢复脚本单元测试。
- 创建：`docs/restore-from-storage.md` — 用户运行说明和注意事项。
- 使用：`backend/app/models/user.py`、`backend/app/models/knowledge_base.py`、`backend/app/models/document.py`、`backend/app/models/kb_admin.py`。
- 使用：`backend/app/services/document_service.py` 的 `_guess_type()` 和 `process_doc()`。

## 任务 1：文件扫描与文件名解析

**文件：**
- 创建：`backend/scripts/restore_from_storage.py`
- 创建：`backend/tests/test_restore_from_storage.py`

- [ ] **步骤 1：编写失败测试**

```python
from pathlib import Path

from scripts.restore_from_storage import original_filename, scan_files


def test_original_filename_strips_uuid_prefix():
    assert original_filename("20adec36-f6ef-4f24-b843-8df279c87b03-增氧片.docx") == "增氧片.docx"
    assert original_filename("普通文件.pdf") == "普通文件.pdf"


def test_scan_files_deduplicates_and_skips_missing_dirs(tmp_path):
    existing = tmp_path / "files"
    existing.mkdir()
    doc = existing / "a.docx"
    doc.write_bytes(b"x")
    ignored = existing / "a.tmp"
    ignored.write_bytes(b"x")

    result = scan_files([existing, existing, tmp_path / "missing"])

    assert result == [doc]
```

- [ ] **步骤 2：运行测试验证失败**

运行：`cd /root/autodl-tmp/my-rag/backend && python -m pytest tests/test_restore_from_storage.py::test_original_filename_strips_uuid_prefix tests/test_restore_from_storage.py::test_scan_files_deduplicates_and_skips_missing_dirs -q`

预期：FAIL，模块 `scripts.restore_from_storage` 不存在。

- [ ] **步骤 3：最小实现**

```python
from __future__ import annotations

from pathlib import Path
import re

SUPPORTED_SUFFIXES = {".pdf", ".docx", ".doc", ".xlsx", ".txt", ".md", ".csv", ".png", ".jpg", ".jpeg"}
UUID_PREFIX = re.compile(r"^[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12}-")


def original_filename(name: str) -> str:
    return UUID_PREFIX.sub("", name)


def scan_files(sources: list[Path]) -> list[Path]:
    seen: set[Path] = set()
    files: list[Path] = []
    for source in sources:
        if not source.exists():
            continue
        for path in sorted(source.iterdir()):
            resolved = path.resolve()
            if path.is_file() and path.suffix.lower() in SUPPORTED_SUFFIXES and resolved not in seen:
                seen.add(resolved)
                files.append(path)
    return files
```

- [ ] **步骤 4：运行测试验证通过**

运行同步骤 2，预期 PASS。

## 任务 2：测试账号和目标知识库 upsert

**文件：**
- 修改：`backend/scripts/restore_from_storage.py`
- 修改：`backend/tests/test_restore_from_storage.py`

- [ ] **步骤 1：编写失败测试**

```python
import asyncio

from app.db.session import session_scope
from app.models.kb_admin import KbAdmin
from app.models.knowledge_base import KnowledgeBase
from app.models.user import User, UserRole
from scripts.restore_from_storage import ensure_restore_principals
from sqlalchemy import select


def _run(coro):
    return asyncio.run(coro)


def test_ensure_restore_principals_creates_users_kb_and_kb_admin():
    result = _run(ensure_restore_principals("历史文件恢复"))

    async def _load():
        async with session_scope() as db:
            users = {u.username: u for u in (await db.execute(select(User))).scalars().all()}
            kb = (await db.execute(select(KnowledgeBase).where(KnowledgeBase.name == "历史文件恢复"))).scalar_one()
            link = await db.get(KbAdmin, (users["kbadmin"].id, kb.id))
            return users, kb, link

    users, kb, link = _run(_load())
    assert users["admin"].role == UserRole.SUPER_ADMIN
    assert users["kbadmin"].role == UserRole.ADMIN
    assert users["auditor"].role == UserRole.AUDITOR
    assert users["normaluser"].role == UserRole.USER
    assert kb.owner_id == users["admin"].id
    assert link is not None
    assert result.kb_id == kb.id
```

- [ ] **步骤 2：运行测试验证失败**

运行：`cd /root/autodl-tmp/my-rag/backend && python -m pytest tests/test_restore_from_storage.py::test_ensure_restore_principals_creates_users_kb_and_kb_admin -q`

预期：FAIL，函数不存在。

- [ ] **步骤 3：最小实现**

实现 `RestorePrincipals` dataclass、`ensure_restore_principals()`、内部 `_upsert_user()`。密码使用 `hash_password("test123")`，admin 使用 `admin123` 仅在不存在时创建。

- [ ] **步骤 4：运行测试验证通过**

运行同步骤 2，预期 PASS。

## 任务 3：dry-run 不写库，execute 才登记文档

**文件：**
- 修改：`backend/scripts/restore_from_storage.py`
- 修改：`backend/tests/test_restore_from_storage.py`

- [ ] **步骤 1：编写失败测试**

```python
import asyncio

from app.db.session import session_scope
from app.models.document import Document
from scripts.restore_from_storage import RestoreOptions, restore_from_storage
from sqlalchemy import select


def _run(coro):
    return asyncio.run(coro)


def test_restore_dry_run_does_not_create_documents(tmp_path):
    source = tmp_path / "files"
    source.mkdir()
    (source / "11111111-1111-1111-1111-111111111111-a.txt").write_text("hello", encoding="utf-8")

    summary = _run(restore_from_storage(RestoreOptions(sources=[source], execute=False, skip_processing=True)))

    async def _count_docs():
        async with session_scope() as db:
            return len((await db.execute(select(Document))).scalars().all())

    assert summary.scanned == 1
    assert summary.registered == 0
    assert _run(_count_docs()) == 0


def test_restore_execute_registers_document_once(tmp_path):
    source = tmp_path / "files"
    source.mkdir()
    (source / "11111111-1111-1111-1111-111111111111-a.txt").write_text("hello", encoding="utf-8")

    first = _run(restore_from_storage(RestoreOptions(sources=[source], execute=True, skip_processing=True)))
    second = _run(restore_from_storage(RestoreOptions(sources=[source], execute=True, skip_processing=True)))

    async def _count_docs():
        async with session_scope() as db:
            docs = list((await db.execute(select(Document))).scalars().all())
            return len(docs), docs[0].filename, docs[0].storage_path

    count, filename, storage_path = _run(_count_docs())
    assert first.registered == 1
    assert second.skipped_existing == 1
    assert count == 1
    assert filename == "a.txt"
    assert storage_path.endswith("a.txt")
```

- [ ] **步骤 2：运行测试验证失败**

运行：`cd /root/autodl-tmp/my-rag/backend && python -m pytest tests/test_restore_from_storage.py::test_restore_dry_run_does_not_create_documents tests/test_restore_from_storage.py::test_restore_execute_registers_document_once -q`

预期：FAIL，`RestoreOptions` 和 `restore_from_storage` 不存在。

- [ ] **步骤 3：最小实现**

实现：

- `RestoreOptions` dataclass：`sources`、`execute`、`limit`、`kb_name`、`skip_processing`。
- `RestoreSummary` dataclass：`scanned`、`registered`、`skipped_existing`、`processed`、`failed`、`errors`、`kb_id`。
- `restore_from_storage()`：dry-run 只扫描；execute 时调用 `ensure_restore_principals()`、按 `storage_path` 去重创建 `Document`，更新 `KnowledgeBase.document_count`。

- [ ] **步骤 4：运行测试验证通过**

运行同步骤 2，预期 PASS。

## 任务 4：批量处理调用现有 `process_doc()`

**文件：**
- 修改：`backend/scripts/restore_from_storage.py`
- 修改：`backend/tests/test_restore_from_storage.py`

- [ ] **步骤 1：编写失败测试**

```python
import asyncio

from scripts import restore_from_storage as restore_script
from scripts.restore_from_storage import RestoreOptions, restore_from_storage


def _run(coro):
    return asyncio.run(coro)


def test_restore_execute_processes_registered_documents(tmp_path, monkeypatch):
    source = tmp_path / "files"
    source.mkdir()
    (source / "a.txt").write_text("hello", encoding="utf-8")
    processed = []

    async def fake_process_doc(document_id, payload, user):
        processed.append((document_id, user.username))

    monkeypatch.setattr(restore_script, "process_doc", fake_process_doc)

    summary = _run(restore_from_storage(RestoreOptions(sources=[source], execute=True, skip_processing=False)))

    assert summary.registered == 1
    assert summary.processed == 1
    assert len(processed) == 1
    assert processed[0][1] == "admin"
```

- [ ] **步骤 2：运行测试验证失败**

运行：`cd /root/autodl-tmp/my-rag/backend && python -m pytest tests/test_restore_from_storage.py::test_restore_execute_processes_registered_documents -q`

预期：FAIL，当前未调用处理逻辑。

- [ ] **步骤 3：最小实现**

在 execute 且未 `skip_processing` 时，对本次新登记的 document id 逐个调用：

```python
await process_doc(document_id, ProcessRequest(), admin_user)
```

捕获单文件异常并写入 `summary.errors`。

- [ ] **步骤 4：运行测试验证通过**

运行同步骤 2，预期 PASS。

## 任务 5：CLI 与文档

**文件：**
- 修改：`backend/scripts/restore_from_storage.py`
- 创建：`docs/restore-from-storage.md`

- [ ] **步骤 1：编写 CLI 测试**

```python
from scripts.restore_from_storage import parse_args


def test_parse_args_defaults_to_dry_run():
    options = parse_args([])

    assert options.execute is False
    assert options.kb_name == "历史文件恢复"
    assert options.skip_processing is False
```

- [ ] **步骤 2：运行测试验证失败**

运行：`cd /root/autodl-tmp/my-rag/backend && python -m pytest tests/test_restore_from_storage.py::test_parse_args_defaults_to_dry_run -q`

预期：FAIL，`parse_args` 不存在。

- [ ] **步骤 3：实现 CLI**

添加 `parse_args(argv)` 和 `main()`，默认 source 为 `/root/autodl-tmp/my-rag/storage/files` 与 `/root/autodl-tmp/my-rag/backend/storage/files`。

- [ ] **步骤 4：编写文档**

`docs/restore-from-storage.md` 包含：预览命令、小批量执行、全量执行、验证账号、验证知识库、风险提示。

- [ ] **步骤 5：运行脚本 dry-run 验证**

运行：`cd /root/autodl-tmp/my-rag/backend && python scripts/restore_from_storage.py --limit 3`

预期：输出 `DRY RUN`，显示扫描数量，不创建数据库记录。

## 任务 6：完整验证

**文件：**
- 全部修改文件。

- [ ] **步骤 1：运行恢复脚本测试**

运行：`cd /root/autodl-tmp/my-rag/backend && python -m pytest tests/test_restore_from_storage.py -q`

预期：全部 PASS。

- [ ] **步骤 2：运行后端完整测试**

运行：`cd /root/autodl-tmp/my-rag/backend && python -m pytest -q`

预期：全部 PASS。

- [ ] **步骤 3：运行小批量 dry-run**

运行：`cd /root/autodl-tmp/my-rag/backend && python scripts/restore_from_storage.py --limit 5`

预期：不写库，输出将要导入的文件数量和目标 KB 名称。

- [ ] **步骤 4：执行小批量恢复**

运行：`cd /root/autodl-tmp/my-rag/backend && python scripts/restore_from_storage.py --execute --limit 5`

预期：创建测试账号、目标知识库、登记 5 个文档并处理。若个别文档解析失败，脚本输出失败文件和原因，但进程退出码仍为 0。

- [ ] **步骤 5：验证接口可见**

运行 admin 登录后请求 `/api/v1/admin/users` 和 `/api/v1/knowledge-bases`。

预期：能看到 `kbadmin`、`auditor`、`normaluser`，以及 `历史文件恢复` 知识库。

## 自检结果

- 规格覆盖：账号恢复、KB 创建、KB 管理员绑定、文件扫描、文档登记、解析切块、Qdrant 入库、dry-run、幂等和文档均有任务覆盖。
- 占位符扫描：无待定项。
- 类型一致性：`RestoreOptions`、`RestoreSummary`、`RestorePrincipals` 在计划中定义后使用。
- 范围控制：不恢复原 owner/KB 名，不删除历史文件，不改前端。
