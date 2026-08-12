from __future__ import annotations

from pathlib import Path

from app.parsers.base import ParsedDocument


class OfficeParser:
    content_types = frozenset({
        "text/plain",
        "text/markdown",
        "text/csv",
        "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
        "application/msword",
    })

    def parse(self, file_path: str, content_type: str) -> ParsedDocument:
        path = Path(file_path)
        suffix = path.suffix.lower()

        if suffix == ".docx":
            return self._parse_docx(path)
        if suffix == ".doc":
            return self._parse_doc(path)
        # plain text, markdown, csv
        try:
            text = path.read_text(encoding="utf-8")
        except UnicodeDecodeError:
            text = path.read_bytes().decode("utf-8", errors="ignore")
        return ParsedDocument(text=text or f"# {path.name}\n\n文档内容已保存。", title=path.name)

    def _parse_docx(self, path: Path) -> ParsedDocument:
        try:
            from docx import Document as DocxDocument
            doc = DocxDocument(str(path))

            # Extract paragraphs
            parts: list[str] = []
            for para in doc.paragraphs:
                text = para.text.strip()
                if not text:
                    continue
                # Detect heading style
                style = para.style.name if para.style else ""
                if style.startswith("Heading"):
                    level = style.replace("Heading ", "")
                    try:
                        level_num = int(level)
                        parts.append(f"{'#' * level_num} {text}")
                    except ValueError:
                        parts.append(f"# {text}")
                else:
                    parts.append(text)

            # Extract tables
            for table in doc.tables:
                rows: list[str] = []
                for row in table.rows:
                    cells = [cell.text.strip() for cell in row.cells]
                    rows.append("| " + " | ".join(cells) + " |")

                if rows:
                    # Markdown table header separator
                    header = rows[0]
                    cols = header.count("|") - 1
                    sep = "| " + " | ".join(["---"] * cols) + " |"
                    rows.insert(1, sep)
                    parts.append("\n\n" + "\n".join(rows))

            text = "\n\n".join(parts)
            return ParsedDocument(text=text or f"# {path.name}\n\n无有效文本内容。", title=path.name)

        except Exception as e:
            # Fallback: raw text
            try:
                text = path.read_text(encoding="utf-8")
            except UnicodeDecodeError:
                text = path.read_bytes().decode("utf-8", errors="ignore")
            return ParsedDocument(text=text or f"# {path.name}\n\n文档内容已保存。", title=path.name)

    def _parse_doc(self, path: Path) -> ParsedDocument:
        # Old .doc format — try antiword or basic extraction
        try:
            import subprocess
            result = subprocess.run(
                ["antiword", str(path)], capture_output=True, text=True, timeout=30
            )
            if result.returncode == 0 and result.stdout.strip():
                return ParsedDocument(text=result.stdout, title=path.name)
        except Exception:
            pass

        # Fallback
        try:
            text = path.read_bytes().decode("utf-8", errors="ignore")
            # Strip binary noise
            import re
            text = re.sub(r"[^\x20-\x7E一-鿿　-〿＀-￯\n\r。，、；：？！（）""''《》【】]", "", text)
            lines = [l.strip() for l in text.splitlines() if len(l.strip()) > 3]
            text = "\n".join(lines)
        except Exception:
            text = ""

        return ParsedDocument(text=text or f"# {path.name}\n\n旧版 .doc 文件，内容已尽力提取。", title=path.name)


def register(registry, _key_fn) -> None:
    for ct in OfficeParser.content_types:
        registry.register(ct, OfficeParser)
