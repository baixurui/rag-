"""V4+ parent-child chunker with bounded local semantic boundaries."""

from __future__ import annotations

from collections.abc import Awaitable, Callable
import math
import re
from typing import Any

from app.chunking.case_structure import normalize_case_document
from app.chunking.parent_child_chunker import ParentChildChunker, PcChunk, _Piece


SemanticEmbedder = Callable[[list[str]], Awaitable[list[list[float]]]]


_FINANCIAL_REPORT_FILENAME_RE = re.compile(
    r"(研报|证券|新股|中期报告|年度报告|年报|半年报|财务|股份|公司)",
    re.IGNORECASE,
)
_FINANCIAL_REPORT_TEXT_CUES = (
    "请务必阅读正文之后的免责条款",
    "证券研究报告",
    "投资评级",
    "资产负债表",
    "现金流量表",
    "利润表",
    "EPS",
    "PE",
    "资料来源",
    "数据来源",
)
_DOT_LEADER_RE = re.compile(r"(?:\.{6,}|…{3,}|·{6,})")
_PAGE_MARKER_RE = re.compile(
    r"^【?\s*第\s*\d+\s*页(?:\s*[>＞]\s*第\s*\d+\s*页)*\s*】?$"
)
_PAGE_FRACTION_RE = re.compile(r"^\d+\s*/\s*\d+$")
_REPORT_HEADER_RE = re.compile(
    r"^[\w\u4e00-\u9fff（）()·•\s]{2,40}"
    r"(?:中期|年度|半年度|季度|研究|覆盖)"
    r"[\w\u4e00-\u9fff（）()·•\s]{0,20}(?:报告|點評|点评)?$"
)
_SOURCE_ONLY_RE = re.compile(r"^(?:资料|資料|数据|數據)来源[:：].{0,50}$")
_SHORT_NOTE_RE = re.compile(r"^(?:注|註)[:：]\s*(?:E表示预测值|E\s*表示预测值|单位[:：]?.{0,20})$")
_TABLE_TITLE_ONLY_RE = re.compile(
    r"^【?[\w\u4e00-\u9fff（）()、\s]{1,24}表】?"
    r"(?:\s*(?:单位|單位)[:：][\w\u4e00-\u9fff%/（）().,，\s-]{1,24})?$"
)


class V4PlusChunker(ParentChildChunker):
    name = "v4_plus"
    strategy_version = "v4_plus"

    def __init__(
        self,
        *,
        semantic_unit_target_tokens: int = 72,
        semantic_unit_max_tokens: int = 96,
        semantic_max_units: int = 2048,
        semantic_embedding_batch_units: int = 256,
        semantic_similarity_threshold: float = 0.72,
        **kwargs: Any,
    ) -> None:
        super().__init__(**kwargs)
        self.semantic_unit_target_tokens = semantic_unit_target_tokens
        self.semantic_unit_max_tokens = semantic_unit_max_tokens
        self.semantic_max_units = semantic_max_units
        self.semantic_embedding_batch_units = semantic_embedding_batch_units
        self.semantic_similarity_threshold = semantic_similarity_threshold
        if semantic_unit_target_tokens < 1:
            raise ValueError("semantic_unit_target_tokens must be positive")
        if semantic_unit_max_tokens < semantic_unit_target_tokens:
            raise ValueError("semantic_unit_max_tokens must be >= target")
        if semantic_max_units < 1:
            raise ValueError("semantic_max_units must be positive")
        if semantic_embedding_batch_units < 1:
            raise ValueError("semantic_embedding_batch_units must be positive")
        if not -1.0 <= semantic_similarity_threshold <= 1.0:
            raise ValueError("semantic_similarity_threshold must be between -1 and 1")
        self._extra_metrics: dict[str, Any] = {}

    @classmethod
    def from_settings(cls, settings: Any) -> V4PlusChunker:
        return cls(
            tokenizer_path=settings.chunk_tokenizer_path,
            parent_min_tokens=settings.parent_chunk_min_tokens,
            parent_target_tokens=settings.parent_chunk_target_tokens,
            parent_max_tokens=settings.parent_chunk_max_tokens,
            child_min_tokens=settings.child_chunk_min_tokens,
            child_target_tokens=settings.child_chunk_target_tokens,
            child_max_tokens=settings.child_chunk_max_tokens,
            child_overlap_tokens=settings.child_chunk_overlap_tokens,
            semantic_unit_target_tokens=settings.semantic_unit_target_tokens,
            semantic_unit_max_tokens=settings.semantic_unit_max_tokens,
            semantic_max_units=settings.semantic_max_units,
            semantic_embedding_batch_units=settings.semantic_embedding_batch_units,
            semantic_similarity_threshold=settings.semantic_similarity_threshold,
        )

    def config_snapshot(self) -> dict[str, int | float | str]:
        return {
            **super().config_snapshot(),
            "strategy_version": self.strategy_version,
            "semantic_unit_target_tokens": self.semantic_unit_target_tokens,
            "semantic_unit_max_tokens": self.semantic_unit_max_tokens,
            "semantic_max_units": self.semantic_max_units,
            "semantic_embedding_batch_units": self.semantic_embedding_batch_units,
            "semantic_similarity_threshold": self.semantic_similarity_threshold,
            "semantic_soft_max_tokens": min(self.child_max_tokens, self.child_target_tokens + self.child_overlap_tokens),
        }

    def extra_metrics(self) -> dict[str, Any]:
        return dict(self._extra_metrics)

    async def split_async(
        self,
        text: str,
        filename: str,
        kb_name: str,
        *,
        semantic_embedder: SemanticEmbedder | None = None,
    ) -> list[PcChunk]:
        text, report_noise_metrics = self._clean_report_noise(text, filename)
        structure = normalize_case_document(text)
        baseline = super().split(structure.text, filename, kb_name)
        parents = [chunk for chunk in baseline if chunk.is_parent]
        children_by_parent: dict[str, list[PcChunk]] = {}
        for chunk in baseline:
            if not chunk.is_parent:
                children_by_parent.setdefault(chunk.parent_id, []).append(chunk)

        plans: list[tuple[PcChunk, list[str]]] = []
        semantic_units = 0
        for parent in parents:
            units = self._semantic_units(parent.content)
            if self._semantic_eligible(parent.content, units):
                plans.append((parent, units))
                semantic_units += len(units)

        base_metrics: dict[str, Any] = {
            "case_sections": structure.case_sections,
            "artificial_headings_removed": structure.removed_artificial_headings,
            "micro_sections_merged": self._merged_micro_sections,
            "micro_parent_pieces_merged": self._merged_micro_parent_pieces,
            "semantic_units": semantic_units,
            "semantic_boundaries": 0,
            "semantic_applied_parents": 0,
            "semantic_fallback_parents": len(parents) - len(plans),
            "semantic_embedding_batches": 0,
            "semantic_error": "",
            **report_noise_metrics,
        }
        if not plans:
            final, filter_metrics = self._filter_report_noise_candidates(
                baseline, filename, kb_name
            )
            self._extra_metrics = {**base_metrics, **filter_metrics}
            return final
        if semantic_units > self.semantic_max_units:
            final, filter_metrics = self._filter_report_noise_candidates(
                baseline, filename, kb_name
            )
            self._extra_metrics = {
                **base_metrics,
                "semantic_fallback_parents": len(parents),
                "semantic_error": (
                    f"semantic_unit_limit_exceeded:{semantic_units}>"
                    f"{self.semantic_max_units}"
                ),
                **filter_metrics,
            }
            return final
        if semantic_embedder is None:
            final, filter_metrics = self._filter_report_noise_candidates(
                baseline, filename, kb_name
            )
            self._extra_metrics = {
                **base_metrics,
                "semantic_fallback_parents": len(parents),
                "semantic_error": "semantic_embedder_unavailable",
                **filter_metrics,
            }
            return final

        flat_units = [unit for _, units in plans for unit in units]
        vectors: list[list[float]] = []
        embedding_batches = 0
        try:
            for offset in range(
                0,
                len(flat_units),
                self.semantic_embedding_batch_units,
            ):
                batch = flat_units[
                    offset : offset + self.semantic_embedding_batch_units
                ]
                embedding_batches += 1
                batch_vectors = await semantic_embedder(batch)
                if len(batch_vectors) != len(batch):
                    raise RuntimeError(
                        "semantic embedding mismatch in batch "
                        f"{embedding_batches}: {len(batch_vectors)} != {len(batch)}"
                    )
                vectors.extend(batch_vectors)
        except Exception as exc:
            final, filter_metrics = self._filter_report_noise_candidates(
                baseline, filename, kb_name
            )
            self._extra_metrics = {
                **base_metrics,
                "semantic_fallback_parents": len(parents),
                "semantic_embedding_batches": embedding_batches,
                "semantic_error": f"{type(exc).__name__}: {exc}"[:500],
                **filter_metrics,
            }
            return final

        vectors_by_parent: dict[str, list[list[float]]] = {}
        cursor = 0
        for parent, units in plans:
            vectors_by_parent[parent.parent_id] = vectors[cursor : cursor + len(units)]
            cursor += len(units)

        output: list[PcChunk] = []
        semantic_boundaries = 0
        applied_parents = 0
        fallback_parents = len(parents) - len(plans)
        units_by_parent = {parent.parent_id: units for parent, units in plans}
        for parent in parents:
            output.append(
                self._candidate(
                    len(output), parent.title_path, parent.content, kb_name, filename,
                    parent.parent_id, is_parent=True,
                )
            )
            units = units_by_parent.get(parent.parent_id)
            if units is None:
                pieces = [_Piece(child.content) for child in children_by_parent[parent.parent_id]]
            else:
                try:
                    pieces, boundaries = self._semantic_pieces(
                        units, vectors_by_parent[parent.parent_id]
                    )
                    semantic_boundaries += boundaries
                    applied_parents += 1
                except Exception:
                    pieces = [_Piece(child.content) for child in children_by_parent[parent.parent_id]]
                    fallback_parents += 1
            for piece in pieces:
                output.append(
                    self._candidate(
                        len(output), parent.title_path, piece.text, kb_name, filename,
                        parent.parent_id, is_parent=False,
                    )
                )

        final_output, filter_metrics = self._filter_report_noise_candidates(
            output, filename, kb_name
        )
        self._extra_metrics = {
            **base_metrics,
            "semantic_boundaries": semantic_boundaries,
            "semantic_applied_parents": applied_parents,
            "semantic_fallback_parents": fallback_parents,
            "semantic_embedding_batches": embedding_batches,
            **filter_metrics,
        }
        return final_output

    def _clean_report_noise(self, text: str, filename: str) -> tuple[str, dict[str, Any]]:
        metrics: dict[str, Any] = {
            "report_noise_cleaning_applied": False,
            "report_noise_lines_removed": 0,
            "report_noise_dot_leaders_collapsed": 0,
        }
        if not self._looks_like_financial_report(filename, text):
            return text, metrics

        cleaned_lines: list[str] = []
        for raw_line in text.splitlines():
            line = raw_line.strip()
            if not line:
                cleaned_lines.append(raw_line)
                continue

            line, dot_replacements = self._collapse_dot_leaders(line)
            metrics["report_noise_dot_leaders_collapsed"] += dot_replacements
            if self._is_report_noise_line(line):
                metrics["report_noise_lines_removed"] += 1
                continue
            cleaned_lines.append(line)

        cleaned = "\n".join(cleaned_lines)
        cleaned = re.sub(r"\n{3,}", "\n\n", cleaned).strip()
        metrics["report_noise_cleaning_applied"] = True
        return cleaned or text, metrics

    def _filter_report_noise_candidates(
        self,
        candidates: list[PcChunk],
        filename: str,
        kb_name: str,
    ) -> tuple[list[PcChunk], dict[str, Any]]:
        metrics: dict[str, Any] = {
            "report_noise_children_removed": 0,
            "report_noise_parents_removed": 0,
        }
        if not candidates or not self._looks_like_financial_report(
            filename, "\n".join(chunk.content for chunk in candidates[:20])
        ):
            return candidates, metrics

        kept_children: list[PcChunk] = []
        for candidate in candidates:
            if candidate.is_parent:
                continue
            if self._is_low_value_report_child(candidate.content):
                metrics["report_noise_children_removed"] += 1
                continue
            kept_children.append(candidate)

        parent_ids_with_children = {child.parent_id for child in kept_children}
        filtered: list[PcChunk] = []
        kept_child_ids = {id(child) for child in kept_children}
        for candidate in candidates:
            if candidate.is_parent:
                if candidate.parent_id in parent_ids_with_children:
                    filtered.append(candidate)
                else:
                    metrics["report_noise_parents_removed"] += 1
            elif id(candidate) in kept_child_ids:
                filtered.append(candidate)

        if not filtered or not any(not chunk.is_parent for chunk in filtered):
            metrics["report_noise_children_removed"] = 0
            metrics["report_noise_parents_removed"] = 0
            return candidates, metrics

        return self._renumber_candidates(filtered, filename, kb_name), metrics

    def _renumber_candidates(
        self,
        candidates: list[PcChunk],
        filename: str,
        kb_name: str,
    ) -> list[PcChunk]:
        return [
            self._candidate(
                index,
                candidate.title_path,
                candidate.content,
                kb_name,
                filename,
                candidate.parent_id,
                is_parent=candidate.is_parent,
            )
            for index, candidate in enumerate(candidates)
        ]

    @classmethod
    def _looks_like_financial_report(cls, filename: str, text: str) -> bool:
        if not filename.casefold().endswith(".pdf"):
            return False
        if _FINANCIAL_REPORT_FILENAME_RE.search(filename):
            return True
        if "报告" in filename and (
            _DOT_LEADER_RE.search(text[:8000]) or "目录" in text[:8000]
        ):
            return True
        cue_count = sum(1 for cue in _FINANCIAL_REPORT_TEXT_CUES if cue in text)
        return cue_count >= 2

    @staticmethod
    def _collapse_dot_leaders(line: str) -> tuple[str, int]:
        count = len(_DOT_LEADER_RE.findall(line))
        if not count:
            return line, 0
        line = _DOT_LEADER_RE.sub(" ", line)
        line = re.sub(r"\s{2,}", " ", line).strip()
        return line, count

    @classmethod
    def _is_report_noise_line(cls, line: str) -> bool:
        compact = re.sub(r"\s+", "", line)
        if not compact:
            return True
        if compact in {"否", "是", "无", "無", "不适用", "不適用"}:
            return True
        if _PAGE_MARKER_RE.fullmatch(line) or _PAGE_FRACTION_RE.fullmatch(line):
            return True
        if re.fullmatch(r"https?://\S+/?", line, re.IGNORECASE):
            return True
        if "请务必阅读" in line and "免责" in line:
            return True
        if _SOURCE_ONLY_RE.fullmatch(line):
            return True
        if _SHORT_NOTE_RE.fullmatch(line):
            return True
        if line in {"新股覆盖研究/", "内容目录", "图表目录", "目录", "目錄", "目", "录", "錄"}:
            return True
        if _REPORT_HEADER_RE.fullmatch(line) and any(
            marker in line for marker in ("中期", "年度", "研究", "覆盖")
        ):
            return True
        return False

    def _is_low_value_report_child(self, text: str) -> bool:
        normalized = re.sub(r"\s+", " ", text).strip()
        compact = re.sub(r"\s+", "", text)
        if not normalized:
            return True
        if self._is_table(text):
            return False
        meaningful = [char for char in compact if char.isalnum()]
        if len(meaningful) < 8:
            return True
        if _SOURCE_ONLY_RE.fullmatch(normalized):
            return True
        if _SHORT_NOTE_RE.fullmatch(normalized):
            return True
        if _TABLE_TITLE_ONLY_RE.fullmatch(normalized):
            return True
        if "资料来源" in normalized and len(meaningful) < 30:
            return True
        if "数据来源" in normalized and len(meaningful) < 30:
            return True
        if "E表示预测值" in normalized and len(meaningful) < 30:
            return True
        if _PAGE_MARKER_RE.search(normalized) and _REPORT_HEADER_RE.search(normalized):
            return True
        if _DOT_LEADER_RE.search(normalized):
            return True
        return False

    def _semantic_units(self, text: str) -> list[str]:
        atomic: list[_Piece] = []
        for sentence in self._split_sentences(text):
            if self.tokenizer.count(sentence) <= self.semantic_unit_max_tokens:
                atomic.append(_Piece(sentence))
            else:
                atomic.extend(
                    _Piece(part)
                    for part in self.tokenizer.split(sentence, self.semantic_unit_max_tokens)
                )
        packed = self._pack_pieces(
            atomic,
            min_tokens=1,
            target_tokens=self.semantic_unit_target_tokens,
            max_tokens=self.semantic_unit_max_tokens,
            separator=" ",
        )
        return [piece.text for piece in packed]

    def _semantic_eligible(self, text: str, units: list[str]) -> bool:
        return (
            len(units) >= 2
            and self.tokenizer.count(text) >= self.child_target_tokens
            and not self._is_table(text)
        )

    def _semantic_pieces(
        self,
        units: list[str],
        vectors: list[list[float]],
    ) -> tuple[list[_Piece], int]:
        if len(units) != len(vectors) or len(units) < 2:
            raise ValueError("invalid semantic plan")
        pieces: list[_Piece] = []
        current = units[0]
        boundaries = 0
        soft_max_tokens = min(
            self.child_max_tokens, self.child_target_tokens + self.child_overlap_tokens
        )
        for index, unit in enumerate(units[1:], start=1):
            candidate = f"{current} {unit}"
            current_tokens = self.tokenizer.count(current)
            candidate_tokens = self.tokenizer.count(candidate)
            similarity = self._cosine(vectors[index - 1], vectors[index])
            should_split = candidate_tokens > self.child_max_tokens or (
                current_tokens >= self.child_min_tokens
                and (
                    similarity < self.semantic_similarity_threshold
                    or candidate_tokens > soft_max_tokens
                )
            )
            if should_split:
                pieces.append(_Piece(current))
                current = unit
                boundaries += 1
            else:
                current = candidate
        pieces.append(_Piece(current))

        if len(pieces) >= 2 and self.tokenizer.count(pieces[-1].text) < self.child_min_tokens:
            merged = f"{pieces[-2].text} {pieces[-1].text}"
            if self.tokenizer.count(merged) <= self.child_max_tokens:
                pieces[-2:] = [_Piece(merged)]
                boundaries = max(0, boundaries - 1)

        pieces, merged_micro_pieces = self._merge_extremely_short_pieces(
            pieces,
            min_tokens=self.child_min_tokens,
            max_tokens=self.child_max_tokens,
            separator=" ",
        )
        boundaries = max(0, boundaries - merged_micro_pieces)

        pieces = self._add_sentence_overlap(
            pieces, self.child_overlap_tokens, self.child_max_tokens
        )
        if any(self.tokenizer.count(piece.text) > self.child_max_tokens for piece in pieces):
            raise RuntimeError("semantic child exceeds hard token limit")
        return pieces, boundaries

    @staticmethod
    def _cosine(left: list[float], right: list[float]) -> float:
        if not left or len(left) != len(right):
            raise ValueError("invalid semantic embedding vector")
        dot = sum(a * b for a, b in zip(left, right, strict=True))
        left_norm = math.sqrt(sum(value * value for value in left))
        right_norm = math.sqrt(sum(value * value for value in right))
        if left_norm == 0 or right_norm == 0:
            return 1.0
        return dot / (left_norm * right_norm)


def register(registry, _key_fn) -> None:
    registry.register(V4PlusChunker.name, V4PlusChunker)
