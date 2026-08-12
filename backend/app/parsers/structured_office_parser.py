"""Order-preserving Office parser with case-table normalization.

The legacy OfficeParser remains importable for compatibility.  This parser is
registered after it and is used by the structured V3 pipeline.
"""

from __future__ import annotations

import re
from pathlib import Path
from typing import Any, Iterable

from app.parsers.base import ParsedDocument


class StructuredOfficeParser:
    content_types = frozenset({
        "text/plain",
        "text/markdown",
        "text/csv",
        "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
        "application/msword",
    })

    def parse(self, file_path: str, content_type: str) -> ParsedDocument:
        path = Path(file_path)
        if path.suffix.lower() == ".docx":
            return self._parse_docx(path)
        if path.suffix.lower() == ".doc":
            return self._parse_doc(path)
        try:
            text = path.read_text(encoding="utf-8")
        except UnicodeDecodeError:
            text = path.read_bytes().decode("utf-8", errors="ignore")
        return ParsedDocument(
            text=text or f"# {path.name}\n\n文档内容已保存。",
            title=path.name,
            metadata={"parser": "office", "structure_source": "plain_text"},
        )

    def _parse_docx(self, path: Path) -> ParsedDocument:
        try:
            from docx import Document as DocxDocument
            doc = DocxDocument(str(path))
            parts: list[str] = []
            case_tables = 0
            for kind, block in self._iter_block_items(doc):
                if kind == "paragraph":
                    text = block.text.strip()
                    if not text:
                        continue
                    style = block.style.name if block.style else ""
                    if style.startswith("Heading"):
                        try:
                            parts.append(f"{'#' * int(style.replace('Heading ', ''))} {text}")
                        except ValueError:
                            parts.append(f"# {text}")
                    else:
                        parts.append(text)
                    continue
                rows = self._table_rows(block)
                if not rows:
                    continue
                if self._is_case_table(rows):
                    case_tables += 1
                    parts.extend(self._linearize_case_table(rows))
                else:
                    width = max(len(row) for row in rows)
                    normalized = [row + [""] * (width - len(row)) for row in rows]
                    markdown = ["| " + " | ".join(row) + " |" for row in normalized]
                    separator = "| " + " | ".join(["---"] * width) + " |"
                    parts.append("\n".join([markdown[0], separator, *markdown[1:]]))
            return ParsedDocument(
                text="\n\n".join(parts) or f"# {path.name}\n\n无有效文本内容。",
                title=path.name,
                metadata={
                    "parser": "office",
                    "structure_source": "docx",
                    "case_tables_linearized": case_tables,
                },
            )
        except Exception:
            try:
                text = path.read_text(encoding="utf-8")
            except UnicodeDecodeError:
                text = path.read_bytes().decode("utf-8", errors="ignore")
            return ParsedDocument(
                text=text or f"# {path.name}\n\n文档内容已保存。",
                title=path.name,
                metadata={"parser": "office", "structure_source": "docx_fallback"},
            )

    def _parse_doc(self, path: Path) -> ParsedDocument:
        try:
            import subprocess
            result = subprocess.run(
                ["antiword", str(path)], capture_output=True, text=True, timeout=30
            )
            if result.returncode == 0 and result.stdout.strip():
                return ParsedDocument(
                    text=result.stdout,
                    title=path.name,
                    metadata={"parser": "office", "structure_source": "antiword"},
                )
        except Exception:
            pass
        try:
            text = path.read_bytes().decode("utf-8", errors="ignore")
            text = re.sub(r"[^\x20-\x7E一-鿿　-〿＀-￯\n\r。，、；：？！（）\"''《》【】]", "", text)
            text = "\n".join(line.strip() for line in text.splitlines() if len(line.strip()) > 3)
        except Exception:
            text = ""
        return ParsedDocument(
            text=text or f"# {path.name}\n\n旧版 .doc 文件，内容已尽力提取。",
            title=path.name,
            metadata={"parser": "office", "structure_source": "binary_text"},
        )

    @staticmethod
    def _iter_block_items(doc: Any) -> Iterable[tuple[str, Any]]:
        from docx.document import Document as _Document
        from docx.table import Table
        from docx.text.paragraph import Paragraph

        if isinstance(doc, _Document):
            parent_element = doc.element.body
            parent_object = doc
        else:
            parent_element = doc._tc
            parent_object = doc
        for child in parent_element.iterchildren():
            if child.tag.endswith("}p"):
                yield "paragraph", Paragraph(child, parent_object)
            elif child.tag.endswith("}tbl"):
                yield "table", Table(child, parent_object)

    @staticmethod
    def _table_rows(table: Any) -> list[list[str]]:
        rows: list[list[str]] = []
        for row in table.rows:
            values: list[str] = []
            seen: set[int] = set()
            for cell in row.cells:
                tc_id = id(getattr(cell, "_tc", cell))
                if tc_id in seen:
                    continue
                seen.add(tc_id)
                value = re.sub(r"\s+", " ", cell.text).strip()
                if value:
                    values.append(value)
            if values:
                rows.append(values)
        return rows

    @staticmethod
    def _is_case_table(rows: list[list[str]]) -> bool:
        text = " ".join(cell for row in rows for cell in row)
        markers = ("技术问题单", "立案号", "案件背景", "诉求", "技术问题参考性回复", "中心编号")
        return sum(marker in text for marker in markers) >= 2

    @staticmethod
    def _linearize_case_table(rows: list[list[str]]) -> list[str]:
        labels = {
            "案件背景", "调查情况", "受损情况", "诉求", "技术诉求",
            "技术问题参考性回复", "前言", "问题解答", "原因分析", "结论", "建议",
            "中心编号", "立案号", "技术问题单",
        }
        parts: list[str] = []
        for row in rows:
            if len(row) == 1:
                parts.append(row[0])
                continue
            label = row[0].rstrip("：:")
            value = "；".join(row[1:]).strip()
            if label in labels or any(label.startswith(item) for item in labels):
                parts.append(f"### {label}\n\n{value}" if value else f"### {label}")
            else:
                parts.append("；".join(row))
        return parts


def register(registry, _key_fn) -> None:
    for content_type in StructuredOfficeParser.content_types:
        registry.register(f"structured:{content_type}", StructuredOfficeParser)
