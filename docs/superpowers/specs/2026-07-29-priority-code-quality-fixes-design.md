# 第一批代码质量修复设计

日期：2026-07-29

## 目标

本轮只修复全局审查中优先级最高、范围清晰的四类问题：

1. 删除生产文档处理接口中的 `force_error` 测试开关。
2. 让聊天反馈提交复用统一前端 API client。
3. 清理 `KnowledgeBasePage` 中剩余静默异步失败。
4. 修复多文件上传占位项共用空 ID 导致的状态错乱。

## 非目标

- 不重构全局 API client 架构。
- 不处理 `MineruParser` 路径配置、依赖版本锁定、`.env` 清理等后续建议项。
- 不做 UI 视觉改版。
- 不引入新的状态管理库或全局错误提示系统。

## 后端设计

`ProcessRequest` 不再包含 `force_error` 字段。文档处理失败只能来自真实解析、分块、向量化或持久化流程。`process_doc` 删除测试开关分支，保持原有正常处理和异常处理路径不变。

测试侧如果依赖 `force_error` 制造失败，需要改成 monkeypatch parser 或 registry，让失败来自真实调用链中的异常。这样接口契约不会暴露测试能力，测试仍能覆盖失败状态写入。

## 前端反馈设计

`FeedbackButtons` 使用 `requestJson` 提交 `/messages/{messageId}/feedback`。提交前先保存上一个值，做乐观更新；请求失败时恢复旧值并显示轻量错误文案。

该组件不直接读取 `window.__accessToken`，也不直接拼接 `/api/v1`。认证、base URL 和错误解析继续由 `client.ts` 负责。

## 前端上传设计

上传 placeholder 使用 `upload-${crypto.randomUUID()}` 生成临时 ID，并写入文档对象的 `id` 字段。每个文件上传成功后只替换对应临时 ID 的占位项；失败时只移除对应占位项并设置错误信息。

批量上传结束后的刷新失败不再静默吞掉，而是保留当前列表并展示“刷新文档列表失败”的错误。这样不会因为刷新失败丢失已上传的局部状态。

## 异步错误处理设计

`KnowledgeBasePage` 中剩余空 catch 改为可见错误：

- 上传结束刷新失败：`setError('刷新文档列表失败: ...')`
- 文档预览失败：`setError('预览文档失败: ...')`

错误信息保持页面现有 `error` 渲染方式，不引入新抽象。

## 测试与验证

后端按 TDD 调整或新增失败用例，先确认旧接口行为不符合新契约，再实现修复。前端优先使用现有构建验证；如果已有测试基础能覆盖组件行为，则补充最小测试，否则不新增测试框架。

最终验证命令：

- `cd backend && pytest tests/test_documents.py`
- `cd backend && python -m compileall -q app`
- `cd frontend && npm run build`
- `rg -n '^(<<<<<<<|=======|>>>>>>>)' ...` 确认无冲突标记
- `rg` 扫描确认目标文件无剩余空 catch 模式

## 风险控制

改动限制在以下文件及必要测试：

- `backend/app/schemas/document.py`
- `backend/app/services/document_service.py`
- `backend/tests/test_documents.py` 或相关文档测试
- `frontend/src/components/chat/FeedbackButtons.tsx`
- `frontend/src/pages/KnowledgeBasePage.tsx`

不修改运行时数据、不清理数据库、不调整部署脚本。