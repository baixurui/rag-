from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

from fastapi import UploadFile

ALLOWED_EXT = frozenset({".pdf", ".docx", ".doc", ".md", ".txt", ".xlsx", ".xls"})

ALLOWED_MIME = frozenset({
    "application/pdf",
    "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
    "application/msword",
    "text/markdown",
    "text/plain",
    "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
    "application/vnd.ms-excel",
})

MAX_MB = 100

MAGIC_SIGNATURES = [
    (b"%PDF", ".pdf"),
    (b"\xd0\xcf\x11\xe0", ".doc"),
    (b"PK\x03\x04", None),  # DOCX/XLSX both start with ZIP magic
]


@dataclass
class CheckResult:
    ok: bool
    reason: str = ""


async def check_upload(file: UploadFile) -> CheckResult:
    filename = file.filename or ""
    ext = Path(filename).suffix.lower()

    if ext not in ALLOWED_EXT:
        return CheckResult(False, f"不支持的文件类型: {ext}")

    if file.content_type and file.content_type not in ALLOWED_MIME:
        return CheckResult(False, f"不支持的 MIME 类型: {file.content_type}")

    header = await file.read(512)
    await file.seek(0)

    if len(header) >= 4:
        guessed = _guess_type(header, filename)
        if guessed and guessed != ext and guessed != ".xlsx" and ext != ".xlsx":
            return CheckResult(False, f"文件扩展名与内容不匹配: {ext}, 实际可能是 {guessed}")

    return CheckResult(True)


def _guess_type(header: bytes, filename: str) -> str | None:
    for magic, ext in MAGIC_SIGNATURES:
        if header.startswith(magic):
            if ext is not None:
                return ext
            if b"word/" in header[:512] or Path(filename).suffix.lower() == ".docx":
                return ".docx"
            if b"xl/" in header[:512] or Path(filename).suffix.lower() in (".xlsx", ".xls"):
                return ".xlsx"
    return None
