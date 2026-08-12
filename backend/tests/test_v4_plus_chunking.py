from __future__ import annotations

import pytest


class _CharacterTokenCodec:
    path = "character-tokenizer"

    @staticmethod
    def count(text: str) -> int:
        return len(text)

    @staticmethod
    def split(text: str, max_tokens: int) -> list[str]:
        return [
            text[offset : offset + max_tokens]
            for offset in range(0, len(text), max_tokens)
            if text[offset : offset + max_tokens]
        ]


def _v4_plus_chunker(**overrides):
    from app.chunking.v4_plus_chunker import V4PlusChunker

    parameters = {
        "tokenizer": _CharacterTokenCodec(),
        "parent_min_tokens": 1,
        "parent_target_tokens": 200,
        "parent_max_tokens": 240,
        "child_min_tokens": 8,
        "child_target_tokens": 20,
        "child_max_tokens": 32,
        "child_overlap_tokens": 0,
        "semantic_unit_target_tokens": 9,
        "semantic_unit_max_tokens": 12,
        "semantic_max_units": 32,
        "semantic_similarity_threshold": 0.5,
    }
    parameters.update(overrides)
    return V4PlusChunker(**parameters)


def test_case_structure_promotes_only_high_confidence_titles() -> None:
    from app.chunking.case_structure import normalize_case_document

    result = normalize_case_document(
        "## 123e4567-e89b-12d3-a456-426614174000/txt/案件.md\n"
        "案件背景\n正文中的诉求不是独立标签，因此保留。\n"
        "【变压器现场实验报告】\n运输过程中为什么会受潮？\n"
        "55.92\n3.51%\n1. 正常编号标题\n"
        "1.2 AI 大模型产业发展\n3.政务：政策检索、知识问答、辅助决策"
    )

    assert "123e4567" not in result.text
    assert "### 案件背景" in result.text
    assert "### 【变压器现场实验报告】" in result.text
    assert "### 运输过程中为什么会受潮？" in result.text
    assert "### 55.92" not in result.text
    assert "### 3.51%" not in result.text
    assert "### 1. 正常编号标题" in result.text
    assert "### 1.2 AI 大模型产业发展" not in result.text
    assert "### 3.政务：政策检索、知识问答、辅助决策" not in result.text
    assert "正文中的诉求不是独立标签，因此保留。" in result.text
    assert result.case_sections == 4
    assert result.removed_artificial_headings == 1


@pytest.mark.asyncio
async def test_v4_plus_chunker_uses_local_semantic_boundary() -> None:
    chunker = _v4_plus_chunker()

    async def embed(units: list[str]) -> list[list[float]]:
        return [[1.0, 0.0] if "甲方" in unit else [0.0, 1.0] for unit in units]

    chunks = await chunker.split_async(
        "# 案件\n\n甲方货物受潮。甲方包装破损。乙方车辆碰撞。乙方制动失效。",
        "案件.docx",
        "运输风险案件知识库",
        semantic_embedder=embed,
    )
    children = [chunk for chunk in chunks if not chunk.is_parent]
    metrics = chunker.extra_metrics()

    assert len(children) == 2
    assert "甲方包装破损" in children[0].content
    assert "乙方车辆碰撞" in children[1].content
    assert all(child.token_count <= 32 for child in children)
    assert metrics["semantic_applied_parents"] == 1
    assert metrics["semantic_boundaries"] == 1
    assert metrics["semantic_error"] == ""


@pytest.mark.asyncio
async def test_v4_plus_chunker_reports_merged_micro_sections() -> None:
    chunker = _v4_plus_chunker(parent_min_tokens=20)

    chunks = await chunker.split_async(
        "# 第一节\n\n甲甲甲甲\n\n# 第二节\n\n乙\n\n# 第三节\n\n" + ("丙" * 40),
        "案件.docx",
        "运输风险案件知识库",
    )

    assert chunks
    assert chunker.extra_metrics()["micro_sections_merged"] == 1
    assert chunker.extra_metrics()["micro_parent_pieces_merged"] == 0


@pytest.mark.asyncio
async def test_v4_plus_chunker_falls_back_before_unbounded_embedding() -> None:
    chunker = _v4_plus_chunker(semantic_max_units=2)
    called = False

    async def embed(units: list[str]) -> list[list[float]]:
        nonlocal called
        called = True
        return [[1.0] for _ in units]

    chunks = await chunker.split_async(
        "# 案件\n\n甲方货物受潮。甲方包装破损。乙方车辆碰撞。乙方制动失效。",
        "案件.docx",
        "运输风险案件知识库",
        semantic_embedder=embed,
    )
    metrics = chunker.extra_metrics()

    assert chunks
    assert called is False
    assert metrics["semantic_error"].startswith("semantic_unit_limit_exceeded")
    assert metrics["semantic_fallback_parents"] == 1


@pytest.mark.asyncio
async def test_v4_plus_chunker_batches_semantic_embeddings() -> None:
    chunker = _v4_plus_chunker(
        semantic_max_units=32,
        semantic_embedding_batch_units=2,
    )
    batch_sizes: list[int] = []

    async def embed(units: list[str]) -> list[list[float]]:
        batch_sizes.append(len(units))
        return [[1.0, float(index)] for index, _unit in enumerate(units)]

    chunks = await chunker.split_async(
        "# 案件\n\n甲方货物受潮。甲方包装破损。乙方车辆碰撞。乙方制动失效。",
        "案件.docx",
        "运输风险案件知识库",
        semantic_embedder=embed,
    )
    metrics = chunker.extra_metrics()

    assert chunks
    assert len(batch_sizes) >= 2
    assert all(size <= 2 for size in batch_sizes)
    assert metrics["semantic_embedding_batches"] == len(batch_sizes)
    assert metrics["semantic_error"] == ""


@pytest.mark.asyncio
async def test_v4_plus_chunker_cleans_financial_report_noise() -> None:
    chunker = _v4_plus_chunker(
        parent_min_tokens=1,
        parent_target_tokens=120,
        parent_max_tokens=180,
        child_min_tokens=8,
        child_target_tokens=80,
        child_max_tokens=120,
        semantic_max_units=1,
    )

    chunks = await chunker.split_async(
        (
            "# 表1：可比公司估值表\n\n"
            "新股覆盖研究/\n"
            "http://www.example.com/\n"
            "3/12\n"
            "请务必阅读正文之后的免责条款部分\n"
            "内容目录\n"
            "一、摩尔线程........................................................4\n\n"
            "| 公司 | EPS |\n"
            "|------|------|\n"
            "| 华能国际 | 0.65 |\n"
            "| 龙源电力 | 0.76 |\n\n"
            "资料来源：公开资料整理，中银理财\n\n"
            "注：E表示预测值\n\n"
            "否"
        ),
        "产业发展报告.pdf",
        "金融研究库",
    )

    combined = "\n".join(chunk.content for chunk in chunks)
    children = [chunk for chunk in chunks if not chunk.is_parent]
    metrics = chunker.extra_metrics()

    assert children
    assert "------" not in combined
    assert "................................" not in combined
    assert "请务必阅读正文之后的免责条款部分" not in combined
    assert "资料来源：公开资料整理，中银理财" not in combined
    assert "注：E表示预测值" not in combined
    assert "\n否" not in combined
    assert metrics["report_noise_cleaning_applied"] is True
    assert metrics["report_noise_lines_removed"] >= 8


@pytest.mark.asyncio
async def test_v4_plus_chunker_does_not_clean_non_report_short_answer() -> None:
    chunker = _v4_plus_chunker(semantic_max_units=1)

    chunks = await chunker.split_async(
        "# 案件\n\n是否存在终止转让风险？\n\n否\n\n后续需要持续观察运输记录。",
        "案件.docx",
        "运输风险案件知识库",
    )

    combined = "\n".join(chunk.content for chunk in chunks)

    assert "否" in combined
    assert chunker.extra_metrics()["report_noise_cleaning_applied"] is False


def test_structured_office_parser_deduplicates_merged_case_cells(tmp_path) -> None:
    from docx import Document
    from app.parsers.structured_office_parser import StructuredOfficeParser

    source = tmp_path / "案件.docx"
    document = Document()
    document.add_paragraph("表前说明")
    table = document.add_table(rows=3, cols=2)
    merged = table.cell(0, 0).merge(table.cell(0, 1))
    merged.text = "技术问题单"
    table.cell(1, 0).text = "案件背景"
    table.cell(1, 1).text = "货物运输中受潮"
    table.cell(2, 0).text = "诉求"
    table.cell(2, 1).text = "评估损失原因"
    document.add_paragraph("表后说明")
    document.save(source)

    parsed = StructuredOfficeParser().parse(
        str(source),
        "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
    )

    assert parsed.text.count("技术问题单") == 1
    assert "### 案件背景\n\n货物运输中受潮" in parsed.text
    assert "### 诉求\n\n评估损失原因" in parsed.text
    assert parsed.text.index("表前说明") < parsed.text.index("技术问题单")
    assert parsed.text.index("技术问题单") < parsed.text.index("表后说明")
    assert parsed.metadata["case_tables_linearized"] == 1


def test_registry_selects_structured_parsers_and_chunker() -> None:
    from app.registries import chunker_registry, discover_all, parser_registry

    discover_all()

    assert parser_registry.get("text/plain").__name__ == "OfficeParser"
    assert parser_registry.get("application/pdf").__name__ == "MineruParser"
    assert parser_registry.get("structured:text/plain").__name__ == (
        "StructuredOfficeParser"
    )
    assert parser_registry.get("structured:application/pdf").__name__ == "StructuredMineruParser"
    assert chunker_registry.get("v4_plus").__name__ == (
        "V4PlusChunker"
    )
