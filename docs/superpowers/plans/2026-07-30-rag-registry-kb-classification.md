# RAG Registry 与知识库分类修正实现计划

> **面向 AI 代理的工作者：** 必需子技能：使用 superpowers:subagent-driven-development（推荐）或 superpowers:executing-plans 逐任务实现此计划。步骤使用复选框（`- [ ]`）语法来跟踪进度。

**目标：** 修复智能问答因 LLM 客户端注册错位返回 `AttributeError`，并按方案 A 修正默认知识库与研究中心二级标签命名。

**架构：** 保留现有“一级知识库 + 文档标签”模型。将客户端注册发现限定到对应模块，避免 embedding/reranker 覆盖 `llm_registry`；将默认知识库和研究中心标签常量调整为业务命名。

**技术栈：** FastAPI、SQLAlchemy、Pydantic、pytest。

---

## 文件结构

- 修改：`backend/app/registries.py` — 限定各 registry 只发现对应模块，避免同 key 覆盖。
- 修改：`backend/app/services/seed.py` — 修正默认知识库名称与研究中心标签常量。
- 测试：`backend/tests/test_chat.py` — 覆盖 `get_llm_client()` 必须返回支持 `stream()` 的 LLM 客户端。
- 测试：`backend/tests/test_knowledge_bases.py` — 覆盖默认知识库种子和标签接口命名。

### 任务 1：修复 LLM registry 错位

**文件：**
- 修改：`backend/app/registries.py`
- 测试：`backend/tests/test_chat.py`

- [ ] **步骤 1：编写失败的测试**

```python
def test_discover_all_keeps_llm_registry_on_streaming_client():
    from app.registries import discover_all
    from app.services.rag_components import get_llm_client

    discover_all()

    client = get_llm_client()
    assert client.__class__.__name__ == "LLMClient"
    assert hasattr(client, "stream")
```

- [ ] **步骤 2：运行测试验证失败**

运行：`pytest -q tests/test_chat.py::test_discover_all_keeps_llm_registry_on_streaming_client`

预期：FAIL，断言显示实际类为 `RerankerClient`。

- [ ] **步骤 3：编写最少实现代码**

将 `discover_all()` 从扫描整个 `app.clients` 包改为只注册 `app.clients.llm_client`：

```python
def _discover_module(module_path: str, registry: Registry, key_fn: Callable[[Any], str]) -> None:
    try:
        mod = importlib.import_module(module_path)
    except ModuleNotFoundError:
        return
    if hasattr(mod, "register"):
        mod.register(registry, key_fn)


def discover_all() -> None:
    _discover("app.parsers", parser_registry, lambda p: p.content_types())
    _discover_module("app.clients.llm_client", llm_registry, lambda c: c.backend_name())
    _discover("app.vector_stores", vector_store_registry, lambda v: v.store_name())
    _discover("app.chunking", chunker_registry, lambda c: c.name)
```

- [ ] **步骤 4：运行测试验证通过**

运行：`cd /root/autodl-tmp/my-rag/backend && pytest -q tests/test_chat.py::test_discover_all_keeps_llm_registry_on_streaming_client`

预期：PASS。

### 任务 2：修正默认知识库与研究中心标签

**文件：**
- 修改：`backend/app/services/seed.py`
- 测试：`backend/tests/test_knowledge_bases.py`

- [ ] **步骤 1：编写失败的测试**

```python
def test_default_knowledge_base_names_and_research_tags_match_business_classification():
    from app.services.seed import DEFAULT_KB, RESEARCH_TAGS

    assert [item["name"] for item in DEFAULT_KB] == [
        "运输风险案件知识库",
        "研究中心知识库",
        "通用知识库",
    ]
    assert RESEARCH_TAGS == [
        "课题研究库",
        "技术支持库",
        "标准规范库",
        "保单条款库",
        "法律法规库",
        "行业报告库",
        "未分类",
    ]
```

- [ ] **步骤 2：运行测试验证失败**

运行：`cd /root/autodl-tmp/my-rag/backend && pytest -q tests/test_knowledge_bases.py::test_default_knowledge_base_names_and_research_tags_match_business_classification`

预期：FAIL，默认名称仍是旧值。

- [ ] **步骤 3：编写最少实现代码**

更新 `backend/app/services/seed.py` 中的常量：

```python
DEFAULT_KB = [
    {"name": "运输风险案件知识库", "description": "运输风险案件相关资料"},
    {"name": "研究中心知识库", "description": "研究中心知识库"},
    {"name": "通用知识库", "description": "通用知识库"},
]

RESEARCH_TAGS = [
    "课题研究库", "技术支持库", "标准规范库",
    "保单条款库", "法律法规库", "行业报告库", "未分类",
]
```

- [ ] **步骤 4：运行测试验证通过**

运行：`cd /root/autodl-tmp/my-rag/backend && pytest -q tests/test_knowledge_bases.py::test_default_knowledge_base_names_and_research_tags_match_business_classification`

预期：PASS。

### 任务 3：回归验证

**文件：**
- 测试：`backend/tests/test_chat.py`
- 测试：`backend/tests/test_knowledge_bases.py`

- [ ] **步骤 1：运行针对性测试**

运行：`cd /root/autodl-tmp/my-rag/backend && pytest -q tests/test_chat.py tests/test_knowledge_bases.py`

预期：全部 PASS。

- [ ] **步骤 2：运行最小手工验证脚本**

运行：

```bash
cd /root/autodl-tmp/my-rag/backend && python - <<'PY'
from app.registries import discover_all
from app.services.rag_components import get_llm_client
from app.services.seed import DEFAULT_KB, RESEARCH_TAGS

discover_all()
client = get_llm_client()
print(type(client).__name__, hasattr(client, "stream"))
print([item["name"] for item in DEFAULT_KB])
print(RESEARCH_TAGS)
PY
```

预期输出包含 `LLMClient True`、三个新知识库名称、七个研究中心标签。

## 自检

- 规格覆盖度：覆盖了智能问答 `AttributeError` 根因与方案 A 分类命名。
- 占位符扫描：无占位符、无未定义步骤。
- 类型一致性：测试使用现有 `discover_all()`、`get_llm_client()`、`DEFAULT_KB`、`RESEARCH_TAGS`。
