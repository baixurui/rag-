from __future__ import annotations

from fastapi import APIRouter, Depends, File, Response, UploadFile, status

from app.api.deps import get_current_user
from app.api.v1.serializers import (
    serialize_accepted,
    serialize_chunk_figma,
    serialize_diagnostics,
    serialize_doc_figma,
    serialize_job,
    serialize_preview,
)
from app.models.user import User
from app.schemas.document import (
    ChunkPayload,
    DocumentAccepted,
    DocumentBatchAccepted,
    DocumentJobRead,
    DocumentPreview,
    FigmaDocumentRead,
    ProcessRequest,
)
from app.services.document_service import (
    create_docs,
    delete_doc,
    get_chunks_for_doc,
    get_doc,
    get_latest_job,
    get_preview_text,
    list_docs,
    schedule_doc,
)

router = APIRouter(tags=["documents"])


@router.get("/knowledge-bases/{kb_id}/documents", response_model=list[FigmaDocumentRead])
async def list_items(kb_id: str, tag: str | None = None, current_user: User = Depends(get_current_user)):
    docs = await list_docs(kb_id, current_user)
    if tag:
        docs = [d for d in docs if tag in (getattr(d, "tags", None) or [])]
    return [serialize_doc_figma(d) for d in docs]


@router.post(
    "/knowledge-bases/{kb_id}/documents",
    response_model=DocumentBatchAccepted,
    status_code=status.HTTP_202_ACCEPTED,
)
async def upload_items(
    kb_id: str,
    file: UploadFile | None = File(default=None),
    files: list[UploadFile] | None = File(default=None),
    current_user: User = Depends(get_current_user),
):
    uploads = files or ([file] if file is not None else [])
    created = await create_docs(kb_id, uploads, current_user)
    return DocumentBatchAccepted(
        items=[serialize_accepted(item) for item in created]
    )


@router.get("/documents/{document_id}", response_model=FigmaDocumentRead)
async def get_item(document_id: str, current_user: User = Depends(get_current_user)):
    return serialize_doc_figma(await get_doc(document_id, current_user))


@router.delete("/documents/{document_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_item(document_id: str, current_user: User = Depends(get_current_user)):
    await delete_doc(document_id, current_user)
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.get("/documents/{document_id}/preview", response_model=DocumentPreview)
async def preview(document_id: str, current_user: User = Depends(get_current_user)):
    doc = await get_doc(document_id, current_user)
    text = await get_preview_text(document_id, current_user)
    return serialize_preview(doc, text)


@router.get("/documents/{document_id}/chunks", response_model=ChunkPayload)
async def chunks(document_id: str, current_user: User = Depends(get_current_user)):
    doc = await get_doc(document_id, current_user)
    chunk_list = await get_chunks_for_doc(document_id, current_user)
    text = await get_preview_text(document_id, current_user)
    return ChunkPayload(
        document=serialize_doc_figma(doc),
        previewText=text,
        chunks=[serialize_chunk_figma(c) for c in chunk_list],
    )


@router.get("/documents/{document_id}/diagnostics")
async def diagnostics(document_id: str, current_user: User = Depends(get_current_user)):
    doc = await get_doc(document_id, current_user)
    chunk_list = await get_chunks_for_doc(document_id, current_user)
    return serialize_diagnostics(doc, chunk_list)


@router.get(
    "/documents/{document_id}/jobs/latest",
    response_model=DocumentJobRead,
)
async def latest_job(
    document_id: str,
    current_user: User = Depends(get_current_user),
):
    return serialize_job(await get_latest_job(document_id, current_user))


@router.post(
    "/documents/{document_id}/reindex",
    response_model=DocumentAccepted,
    status_code=status.HTTP_202_ACCEPTED,
)
async def reindex(
    document_id: str,
    current_user: User = Depends(get_current_user),
):
    return serialize_accepted(await schedule_doc(document_id, current_user))


@router.post(
    "/documents/{document_id}/process",
    response_model=DocumentAccepted,
    status_code=status.HTTP_202_ACCEPTED,
)
async def process(
    document_id: str,
    payload: ProcessRequest,
    current_user: User = Depends(get_current_user),
):
    return serialize_accepted(await schedule_doc(document_id, current_user))
