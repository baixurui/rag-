from __future__ import annotations

from pathlib import Path

from app.parsers.base import ParsedDocument


class SpreadsheetParser:
    content_types = frozenset({
        "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        "application/vnd.ms-excel",
    })

    def parse(self, file_path: str, content_type: str) -> ParsedDocument:
        import openpyxl
        path = Path(file_path)
        wb = openpyxl.load_workbook(path, read_only=True, data_only=True)
        parts = []
        for name in wb.sheetnames:
            ws = wb[name]
            text = self._sheet_text(ws)
            if text.strip():
                parts.append(f"## {name}\n\n{text}")
        wb.close()
        content = "\n\n".join(parts) if parts else f"# {path.name}\n\n无数据"
        return ParsedDocument(text=content, title=path.name)

    @staticmethod
    def _sheet_text(ws) -> str:
        lines = []
        for row in ws.iter_rows(values_only=True):
            cells = [str(c) if c is not None else "" for c in row]
            if any(c.strip() for c in cells):
                lines.append("\t".join(cells))
        return "\n".join(lines)


def register(registry, _key_fn) -> None:
    for ct in SpreadsheetParser.content_types:
        registry.register(ct, SpreadsheetParser)
