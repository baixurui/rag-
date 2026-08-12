# 企业级 RAG 知识库系统项目开发计划书

---

## 第一部分：核心技术方案深度调研

### 1. 多文件切块（Chunking）策略
针对多类型文件（解析后通常转换为 Markdown 格式，尤其是借助 MinERU 解析 PDF/图片后），不能简单的按固定字数暴力切割。

* **文档类型切块原则**：
  * **PDF / 图片 (MinERU 输出)**：MinERU 会将文档解析为带结构标记的 Markdown（包含标题等级 `#`, `##`、表格 `|`、图片占位符）。推荐采用 **基于 Markdown 梯度的语义切块（MarkdownHeaderTextSplitter）**。优先按照 `#` 和 `##` 切分，确保一个章节或小结在一个 Chunk 内。
  * **表格与图片处理**：MinERU 解析出的表格保持 Markdown 格式，千万不要跨行强行打断表格。图片可保留其生成的 Alt/Caption 文本进行嵌入。
  * **纯文本 / Markdown**：优先以段落（`\n\n`）为自然边界切块，其次是句子（`。`、`！`、`？`）。
* **切块参数建议**：
  * **Chunk Size（块大小）**：`500 - 800` 字符（或 Token）。BGE-M3 支持长文本，但块过大容易导致大模型生成时包含过多噪声，过小则丢失上下文。
  * **Chunk Overlap（重叠度）**：`10% - 15%`（约 `50 - 100` 字符）。重叠区域能极大减少关键信息正好落在切割线处断裂的问题。

---

### 2. 跨块上下文保留（避免信息断层）
简单切块容易导致“上文提到的‘他’在下文不知道是谁”的问题。推荐采用以下两种企业级架构方案：

1. **父子文档模式（Parent-Child / Small-to-Big Retrieval）**：
   * **实现原理**：对文档进行两次切块。生成较大的**父块（Parent Chunk，如 1500 字）**和较小的**子块（Child Chunk，如 300 字）**。
   * **检索逻辑**：对**子块**计算向量并存入向量库进行精确检索；检索命中子块后，通过关联 ID 提取对应的**父块**作为上下文喂给大模型（LLM）。
2. **Context-Injected Chunking（上下文注入/前缀拼接）**：
   * **实现原理**：切块时，将该 Chunk 所在文档的**文件名、层级标题路径（如：`文档A > 第三章 > 3.2节`）**作为元数据（Metadata），直接拼接在每个 Chunk 的最头部。
   * **效果**：即使某个切块只有一句话，它也天然带有父级标题和上下文主题背景。

---

### 3. 混合检索（Hybrid Search）落地方案
单纯依靠向量检索（语义）容易忽略专业术语、型号、人名等精准词；单纯依靠 BM25（关键词）则无法理解语义泛化。BGE-M3 模型天然支持**密集检索（Dense）**和**稀疏检索（Sparse/Lexical）**。

* **向量库选择对比与方案**：
  * **Milvus**：原生支持 BGE-M3 的 Dense + Sparse 向量混存与混合检索，内置 RRF（Reciprocal Rank Fusion）融合算法，非常适合大型企业级生产环境。
  * **Qdrant**：API 极度优雅，支持命名向量（Named Vectors），同样天然支持 Dense + Sparse 混合检索，部署极轻量，开发体验优异。
  * *建议：开发初期可用 Qdrant 快速验证 API，生产环境若数据量超千万级可无缝切换/对比 Milvus。*
* **混合检索工作流**：
  1. **向量+关键词召回**：使用 BGE-M3 同时生成 Dense Vector 和 Sparse Vector，在向量库中做混合检索，初步召回 Top 30-50 个文档块。
  2. **Rerank 重排序**：将召回的 Top 30-50 块与 User Query 一起送入部署在 vLLM 上的 `bge-reranker-base` 模型进行交叉注意力打分。
  3. **截取最终结果**：按 Reranker 得分从高到低排序，截取 Top 3-5 送给 Qwen2.5-7B。

---

### 4. 召回数量建议（Top-K & Rerank 策略）

| 阶段 | 建议 K 值 | 说明 |
| :--- | :--- | :--- |
| **1. 向量库粗召回（Hybrid Recall）** | **Top 30 - 50** | 混合检索广撒网，保证召回率（Recall），涵盖足够的潜在相关文本。 |
| **2. Reranker 重排序（Reranking）** | **Top 30 - 50 -> Top 5** | 利用重排序模型精准计算相关度得分，过滤掉假阳性文本块。 |
| **3. LLM 上下文输入（Context Window）** | **Top 3 - 5** | 输入给 Qwen2.5-7B 的最佳文本块数量。过少信息不足，过多（如 >10）会导致 LLM 出现“中间遗忘（Lost in the Middle）”现象，且增加首字延迟。 |

---

## 第二部分：项目模块化开发计划书

为支持多工具协同开发且避免代码冲突，整个项目按**数据库层/基础设施、后端服务层、前端 UI 层**进行解耦，定义好清晰的 API 接口规范后再独立并行开发。

```text
enterprise-rag-system/
├── docker-compose.yml       # 基础设施部署（MySQL, Redis, Milvus, Qdrant）
├── docs/                    # API 接口规范与数据字典 (OpenAPI / Swagger)
├── backend/                 # FastAPI 后端服务
│   ├── app/
│   │   ├── api/            # 路由层 (auth, kb, chat, admin)
│   │   ├── core/           # 配置、DB连接、 Security
│   │   ├── models/         # SQLAlchemy 模型
│   │   ├── services/       # 业务逻辑 (RAG, MinERU, vLLM Client)
│   │   └── vector_stores/  # Milvus / Qdrant 适配器
└── frontend/                # React / Vue 前端应用 (参照 Figma 规范实现)
```

---

### Phase 1：基础设施与接口规范定义（全局基石）
*目标：建立统一数据模型与 API 契约，确保后续前后端、多工具开发不碰撞。*

1. **容器化环境构建**
   * 编写 `docker-compose.yml`，包含：MySQL 8.0、Redis 7.0、Qdrant / Milvus (Standalone)。
   * 配置并验证 vLLM 远程调用端口（`bge-m3` embedding、`bge-reranker-base` rerank、`qwen2.5-7b` LLM）。
2. **数据库 Schema 设计 (MySQL)**
   * 用户表 `users` (id, username, password_hash, role: ADMIN/USER, created_at)
   * 知识库表 `knowledge_bases` (id, name, description, user_id, created_at)
   * 文件表 `documents` (id, kb_id, filename, status: PENDING/PROCESSING/PARSED/FAILED, chunk_count)
   * 对话会话表 `chat_sessions` (id, user_id, title, kb_ids, created_at)
   * 消息记录表 `chat_messages` (id, session_id, role, content, citations_json, created_at)
3. **API 规范与 Mock 数据预定**
   * 统一使用 FastAPI Swagger/OpenAPI 定义路由接口规则。

---

### Phase 2：后端功能模块开发（FastAPI）
*划分为 4 个可独立由不同 AI 工具开发的子模块：*

* **模块 A：用户认证与权限中间件（Auth & Admin Module）**
  * 基于 JWT 实现登录、注册、Token 刷新。
  * 基于 FastAPI Dependent 逻辑实现 RBAC 权限控制（`require_admin` / `require_user`）。
  * **权限隔离规则**：`USER` 只能管理 `user_id == self.id` 的资源；`ADMIN` 可越权检索全部。
* **模块 B：文档解析与切块流水线（Document Processing Pipeline）**
  * 文件上传服务（保存本地/S3，更新 MySQL 状态）。
  * 调用 MinERU API 解析 PDF/图片为 Markdown。
  * 调用 Markdown 切块器，执行“父子块切分 + 上下文前缀注入”。
* **模块 C：向量存储与检索引擎（Vector & Hybrid Search Engine）**
  * 封装统一的 `VectorStoreAdapter` 接口，分别实现 `MilvusAdapter` 与 `QdrantAdapter`。
  * 实现 BGE-M3 密集+稀疏向量生成，写入向量库（同时写入 `chunk_id`, `parent_chunk_id`, `kb_id`, `user_id` 等 Metadata）。
  * 实现混合检索函数与 Reranker 得分重排函数。
* **模块 D：大模型对话与流式响应（RAG & Streaming Chat）**
  * 组装 Prompt（含系统提示词 + Rerank 后的上下文 Top 5）。
  * 基于 FastAPI `StreamingResponse` + SSE（Server-Sent Events）实现流式打字机输出。
  * 返回流时，附带 `citations` 引用来源元数据（文档名、切块高亮内容、页码/位置）。

---

### Phase 3：前端界面开发（基于 Figma MakeAI 稿件）
*前端采用 React/Vue 搭建，建议按页面拆解组件：*

1. **全局样式与主题管理**
   * 基于浅色微渐变企业级主题风格，引入 Framer Motion（React）或 AutoAnimate 增加登录/卡片过渡流畅动画。
2. **登录与注册页（Auth Page）**
   * 左侧：产品宣传 Banner + 动态粒子/平移图片展示 + 方案优势简介。
   * 右侧：表单登录/注册、角色选择测试入口。
3. **Dashboard 与知识库管理（KB Admin & Documents View）**
   * **多知识库管理**：卡片式列表、新建/删除/权限分配。
   * **文件上传区**：支持拖拽上传多格式文件，附带进度条。
   * **分栏预览器**：左侧为上传文件列表及解析状态；右侧为文件原貌预览/Markdown 预览；下方支持展开**切块列表预览（Chunk List Preview）**，直观展示每个 Chunk 及其注入的上下文。
4. **智能问答与引用展示（Chat Interface）**
   * **布局安排**：
     * 左侧侧边栏：会话历史列表（可新建、切换、删除）。
     * 中间主区域：对话历史记录 + 输入框（`Enter` 自动发送，`Shift+Enter` 换行）。必须针对消息列表容器合理设置 `overflow-y: auto` 滚动条，防止整体页面抖动。
     * 右侧可收起/展开面板：**引用来源展示区（Citations Drawer）**。点击大模型回复中的引用标注，右侧高亮定位到对应解析出来的 Markdown 文本块。

---

### Phase 4：联调测试与对比评估

1. **前后端联调**：将 SSE 流式对话与前端 Typing 效果对接，校验权限控制（管理员与普通用户视角）。
2. **双向量库性能比对**：
   * 在大数据量下测试 Milvus vs Qdrant 的插入速度、混合检索延迟及召回精度。
3. **RAG 效果调优**：
   * 针对真实业务测试集，对比“仅向量检索”与“混合检索 + BGE-Reranker”的答案准确率区别。

---

> **给你的多工具协作建议**：
> 1. 先用一个工具把 **Phase 1 的数据库建表 SQL 和 API OpenAPI JSON** 定下来。
> 2. 后端开发时，将 **模块 B（文件处理）** 和 **模块 C（向量检索）** 分开给不同的 AI 提示词窗口执行，接口只通过函数签名解耦。
> 3. 前端参照 Figma 还原 UI 时，直接将 Figma 导出的样式代码/结构喂给前端专门的 AI 工具生成组件。
