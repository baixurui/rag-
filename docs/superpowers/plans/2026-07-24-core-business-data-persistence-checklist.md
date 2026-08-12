# 核心业务数据持久化 Checklist

> 每一项都必须通过运行代码或观察行为来验证，聚焦系统行为。

## 实现完整性
- [ ] 用户注册后，重新创建 `TestClient` 再登录同一账号仍成功（验证：运行 `cd backend && python -m pytest tests/test_auth.py -q`，看到新增的重启登录测试通过）
- [ ] 知识库创建、修改、删除后在重新创建 `TestClient` 后仍保持一致（验证：运行 `cd backend && python -m pytest tests/test_knowledge_bases.py -q`，看到新增的重启可见性测试通过）
- [ ] 文档上传、解析、切块、预览在重新创建 `TestClient` 后仍可读取（验证：运行 `cd backend && python -m pytest tests/test_documents.py tests/test_document_persistence.py -q`，看到新增的文档重启测试通过）
- [ ] 会话、消息、引用和反馈在重新创建 `TestClient` 后仍能完整查看（验证：运行 `cd backend && python -m pytest tests/test_chat.py tests/test_persistence_restart.py -q`，看到新增的会话重启测试通过）
- [ ] 管理员问题记录在重新创建 `TestClient` 后仍能看到历史记录（验证：运行 `cd backend && python -m pytest tests/test_admin.py tests/test_persistence_restart.py -q`，看到管理员重启测试通过）

## 集成
- [ ] 服务层读取的数据来自数据库而不是内存字典（验证：在同一测试中重启 `TestClient` 后数据仍存在，且不依赖测试内的 reset 内存状态）
- [ ] 删除知识库或文档后，相关子数据一并清理（验证：运行相关 CRUD 测试，确认删除后再次查询为空或返回 404/403）
- [ ] 普通用户和管理员的权限规则在重启前后保持一致（验证：运行权限测试和重启回归测试，确认普通用户仍被拒绝越权访问，管理员仍可查看全量数据）
- [ ] 仪表盘统计基于持久化数据计算，而不是运行时缓存（验证：创建知识库和文档后重新进入同一页面或调用 summary 接口，看到统计值仍然正确）

## 编译与测试
- [ ] Alembic 迁移可正常升级到 head（验证：`cd backend && alembic upgrade head`，退出码为 `0`）
- [ ] 迁移 smoke test 通过（验证：`cd backend && python -m pytest tests/test_migrations.py -q`，看到 `1 passed`）
- [ ] 后端全量测试通过（验证：`cd backend && python -m pytest tests -q`，看到全部测试通过且无失败）
- [ ] 启动脚本在开发环境中能先完成迁移再启动服务（验证：运行 `start-dev.cmd --check`，再人工或在日志中确认脚本包含迁移步骤）

## 端到端场景
- [ ] 场景 1：注册用户 → 创建知识库 → 上传文档 → 发起问答 → 添加反馈 → 重新进入系统后仍能看到全部历史数据（验证：运行 `cd backend && python -m pytest tests/test_persistence_restart.py -q`，看到场景测试通过）
- [ ] 场景 2：普通用户创建的数据在重启后仍仅对自己可见，而管理员在重启后可查看全量可见数据（验证：运行权限与重启回归测试，确认权限断言通过）

## 数据一致性
- [ ] 保存一条用户、知识库、文档或消息后，再次查询返回的内容与保存时一致（验证：在对应测试中保存后立即查询并断言字段完全匹配）
- [ ] 重启后读取到的文档切块顺序与保存时一致（验证：在文档测试中比较 `chunk_index` 顺序）
- [ ] 重启后读取到的会话消息顺序与保存时一致（验证：在会话测试中比较消息序列）
- [ ] 迁移不会破坏已有数据读取（验证：先创建数据，再执行 `alembic upgrade head`，随后再次读取仍成功）
