# 引用高亮与多轮追问修复设计

## 背景

当前聊天页已有回答正文角标点击链路，`[1]` 会打开右侧 `CitationSplitPanel`。但右侧面板只显示 `citation.snippet`，未拉取源文档全文、未定位对应段落，也没有高亮逻辑。“引用来源”列表仍是普通链接，未进入分屏。后端 `Citation.chunk_id` 已建模，但序列化时 `chunkId` 固定为 `1`，流式完成事件也未返回真实 `chunk_id`。多轮追问已通过 `session_id` 读取历史消息，但当前用户消息和空的 pending assistant 会先写库，再构建上下文，导致 LLM messages 可能包含重复当前问题和空助手消息。

## 目标

1. 引用角标和“引用来源”点击都打开右侧分屏。
2. 右侧分屏加载源文档预览，并在全文上下文中高亮引用对应段落。
3. 后端保存并返回真实 `chunk_id`，同时兼容现有 `chunkId` 字段。
4. 多轮追问构建上下文时排除当前用户消息、空 pending assistant 和空内容历史，避免重复/空消息污染。

## 非目标

- 不实现 PDF 原版分页坐标级高亮。
- 不新增复杂的文档渲染器或 OCR 定位。
- 不改动检索/重排算法本身。
- 不重构聊天页整体布局。

## 推荐方案

采用“文档预览 + 段落高亮”的轻量方案。前端复用现有 `GET /api/v1/documents/{document_id}/preview`，在 `CitationSplitPanel` 内按 `citation.snippet` 从预览文本中定位匹配片段；如果无法精确匹配，则回退显示 snippet 并提示未定位到全文位置。后端保存真实 `chunk_id` 并通过 `chunk_id` 和 `chunkId` 同时暴露给前端。

该方案改动小、符合现有 API 结构，能满足“源文档对应段落高亮”的验收口径，同时避免为当前需求引入更重的溯源服务。

## 前端设计

### 类型

`frontend/src/types/chat.ts` 的 `Citation` 增加：

- `chunk_id?: string | null`
- `chunkId?: string | number | null`
- 兼容后端旧字段 `document_name`、`document_id`、`snippet`

### API

`frontend/src/api/documents.ts` 增加 `getPreview(documentId)`，调用现有 `/documents/{documentId}/preview`。

### 分屏面板

`CitationSplitPanel` 负责：

1. 根据 active citation 的 `document_id` 拉取预览文本。
2. 对 `snippet` 做空白归一化后在全文中定位。
3. 将全文切成 before / match / after 三段，match 使用 `<mark>` 或等价样式高亮。
4. 切换 citation 时重新定位，并滚动/聚焦高亮区域。
5. 失败回退：无 `document_id`、预览为空、请求失败或匹配失败时显示 snippet，并给出简短状态提示。

### 引用来源列表

`MessageList` 中“引用来源”里的每条引用从 `<a href>` 改为按钮式交互，点击调用同一个 `onCiteClick(index, citations)`。这保证正文角标 `[1]` 与引用来源 `[1]` 行为一致。

## 后端设计

### 引用保存

`rag_service.stream_chat` 生成 citations 时附带 `chunk_id = chunk.id`；写入 `Citation` 表时保存该字段；done 事件返回的 citations 也包含 `chunk_id`。

### 引用序列化

`CitationRead` 调整为：

- `chunkId: str | int | None`
- `chunk_id: str | None`

`_serialize_citation` 返回真实 `c.chunk_id`，不再硬编码 `chunkId=1`。`id` 保持旧字段兼容，可继续用 `1` 或后续改为更合理的序号；本次不依赖它。

### 多轮上下文

`conversation_context.get_history` 增加可选排除参数：

- 排除 `exclude_message_ids`
- 排除空内容消息
- 排除非 completed 或 pending 空助手消息

`build_rag_messages` 接收 `exclude_message_ids`，构建历史时排除本次刚写入的用户消息和 pending assistant。这样数据库仍可提前创建流式占位消息，但不会污染 LLM 输入。

## 测试设计

### 后端测试

1. `test_stream_chat_persists_real_chunk_id_in_citation`：种子文档和 chunk，mock embed/rerank/LLM，发送流式消息后断言 `Citation.chunk_id == "chunk-2"`，消息列表序列化返回 `chunk_id` 与 `chunkId`。
2. `test_build_rag_messages_excludes_current_and_empty_pending_messages`：创建历史消息、当前用户消息、空 pending assistant，调用 `build_rag_messages(..., exclude_message_ids=...)`，断言 LLM messages 不包含重复当前问题和空 assistant。

### 前端测试

1. `CitationSplitPanel`：mock `getPreview` 返回全文，传入 citation.snippet，断言高亮文本出现在 `<mark>` 或高亮元素中。
2. `MessageList`：点击“引用来源”里的第一条引用，断言调用 `onCiteClick(1, citations)`。

## 错误处理

- 文档预览请求失败：面板显示“无法加载源文档预览”，仍显示 snippet。
- snippet 未匹配全文：面板显示“未能自动定位，以下为引用片段”，仍显示 snippet。
- citation 无文档 ID：不请求预览，直接显示 snippet。
- 多轮上下文若无有效历史：只发送 system + 当前带参考资料的问题。

## 自检

- 无占位符或待定项。
- 设计聚焦两个验收问题：引用高亮未完成、多轮上下文重复/空消息风险。
- 前后端字段命名兼容 camelCase 与 snake_case。
- 不引入超出范围的新文档渲染能力。
