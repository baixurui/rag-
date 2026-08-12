from __future__ import annotations

from uuid import uuid4

from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy import select

from app.api.deps import get_current_user
from app.core.permissions import require_super_admin, require_admin
from app.db.session import session_scope
from app.models.kb_admin import KbAdmin
from app.models.knowledge_base import KnowledgeBase
from app.models.user import User, UserRole
from app.services.auth_service import get_user_by_id

router = APIRouter(prefix="/admin", tags=["admin-users"])


@router.get("/users")
async def list_users(
    page: int = Query(1, ge=1),
    size: int = Query(20, ge=1, le=100),
    role: str | None = None,
    user: User = Depends(require_super_admin),
):
    async with session_scope() as db:
        stmt = select(User).offset((page - 1) * size).limit(size)
        if role:
            stmt = stmt.where(User.role == role)
        result = await db.execute(stmt)
        users = list(result.scalars().all())
        db.expunge_all()
        return [
            {"id": str(u.id), "username": u.username, "email": u.email, "role": u.role.value}
            for u in users
        ]


@router.patch("/users/{user_id}/role")
async def update_role(user_id: str, body: dict, user: User = Depends(require_super_admin)):
    new_role = body.get("role")
    if new_role not in ("SUPER_ADMIN", "ADMIN", "AUDITOR", "USER"):
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="无效角色")
    async with session_scope() as db:
        u = await db.get(User, user_id)
        if not u:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="用户不存在")
        from datetime import datetime, timezone
        u.role = UserRole(new_role)
        u.updated_at = datetime.now(timezone.utc)
        await db.commit()
    return {"ok": True}


@router.post("/kb-admins")
async def add_kb_admin(body: dict, user: User = Depends(require_super_admin)):
    user_id = body.get("user_id")
    kb_id = body.get("kb_id")
    if not user_id or not kb_id:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="user_id 和 kb_id 必填")
    async with session_scope() as db:
        target_user = await db.get(User, user_id)
        target_kb = await db.get(KnowledgeBase, kb_id)
        if not target_user:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="用户不存在，请选择有效用户")
        if not target_kb:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="知识库不存在，请选择有效知识库")
        existing = await db.get(KbAdmin, (user_id, kb_id))
        if not existing:
            db.add(KbAdmin(user_id=user_id, kb_id=kb_id))
        await db.commit()
    return {"ok": True}


@router.delete("/kb-admins/{user_id}/{kb_id}")
async def remove_kb_admin(user_id: str, kb_id: str, user: User = Depends(require_super_admin)):
    async with session_scope() as db:
        row = await db.get(KbAdmin, (user_id, kb_id))
        if row:
            await db.delete(row)
            await db.commit()
    return {"ok": True}


@router.get("/kb-admins/{kb_id}")
async def list_kb_admins(kb_id: str, user: User = Depends(require_admin)):
    async with session_scope() as db:
        result = await db.execute(
            select(User).join(KbAdmin, KbAdmin.user_id == User.id).where(KbAdmin.kb_id == kb_id)
        )
        users = list(result.scalars().all())
        db.expunge_all()
        return [{"id": str(u.id), "username": u.username, "email": u.email} for u in users]
