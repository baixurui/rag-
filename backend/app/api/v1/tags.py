from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, status
from pydantic import BaseModel, Field, field_validator
from sqlalchemy import select

from app.api.deps import get_current_user
from app.db.session import session_scope
from app.models.document import Document
from app.models.user import User, UserRole
from app.services.seed import RESEARCH_TAGS

router = APIRouter(prefix="/tags", tags=["tags"])


class TagUpdate(BaseModel):
    tags: list[str] = Field(default_factory=list, max_length=20)

    @field_validator("tags")
    @classmethod
    def validate_tags(cls, tags: list[str]) -> list[str]:
        allowed = set(RESEARCH_TAGS)
        invalid = [tag for tag in tags if tag not in allowed]
        if invalid:
            raise ValueError(f"不支持的标签: {', '.join(invalid)}")
        return tags


@router.get("")
async def list_tags():
    return {"tags": RESEARCH_TAGS}


@router.put("/documents/{doc_id}")
async def set_tags(doc_id: str, body: TagUpdate, user: User = Depends(get_current_user)):
    async with session_scope() as db:
        result = await db.execute(select(Document).where(Document.id == doc_id))
        doc = result.scalar()
        if not doc:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="文档不存在")
        if user.role not in (UserRole.SUPER_ADMIN, UserRole.ADMIN) and str(doc.owner_id) != str(user.id):
            raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="无权修改该文档")
        doc.tags = body.tags
        await db.flush()
    return {"ok": True}
