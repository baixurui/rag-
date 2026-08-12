"""Evaluate active V4+ parent-child chunks and export low-quality chunk IDs."""

from __future__ import annotations

import argparse
import asyncio
from collections import Counter, defaultdict
from dataclasses import dataclass
from datetime import datetime, timezone
import json
import math
from pathlib import Path
import re
import statistics
import sys
from typing import Any, Protocol

from sqlalchemy import select

BACKEND_ROOT = Path(__file__).resolve().parents[1]
PROJECT_ROOT = BACKEND_ROOT.parent
if str(BACKEND_ROOT) not in sys.path:
    sys.path.insert(0, str(BACKEND_ROOT))

from app.chunking.tokenizer import BgeTokenCodec
from app.core.config import get_settings
from app.db.session import session_scope
from app.models.document import Document, DocumentChunk, DocumentStatus
from app.models.document_job import DocumentJob, DocumentJobStatus


DEFAULT_OUTPUT_DIR = PROJECT_ROOT / "评估结果" / "v4_plus_chunk评估"
DIMENSION_LABELS = {
    "token_size": "Token 长度适配",
    "boundary": "边界完整性",
    "cleanliness": "文本清洁度",
    "density": "信息密度",
    "metadata_context": "上下文与元数据",
    "hierarchy": "父子结构完整性",
    "retrieval_readiness": "检索就绪度",
    "overlap_redundancy": "重叠与冗余",
}
DEFAULT_WEIGHTS = {
    "token_size": 0.20,
    "boundary": 0.12,
    "cleanliness": 0.13,
    "density": 0.12,
    "metadata_context": 0.10,
    "hierarchy": 0.18,
    "retrieval_readiness": 0.10,
    "overlap_redundancy": 0.05,
}
CRITICAL_DIMENSIONS = {
    "token_size",
    "cleanliness",
    "density",
    "hierarchy",
    "retrieval_readiness",
    "overlap_redundancy",
}


class EvaluationTokenizer(Protocol):
    def count(self, text: str) -> int: ...
    def ids(self, text: str) -> list[int]: ...


class BgeEvaluationTokenizer:
    def __init__(self, path: str) -> None:
        self.codec = BgeTokenCodec(path)

    def count(self, text: str) -> int:
        return self.codec.count(text)

    def ids(self, text: str) -> list[int]:
        return list(self.codec._encode(text).ids)


@dataclass(frozen=True)
class V4ChunkRecord:
    id: str
    document_id: str
    kb_id: str
    owner_id: str
    filename: str
    chunk_index: int
    title_path: str
    content: str
    context_text: str
    token_count: int
    vector_id: str
    embedding: list[Any]
    parent_id: str
    is_parent: bool
    index_version: int
    job_metrics: dict[str, Any]

    @property
    def kind(self) -> str:
        return "parent" if self.is_parent else "child"


@dataclass(frozen=True)
class EvaluationOptions:
    bad_threshold: float = 70.0
    critical_threshold: float = 40.0
    warning_threshold: float = 70.0
    expected_embedding_dimension: int = 1024
    preview_chars: int = 180


@dataclass
class EvaluationContext:
    by_document: dict[str, list[V4ChunkRecord]]
    parents: dict[str, V4ChunkRecord]
    children_by_parent: dict[str, list[V4ChunkRecord]]
    document_sequence_valid: dict[str, bool]
    document_metric_issues: dict[str, list[dict[str, str]]]
    token_ids: dict[str, list[int]]
    sibling_similarity: dict[str, float]
    sibling_duplicate: dict[str, str | None]
    prefix_overlap_tokens: dict[str, int]


def normalize_text(text: str) -> str:
    text = text.replace("　", " ")
    text = re.sub(r"[ \t\r\f\v]+", " ", text)
    text = re.sub(r"\n{3,}", "\n\n", text)
    return text.strip()


def compact_text(text: str) -> str:
    return re.sub(r"\s+", "", normalize_text(text)).lower()


def issue(code: str, message: str, severity: str = "warning") -> dict[str, str]:
    return {"code": code, "message": message, "severity": severity}


def dimension(score: float, metrics: dict[str, Any], issues: list[dict[str, str]]) -> dict[str, Any]:
    score = round(max(0.0, min(100.0, score)), 2)
    status = "pass" if score >= 80 else "warning" if score >= 60 else "fail"
    return {"score": score, "status": status, "metrics": metrics, "issues": issues}


def _config(record: V4ChunkRecord) -> dict[str, Any]:
    config = record.job_metrics.get("config", {})
    return config if isinstance(config, dict) else {}


def _limits(record: V4ChunkRecord) -> tuple[int, int, int, int]:
    config = _config(record)
    prefix = "parent" if record.is_parent else "child"
    defaults = (400, 1000, 1400) if record.is_parent else (120, 260, 380)
    minimum = int(config.get(f"{prefix}_min_tokens", defaults[0]))
    target = int(config.get(f"{prefix}_target_tokens", defaults[1]))
    maximum = int(config.get(f"{prefix}_max_tokens", defaults[2]))
    extreme_minimum = max(1, minimum // 5)
    return extreme_minimum, minimum, target, maximum


def score_token_size(record: V4ChunkRecord, tokenizer: EvaluationTokenizer) -> dict[str, Any]:
    actual = tokenizer.count(record.content)
    stored = int(record.token_count)
    extreme_minimum, minimum, target, maximum = _limits(record)
    issues: list[dict[str, str]] = []

    if actual == 0:
        score = 0.0
        issues.append(issue("empty_chunk", "chunk 内容为空", "critical"))
    elif actual > maximum:
        score = 0.0
        issues.append(issue("token_limit_exceeded", f"实际 {actual} tokens，超过硬上限 {maximum}", "critical"))
    elif actual < extreme_minimum:
        score = 40.0 * actual / extreme_minimum
        issues.append(issue("extremely_short", f"实际 {actual} tokens，显著低于建议下限 {minimum}", "critical"))
    elif actual < minimum:
        score = 40.0 + 40.0 * (actual - extreme_minimum) / max(minimum - extreme_minimum, 1)
        issues.append(issue("below_min_tokens", f"实际 {actual} tokens，低于建议下限 {minimum}"))
    elif actual <= target:
        score = 80.0 + 20.0 * (actual - minimum) / max(target - minimum, 1)
    else:
        score = 100.0 - 20.0 * (actual - target) / max(maximum - target, 1)

    if stored != actual:
        score -= 60
        issues.append(issue("token_count_mismatch", f"数据库 token_count={stored}，BGE 复算={actual}", "critical"))

    return dimension(
        score,
        {
            "kind": record.kind,
            "stored_tokens": stored,
            "recomputed_tokens": actual,
            "extreme_min": extreme_minimum,
            "min_tokens": minimum,
            "target_tokens": target,
            "max_tokens": maximum,
        },
        issues,
    )


def _is_table(text: str) -> bool:
    lines = [line.strip() for line in text.splitlines() if line.strip()]
    return len(lines) >= 2 and all(line.startswith("|") and line.endswith("|") for line in lines[:2])


def _bracket_errors(text: str) -> list[str]:
    errors: list[str] = []
    for opening, closing in [("(", ")"), ("[", "]"), ("{", "}"), ("（", "）"), ("【", "】"), ("《", "》"), ("“", "”"), ("‘", "’")]:
        if text.count(opening) != text.count(closing):
            errors.append(f"{opening}{closing}")
    if text.count('"') % 2:
        errors.append('\"\"')
    return errors


def score_boundary(record: V4ChunkRecord) -> dict[str, Any]:
    text = normalize_text(record.content)
    if not text:
        return dimension(0, {"is_table": False}, [issue("empty_chunk", "chunk 内容为空", "critical")])

    score = 100.0
    issues: list[dict[str, str]] = []
    is_table = _is_table(text)
    if re.match(r"^[，。；;：:、,.!?！？)\]】》”’]", text):
        score -= 25
        issues.append(issue("abrupt_start", "chunk 以标点或闭合符号开头"))
    elif re.match(r"^(以及|并且|而且|但是|此外|因此|所以|同时|其中|该|此)(?:[，,]|\s)", text):
        score -= 8
        issues.append(issue("context_dependent_start", "chunk 以强承接词开头，可能依赖上一块"))

    mid_list = re.match(r"^(\d+)[.)、．]\s*", text)
    if mid_list and int(mid_list.group(1)) > 1:
        score -= 10
        issues.append(issue("starts_mid_list", f"chunk 从列表第 {mid_list.group(1)} 项开始"))

    terminal_chars = "。！？!?；;）)]】》”’…"
    if not is_table and len(text) >= 60 and text[-1] not in terminal_chars:
        score -= 20
        issues.append(issue("abrupt_end", "chunk 未以完整句界或闭合符号结束"))
    if re.search(r"(以及|并且|而且|和|及|或|与|并|且|的|为|由|在|对|从|向|，|,|、)$", text):
        score -= 20
        issues.append(issue("dangling_end", "chunk 以连接词或未完成短语结束"))

    bracket_errors = _bracket_errors(text)
    if bracket_errors:
        score -= min(30, len(bracket_errors) * 10)
        issues.append(issue("unbalanced_brackets", f"括号或引号不平衡：{', '.join(bracket_errors)}"))

    strong_boundaries = len(re.findall(r"[。！？!?；;\n]", text))
    if not is_table and len(text) >= 400 and strong_boundaries == 0:
        score -= 15
        issues.append(issue("no_sentence_boundary", "长文本中没有明显句界"))

    return dimension(
        score,
        {
            "is_table": is_table,
            "strong_boundary_count": strong_boundaries,
            "unbalanced_pairs": bracket_errors,
        },
        issues,
    )


def score_cleanliness(record: V4ChunkRecord) -> dict[str, Any]:
    text = record.content
    if not text:
        return dimension(0, {}, [issue("empty_chunk", "chunk 内容为空", "critical")])

    issues: list[dict[str, str]] = []
    score = 100.0
    length = max(len(text), 1)
    replacement_count = text.count("�")
    control_count = sum(1 for char in text if ord(char) < 32 and char not in "\n\r\t")
    html_tag_count = len(re.findall(r"<\s*/?\s*[A-Za-z][^>]*>", text))
    mojibake_count = len(re.findall(r"(?:Ã.|Â.|â€|锟斤拷|烫烫烫)", text))
    symbol_runs = len(re.findall(r"([^\w\s])\1{5,}", text))
    whitespace_ratio = sum(char.isspace() for char in text) / length
    base64_like = len(re.findall(r"(?<![A-Za-z0-9+/=_-])[A-Za-z0-9+/=_-]{80,}(?![A-Za-z0-9+/=_-])", text))

    lines = [normalize_text(line) for line in text.splitlines()]
    meaningful_lines = [line for line in lines if len(line) >= 8]
    duplicate_line_ratio = 0.0
    if len(meaningful_lines) >= 3:
        duplicate_line_ratio = 1.0 - len(set(meaningful_lines)) / len(meaningful_lines)

    if replacement_count:
        score -= min(60, 20 + replacement_count * 8)
        issues.append(issue("replacement_characters", f"包含 {replacement_count} 个 Unicode 替换字符", "critical"))
    if control_count:
        score -= min(50, 15 + control_count * 5)
        issues.append(issue("control_characters", f"包含 {control_count} 个异常控制字符", "critical"))
    if html_tag_count:
        score -= min(30, 8 + html_tag_count * 3)
        issues.append(issue("html_residue", f"包含 {html_tag_count} 个未清理 HTML 标签"))
    if mojibake_count:
        score -= min(50, 20 + mojibake_count * 5)
        issues.append(issue("mojibake", f"发现 {mojibake_count} 处疑似乱码", "critical"))
    if base64_like:
        score -= min(60, 30 + base64_like * 10)
        issues.append(issue("encoded_blob", f"发现 {base64_like} 处疑似编码串或二进制残留", "critical"))
    if symbol_runs:
        score -= min(20, symbol_runs * 5)
        issues.append(issue("repeated_symbols", f"发现 {symbol_runs} 处连续重复符号"))
    if whitespace_ratio > 0.35:
        score -= min(20, (whitespace_ratio - 0.35) * 60)
        issues.append(issue("excessive_whitespace", f"空白字符比例过高：{whitespace_ratio:.1%}"))
    if duplicate_line_ratio > 0.20:
        score -= min(30, duplicate_line_ratio * 40)
        issues.append(issue("duplicate_lines", f"块内重复行比例较高：{duplicate_line_ratio:.1%}"))

    return dimension(
        score,
        {
            "replacement_count": replacement_count,
            "control_count": control_count,
            "html_tag_count": html_tag_count,
            "mojibake_count": mojibake_count,
            "base64_like_count": base64_like,
            "repeated_symbol_runs": symbol_runs,
            "whitespace_ratio": round(whitespace_ratio, 4),
            "duplicate_line_ratio": round(duplicate_line_ratio, 4),
        },
        issues,
    )


def score_density(record: V4ChunkRecord) -> dict[str, Any]:
    text = normalize_text(record.content)
    if not text:
        return dimension(0, {"meaningful_ratio": 0}, [issue("empty_chunk", "chunk 内容为空", "critical")])

    non_space = [char for char in text if not char.isspace()]
    meaningful = [char for char in non_space if char.isalnum()]
    ratio = len(meaningful) / max(len(non_space), 1)
    numeric_ratio = sum(char.isdigit() for char in meaningful) / max(len(meaningful), 1)
    issues: list[dict[str, str]] = []

    if ratio >= 0.65:
        score = 100.0
    elif ratio >= 0.45:
        score = 60.0 + (ratio - 0.45) / 0.20 * 40.0
    elif ratio >= 0.25:
        score = 20.0 + (ratio - 0.25) / 0.20 * 40.0
    else:
        score = ratio / 0.25 * 20.0

    if len(meaningful) < 8:
        score = min(score, len(meaningful) / 8 * 40.0)
        issues.append(issue("very_low_information", f"有效文字或数字仅 {len(meaningful)} 个", "critical"))
    elif len(meaningful) < 20:
        score = min(score, 60.0)
        issues.append(issue("low_information", f"有效文字或数字仅 {len(meaningful)} 个"))
    if ratio < 0.45:
        severity = "critical" if ratio < 0.25 else "warning"
        issues.append(issue("low_meaningful_ratio", f"有效文字/数字比例偏低：{ratio:.1%}", severity))
    if len(meaningful) >= 30 and numeric_ratio > 0.90:
        score -= 20
        issues.append(issue("mostly_numeric", f"数字占有效字符比例过高：{numeric_ratio:.1%}"))

    return dimension(
        score,
        {
            "meaningful_count": len(meaningful),
            "meaningful_ratio": round(ratio, 4),
            "numeric_ratio": round(numeric_ratio, 4),
        },
        issues,
    )


def score_metadata_context(record: V4ChunkRecord) -> dict[str, Any]:
    issues: list[dict[str, str]] = []
    score = 0.0
    checks = {
        "id": bool(record.id),
        "document_id": bool(record.document_id),
        "kb_id": bool(record.kb_id),
        "owner_id": bool(record.owner_id),
        "chunk_index": record.chunk_index >= 0,
        "parent_id": bool(record.parent_id),
        "index_version": record.index_version > 0,
        "title_path": bool(record.title_path),
        "context_text": bool(record.context_text),
        "context_contains_content": bool(record.content) and record.context_text.endswith(record.content),
        "context_prefix": all(marker in record.context_text for marker in ("知识库：", "\n文件：", "\n标题路径：")),
    }
    points = {
        "id": 8,
        "document_id": 6,
        "kb_id": 5,
        "owner_id": 5,
        "chunk_index": 6,
        "parent_id": 8,
        "index_version": 7,
        "title_path": 10,
        "context_text": 10,
        "context_contains_content": 20,
        "context_prefix": 15,
    }
    for key, passed in checks.items():
        if passed:
            score += points[key]
        else:
            severity = "critical" if key in {"id", "document_id", "parent_id", "context_contains_content"} else "warning"
            issues.append(issue(f"missing_or_invalid_{key}", f"字段检查失败：{key}", severity))

    if record.title_path.strip() in {"", "未分类"}:
        score -= 10
        issues.append(issue("weak_title_path", "标题路径为空或未分类"))
    title_tail = record.title_path.split(">")[-1].strip()
    title_meaningful = [char for char in title_tail if char.isalnum()]
    if title_tail and len(title_meaningful) <= 2:
        score -= 10
        issues.append(issue("suspicious_title_path", f"标题路径末级疑似噪声：{title_tail}"))

    return dimension(score, {"checks": checks, "title_tail": title_tail}, issues)


def _shingles(text: str, width: int = 3) -> set[str]:
    compact = compact_text(text)
    if not compact:
        return set()
    if len(compact) <= width:
        return {compact}
    return {compact[index:index + width] for index in range(len(compact) - width + 1)}


def _containment(part: str, whole: str) -> float:
    compact_part = compact_text(part)
    compact_whole = compact_text(whole)
    if not compact_part:
        return 0.0
    if compact_part in compact_whole:
        return 1.0
    part_shingles = _shingles(compact_part)
    whole_shingles = _shingles(compact_whole)
    return len(part_shingles & whole_shingles) / max(len(part_shingles), 1)


def _parent_coverage(parent: V4ChunkRecord, children: list[V4ChunkRecord]) -> float:
    parent_shingles = _shingles(parent.content)
    if not parent_shingles:
        return 0.0
    child_shingles: set[str] = set()
    for child in children:
        child_shingles.update(_shingles(child.content))
    return len(parent_shingles & child_shingles) / len(parent_shingles)


def score_hierarchy(record: V4ChunkRecord, context: EvaluationContext) -> dict[str, Any]:
    issues: list[dict[str, str]] = []
    score = 100.0
    metrics: dict[str, Any] = {
        "document_sequence_valid": context.document_sequence_valid.get(record.document_id, False),
    }

    if not context.document_sequence_valid.get(record.document_id, False):
        score -= 15
        issues.append(issue("invalid_chunk_sequence", "文档 chunk_index 不唯一或不连续"))
    for document_issue in context.document_metric_issues.get(record.document_id, []):
        score -= 5
        issues.append(document_issue)

    if record.is_parent:
        children = context.children_by_parent.get(record.id, [])
        coverage = _parent_coverage(record, children)
        metrics.update({"child_count": len(children), "child_coverage": round(coverage, 4)})
        if record.parent_id != record.id:
            score -= 50
            issues.append(issue("parent_not_self_referenced", "父块 parent_id 不等于自身 chunk ID", "critical"))
        if not children:
            score -= 60
            issues.append(issue("parent_without_children", "父块没有任何可检索子块", "critical"))
        if children and coverage < 0.95:
            score -= min(50, (0.95 - coverage) * 100)
            severity = "critical" if coverage < 0.75 else "warning"
            issues.append(issue("incomplete_child_coverage", f"子块对父块的 3-gram 覆盖率仅 {coverage:.1%}", severity))
        title_mismatches = sum(child.title_path != record.title_path for child in children)
        metrics["title_mismatches"] = title_mismatches
        if title_mismatches:
            score -= min(20, title_mismatches * 5)
            issues.append(issue("child_title_mismatch", f"有 {title_mismatches} 个子块标题路径与父块不一致"))
    else:
        parent = context.parents.get(record.parent_id)
        metrics["parent_exists"] = parent is not None
        if parent is None:
            return dimension(0, metrics, [*issues, issue("missing_parent", "子块指向不存在的父块", "critical")])
        containment = _containment(record.content, parent.content)
        metrics["content_containment"] = round(containment, 4)
        if containment < 0.95:
            score -= min(60, (0.95 - containment) * 120)
            severity = "critical" if containment < 0.75 else "warning"
            issues.append(issue("child_not_contained", f"子块内容在父块中的包含度仅 {containment:.1%}", severity))
        if parent.title_path != record.title_path:
            score -= 15
            issues.append(issue("parent_title_mismatch", "子块与父块标题路径不一致"))
        if parent.document_id != record.document_id or parent.index_version != record.index_version:
            score -= 50
            issues.append(issue("cross_document_parent", "子块父引用跨文档或跨版本", "critical"))

    return dimension(score, metrics, issues)


def _valid_embedding(values: list[Any], expected_dimension: int) -> tuple[bool, bool]:
    if len(values) != expected_dimension:
        return False, False
    finite = all(isinstance(value, (int, float)) and math.isfinite(float(value)) for value in values)
    non_zero = finite and any(abs(float(value)) > 1e-12 for value in values)
    return finite, non_zero


def score_retrieval_readiness(record: V4ChunkRecord, options: EvaluationOptions) -> dict[str, Any]:
    issues: list[dict[str, str]] = []
    score = 100.0
    expected_vector_id = f"vector-{record.id}"
    context_valid = bool(record.content) and record.context_text.endswith(record.content)

    if record.vector_id != expected_vector_id:
        score -= 15
        issues.append(issue("invalid_vector_id", "vector_id 不符合 vector-{chunk_id} 规则"))
    if not context_valid:
        score -= 30
        issues.append(issue("invalid_context_text", "context_text 未完整包含 chunk content", "critical"))

    finite = True
    non_zero = False
    if record.is_parent:
        if record.embedding:
            score -= 40
            issues.append(issue("parent_has_embedding", "父块按设计不应保存 embedding"))
    else:
        finite, non_zero = _valid_embedding(record.embedding, options.expected_embedding_dimension)
        if len(record.embedding) != options.expected_embedding_dimension:
            score -= 70
            issues.append(
                issue(
                    "embedding_dimension_mismatch",
                    f"子块 embedding 维度为 {len(record.embedding)}，预期 {options.expected_embedding_dimension}",
                    "critical",
                )
            )
        elif not finite:
            score -= 70
            issues.append(issue("invalid_embedding_values", "embedding 包含非数值或非有限值", "critical"))
        elif not non_zero:
            score -= 70
            issues.append(issue("zero_embedding", "embedding 全为 0", "critical"))

    return dimension(
        score,
        {
            "embedding_dimension": len(record.embedding),
            "expected_embedding_dimension": options.expected_embedding_dimension,
            "embedding_finite": finite,
            "embedding_non_zero": non_zero,
            "vector_id_valid": record.vector_id == expected_vector_id,
            "context_valid": context_valid,
        },
        issues,
    )


def _jaccard(left: str, right: str) -> float:
    left_shingles = _shingles(left)
    right_shingles = _shingles(right)
    if not left_shingles and not right_shingles:
        return 1.0
    if not left_shingles or not right_shingles:
        return 0.0
    return len(left_shingles & right_shingles) / len(left_shingles | right_shingles)


def _longest_suffix_prefix(left: list[int], right: list[int]) -> int:
    maximum = min(len(left), len(right))
    for size in range(maximum, 0, -1):
        if left[-size:] == right[:size]:
            return size
    return 0


def _prepare_overlap_metrics(
    records: list[V4ChunkRecord],
    tokenizer: EvaluationTokenizer,
    children_by_parent: dict[str, list[V4ChunkRecord]],
) -> tuple[dict[str, list[int]], dict[str, float], dict[str, str | None], dict[str, int]]:
    token_ids = {record.id: tokenizer.ids(record.content) for record in records if not record.is_parent}
    similarities: dict[str, float] = defaultdict(float)
    duplicates: dict[str, str | None] = defaultdict(lambda: None)
    overlaps: dict[str, int] = defaultdict(int)

    for children in children_by_parent.values():
        ordered = sorted(children, key=lambda item: item.chunk_index)
        for previous, current in zip(ordered, ordered[1:]):
            overlaps[current.id] = _longest_suffix_prefix(token_ids[previous.id], token_ids[current.id])
        for left_index, left in enumerate(ordered):
            for right in ordered[left_index + 1:]:
                similarity = _jaccard(left.content, right.content)
                if similarity > similarities[left.id]:
                    similarities[left.id] = similarity
                    duplicates[left.id] = right.id
                if similarity > similarities[right.id]:
                    similarities[right.id] = similarity
                    duplicates[right.id] = left.id
    return token_ids, dict(similarities), dict(duplicates), dict(overlaps)


def score_overlap_redundancy(record: V4ChunkRecord, context: EvaluationContext) -> dict[str, Any]:
    issues: list[dict[str, str]] = []
    score = 100.0
    config = _config(record)
    allowed_overlap = int(config.get("child_overlap_tokens", 40))

    if record.is_parent:
        children = context.children_by_parent.get(record.id, [])
        similarities = [context.sibling_similarity.get(child.id, 0.0) for child in children]
        overlaps = [context.prefix_overlap_tokens.get(child.id, 0) for child in children]
        max_similarity = max(similarities, default=0.0)
        max_overlap = max(overlaps, default=0)
        duplicate_of = None
    else:
        max_similarity = context.sibling_similarity.get(record.id, 0.0)
        max_overlap = context.prefix_overlap_tokens.get(record.id, 0)
        duplicate_of = context.sibling_duplicate.get(record.id)

    is_table = _is_table(record.content)
    if max_overlap > allowed_overlap + 4:
        excess = max_overlap - allowed_overlap
        score -= min(70, 20 + excess * 2)
        severity = "critical" if max_overlap > allowed_overlap * 2 else "warning"
        issues.append(issue("excessive_overlap", f"相邻子块前缀重叠 {max_overlap} tokens，配置允许 {allowed_overlap}", severity))
    if not is_table and max_similarity >= 0.98:
        score = min(score, 10.0)
        issues.append(issue("duplicate_sibling", f"与同父块 chunk {duplicate_of} 几乎完全重复", "critical"))
    elif not is_table and max_similarity >= 0.90:
        score -= 45
        issues.append(issue("near_duplicate_sibling", f"同父块最高 Jaccard 相似度 {max_similarity:.1%}"))

    return dimension(
        score,
        {
            "allowed_overlap_tokens": allowed_overlap,
            "prefix_overlap_tokens": max_overlap,
            "max_sibling_similarity": round(max_similarity, 4),
            "duplicate_of": duplicate_of,
            "table_overlap_exempt": is_table,
        },
        issues,
    )


def build_context(records: list[V4ChunkRecord], tokenizer: EvaluationTokenizer) -> EvaluationContext:
    by_document: dict[str, list[V4ChunkRecord]] = defaultdict(list)
    parents: dict[str, V4ChunkRecord] = {}
    children_by_parent: dict[str, list[V4ChunkRecord]] = defaultdict(list)
    document_sequence_valid: dict[str, bool] = {}
    document_metric_issues: dict[str, list[dict[str, str]]] = defaultdict(list)

    for record in records:
        by_document[record.document_id].append(record)
        if record.is_parent:
            parents[record.id] = record
        else:
            children_by_parent[record.parent_id].append(record)

    for document_id, chunks in by_document.items():
        indexes = sorted(chunk.chunk_index for chunk in chunks)
        document_sequence_valid[document_id] = indexes == list(range(len(indexes)))
        metrics = chunks[0].job_metrics
        expected_total = metrics.get("total_count")
        expected_parents = metrics.get("parent_count")
        expected_children = metrics.get("child_count")
        actual_parents = sum(chunk.is_parent for chunk in chunks)
        actual_children = len(chunks) - actual_parents
        if expected_total is not None and int(expected_total) != len(chunks):
            document_metric_issues[document_id].append(issue("job_total_mismatch", f"任务记录 total_count={expected_total}，数据库={len(chunks)}"))
        if expected_parents is not None and int(expected_parents) != actual_parents:
            document_metric_issues[document_id].append(issue("job_parent_count_mismatch", f"任务记录 parent_count={expected_parents}，数据库={actual_parents}"))
        if expected_children is not None and int(expected_children) != actual_children:
            document_metric_issues[document_id].append(issue("job_child_count_mismatch", f"任务记录 child_count={expected_children}，数据库={actual_children}"))

    token_ids, similarities, duplicates, overlaps = _prepare_overlap_metrics(
        records, tokenizer, children_by_parent
    )
    return EvaluationContext(
        by_document=dict(by_document),
        parents=parents,
        children_by_parent=dict(children_by_parent),
        document_sequence_valid=document_sequence_valid,
        document_metric_issues=dict(document_metric_issues),
        token_ids=token_ids,
        sibling_similarity=similarities,
        sibling_duplicate=duplicates,
        prefix_overlap_tokens=overlaps,
    )


def evaluate_records(
    records: list[V4ChunkRecord],
    tokenizer: EvaluationTokenizer,
    options: EvaluationOptions,
) -> tuple[list[dict[str, Any]], EvaluationContext]:
    context = build_context(records, tokenizer)
    evaluations: list[dict[str, Any]] = []
    total_weight = sum(DEFAULT_WEIGHTS.values())

    for record in records:
        dimensions = {
            "token_size": score_token_size(record, tokenizer),
            "boundary": score_boundary(record),
            "cleanliness": score_cleanliness(record),
            "density": score_density(record),
            "metadata_context": score_metadata_context(record),
            "hierarchy": score_hierarchy(record, context),
            "retrieval_readiness": score_retrieval_readiness(record, options),
            "overlap_redundancy": score_overlap_redundancy(record, context),
        }
        overall = sum(dimensions[name]["score"] * weight for name, weight in DEFAULT_WEIGHTS.items()) / total_weight
        low_dimensions = [name for name, value in dimensions.items() if value["score"] < options.warning_threshold]
        critical_dimensions = [
            name
            for name, value in dimensions.items()
            if name in CRITICAL_DIMENSIONS and value["score"] < options.critical_threshold
        ]
        all_issues = [
            {"dimension": name, **item}
            for name, value in dimensions.items()
            for item in value["issues"]
        ]
        is_bad = overall < options.bad_threshold or bool(critical_dimensions)
        evaluations.append(
            {
                "chunk_id": record.id,
                "document_id": record.document_id,
                "filename": record.filename,
                "kb_id": record.kb_id,
                "kind": record.kind,
                "chunk_index": record.chunk_index,
                "parent_id": record.parent_id,
                "index_version": record.index_version,
                "title_path": record.title_path,
                "token_count": record.token_count,
                "char_count": len(normalize_text(record.content)),
                "overall_score": round(overall, 2),
                "grade": "A" if overall >= 90 else "B" if overall >= 80 else "C" if overall >= 70 else "D" if overall >= 60 else "F",
                "is_bad": is_bad,
                "low_dimensions": low_dimensions,
                "critical_dimensions": critical_dimensions,
                "dimensions": dimensions,
                "issues": all_issues,
                "text_preview": normalize_text(record.content)[: options.preview_chars],
            }
        )
    return evaluations, context


async def load_active_v4_chunks(document_ids: list[str] | None = None) -> list[V4ChunkRecord]:
    statement = (
        select(DocumentChunk, Document, DocumentJob)
        .join(
            Document,
            (Document.id == DocumentChunk.document_id)
            & (Document.index_version == DocumentChunk.index_version),
        )
        .join(
            DocumentJob,
            (DocumentJob.document_id == Document.id)
            & (DocumentJob.target_version == Document.index_version),
        )
        .where(
            Document.parse_status == DocumentStatus.READY,
            DocumentJob.status == DocumentJobStatus.SUCCEEDED,
            DocumentJob.chunk_strategy_version == "v4_plus",
        )
        .order_by(Document.filename, DocumentChunk.document_id, DocumentChunk.chunk_index)
    )
    if document_ids:
        statement = statement.where(Document.id.in_(document_ids))

    async with session_scope() as db:
        rows = list((await db.execute(statement)).all())

    return [
        V4ChunkRecord(
            id=str(chunk.id),
            document_id=str(chunk.document_id),
            kb_id=str(chunk.kb_id),
            owner_id=str(chunk.owner_id),
            filename=document.filename,
            chunk_index=int(chunk.chunk_index),
            title_path=chunk.title_path or "",
            content=chunk.content or "",
            context_text=chunk.context_text or "",
            token_count=int(chunk.token_count or 0),
            vector_id=chunk.vector_id or "",
            embedding=list(chunk.embedding or []),
            parent_id=chunk.parent_id or "",
            is_parent=bool(chunk.is_parent),
            index_version=int(chunk.index_version or 0),
            job_metrics=dict(job.chunk_metrics or {}),
        )
        for chunk, document, job in rows
    ]


def _score_summary(values: list[float]) -> dict[str, float | int]:
    if not values:
        return {"count": 0, "avg": 0, "median": 0, "min": 0, "max": 0, "below_70": 0}
    return {
        "count": len(values),
        "avg": round(sum(values) / len(values), 2),
        "median": round(statistics.median(values), 2),
        "min": round(min(values), 2),
        "max": round(max(values), 2),
        "below_70": sum(value < 70 for value in values),
    }


def build_document_summaries(
    evaluations: list[dict[str, Any]],
    context: EvaluationContext,
) -> list[dict[str, Any]]:
    grouped: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for evaluation in evaluations:
        grouped[evaluation["document_id"]].append(evaluation)

    documents: list[dict[str, Any]] = []
    for document_id, chunks in grouped.items():
        records = context.by_document[document_id]
        metrics = records[0].job_metrics
        parents = sum(chunk["kind"] == "parent" for chunk in chunks)
        children = len(chunks) - parents
        bad_count = sum(chunk["is_bad"] for chunk in chunks)
        documents.append(
            {
                "document_id": document_id,
                "filename": chunks[0]["filename"],
                "index_version": chunks[0]["index_version"],
                "chunk_count": len(chunks),
                "parent_count": parents,
                "child_count": children,
                "bad_count": bad_count,
                "bad_ratio": round(bad_count / len(chunks), 4),
                "average_score": round(sum(chunk["overall_score"] for chunk in chunks) / len(chunks), 2),
                "sequence_valid": context.document_sequence_valid.get(document_id, False),
                "semantic_error": str(metrics.get("semantic_error", "")),
                "semantic_applied_parents": int(metrics.get("semantic_applied_parents", 0) or 0),
                "semantic_fallback_parents": int(metrics.get("semantic_fallback_parents", 0) or 0),
                "case_sections": int(metrics.get("case_sections", 0) or 0),
            }
        )
    return sorted(documents, key=lambda item: (-item["bad_ratio"], -item["bad_count"], item["filename"]))


def build_summary(
    evaluations: list[dict[str, Any]],
    documents: list[dict[str, Any]],
    options: EvaluationOptions,
) -> dict[str, Any]:
    bad = [evaluation for evaluation in evaluations if evaluation["is_bad"]]
    issue_counts = Counter(item["code"] for evaluation in evaluations for item in evaluation["issues"])
    by_kind: dict[str, Any] = {}
    for kind in ("parent", "child"):
        selected = [evaluation for evaluation in evaluations if evaluation["kind"] == kind]
        kind_bad = sum(evaluation["is_bad"] for evaluation in selected)
        by_kind[kind] = {
            "chunk_count": len(selected),
            "bad_count": kind_bad,
            "bad_ratio": round(kind_bad / len(selected), 4) if selected else 0,
            "overall": _score_summary([evaluation["overall_score"] for evaluation in selected]),
            "token_size": _score_summary([evaluation["dimensions"]["token_size"]["score"] for evaluation in selected]),
        }

    return {
        "created_at": datetime.now(timezone.utc).isoformat(),
        "scope": {
            "strategy_version": "v4_plus",
            "document_status": "READY",
            "job_status": "SUCCEEDED",
            "version_policy": "document_chunks.index_version = documents.index_version",
        },
        "thresholds": {
            "bad_threshold": options.bad_threshold,
            "critical_threshold": options.critical_threshold,
            "warning_threshold": options.warning_threshold,
        },
        "weights": DEFAULT_WEIGHTS,
        "document_count": len(documents),
        "chunk_count": len(evaluations),
        "bad_count": len(bad),
        "bad_ratio": round(len(bad) / len(evaluations), 4) if evaluations else 0,
        "overall": _score_summary([evaluation["overall_score"] for evaluation in evaluations]),
        "by_kind": by_kind,
        "dimensions": {
            name: {
                "label": label,
                **_score_summary([evaluation["dimensions"][name]["score"] for evaluation in evaluations]),
            }
            for name, label in DIMENSION_LABELS.items()
        },
        "top_issues": [
            {"code": code, "count": count}
            for code, count in issue_counts.most_common(30)
        ],
        "documents": documents,
    }


def build_bad_ids(evaluations: list[dict[str, Any]], options: EvaluationOptions) -> dict[str, Any]:
    bad = sorted(
        (evaluation for evaluation in evaluations if evaluation["is_bad"]),
        key=lambda item: (item["overall_score"], item["filename"], item["chunk_index"]),
    )
    by_kind: dict[str, list[str]] = defaultdict(list)
    by_document: dict[str, list[str]] = defaultdict(list)
    for evaluation in bad:
        by_kind[evaluation["kind"]].append(evaluation["chunk_id"])
        by_document[evaluation["document_id"]].append(evaluation["chunk_id"])
    return {
        "created_at": datetime.now(timezone.utc).isoformat(),
        "strategy_version": "v4_plus",
        "bad_threshold": options.bad_threshold,
        "critical_threshold": options.critical_threshold,
        "total_bad": len(bad),
        "chunk_ids": [evaluation["chunk_id"] for evaluation in bad],
        "by_kind": dict(by_kind),
        "by_document": dict(by_document),
    }


def generate_report(summary: dict[str, Any], bad: list[dict[str, Any]], output_dir: Path) -> str:
    lines = [
        "# V4+ Chunk 多维质量评估报告",
        "",
        f"生成时间：`{summary['created_at']}`",
        "",
        "## 评估范围",
        "",
        "- 仅评估 `READY` 文档当前 `index_version` 的 chunk。",
        "- 仅包含成功任务且 `chunk_strategy_version=v4_plus` 的父块和子块。",
        f"- 文档数：{summary['document_count']}；chunk 数：{summary['chunk_count']}。",
        f"- 不合格：{summary['bad_count']}（{summary['bad_ratio']:.1%}）。",
        f"- 判定：总分低于 {summary['thresholds']['bad_threshold']}，或关键维度低于 {summary['thresholds']['critical_threshold']}。",
        "",
        "## 各维度结果",
        "",
        "| 维度 | 平均分 | 中位数 | 最低分 | 低于 70 数 |",
        "|---|---:|---:|---:|---:|",
    ]
    for name in DIMENSION_LABELS:
        item = summary["dimensions"][name]
        lines.append(f"| {item['label']} | {item['avg']:.2f} | {item['median']:.2f} | {item['min']:.2f} | {item['below_70']} |")

    lines.extend([
        "",
        "## 父块与子块",
        "",
        "| 类型 | 数量 | 不合格数 | 不合格率 | 平均总分 | Token 维度均分 |",
        "|---|---:|---:|---:|---:|---:|",
    ])
    for kind, label in (("parent", "父块"), ("child", "子块")):
        item = summary["by_kind"][kind]
        lines.append(f"| {label} | {item['chunk_count']} | {item['bad_count']} | {item['bad_ratio']:.1%} | {item['overall']['avg']:.2f} | {item['token_size']['avg']:.2f} |")

    lines.extend(["", "## 高频问题", "", "| 问题代码 | 数量 |", "|---|---:|"])
    for item in summary["top_issues"][:15]:
        lines.append(f"| {item['code']} | {item['count']} |")

    lines.extend([
        "",
        "## 文档结果",
        "",
        "| 文档 | chunks | 父/子 | 坏块 | 坏块率 | 均分 | 语义降级信息 |",
        "|---|---:|---:|---:|---:|---:|---|",
    ])
    for item in summary["documents"]:
        filename = item["filename"].replace("|", "\\|")
        semantic_error = item["semantic_error"].replace("|", "\\|") or "-"
        lines.append(
            f"| {filename} | {item['chunk_count']} | {item['parent_count']}/{item['child_count']} | "
            f"{item['bad_count']} | {item['bad_ratio']:.1%} | {item['average_score']:.2f} | {semantic_error} |"
        )

    lines.extend([
        "",
        "## 最低分坏块",
        "",
        "| chunk_id | 文档 | 类型 | tokens | 总分 | 低分维度 | 主要问题 |",
        "|---|---|---|---:|---:|---|---|",
    ])
    for item in bad[:100]:
        problems = "；".join(value["message"] for value in item["issues"][:3]) or "总分低于阈值"
        dimensions = ", ".join(DIMENSION_LABELS[name] for name in item["low_dimensions"])
        lines.append(
            f"| {item['chunk_id']} | {item['filename'].replace('|', '\\|')} | {item['kind']} | "
            f"{item['token_count']} | {item['overall_score']:.2f} | {dimensions} | {problems.replace('|', '\\|')} |"
        )

    lines.extend([
        "",
        "## 输出文件",
        "",
        f"- 汇总：`{output_dir / 'evaluation_summary.json'}`",
        f"- 全量逐块评分：`{output_dir / 'chunk_scores.jsonl'}`",
        f"- 坏块 ID：`{output_dir / 'bad_chunk_ids.json'}`",
        f"- 坏块明细：`{output_dir / 'bad_chunks.jsonl'}`",
        "",
    ])
    return "\n".join(lines)


def write_outputs(
    output_dir: Path,
    evaluations: list[dict[str, Any]],
    summary: dict[str, Any],
    bad_ids: dict[str, Any],
) -> dict[str, Path]:
    output_dir.mkdir(parents=True, exist_ok=True)
    summary_path = output_dir / "evaluation_summary.json"
    scores_path = output_dir / "chunk_scores.jsonl"
    ids_path = output_dir / "bad_chunk_ids.json"
    bad_path = output_dir / "bad_chunks.jsonl"
    report_path = output_dir / "evaluation_report.md"
    bad = sorted(
        (evaluation for evaluation in evaluations if evaluation["is_bad"]),
        key=lambda item: (item["overall_score"], item["filename"], item["chunk_index"]),
    )

    summary_path.write_text(json.dumps(summary, ensure_ascii=False, indent=2), encoding="utf-8")
    scores_path.write_text("".join(json.dumps(item, ensure_ascii=False) + "\n" for item in evaluations), encoding="utf-8")
    ids_path.write_text(json.dumps(bad_ids, ensure_ascii=False, indent=2), encoding="utf-8")
    bad_path.write_text("".join(json.dumps(item, ensure_ascii=False) + "\n" for item in bad), encoding="utf-8")
    report_path.write_text(generate_report(summary, bad, output_dir), encoding="utf-8")
    return {
        "summary": summary_path,
        "scores": scores_path,
        "bad_ids": ids_path,
        "bad_details": bad_path,
        "report": report_path,
    }


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="评估当前活动的 V4+ 父子 chunk，并导出不合格 chunk ID。")
    parser.add_argument("--output-dir", type=Path, default=DEFAULT_OUTPUT_DIR)
    parser.add_argument("--document-id", action="append", default=[], help="仅评估指定文档，可重复传入")
    parser.add_argument("--bad-threshold", type=float, default=70.0)
    parser.add_argument("--critical-threshold", type=float, default=40.0)
    parser.add_argument("--warning-threshold", type=float, default=70.0)
    parser.add_argument("--preview-chars", type=int, default=180)
    parser.add_argument("--fail-on-bad", action="store_true")
    return parser


async def run(args: argparse.Namespace) -> tuple[dict[str, Any], dict[str, Path]]:
    settings = get_settings()
    options = EvaluationOptions(
        bad_threshold=args.bad_threshold,
        critical_threshold=args.critical_threshold,
        warning_threshold=args.warning_threshold,
        expected_embedding_dimension=settings.embedding_dimension,
        preview_chars=args.preview_chars,
    )
    records = await load_active_v4_chunks(args.document_id or None)
    tokenizer = BgeEvaluationTokenizer(settings.chunk_tokenizer_path)
    evaluations, context = evaluate_records(records, tokenizer, options)
    documents = build_document_summaries(evaluations, context)
    summary = build_summary(evaluations, documents, options)
    bad_ids = build_bad_ids(evaluations, options)
    outputs = write_outputs(args.output_dir, evaluations, summary, bad_ids)
    return summary, outputs


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    if not 0 <= args.bad_threshold <= 100 or not 0 <= args.critical_threshold <= 100:
        raise SystemExit("评分阈值必须在 0–100 之间")
    summary, outputs = asyncio.run(run(args))
    print(
        json.dumps(
            {
                "document_count": summary["document_count"],
                "chunk_count": summary["chunk_count"],
                "bad_count": summary["bad_count"],
                "bad_ratio": summary["bad_ratio"],
                "outputs": {key: str(value) for key, value in outputs.items()},
            },
            ensure_ascii=False,
            indent=2,
        )
    )
    if not summary["chunk_count"]:
        return 1
    if args.fail_on_bad and summary["bad_count"]:
        return 2
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
