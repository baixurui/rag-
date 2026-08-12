import fitz

from app.core.config import Settings
from app.parsers.base import ParsedDocument
from app.services.qwen_vl_review import (
    _image_quality,
    _prepare_mineru_images,
    _prepare_pages,
)


def test_prepare_pages_renders_selected_pdf_page_as_png(tmp_path) -> None:
    source = tmp_path / "sample.pdf"
    document = fitz.open()
    first = document.new_page()
    first.insert_text((72, 72), "page one native text")
    second = document.new_page()
    second.insert_text((72, 72), "page two native text")
    document.save(source)
    document.close()

    settings = Settings(
        qwen_vl_review_mode="all",
        qwen_vl_max_pages=1,
        qwen_vl_render_dpi=72,
    )
    pages = _prepare_pages(
        str(source),
        "application/pdf",
        "## 第 1 页\n\nMinerU page one\n\n## 第 2 页\n\nMinerU page two",
        settings,
    )

    assert len(pages) == 1
    assert pages[0].page_number == 1
    assert pages[0].image_mime_type == "image/png"
    assert pages[0].image_bytes.startswith(b"\x89PNG\r\n\x1a\n")
    assert "MinerU page one" in pages[0].extracted_text
    assert "MinerU page two" not in pages[0].extracted_text

def test_near_black_mineru_image_falls_back_to_source_pdf_page(tmp_path) -> None:
    source = tmp_path / "source.pdf"
    document = fitz.open()
    page = document.new_page()
    page.insert_text((72, 72), "visible source page")
    document.save(source)
    document.close()

    black_image = tmp_path / "black.png"
    pixmap = fitz.Pixmap(fitz.csRGB, fitz.IRect(0, 0, 64, 64), 0)
    pixmap.clear_with(0)
    black_image.write_bytes(pixmap.tobytes("png"))

    settings = Settings(
        qwen_vl_render_dpi=72,
        qwen_vl_min_image_width=32,
        qwen_vl_min_image_height=32,
        qwen_vl_dark_pixel_threshold=10,
        qwen_vl_max_dark_pixel_ratio=0.90,
    )
    embedded_quality = _image_quality(black_image.read_bytes(), settings)
    assert embedded_quality.dark_pixel_ratio == 1.0
    assert embedded_quality.reason.startswith("dark_pixel_ratio")

    parsed = ParsedDocument(
        text="# MinerU 原文",
        metadata={
            "mineru_images": [
                {
                    "path": str(black_image),
                    "reference": "images/black.png",
                    "page_number": 1,
                    "caption": "图表",
                    "context": "图表上下文",
                }
            ]
        },
    )
    preparation = _prepare_mineru_images(parsed, str(source), settings)

    assert preparation.failed_names == []
    assert preparation.selected_names == ["images/black.png"]
    assert preparation.fallback_pages == {"images/black.png": 1}
    assert len(preparation.images) == 1
    assert preparation.images[0].image_mime_type == "image/png"
    assert preparation.images[0].image_bytes.startswith(b"\x89PNG\r\n\x1a\n")
    fallback_quality = _image_quality(preparation.images[0].image_bytes, settings)
    assert fallback_quality.reason == ""
    assert fallback_quality.dark_pixel_ratio < 0.90
    assert preparation.quality["images/black.png"]["reason"].startswith(
        "dark_pixel_ratio"
    )


def test_invalid_mineru_image_without_valid_page_is_failed(tmp_path) -> None:
    black_image = tmp_path / "black.png"
    pixmap = fitz.Pixmap(fitz.csRGB, fitz.IRect(0, 0, 64, 64), 0)
    pixmap.clear_with(0)
    black_image.write_bytes(pixmap.tobytes("png"))
    source = tmp_path / "one-page.pdf"
    document = fitz.open()
    document.new_page()
    document.save(source)
    document.close()
    parsed = ParsedDocument(
        text="# MinerU 原文",
        metadata={
            "mineru_images": [
                {
                    "path": str(black_image),
                    "reference": "images/black.png",
                    "page_number": 99,
                }
            ]
        },
    )

    preparation = _prepare_mineru_images(parsed, str(source), Settings())

    assert preparation.images == []
    assert preparation.failed_names == ["images/black.png"]
    assert preparation.quality["images/black.png"]["fallback_error"] == "ValueError"
