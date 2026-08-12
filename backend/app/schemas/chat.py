from pydantic import BaseModel, Field, model_validator


class ChatSessionCreate(BaseModel):
    title: str = "新会话"
    kb_ids: list[str] = Field(default_factory=list)
    scenario: str = "knowledge_base"
    knowledgeBaseId: str | None = None

    @model_validator(mode="after")
    def normalize_kb_ids(self) -> "ChatSessionCreate":
        if self.knowledgeBaseId and not self.kb_ids:
            self.kb_ids = [self.knowledgeBaseId]
        return self


class ChatSessionUpdate(BaseModel):
    title: str


class ChatSessionRead(BaseModel):
    id: str
    owner_id: str | None = None
    ownerId: str | None = None
    title: str
    kb_ids: list[str] = Field(default_factory=list)
    scenario: str = "knowledge_base"
    knowledgeBaseId: str | None = None
    updatedAt: str | None = None


class ChatMessageCreate(BaseModel):
    content: str
    scenario: str = "knowledge_base"


class CitationRead(BaseModel):
    id: int = 1
    source: str
    chunkId: str | int | None = None
    chunk_id: str | None = None
    text: str
    document_name: str | None = None
    document_id: str | None = None
    snippet: str | None = None
    score: float = 0.0


class ChatMessageRead(BaseModel):
    id: str
    session_id: str | None = None
    sessionId: str | None = None
    role: str
    content: str | None = None
    text: str
    status: str | None = None
    citations: list[CitationRead] = Field(default_factory=list)
    feedback: str | None = None
    createdAt: str


class ChatMessageResponse(BaseModel):
    session: ChatSessionRead
    userMessage: ChatMessageRead
    assistantMessage: ChatMessageRead


class FeedbackRequest(BaseModel):
    value: str
