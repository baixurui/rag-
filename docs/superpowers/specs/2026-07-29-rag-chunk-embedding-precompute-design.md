# RAG Chunk Embedding 预计算设计

## 背景

智能问答答复准确，但首字延迟较长。实测端到端流式问答首字约 40 秒，其中主要耗时发生在检索前处理：每次提问都会对候选文档 chunk 重新调用 embedding。实际 parent chunk 平均长度约 2152 字，40–50 个候选 chunk 的 CPU embedding 耗时约 47–60 秒。

## 目标

在文档入库时预计算并保存 parent chunk embedding；问答时只计算用户问题 embedding，复用已保存的 chunk embedding，避免每次重新计算候选文档 embedding。

## 已批准方案

采用 SQLite JSON 存储 embedding。

## 数据模型

在 `DocumentChunk` 增加字段：

- `embedding: list = JSON, default=list, server_default="[]"`

该字段只要求 parent chunk 写入向量。child chunk 可保留空数组，降低入库计算量和存储量。

## 入库流程

`document_service.process_doc()` 在解析和切分文档后：

1. 删除旧 chunks。
2. 对 `is_parent=True` 的候选 chunk 收集 `context_text or content`。
3. 批量调用 embedding 服务生成向量。
4. 创建 `DocumentChunk` 时将对应 parent embedding 写入 `embedding` 字段。
5. 如果 embedding 服务异常，文档不应整体解析失败；chunk 正常入库，embedding 保持空数组，问答侧走回退路径。

## 问答流程

`rag_service.stream_chat()` 在有知识库上下文时：

1. 仍保留关键词预筛选，避免对所有 chunk 做相似度计算。
2. 只对用户问题调用一次 `_embed([content])`。
3. 对候选 parent chunks 使用其已保存的 `embedding` 计算 cosine 相似度。
4. 只使用存在非空 embedding 的 chunk 做向量排序。
5. 如果候选 chunks 都没有 embedding，回退到现有关键词候选顺序，不再实时计算 `cand_texts` embedding。
6. Reranker 保留，用于对向量排序后的 top chunks 做最终重排。

## 历史数据

本次实现不强制迁移历史 chunk。历史 chunk 没有 embedding 时，问答仍可通过关键词候选 + reranker 回答。后续可单独增加补算脚本。

## 非目标

- 不接入 Qdrant 作为本次查询路径。
- 不修改前端交互。
- 不修改 LLM 生成参数。
- 不重构 chunker。
- 不处理历史全量补算脚本。

## 验收标准

- 新解析文档的 parent chunks 保存非空 embedding。
- 问答链路不再对候选文档文本调用 `_embed(cand_texts)`。
- 问答链路只对用户问题调用一次 embedding；缺失 chunk embedding 时走关键词回退。
- 现有聊天 SSE 行为、引用保存和 reranker 流程保持可用。
- 后端相关测试通过。
- 对真实问题进行端到端测量，首字延迟相对当前约 40 秒有明显下降。
