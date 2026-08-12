# 原始上传文件分块导出 实现计划

> **面向 AI 代理的工作者：** 必需子技能：使用 superpowers:subagent-driven-development（推荐）或 superpowers:executing-plans 逐任务实现此计划。步骤使用复选框（`- [ ]`）语法来跟踪进度。

**目标：** 构建一个独立批处理脚本，直接处理 `/root/autodl-tmp/my-rag/storage/files` 中的上传原始文件，并按 `文本`、`表单`、`表格`、`图片`、`图表` 分类导出语义分块。

**架构：** 新增一个独立 CLI 脚本 `scripts/export_data_chunks.py`，不改造后端服务、不写入数据库。脚本内部按小函数划分：输入遍历、解析 PDF、解析 DOCX、语义分块、内容分类、中文序号命名、文件写出、清单统计。测试文件通过临时目录构造 Markdown/DOCX/图片输入，验证分类、命名、写出和失败隔离。

**技术栈：** Python 3.11、`python-docx`、项目已有 MinerU/`magic-pdf` 命令、PyMuPDF 降级解析、`pytest`。

---

## 文件结构

- 创建：`scripts/export_data_chunks.py`
  - 独立批处理 CLI。
  - 默认输入 `/root/autodl-tmp/my-rag/storage/files`。
  - 默认输出 `/root/autodl-tmp/my-rag/数据分块`。
  - 内部包含中文序号、分类、解析、分块、写出、清单统计函数。
- 创建：`backend/tests/test_export_data_chunks.py`
  - 单元测试脚本内的纯函数。
  - 使用临时目录验证导出目录、中文命名、文本/表单/表格分类、图片/图表分类、清单统计。
- 不修改：`backend/app/services/document_processing_service.py`
  - 本需求选择独立批处理方案，不接入后端入库流程。
- 不修改：`backend/app/parsers/mineru_parser.py`
  - 仅参考现有 MinerU 调用方式，避免影响线上解析行为。

## 任务 1：建立测试骨架与导入方式

**文件：**
- 创建：`backend/tests/test_export_data_chunks.py`
- 创建：`scripts/export_data_chunks.py`

- [ ] **步骤 1：编写失败的测试**

在 `backend/tests/test_export_data_chunks.py` 写入：

```python
from pathlib import Path
import sys

PROJECT_ROOT = Path(__file__).resolve().parents[2]
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from scripts import export_data_chunks as exporter


def test_chinese_number_names():
    assert exporter.chinese_number(1) == "一"
    assert exporter.chinese_number(10) == "十"
    assert exporter.chinese_number(11) == "十一"
    assert exporter.chinese_number(21) == "二十一"
```

创建最小占位脚本 `scripts/export_data_chunks.py`，仅保留模块文件，暂不实现函数：

```python
"""Export uploaded source files into classified semantic chunks."""
```

- [ ] **步骤 2：运行测试验证失败**

运行：

```bash
cd /root/autodl-tmp/my-rag/backend && pytest tests/test_export_data_chunks.py::test_chinese_number_names -v
```

预期：FAIL，错误包含 `AttributeError: module 'scripts.export_data_chunks' has no attribute 'chinese_number'`。

- [ ] **步骤 3：实现中文序号函数**

在 `scripts/export_data_chunks.py` 添加：

```python
from __future__ import annotations

CHINESE_DIGITS = "零一二三四五六七八九"


def chinese_number(value: int) -> str:
    if value <= 0:
        raise ValueError("中文序号只支持正整数")
    if value < 10:
        return CHINESE_DIGITS[value]
    if value == 10:
        return "十"
    if value < 20:
        return "十" + CHINESE_DIGITS[value % 10]
    if value < 100:
        tens, ones = divmod(value, 10)
        return CHINESE_DIGITS[tens] + "十" + (CHINESE_DIGITS[ones] if ones else "")
    hundreds, rest = divmod(value, 100)
    prefix = CHINESE_DIGITS[hundreds] + "百"
    if rest == 0:
        return prefix
    if rest < 10:
        return prefix + "零" + CHINESE_DIGITS[rest]
    return prefix + chinese_number(rest)
```

- [ ] **步骤 4：运行测试验证通过**

运行：

```bash
cd /root/autodl-tmp/my-rag/backend && pytest tests/test_export_data_chunks.py::test_chinese_number_names -v
```

预期：PASS。

- [ ] **步骤 5：记录提交状态**

当前 `/root/autodl-tmp/my-rag` 不是 git 仓库，不运行 `git commit`。如果执行环境之后变成 git 仓库，提交命令为：

```bash
git add scripts/export_data_chunks.py backend/tests/test_export_data_chunks.py
git commit -m "feat: add chunk export script skeleton"
```

## 任务 2：实现分类与 Markdown 分块

**文件：**
- 修改：`scripts/export_data_chunks.py`
- 修改：`backend/tests/test_export_data_chunks.py`

- [ ] **步骤 1：编写失败的测试**

追加到 `backend/tests/test_export_data_chunks.py`：

```python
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
```

- [ ] **步骤 2：运行测试验证失败**

运行：

```bash
cd /root/autodl-tmp/my-rag/backend && pytest tests/test_export_data_chunks.py::test_classifies_table_form_and_text_blocks tests/test_export_data_chunks.py::test_semantic_chunks_keep_tables_separate -v
```

预期：FAIL，错误包含缺失 `classify_text_block` 或 `split_markdown_semantically`。

- [ ] **步骤 3：实现分类与分块代码**

在 `scripts/export_data_chunks.py` 添加：

```python
from dataclasses import dataclass
import re

TEXT_CATEGORIES = ("文本", "表单", "表格")
FORM_KEYWORDS = ("姓名", "日期", "部门", "单位", "编号", "签字", "填报", "审批", "联系人", "电话")


@dataclass
class TextChunk:
    category: str
    content: str
    title_path: str = "未分类"


def looks_like_table(block: str) -> bool:
    lines = [line.strip() for line in block.splitlines() if line.strip()]
    return len(lines) >= 2 and all(line.startswith("|") and line.endswith("|") for line in lines[:2])


def looks_like_form(block: str) -> bool:
    keyword_hits = sum(1 for keyword in FORM_KEYWORDS if keyword in block)
    key_value_hits = len(re.findall(r"[一-鿿A-Za-z0-9_]{2,12}\s*[:：]", block))
    return keyword_hits >= 2 or key_value_hits >= 3


def classify_text_block(block: str) -> str:
    if looks_like_table(block):
        return "表格"
    if looks_like_form(block):
        return "表单"
    return "文本"


def split_markdown_semantically(markdown: str, chunk_size: int = 800) -> list[TextChunk]:
    chunks: list[TextChunk] = []
    headings: list[str] = []
    current = ""
    current_title = "未分类"

    def flush_text() -> None:
        nonlocal current
        content = current.strip()
        if content:
            chunks.append(TextChunk(classify_text_block(content), content, current_title))
        current = ""

    for raw_block in re.split(r"\n\s*\n", markdown):
        block = raw_block.strip()
        if not block:
            continue
        if block.startswith("#"):
            marker, _, title = block.partition(" ")
            if marker and set(marker) == {"#"} and title.strip():
                flush_text()
                level = len(marker)
                headings[:] = headings[: level - 1]
                headings.append(title.strip())
                current_title = " > ".join(headings)
                continue
        category = classify_text_block(block)
        if category in {"表格", "表单"}:
            flush_text()
            chunks.append(TextChunk(category, block, current_title))
            continue
        if not current:
            current = block
        elif len(current) + len(block) + 2 <= chunk_size:
            current = f"{current}\n\n{block}"
        else:
            flush_text()
            current = block
    flush_text()
    return chunks
```

- [ ] **步骤 4：运行测试验证通过**

运行：

```bash
cd /root/autodl-tmp/my-rag/backend && pytest tests/test_export_data_chunks.py::test_classifies_table_form_and_text_blocks tests/test_export_data_chunks.py::test_semantic_chunks_keep_tables_separate -v
```

预期：PASS。

- [ ] **步骤 5：记录提交状态**

当前不是 git 仓库，不运行 `git commit`。如果之后可提交，提交命令为：

```bash
git add scripts/export_data_chunks.py backend/tests/test_export_data_chunks.py
git commit -m "feat: classify exported document chunks"
```

## 任务 3：实现输出目录、中文文件名和清单写出

**文件：**
- 修改：`scripts/export_data_chunks.py`
- 修改：`backend/tests/test_export_data_chunks.py`

- [ ] **步骤 1：编写失败的测试**

追加到 `backend/tests/test_export_data_chunks.py`：

```python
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
```

- [ ] **步骤 2：运行测试验证失败**

运行：

```bash
cd /root/autodl-tmp/my-rag/backend && pytest tests/test_export_data_chunks.py::test_writes_markdown_chunks_with_chinese_names tests/test_export_data_chunks.py::test_writer_continues_numbering_for_existing_files -v
```

预期：FAIL，错误包含缺失 `ChunkWriter`。

- [ ] **步骤 3：实现写出代码**

在 `scripts/export_data_chunks.py` 添加：

```python
import json
import shutil
from pathlib import Path

CATEGORIES = ("文本", "表单", "表格", "图片", "图表")


class ChunkWriter:
    def __init__(self, output_dir: Path) -> None:
        self.output_dir = Path(output_dir)
        for category in CATEGORIES:
            (self.output_dir / category).mkdir(parents=True, exist_ok=True)

    def next_path(self, category: str, suffix: str) -> Path:
        directory = self.output_dir / category
        index = 1
        while True:
            candidate = directory / f"{category}{chinese_number(index)}{suffix}"
            if not candidate.exists():
                return candidate
            index += 1

    def write_text_chunk(self, chunk: TextChunk, source_name: str, source_path: Path) -> Path:
        path = self.next_path(chunk.category, ".md")
        body = (
            "---\n"
            f"类别: {chunk.category}\n"
            f"来源文件: {source_name}\n"
            f"原始路径: {source_path}\n"
            f"标题路径: {chunk.title_path}\n"
            "---\n\n"
            f"{chunk.content.strip()}\n"
        )
        path.write_text(body, encoding="utf-8")
        return path

    def copy_media(self, media_path: Path, category: str) -> Path:
        suffix = media_path.suffix or ".bin"
        target = self.next_path(category, suffix)
        shutil.copy2(media_path, target)
        return target

    def write_manifest(self, manifest: dict) -> Path:
        path = self.output_dir / "导出清单.json"
        path.write_text(json.dumps(manifest, ensure_ascii=False, indent=2), encoding="utf-8")
        return path
```

- [ ] **步骤 4：运行测试验证通过**

运行：

```bash
cd /root/autodl-tmp/my-rag/backend && pytest tests/test_export_data_chunks.py::test_writes_markdown_chunks_with_chinese_names tests/test_export_data_chunks.py::test_writer_continues_numbering_for_existing_files -v
```

预期：PASS。

- [ ] **步骤 5：记录提交状态**

当前不是 git 仓库，不运行 `git commit`。如果之后可提交，提交命令为：

```bash
git add scripts/export_data_chunks.py backend/tests/test_export_data_chunks.py
git commit -m "feat: write classified chunks with chinese names"
```

## 任务 4：实现 DOCX 解析与图片提取

**文件：**
- 修改：`scripts/export_data_chunks.py`
- 修改：`backend/tests/test_export_data_chunks.py`

- [ ] **步骤 1：编写失败的测试**

追加到 `backend/tests/test_export_data_chunks.py`：

```python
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
```

- [ ] **步骤 2：运行测试验证失败**

运行：

```bash
cd /root/autodl-tmp/my-rag/backend && pytest tests/test_export_data_chunks.py::test_extract_docx_text_and_tables -v
```

预期：FAIL，错误包含缺失 `parse_docx`。

- [ ] **步骤 3：实现 DOCX 解析代码**

在 `scripts/export_data_chunks.py` 添加：

```python
@dataclass
class ParsedSource:
    markdown: str
    media: list[Path]


def parse_docx(path: Path) -> ParsedSource:
    from docx import Document

    document = Document(str(path))
    parts: list[str] = []
    for paragraph in document.paragraphs:
        text = paragraph.text.strip()
        if not text:
            continue
        style = paragraph.style.name if paragraph.style else ""
        if style.startswith("Heading"):
            level_text = style.replace("Heading ", "")
            level = int(level_text) if level_text.isdigit() else 1
            parts.append(f"{'#' * max(1, min(level, 6))} {text}")
        else:
            parts.append(text)

    for table in document.tables:
        rows: list[str] = []
        for row in table.rows:
            cells = [cell.text.strip().replace("\n", " ") for cell in row.cells]
            rows.append("| " + " | ".join(cells) + " |")
        if rows:
            column_count = max(rows[0].count("|") - 1, 1)
            separator = "| " + " | ".join(["---"] * column_count) + " |"
            rows.insert(1, separator)
            parts.append("\n".join(rows))

    media = extract_docx_images(path)
    return ParsedSource(markdown="\n\n".join(parts), media=media)


def extract_docx_images(path: Path) -> list[Path]:
    import tempfile
    import zipfile

    output_dir = Path(tempfile.mkdtemp(prefix="docx_images_"))
    media_paths: list[Path] = []
    with zipfile.ZipFile(path) as archive:
        for name in archive.namelist():
            if not name.startswith("word/media/"):
                continue
            suffix = Path(name).suffix.lower() or ".bin"
            target = output_dir / f"{len(media_paths) + 1}{suffix}"
            target.write_bytes(archive.read(name))
            media_paths.append(target)
    return media_paths
```

- [ ] **步骤 4：运行测试验证通过**

运行：

```bash
cd /root/autodl-tmp/my-rag/backend && pytest tests/test_export_data_chunks.py::test_extract_docx_text_and_tables -v
```

预期：PASS。

- [ ] **步骤 5：记录提交状态**

当前不是 git 仓库，不运行 `git commit`。如果之后可提交，提交命令为：

```bash
git add scripts/export_data_chunks.py backend/tests/test_export_data_chunks.py
git commit -m "feat: parse docx files for chunk export"
```

## 任务 5：实现 PDF MinerU 解析与降级逻辑

**文件：**
- 修改：`scripts/export_data_chunks.py`
- 修改：`backend/tests/test_export_data_chunks.py`

- [ ] **步骤 1：编写失败的测试**

追加到 `backend/tests/test_export_data_chunks.py`：

```python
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
```

- [ ] **步骤 2：运行测试验证失败**

运行：

```bash
cd /root/autodl-tmp/my-rag/backend && pytest tests/test_export_data_chunks.py::test_collects_mineru_markdown_and_media -v
```

预期：FAIL，错误包含缺失 `collect_mineru_output`。

- [ ] **步骤 3：实现 MinerU 输出收集与 PDF 解析入口**

在 `scripts/export_data_chunks.py` 添加：

```python
import os
import subprocess
import tempfile

MINERU_BIN = Path("/root/miniconda3/envs/rag/bin/magic-pdf")


def collect_mineru_output(output_dir: Path) -> ParsedSource:
    markdown_parts: list[str] = []
    for markdown_file in sorted(output_dir.rglob("*.md")):
        text = markdown_file.read_text(encoding="utf-8", errors="ignore")
        if text.strip():
            markdown_parts.append(text)
    media = [path for path in sorted(output_dir.rglob("*")) if path.suffix.lower() in {".png", ".jpg", ".jpeg", ".bmp", ".tif", ".tiff"}]
    return ParsedSource(markdown="\n\n".join(markdown_parts), media=media)


def parse_pdf(path: Path, timeout: int = 600) -> ParsedSource:
    output_dir = Path(tempfile.mkdtemp(prefix="mineru_export_"))
    if MINERU_BIN.exists():
        cmd = [str(MINERU_BIN), "-p", str(path), "-o", str(output_dir), "-m", "txt", "-l", "ch"]
        result = subprocess.run(
            cmd,
            capture_output=True,
            text=True,
            timeout=timeout,
            env={**os.environ, "PYTHONUNBUFFERED": "1"},
        )
        if result.returncode == 0:
            parsed = collect_mineru_output(output_dir)
            if parsed.markdown.strip() or parsed.media:
                return parsed
    return ParsedSource(markdown=extract_pdf_text(path), media=[])


def extract_pdf_text(path: Path) -> str:
    try:
        import fitz
    except Exception:
        return f"# {path.name}\n\nPDF 解析失败：PyMuPDF 不可用。"
    document = fitz.open(path)
    pages: list[str] = []
    try:
        for page_index, page in enumerate(document, start=1):
            text = page.get_text().strip()
            if text:
                pages.append(f"# 第{page_index}页\n\n{text}")
    finally:
        document.close()
    return "\n\n".join(pages) or f"# {path.name}\n\nPDF 文件无可提取文本。"
```

- [ ] **步骤 4：运行测试验证通过**

运行：

```bash
cd /root/autodl-tmp/my-rag/backend && pytest tests/test_export_data_chunks.py::test_collects_mineru_markdown_and_media -v
```

预期：PASS。

- [ ] **步骤 5：记录提交状态**

当前不是 git 仓库，不运行 `git commit`。如果之后可提交，提交命令为：

```bash
git add scripts/export_data_chunks.py backend/tests/test_export_data_chunks.py
git commit -m "feat: parse pdf files with mineru fallback"
```

## 任务 6：实现图片/图表分类与端到端导出

**文件：**
- 修改：`scripts/export_data_chunks.py`
- 修改：`backend/tests/test_export_data_chunks.py`

- [ ] **步骤 1：编写失败的测试**

追加到 `backend/tests/test_export_data_chunks.py`：

```python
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
```

- [ ] **步骤 2：运行测试验证失败**

运行：

```bash
cd /root/autodl-tmp/my-rag/backend && pytest tests/test_export_data_chunks.py::test_classifies_media_by_context tests/test_export_data_chunks.py::test_export_markdown_source_end_to_end -v
```

预期：FAIL，错误包含缺失 `classify_media` 或 `export_files`。

- [ ] **步骤 3：实现媒体分类与总导出函数**

在 `scripts/export_data_chunks.py` 添加：

```python
MEDIA_SUFFIXES = {".png", ".jpg", ".jpeg", ".bmp", ".tif", ".tiff"}
TEXT_SUFFIXES = {".txt", ".md"}
DOCX_SUFFIXES = {".docx"}
PDF_SUFFIXES = {".pdf"}
CHART_KEYWORDS = ("图表", "图", "流程", "架构", "统计", "柱状", "折线", "饼图", "组织结构", "chart", "diagram", "flow")


def classify_media(path: Path, context: str = "") -> str:
    haystack = f"{path.name}\n{context}".lower()
    return "图表" if any(keyword.lower() in haystack for keyword in CHART_KEYWORDS) else "图片"


def parse_source(path: Path) -> ParsedSource:
    suffix = path.suffix.lower()
    if suffix in PDF_SUFFIXES:
        return parse_pdf(path)
    if suffix in DOCX_SUFFIXES:
        return parse_docx(path)
    if suffix in TEXT_SUFFIXES:
        return ParsedSource(markdown=path.read_text(encoding="utf-8", errors="ignore"), media=[])
    if suffix in MEDIA_SUFFIXES:
        return ParsedSource(markdown="", media=[path])
    raise ValueError(f"不支持的文件类型: {path.suffix}")


def export_files(input_dir: Path, output_dir: Path) -> dict:
    writer = ChunkWriter(output_dir)
    manifest = {
        "input_dir": str(input_dir),
        "output_dir": str(output_dir),
        "processed": 0,
        "failed": 0,
        "skipped": 0,
        "counts": {category: 0 for category in CATEGORIES},
        "errors": [],
    }
    for source in sorted(Path(input_dir).iterdir()):
        if not source.is_file():
            continue
        try:
            parsed = parse_source(source)
        except ValueError as exc:
            manifest["skipped"] += 1
            manifest["errors"].append({"file": source.name, "error": str(exc)})
            continue
        except Exception as exc:
            manifest["failed"] += 1
            manifest["errors"].append({"file": source.name, "error": str(exc)})
            continue
        for chunk in split_markdown_semantically(parsed.markdown):
            writer.write_text_chunk(chunk, source.name, source)
            manifest["counts"][chunk.category] += 1
        for media_path in parsed.media:
            category = classify_media(media_path, parsed.markdown)
            writer.copy_media(media_path, category)
            manifest["counts"][category] += 1
        manifest["processed"] += 1
    writer.write_manifest(manifest)
    return manifest
```

- [ ] **步骤 4：运行测试验证通过**

运行：

```bash
cd /root/autodl-tmp/my-rag/backend && pytest tests/test_export_data_chunks.py::test_classifies_media_by_context tests/test_export_data_chunks.py::test_export_markdown_source_end_to_end -v
```

预期：PASS。

- [ ] **步骤 5：记录提交状态**

当前不是 git 仓库，不运行 `git commit`。如果之后可提交，提交命令为：

```bash
git add scripts/export_data_chunks.py backend/tests/test_export_data_chunks.py
git commit -m "feat: export classified chunks end to end"
```

## 任务 7：实现 CLI 并运行真实验证

**文件：**
- 修改：`scripts/export_data_chunks.py`
- 修改：`backend/tests/test_export_data_chunks.py`

- [ ] **步骤 1：编写失败的测试**

追加到 `backend/tests/test_export_data_chunks.py`：

```python
def test_build_arg_parser_defaults():
    parser = exporter.build_arg_parser()
    args = parser.parse_args([])

    assert args.input == Path("/root/autodl-tmp/my-rag/storage/files")
    assert args.output == Path("/root/autodl-tmp/my-rag/数据分块")
```

- [ ] **步骤 2：运行测试验证失败**

运行：

```bash
cd /root/autodl-tmp/my-rag/backend && pytest tests/test_export_data_chunks.py::test_build_arg_parser_defaults -v
```

预期：FAIL，错误包含缺失 `build_arg_parser`。

- [ ] **步骤 3：实现 CLI 入口**

在 `scripts/export_data_chunks.py` 添加：

```python
import argparse

DEFAULT_INPUT = Path("/root/autodl-tmp/my-rag/storage/files")
DEFAULT_OUTPUT = Path("/root/autodl-tmp/my-rag/数据分块")


def build_arg_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="导出上传原始文件的分类语义分块")
    parser.add_argument("--input", type=Path, default=DEFAULT_INPUT, help="原始文件目录")
    parser.add_argument("--output", type=Path, default=DEFAULT_OUTPUT, help="分块输出目录")
    return parser


def main() -> int:
    args = build_arg_parser().parse_args()
    manifest = export_files(args.input, args.output)
    print(
        "导出完成："
        f"处理 {manifest['processed']} 个，"
        f"失败 {manifest['failed']} 个，"
        f"跳过 {manifest['skipped']} 个，"
        f"统计 {manifest['counts']}"
    )
    return 0 if manifest["failed"] == 0 else 1


if __name__ == "__main__":
    raise SystemExit(main())
```

- [ ] **步骤 4：运行单元测试验证通过**

运行：

```bash
cd /root/autodl-tmp/my-rag/backend && pytest tests/test_export_data_chunks.py -v
```

预期：PASS。

- [ ] **步骤 5：运行真实导出验证**

运行：

```bash
cd /root/autodl-tmp/my-rag && python scripts/export_data_chunks.py --input /root/autodl-tmp/my-rag/storage/files --output /root/autodl-tmp/my-rag/数据分块
```

预期：命令输出 `导出完成`，并生成：

```text
/root/autodl-tmp/my-rag/数据分块/文本
/root/autodl-tmp/my-rag/数据分块/表单
/root/autodl-tmp/my-rag/数据分块/表格
/root/autodl-tmp/my-rag/数据分块/图片
/root/autodl-tmp/my-rag/数据分块/图表
/root/autodl-tmp/my-rag/数据分块/导出清单.json
```

如果部分 PDF 解析失败但脚本继续处理其他文件，检查 `导出清单.json` 中的 `errors` 字段并如实报告。

- [ ] **步骤 6：记录提交状态**

当前不是 git 仓库，不运行 `git commit`。如果之后可提交，提交命令为：

```bash
git add scripts/export_data_chunks.py backend/tests/test_export_data_chunks.py
git commit -m "feat: add classified chunk export cli"
```

## 自检结果

- 规格覆盖度：已覆盖输入目录、输出类别子目录、中文文件名、MinerU/PDF、DOCX、语义分块、分类、清单、错误处理和验证。
- 占位符扫描：计划未使用待补充实现项；每个代码任务都有具体测试、预期失败、实现代码和验证命令。
- 类型一致性：`TextChunk`、`ParsedSource`、`ChunkWriter`、`classify_text_block`、`split_markdown_semantically`、`parse_docx`、`collect_mineru_output`、`parse_pdf`、`classify_media`、`export_files`、`build_arg_parser` 名称在测试与实现步骤中一致。
- 仓库状态：`/root/autodl-tmp/my-rag` 当前不是 git 仓库，计划中的提交步骤均标注为仅在 git 仓库环境可用。
