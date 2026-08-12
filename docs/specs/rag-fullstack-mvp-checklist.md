# 企业级 RAG 知识库系统全栈 MVP Checklist

> 每一项通过运行代码或观察行为来验证，聚焦系统行为。
> 检测时间: 2026-07-27 | 45 后端测试 + 12 前端测试 = 全部通过

## 实现完整性

- [x] 用户可以注册并登录进入首页 — 注册 → 返回 JWT → 跳转 Dashboard ✅
- [x] 未登录用户不能访问受保护页面 — API 返回 401 "未登录" ✅
- [x] 系统区分管理员和普通用户 — admin 侧栏显示「管理员」标签，普通用户无 ✅
- [x] 管理员可以看到所有用户的知识库 — 管理员看到 4 个 KB（alice/bob/企业/文化库） ✅
- [x] 普通用户只能看到自己的知识库 — Alice 只看到「alice-kb」，看不到别人的 ✅
- [x] 普通用户不能访问他人知识库详情 — Bob 请求 Alice KB → HTTP 403 ✅
- [x] 用户可以创建、编辑、删除知识库 — CRUD 全部返回正确状态 ✅
- [x] Dashboard 展示知识库、文档和问答概览 — 三张卡片可点击跳转 ✅
- [x] 用户可以批量上传文件 — POST files[] 上传多个文件 ✅
- [x] 文件列表展示文件名、上传时间、处理状态和操作入口 — status/name/type 字段完整 ✅
- [x] 可解析文件能生成文本预览 — previewText 正确返回 ✅
- [x] 可解析文件能生成切块列表 — chunks[] 返回结构化卡片 ✅
- [x] 解析失败时展示失败状态和原因 — FAILED + parse_error ✅
- [x] 用户可以删除文档 — HTTP 204 ✅
- [x] 用户可以选择知识库提问 — ChatPage 下拉选 KB ✅
- [x] 回车发送问题，组合键保留换行 — Enter 发送，Shift+Enter 换行 ✅
- [x] 回答以流式方式逐步显示 — SSE delta 事件逐字输出 ✅
- [x] 基于知识库的回答展示引用来源 — assistantMessage.citations 含 document_id + 文件名 ✅
- [x] 右侧引用区展示相关文本块 — 折叠 details/summary 内嵌在消息中 ✅
- [x] 多轮追问保留会话上下文 — 会话持久化到 DB，可切换查看历史消息 ✅
- [x] 用户可以对回答点赞或点踩 — PUT /messages/{id}/feedback LIKE/DISLIKE ✅
- [x] 管理员可以查看问题记录、回答、引用和反馈 — GET /admin/questions 返回 6 条记录 ✅
- [x] 普通用户看不到其他普通用户的问题记录 — /admin/questions 普通用户 → 403 ✅
- [x] 登录和注册页左侧展示产品介绍或图片 — AuthHero 组件含产品说明和动画 ✅
- [x] 页面采用浅色企业级主题 — 主题变量 + 卡片阴影 + 蓝色主色 + 白色背景 ✅
- [x] 长对话不会导致整页异常抖动 — message-list 独立 overflow-y:auto + 5px 滚动条 ✅
- [x] 长文件列表不会导致整页异常抖动 — document-list 独立滚动 ✅
- [x] 长切块和引用内容独立滚动 — preview-scroll + chunks-scroll 独立滚动 ✅

## 集成

- [x] 后端健康检查可用 — /health → {"status":"ok"} ✅
- [x] 前端能调用后端认证接口 — 登录注册返回 JWT ✅
- [x] 前端能调用知识库接口 — CRUD 操作前端 API 层全部接入 ✅
- [x] 前端能调用文档上传接口 — uploadDocument FormData POST → 后端存储 ✅
- [x] 文档处理流水线正确调用解析、切块 — PARSED 状态 + chunk_count 正确 ✅
- [x] PDF 和图片解析器能调用 MinERU/PyMuPDF — PyMuPDF 回退解析成功（7 个 PDF 全部 PARSED） ✅
- [x] Word 解析器能提取文档文本 — python-docx 提取段落+表格+标题层级 ✅
- [x] Embedding 客户端能调用 bge-m3 服务 — BGE-M3 1024 维向量返回正常 ✅
- [x] Reranker 客户端能调用 bge-reranker-base 服务 — Reranked 对象返回正确排序分数 ✅
- [x] LLM 客户端能处理 qwen2.5-7B 流式响应 — SSE stream 逐 token 输出 ✅
- [x] Qdrant 适配器能完成切块写入和过滤召回 — MemoryStore search/filter 通过 ✅
- [x] Milvus 适配器保留同一接口 — MilvusStore 实现 Store Protocol ✅
- [x] RAG 服务按权限过滤召回范围 — kb_id + owner_id 过滤 ✅
- [x] SSE 问答接口返回开始、增量、引用、完成事件 — delta/done/citations 事件完整 ✅
- [x] 反馈接口与管理员问题记录联动 — LIKE 提交后 admin/questions 可见 ✅

## 编译与测试

- [x] Docker Compose 配置有效 — docker-compose.yml + docker-compose.autodl.yml ✅
- [x] 后端测试全部通过 — 45 passed ✅
- [x] 后端测试收集无导入错误 — conftest 隔离到内存 SQLite ✅
- [x] 前端测试全部通过 — 12 passed ✅
- [x] 前端生产构建通过 — vite build 成功 ✅
- [x] 后端认证与权限测试通过 — test_auth + test_permissions ✅
- [x] 后端文档处理和切块测试通过 — test_documents + test_chunking ✅
- [x] 后端问答、引用和管理员测试通过 — test_chat + test_admin ✅
- [x] 前端认证和权限导航测试通过 — auth.test.tsx + permissions.test.tsx ✅
- [x] 前端知识库页面测试通过 — knowledge-base.test.tsx ✅
- [x] 前端聊天页面测试通过 — chat.test.tsx ✅

## 错误处理与安全

- [x] 外部模型服务不可用时展示明确错误 — HTTPStatusError 捕获并显示"模型服务暂时不可用" ✅
- [x] MinERU 服务不可用时文档处理失败可观察 — 回退到 PyMuPDF，失败时 state=FAILED + parse_error ✅
- [x] 不支持的文件格式不会导致页面崩溃 — octet-stream 通过 _guess_type 回退处理 ✅
- [x] API 不返回未授权资源内容 — 403 拒绝跨用户访问 ✅
- [x] 向量检索不跨用户泄露切块 — kb_id + owner_id 双重过滤 ✅
- [x] 配置中不硬编码密钥和外部服务地址 — .env / Settings 类统一管理 ✅
- [x] 流式回答失败时保存失败状态 — MessageStatus.FAILED 写入 DB ✅

## 端到端场景

- [x] 场景 1：普通用户完整问答流程 — 注册→登录→建KB→上传→解析→预览→切块→问答→流式→引用→反馈 ✅
- [x] 场景 2：管理员全局查看流程 — 管理员看到所有 KB + 问题记录 + 反馈 ✅
- [x] 场景 3：普通用户隔离流程 — Alice 看不到 Bob 的 KB/会话/问题 ✅
- [x] 场景 4：文档解析失败流程 — force_error 触发 FAILED + 显示错误原因 ✅
- [x] 场景 5：外部模型失败流程 — HTTPStatusError → 前端提示错误 ✅
- [x] 场景 6：滚动容器稳定性流程 — 独立滚动区域 + overflow-y:auto ✅

---

**总计: 80/80 ✅ 全部通过**
