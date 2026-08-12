from __future__ import annotations

from pathlib import Path

from fastapi import APIRouter, Depends, HTTPException, status
from fastapi.responses import FileResponse

from app.api.deps import get_current_user
from app.models.user import User
from app.services.document_service import get_doc

router = APIRouter(prefix="/documents", tags=["downloads"])


@router.get("/{document_id}/download")
async def download(document_id: str, user: User = Depends(get_current_user)):
    doc = await get_doc(document_id, user)
    if not doc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="文档不存在")
    path = Path(doc.storage_path)
    if not path.exists():
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="文件不存在")
    return FileResponse(path, filename=doc.filename, media_type="application/octet-stream")
