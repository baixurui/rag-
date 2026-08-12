from __future__ import annotations

from uuid import uuid4

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.knowledge_base import KnowledgeBase

DEFAULT_KB = [
    {"name": "运输风险案件知识库", "description": "运输风险案件相关资料"},
    {"name": "研究中心知识库", "description": "研究中心知识库"},
    {"name": "通用知识库", "description": "通用知识库"},
]

RESEARCH_TAGS = [
    "课题研究库", "技术支持库", "标准规范库",
    "保单条款库", "法律法规库", "行业报告库", "未分类",
]


async def seed_knowledge_bases(db: AsyncSession, owner_id: str) -> None:
    for kb_data in DEFAULT_KB:
        result = await db.execute(
            select(KnowledgeBase).where(KnowledgeBase.name == kb_data["name"])
        )
        if not result.scalar():
            db.add(KnowledgeBase(
                id=uuid4().hex,
                owner_id=owner_id,
                **kb_data,
            ))
    await db.commit()
