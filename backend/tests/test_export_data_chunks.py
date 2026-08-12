from pathlib import Path
import sqlite3
import sys

PROJECT_ROOT = Path(__file__).resolve().parents[2]
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from scripts import export_data_chunks as exporter


import pytest


@pytest.fixture(autouse=True)
def _isolate():
    yield


def test_chinese_number_names():
    assert exporter.chinese_number(1) == "一"
    assert exporter.chinese_number(10) == "十"
    assert exporter.chinese_number(11) == "十一"
    assert exporter.chinese_number(21) == "二十一"


def test_classifies_table_form_and_text_blocks():
    table = "| 名称 | 数值 |\n| --- | --- |\n| A | 1 |"
    form = "姓名：张三\n部门：研发部\n日期：2026-07-29\n签字："
    text = "这是普通政策说明文本，用于描述业务背景和处理流程。"

    assert exporter.classify_text_block(table) == "表格"
    assert exporter.classify_text_block(form) == "表单"
    assert exporter.classify_text_block(text) == "文本"


def test_semantic_chunks_keep_tables_separate():
    markdown = "# 第一章\n\n这是第一段。\n\n| 名称 | 数值 |\n| --- | --- |\n| A | 1 |\n\n这是第二段。"

    chunks = exporter.split_markdown_semantically(markdown, chunk_size=40)

    assert any(chunk.category == "表格" and "| A | 1 |" in chunk.content for chunk in chunks)
    assert any(chunk.category == "文本" and "这是第一段" in chunk.content for chunk in chunks)


def test_writes_markdown_chunks_with_chinese_names(tmp_path):
    output = tmp_path / "数据分块"
    writer = exporter.ChunkWriter(output)
    chunk = exporter.TextChunk(category="文本", content="正文内容", title_path="第一章")

    written = writer.write_text_chunk(chunk, source_name="报告.pdf", source_path=Path("/tmp/报告.pdf"))

    assert written == output / "文本" / "文本一.md"
    assert written.exists()
    content = written.read_text(encoding="utf-8")
    assert "类别: 文本" in content
    assert "来源文件: 报告.pdf" in content
    assert "标题路径: 第一章" in content
    assert "正文内容" in content


def test_writer_continues_numbering_for_existing_files(tmp_path):
    output = tmp_path / "数据分块"
    text_dir = output / "文本"
    text_dir.mkdir(parents=True)
    (text_dir / "文本一.md").write_text("existing", encoding="utf-8")

    writer = exporter.ChunkWriter(output)
    written = writer.write_text_chunk(
        exporter.TextChunk(category="文本", content="第二块"),
        source_name="报告.pdf",
        source_path=Path("/tmp/报告.pdf"),
    )

    assert written.name == "文本二.md"


def test_extract_docx_text_and_tables(tmp_path):
    from docx import Document

    docx_path = tmp_path / "测试.docx"
    doc = Document()
    doc.add_heading("业务流程", level=1)
    doc.add_paragraph("这是流程说明。")
    table = doc.add_table(rows=2, cols=2)
    table.cell(0, 0).text = "名称"
    table.cell(0, 1).text = "数值"
    table.cell(1, 0).text = "A"
    table.cell(1, 1).text = "1"
    doc.save(docx_path)

    parsed = exporter.parse_docx(docx_path)

    assert "# 业务流程" in parsed.markdown
    assert "这是流程说明" in parsed.markdown
    assert "| 名称 | 数值 |" in parsed.markdown
    assert "| A | 1 |" in parsed.markdown


def test_collects_mineru_markdown_and_media(tmp_path):
    mineru_output = tmp_path / "mineru"
    nested = mineru_output / "abc" / "auto"
    images = nested / "images"
    images.mkdir(parents=True)
    (nested / "abc.md").write_text("# 标题\n\n正文\n\n![](images/chart.png)", encoding="utf-8")
    (images / "chart.png").write_bytes(b"fake")

    parsed = exporter.collect_mineru_output(mineru_output)

    assert "# 标题" in parsed.markdown
    assert parsed.media == [images / "chart.png"]


def test_classifies_media_by_context():
    assert exporter.classify_media(Path("流程图.png"), "系统架构图如下") == "图表"
    assert exporter.classify_media(Path("photo.jpg"), "现场照片") == "图片"


def test_export_markdown_source_end_to_end(tmp_path):
    source_dir = tmp_path / "files"
    source_dir.mkdir()
    source = source_dir / "报告.md"
    source.write_text("# 标题\n\n正文内容\n\n| 名称 | 数值 |\n| --- | --- |\n| A | 1 |", encoding="utf-8")
    output = tmp_path / "数据分块"

    manifest = exporter.export_files(source_dir, output)

    assert manifest["processed"] == 1
    assert manifest["counts"]["文本"] >= 1
    assert manifest["counts"]["表格"] == 1
    assert (output / "导出清单.json").exists()


def test_export_active_database_chunks_uses_current_index_version(tmp_path):
    database = tmp_path / "rag.db"
    connection = sqlite3.connect(database)
    connection.executescript(
        """
        CREATE TABLE documents (
            id TEXT PRIMARY KEY,
            filename TEXT NOT NULL,
            content_type TEXT NOT NULL,
            storage_path TEXT NOT NULL,
            parse_status TEXT NOT NULL,
            index_version INTEGER NOT NULL
        );
        CREATE TABLE document_chunks (
            id TEXT PRIMARY KEY,
            document_id TEXT NOT NULL,
            chunk_index INTEGER NOT NULL,
            title_path TEXT NOT NULL,
            content TEXT NOT NULL,
            context_text TEXT NOT NULL,
            token_count INTEGER NOT NULL,
            parent_id TEXT NOT NULL,
            is_parent INTEGER NOT NULL,
            index_version INTEGER NOT NULL
        );
        """
    )
    connection.execute(
        "INSERT INTO documents VALUES (?, ?, ?, ?, ?, ?)",
        ("doc-1", "金融报告.pdf", "application/pdf", "/tmp/金融报告.pdf", "READY", 2),
    )
    connection.executemany(
        "INSERT INTO document_chunks VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
        [
            ("parent-1", "doc-1", 0, "第一章", "正文内容", "", 120, "parent-1", 1, 2),
            ("child-1", "doc-1", 1, "第一章", "| 项目 | 数值 |\n| A | 1 |", "", 30, "parent-1", 0, 2),
            ("stale-1", "doc-1", 0, "旧版本", "旧内容", "", 30, "stale-1", 1, 1),
        ],
    )
    connection.commit()
    connection.close()

    output = tmp_path / "数据分块"
    manifest = exporter.export_active_chunks(database, output)

    assert manifest["documents"] == 1
    assert manifest["chunks"] == 2
    assert manifest["chunk_roles"] == {"parent": 1, "child": 1}
    assert manifest["counts"]["文本"] == 1
    assert manifest["counts"]["表格"] == 1
    assert len(list((output / "文本").glob("*.md"))) == 1
    assert len(list((output / "表格").glob("*.md"))) == 1
    exported = "\n".join(path.read_text(encoding="utf-8") for path in output.rglob("*.md"))
    assert "旧内容" not in exported
    assert "chunk ID: parent-1" in exported


def test_build_arg_parser_defaults():
    parser = exporter.build_arg_parser()
    args = parser.parse_args([])

    assert args.input == Path("/root/autodl-tmp/my-rag/storage/files")
    assert args.output == Path("/root/autodl-tmp/my-rag/数据分块")


def test_invalid_docx_falls_back_to_readable_text(tmp_path):
    docx_path = tmp_path / "坏文件.docx"
    docx_path.write_text("hello", encoding="utf-8")

    parsed = exporter.parse_docx(docx_path)

    assert "hello" in parsed.markdown


def test_invalid_pdf_returns_failure_markdown(tmp_path):
    pdf_path = tmp_path / "坏文件.pdf"
    pdf_path.write_bytes(b"%PDF")

    parsed = exporter.parse_pdf(pdf_path)

    assert "PDF 解析失败" in parsed.markdown or "PDF 文件无可提取文本" in parsed.markdown
