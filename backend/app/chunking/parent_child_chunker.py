"""Token-aware parent-child chunking for precise retrieval and broad context."""

from __future__ import annotations

from dataclasses import dataclass
import re
from typing import Any

from app.chunking.tokenizer import BgeTokenCodec, TokenCodec


@dataclass
class PcChunk:
    chunk_index: int
    title_path: str
    content: str
    context_text: str
    token_count: int
    parent_id: str = ""
    is_parent: bool = False


@dataclass(frozen=True)
class _Piece:
    text: str
    is_table: bool = False


class ParentChildChunker:
    name = "parent_child"
    strategy_version = "v4_plus"

    def __init__(
        self,
        *,
        tokenizer: TokenCodec | None = None,
        tokenizer_path: str = "/root/autodl-tmp/models/bge-m3/tokenizer.json",
        parent_min_tokens: int = 400,
        parent_target_tokens: int = 1000,
        parent_max_tokens: int = 1400,
        child_min_tokens: int = 120,
        child_target_tokens: int = 260,
        child_max_tokens: int = 380,
        child_overlap_tokens: int = 40,
    ) -> None:
        self.tokenizer = tokenizer or BgeTokenCodec(tokenizer_path)
        self.parent_min_tokens = parent_min_tokens
        self.parent_target_tokens = parent_target_tokens
        self.parent_max_tokens = parent_max_tokens
        self.child_min_tokens = child_min_tokens
        self.child_target_tokens = child_target_tokens
        self.child_max_tokens = child_max_tokens
        self.child_overlap_tokens = child_overlap_tokens
        self._merged_micro_sections = 0
        self._merged_micro_parent_pieces = 0
        self._validate_configuration()

    @classmethod
    def from_settings(cls, settings: Any) -> ParentChildChunker:
        return cls(
            tokenizer_path=settings.chunk_tokenizer_path,
            parent_min_tokens=settings.parent_chunk_min_tokens,
            parent_target_tokens=settings.parent_chunk_target_tokens,
            parent_max_tokens=settings.parent_chunk_max_tokens,
            child_min_tokens=settings.child_chunk_min_tokens,
            child_target_tokens=settings.child_chunk_target_tokens,
            child_max_tokens=settings.child_chunk_max_tokens,
            child_overlap_tokens=settings.child_chunk_overlap_tokens,
        )

    def config_snapshot(self) -> dict[str, int | str]:
        return {
            "strategy_version": self.strategy_version,
            "tokenizer_path": str(getattr(self.tokenizer, "path", "injected")),
            "parent_min_tokens": self.parent_min_tokens,
            "parent_target_tokens": self.parent_target_tokens,
            "parent_max_tokens": self.parent_max_tokens,
            "child_min_tokens": self.child_min_tokens,
            "child_target_tokens": self.child_target_tokens,
            "child_max_tokens": self.child_max_tokens,
            "child_overlap_tokens": self.child_overlap_tokens,
        }

    def split(self, text: str, filename: str, kb_name: str) -> list[PcChunk]:
        self._merged_micro_sections = 0
        self._merged_micro_parent_pieces = 0
        sections = self._merge_micro_sections(self._split_sections(text))
        chunks: list[PcChunk] = []
        parent_candidates: list[tuple[str, str, str]] = []

        for section_index, (title_path, content) in enumerate(sections):
            content = content.strip()
            if not content:
                continue

            parent_pieces = self._split_content(
                content,
                min_tokens=self.parent_min_tokens,
                target_tokens=self.parent_target_tokens,
                max_tokens=self.parent_max_tokens,
                overlap_tokens=0,
            )
            for parent_index, parent_piece in enumerate(parent_pieces):
                parent_id = f"section-{section_index}-parent-{parent_index}"
                parent_candidates.append(
                    (
                        title_path,
                        parent_piece.text,
                        parent_id,
                    )
                )

        for title_path, parent_content, parent_id in self._merge_micro_parent_pieces(
            parent_candidates
        ):
            chunks.append(
                self._candidate(
                    len(chunks),
                    title_path,
                    parent_content,
                    kb_name,
                    filename,
                    parent_id,
                    is_parent=True,
                )
            )

            child_pieces = self._split_content(
                parent_content,
                min_tokens=self.child_min_tokens,
                target_tokens=self.child_target_tokens,
                max_tokens=self.child_max_tokens,
                overlap_tokens=self.child_overlap_tokens,
            )
            for child_piece in child_pieces:
                chunks.append(
                    self._candidate(
                        len(chunks),
                        title_path,
                        child_piece.text,
                        kb_name,
                        filename,
                        parent_id,
                        is_parent=False,
                    )
                )

        if chunks:
            return chunks

        fallback = text.strip()
        parent_id = "section-0-parent-0"
        return [
            self._candidate(
                0, "未分类", fallback, kb_name, filename, parent_id, is_parent=True
            ),
            self._candidate(
                1, "未分类", fallback, kb_name, filename, parent_id, is_parent=False
            ),
        ]

    def _merge_micro_sections(
        self,
        sections: list[tuple[str, str]],
    ) -> list[tuple[str, str]]:
        if len(sections) < 2:
            return sections

        threshold = max(1, self.parent_min_tokens // 5)
        merged = [(title, content.strip()) for title, content in sections]
        section_index = 0

        while section_index < len(merged):
            title_path, content = merged[section_index]
            if not content or self.tokenizer.count(content) >= threshold:
                section_index += 1
                continue

            absorbed = f"【{title_path}】\n{content}"
            if section_index > 0:
                previous_title, previous_content = merged[section_index - 1]
                candidate = f"{previous_content}\n\n{absorbed}".strip()
                if self.tokenizer.count(candidate) <= self.parent_max_tokens:
                    merged[section_index - 1] = (previous_title, candidate)
                    merged.pop(section_index)
                    self._merged_micro_sections += 1
                    continue

            if section_index + 1 < len(merged):
                next_title, next_content = merged[section_index + 1]
                candidate = f"{absorbed}\n\n{next_content}".strip()
                if self.tokenizer.count(candidate) <= self.parent_max_tokens:
                    merged[section_index + 1] = (next_title, candidate)
                    merged.pop(section_index)
                    self._merged_micro_sections += 1
                    continue

            section_index += 1

        return merged

    def _merge_micro_parent_pieces(
        self,
        parents: list[tuple[str, str, str]],
    ) -> list[tuple[str, str, str]]:
        if len(parents) < 2:
            return parents

        threshold = max(1, self.parent_min_tokens // 5)
        merged = [
            (title, content.strip(), parent_id)
            for title, content, parent_id in parents
        ]
        parent_index = 0

        while parent_index < len(merged):
            title_path, content, _parent_id = merged[parent_index]
            if not content or self.tokenizer.count(content) >= threshold:
                parent_index += 1
                continue

            if parent_index > 0:
                previous_title, previous_content, previous_id = merged[parent_index - 1]
                absorbed = (
                    content
                    if title_path == previous_title
                    else f"【{title_path}】\n{content}"
                )
                candidate = f"{previous_content}\n\n{absorbed}".strip()
                if self.tokenizer.count(candidate) <= self.parent_max_tokens:
                    merged[parent_index - 1] = (
                        previous_title,
                        candidate,
                        previous_id,
                    )
                    merged.pop(parent_index)
                    self._merged_micro_parent_pieces += 1
                    continue

            if parent_index + 1 < len(merged):
                next_title, next_content, next_id = merged[parent_index + 1]
                absorbed = (
                    content
                    if title_path == next_title
                    else f"【{title_path}】\n{content}"
                )
                candidate = f"{absorbed}\n\n{next_content}".strip()
                if self.tokenizer.count(candidate) <= self.parent_max_tokens:
                    merged[parent_index + 1] = (next_title, candidate, next_id)
                    merged.pop(parent_index)
                    self._merged_micro_parent_pieces += 1
                    continue

            parent_index += 1

        return merged

    def _candidate(
        self,
        chunk_index: int,
        title_path: str,
        content: str,
        kb_name: str,
        filename: str,
        parent_id: str,
        *,
        is_parent: bool,
    ) -> PcChunk:
        return PcChunk(
            chunk_index=chunk_index,
            title_path=title_path,
            content=content,
            context_text=self._prefix(kb_name, filename, title_path, content),
            token_count=self.tokenizer.count(content),
            parent_id=parent_id,
            is_parent=is_parent,
        )

    def _split_content(
        self,
        content: str,
        *,
        min_tokens: int,
        target_tokens: int,
        max_tokens: int,
        overlap_tokens: int,
    ) -> list[_Piece]:
        blocks = [block.strip() for block in re.split(r"\n\s*\n", content) if block.strip()]
        expanded: list[_Piece] = []
        for block in blocks:
            if self._is_table(block):
                expanded.extend(self._split_table(block, target_tokens, max_tokens))
            else:
                expanded.extend(self._split_oversized_text(block, target_tokens, max_tokens))

        pieces = self._pack_pieces(
            expanded,
            min_tokens=min_tokens,
            target_tokens=target_tokens,
            max_tokens=max_tokens,
        )
        pieces, _merged = self._merge_extremely_short_pieces(
            pieces,
            min_tokens=min_tokens,
            max_tokens=max_tokens,
        )
        return self._add_sentence_overlap(pieces, overlap_tokens, max_tokens)

    def _merge_extremely_short_pieces(
        self,
        pieces: list[_Piece],
        *,
        min_tokens: int,
        max_tokens: int,
        separator: str = "\n\n",
    ) -> tuple[list[_Piece], int]:
        if len(pieces) < 2:
            return pieces, 0

        threshold = max(1, min_tokens // 5)
        merged = list(pieces)
        piece_index = 0
        merged_count = 0

        while piece_index < len(merged):
            piece = merged[piece_index]
            if (
                piece.is_table
                or self.tokenizer.count(piece.text) >= threshold
            ):
                piece_index += 1
                continue

            if piece_index > 0:
                previous = merged[piece_index - 1]
                if not previous.is_table:
                    candidate = f"{previous.text}{separator}{piece.text}"
                    if self.tokenizer.count(candidate) <= max_tokens:
                        merged[piece_index - 1] = _Piece(candidate)
                        merged.pop(piece_index)
                        merged_count += 1
                        continue

            if piece_index + 1 < len(merged):
                following = merged[piece_index + 1]
                if not following.is_table:
                    candidate = f"{piece.text}{separator}{following.text}"
                    if self.tokenizer.count(candidate) <= max_tokens:
                        merged[piece_index + 1] = _Piece(candidate)
                        merged.pop(piece_index)
                        merged_count += 1
                        continue

            piece_index += 1

        return merged, merged_count

    def _split_oversized_text(
        self,
        text: str,
        target_tokens: int,
        max_tokens: int,
    ) -> list[_Piece]:
        if self.tokenizer.count(text) <= max_tokens:
            return [_Piece(text)]

        atomic: list[_Piece] = []
        for sentence in self._split_sentences(text):
            if self.tokenizer.count(sentence) <= max_tokens:
                atomic.append(_Piece(sentence))
            else:
                atomic.extend(_Piece(part) for part in self.tokenizer.split(sentence, max_tokens))
        return self._pack_pieces(
            atomic,
            min_tokens=1,
            target_tokens=target_tokens,
            max_tokens=max_tokens,
            separator=" ",
        )

    def _split_table(
        self,
        table: str,
        target_tokens: int,
        max_tokens: int,
    ) -> list[_Piece]:
        lines = [line.strip() for line in table.splitlines() if line.strip()]
        if len(lines) < 3:
            return [
                _Piece(part, is_table=True)
                for part in self.tokenizer.split(table, max_tokens)
            ]

        separator_offset = (
            1
            if len(lines) >= 2 and self._is_markdown_table_separator(lines[1])
            else 0
        )
        header_lines = [lines[0]]
        data_lines = lines[2:] if separator_offset else lines[1:]
        header = "\n".join(header_lines)
        if self.tokenizer.count(header) >= max_tokens:
            return [
                _Piece(part, is_table=True)
                for part in self.tokenizer.split(table, max_tokens)
            ]

        pieces: list[_Piece] = []
        current_rows: list[str] = []
        for row in data_lines:
            candidate = "\n".join([header, *current_rows, row])
            candidate_tokens = self.tokenizer.count(candidate)
            if candidate_tokens <= target_tokens or (
                not current_rows and candidate_tokens <= max_tokens
            ):
                current_rows.append(row)
                continue

            if current_rows:
                pieces.append(_Piece("\n".join([header, *current_rows]), is_table=True))
                current_rows = []

            candidate = f"{header}\n{row}"
            if self.tokenizer.count(candidate) <= max_tokens:
                current_rows.append(row)
                continue

            row_budget = max_tokens - self.tokenizer.count(header) - 2
            if row_budget < 1:
                pieces.extend(
                    _Piece(part, is_table=True)
                    for part in self.tokenizer.split(candidate, max_tokens)
                )
            else:
                for row_part in self.tokenizer.split(row, row_budget):
                    table_part = f"{header}\n{row_part}"
                    if self.tokenizer.count(table_part) <= max_tokens:
                        pieces.append(_Piece(table_part, is_table=True))
                    else:
                        pieces.extend(
                            _Piece(part, is_table=True)
                            for part in self.tokenizer.split(table_part, max_tokens)
                        )

        if current_rows:
            pieces.append(_Piece("\n".join([header, *current_rows]), is_table=True))
        return pieces or [_Piece(header, is_table=True)]

    def _pack_pieces(
        self,
        pieces: list[_Piece],
        *,
        min_tokens: int,
        target_tokens: int,
        max_tokens: int,
        separator: str = "\n\n",
    ) -> list[_Piece]:
        packed: list[_Piece] = []
        current = ""

        def flush() -> None:
            nonlocal current
            if current.strip():
                packed.append(_Piece(current.strip()))
            current = ""

        for piece in pieces:
            if piece.is_table:
                flush()
                packed.append(piece)
                continue
            if not current:
                current = piece.text
                continue

            candidate = f"{current}{separator}{piece.text}"
            candidate_tokens = self.tokenizer.count(candidate)
            if candidate_tokens <= target_tokens or (
                self.tokenizer.count(current) < min_tokens
                and candidate_tokens <= max_tokens
            ):
                current = candidate
            else:
                flush()
                current = piece.text
        flush()

        if len(packed) >= 2 and not packed[-1].is_table and not packed[-2].is_table:
            tail = packed[-1]
            if self.tokenizer.count(tail.text) < min_tokens:
                merged = f"{packed[-2].text}{separator}{tail.text}"
                if self.tokenizer.count(merged) <= max_tokens:
                    packed[-2:] = [_Piece(merged)]

        for piece in packed:
            token_count = self.tokenizer.count(piece.text)
            if token_count > max_tokens:
                raise RuntimeError(
                    f"Chunk exceeds hard token limit: {token_count} > {max_tokens}"
                )
        return packed

    def _add_sentence_overlap(
        self,
        pieces: list[_Piece],
        overlap_tokens: int,
        max_tokens: int,
    ) -> list[_Piece]:
        if overlap_tokens <= 0 or len(pieces) < 2:
            return pieces

        overlapped = [pieces[0]]
        for previous, current in zip(pieces, pieces[1:]):
            if previous.is_table or current.is_table:
                overlapped.append(current)
                continue

            budget = min(
                overlap_tokens,
                max_tokens - self.tokenizer.count(current.text),
            )
            overlap = self._sentence_tail(previous.text, budget)
            if not overlap:
                overlapped.append(current)
                continue

            candidate = f"{overlap}\n{current.text}"
            if self.tokenizer.count(candidate) <= max_tokens:
                overlapped.append(_Piece(candidate))
            else:
                overlapped.append(current)
        return overlapped

    def _sentence_tail(self, text: str, token_budget: int) -> str:
        if token_budget <= 0:
            return ""
        selected: list[str] = []
        for sentence in reversed(self._split_sentences(text)):
            candidate = " ".join([sentence, *selected])
            if self.tokenizer.count(candidate) > token_budget:
                break
            selected.insert(0, sentence)
            if len(selected) >= 2:
                break
        return " ".join(selected)

    @staticmethod
    def _prefix(kb_name: str, filename: str, title: str, content: str) -> str:
        return f"知识库：{kb_name}\n文件：{filename}\n标题路径：{title}\n\n{content}"

    @staticmethod
    def _split_sections(text: str) -> list[tuple[str, str]]:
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
                if set(marker) == {"#"} and title.strip():
                    flush()
                    level = len(marker)
                    headings[:] = headings[: level - 1]
                    headings.append(title.strip())
                    current_title = " > ".join(headings)
                    continue
            current_lines.append(line)
        flush()
        return [(title, "\n".join(lines)) for title, lines in sections]

    @staticmethod
    def _split_sentences(text: str) -> list[str]:
        pattern = re.compile(
            r""".+?(?:[。！？；!?]+["'”’」』】）》）]*|(?<!\d)\.(?=\s|$)|$)""",
            re.DOTALL,
        )
        sentences = [match.group(0).strip() for match in pattern.finditer(text)]
        return [sentence for sentence in sentences if sentence]

    @staticmethod
    def _is_table(block: str) -> bool:
        lines = [line.strip() for line in block.splitlines() if line.strip()]
        return len(lines) >= 2 and all(
            line.startswith("|") and line.endswith("|") for line in lines[:2]
        )

    @staticmethod
    def _is_markdown_table_separator(line: str) -> bool:
        cells = [cell.strip() for cell in line.strip().strip("|").split("|")]
        return bool(cells) and all(
            re.fullmatch(r":?-{3,}:?", cell or "") is not None
            for cell in cells
        )

    def _validate_configuration(self) -> None:
        if not (
            1
            <= self.parent_min_tokens
            <= self.parent_target_tokens
            <= self.parent_max_tokens
        ):
            raise ValueError("Parent token limits must satisfy 1 <= min <= target <= max")
        if not (
            1
            <= self.child_min_tokens
            <= self.child_target_tokens
            <= self.child_max_tokens
        ):
            raise ValueError("Child token limits must satisfy 1 <= min <= target <= max")
        if not 0 <= self.child_overlap_tokens < self.child_max_tokens:
            raise ValueError("Child overlap must satisfy 0 <= overlap < child max")
