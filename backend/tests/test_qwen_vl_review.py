import json

import httpx
import pytest

from app.clients.qwen_vl_client import (
    QwenVLClient,
    QwenVLMineruImageReview,
)
from app.services.qwen_vl_review import (
    PageStats,
    QwenVLPageReview,
    merge_mineru_image_reviews,
    merge_page_reviews,
    select_page_numbers,
)


@pytest.mark.asyncio
async def test_qwen_vl_client_uses_dashscope_compatible_api() -> None:
    captured: dict[str, object] = {}

    def handler(request: httpx.Request) -> httpx.Response:
        captured["url"] = str(request.url)
        captured["authorization"] = request.headers.get("Authorization")
        captured["payload"] = json.loads(request.content)
        return httpx.Response(
            200,
            json={
                "choices": [
                    {
                        "message": {
                            "content": """```json
                            {
                              "page_number": 2,
                              "quality_score": 68,
                              "supplemental_markdown": "表格缺失：额定功率为 5 MW。",
                              "corrections": ["MinerU 将 MW 识别为 MV"],
                              "uncertain_items": []
                            }
                            ```"""
                        }
                    }
                ]
            },
        )

    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as http_client:
        client = QwenVLClient(
            api_key="test-key",
            base_url="https://dashscope.aliyuncs.com/compatible-mode/v1",
            model="qwen3-vl-32b-thinking",
            client=http_client,
            enable_thinking=True,
        )
        result = await client.review_page(
            page_number=2,
            image_bytes=b"fake-png",
            image_mime_type="image/png",
            mineru_text="额定功率为 5 MV",
        )

    assert captured["url"] == (
        "https://dashscope.aliyuncs.com/compatible-mode/v1/chat/completions"
    )
    assert captured["authorization"] == "Bearer test-key"
    payload = captured["payload"]
    assert isinstance(payload, dict)
    assert payload["model"] == "qwen3-vl-32b-thinking"
    assert payload["enable_thinking"] is True
    content = payload["messages"][1]["content"]
    assert content[0]["type"] == "image_url"
    assert content[0]["image_url"]["url"].startswith("data:image/png;base64,")
    assert result.page_number == 2
    assert result.quality_score == 68
    assert "5 MW" in result.supplemental_markdown


def test_auto_routing_prioritizes_sparse_and_visual_pages() -> None:
    pages = [
        PageStats(page_number=1, text_length=900, image_area_ratio=0.01, drawing_count=2),
        PageStats(page_number=2, text_length=12, image_area_ratio=0.00, drawing_count=0),
        PageStats(page_number=3, text_length=600, image_area_ratio=0.45, drawing_count=1),
        PageStats(page_number=4, text_length=500, image_area_ratio=0.01, drawing_count=42),
    ]

    selected = select_page_numbers(
        pages,
        mode="auto",
        max_pages=2,
        min_text_chars=80,
        min_image_area_ratio=0.15,
        min_drawing_count=20,
    )

    assert selected == [2, 3]
    assert select_page_numbers(
        pages,
        mode="all",
        max_pages=3,
        min_text_chars=80,
        min_image_area_ratio=0.15,
        min_drawing_count=20,
    ) == [1, 2, 3]


def test_merge_keeps_mineru_text_and_adds_only_material_reviews() -> None:
    original = "# MinerU 原文\n\n额定功率为 5 MV。"
    reviews = [
        QwenVLPageReview(
            page_number=2,
            quality_score=68,
            supplemental_markdown="额定功率应为 5 MW。",
            corrections=["单位识别错误"],
            uncertain_items=[],
        ),
        QwenVLPageReview(
            page_number=3,
            quality_score=98,
            supplemental_markdown="",
            corrections=[],
            uncertain_items=[],
        ),
    ]

    merged = merge_page_reviews(original, reviews)

    assert merged.startswith(original)
    assert "## Qwen VL 视觉复核补充" in merged
    assert "### 第 2 页" in merged
    assert "额定功率应为 5 MW" in merged
    assert "### 第 3 页" not in merged


def test_merge_removes_internal_paths_and_unusable_visual_output() -> None:
    review = QwenVLMineruImageReview(
        image_index=1,
        image_name=(
            "images/123e4567-e89b-12d3-a456-426614174000-chart.png"
        ),
        page_number=2,
        quality_score=10,
        supplemental_markdown=(
            "![内部图](images/chart.png)\n"
            "图像全黑，无法识别任何内容。\n"
            "确认事实：额定功率为 5 MW。\n"
            "来源：123e4567-e89b-12d3-a456-426614174000/auto/images/chart.png"
        ),
        corrections=[
            "“A”应为“A”",
            "无实质错误",
            "单位“MV”应为“MW”",
            "/txt/images/internal.png",
        ],
        uncertain_items=[],
    )

    merged = merge_mineru_image_reviews("# MinerU 原文", [review])

    assert "确认事实：额定功率为 5 MW" in merged
    assert "单位“MV”应为“MW”" in merged
    assert "### 图片 1（第 2 页）" in merged
    assert "123e4567-e89b-12d3-a456-426614174000" not in merged
    assert "images/" not in merged
    assert "全黑" not in merged
    assert "“A”应为“A”" not in merged
    assert "无实质错误" not in merged


@pytest.mark.asyncio
async def test_enhance_sends_mineru_image_and_context_to_qwen_vl(
    tmp_path,
    monkeypatch,
) -> None:
    from app.core.config import get_settings
    from app.parsers.base import ParsedDocument
    from app.services import qwen_vl_review

    captured: dict[str, object] = {}

    def handler(request: httpx.Request) -> httpx.Response:
        captured["payload"] = json.loads(request.content)
        return httpx.Response(
            200,
            json={
                "choices": [
                    {
                        "message": {
                            "content": json.dumps(
                                {
                                    "image_index": 1,
                                    "quality_score": 91,
                                    "supplemental_markdown": (
                                        "图表显示运输阶段 B 的损失率高于阶段 A。"
                                    ),
                                    "corrections": [],
                                    "uncertain_items": ["纵轴单位不清晰"],
                                },
                                ensure_ascii=False,
                            )
                        }
                    }
                ]
            },
        )

    import fitz

    image = tmp_path / "loss-chart.jpg"
    pixmap = fitz.Pixmap(fitz.csRGB, fitz.IRect(0, 0, 64, 64), 0)
    pixmap.clear_with(255)
    image.write_bytes(pixmap.tobytes("jpeg"))
    parsed = ParsedDocument(
        text="# MinerU 原文",
        metadata={
            "parser": "mineru",
            "mineru_images": [
                {
                    "path": str(image),
                    "reference": "images/loss-chart.jpg",
                    "page_number": 4,
                    "caption": "运输阶段损失率",
                    "context": "本节分析不同运输阶段的货损变化。",
                    "mime_type": "image/jpeg",
                }
            ],
        },
    )
    settings = get_settings()
    monkeypatch.setattr(settings, "qwen_vl_enabled", True)
    monkeypatch.setattr(settings, "dashscope_api_key", "test-key")
    monkeypatch.setattr(settings, "qwen_vl_fail_open", True)
    monkeypatch.setattr(settings, "qwen_vl_max_mineru_images", 24)
    monkeypatch.setattr(qwen_vl_review, "_prepare_pages", lambda *_args: [])

    async with httpx.AsyncClient(
        transport=httpx.MockTransport(handler)
    ) as http_client:
        result = await qwen_vl_review.enhance_parsed_document(
            parsed,
            str(tmp_path / "source.pdf"),
            "application/pdf",
            http_client=http_client,
        )

    payload = captured["payload"]
    assert isinstance(payload, dict)
    content = payload["messages"][1]["content"]
    assert content[0]["image_url"]["url"].startswith(
        "data:image/jpeg;base64,"
    )
    assert "运输阶段损失率" in content[1]["text"]
    assert "不同运输阶段的货损变化" in content[1]["text"]
    assert "## Qwen VL MinerU 图片理解补充" in result.text
    assert "阶段 B 的损失率高于阶段 A" in result.text
    assert result.metadata["qwen_vl"]["selected_images"] == [
        "images/loss-chart.jpg"
    ]
    assert result.metadata["qwen_vl"]["reviewed_images"] == [
        "images/loss-chart.jpg"
    ]
    assert result.metadata["qwen_vl"]["image_quality_scores"] == {
        "images/loss-chart.jpg": 91
    }
