"""Metadata-aware MinerU parser with page-preserving PyMuPDF fallback."""

from __future__ import annotations

from pathlib import Path

from app.parsers.base import ParsedDocument
from app.parsers.mineru_parser import MineruParser


class StructuredMineruParser(MineruParser):
    async def parse_async(self, file_path: str, content_type: str) -> ParsedDocument:
        parsed = await super().parse_async(file_path, content_type)
        return self._enrich(parsed)

    def parse(self, file_path: str, content_type: str) -> ParsedDocument:
        parsed = super().parse(file_path, content_type)
        return self._enrich(parsed)

    @staticmethod
    def _enrich(parsed: ParsedDocument) -> ParsedDocument:
        if parsed.metadata:
            return parsed
        return ParsedDocument(
            text=parsed.text,
            title=parsed.title,
            metadata={
                "parser": "mineru",
                "structure_source": "markdown",
                "page_count": 0,
            },
        )

    def _fallback_pymupdf(self, file_path: str, content_type: str) -> ParsedDocument:
        import fitz

        try:
            doc = fitz.open(file_path)
            page_count = len(doc)
            pages: list[str] = []
            for page_number, page in enumerate(doc, start=1):
                text = page.get_text().strip()
                if text:
                    pages.append(f"## 第 {page_number} 页\n\n{text}")
            doc.close()
            full = "\n\n".join(pages)
            if full:
                return ParsedDocument(
                    text=full,
                    title=Path(file_path).name,
                    metadata={
                        "parser": "pymupdf",
                        "structure_source": "page_text",
                        "page_count": page_count,
                    },
                )
            return ParsedDocument(
                text=f"# {Path(file_path).name}\n\nPDF 文件无可提取文本。",
                title=Path(file_path).name,
                metadata={
                    "parser": "pymupdf",
                    "structure_source": "page_text",
                    "page_count": page_count,
                },
            )
        except Exception as exc:
            return ParsedDocument(
                text=f"# 解析失败\n\n{Path(file_path).name} 解析错误: {exc}",
                title=Path(file_path).name,
                metadata={
                    "parser": "pymupdf",
                    "structure_source": "parse_error",
                    "page_count": 0,
                },
            )


def register(registry, _key_fn) -> None:
    for content_type in StructuredMineruParser.content_types:
        registry.register(f"structured:{content_type}", StructuredMineruParser)
