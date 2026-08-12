from __future__ import annotations

import httpx
import pytest

from app.parsers.base import ParsedDocument
from app.parsers.mineru_parser import (
    MineruParser,
    _decode_glyph_span,
    _pdf_utf8_replacement_stats,
)
from app.services import qwen_vl_review


def test_pdf_utf8_replacement_detection_requires_high_density(tmp_path) -> None:
    healthy = tmp_path / "healthy.pdf"
    healthy.write_bytes(b"%PDF-1.7\n" + (b"normal" * 1000) + b"\xef\xbf\xbd")
    corrupt = tmp_path / "corrupt.pdf"
    corrupt.write_bytes(b"%PDF-1.7\n" + (b"\xef\xbf\xbd" * 128))

    assert _pdf_utf8_replacement_stats(healthy) is None
    stats = _pdf_utf8_replacement_stats(corrupt)

    assert stats is not None
    assert stats["replacement_count"] == 128
    assert stats["replacement_byte_ratio"] > 0.90


def test_glyph_span_recovery_maps_controls_instead_of_preserving_them() -> None:
    glyph_map = {
        ord("K"): "h",
        ord("W"): "t",
        ord("S"): "p",
        0x1D: ":",
    }

    decoded, mapped, eligible, unmapped = _decode_glyph_span(
        "KWWS\x1d",
        "ArialMT",
        glyph_map,
    )

    assert decoded == "http:"
    assert mapped == 5
    assert eligible == 5
    assert unmapped == set()


def test_glyph_span_recovery_normalizes_wingdings_bullets() -> None:
    decoded, mapped, eligible, unmapped = _decode_glyph_span(
        "\x8b",
        "Wingdings-Regular",
        {},
    )

    assert decoded == "•"
    assert (mapped, eligible, unmapped) == (0, 0, set())


def test_parser_short_circuits_mineru_when_corrupt_pdf_is_recovered(
    tmp_path,
    monkeypatch,
) -> None:
    source = tmp_path / "corrupt.pdf"
    source.write_bytes(b"%PDF-1.7\n" + (b"\xef\xbf\xbd" * 128))
    expected = ParsedDocument(
        text="## 第 1 页\n\n已恢复",
        metadata={"structure_source": "glyph_cmap_recovery"},
    )
    parser = MineruParser()
    monkeypatch.setattr(parser, "_recover_corrupt_pdf", lambda _path: expected)

    def fail_mineru(*_args, **_kwargs):
        pytest.fail("MinerU must not run after glyph recovery")

    monkeypatch.setattr(parser, "_try_magic_pdf", fail_mineru)

    assert parser.parse(str(source), "application/pdf") is expected


@pytest.mark.asyncio
async def test_qwen_marks_unrecoverable_visual_source_without_api_call(
    tmp_path,
    monkeypatch,
) -> None:
    settings = qwen_vl_review.get_settings()
    monkeypatch.setattr(settings, "qwen_vl_enabled", True)
    monkeypatch.setattr(settings, "dashscope_api_key", "")
    parsed = ParsedDocument(
        text="## 第 1 页\n\n已恢复文本",
        metadata={
            "source_corruption": {
                "type": "utf8_replacement_bytes",
                "visual_assets_recoverable": False,
            }
        },
    )

    async with httpx.AsyncClient() as client:
        result = await qwen_vl_review.enhance_parsed_document(
            parsed,
            str(tmp_path / "source.pdf"),
            "application/pdf",
            http_client=client,
        )

    assert result.metadata["qwen_vl"]["status"] == "failed"
    assert result.metadata["qwen_vl"]["page_preparation_failed"] is True
    assert result.metadata["qwen_vl"]["failure_reason"] == (
        "source_binary_corruption_visuals_unrecoverable"
    )

