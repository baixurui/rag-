def test_markdown_chunker_splits_by_headings_and_injects_context() -> None:
    from app.chunking.markdown_chunker import MarkdownChunker

    chunker = MarkdownChunker(chunk_size=80, chunk_overlap=10)
    chunks = chunker.split(
        text="# 第一章\n\n这是第一章内容。\n\n## 第一节\n\n这是第一节内容。",
        filename="业务报告.docx",
        knowledge_base_name="研究中心",
    )

    assert len(chunks) >= 2
    assert chunks[0].title_path == "第一章"
    assert "业务报告.docx" in chunks[0].context_text
    assert "研究中心" in chunks[0].context_text
    assert any(chunk.title_path == "第一章 > 第一节" for chunk in chunks)


def test_markdown_chunker_keeps_table_rows_together() -> None:
    from app.chunking.markdown_chunker import MarkdownChunker

    chunker = MarkdownChunker(chunk_size=120, chunk_overlap=10)
    chunks = chunker.split(
        text="# 表格\n\n| 名称 | 数值 |\n| --- | --- |\n| A | 1 |\n| B | 2 |\n\n后续说明。",
        filename="表格.pdf",
        knowledge_base_name="标准规范",
    )

    table_chunks = [chunk for chunk in chunks if "| A | 1 |" in chunk.content]
    assert table_chunks
    assert "| B | 2 |" in table_chunks[0].content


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


def _v4_plus_core_chunker(**overrides):
    from app.chunking.parent_child_chunker import ParentChildChunker

    parameters = {
        "tokenizer": _CharacterTokenCodec(),
        "parent_min_tokens": 20,
        "parent_target_tokens": 24,
        "parent_max_tokens": 30,
        "child_min_tokens": 4,
        "child_target_tokens": 8,
        "child_max_tokens": 10,
        "child_overlap_tokens": 0,
    }
    parameters.update(overrides)
    return ParentChildChunker(**parameters)


def test_v4_plus_parent_child_enforces_token_limits_and_parent_links() -> None:
    chunker = _v4_plus_core_chunker()
    chunks = chunker.split(
        text="# 超长段落\n\n" + ("甲" * 95),
        filename="案件.txt",
        kb_name="运输风险案件知识库",
    )

    parents = [chunk for chunk in chunks if chunk.is_parent]
    children = [chunk for chunk in chunks if not chunk.is_parent]
    parent_ids = {parent.parent_id for parent in parents}

    assert parents and children
    assert max(parent.token_count for parent in parents) <= 30
    assert max(child.token_count for child in children) <= 10
    assert all(chunk.token_count == len(chunk.content) for chunk in chunks)
    assert all(child.parent_id in parent_ids for child in children)
    assert all("运输风险案件知识库" in chunk.context_text for chunk in chunks)


def test_v4_plus_parent_child_overlaps_complete_sentences_only() -> None:
    chunker = _v4_plus_core_chunker(
        parent_min_tokens=1,
        parent_target_tokens=100,
        parent_max_tokens=120,
        child_min_tokens=1,
        child_target_tokens=6,
        child_max_tokens=14,
        child_overlap_tokens=6,
    )
    chunks = chunker.split(
        text="# 事实\n\n第一句。第二句。第三句。第四句。",
        filename="案件.txt",
        kb_name="运输风险案件知识库",
    )
    children = [chunk for chunk in chunks if not chunk.is_parent]

    assert len(children) == 4
    assert children[1].content.startswith("第一句。\n第二句。")
    assert children[2].content.startswith("第二句。\n第三句。")
    assert all(child.token_count <= 14 for child in children)


def test_v4_plus_parent_child_repeats_table_header_without_exceeding_limit() -> None:
    chunker = _v4_plus_core_chunker(
        parent_min_tokens=1,
        parent_target_tokens=250,
        parent_max_tokens=300,
        child_min_tokens=1,
        child_target_tokens=38,
        child_max_tokens=45,
    )
    rows = "\n".join(f"| 货物{index} | 风险{index} |" for index in range(10))
    text = f"# 风险表\n\n| 货物 | 风险 |\n| --- | --- |\n{rows}"
    chunks = chunker.split(
        text=text,
        filename="风险表.md",
        kb_name="运输风险案件知识库",
    )
    children = [chunk for chunk in chunks if not chunk.is_parent]

    assert len(children) > 1
    assert all(child.content.startswith("| 货物 | 风险 |") for child in children)
    assert all("| --- | --- |" not in child.content for child in children)
    assert all(child.token_count <= 45 for child in children)


def test_v4_plus_parent_child_merges_micro_sections_without_exceeding_limit() -> None:
    chunker = _v4_plus_core_chunker(
        parent_min_tokens=20,
        parent_target_tokens=30,
        parent_max_tokens=40,
        child_min_tokens=1,
        child_target_tokens=20,
        child_max_tokens=30,
    )
    chunks = chunker.split(
        text=(
            "# 第一节\n\n甲甲甲甲\n\n"
            "# 第二节\n\n乙\n\n"
            "# 第三节\n\n" + ("丙" * 35)
        ),
        filename="案件.txt",
        kb_name="运输风险案件知识库",
    )
    parents = [chunk for chunk in chunks if chunk.is_parent]

    assert len(parents) == 2
    assert "【第二节】\n乙" in parents[0].content
    assert all(parent.token_count <= 40 for parent in parents)
    assert chunker._merged_micro_sections == 1


def test_v4_plus_parent_child_merges_micro_parent_piece_after_splitting() -> None:
    chunker = _v4_plus_core_chunker(
        parent_min_tokens=20,
        parent_target_tokens=24,
        parent_max_tokens=30,
        child_min_tokens=1,
        child_target_tokens=20,
        child_max_tokens=30,
    )
    chunks = chunker.split(
        text=(
            "# 第一节\n\n" + ("甲" * 45) + "\n\n"
            "# 页码\n\n4\n\n"
            "# 第二节\n\n" + ("乙" * 35)
        ),
        filename="报告.pdf",
        kb_name="研究报告知识库",
    )
    parents = [chunk for chunk in chunks if chunk.is_parent]

    assert len(parents) == 4
    assert any("【页码】\n4" in parent.content for parent in parents)
    assert all(parent.token_count <= 30 for parent in parents)
    assert chunker._merged_micro_parent_pieces == 1


def test_v4_plus_parent_child_merges_extremely_short_child_piece() -> None:
    chunker = _v4_plus_core_chunker(
        parent_min_tokens=1,
        parent_target_tokens=100,
        parent_max_tokens=120,
        child_min_tokens=10,
        child_target_tokens=12,
        child_max_tokens=15,
    )
    chunks = chunker.split(
        text="# 事实\n\n" + ("甲" * 12) + "\n\n否\n\n" + ("乙" * 15),
        filename="报告.pdf",
        kb_name="研究报告知识库",
    )
    children = [chunk for chunk in chunks if not chunk.is_parent]

    assert len(children) == 2
    assert "否" in children[0].content
    assert all(child.token_count <= 15 for child in children)
