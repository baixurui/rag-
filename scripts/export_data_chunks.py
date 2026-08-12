"""Export uploaded source files into classified semantic chunks."""

from __future__ import annotations

import argparse
from dataclasses import dataclass
from datetime import datetime, timezone
import json
import os
from pathlib import Path
import re
import sqlite3
import shutil
import subprocess
import tempfile

CHINESE_DIGITS = "零一二三四五六七八九"
TEXT_CATEGORIES = ("文本", "表单", "表格")
CATEGORIES = ("文本", "表单", "表格", "图片", "图表")
FORM_KEYWORDS = ("姓名", "日期", "部门", "单位", "编号", "签字", "填报", "审批", "联系人", "电话")
TEXT_SUFFIXES = {".txt", ".md"}
DOCX_SUFFIXES = {".docx"}
PDF_SUFFIXES = {".pdf"}
CHART_KEYWORDS = ("图表", "图", "流程", "架构", "统计", "柱状", "折线", "饼图", "组织结构", "chart", "diagram", "flow")


@dataclass
class TextChunk:
    category: str
    content: str
    title_path: str = "未分类"


@dataclass
class ParsedSource:
    markdown: str
    media: list[Path]


@dataclass
class DatabaseChunk:
    document_id: str
    document_name: str
    document_status: str
    content_type: str
    storage_path: str
    chunk_id: str
    chunk_index: int
    title_path: str
    content: str
    context_text: str
    token_count: int
    parent_id: str
    is_parent: bool
    index_version: int


def chinese_number(value: int) -> str:
    if value <= 0:
        raise ValueError("中文序号只支持正整数")
    if value < 10:
        return CHINESE_DIGITS[value]
    if value == 10:
        return "十"
    if value < 20:
        return "十" + CHINESE_DIGITS[value % 10]
    if value < 100:
        tens, ones = divmod(value, 10)
        return CHINESE_DIGITS[tens] + "十" + (CHINESE_DIGITS[ones] if ones else "")
    hundreds, rest = divmod(value, 100)
    prefix = CHINESE_DIGITS[hundreds] + "百"
    if rest == 0:
        return prefix
    if rest < 10:
        return prefix + "零" + CHINESE_DIGITS[rest]
    return prefix + chinese_number(rest)


def looks_like_table(block: str) -> bool:
    lines = [line.strip() for line in block.splitlines() if line.strip()]
    return len(lines) >= 2 and all(line.startswith("|") and line.endswith("|") for line in lines[:2])


def looks_like_form(block: str) -> bool:
    keyword_hits = sum(1 for keyword in FORM_KEYWORDS if keyword in block)
    key_value_hits = len(re.findall(r"[一-鿿A-Za-z0-9_]{2,12}\s*[:：]", block))
    return keyword_hits >= 2 or key_value_hits >= 3


def classify_text_block(block: str) -> str:
    if looks_like_table(block):
        return "表格"
    if looks_like_form(block):
        return "表单"
    return "文本"


def split_markdown_semantically(markdown: str, chunk_size: int = 800) -> list[TextChunk]:
    chunks: list[TextChunk] = []
    headings: list[str] = []
    current = ""
    current_title = "未分类"

    def flush_text() -> None:
        nonlocal current
        content = current.strip()
        if content:
            chunks.append(TextChunk(classify_text_block(content), content, current_title))
        current = ""

    for raw_block in re.split(r"\n\s*\n", markdown):
        block = raw_block.strip()
        if not block:
            continue
        if block.startswith("#"):
            marker, _, title = block.partition(" ")
            if marker and set(marker) == {"#"} and title.strip():
                flush_text()
                level = len(marker)
                headings[:] = headings[: level - 1]
                headings.append(title.strip())
                current_title = " > ".join(headings)
                continue
        category = classify_text_block(block)
        if category in {"表格", "表单"}:
            flush_text()
            chunks.append(TextChunk(category, block, current_title))
            continue
        if not current:
            current = block
        elif len(current) + len(block) + 2 <= chunk_size:
            current = f"{current}\n\n{block}"
        else:
            flush_text()
            current = block
    flush_text()
    return chunks


class ChunkWriter:
    def __init__(self, output_dir: Path) -> None:
        self.output_dir = Path(output_dir)
        for category in CATEGORIES:
            (self.output_dir / category).mkdir(parents=True, exist_ok=True)

    def next_path(self, category: str, suffix: str) -> Path:
        directory = self.output_dir / category
        index = 1
        while True:
            candidate = directory / f"{category}{chinese_number(index)}{suffix}"
            if not candidate.exists():
                return candidate
            index += 1

    def write_text_chunk(self, chunk: TextChunk, source_name: str, source_path: Path) -> Path:
        path = self.next_path(chunk.category, ".md")
        body = (
            "---\n"
            f"类别: {chunk.category}\n"
            f"来源文件: {source_name}\n"
            f"原始路径: {source_path}\n"
            f"标题路径: {chunk.title_path}\n"
            "---\n\n"
            f"{chunk.content.strip()}\n"
        )
        path.write_text(body, encoding="utf-8")
        return path

    def write_database_chunk(self, chunk: DatabaseChunk, category: str, ordinal: int) -> Path:
        source_stem = Path(chunk.document_name).stem or "未命名文档"
        source_stem = re.sub(r'[\\/:*?"<>|]+', "_", source_stem).strip(" ._") or "未命名文档"
        source_stem = source_stem[:96]
        role = "父块" if chunk.is_parent else "子块"
        filename = (
            f"{category}_{ordinal:04d}_{source_stem}_{role}_"
            f"{chunk.chunk_index:04d}_{chunk.chunk_id[:8]}.md"
        )
        path = self.output_dir / category / filename
        body = (
            "---\n"
            f"类别: {category}\n"
            f"来源文件: {chunk.document_name}\n"
            f"原始路径: {chunk.storage_path}\n"
            f"文档ID: {chunk.document_id}\n"
            f"chunk ID: {chunk.chunk_id}\n"
            f"父块ID: {chunk.parent_id}\n"
            f"父子类型: {role}\n"
            f"chunk索引: {chunk.chunk_index}\n"
            f"标题路径: {chunk.title_path}\n"
            f"索引版本: {chunk.index_version}\n"
            f"Token数: {chunk.token_count}\n"
            "---\n\n"
            f"{chunk.content.strip()}\n"
        )
        path.write_text(body, encoding="utf-8")
        return path

    def copy_media(self, media_path: Path, category: str) -> Path:
        suffix = media_path.suffix or ".bin"
        target = self.next_path(category, suffix)
        shutil.copy2(media_path, target)
        return target

    def write_manifest(self, manifest: dict) -> Path:
        path = self.output_dir / "导出清单.json"
        path.write_text(json.dumps(manifest, ensure_ascii=False, indent=2), encoding="utf-8")
        return path


def parse_docx(path: Path) -> ParsedSource:
    from docx import Document

    try:
        document = Document(str(path))
    except Exception:
        try:
            text = path.read_text(encoding="utf-8")
        except UnicodeDecodeError:
            text = path.read_bytes().decode("utf-8", errors="ignore")
        return ParsedSource(markdown=text or f"# {path.name}\n\nDOCX 文件无法作为 Office 文档打开。", media=[])

    parts: list[str] = []
    for paragraph in document.paragraphs:
        text = paragraph.text.strip()
        if not text:
            continue
        style = paragraph.style.name if paragraph.style else ""
        if style.startswith("Heading"):
            level_text = style.replace("Heading ", "")
            level = int(level_text) if level_text.isdigit() else 1
            parts.append(f"{'#' * max(1, min(level, 6))} {text}")
        else:
            parts.append(text)

    for table in document.tables:
        rows: list[str] = []
        for row in table.rows:
            cells = [cell.text.strip().replace("\n", " ") for cell in row.cells]
            rows.append("| " + " | ".join(cells) + " |")
        if rows:
            column_count = max(rows[0].count("|") - 1, 1)
            separator = "| " + " | ".join(["---"] * column_count) + " |"
            rows.insert(1, separator)
            parts.append("\n".join(rows))

    media = extract_docx_images(path)
    return ParsedSource(markdown="\n\n".join(parts), media=media)


def extract_docx_images(path: Path) -> list[Path]:
    import zipfile

    output_dir = Path(tempfile.mkdtemp(prefix="docx_images_"))
    media_paths: list[Path] = []
    with zipfile.ZipFile(path) as archive:
        for name in archive.namelist():
            if not name.startswith("word/media/"):
                continue
            suffix = Path(name).suffix.lower() or ".bin"
            target = output_dir / f"{len(media_paths) + 1}{suffix}"
            target.write_bytes(archive.read(name))
            media_paths.append(target)
    return media_paths


MINERU_BIN = Path("/root/miniconda3/envs/rag/bin/magic-pdf")
MEDIA_SUFFIXES = {".png", ".jpg", ".jpeg", ".bmp", ".tif", ".tiff"}


def collect_mineru_output(output_dir: Path) -> ParsedSource:
    markdown_parts: list[str] = []
    for markdown_file in sorted(output_dir.rglob("*.md")):
        text = markdown_file.read_text(encoding="utf-8", errors="ignore")
        if text.strip():
            markdown_parts.append(text)
    media = [
        path
        for path in sorted(output_dir.rglob("*"))
        if path.is_file() and path.suffix.lower() in MEDIA_SUFFIXES
    ]
    return ParsedSource(markdown="\n\n".join(markdown_parts), media=media)


def parse_pdf(path: Path, timeout: int = 600) -> ParsedSource:
    output_dir = Path(tempfile.mkdtemp(prefix="mineru_export_"))
    if MINERU_BIN.exists():
        cmd = [str(MINERU_BIN), "-p", str(path), "-o", str(output_dir), "-m", "txt", "-l", "ch"]
        result = subprocess.run(
            cmd,
            capture_output=True,
            text=True,
            timeout=timeout,
            env={**os.environ, "PYTHONUNBUFFERED": "1"},
        )
        if result.returncode == 0:
            parsed = collect_mineru_output(output_dir)
            if parsed.markdown.strip() or parsed.media:
                return parsed
    return ParsedSource(markdown=extract_pdf_text(path), media=[])


def extract_pdf_text(path: Path) -> str:
    try:
        import fitz
    except Exception:
        return f"# {path.name}\n\nPDF 解析失败：PyMuPDF 不可用。"
    try:
        document = fitz.open(path)
    except Exception as exc:
        return f"# {path.name}\n\nPDF 解析失败：{exc}"
    pages: list[str] = []
    try:
        for page_index, page in enumerate(document, start=1):
            text = page.get_text().strip()
            if text:
                pages.append(f"# 第{page_index}页\n\n{text}")
    finally:
        document.close()
    return "\n\n".join(pages) or f"# {path.name}\n\nPDF 文件无可提取文本。"


def classify_media(path: Path, context: str = "") -> str:
    haystack = f"{path.name}\n{context}".lower()
    return "图表" if any(keyword.lower() in haystack for keyword in CHART_KEYWORDS) else "图片"


def parse_source(path: Path) -> ParsedSource:
    suffix = path.suffix.lower()
    if suffix in PDF_SUFFIXES:
        return parse_pdf(path)
    if suffix in DOCX_SUFFIXES:
        return parse_docx(path)
    if suffix in TEXT_SUFFIXES:
        return ParsedSource(markdown=path.read_text(encoding="utf-8", errors="ignore"), media=[])
    if suffix in MEDIA_SUFFIXES:
        return ParsedSource(markdown="", media=[path])
    raise ValueError(f"不支持的文件类型: {path.suffix}")


def export_files(input_dir: Path, output_dir: Path) -> dict:
    writer = ChunkWriter(output_dir)
    manifest = {
        "input_dir": str(input_dir),
        "output_dir": str(output_dir),
        "processed": 0,
        "failed": 0,
        "skipped": 0,
        "counts": {category: 0 for category in CATEGORIES},
        "errors": [],
    }
    for source in sorted(Path(input_dir).iterdir()):
        if not source.is_file():
            continue
        try:
            parsed = parse_source(source)
        except ValueError as exc:
            manifest["skipped"] += 1
            manifest["errors"].append({"file": source.name, "error": str(exc)})
            continue
        except Exception as exc:
            manifest["failed"] += 1
            manifest["errors"].append({"file": source.name, "error": str(exc)})
            continue
        for chunk in split_markdown_semantically(parsed.markdown):
            writer.write_text_chunk(chunk, source.name, source)
            manifest["counts"][chunk.category] += 1
        for media_path in parsed.media:
            category = classify_media(media_path, parsed.markdown)
            writer.copy_media(media_path, category)
            manifest["counts"][category] += 1
        manifest["processed"] += 1
    writer.write_manifest(manifest)
    return manifest


DEFAULT_INPUT = Path("/root/autodl-tmp/my-rag/storage/files")
DEFAULT_OUTPUT = Path("/root/autodl-tmp/my-rag/数据分块")
DEFAULT_DATABASE = Path("/root/autodl-tmp/my-rag/data/rag.db")


def export_active_chunks(database_path: Path, output_dir: Path) -> dict:
    """Export chunks from each document's active database index version."""
    writer = ChunkWriter(output_dir)
    manifest = {
        "mode": "active_database_chunks",
        "database": str(database_path),
        "output_dir": str(output_dir),
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "documents": 0,
        "chunks": 0,
        "chunk_roles": {"parent": 0, "child": 0},
        "counts": {category: 0 for category in CATEGORIES},
        "document_versions": {},
        "files": [],
        "errors": [],
    }

    connection = sqlite3.connect(str(database_path))
    connection.row_factory = sqlite3.Row
    try:
        rows = connection.execute(
            """
            SELECT
                d.id AS document_id,
                d.filename AS document_name,
                d.parse_status AS document_status,
                d.content_type AS content_type,
                d.storage_path AS storage_path,
                d.index_version AS active_version,
                c.id AS chunk_id,
                c.chunk_index AS chunk_index,
                c.title_path AS title_path,
                c.content AS content,
                c.context_text AS context_text,
                c.token_count AS token_count,
                c.parent_id AS parent_id,
                c.is_parent AS is_parent,
                c.index_version AS index_version
            FROM document_chunks AS c
            JOIN documents AS d ON d.id = c.document_id
            WHERE d.index_version > 0
              AND c.index_version = d.index_version
            ORDER BY d.filename, c.is_parent DESC, c.chunk_index, c.id
            """
        ).fetchall()
    finally:
        connection.close()

    document_ids = set()
    category_ordinals = {category: 0 for category in CATEGORIES}
    for row in rows:
        chunk = DatabaseChunk(
            document_id=str(row["document_id"]),
            document_name=str(row["document_name"] or ""),
            document_status=str(row["document_status"] or ""),
            content_type=str(row["content_type"] or ""),
            storage_path=str(row["storage_path"] or ""),
            chunk_id=str(row["chunk_id"]),
            chunk_index=int(row["chunk_index"]),
            title_path=str(row["title_path"] or "未分类"),
            content=str(row["content"] or ""),
            context_text=str(row["context_text"] or ""),
            token_count=int(row["token_count"] or 0),
            parent_id=str(row["parent_id"] or ""),
            is_parent=bool(row["is_parent"]),
            index_version=int(row["index_version"]),
        )
        category = classify_text_block(chunk.content)
        category_ordinals[category] += 1
        output_path = writer.write_database_chunk(chunk, category, category_ordinals[category])

        document_ids.add(chunk.document_id)
        manifest["chunks"] += 1
        manifest["counts"][category] += 1
        role = "parent" if chunk.is_parent else "child"
        manifest["chunk_roles"][role] += 1
        document_record = manifest["document_versions"].setdefault(
            chunk.document_id,
            {
                "filename": chunk.document_name,
                "parse_status": chunk.document_status,
                "content_type": chunk.content_type,
                "storage_path": chunk.storage_path,
                "index_version": chunk.index_version,
                "chunks": 0,
                "counts": {category_name: 0 for category_name in CATEGORIES},
            },
        )
        document_record["chunks"] += 1
        document_record["counts"][category] += 1
        manifest["files"].append(
            {
                "path": str(output_path.relative_to(output_dir)),
                "category": category,
                "document_id": chunk.document_id,
                "document_name": chunk.document_name,
                "chunk_id": chunk.chunk_id,
                "parent_id": chunk.parent_id,
                "is_parent": chunk.is_parent,
                "chunk_index": chunk.chunk_index,
                "title_path": chunk.title_path,
                "index_version": chunk.index_version,
                "token_count": chunk.token_count,
                "content_chars": len(chunk.content),
            }
        )

    manifest["documents"] = len(document_ids)
    writer.write_manifest(manifest)
    return manifest


def build_arg_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="导出分类语义分块")
    parser.add_argument(
        "--source",
        choices=("files", "database"),
        default="files",
        help="导出来源：原始文件或数据库活动 index_version",
    )
    parser.add_argument("--input", type=Path, default=DEFAULT_INPUT, help="原始文件目录")
    parser.add_argument("--database", type=Path, default=DEFAULT_DATABASE, help="SQLite 数据库路径")
    parser.add_argument("--output", type=Path, default=DEFAULT_OUTPUT, help="分块输出目录")
    return parser


def main() -> int:
    args = build_arg_parser().parse_args()
    if args.source == "database":
        manifest = export_active_chunks(args.database, args.output)
    else:
        manifest = export_files(args.input, args.output)
    print(
        "导出完成："
        f"文档 {manifest.get('documents', manifest.get('processed', 0))} 个，"
        f"chunk {manifest.get('chunks', sum(manifest['counts'].values()))} 个，"
        f"失败 {manifest.get('failed', 0)} 个，"
        f"跳过 {manifest.get('skipped', 0)} 个，"
        f"统计 {manifest['counts']}"
    )
    return 0 if not manifest.get("errors") and manifest.get("failed", 0) == 0 else 1


if __name__ == "__main__":
    raise SystemExit(main())
