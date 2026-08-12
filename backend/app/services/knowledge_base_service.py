from __future__ import annotations

from uuid import uuid4

from fastapi import HTTPException, status
from sqlalchemy import or_, select

from app.db.base import import_models
from app.db.session import session_scope
from app.models.kb_admin import KbAdmin
from app.models.knowledge_base import KnowledgeBase
from app.models.user import User, UserRole
from app.schemas.knowledge_base import KnowledgeBaseCreate, KnowledgeBaseUpdate

DEFAULT_BUSINESS_KB_NAMES = frozenset({
    "运输风险案件知识库",
    "研究中心知识库",
    "研究知识中心库",
    "通用知识库",
})


def _is_default_business_kb(kb: KnowledgeBase) -> bool:
    return kb.name in DEFAULT_BUSINESS_KB_NAMES


async def reset_kb_store() -> None:
    from app.db.session import ensure_tables, require_test_database_for_reset
    require_test_database_for_reset()
    await ensure_tables()
    async with session_scope() as db:
        from sqlalchemy import delete as sqla_delete
        await db.execute(sqla_delete(KnowledgeBase))


async def _check_access(db, user: User, kb: KnowledgeBase) -> None:
    if user.role in (UserRole.SUPER_ADMIN, UserRole.ADMIN):
        return
    if str(kb.owner_id) == str(user.id):
        return
    result = await db.execute(select(KbAdmin).where(KbAdmin.user_id == str(user.id), KbAdmin.kb_id == str(kb.id)))
    if result.scalar():
        return
    raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="无权访问该知识库")


async def create_kb(payload: KnowledgeBaseCreate, user: User) -> KnowledgeBase:
    import_models()
    async with session_scope() as db:
        kb = KnowledgeBase(
            id=str(uuid4()),
            owner_id=str(user.id),
            name=payload.name,
            description=payload.description,
            scenarios=payload.scenarios,
            document_count=0,
        )
        db.add(kb)
        await db.flush()
        db.expunge(kb)
        return kb


async def list_kbs(user: User) -> list[KnowledgeBase]:
    import_models()
    async with session_scope() as db:
        stmt = select(KnowledgeBase)
        if user.role != UserRole.ADMIN:
            assigned = select(KbAdmin.kb_id).where(KbAdmin.user_id == str(user.id))
            stmt = stmt.where(or_(KnowledgeBase.owner_id == str(user.id), KnowledgeBase.id.in_(assigned)))
        result = await db.execute(stmt)
        items = list(result.scalars().all())
        for item in items:
            db.expunge(item)
        return items


async def get_kb(kb_id: str, user: User) -> KnowledgeBase:
    import_models()
    async with session_scope() as db:
        kb = await db.get(KnowledgeBase, kb_id)
        if not kb:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="知识库不存在")
        await _check_access(db, user, kb)
        db.expunge(kb)
        return kb


async def update_kb(kb_id: str, payload: KnowledgeBaseUpdate, user: User) -> KnowledgeBase:
    import_models()
    async with session_scope() as db:
        kb = await db.get(KnowledgeBase, kb_id)
        if not kb:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="知识库不存在")
        await _check_access(db, user, kb)
        if payload.name is not None and _is_default_business_kb(kb):
            raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="默认业务知识库不允许重命名")
        if payload.name is not None:
            kb.name = payload.name
        if payload.description is not None:
            kb.description = payload.description
        if payload.scenarios is not None:
            kb.scenarios = payload.scenarios
        await db.flush()
        db.expunge(kb)
        return kb


async def delete_kb(kb_id: str, user: User) -> None:
    import_models()
    async with session_scope() as db:
        kb = await db.get(KnowledgeBase, kb_id)
        if not kb:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="知识库不存在")
        await _check_access(db, user, kb)
        if _is_default_business_kb(kb):
            raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="默认业务知识库不允许删除")
        await db.delete(kb)
