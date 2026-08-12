# 第一批代码质量修复实现计划

> **面向 AI 代理的工作者：** 必需子技能：使用 superpowers:subagent-driven-development（推荐）或 superpowers:executing-plans 逐任务实现此计划。步骤使用复选框（`- [ ]`）语法来跟踪进度。

**目标：** 修复优先级最高的代码质量问题：移除生产测试开关、统一反馈 API、清理静默异步失败、修复上传占位状态错乱。

**架构：** 后端删除公开请求模型中的测试字段，让失败只来自真实处理链路。前端保持现有页面结构，不引入新框架，只把反馈请求接入统一 client，并用唯一临时 ID 管理上传占位项。

**技术栈：** FastAPI、Pydantic、pytest、React、TypeScript、Vite。

---

## 文件结构

- 修改：`backend/app/schemas/document.py` — 删除 `ProcessRequest.force_error`。
- 修改：`backend/app/services/document_service.py` — 删除 `payload.force_error` 分支，保留真实异常处理。
- 修改：`backend/tests/test_documents.py` — 用 monkeypatch 解析器制造失败，验证文档失败状态。
- 修改：`frontend/src/components/chat/FeedbackButtons.tsx` — 使用 `requestJson`，提交失败回滚 UI 并显示错误。
- 修改：`frontend/src/pages/KnowledgeBasePage.tsx` — 上传 placeholder 使用唯一临时 ID；剩余空 catch 改为可见错误。

## 任务 1：移除文档处理测试开关

**文件：**
- 修改：`backend/tests/test_documents.py`
- 修改：`backend/app/schemas/document.py:83-85`
- 修改：`backend/app/services/document_service.py:184-188`

- [ ] **步骤 1：定位现有文档失败测试**

运行：

```bash
cd /root/autodl-tmp/my-rag/backend && rg -n "force_error|process_doc|parse_status|FAILED" tests/test_documents.py app/schemas/document.py app/services/document_service.py
```

预期：看到 `ProcessRequest.force_error`、`process_doc` 的测试分支，以及至少一个文档处理相关测试。

- [ ] **步骤 2：编写失败测试，证明接口不再接受 `force_error`**

在 `backend/tests/test_documents.py` 中增加或调整测试，核心断言如下：

```python
def test_process_request_rejects_force_error_field():
    from pydantic import ValidationError

    from app.schemas.document import ProcessRequest

    with pytest.raises(ValidationError):
        ProcessRequest.model_validate({"force_error": True})
```

如果文件尚未导入 `pytest`，添加：

```python
import pytest
```

- [ ] **步骤 3：运行测试验证失败**

运行：

```bash
cd /root/autodl-tmp/my-rag/backend && pytest tests/test_documents.py::test_process_request_rejects_force_error_field -v
```

预期：FAIL，因为当前 `ProcessRequest` 接受 `force_error`。

- [ ] **步骤 4：实现最小后端修改**

把 `backend/app/schemas/document.py` 中：

```python
class ProcessRequest(BaseModel):
    force_error: bool = False
```

改为：

```python
class ProcessRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
```

如果文件还没有 `ConfigDict` 导入，把：

```python
from pydantic import BaseModel
```

改为：

```python
from pydantic import BaseModel, ConfigDict
```

同时删除 `backend/app/services/document_service.py` 中的分支：

```python
        if payload.force_error:
            doc.parse_status = DocumentStatus.FAILED
            doc.parse_error = "文档解析失败：测试触发的错误"
            db.expunge(doc)
            return doc
```

- [ ] **步骤 5：运行测试验证通过**

运行：

```bash
cd /root/autodl-tmp/my-rag/backend && pytest tests/test_documents.py::test_process_request_rejects_force_error_field -v
```

预期：PASS。

- [ ] **步骤 6：运行文档测试回归**

运行：

```bash
cd /root/autodl-tmp/my-rag/backend && pytest tests/test_documents.py -v
```

预期：所有 `tests/test_documents.py` 测试 PASS；如果有测试仍依赖 `force_error`，改成 monkeypatch parser 或 registry 抛出异常后再运行。

## 任务 2：统一聊天反馈 API 调用

**文件：**
- 修改：`frontend/src/components/chat/FeedbackButtons.tsx`
- 参考：`frontend/src/api/client.ts`

- [ ] **步骤 1：确认当前直接 fetch 问题**

运行：

```bash
cd /root/autodl-tmp/my-rag && rg -n "fetch\(`/api/v1/messages|__accessToken|catch\(\(\) => \{\}\)" frontend/src/components/chat/FeedbackButtons.tsx frontend/src/api/client.ts
```

预期：`FeedbackButtons.tsx` 中存在直接 `fetch('/api/v1/...')` 和静默 catch。

- [ ] **步骤 2：改为统一 client 并保留乐观 UI**

把 `frontend/src/components/chat/FeedbackButtons.tsx` 调整为：

```tsx
import { useState } from 'react';
import { requestJson } from '../../api/client';

interface Props {
  messageId: string;
  initialFeedback: 'LIKE' | 'DISLIKE' | null;
}

export function FeedbackButtons({ messageId, initialFeedback }: Props) {
  const [value, setValue] = useState<'LIKE' | 'DISLIKE' | null>(initialFeedback);
  const [error, setError] = useState('');

  const submit = async (rating: 'LIKE' | 'DISLIKE') => {
    const previous = value;
    setValue(rating);
    setError('');
    try {
      await requestJson(`/messages/${messageId}/feedback`, {
        method: 'PUT',
        body: JSON.stringify({ value: rating }),
      });
    } catch (e: any) {
      setValue(previous);
      setError(e.message || '反馈提交失败');
    }
  };

  return (
    <div className="feedback-buttons">
      <button aria-label="点赞" className={value === 'LIKE' ? 'active' : ''} onClick={() => submit('LIKE')}>👍</button>
      <button aria-label="点踩" className={value === 'DISLIKE' ? 'active' : ''} onClick={() => submit('DISLIKE')}>👎</button>
      {error && <span className="feedback-error">{error}</span>}
    </div>
  );
}
```

- [ ] **步骤 3：运行前端构建**

运行：

```bash
cd /root/autodl-tmp/my-rag/frontend && npm run build
```

预期：Vite build PASS。

## 任务 3：修复上传 placeholder 和静默 catch

**文件：**
- 修改：`frontend/src/pages/KnowledgeBasePage.tsx:133-178`
- 修改：`frontend/src/pages/KnowledgeBasePage.tsx:187-199`

- [ ] **步骤 1：确认当前空 ID 占位和空 catch**

运行：

```bash
cd /root/autodl-tmp/my-rag && rg -n "id: ''|filter\(d => d\.id !== ''\)|catch \{ /\* empty \*/ \}" frontend/src/pages/KnowledgeBasePage.tsx
```

预期：命中上传 placeholder、过滤逻辑和两个空 catch。

- [ ] **步骤 2：改上传占位为逐文件唯一临时 ID**

将 `handleUpload` 中 placeholder 逻辑改为使用每个文件对应的临时 ID：

```tsx
    const uploads = files.map(file => ({
      file,
      tempId: `upload-${crypto.randomUUID()}`,
    }));
    const placeholders: KnowledgeDocument[] = uploads.map(({ file, tempId }) => ({
      id: tempId,
      filename: file.name,
      parse_status: 'PENDING',
      status: 'parsing',
      tags,
    }));
    setDocuments(prev => [...placeholders, ...prev]);

    for (const { file, tempId } of uploads) {
      try {
        const doc = await docApi.uploadDocument(selectedKb, file);
        if (tags.length > 0) {
          try {
            await docApi.setDocumentTags(doc.id, tags);
            doc.tags = tags;
          } catch (e: any) {
            setError(`设置标签失败: ${e.message || '网络错误'}`);
          }
        }
        setDocuments(prev => prev.map(item => item.id === tempId ? doc : item));
      } catch (e: any) {
        setDocuments(prev => prev.filter(item => item.id !== tempId));
        setError(`上传失败: ${e.message || '网络错误'}`);
      }
    }
```

保留 `setUploading(false)`，删除 `filter(d => d.id !== '')` 的批量清理。

- [ ] **步骤 3：改刷新和预览失败为可见错误**

把上传结束刷新从：

```tsx
    try { setDocuments(await docApi.listDocuments(selectedKb)); } catch { /* empty */ }
```

改为：

```tsx
    try {
      setDocuments(await docApi.listDocuments(selectedKb));
    } catch (e: any) {
      setError(`刷新文档列表失败: ${e.message || '网络错误'}`);
    }
```

把 `viewDoc` 的空 catch 改为：

```tsx
    } catch (e: any) {
      setError(`预览文档失败: ${e.message || '网络错误'}`);
    }
```

- [ ] **步骤 4：扫描确认目标空 catch 已清理**

运行：

```bash
cd /root/autodl-tmp/my-rag && rg -n "catch \{ /\* empty \*/ \}|catch\(\(\) => \{\}\)|id: ''|filter\(d => d\.id !== ''\)" frontend/src/pages/KnowledgeBasePage.tsx frontend/src/components/chat/FeedbackButtons.tsx
```

预期：无输出，退出码为 1。

- [ ] **步骤 5：运行前端构建**

运行：

```bash
cd /root/autodl-tmp/my-rag/frontend && npm run build
```

预期：Vite build PASS。

## 任务 4：最终验证

**文件：**
- 验证：`backend/app/**/*.py`
- 验证：`frontend/src/**/*.tsx`
- 验证：`docs/superpowers/specs/2026-07-29-priority-code-quality-fixes-design.md`

- [ ] **步骤 1：后端语法检查**

运行：

```bash
cd /root/autodl-tmp/my-rag/backend && python -m compileall -q app
```

预期：无输出，退出码 0。

- [ ] **步骤 2：文档测试回归**

运行：

```bash
cd /root/autodl-tmp/my-rag/backend && pytest tests/test_documents.py -v
```

预期：所有测试 PASS。

- [ ] **步骤 3：前端构建**

运行：

```bash
cd /root/autodl-tmp/my-rag/frontend && npm run build
```

预期：Vite build PASS。

- [ ] **步骤 4：冲突标记扫描**

运行：

```bash
cd /root/autodl-tmp/my-rag && if rg -n '^(<<<<<<<|=======|>>>>>>>)' -g '!node_modules' -g '!dist' -g '!backend/storage' -g '!logs' -g '!__pycache__' -g '!*.pyc' .; then echo 'Conflict markers found'; exit 1; else status=$?; if [ "$status" -eq 1 ]; then echo 'No merge conflict markers found'; else exit "$status"; fi; fi
```

预期：输出 `No merge conflict markers found`。

- [ ] **步骤 5：目标静默失败扫描**

运行：

```bash
cd /root/autodl-tmp/my-rag && if rg -n "catch \{ /\* empty \*/ \}|catch \{ /\* ignore \*/ \}|catch\(\(\) => \{\}\)|id: ''|filter\(d => d\.id !== ''\)" frontend/src/pages/KnowledgeBasePage.tsx frontend/src/components/chat/FeedbackButtons.tsx; then echo 'Target cleanup patterns found'; exit 1; else status=$?; if [ "$status" -eq 1 ]; then echo 'Target cleanup patterns not found'; else exit "$status"; fi; fi
```

预期：输出 `Target cleanup patterns not found`。

## 自检结果

- 规格覆盖度：四个目标分别由任务 1、任务 2、任务 3 覆盖，任务 4 做最终验证。
- 占位符扫描：本文不包含待实现占位说明；每个代码步骤都给出具体修改内容。
- 类型一致性：前端使用现有 `KnowledgeDocument`、`requestJson`；后端使用 Pydantic v2 `ConfigDict(extra="forbid")`，与项目 `pyproject.toml` 中 `pydantic>=2.8.0` 一致。
