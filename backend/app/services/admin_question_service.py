from __future__ import annotations

from fastapi import HTTPException, status
from sqlalchemy import select

from app.db.base import import_models
from app.db.session import session_scope
from app.models.chat import ChatMessage, ChatSession, Citation, MessageRole
from app.models.feedback import Feedback
from app.models.user import User, UserRole


async def question_records(user: User) -> list[dict]:
    if user.role not in (UserRole.SUPER_ADMIN, UserRole.ADMIN, UserRole.AUDITOR):
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="需要工作人员权限")

    import_models()
    async with session_scope() as db:
        result = await db.execute(
            select(ChatSession, ChatMessage)
            .join(ChatMessage, ChatMessage.session_id == ChatSession.id)
            .where(ChatMessage.role == MessageRole.ASSISTANT)
            .order_by(ChatMessage.created_at.desc())
        )
        rows = result.all()
        records = []
        for session, message in rows:
            fb_result = await db.execute(select(Feedback).where(Feedback.message_id == str(message.id)))
            fb = fb_result.scalar()
            cite_result = await db.execute(select(Citation).where(Citation.message_id == str(message.id)))
            cites = cite_result.scalars().all()
            records.append({
                "session_id": str(session.id),
                "answer": message.content,
                "feedback": fb.value if fb else None,
                "citations": [
                    {"document_name": c.document_name, "snippet": c.snippet}
                    for c in cites
                ],
            })
        return records
