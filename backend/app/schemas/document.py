from pydantic import BaseModel, ConfigDict, Field

from app.models.document import DocumentStatus
from app.models.document_job import DocumentJobStatus


class DocumentRead(BaseModel):
    id: str
    kb_id: str
    owner_id: str
    filename: str
    content_type: str
    parse_status: DocumentStatus
    parse_error: str = ""
    chunk_count: int = 0
    storage_key: str = ""
    content_hash: str = ""
    index_version: int = 0
    tags: list = []


class DocumentJobRead(BaseModel):
    id: str
    document_id: str
    status: DocumentJobStatus
    stage: str
    target_version: int
    attempts: int
    max_attempts: int
    chunk_strategy: str = ""
    chunk_strategy_version: str = ""
    chunk_metrics: dict = Field(default_factory=dict)
    error_code: str = ""
    error_message: str = ""


class DocumentAccepted(BaseModel):
    document: DocumentRead
    job: DocumentJobRead


class DocumentBatchAccepted(BaseModel):
    items: list[DocumentAccepted]


class FigmaDocumentRead(BaseModel):
    id: str
    knowledgeBaseId: str
    name: str
    type: str
    size: str
    uploadedAt: str
    status: str
    tags: list = []


class DocumentPreview(BaseModel):
    id: str
    filename: str
    content: str


class DocumentChunkRead(BaseModel):
    id: str
    document_id: str
    chunk_index: int
    title_path: str
    content: str
    context_text: str


class FigmaChunkRead(BaseModel):
    id: int
    tokens: int
    text: str


class ChunkPayload(BaseModel):
    document: FigmaDocumentRead
    previewText: str
    chunks: list[FigmaChunkRead]


class DocumentDiagnosticChunk(BaseModel):
    id: int
    tokens: int
    text: str
    source: str | None = None
    contentType: str | None = None
    pageNo: int | str | None = None
    documentTitle: str | None = None
    chapterNo: str | None = None
    sectionNo: str | None = None
    clauseNo: str | None = None
    tableNo: str | None = None
    contextPrefix: str | None = None
    metadata: dict = {}


class DocumentDiagnostics(BaseModel):
    document: FigmaDocumentRead
    parseError: str | None = None
    storageBucket: str | None = None
    storageKey: str | None = None
    storageUri: str | None = None
    checksumSha256: str | None = None
    chunkCount: int
    chunks: list[DocumentDiagnosticChunk]


class ProcessRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
