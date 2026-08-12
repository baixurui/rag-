from __future__ import annotations

from datetime import datetime, timezone
from uuid import uuid4

from fastapi import HTTPException, status
from sqlalchemy import select

from app.db.base import import_models
from app.db.session import session_scope
from app.models.chat import ChatMessage
from app.models.feedback import Feedback, FeedbackValue
from app.models.user import User, UserRole


async def set_feedback(message_id: str, value: str, user: User) -> Feedback:
    import_models()
    async with session_scope() as db:
        msg = await db.get(ChatMessage, message_id)
        if not msg:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="消息不存在")
        if user.role not in (UserRole.SUPER_ADMIN, UserRole.ADMIN) and str(msg.owner_id) != str(user.id):
            raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="无权反馈该消息")

        result = await db.execute(select(Feedback).where(Feedback.message_id == message_id))
        fb = result.scalar()

        if fb is None:
            fb = Feedback(
                id=str(uuid4()),
                message_id=message_id,
                owner_id=str(user.id),
                value=FeedbackValue(value),
            )
            db.add(fb)
        else:
            fb.value = FeedbackValue(value)
            fb.owner_id = str(user.id)
            fb.updated_at = datetime.now(timezone.utc)

        await db.flush()
        db.expunge(fb)
        return fb
