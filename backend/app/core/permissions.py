from __future__ import annotations

from fastapi import Depends, HTTPException, status
from sqlalchemy import select

from app.api.deps import get_current_user
from app.db.session import get_db
from app.models.kb_admin import KbAdmin
from app.models.knowledge_base import KnowledgeBase
from app.models.user import User, UserRole


async def require_super_admin(user: User = Depends(get_current_user)) -> User:
    if user.role != UserRole.SUPER_ADMIN:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="需要超级管理员权限")
    return user


async def require_admin(user: User = Depends(get_current_user)) -> User:
    if user.role not in (UserRole.SUPER_ADMIN, UserRole.ADMIN):
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="需要管理员权限")
    return user


async def require_auditor(user: User = Depends(get_current_user)) -> User:
    if user.role not in (UserRole.SUPER_ADMIN, UserRole.AUDITOR):
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="需要审核员权限")
    return user


async def require_staff(user: User = Depends(get_current_user)) -> User:
    """SUPER_ADMIN, ADMIN, or AUDITOR — any non-user staff role."""
    if user.role not in (UserRole.SUPER_ADMIN, UserRole.ADMIN, UserRole.AUDITOR):
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="需要工作人员权限")
    return user


class KbAccessChecker:
    def __init__(self, write: bool = False):
        self.write = write

    async def __call__(self, kb_id: str, user: User = Depends(get_current_user), db=Depends(get_db)) -> User:
        if user.role == UserRole.SUPER_ADMIN:
            return user
        if user.role == UserRole.ADMIN:
            result = await db.execute(
                select(KbAdmin).where(KbAdmin.user_id == user.id, KbAdmin.kb_id == kb_id)
            )
            if result.scalar():
                return user
        if user.role == UserRole.AUDITOR and not self.write:
            return user
        result = await db.execute(
            select(KnowledgeBase).where(KnowledgeBase.id == kb_id, KnowledgeBase.owner_id == user.id)
        )
        if result.scalar():
            return user
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="无此知识库的访问权限")
