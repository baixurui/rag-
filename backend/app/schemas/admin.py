from pydantic import BaseModel


class DashboardSummary(BaseModel):
    knowledge_base_count: int
    document_count: int
    chat_session_count: int
    question_count: int
