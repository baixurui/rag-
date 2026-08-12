"""Conservative structure recovery for transport-risk case documents."""

from __future__ import annotations

from dataclasses import dataclass
import re


@dataclass(frozen=True)
class CaseStructureResult:
    text: str
    case_sections: int
    removed_artificial_headings: int


_CASE_LABELS = {
    "案件背景", "调查情况", "受损情况", "诉求", "技术诉求",
    "技术问题参考性回复", "问题解答", "前言", "原因分析",
    "包装运输", "储藏要求", "贮存要求", "恢复", "维修", "处置",
    "检测评估", "结论", "建议", "附件",
}
_ARTIFICIAL_PATH = re.compile(
    r"^#{1,6}\s+(?:[0-9a-f]{8,}-){1,}[0-9a-f-]*/(?:txt|auto)/.+\.md\s*$",
    re.IGNORECASE,
)
_QUESTION = re.compile(r"^.{8,100}[？?]$")
_BRACKET_TITLE = re.compile(r"^【[^【】\n]{2,80}】$")
_NUMBERED_TITLE = re.compile(
    r"^(?:(?:[一二三四五六七八九十百]+)[、.．]\s*|(?:\d{1,3})、\s*|(?:\d{1,3})[.．]\s+|[（(](?:\d{1,3}|[一二三四五六七八九十]+)[）)]\s*)(?P<body>\S.{0,60})$"
)
_TITLE_BODY_TEXT = re.compile(r"[A-Za-z\u3400-\u9fff]")


def normalize_case_document(text: str) -> CaseStructureResult:
    """Promote only high-confidence short labels; leave prose and tables intact."""
    normalized: list[str] = []
    sections = 0
    removed = 0
    in_table = False

    for raw_line in text.splitlines():
        stripped = raw_line.strip()
        if _ARTIFICIAL_PATH.fullmatch(stripped):
            removed += 1
            continue

        is_table_line = stripped.startswith("|") and stripped.endswith("|")
        if is_table_line:
            in_table = True
            normalized.append(raw_line)
            continue
        if in_table and stripped:
            in_table = False

        if not stripped or stripped.startswith("#") or in_table:
            normalized.append(raw_line)
            continue

        label = stripped.rstrip("：:").strip()
        promote = False
        if label in _CASE_LABELS:
            promote = True
        elif _QUESTION.fullmatch(stripped):
            promote = True
        elif _BRACKET_TITLE.fullmatch(stripped):
            promote = True
        else:
            numbered = _NUMBERED_TITLE.fullmatch(stripped)
            if (
                numbered is not None
                and len(stripped) <= 64
                and _TITLE_BODY_TEXT.search(numbered.group("body"))
            ):
                promote = True

        if promote:
            normalized.append(f"### {label}")
            sections += 1
        else:
            normalized.append(raw_line)

    return CaseStructureResult(
        text="\n".join(normalized),
        case_sections=sections,
        removed_artificial_headings=removed,
    )
