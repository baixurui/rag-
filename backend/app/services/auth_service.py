from __future__ import annotations

from uuid import uuid4

from fastapi import HTTPException, status
from sqlalchemy import or_, select

from app.core.security import create_token, hash_password, verify_password
from app.db.base import import_models
from app.db.session import session_scope
from app.models.user import User, UserRole
from app.schemas.auth import LoginRequest, TokenResponse, UserCreate


def _to_user_read(user: User) -> dict:
    return {
        "id": str(user.id),
        "username": user.username,
        "name": user.username,
        "email": user.email,
        "role": user.role.value,
    }


async def register_user(payload: UserCreate) -> TokenResponse:
    import_models()
    username = payload.username or payload.email
    email = str(payload.email)
    async with session_scope() as db:
        result = await db.execute(
            select(User).where(or_(User.username == username, User.email == email))
        )
        if result.scalar():
            raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="用户名或邮箱已存在")

        user = User(
            id=str(uuid4()),
            username=payload.name or username,
            email=email,
            password_hash=hash_password(payload.password),
            role=UserRole.USER,
        )
        db.add(user)
        await db.flush()
        return TokenResponse(
            access_token=create_token(str(user.id)),
            user=_to_user_read(user),
        )


async def authenticate_user(payload: LoginRequest) -> TokenResponse:
    import_models()
    login_name = payload.username or payload.email or ""
    async with session_scope() as db:
        result = await db.execute(
            select(User).where(or_(User.username == login_name, User.email == login_name))
        )
        user = result.scalar()
        if not user or not verify_password(payload.password, user.password_hash):
            raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="用户名或密码错误")

        return TokenResponse(
            access_token=create_token(str(user.id)),
            user=_to_user_read(user),
        )


async def reset_user_store() -> None:
    from app.db.session import ensure_tables, require_test_database_for_reset
    require_test_database_for_reset()
    await ensure_tables()
    async with session_scope() as db:
        from sqlalchemy import delete
        await db.execute(delete(User))


async def ensure_admin() -> None:
    """Ensure admin user exists with SUPER_ADMIN role."""
    import_models()
    from sqlalchemy import select, update
    from uuid import uuid4
    from datetime import datetime, timezone

    async with session_scope() as db:
        result = await db.execute(select(User).where(User.username == "admin"))
        admin = result.scalar()
        if admin:
            if admin.role != UserRole.SUPER_ADMIN:
                admin.role = UserRole.SUPER_ADMIN
                admin.updated_at = datetime.now(timezone.utc)
            return

        now = datetime.now(timezone.utc)
        admin = User(
            id=str(uuid4()),
            username="admin",
            email="admin@myrag.com",
            password_hash=hash_password("admin123"),
            role=UserRole.SUPER_ADMIN,
            created_at=now,
            updated_at=now,
        )
        db.add(admin)


async def get_user_by_id(user_id: str) -> User | None:
    import_models()
    async with session_scope() as db:
        user = await db.get(User, user_id)
        if user:
            db.expunge(user)
        return user
