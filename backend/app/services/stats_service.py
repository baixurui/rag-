from __future__ import annotations

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.chat import ChatMessage, Citation
from app.models.feedback import Feedback


async def top_questions(db: AsyncSession, limit: int = 10) -> list[dict]:
    result = await db.execute(
        select(ChatMessage.content, func.count(ChatMessage.id).label("cnt"))
        .where(ChatMessage.role == "USER")
        .group_by(ChatMessage.content)
        .order_by(func.count(ChatMessage.id).desc())
        .limit(limit)
    )
    return [{"question": row.content, "count": row.cnt} for row in result]


async def top_documents(db: AsyncSession, limit: int = 10) -> list[dict]:
    result = await db.execute(
        select(Citation.document_name, func.count(Citation.id).label("cnt"))
        .group_by(Citation.document_name)
        .order_by(func.count(Citation.id).desc())
        .limit(limit)
    )
    return [{"document": row.document_name, "count": row.cnt} for row in result]


async def feedback_list(db: AsyncSession, limit: int = 200) -> list[dict]:
    result = await db.execute(
        select(Feedback, ChatMessage)
        .join(ChatMessage, Feedback.message_id == ChatMessage.id)
        .order_by(Feedback.created_at.desc())
        .limit(limit)
    )
    rows = result.all()
    return [
        {
            "question": msg.content[:200] if msg and msg.content else "",
            "rating": fb.value.value if hasattr(fb.value, "value") else str(fb.value),
            "created_at": fb.created_at.isoformat() if fb.created_at else "",
        }
        for fb, msg in rows
    ]
