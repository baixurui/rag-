import httpx
import pytest

from app.core.config import get_settings
from app.parsers.base import ParsedDocument
from app.services import qwen_vl_review


@pytest.mark.asyncio
async def test_page_render_failure_falls_back_to_mineru(monkeypatch) -> None:
    settings = get_settings()
    monkeypatch.setattr(settings, "qwen_vl_enabled", True)
    monkeypatch.setattr(settings, "dashscope_api_key", "test-key")
    monkeypatch.setattr(settings, "qwen_vl_fail_open", True)

    def fail_render(*_args):
        raise ValueError("invalid image")

    monkeypatch.setattr(qwen_vl_review, "_prepare_pages", fail_render)
    parsed = ParsedDocument(text="# MinerU 原文", metadata={"parser": "mineru"})

    async with httpx.AsyncClient() as http_client:
        result = await qwen_vl_review.enhance_parsed_document(
            parsed,
            "/tmp/invalid.pdf",
            "application/pdf",
            http_client=http_client,
        )

    assert result.text == parsed.text
    assert result.metadata["qwen_vl"]["status"] == "failed"
    assert result.metadata["qwen_vl"]["selected_pages"] == []


@pytest.mark.asyncio
async def test_page_render_failure_is_strict_when_fail_open_is_disabled(monkeypatch) -> None:
    settings = get_settings()
    monkeypatch.setattr(settings, "qwen_vl_enabled", True)
    monkeypatch.setattr(settings, "dashscope_api_key", "test-key")
    monkeypatch.setattr(settings, "qwen_vl_fail_open", False)

    def fail_render(*_args):
        raise ValueError("invalid image")

    monkeypatch.setattr(qwen_vl_review, "_prepare_pages", fail_render)

    async with httpx.AsyncClient() as http_client:
        with pytest.raises(ValueError, match="invalid image"):
            await qwen_vl_review.enhance_parsed_document(
                ParsedDocument(text="# MinerU 原文"),
                "/tmp/invalid.pdf",
                "application/pdf",
                http_client=http_client,
            )
