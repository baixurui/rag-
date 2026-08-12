from pydantic import BaseModel, Field

RAG_SCENARIOS = ("knowledge_base", "general_qa", "customer_service")


class KnowledgeBaseCreate(BaseModel):
    name: str = Field(min_length=1, max_length=128)
    description: str = ""
    scenarios: list[str] = Field(default_factory=lambda: list(RAG_SCENARIOS))


class KnowledgeBaseUpdate(BaseModel):
    name: str | None = Field(default=None, min_length=1, max_length=128)
    description: str | None = None
    scenarios: list[str] | None = None


class KnowledgeBaseRead(BaseModel):
    id: str
    owner_id: str
    name: str
    description: str = ""
    document_count: int = 0
    count: int = 0
    scenario: str = "knowledge_base"
    scenarios: list[str] = Field(default_factory=lambda: list(RAG_SCENARIOS))
