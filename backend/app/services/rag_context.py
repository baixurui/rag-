from __future__ import annotations

from sqlalchemy.ext.asyncio import AsyncSession

from app.services.conversation_context import get_history

SYSTEM_PROMPT = (
    "你是企业知识库助手。请严格基于参考资料回答问题。"
    "历史对话仅用于理解当前问题中的指代、省略和上下文；"
    "事实性结论应优先依据当前轮提供的参考资料。"
    "引用具体资料编号，如 [1]、[2]。"
    "参考资料中无相关信息，或参考资料与用户问题主题不匹配时，"
    "必须如实说明当前知识库没有相关资料，不得根据模型常识或历史回答继续推断。"
)


async def build_rag_messages(
    session_id: str,
    query: str,
    chunks: list[dict],
    db: AsyncSession,
    exclude_message_ids: set[str] | None = None,
) -> list[dict[str, str]]:
    ctx_parts = []
    for i, c in enumerate(chunks, 1):
        ctx_parts.append(f"[{i}] {c['content']}")
    context_text = "\n\n".join(ctx_parts)

    if context_text:
        user_content = f"参考资料：\n\n{context_text}\n\n用户问题：{query}\n\n请基于以上资料回答问题："
    else:
        user_content = query

    history = await get_history(session_id, db, exclude_message_ids=exclude_message_ids)
    messages: list[dict[str, str]] = [{"role": "system", "content": SYSTEM_PROMPT}]
    messages.extend(history)
    messages.append({"role": "user", "content": user_content})
    return messages
