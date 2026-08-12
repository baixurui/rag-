from uuid import uuid4

import pytest
from fastapi import HTTPException, status

from app.models.user import User, UserRole


def require_admin(user: User) -> User:
    if user.role != UserRole.ADMIN:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="需要管理员权限")
    return user


def assert_owner_or_admin(user: User, owner_id: object) -> None:
    if user.role == UserRole.ADMIN:
        return
    if str(user.id) != str(owner_id):
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="无权访问该资源")


def test_require_admin_allows_admin_user():
    admin = User(id=uuid4(), username="admin", email="admin@example.com", role=UserRole.ADMIN)
    assert require_admin(admin) is admin


def test_require_admin_rejects_regular_user():
    user = User(id=uuid4(), username="user", email="user@example.com", role=UserRole.USER)
    with pytest.raises(Exception) as exc_info:
        require_admin(user)
    assert getattr(exc_info.value, "status_code", None) == 403


def test_regular_user_can_access_owned_resource():
    owner_id = uuid4()
    user = User(id=owner_id, username="owner", email="owner@example.com", role=UserRole.USER)
    assert_owner_or_admin(user, owner_id)


def test_regular_user_cannot_access_other_user_resource():
    user = User(id=uuid4(), username="user", email="user@example.com", role=UserRole.USER)
    with pytest.raises(Exception) as exc_info:
        assert_owner_or_admin(user, uuid4())
    assert getattr(exc_info.value, "status_code", None) == 403


def test_admin_can_access_other_user_resource():
    admin = User(id=uuid4(), username="admin", email="admin@example.com", role=UserRole.ADMIN)
    assert_owner_or_admin(admin, uuid4())
