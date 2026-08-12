from __future__ import annotations

import asyncio
from dataclasses import dataclass
import logging
import mimetypes
from pathlib import Path
import re
from typing import Literal

import httpx

from app.clients.qwen_vl_client import (
    QwenVLClient,
    QwenVLMineruImageReview,
    QwenVLPageReview,
)
from app.core.config import Settings, get_settings
from app.parsers.base import ParsedDocument

logger = logging.getLogger(__name__)


SUPPORTED_CONTENT_TYPES = frozenset(
    {
        "application/pdf",
        "image/png",
        "image/jpeg",
        "image/jpg",
        "image/bmp",
        "image/tiff",
    }
)

_MARKDOWN_IMAGE_RE = re.compile(r"!\[([^\]]*)\]\([^)]+\)")
_UUID_RE = re.compile(
    r"\b[0-9a-f]{8}-[0-9a-f]{4}-[1-5][0-9a-f]{3}-"
    r"[89ab][0-9a-f]{3}-[0-9a-f]{12}\b",
    re.IGNORECASE,
)
_INTERNAL_PATH_RE = re.compile(
    r"(?i)(?:(?:[a-z]:)?(?:[/\\][^/\\\s，。；;：:()（）\[\]<>]+)*)?"
    r"[/\\]?(?:txt|auto|images)[/\\][^\s，。；;：:()（）\[\]<>]+"
)
_UNUSABLE_VISUAL_PHRASES = (
    "全黑",
    "纯黑",
    "无法识别任何",
    "无可识别内容",
    "没有可识别内容",
)
_NO_MATERIAL_PHRASES = ("无错误", "无实质错误", "不视为错误")
_QUOTED_CORRECTION_RE = re.compile(
    r"[“\"'‘]([^”\"'’]+)[”\"'’]\s*"
    r"(?:应为|改为|修正为|更正为|->|=>|→)\s*"
    r"[“\"'‘]([^”\"'’]+)[”\"'’]"
)
_PLAIN_CORRECTION_RE = re.compile(
    r"([^\s，。；;：:]{1,80})\s*"
    r"(?:应为|改为|修正为|更正为|->|=>|→)\s*"
    r"([^\s，。；;：:]{1,80})"
)


class QwenVLConfigurationError(RuntimeError):
    pass


@dataclass(frozen=True)
class PageStats:
    page_number: int
    text_length: int
    image_area_ratio: float
    drawing_count: int


@dataclass(frozen=True)
class RenderedPage:
    page_number: int
    image_bytes: bytes
    image_mime_type: str
    extracted_text: str


@dataclass(frozen=True)
class MineruImage:
    image_index: int
    image_name: str
    page_number: int | None
    image_bytes: bytes
    image_mime_type: str
    caption: str
    context: str


@dataclass(frozen=True)
class ImageQuality:
    width: int
    height: int
    mean_luma: float
    dark_pixel_ratio: float
    reason: str = ""


@dataclass(frozen=True)
class MineruImagePreparation:
    images: list[MineruImage]
    selected_names: list[str]
    failed_names: list[str]
    fallback_pages: dict[str, int]
    quality: dict[str, dict[str, int | float | str]]


def select_page_numbers(
    pages: list[PageStats],
    *,
    mode: Literal["auto", "all"],
    max_pages: int,
    min_text_chars: int,
    min_image_area_ratio: float,
    min_drawing_count: int,
) -> list[int]:
    if mode == "all":
        return [page.page_number for page in pages[:max_pages]]
    selected = [
        page.page_number
        for page in pages
        if page.text_length < min_text_chars
        or page.image_area_ratio >= min_image_area_ratio
        or page.drawing_count >= min_drawing_count
    ]
    return selected[:max_pages]


def merge_page_reviews(text: str, reviews: list[QwenVLPageReview]) -> str:
    material = []
    for review in sorted(reviews, key=lambda item: item.page_number):
        supplemental = _sanitize_visual_markdown(review.supplemental_markdown)
        corrections = _sanitize_corrections(review.corrections)
        if supplemental or corrections:
            material.append((review, supplemental, corrections))
    if not material:
        return text
    sections = [text.rstrip(), "", "## Qwen VL 视觉复核补充"]
    for review, supplemental, corrections in material:
        sections.extend(["", f"### 第 {review.page_number} 页"])
        if supplemental:
            sections.extend(["", supplemental])
        if corrections:
            sections.extend(["", "纠错项："])
            sections.extend(f"- {item}" for item in corrections)
    return "\n".join(sections).strip() + "\n"


def merge_mineru_image_reviews(
    text: str,
    reviews: list[QwenVLMineruImageReview],
) -> str:
    material = []
    for review in sorted(reviews, key=lambda item: item.image_index):
        supplemental = _sanitize_visual_markdown(review.supplemental_markdown)
        corrections = _sanitize_corrections(review.corrections)
        if supplemental or corrections:
            material.append((review, supplemental, corrections))
    if not material:
        return text
    sections = [text.rstrip(), "", "## Qwen VL MinerU 图片理解补充"]
    for review, supplemental, corrections in material:
        location = f"（第 {review.page_number} 页）" if review.page_number else ""
        sections.extend(["", f"### 图片 {review.image_index}{location}"])
        if supplemental:
            sections.extend(["", supplemental])
        if corrections:
            sections.extend(["", "与 MinerU 文本的纠错项："])
            sections.extend(f"- {item}" for item in corrections)
    return "\n".join(sections).strip() + "\n"


def _sanitize_visual_markdown(value: str) -> str:
    cleaned = _MARKDOWN_IMAGE_RE.sub(
        lambda match: match.group(1).strip(),
        value or "",
    )
    lines: list[str] = []
    previous_blank = False
    for raw_line in cleaned.splitlines():
        line = _sanitize_visual_line(raw_line)
        if not line:
            if lines and not previous_blank:
                lines.append("")
            previous_blank = True
            continue
        if _is_unusable_visual_text(line) or _is_no_material_text(line):
            continue
        lines.append(line)
        previous_blank = False
    return "\n".join(lines).strip()


def _sanitize_corrections(values: list[str]) -> list[str]:
    output: list[str] = []
    for value in values:
        line = _sanitize_visual_line(value)
        if (
            not line
            or _is_unusable_visual_text(line)
            or _is_no_material_text(line)
            or _is_noop_correction(line)
        ):
            continue
        output.append(line)
    return list(dict.fromkeys(output))


def _sanitize_visual_line(value: str) -> str:
    line = _MARKDOWN_IMAGE_RE.sub(
        lambda match: match.group(1).strip(),
        value,
    )
    line = _UUID_RE.sub("", line)
    line = _INTERNAL_PATH_RE.sub("", line)
    line = re.sub(r"(?:引用|来源|路径|文件)[：:]\s*$", "", line)
    line = re.sub(r"[ \t]{2,}", " ", line)
    return line.strip()


def _is_unusable_visual_text(value: str) -> bool:
    return any(phrase in value for phrase in _UNUSABLE_VISUAL_PHRASES)


def _is_no_material_text(value: str) -> bool:
    return any(phrase in value for phrase in _NO_MATERIAL_PHRASES)


def _is_noop_correction(value: str) -> bool:
    match = _QUOTED_CORRECTION_RE.search(value) or _PLAIN_CORRECTION_RE.search(value)
    if match is None:
        return False

    def normalize(item: str) -> str:
        return re.sub(r"[\s“”\"'‘’。，,;；:：]+", "", item).casefold()

    return normalize(match.group(1)) == normalize(match.group(2))


async def enhance_parsed_document(
    parsed: ParsedDocument,
    file_path: str,
    content_type: str,
    *,
    http_client: httpx.AsyncClient,
) -> ParsedDocument:
    settings = get_settings()
    if not settings.qwen_vl_enabled or content_type not in SUPPORTED_CONTENT_TYPES:
        return parsed
    source_corruption = parsed.metadata.get("source_corruption")
    if (
        isinstance(source_corruption, dict)
        and source_corruption.get("visual_assets_recoverable") is False
    ):
        return _with_metadata(
            parsed,
            status="failed",
            selected_pages=[],
            reviewed_pages=[],
            failed_pages=[],
            selected_images=[],
            reviewed_images=[],
            failed_images=[],
            page_preparation_failed=True,
            failure_reason=(
                "source_binary_corruption_visuals_unrecoverable"
            ),
        )

    if not settings.dashscope_api_key.strip():
        raise QwenVLConfigurationError(
            "QWEN_VL_ENABLED=true requires DASHSCOPE_API_KEY"
        )

    image_preparation = await asyncio.to_thread(
        _prepare_mineru_images,
        parsed,
        file_path,
        settings,
    )
    mineru_images = image_preparation.images
    failed_images = list(image_preparation.failed_names)
    if failed_images and not settings.qwen_vl_fail_open:
        raise RuntimeError(
            "MinerU image preparation failed: " + ", ".join(failed_images)
        )

    page_preparation_failed = False
    try:
        pages = await asyncio.to_thread(
            _prepare_pages,
            file_path,
            content_type,
            parsed.text,
            settings,
        )
    except Exception as exc:
        logger.warning("Qwen VL page preparation failed: %s", type(exc).__name__)
        if not settings.qwen_vl_fail_open:
            raise
        pages = []
        page_preparation_failed = True

    if not pages and not mineru_images:
        return _with_metadata(
            parsed,
            status=(
                "failed"
                if page_preparation_failed or failed_images
                else "skipped"
            ),
            selected_pages=[],
            reviewed_pages=[],
            failed_pages=[],
            selected_images=image_preparation.selected_names,
            reviewed_images=[],
            failed_images=failed_images,
            image_fallback_pages=image_preparation.fallback_pages,
            image_preparation_quality=image_preparation.quality,
            page_preparation_failed=page_preparation_failed,
        )

    client = QwenVLClient(
        api_key=settings.dashscope_api_key,
        base_url=settings.dashscope_base_url,
        model=settings.qwen_vl_model,
        client=http_client,
        timeout_seconds=settings.qwen_vl_timeout_seconds,
        concurrency=settings.qwen_vl_concurrency,
        enable_thinking=settings.qwen_vl_enable_thinking,
        max_output_tokens=settings.qwen_vl_max_output_tokens,
    )
    calls = [
        client.review_mineru_image(
            image_index=image.image_index,
            image_name=image.image_name,
            page_number=image.page_number,
            image_bytes=image.image_bytes,
            image_mime_type=image.image_mime_type,
            mineru_caption=image.caption,
            mineru_context=image.context[: settings.qwen_vl_max_text_chars],
        )
        for image in mineru_images
    ]
    calls.extend(
        client.review_page(
            page_number=page.page_number,
            image_bytes=page.image_bytes,
            image_mime_type=page.image_mime_type,
            mineru_text=page.extracted_text[: settings.qwen_vl_max_text_chars],
        )
        for page in pages
    )
    results = await asyncio.gather(*calls, return_exceptions=True)
    image_results = results[: len(mineru_images)]
    page_results = results[len(mineru_images) :]

    image_reviews: list[QwenVLMineruImageReview] = []
    page_reviews: list[QwenVLPageReview] = []
    failed_pages: list[int] = []
    first_error: BaseException | None = None
    for image, result in zip(mineru_images, image_results, strict=True):
        if isinstance(result, BaseException):
            failed_images.append(image.image_name)
            first_error = first_error or result
            logger.warning(
                "Qwen VL review failed for MinerU image %s: %s",
                image.image_name,
                type(result).__name__,
            )
        else:
            image_reviews.append(result)
    for page, result in zip(pages, page_results, strict=True):
        if isinstance(result, BaseException):
            failed_pages.append(page.page_number)
            first_error = first_error or result
            logger.warning(
                "Qwen VL review failed for page %s: %s",
                page.page_number,
                type(result).__name__,
            )
        else:
            page_reviews.append(result)
    if first_error is not None and not settings.qwen_vl_fail_open:
        raise first_error

    low_quality_pages = [
        review.page_number for review in page_reviews if review.quality_score <= 0
    ]
    low_quality_images = [
        review.image_name for review in image_reviews if review.quality_score <= 0
    ]
    success_count = len(image_reviews) + len(page_reviews)
    failure_count = (
        len(set(failed_images))
        + len(failed_pages)
        + int(page_preparation_failed)
        + int(bool(low_quality_pages or low_quality_images))
    )
    if success_count and failure_count:
        status = "partial"
    elif success_count:
        status = "completed"
    elif failure_count:
        status = "failed"
    else:
        status = "skipped"

    enhanced_text = merge_mineru_image_reviews(parsed.text, image_reviews)
    enhanced_text = merge_page_reviews(enhanced_text, page_reviews)
    enriched = ParsedDocument(
        text=enhanced_text,
        title=parsed.title,
        metadata=dict(parsed.metadata),
    )
    return _with_metadata(
        enriched,
        status=status,
        selected_pages=[page.page_number for page in pages],
        reviewed_pages=[review.page_number for review in page_reviews],
        failed_pages=failed_pages,
        reviews=page_reviews,
        selected_images=image_preparation.selected_names,
        reviewed_images=[review.image_name for review in image_reviews],
        failed_images=list(dict.fromkeys(failed_images)),
        image_reviews=image_reviews,
        image_fallback_pages=image_preparation.fallback_pages,
        image_preparation_quality=image_preparation.quality,
        page_preparation_failed=page_preparation_failed,
    )


def _prepare_mineru_images(
    parsed: ParsedDocument,
    file_path: str,
    settings: Settings,
) -> MineruImagePreparation:
    raw_assets = parsed.metadata.get("mineru_images") or []
    if not isinstance(raw_assets, list) or settings.qwen_vl_max_mineru_images <= 0:
        return MineruImagePreparation([], [], [], {}, {})

    prepared: list[MineruImage] = []
    selected_names: list[str] = []
    failures: list[str] = []
    fallback_pages: dict[str, int] = {}
    quality_metrics: dict[str, dict[str, int | float | str]] = {}
    fallback_cache: dict[int, tuple[bytes, ImageQuality] | None] = {}

    for image_index, raw in enumerate(
        raw_assets[: settings.qwen_vl_max_mineru_images],
        start=1,
    ):
        default_name = f"image-{image_index}"
        if not isinstance(raw, dict):
            selected_names.append(default_name)
            failures.append(default_name)
            quality_metrics[default_name] = {
                "width": 0,
                "height": 0,
                "mean_luma": 0.0,
                "dark_pixel_ratio": 1.0,
                "reason": "invalid_asset_metadata",
            }
            continue

        path_value = str(raw.get("path") or "").strip()
        image_name = str(
            raw.get("reference")
            or (Path(path_value).name if path_value else default_name)
        )
        selected_names.append(image_name)
        page_number: int | None = None
        if raw.get("page_number") is not None:
            try:
                page_number = int(raw["page_number"])
            except (TypeError, ValueError):
                pass

        path = Path(path_value)
        try:
            image_bytes = path.read_bytes()
        except OSError as exc:
            image_bytes = b""
            embedded_quality = ImageQuality(
                0, 0, 0.0, 1.0, f"read_failed:{type(exc).__name__}"
            )
        else:
            embedded_quality = _image_quality(image_bytes, settings)
        quality_entry = _quality_metadata(embedded_quality)

        if embedded_quality.reason:
            fallback = None
            if page_number is not None and page_number > 0:
                if page_number not in fallback_cache:
                    try:
                        fallback_cache[page_number] = _render_page_fallback(
                            file_path,
                            page_number,
                            settings,
                        )
                    except Exception as exc:
                        quality_entry["fallback_error"] = type(exc).__name__
                        fallback_cache[page_number] = None
                fallback = fallback_cache[page_number]
            if fallback is None:
                failures.append(image_name)
                quality_metrics[image_name] = quality_entry
                continue

            image_bytes, fallback_quality = fallback
            quality_entry.update(
                {
                    "fallback_page": page_number or 0,
                    "fallback_width": fallback_quality.width,
                    "fallback_height": fallback_quality.height,
                    "fallback_mean_luma": fallback_quality.mean_luma,
                    "fallback_dark_pixel_ratio": fallback_quality.dark_pixel_ratio,
                    "fallback_reason": fallback_quality.reason,
                }
            )
            if fallback_quality.reason:
                failures.append(image_name)
                quality_metrics[image_name] = quality_entry
                continue
            fallback_pages[image_name] = page_number or 0
            mime_type = "image/png"
        else:
            mime_type = str(raw.get("mime_type") or "").strip()
            if not mime_type.startswith("image/"):
                mime_type = mimetypes.guess_type(path.name)[0] or "image/jpeg"

        quality_metrics[image_name] = quality_entry
        prepared.append(
            MineruImage(
                image_index=image_index,
                image_name=image_name,
                page_number=page_number,
                image_bytes=image_bytes,
                image_mime_type=mime_type,
                caption=str(raw.get("caption") or ""),
                context=str(raw.get("context") or ""),
            )
        )

    return MineruImagePreparation(
        images=prepared,
        selected_names=selected_names,
        failed_names=list(dict.fromkeys(failures)),
        fallback_pages=fallback_pages,
        quality=quality_metrics,
    )


def _image_quality(image_bytes: bytes, settings: Settings) -> ImageQuality:
    if not image_bytes:
        return ImageQuality(0, 0, 0.0, 1.0, "empty_image")
    try:
        import fitz

        pixmap = fitz.Pixmap(image_bytes)
        if pixmap.colorspace is None:
            return ImageQuality(
                pixmap.width,
                pixmap.height,
                0.0,
                1.0,
                "unsupported_colorspace",
            )
        if pixmap.colorspace.n not in (1, 3):
            pixmap = fitz.Pixmap(fitz.csRGB, pixmap)
        width = int(pixmap.width)
        height = int(pixmap.height)
        channels = int(pixmap.n)
        color_channels = int(pixmap.colorspace.n)
        samples = pixmap.samples
        pixel_count = width * height
        sample_step = max(1, pixel_count // 200_000)
        luma_total = 0.0
        dark_pixels = 0
        sampled_pixels = 0
        for pixel_index in range(0, pixel_count, sample_step):
            offset = pixel_index * channels
            if color_channels == 1:
                luma = float(samples[offset])
            else:
                red, green, blue = samples[offset : offset + 3]
                luma = (299 * red + 587 * green + 114 * blue) / 1000
            luma_total += luma
            dark_pixels += int(luma <= settings.qwen_vl_dark_pixel_threshold)
            sampled_pixels += 1
        mean_luma = luma_total / max(sampled_pixels, 1)
        dark_pixel_ratio = dark_pixels / max(sampled_pixels, 1)
    except Exception as exc:
        return ImageQuality(
            0,
            0,
            0.0,
            1.0,
            f"decode_failed:{type(exc).__name__}",
        )

    reasons: list[str] = []
    if width < settings.qwen_vl_min_image_width:
        reasons.append(f"width_below_min:{width}")
    if height < settings.qwen_vl_min_image_height:
        reasons.append(f"height_below_min:{height}")
    if dark_pixel_ratio >= settings.qwen_vl_max_dark_pixel_ratio:
        reasons.append(f"dark_pixel_ratio:{dark_pixel_ratio:.4f}")
    return ImageQuality(
        width=width,
        height=height,
        mean_luma=round(mean_luma, 2),
        dark_pixel_ratio=round(dark_pixel_ratio, 6),
        reason=";".join(reasons),
    )


def _quality_metadata(quality: ImageQuality) -> dict[str, int | float | str]:
    return {
        "width": quality.width,
        "height": quality.height,
        "mean_luma": quality.mean_luma,
        "dark_pixel_ratio": quality.dark_pixel_ratio,
        "reason": quality.reason,
    }


def _render_page_fallback(
    file_path: str,
    page_number: int,
    settings: Settings,
) -> tuple[bytes, ImageQuality]:
    import fitz

    document = fitz.open(file_path)
    try:
        if page_number < 1 or page_number > document.page_count:
            raise ValueError(
                f"fallback page {page_number} outside 1..{document.page_count}"
            )
        scale = settings.qwen_vl_render_dpi / 72
        pixmap = document[page_number - 1].get_pixmap(
            matrix=fitz.Matrix(scale, scale),
            alpha=False,
        )
        image_bytes = pixmap.tobytes("png")
    finally:
        document.close()
    return image_bytes, _image_quality(image_bytes, settings)


def _prepare_pages(
    file_path: str,
    content_type: str,
    parsed_text: str,
    settings: Settings,
) -> list[RenderedPage]:
    path = Path(file_path)
    import fitz
    document = fitz.open(path)
    try:
        stats: list[PageStats] = []
        page_text: dict[int, str] = {}
        for page_number, page in enumerate(document, start=1):
            text = page.get_text().strip()
            page_text[page_number] = text
            stats.append(
                PageStats(
                    page_number=page_number,
                    text_length=len(text),
                    image_area_ratio=_image_area_ratio(page),
                    drawing_count=_drawing_count(page),
                )
            )
        selected = select_page_numbers(
            stats,
            mode=settings.qwen_vl_review_mode,
            max_pages=settings.qwen_vl_max_pages,
            min_text_chars=settings.qwen_vl_min_text_chars,
            min_image_area_ratio=settings.qwen_vl_min_image_area_ratio,
            min_drawing_count=settings.qwen_vl_min_drawing_count,
        )
        scale = settings.qwen_vl_render_dpi / 72
        matrix = fitz.Matrix(scale, scale)
        rendered: list[RenderedPage] = []
        for page_number in selected:
            page = document[page_number - 1]
            pixmap = page.get_pixmap(matrix=matrix, alpha=False)
            rendered.append(
                RenderedPage(
                    page_number=page_number,
                    image_bytes=pixmap.tobytes("png"),
                    image_mime_type="image/png",
                    extracted_text=_page_text_context(
                        parsed_text,
                        page_number,
                        page_text[page_number]
                        or (
                            parsed_text if content_type != "application/pdf" else ""
                        ),
                    ),
                )
            )
        return rendered
    finally:
        document.close()


def _image_area_ratio(page) -> float:
    page_area = max(float(page.rect.width * page.rect.height), 1.0)
    image_area = 0.0
    seen: set[tuple[float, float, float, float]] = set()
    try:
        for image in page.get_images(full=True):
            for rect in page.get_image_rects(image[0]):
                key = (rect.x0, rect.y0, rect.x1, rect.y1)
                if key in seen:
                    continue
                seen.add(key)
                image_area += max(float(rect.width * rect.height), 0.0)
    except Exception:
        return 0.0
    return min(image_area / page_area, 1.0)


def _drawing_count(page) -> int:
    try:
        return len(page.get_drawings())
    except Exception:
        return 0


def _page_text_context(parsed_text: str, page_number: int, fallback: str) -> str:
    marker = f"## 第 {page_number} 页"
    start = parsed_text.find(marker)
    if start < 0:
        return fallback
    next_marker = parsed_text.find("\n## 第 ", start + len(marker))
    return parsed_text[start : next_marker if next_marker >= 0 else None].strip()


def _with_metadata(
    parsed: ParsedDocument,
    *,
    status: str,
    selected_pages: list[int],
    reviewed_pages: list[int],
    failed_pages: list[int],
    reviews: list[QwenVLPageReview] | None = None,
    selected_images: list[str] | None = None,
    reviewed_images: list[str] | None = None,
    failed_images: list[str] | None = None,
    image_reviews: list[QwenVLMineruImageReview] | None = None,
    image_fallback_pages: dict[str, int] | None = None,
    image_preparation_quality: dict[
        str, dict[str, int | float | str]
    ] | None = None,
    page_preparation_failed: bool = False,
    failure_reason: str = "",
) -> ParsedDocument:
    metadata = dict(parsed.metadata)
    metadata["qwen_vl"] = {
        "status": status,
        "selected_pages": selected_pages,
        "reviewed_pages": reviewed_pages,
        "failed_pages": failed_pages,
        "selected_images": selected_images or [],
        "reviewed_images": reviewed_images or [],
        "failed_images": failed_images or [],
        "image_fallback_pages": image_fallback_pages or {},
        "image_preparation_quality": image_preparation_quality or {},
        "page_preparation_failed": page_preparation_failed,
        "failure_reason": failure_reason,
        "quality_warnings": {
            "pages": [
                str(review.page_number)
                for review in reviews or []
                if review.quality_score <= 0
            ],
            "images": [
                review.image_name
                for review in image_reviews or []
                if review.quality_score <= 0
            ],
        },
        "quality_scores": {
            str(review.page_number): review.quality_score
            for review in reviews or []
        },
        "image_quality_scores": {
            review.image_name: review.quality_score
            for review in image_reviews or []
        },
        "uncertain_items": {
            str(review.page_number): review.uncertain_items
            for review in reviews or []
            if review.uncertain_items
        },
        "image_uncertain_items": {
            review.image_name: review.uncertain_items
            for review in image_reviews or []
            if review.uncertain_items
        },
    }
    return ParsedDocument(text=parsed.text, title=parsed.title, metadata=metadata)
