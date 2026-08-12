from __future__ import annotations

from sqlalchemy import func, select

from app.db.base import import_models
from app.db.session import session_scope
from app.models.chat import ChatMessage, MessageRole
from app.models.document import Document
from app.models.knowledge_base import KnowledgeBase
from app.models.user import User, UserRole


async def get_summary(user: User) -> dict:
    import_models()
    async with session_scope() as db:
        kb_stmt = select(KnowledgeBase)
        doc_stmt = select(func.count(Document.id))
        q_stmt = select(func.count(ChatMessage.id)).where(ChatMessage.role == MessageRole.USER)

        if user.role != UserRole.ADMIN:
            kb_stmt = kb_stmt.where(KnowledgeBase.owner_id == str(user.id))
            doc_stmt = doc_stmt.where(Document.owner_id == str(user.id))
            q_stmt = q_stmt.where(ChatMessage.owner_id == str(user.id))

        kb_result = await db.execute(kb_stmt)
        kbs = list(kb_result.scalars().all())

        doc_count = await db.scalar(doc_stmt) or 0
        q_count = await db.scalar(q_stmt) or 0

        distribution = []
        for kb in kbs:
            file_count = await db.scalar(
                select(func.count(Document.id)).where(Document.kb_id == str(kb.id))
            ) or 0
            distribution.append({"name": kb.name, "fileCount": file_count})

    return {
        "kpis": [
            {"key": "knowledge_bases", "label": "知识库数量", "value": str(len(kbs)),
             "delta": "+0%", "up": True, "sub": "当前可访问知识库"},
            {"key": "documents", "label": "文档数量", "value": str(doc_count),
             "delta": "+0%", "up": True, "sub": "已上传文档"},
            {"key": "api_calls_today", "label": "今日问答", "value": str(q_count),
             "delta": "+0%", "up": True, "sub": "持久化问答统计"},
        ],
        "usageTrend": [
            {"day": d, "calls": q_count, "processed": doc_count}
            for d in ("周一", "周二", "周三", "周四", "周五", "周六", "周日")
        ],
        "knowledgeBaseDistribution": distribution,
    }
