from dataclasses import dataclass
from typing import Any


@dataclass
class ChunkCandidate:
    chunk_index: int
    title_path: str
    content: str
    context_text: str
    token_count: int


class MarkdownChunker:
    name = "markdown"

    def __init__(self, chunk_size: int = 800, chunk_overlap: int = 100) -> None:
        self.chunk_size = chunk_size
        self.chunk_overlap = chunk_overlap
    @classmethod
    def from_settings(cls, settings: Any):
        return cls(chunk_size=settings.chunk_size, chunk_overlap=settings.chunk_overlap)


    def split(
        self,
        text: str,
        filename: str,
        knowledge_base_name: str,
    ) -> list[ChunkCandidate]:
        sections = self._split_sections(text)
        chunks: list[ChunkCandidate] = []
        for title_path, content in sections:
            content = content.strip()
            if not content:
                continue
            for part in self._split_content(content):
                context_text = (
                    f"知识库：{knowledge_base_name}\n"
                    f"文件：{filename}\n"
                    f"标题路径：{title_path}\n\n"
                    f"{part}"
                )
                chunks.append(
                    ChunkCandidate(
                        chunk_index=len(chunks),
                        title_path=title_path,
                        content=part,
                        context_text=context_text,
                        token_count=len(part),
                    )
                )
        if chunks:
            return chunks
        fallback = text.strip()
        return [
            ChunkCandidate(
                chunk_index=0,
                title_path="未分类",
                content=fallback,
                context_text=f"知识库：{knowledge_base_name}\n文件：{filename}\n标题路径：未分类\n\n{fallback}",
                token_count=len(fallback),
            )
        ]

    def _split_sections(self, text: str) -> list[tuple[str, str]]:
        sections: list[tuple[str, list[str]]] = []
        headings: list[str] = []
        current_lines: list[str] = []
        current_title = "未分类"

        def flush() -> None:
            if current_lines:
                sections.append((current_title, current_lines.copy()))
                current_lines.clear()

        for line in text.splitlines():
            stripped = line.strip()
            if stripped.startswith("#"):
                marker, _, title = stripped.partition(" ")
                if marker and set(marker) == {"#"} and title.strip():
                    flush()
                    level = len(marker)
                    headings[:] = headings[: level - 1]
                    headings.append(title.strip())
                    current_title = " > ".join(headings)
                    continue
            current_lines.append(line)
        flush()
        return [(title, "\n".join(lines)) for title, lines in sections]

    def _split_content(self, content: str) -> list[str]:
        blocks = [block.strip() for block in content.split("\n\n") if block.strip()]
        parts: list[str] = []
        current = ""
        for block in blocks:
            if self._looks_like_table(block):
                if current:
                    parts.append(current.strip())
                    current = ""
                parts.append(block)
                continue
            if not current:
                current = block
            elif len(current) + len(block) + 2 <= self.chunk_size:
                current = f"{current}\n\n{block}"
            else:
                parts.append(current.strip())
                overlap = current[-self.chunk_overlap :] if self.chunk_overlap > 0 else ""
                current = f"{overlap}\n{block}" if overlap else block
        if current:
            parts.append(current.strip())
        return parts or [content]

    def _looks_like_table(self, block: str) -> bool:
        lines = [line.strip() for line in block.splitlines() if line.strip()]
        return len(lines) >= 2 and all(line.startswith("|") and line.endswith("|") for line in lines[:2])


def register(registry, _key_fn) -> None:
    registry.register(MarkdownChunker.name, MarkdownChunker)
