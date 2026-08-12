#!/usr/bin/env python3
"""Batch-parse documents with MinerU and export semantic chunks by content type."""

from __future__ import annotations

import argparse
import csv
import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
from dataclasses import dataclass
from html.parser import HTMLParser
from pathlib import Path
from typing import Any

IMAGE_EXTENSIONS = {".png", ".jpg", ".jpeg", ".bmp", ".gif", ".webp", ".tiff"}
DOCUMENT_EXTENSIONS = {".pdf", ".docx", ".doc", ".pptx", ".xlsx"}
CATEGORY_DIRS = {
    "text": "文本",
    "form": "表单",
    "table": "表格",
    "image": "图片",
    "chart": "图表",
}
FORM_HINTS = (
    "技术问题单",
    "question sheet",
    "业务部",
    "立案号",
    "审批",
    "approval",
    "researcher",
    "备注",
    "note",
)
CHART_HINTS = ("chart", "figure", "plot", "graph", "图表", "曲线", "柱状", "折线", "饼图", "趋势")
MAX_CHARS = 1400
OVERLAP_CHARS = 180


@dataclass
class ParseResult:
    source: Path
    status: str
    message: str
    mineru_dir: str | None = None
    chunk_counts: dict[str, int] | None = None


class TextExtractor(HTMLParser):
    def __init__(self) -> None:
        super().__init__()
        self.parts: list[str] = []

    def handle_data(self, data: str) -> None:
        if data.strip():
            self.parts.append(data.strip())

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        if tag in {"p", "br", "tr", "li"}:
            self.parts.append("\n")

    def get_text(self) -> str:
        text = " ".join(self.parts)
        text = re.sub(r"[ \t\r\f\v]+", " ", text)
        text = re.sub(r"\n\s*", "\n", text)
        return re.sub(r"\n{3,}", "\n\n", text).strip()


def html_to_text(html: str) -> str:
    parser = TextExtractor()
    parser.feed(html or "")
    return parser.get_text()


def safe_stem(path: Path) -> str:
    stem = re.sub(r"[\\/:*?\"<>|\s]+", "_", path.stem).strip("._")
    return stem or hashlib.sha1(str(path).encode()).hexdigest()[:12]


def normalize_text(text: str) -> str:
    text = re.sub(r"\r\n?", "\n", text or "")
    text = re.sub(r"[\t ]+", " ", text)
    text = re.sub(r"[ ]{2,}", " ", text)
    text = re.sub(r"\n{3,}", "\n\n", text)
    return text.strip()


def semantic_chunks(text: str, max_chars: int = MAX_CHARS, overlap: int = OVERLAP_CHARS) -> list[str]:
    text = normalize_text(text)
    if not text:
        return []

    units = [unit.strip() for unit in re.split(r"(?<=[。！？!?；;])\s*|\n{2,}", text) if unit.strip()]
    if not units:
        units = [text]

    chunks: list[str] = []
    current = ""
    for unit in units:
        if len(unit) > max_chars:
            if current:
                chunks.append(current.strip())
                current = ""
            for start in range(0, len(unit), max_chars - overlap):
                chunk = unit[start : start + max_chars].strip()
                if chunk:
                    chunks.append(chunk)
            continue
        candidate = f"{current}\n{unit}".strip() if current else unit
        if len(candidate) <= max_chars:
            current = candidate
        else:
            if current:
                chunks.append(current.strip())
            prefix = current[-overlap:].strip() if overlap and current else ""
            current = f"{prefix}\n{unit}".strip() if prefix else unit
    if current:
        chunks.append(current.strip())
    return chunks


def detect_table_category(item: dict[str, Any], text: str) -> str:
    raw = json.dumps(item, ensure_ascii=False).lower()
    lowered = text.lower()
    if any(hint.lower() in lowered or hint.lower() in raw for hint in FORM_HINTS):
        return "form"
    return "table"


def detect_image_category(path: str, caption: str = "") -> str:
    lowered = f"{path} {caption}".lower()
    if any(hint.lower() in lowered for hint in CHART_HINTS):
        return "chart"
    return "image"


def flatten_content_list(data: Any) -> list[dict[str, Any]]:
    items: list[dict[str, Any]] = []
    if isinstance(data, dict):
        if "type" in data:
            items.append(data)
        else:
            for value in data.values():
                items.extend(flatten_content_list(value))
    elif isinstance(data, list):
        for value in data:
            items.extend(flatten_content_list(value))
    return items


def read_json(path: Path) -> Any:
    return json.loads(path.read_text(encoding="utf-8"))


def find_content_list(doc_dir: Path) -> Path | None:
    candidates = sorted(doc_dir.rglob("*_content_list_v2.json"))
    if candidates:
        return candidates[0]
    candidates = sorted(doc_dir.rglob("*_content_list.json"))
    return candidates[0] if candidates else None


def find_markdown(doc_dir: Path) -> Path | None:
    candidates = [path for path in sorted(doc_dir.rglob("*.md")) if not path.name.startswith(".")]
    return candidates[0] if candidates else None


def latest_doc_output(mineru_root: Path, source: Path) -> Path | None:
    direct = mineru_root / source.stem
    if direct.exists():
        return direct
    matches = sorted(mineru_root.glob(f"{source.stem}*"), key=lambda path: path.stat().st_mtime, reverse=True)
    return matches[0] if matches else None


def run_mineru(source: Path, mineru_root: Path, backend: str, effort: str) -> tuple[bool, str]:
    command = [
        "mineru",
        "-p",
        str(source),
        "-o",
        str(mineru_root),
        "--backend",
        backend,
        "--method",
        "auto",
        "--lang",
        "ch",
        "--table",
        "true",
        "--formula",
        "false",
    ]
    if backend.startswith("hybrid"):
        command.extend(["--effort", effort, "--image-analysis", "true"])
    env = os.environ.copy()
    env.setdefault("TMPDIR", "/root/autodl-tmp/tmp-pip")
    process = subprocess.run(command, text=True, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, env=env)
    return process.returncode == 0, process.stdout[-8000:]


def convert_doc_to_docx(source: Path, converted_root: Path) -> tuple[Path | None, str]:
    converted_root.mkdir(parents=True, exist_ok=True)
    command = [
        "libreoffice",
        "--headless",
        "--convert-to",
        "docx",
        "--outdir",
        str(converted_root),
        str(source),
    ]
    process = subprocess.run(command, text=True, stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
    target = converted_root / f"{source.stem}.docx"
    if process.returncode == 0 and target.exists():
        return target, process.stdout
    return None, process.stdout


def write_chunk(
    output_root: Path,
    category: str,
    source: Path,
    index: int,
    content: str,
    metadata: dict[str, Any],
    suffix: str = ".md",
) -> Path:
    category_dir = output_root / CATEGORY_DIRS[category]
    category_dir.mkdir(parents=True, exist_ok=True)
    file_name = f"{safe_stem(source)}__{category}__{index:04d}{suffix}"
    target = category_dir / file_name
    frontmatter = "---\n" + json.dumps(metadata, ensure_ascii=False, indent=2) + "\n---\n\n"
    target.write_text(frontmatter + content.strip() + "\n", encoding="utf-8")
    return target


def copy_asset(output_root: Path, category: str, source: Path, asset_path: Path, index: int, metadata: dict[str, Any]) -> Path:
    category_dir = output_root / CATEGORY_DIRS[category]
    category_dir.mkdir(parents=True, exist_ok=True)
    suffix = asset_path.suffix.lower() or ".bin"
    target = category_dir / f"{safe_stem(source)}__{category}__{index:04d}{suffix}"
    shutil.copy2(asset_path, target)
    meta_target = target.with_suffix(target.suffix + ".json")
    meta_target.write_text(json.dumps(metadata | {"asset_file": target.name}, ensure_ascii=False, indent=2), encoding="utf-8")
    return target


def export_pdf_fallback(source: Path, output_root: Path) -> dict[str, int]:
    import fitz
    import pdfplumber

    counts = {key: 0 for key in CATEGORY_DIRS}

    with fitz.open(source) as document:
        for page_index, page in enumerate(document, start=1):
            text = page.get_text("text")
            for chunk in semantic_chunks(text):
                counts["text"] += 1
                write_chunk(
                    output_root,
                    "text",
                    source,
                    counts["text"],
                    chunk,
                    {
                        "source_file": str(source),
                        "content_type": "text",
                        "source_item_type": "pdf_fallback_text",
                        "page_idx": page_index - 1,
                        "chunk_index": counts["text"],
                    },
                )

            for image_index, image_info in enumerate(page.get_images(full=True), start=1):
                xref = image_info[0]
                try:
                    image = document.extract_image(xref)
                except Exception:
                    continue
                image_bytes = image.get("image")
                if not image_bytes:
                    continue
                ext = image.get("ext") or "png"
                category = detect_image_category(f"page_{page_index}_image_{image_index}.{ext}")
                counts[category] += 1
                category_dir = output_root / CATEGORY_DIRS[category]
                category_dir.mkdir(parents=True, exist_ok=True)
                target = category_dir / f"{safe_stem(source)}__{category}__{counts[category]:04d}.{ext}"
                target.write_bytes(image_bytes)
                target.with_suffix(target.suffix + ".json").write_text(
                    json.dumps(
                        {
                            "source_file": str(source),
                            "asset_file": target.name,
                            "content_type": category,
                            "source_item_type": "pdf_fallback_image",
                            "page_idx": page_index - 1,
                            "chunk_index": counts[category],
                        },
                        ensure_ascii=False,
                        indent=2,
                    ),
                    encoding="utf-8",
                )

    with pdfplumber.open(source) as pdf:
        for page_index, page in enumerate(pdf.pages, start=1):
            try:
                tables = page.extract_tables() or []
            except Exception:
                tables = []
            for table in tables:
                rows = []
                for row in table:
                    rows.append(" | ".join((cell or "").strip() for cell in row))
                table_text = "\n".join(row for row in rows if row.strip())
                for chunk in semantic_chunks(table_text):
                    counts["table"] += 1
                    write_chunk(
                        output_root,
                        "table",
                        source,
                        counts["table"],
                        chunk,
                        {
                            "source_file": str(source),
                            "content_type": "table",
                            "source_item_type": "pdf_fallback_table",
                            "page_idx": page_index - 1,
                            "chunk_index": counts["table"],
                        },
                    )

    return counts


def export_chunks(source: Path, doc_dir: Path, output_root: Path) -> dict[str, int]:
    counts = {key: 0 for key in CATEGORY_DIRS}
    content_list_path = find_content_list(doc_dir)
    items: list[dict[str, Any]] = []
    if content_list_path:
        items = flatten_content_list(read_json(content_list_path))

    emitted_text_from_items = False
    for item_index, item in enumerate(items, start=1):
        item_type = str(item.get("type", "")).lower()
        content = item.get("content") if isinstance(item.get("content"), dict) else item
        page_idx = item.get("page_idx") or item.get("page")
        if page_idx is None and isinstance(content, dict):
            page_idx = content.get("page_idx") or content.get("page")

        if item_type == "table":
            html = ""
            caption = ""
            if isinstance(content, dict):
                html = content.get("html") or content.get("table_body") or ""
                caption = " ".join(map(str, content.get("table_caption") or []))
            else:
                html = item.get("table_body") or ""
            text = html_to_text(html)
            category = detect_table_category(item, text)
            chunks = semantic_chunks(text, max_chars=MAX_CHARS, overlap=OVERLAP_CHARS)
            if not chunks and html:
                chunks = [html]
            for chunk in chunks:
                counts[category] += 1
                write_chunk(
                    output_root,
                    category,
                    source,
                    counts[category],
                    chunk,
                    {
                        "source_file": str(source),
                        "mineru_output": str(doc_dir),
                        "content_type": category,
                        "source_item_type": item_type,
                        "page_idx": page_idx,
                        "caption": caption,
                        "chunk_index": counts[category],
                    },
                )
            continue

        if item_type in {"text", "title", "equation", "list"}:
            text = ""
            if isinstance(content, dict):
                text = content.get("text") or content.get("content") or ""
            else:
                text = item.get("text") or item.get("text_body") or ""
            for chunk in semantic_chunks(str(text)):
                emitted_text_from_items = True
                counts["text"] += 1
                write_chunk(
                    output_root,
                    "text",
                    source,
                    counts["text"],
                    chunk,
                    {
                        "source_file": str(source),
                        "mineru_output": str(doc_dir),
                        "content_type": "text",
                        "source_item_type": item_type,
                        "page_idx": page_idx,
                        "chunk_index": counts["text"],
                    },
                )
            continue

        image_path = ""
        caption = ""
        if item_type in {"image", "figure", "chart"}:
            if isinstance(content, dict):
                image_path = content.get("img_path") or content.get("image_path") or content.get("path") or ""
                caption = " ".join(map(str, content.get("caption") or content.get("image_caption") or []))
            image_path = image_path or item.get("img_path") or item.get("image_path") or ""
        if image_path:
            asset = (content_list_path.parent / image_path).resolve() if content_list_path else (doc_dir / image_path).resolve()
            if asset.exists():
                category = "chart" if item_type == "chart" else detect_image_category(image_path, caption)
                counts[category] += 1
                copy_asset(
                    output_root,
                    category,
                    source,
                    asset,
                    counts[category],
                    {
                        "source_file": str(source),
                        "mineru_output": str(doc_dir),
                        "content_type": category,
                        "source_item_type": item_type,
                        "page_idx": page_idx,
                        "caption": caption,
                        "chunk_index": counts[category],
                    },
                )

    for asset in sorted(doc_dir.rglob("*")):
        if asset.suffix.lower() not in IMAGE_EXTENSIONS:
            continue
        category = detect_image_category(asset.name)
        counts[category] += 1
        copy_asset(
            output_root,
            category,
            source,
            asset,
            counts[category],
            {
                "source_file": str(source),
                "mineru_output": str(doc_dir),
                "content_type": category,
                "source_item_type": "asset",
                "chunk_index": counts[category],
            },
        )

    markdown_path = find_markdown(doc_dir)
    if markdown_path and not emitted_text_from_items:
        markdown = markdown_path.read_text(encoding="utf-8", errors="ignore")
        markdown = re.sub(r"!\[[^\]]*\]\([^)]*\)", "", markdown)
        markdown = re.sub(r"<table.*?</table>", "", markdown, flags=re.DOTALL | re.IGNORECASE)
        markdown = html_to_text(markdown) if "<" in markdown and ">" in markdown else markdown
        for chunk in semantic_chunks(markdown):
            counts["text"] += 1
            write_chunk(
                output_root,
                "text",
                source,
                counts["text"],
                chunk,
                {
                    "source_file": str(source),
                    "mineru_output": str(doc_dir),
                    "content_type": "text",
                    "source_item_type": "markdown_fallback",
                    "chunk_index": counts["text"],
                },
            )

    return counts


def collect_sources(input_dir: Path) -> list[Path]:
    return sorted(
        path for path in input_dir.rglob("*") if path.is_file() and path.suffix.lower() in DOCUMENT_EXTENSIONS
    )


def ensure_output_dirs(output_root: Path) -> None:
    output_root.mkdir(parents=True, exist_ok=True)
    for dirname in CATEGORY_DIRS.values():
        (output_root / dirname).mkdir(parents=True, exist_ok=True)


def write_manifest(output_root: Path, results: list[ParseResult]) -> None:
    manifest = [
        {
            "source_file": str(result.source),
            "status": result.status,
            "message": result.message,
            "mineru_dir": result.mineru_dir,
            "chunk_counts": result.chunk_counts or {},
        }
        for result in results
    ]
    (output_root / "manifest.json").write_text(json.dumps(manifest, ensure_ascii=False, indent=2), encoding="utf-8")
    with (output_root / "manifest.csv").open("w", encoding="utf-8", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=["source_file", "status", "message", "mineru_dir", *CATEGORY_DIRS.keys()])
        writer.writeheader()
        for result in results:
            row = {
                "source_file": str(result.source),
                "status": result.status,
                "message": result.message,
                "mineru_dir": result.mineru_dir or "",
            }
            counts = result.chunk_counts or {}
            row.update({key: counts.get(key, 0) for key in CATEGORY_DIRS})
            writer.writerow(row)


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--input-dir", type=Path, default=Path("/root/autodl-tmp/data"))
    parser.add_argument("--output-dir", type=Path, default=Path("/root/autodl-tmp/my-rag/数据分块"))
    parser.add_argument("--mineru-dir", type=Path, default=Path("/root/autodl-tmp/my-rag/数据分块/_mineru_raw"))
    parser.add_argument("--converted-dir", type=Path, default=Path("/root/autodl-tmp/my-rag/数据分块/_converted"))
    parser.add_argument("--backend", default="pipeline", choices=["pipeline", "hybrid-engine", "vlm-engine"])
    parser.add_argument("--effort", default="high", choices=["medium", "high"])
    parser.add_argument("--clean", action="store_true")
    args = parser.parse_args()

    if args.clean and args.output_dir.exists():
        shutil.rmtree(args.output_dir)
    ensure_output_dirs(args.output_dir)
    args.mineru_dir.mkdir(parents=True, exist_ok=True)
    args.converted_dir.mkdir(parents=True, exist_ok=True)

    results: list[ParseResult] = []
    for source in collect_sources(args.input_dir):
        actual_source = source
        if source.suffix.lower() == ".doc":
            converted, message = convert_doc_to_docx(source, args.converted_dir)
            if converted is None:
                results.append(ParseResult(source, "failed", f"doc 转 docx 失败: {message[-1000:]}"))
                continue
            actual_source = converted

        ok, log = run_mineru(actual_source, args.mineru_dir, args.backend, args.effort)
        doc_dir = latest_doc_output(args.mineru_dir, actual_source)
        if not ok or doc_dir is None:
            if source.suffix.lower() == ".pdf":
                try:
                    counts = export_pdf_fallback(source, args.output_dir)
                    status = "ok" if sum(counts.values()) else "empty"
                    message = "MinerU 解析失败，已使用 PyMuPDF/pdfplumber 兜底" if status == "ok" else "MinerU 解析失败，PDF 兜底也未生成有效分块"
                    results.append(ParseResult(source, status, message, None, counts))
                except Exception as exc:
                    results.append(ParseResult(source, "failed", f"MinerU 解析失败且 PDF 兜底失败: {exc}; MinerU: {log[-800:]}"))
                continue
            results.append(ParseResult(source, "failed", f"MinerU 解析失败: {log[-1200:]}"))
            continue
        try:
            counts = export_chunks(source, doc_dir, args.output_dir)
            status = "ok" if sum(counts.values()) else "empty"
            message = "" if status == "ok" else "MinerU 有输出但未生成有效分块"
            results.append(ParseResult(source, status, message, str(doc_dir), counts))
        except Exception as exc:
            results.append(ParseResult(source, "failed", f"导出分块失败: {exc}", str(doc_dir)))

    write_manifest(args.output_dir, results)
    summary = {
        "total_files": len(results),
        "ok": sum(1 for result in results if result.status == "ok"),
        "empty": sum(1 for result in results if result.status == "empty"),
        "failed": sum(1 for result in results if result.status == "failed"),
        "chunk_counts": {
            key: sum((result.chunk_counts or {}).get(key, 0) for result in results)
            for key in CATEGORY_DIRS
        },
    }
    (args.output_dir / "summary.json").write_text(json.dumps(summary, ensure_ascii=False, indent=2), encoding="utf-8")
    print(json.dumps(summary, ensure_ascii=False, indent=2))
    return 0 if summary["failed"] == 0 else 2


if __name__ == "__main__":
    sys.exit(main())
