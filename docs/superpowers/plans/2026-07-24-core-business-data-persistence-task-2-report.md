# 任务 2 报告：用户与知识库持久化

## 状态
DONE_WITH_CONCERNS

## 修改文件清单
- D:/myproject/RAG搭建/my-rag/backend/app/services/auth_service.py
- D:/myproject/RAG搭建/my-rag/backend/app/services/knowledge_base_service.py
- D:/myproject/RAG搭建/my-rag/backend/tests/test_auth.py
- D:/myproject/RAG搭建/my-rag/backend/tests/test_knowledge_bases.py

## 红灯测试命令和失败摘要
命令：
```bash
python -m pytest tests/test_auth.py tests/test_knowledge_bases.py -q
```

结果：2 failed, 7 passed in 0.30s。

失败摘要：
- `test_user_can_login_after_fresh_client_restart`：模拟重启后认证服务内存清空，登录返回 401，预期 200。
- `test_knowledge_base_survives_fresh_client_restart`：模拟重启后知识库服务内存清空，列表中找不到刚创建的知识库 ID。

说明：简报给出的“fresh TestClient”测试在现有内存模块级字典实现下会意外通过，因为 TestClient 不会重载服务模块或清空模块级状态。为获得有效红灯，测试中增加 `reload(auth_service)` / `reload(knowledge_base_service)` 来模拟进程重启后内存丢失。

## 绿灯测试命令和通过摘要
命令：
```bash
python -m pytest tests/test_auth.py tests/test_knowledge_bases.py -q
```

结果：9 passed in 0.45s。

补充验证命令：
```bash
python -m pytest tests/test_figma_contract.py tests/test_permissions.py -q
```

结果：10 passed in 0.29s。

## 实现摘要
- `auth_service.py`：新增表初始化保护，注册、登录、当前用户查询改为通过 `session_scope()` 读写 `User`；`reset_user_store()` 改为清理数据库用户数据并保留 RAG store 重置逻辑。
- `knowledge_base_service.py`：新增表初始化保护，知识库创建、列表、详情、更新、删除改为通过 `session_scope()` 读写 `KnowledgeBase`；保留权限规则：管理员看全部，普通用户只看自己的知识库。
- `test_auth.py`：新增重启后仍可登录测试，并通过重载服务模块模拟内存状态丢失。
- `test_knowledge_bases.py`：新增重启后知识库仍可见测试；管理员辅助逻辑改为持久化更新数据库中的 `User.role`。

## 自审结果
- 遵循 TDD：先新增测试并运行，确认因内存状态丢失导致预期失败，再实现数据库持久化，最后运行验证通过。
- 未接入真实 RAG、向量召回或 UI 重构。
- 未 commit，当前目录不是 git 仓库。
- 保持现有 API 路径、响应字段和权限规则。
- 未新增迁移；按简报允许在服务入口通过 `Base.metadata.create_all(get_engine())` 确保测试环境表可用。

## 修复审查发现
- 新增 `KnowledgeBase.scenarios` JSON 持久化字段。
- 新增 Alembic 修订 `20260724_0002_add_knowledge_base_scenarios.py`，给已有库增加 `scenarios` 列。
- 扩展 `test_knowledge_base_survives_fresh_client_restart`，断言 `name`、`description`、`scenarios` 重启后都保持一致。
- 修复 Alembic env 对 `get_settings()` 缓存的依赖，改为每次迁移读取新的 `Settings()`，避免串跑测试时 `DATABASE_URL` 缓存到旧数据库。

修复后验证命令：
```bash
python -m pytest tests/test_auth.py tests/test_knowledge_bases.py tests/test_migrations.py -q
```

结果：`10 passed, 1 warning in 0.70s`。

## 未解决疑虑
- Alembic 仍有 `path_separator` 弃用警告，不影响测试结果。
