import asyncio
from importlib import reload

from fastapi.testclient import TestClient

from app.main import app
from app.services import knowledge_base_service
from app.services.auth_service import reset_user_store


def _run(coro):
    return asyncio.run(coro)


def auth_headers(client: TestClient, username: str, role: str = "USER") -> dict[str, str]:
    response = client.post(
        "/api/v1/auth/register",
        json={"username": username, "email": f"{username}@example.com", "password": "secret123"},
    )
    token = response.json()["access_token"]
    if role in {"ADMIN", "SUPER_ADMIN"}:
        from app.core.security import decode_token
        from app.db.session import session_scope
        from app.models.user import User, UserRole

        user_id = decode_token(token)

        async def _promote():
            async with session_scope() as db:
                user = await db.get(User, user_id)
                user.role = UserRole(role)

        _run(_promote())
    return {"Authorization": f"Bearer {token}"}


def test_user_can_create_list_update_and_delete_own_knowledge_base():
    _run(reset_user_store())
    client = TestClient(app)
    headers = auth_headers(client, "alice")

    create_response = client.post(
        "/api/v1/knowledge-bases",
        json={"name": "理赔知识库", "description": "理赔资料"},
        headers=headers,
    )
    assert create_response.status_code == 201
    kb_id = create_response.json()["id"]

    list_response = client.get("/api/v1/knowledge-bases", headers=headers)
    assert list_response.status_code == 200
    assert [item["name"] for item in list_response.json()] == ["理赔知识库"]

    update_response = client.patch(
        f"/api/v1/knowledge-bases/{kb_id}",
        json={"name": "更新后的知识库", "description": "新描述"},
        headers=headers,
    )
    assert update_response.status_code == 200
    assert update_response.json()["name"] == "更新后的知识库"

    delete_response = client.delete(f"/api/v1/knowledge-bases/{kb_id}", headers=headers)
    assert delete_response.status_code == 204
    assert client.get("/api/v1/knowledge-bases", headers=headers).json() == []


def test_research_center_name_is_normalized_for_business_tags():
    from app.api.v1.serializers import serialize_kb
    from app.models.knowledge_base import KnowledgeBase

    kb = KnowledgeBase(
        id="kb-research",
        owner_id="owner-1",
        name="研究知识中心库",
        description="",
        document_count=0,
    )

    assert serialize_kb(kb).name == "研究中心知识库"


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


def test_default_business_knowledge_base_cannot_be_renamed_or_deleted():
    _run(reset_user_store())
    client = TestClient(app)
    admin_headers = auth_headers(client, "admin", role="ADMIN")
    create_response = client.post(
        "/api/v1/knowledge-bases",
        json={"name": "研究中心知识库", "description": "默认业务库"},
        headers=admin_headers,
    )
    kb_id = create_response.json()["id"]

    rename_response = client.patch(
        f"/api/v1/knowledge-bases/{kb_id}",
        json={"name": "研究知识中心库"},
        headers=admin_headers,
    )
    delete_response = client.delete(f"/api/v1/knowledge-bases/{kb_id}", headers=admin_headers)

    assert rename_response.status_code == 400
    assert delete_response.status_code == 400
    assert client.get(f"/api/v1/knowledge-bases/{kb_id}", headers=admin_headers).json()["name"] == "研究中心知识库"


def test_regular_user_can_list_assigned_knowledge_base():
    _run(reset_user_store())
    client = TestClient(app)
    admin_headers = auth_headers(client, "admin", role="SUPER_ADMIN")
    user_headers = auth_headers(client, "normaluser")
    user_id = client.get("/api/v1/auth/me", headers=user_headers).json()["id"]
    create_response = client.post(
        "/api/v1/knowledge-bases",
        json={"name": "管理员自建知识库"},
        headers=admin_headers,
    )
    kb_id = create_response.json()["id"]

    assign_response = client.post(
        "/api/v1/admin/kb-admins",
        json={"user_id": user_id, "kb_id": kb_id},
        headers=admin_headers,
    )
    list_response = client.get("/api/v1/knowledge-bases", headers=user_headers)
    detail_response = client.get(f"/api/v1/knowledge-bases/{kb_id}", headers=user_headers)

    assert assign_response.status_code == 200
    assert list_response.status_code == 200
    assert any(item["id"] == kb_id for item in list_response.json())
    assert detail_response.status_code == 200
    assert detail_response.json()["name"] == "管理员自建知识库"


def test_admin_can_list_all_users_knowledge_bases():
    _run(reset_user_store())
    client = TestClient(app)
    alice_headers = auth_headers(client, "alice")
    bob_headers = auth_headers(client, "bob")
    admin_headers = auth_headers(client, "admin", role="ADMIN")

    client.post("/api/v1/knowledge-bases", json={"name": "A库"}, headers=alice_headers)
    client.post("/api/v1/knowledge-bases", json={"name": "B库"}, headers=bob_headers)

    response = client.get("/api/v1/knowledge-bases", headers=admin_headers)
    assert response.status_code == 200
    assert {item["name"] for item in response.json()} == {"A库", "B库"}


def test_super_admin_can_access_any_users_knowledge_base():
    _run(reset_user_store())
    client = TestClient(app)
    alice_headers = auth_headers(client, "alice")
    super_admin_headers = auth_headers(client, "root", role="SUPER_ADMIN")

    create_response = client.post("/api/v1/knowledge-bases", json={"name": "A库"}, headers=alice_headers)
    kb_id = create_response.json()["id"]

    response = client.get(f"/api/v1/knowledge-bases/{kb_id}", headers=super_admin_headers)

    assert response.status_code == 200
    assert response.json()["name"] == "A库"


def test_regular_user_cannot_access_other_users_knowledge_base():
    _run(reset_user_store())
    client = TestClient(app)
    alice_headers = auth_headers(client, "alice")
    bob_headers = auth_headers(client, "bob")
    create_response = client.post("/api/v1/knowledge-bases", json={"name": "A库"}, headers=alice_headers)
    kb_id = create_response.json()["id"]

    detail_response = client.get(f"/api/v1/knowledge-bases/{kb_id}", headers=bob_headers)
    patch_response = client.patch(f"/api/v1/knowledge-bases/{kb_id}", json={"name": "越权"}, headers=bob_headers)

    assert detail_response.status_code == 403
    assert patch_response.status_code == 403


def test_knowledge_base_survives_fresh_client_restart():
    _run(reset_user_store())
    client = TestClient(app)
    headers = auth_headers(client, "erin")
    create_response = client.post(
        "/api/v1/knowledge-bases",
        json={"name": "持久化知识库", "description": "重启后仍可见", "scenarios": ["customer_service"]},
        headers=headers,
    )
    assert create_response.status_code == 201
    kb_id = create_response.json()["id"]

    reload(knowledge_base_service)
    fresh_client = TestClient(app)
    list_response = fresh_client.get("/api/v1/knowledge-bases", headers=headers)
    assert list_response.status_code == 200
    persisted = next(item for item in list_response.json() if item["id"] == kb_id)
    assert persisted["name"] == "持久化知识库"
    assert persisted["description"] == "重启后仍可见"
    assert persisted["scenarios"] == ["customer_service"]
