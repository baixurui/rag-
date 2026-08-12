from __future__ import annotations

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.chat import ChatMessage, MessageRole, MessageStatus

MAX_CHARS = 6000
MAX_MESSAGES = 20
RETRIEVAL_MAX_CHARS = 3000
RETRIEVAL_MAX_MESSAGES = 8
MODEL_UNAVAILABLE_PREFIX = "抱歉，模型服务暂时不可用"


async def get_history(
    session_id: str,
    db: AsyncSession,
    exclude_message_ids: set[str] | None = None,
    *,
    max_messages: int = MAX_MESSAGES,
    max_chars: int = MAX_CHARS,
) -> list[dict[str, str]]:
    if max_messages <= 0 or max_chars <= 0:
        return []

    exclude_message_ids = exclude_message_ids or set()
    result = await db.execute(
        select(ChatMessage)
        .where(ChatMessage.session_id == session_id)
        .order_by(ChatMessage.created_at.desc())
        .limit(max_messages)
    )
    rows = list(result.scalars().all())

    # Keep newest messages while enforcing the character budget, then restore
    # chronological order for the chat model.
    newest_first: list[dict[str, str]] = []
    total = 0
    for msg in rows:
        if str(msg.id) in exclude_message_ids:
            continue
        content = (msg.content or "").strip()
        if not content:
            continue
        if msg.status == MessageStatus.PENDING and msg.role == MessageRole.ASSISTANT:
            continue
        if msg.role == MessageRole.ASSISTANT and content.startswith(MODEL_UNAVAILABLE_PREFIX):
            continue

        remaining = max_chars - total
        if remaining <= 0:
            break
        if len(content) > remaining:
            if newest_first:
                break
            content = content[:remaining]

        role = "assistant" if msg.role == MessageRole.ASSISTANT else "user"
        newest_first.append({"role": role, "content": content})
        total += len(content)

    newest_first.reverse()
    return newest_first
