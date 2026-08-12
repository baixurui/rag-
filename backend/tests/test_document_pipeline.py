import inspect
from pathlib import Path

import pytest
from sqlalchemy import select

from app.db.session import session_scope
from app.models.document import Document, DocumentChunk, DocumentStatus
from app.models.document_job import DocumentJob, DocumentJobStatus
from app.models.knowledge_base import KnowledgeBase
from app.models.user import User
from app.parsers.base import ParsedDocument
from app.services import document_pipeline


def test_mineru_exposes_non_blocking_subprocess_contract():
    from app.parsers.mineru_parser import MineruParser

    assert inspect.iscoroutinefunction(MineruParser.parse_async)


@pytest.mark.asyncio
async def test_pipeline_is_idempotent_for_the_same_index_version(tmp_path, monkeypatch):
    source = tmp_path / "guide.txt"
    source.write_text("# Guide\n\nbody", encoding="utf-8")
    async with session_scope() as db:
        db.add(User(id="user-1", username="alice", email="alice@example.com"))
        await db.flush()
        db.add(KnowledgeBase(id="kb-1", owner_id="user-1", name="KB"))
        await db.flush()
        db.add(
            Document(
                id="doc-1",
                kb_id="kb-1",
                owner_id="user-1",
                filename="guide.txt",
                content_type="text/plain",
                storage_path=str(source),
            )
        )
        db.add(
            DocumentJob(
                document_id="doc-1",
                target_version=1,
                status=DocumentJobStatus.RUNNING,
            )
        )

    class Parser:
        def parse(self, file_path: str, content_type: str) -> ParsedDocument:
            return ParsedDocument(text=Path(file_path).read_text(encoding="utf-8"))

    class Store:
        def __init__(self):
            self.upserts = []
            self.activations = []

        async def upsert(self, chunks) -> None:
            self.upserts.append([chunk.id for chunk in chunks])

        async def activate_document_version(
            self,
            document_id: str,
            version: int,
        ) -> None:
            self.activations.append((document_id, version))

    store = Store()

    async def embed(texts: list[str]) -> list[list[float]]:
        return [[1.0, float(len(text))] for text in texts]

    monkeypatch.setattr(document_pipeline.parser_registry, "get", lambda _key: Parser)
    monkeypatch.setattr(document_pipeline, "_embed_texts", embed)
    monkeypatch.setattr(document_pipeline, "_get_vector_store", lambda: store)

    await document_pipeline.process_document("doc-1", target_version=1)
    async with session_scope() as db:
        first_ids = list(
            (
                await db.execute(
                    select(DocumentChunk.id)
                    .where(DocumentChunk.document_id == "doc-1")
                    .order_by(DocumentChunk.chunk_index)
                )
            ).scalars()
        )

    await document_pipeline.process_document("doc-1", target_version=1)
    async with session_scope() as db:
        document = await db.get(Document, "doc-1")
        chunks = list(
            (
                await db.execute(
                    select(DocumentChunk)
                    .where(DocumentChunk.document_id == "doc-1")
                    .order_by(DocumentChunk.chunk_index)
                )
            ).scalars()
        )
        job = (
            await db.execute(
                select(DocumentJob).where(DocumentJob.document_id == "doc-1")
            )
        ).scalar_one()

    assert document.parse_status is DocumentStatus.READY
    assert document.index_version == 1
    assert [chunk.id for chunk in chunks] == first_ids
    assert all(chunk.embedding for chunk in chunks if not chunk.is_parent)
    assert store.upserts[0] == store.upserts[1]
    assert store.activations == [("doc-1", 1), ("doc-1", 1)]
    assert job.chunk_strategy == "v4_plus"
    assert job.chunk_strategy_version == "v4_plus"
    assert job.chunk_metrics["total_count"] == len(chunks)
    assert job.chunk_metrics["child_count"] == sum(not chunk.is_parent for chunk in chunks)


@pytest.mark.asyncio
async def test_embedding_requests_are_batched_and_bounded(monkeypatch):
    from app.core.config import get_settings

    monkeypatch.setattr(get_settings(), "embedding_batch_size", 2)
    monkeypatch.setattr(get_settings(), "embedding_concurrency", 2)
    active = 0
    maximum = 0
    batch_sizes = []

    async def embed_batch(texts: list[str]) -> list[list[float]]:
        nonlocal active, maximum
        active += 1
        maximum = max(maximum, active)
        batch_sizes.append(len(texts))
        try:
            import asyncio

            await asyncio.sleep(0.01)
            return [[float(len(text))] for text in texts]
        finally:
            active -= 1

    monkeypatch.setattr(document_pipeline, "_request_embedding_batch", embed_batch)

    vectors = await document_pipeline._embed_texts([str(index) for index in range(7)])

    assert len(vectors) == 7
    assert sorted(batch_sizes) == [1, 2, 2, 2]
    assert maximum == 2


@pytest.mark.asyncio
async def test_pipeline_chunks_qwen_vl_enhanced_text(tmp_path, monkeypatch):
    source = tmp_path / "scan.pdf"
    source.write_bytes(b"pdf")
    captured: dict[str, str] = {}

    class Parser:
        async def parse_async(self, file_path: str, content_type: str) -> ParsedDocument:
            return ParsedDocument(text="# MinerU 原文", metadata={"parser": "mineru"})

    async def enhance(parsed, file_path, content_type, *, http_client):
        assert parsed.text == "# MinerU 原文"
        assert file_path == str(source)
        assert content_type == "application/pdf"
        assert http_client is not None
        return ParsedDocument(
            text="# MinerU 原文\n\n## Qwen VL 视觉复核补充\n\n补充内容",
            metadata={"qwen_vl": {"status": "completed"}},
        )

    async def fake_split(*args, **kwargs):
        captured["text"] = args[2]
        raise ValueError("stop after enhanced text")

    monkeypatch.setattr(document_pipeline.parser_registry, "get", lambda _key: Parser)
    monkeypatch.setattr(document_pipeline, "enhance_parsed_document", enhance)
    monkeypatch.setattr(document_pipeline, "split_document_async", fake_split)

    snapshot = document_pipeline.DocumentSnapshot(
        document_id="doc-vision",
        kb_id="kb-1",
        owner_id="user-1",
        filename="scan.pdf",
        content_type="application/pdf",
        storage_path=str(source),
        knowledge_base_name="KB",
    )

    async def load_snapshot(*_args):
        return snapshot

    async def noop_stage(*_args, **_kwargs):
        return None

    monkeypatch.setattr(document_pipeline, "_load_snapshot", load_snapshot)
    monkeypatch.setattr(document_pipeline, "_set_stage", noop_stage)

    with pytest.raises(document_pipeline.PermanentDocumentError, match="stop after enhanced text"):
        await document_pipeline.process_document("doc-vision", 1)

    assert "Qwen VL 视觉复核补充" in captured["text"]


def test_mineru_preserves_images_with_page_caption_and_context(
    tmp_path,
    monkeypatch,
) -> None:
    import json

    import fitz

    from app.core.config import get_settings
    from app.parsers.mineru_parser import MineruParser

    settings = get_settings()
    parsed_root = tmp_path / "parsed"
    monkeypatch.setattr(settings, "parsed_storage_dir", str(parsed_root))

    output = tmp_path / "mineru-output" / "report" / "auto"
    images = output / "images"
    images.mkdir(parents=True)
    image = images / "chart.jpg"
    image.write_bytes(b"fake-jpeg")
    (output / "report.md").write_text(
        "# 损失分析\n\n图前说明。\n\n![](images/chart.jpg)\n\n图后结论。",
        encoding="utf-8",
    )
    (output / "report_content_list.json").write_text(
        json.dumps(
            [
                {"type": "title", "page_idx": 1, "text": "损失分析"},
                {"type": "text", "page_idx": 1, "text": "图前说明"},
                {
                    "type": "image",
                    "page_idx": 1,
                    "img_path": "images/chart.jpg",
                    "image_caption": ["不同运输阶段的损失率"],
                },
                {"type": "text", "page_idx": 1, "text": "图后结论"},
            ],
            ensure_ascii=False,
        ),
        encoding="utf-8",
    )
    source = tmp_path / "document-id-report.pdf"
    source_document = fitz.open()
    for _index in range(3):
        source_document.new_page()
    source_document.save(source)
    source_document.close()

    parsed = MineruParser()._collect_output(
        str(tmp_path / "mineru-output"),
        str(source),
    )

    assert parsed.metadata["parser"] == "mineru"
    assert len(parsed.metadata["mineru_images"]) == 1
    asset = parsed.metadata["mineru_images"][0]
    assert Path(asset["path"]).is_file()
    assert Path(asset["path"]).read_bytes() == b"fake-jpeg"
    assert asset["page_number"] == 2
    assert "不同运输阶段的损失率" in asset["caption"]
    assert "图前说明" in asset["context"]
    assert "图后结论" in asset["context"]
    assert "images/chart.jpg" not in parsed.text
    assert parsed.metadata["page_count"] == 3
    assert parsed.metadata["mineru_page_count"] == 2


def test_mineru_uses_source_pdf_text_when_markdown_is_empty(
    tmp_path,
    monkeypatch,
) -> None:
    import fitz

    from app.core.config import get_settings
    from app.parsers.mineru_parser import MineruParser

    settings = get_settings()
    monkeypatch.setattr(settings, "parsed_storage_dir", str(tmp_path / "parsed"))
    output = tmp_path / "mineru-output" / "report" / "auto"
    images = output / "images"
    images.mkdir(parents=True)
    (images / "chart.jpg").write_bytes(b"fake-jpeg")

    source = tmp_path / "report.pdf"
    source_document = fitz.open()
    first = source_document.new_page()
    first.insert_text((72, 72), "first page native text")
    second = source_document.new_page()
    second.insert_text((72, 72), "second page native text")
    source_document.save(source)
    source_document.close()

    parsed = MineruParser()._collect_output(
        str(tmp_path / "mineru-output"),
        str(source),
    )

    assert "## 第 1 页" in parsed.text
    assert "first page native text" in parsed.text
    assert "## 第 2 页" in parsed.text
    assert "second page native text" in parsed.text
    assert "图片内容由视觉模型补充" not in parsed.text
    assert parsed.metadata["structure_source"] == "pymupdf+images"
    assert parsed.metadata["mineru_text_fallback"] is True
    assert parsed.metadata["page_count"] == 2


def test_chunking_parser_metadata_drops_heavy_mineru_asset_payload() -> None:
    metadata = {
        "parser": "mineru",
        "mineru_images": [
            {"path": "/private/image.jpg", "context": "x" * 6000},
            {"path": "/private/image-2.jpg", "context": "y" * 6000},
        ],
        "qwen_vl": {"status": "completed"},
    }

    safe = document_pipeline._chunking_parser_metadata(metadata)

    assert "mineru_images" not in safe
    assert safe["mineru_image_count"] == 2
    assert safe["qwen_vl"] == {"status": "completed"}
