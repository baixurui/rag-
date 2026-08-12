# 任务 2 简报：用户与知识库持久化

## 项目位置
项目路径：`D:/myproject/RAG搭建/my-rag`。

## 全局约束
- 只实现用户和知识库持久化，不接真实 RAG、向量召回或 UI 重构。
- 遵循 TDD：先写失败测试，运行看到预期失败，再写最少实现，最后运行验证。
- 当前目录不是 git 仓库，不能 commit，也不能依赖 git diff。
- 保持现有 API 合同和项目风格。
- 任务 1 已完成：Alembic 初始迁移、`session_scope()`、`get_engine()`、`get_session_factory()`、`reset_engine_cache()` 可用。

## 目标
把用户注册、登录、当前用户查询和知识库 CRUD 从内存字典改为数据库读写。

## 文件
- 修改：`backend/app/services/auth_service.py`
- 修改：`backend/app/services/knowledge_base_service.py`
- 修改：`backend/tests/test_auth.py`
- 修改：`backend/tests/test_knowledge_bases.py`

## TDD 步骤
1. 在 `backend/tests/test_auth.py` 增加重启后登录测试：

```python
def test_user_can_login_after_fresh_client_restart() -> None:
    client = TestClient(app)
    register = client.post(
        "/api/v1/auth/register",
        json={"username": "erin", "email": "erin@example.com", "password": "secret123"},
    )
    assert register.status_code == 201

    fresh_client = TestClient(app)
    response = fresh_client.post(
        "/api/v1/auth/login",
        json={"username": "erin", "password": "secret123"},
    )
    assert response.status_code == 200
    assert response.json()["user"]["username"] == "erin"
```

2. 在 `backend/tests/test_knowledge_bases.py` 增加重启后知识库可见测试：

```python
def test_knowledge_base_survives_fresh_client_restart() -> None:
    reset_user_store()
    client = TestClient(app)
    headers = auth_headers(client, "erin")
    create_response = client.post(
        "/api/v1/knowledge-bases",
        json={"name": "持久化知识库", "description": "重启后仍可见"},
        headers=headers,
    )
    assert create_response.status_code == 201
    kb_id = create_response.json()["id"]

    fresh_client = TestClient(app)
    list_response = fresh_client.get("/api/v1/knowledge-bases", headers=headers)
    assert list_response.status_code == 200
    assert any(item["id"] == kb_id for item in list_response.json())
```

3. 运行红灯：`cd backend && python -m pytest tests/test_auth.py tests/test_knowledge_bases.py -q`。
   - 预期：新增测试失败，因为服务仍依赖内存或表未自动准备。

4. 实现最少代码：
   - `auth_service.py` 用 `session_scope()` 查询/插入 `User`。
   - `get_user_by_id()` 从数据库读取用户。
   - `reset_user_store()` 清理数据库中用户及其级联数据。
   - `knowledge_base_service.py` 用数据库查询/插入/更新/删除 `KnowledgeBase`。
   - 保持现有权限规则：普通用户只看自己的知识库，管理员看全部。
   - 如果测试环境没有迁移表，应在测试 fixture 或服务清理入口确保 `Base.metadata.create_all(get_engine())` 可用。

5. 运行绿灯：`cd backend && python -m pytest tests/test_auth.py tests/test_knowledge_bases.py -q`。
   - 预期：全部通过。

## 报告要求
把完整报告写入：`D:/myproject/RAG搭建/my-rag/docs/superpowers/plans/2026-07-24-core-business-data-persistence-task-2-report.md`。

报告必须包含：
- 状态：DONE / DONE_WITH_CONCERNS / NEEDS_CONTEXT / BLOCKED
- 修改文件清单
- 红灯测试命令和失败摘要
- 绿灯测试命令和通过摘要
- 自审结果
- 未解决疑虑