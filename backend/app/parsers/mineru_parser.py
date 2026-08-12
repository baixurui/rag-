"""MinERU parser: calls magic-pdf CLI to extract PDF/image → Markdown.

Requires: magic-pdf + models downloaded via ModelScope.
Install: pip install magic-pdf
Models:  modelscope download opendatalab/PDF-Extract-Kit-1.0
"""

from __future__ import annotations

import asyncio
from functools import lru_cache
from hashlib import sha256
import json
import mimetypes
import re
import shutil
import subprocess
import tempfile
from pathlib import Path
from typing import Any
from urllib.parse import unquote

from app.core.config import get_settings
from app.parsers.base import ParsedDocument


_IMAGE_SUFFIXES = frozenset(
    {".png", ".jpg", ".jpeg", ".bmp", ".tif", ".tiff", ".webp"}
)
_MARKDOWN_IMAGE_RE = re.compile(r"!\[([^\]]*)\]\(([^)]+)\)")
_UTF8_REPLACEMENT_BYTES = b"\xef\xbf\xbd"
_CORRUPTION_MIN_REPLACEMENTS = 64
_CORRUPTION_MIN_BYTE_RATIO = 0.01
_PRESERVED_WHITESPACE = frozenset({" ", "\t", "\r", "\n"})
_WINGDINGS_REPLACEMENTS = {"\x8b": "•", "¤": "•"}
_GLYPH_FONT_FILES = {
    "default": "simfang.ttf",
    "arial": "arial.ttf",
    "simhei": "simhei.ttf",
    "simsun": "simsun.ttf",
}


def _pdf_utf8_replacement_stats(
    file_path: Path,
) -> dict[str, int | float] | None:
    if file_path.suffix.casefold() != ".pdf":
        return None
    count = 0
    total_bytes = 0
    carry = b""
    try:
        with file_path.open("rb") as source:
            while chunk := source.read(1024 * 1024):
                total_bytes += len(chunk)
                window = carry + chunk
                count += window.count(_UTF8_REPLACEMENT_BYTES)
                carry = window[-(len(_UTF8_REPLACEMENT_BYTES) - 1) :]
    except OSError:
        return None
    if not total_bytes:
        return None
    byte_ratio = count * len(_UTF8_REPLACEMENT_BYTES) / total_bytes
    if (
        count < _CORRUPTION_MIN_REPLACEMENTS
        or byte_ratio < _CORRUPTION_MIN_BYTE_RATIO
    ):
        return None
    return {
        "replacement_count": count,
        "replacement_byte_ratio": round(byte_ratio, 6),
        "source_bytes": total_bytes,
    }


def _unicode_priority(character: str) -> tuple[int, int]:
    codepoint = ord(character)
    if 0x20 <= codepoint <= 0x7E:
        return (0, codepoint)
    if 0x4E00 <= codepoint <= 0x9FFF:
        return (1, codepoint)
    if 0xE000 <= codepoint <= 0xF8FF:
        return (4, codepoint)
    if codepoint < 0x20 or codepoint == 0x7F:
        return (5, codepoint)
    return (2, codepoint)


@lru_cache(maxsize=4)
def _load_glyph_unicode_map(
    font_path: str,
    font_mtime_ns: int,
) -> dict[int, str]:
    del font_mtime_ns
    from fontTools.ttLib import TTFont

    font = TTFont(font_path, lazy=False)
    try:
        mapping: dict[int, str] = {}
        for codepoint, glyph_name in font.getBestCmap().items():
            glyph_id = font.getGlyphID(glyph_name)
            character = chr(codepoint)
            if character == "\u00ad":
                character = "-"
            current = mapping.get(glyph_id)
            if (
                current is None
                or _unicode_priority(character) < _unicode_priority(current)
            ):
                mapping[glyph_id] = character
        return mapping
    finally:
        font.close()


def _glyph_font_family(font_name: str) -> str | None:
    normalized = font_name.casefold()
    if "arial" in normalized:
        return "arial"
    if "simhei" in normalized:
        return "simhei"
    if "simsun" in normalized:
        return "simsun"
    if "fangsong" in normalized:
        return "default"
    return None



def _decode_glyph_span(
    text: str,
    font_name: str,
    glyph_map: dict[int, str],
) -> tuple[str, int, int, set[int]]:
    if "wingdings" in font_name.casefold():
        decoded = "".join(
            _WINGDINGS_REPLACEMENTS.get(character, character)
            for character in text
        )
        return decoded, 0, 0, set()
    if _glyph_font_family(font_name) is None:
        return text, 0, 0, set()

    output: list[str] = []
    mapped = 0
    eligible = 0
    unmapped: set[int] = set()
    for character in text:
        if character in _PRESERVED_WHITESPACE:
            output.append(character)
            continue
        eligible += 1
        recovered = glyph_map.get(ord(character))
        if recovered is None:
            output.append(character)
            unmapped.add(ord(character))
        else:
            output.append(recovered)
            mapped += 1
    return "".join(output), mapped, eligible, unmapped



class MineruParser:
    content_types = frozenset({
        "application/pdf",
        "image/png",
        "image/jpeg",
        "image/jpg",
        "image/bmp",
        "image/tiff",
    })

    def __init__(self) -> None:
        self._bin = "/root/miniconda3/envs/rag/bin/magic-pdf"
        s = get_settings()
        self._timeout = s.mineru_timeout_seconds
        self._lang = "ch"
        self._glyph_recovery_font_dir = Path(s.pdf_glyph_recovery_font_dir)

    async def parse_async(
        self,
        file_path: str,
        content_type: str,
    ) -> ParsedDocument:
        recovered = await asyncio.to_thread(
            self._recover_corrupt_pdf,
            file_path,
        )
        if recovered is not None:
            return recovered
        result = await self._try_magic_pdf_async(file_path)
        if result is not None:
            return result
        return await asyncio.to_thread(
            self._fallback_pymupdf,
            file_path,
            content_type,
        )

    async def _try_magic_pdf_async(
        self,
        file_path: str,
    ) -> ParsedDocument | None:
        output_dir = await asyncio.to_thread(
            tempfile.mkdtemp,
            prefix="mineru_",
        )
        try:
            try:
                process = await asyncio.create_subprocess_exec(
                    self._bin,
                    "-p",
                    str(file_path),
                    "-o",
                    str(output_dir),
                    "-m",
                    "txt",
                    "-l",
                    self._lang,
                    stdout=asyncio.subprocess.PIPE,
                    stderr=asyncio.subprocess.PIPE,
                )
            except FileNotFoundError:
                return None
            try:
                await asyncio.wait_for(
                    process.communicate(),
                    timeout=self._timeout,
                )
            except TimeoutError:
                process.kill()
                await process.communicate()
                return None
            if process.returncode != 0:
                return None
            parsed = await asyncio.to_thread(
                self._collect_output,
                output_dir,
                file_path,
            )
            if parsed.text.strip() or parsed.metadata.get("mineru_images"):
                return parsed
            return None
        finally:
            await asyncio.to_thread(
                shutil.rmtree,
                output_dir,
                ignore_errors=True,
            )

    def parse(self, file_path: str, content_type: str) -> ParsedDocument:
        # Try magic-pdf first, fall back to PyMuPDF
        recovered = self._recover_corrupt_pdf(file_path)
        if recovered is not None:
            return recovered
        result = self._try_magic_pdf(file_path, content_type)
        if result is not None:
            return result
        return self._fallback_pymupdf(file_path, content_type)

    def _try_magic_pdf(self, file_path: str, content_type: str) -> ParsedDocument | None:
        """Run magic-pdf CLI. Returns None if it fails."""
        output_dir = tempfile.mkdtemp(prefix="mineru_")
        try:
            cmd = [
                self._bin,
                "-p", str(file_path),
                "-o", str(output_dir),
                "-m", "txt",
                "-l", self._lang,
            ]
            result = subprocess.run(
                cmd,
                capture_output=True,
                text=True,
                timeout=self._timeout,
                env={**__import__("os").environ, "PYTHONUNBUFFERED": "1"},
            )
            if result.returncode != 0:
                return None
            parsed = self._collect_output(output_dir, file_path)
            if parsed.text.strip() or parsed.metadata.get("mineru_images"):
                return parsed
            return None
        except (subprocess.TimeoutExpired, FileNotFoundError, Exception):
            return None
        finally:
            try:
                shutil.rmtree(output_dir, ignore_errors=True)
            except Exception:
                pass

    def _recover_corrupt_pdf(self, file_path: str) -> ParsedDocument | None:
        source_path = Path(file_path)
        corruption = _pdf_utf8_replacement_stats(source_path)
        if corruption is None:
            return None
        font_paths = {
            family: self._glyph_recovery_font_dir / filename
            for family, filename in _GLYPH_FONT_FILES.items()
        }
        missing_fonts = [
            path.name for path in font_paths.values() if not path.is_file()
        ]
        if missing_fonts:
            raise ValueError(
                "PDF source contains high-density UTF-8 replacement bytes and "
                "cannot be rendered. Configure PDF_GLYPH_RECOVERY_FONT_DIR "
                "with compatible fonts: " + ", ".join(missing_fonts)
            )
        try:
            glyph_maps = {
                family: _load_glyph_unicode_map(
                    str(path),
                    path.stat().st_mtime_ns,
                )
                for family, path in font_paths.items()
            }
        except Exception as exc:
            raise ValueError(
                "PDF glyph recovery fonts could not be loaded: "
                f"{type(exc).__name__}"
            ) from exc

        import fitz

        document = fitz.open(source_path)
        try:
            sections: list[str] = []
            mapped_chars = 0
            eligible_chars = 0
            unmapped_codepoints: set[int] = set()
            for page_number, page in enumerate(document, start=1):
                lines: list[str] = []
                page_dict = page.get_text("dict")
                for block in page_dict.get("blocks", []):
                    if block.get("type") != 0:
                        continue
                    for line in block.get("lines", []):
                        line_parts: list[str] = []
                        for span in line.get("spans", []):
                            font_name = str(span.get("font") or "")
                            family = _glyph_font_family(font_name)
                            glyph_map = glyph_maps.get(
                                family or "default",
                                glyph_maps["default"],
                            )
                            decoded, mapped, eligible, unmapped = (
                                _decode_glyph_span(
                                    str(span.get("text") or ""),
                                    font_name,
                                    glyph_map,
                                )
                            )
                            line_parts.append(decoded)
                            mapped_chars += mapped
                            eligible_chars += eligible
                            unmapped_codepoints.update(unmapped)
                        line_text = "".join(line_parts).strip()
                        if line_text:
                            lines.append(line_text)
                page_text = "\n".join(lines)
                if page_text:
                    sections.append(f"## 第 {page_number} 页\n\n{page_text}")
            coverage = mapped_chars / eligible_chars if eligible_chars else 0.0
            if not sections or coverage < 0.90:
                raise ValueError(
                    "PDF glyph recovery coverage is insufficient: "
                    f"{coverage:.2%}"
                )
            return ParsedDocument(
                text="\n\n".join(sections),
                title=source_path.name,
                metadata={
                    "parser": "pymupdf",
                    "structure_source": "glyph_cmap_recovery",
                    "page_count": int(document.page_count),
                    "mineru_page_count": 0,
                    "mineru_images": [],
                    "source_corruption": {
                        "type": "utf8_replacement_bytes",
                        **corruption,
                        "visual_assets_recoverable": False,
                    },
                    "glyph_recovery": {
                        "status": "completed",
                        "font_names": sorted(
                            path.name for path in font_paths.values()
                        ),
                        "mapped_chars": mapped_chars,
                        "eligible_chars": eligible_chars,
                        "coverage": round(coverage, 6),
                        "unmapped_codepoints": [
                            f"U+{codepoint:04X}"
                            for codepoint in sorted(unmapped_codepoints)[:32]
                        ],
                    },
                },
            )
        finally:
            document.close()



    def _fallback_pymupdf(self, file_path: str, content_type: str) -> ParsedDocument:
        """Extract text from PDF using PyMuPDF (fitz)."""
        import fitz
        try:
            doc = fitz.open(file_path)
            pages: list[str] = []
            for page in doc:
                text = page.get_text()
                if text.strip():
                    pages.append(text.strip())
            doc.close()
            full = "\n\n".join(pages)
            if full.strip():
                return ParsedDocument(text=full, title=Path(file_path).name)
            return ParsedDocument(
                text=f"# {Path(file_path).name}\n\nPDF 文件无可提取文本。",
                title=Path(file_path).name,
            )
        except Exception as e:
            return ParsedDocument(
                text=f"# 解析失败\n\n{Path(file_path).name} 解析错误: {e}",
                title=Path(file_path).name,
            )

    def _collect_output(self, output_dir: str, file_path: str) -> ParsedDocument:
        """Preserve MinerU Markdown and images before its temp tree is removed."""
        root = Path(output_dir)
        md_files = sorted(root.rglob("*.md"))
        parts: list[str] = []
        assets: dict[str, dict[str, Any]] = {}
        for md_file in md_files:
            try:
                text = md_file.read_text(encoding="utf-8", errors="ignore")
                if text.strip():
                    self._collect_markdown_assets(root, md_file, text, assets)
                    cleaned = self._clean_markdown_text(text)
                    if cleaned:
                        parts.append(cleaned)
            except Exception:
                continue

        content_list = self._find_content_list(root)
        if content_list is not None:
            try:
                raw = json.loads(content_list.read_text(encoding="utf-8"))
                self._collect_content_list_assets(
                    root,
                    content_list,
                    self._flatten_content_items(raw),
                    assets,
                )
            except (OSError, json.JSONDecodeError, TypeError, ValueError):
                pass

        # MinerU output schemas differ across versions. Preserve every raster
        # as a fallback even when JSON or Markdown contains no usable reference.
        for source in sorted(root.rglob("*")):
            if source.is_file() and source.suffix.lower() in _IMAGE_SUFFIXES:
                self._merge_asset(
                    assets,
                    source,
                    reference=source.relative_to(root).as_posix(),
                )

        source_path = Path(file_path)
        persisted_assets = self._persist_assets(root, source_path, assets)
        markdown = "\n\n".join(parts)
        mineru_text_fallback = False
        if not markdown.strip():
            source_text = self._source_page_text(source_path)
            if source_text:
                markdown = source_text
                mineru_text_fallback = True
            elif persisted_assets:
                markdown = (
                    f"# {source_path.name}\n\n"
                    f"MinerU 提取了 {len(persisted_assets)} 张图片，"
                    "图片内容由视觉模型补充。"
                )
        page_numbers = [
            int(asset["page_number"])
            for asset in persisted_assets
            if asset.get("page_number")
        ]
        mineru_page_count = max(page_numbers, default=0)
        source_page_count = self._source_page_count(Path(file_path))
        return ParsedDocument(
            text=markdown,
            title=Path(file_path).name,
            metadata={
                "parser": "mineru",
                "structure_source": (
                    "pymupdf+images"
                    if mineru_text_fallback and persisted_assets
                    else "pymupdf"
                    if mineru_text_fallback
                    else "markdown+images"
                    if persisted_assets
                    else "markdown"
                ),
                "mineru_text_fallback": mineru_text_fallback,
                "page_count": source_page_count or mineru_page_count,
                "mineru_page_count": mineru_page_count,
                "mineru_images": persisted_assets,
            },
        )

    def _collect_markdown(self, output_dir: str, _filename: str = "") -> str:
        """Compatibility helper for tools that only need MinerU Markdown."""
        root = Path(output_dir)
        parts: list[str] = []
        for md_file in sorted(root.rglob("*.md")):
            try:
                text = md_file.read_text(encoding="utf-8", errors="ignore")
            except OSError:
                continue
            if text.strip():
                cleaned = self._clean_markdown_text(text)
                if cleaned:
                    parts.append(cleaned)
        return "\n\n".join(parts)

    @staticmethod
    def _clean_markdown_text(text: str) -> str:
        def replace_image(match: re.Match[str]) -> str:
            alt_text = match.group(1).strip()
            return f"\n\n{alt_text}\n\n" if alt_text else "\n"

        return _MARKDOWN_IMAGE_RE.sub(replace_image, text).strip()

    @staticmethod
    def _source_page_text(file_path: Path) -> str:
        try:
            import fitz

            document = fitz.open(file_path)
            try:
                sections: list[str] = []
                for page_number, page in enumerate(document, start=1):
                    text = page.get_text().strip()
                    if text:
                        sections.append(f"## 第 {page_number} 页\n\n{text}")
                return "\n\n".join(sections)
            finally:
                document.close()
        except Exception:
            return ""

    @staticmethod
    def _source_page_count(file_path: Path) -> int:
        if file_path.suffix.casefold() != ".pdf":
            return 1
        try:
            import fitz

            document = fitz.open(file_path)
            try:
                return int(document.page_count)
            finally:
                document.close()
        except Exception:
            return 0

    @staticmethod
    def _find_content_list(root: Path) -> Path | None:
        candidates = sorted(root.rglob("*_content_list_v2.json"))
        if candidates:
            return candidates[0]
        candidates = sorted(root.rglob("*_content_list.json"))
        return candidates[0] if candidates else None

    @classmethod
    def _flatten_content_items(cls, value: Any) -> list[dict[str, Any]]:
        if isinstance(value, list):
            return [
                item
                for child in value
                for item in cls._flatten_content_items(child)
            ]
        if not isinstance(value, dict):
            return []
        if "type" in value:
            return [value]
        return [
            item
            for child in value.values()
            for item in cls._flatten_content_items(child)
        ]

    def _collect_content_list_assets(
        self,
        root: Path,
        content_list: Path,
        items: list[dict[str, Any]],
        assets: dict[str, dict[str, Any]],
    ) -> None:
        for index, item in enumerate(items):
            content = item.get("content")
            body = content if isinstance(content, dict) else item
            image_ref = self._first_text(
                body.get("img_path"),
                body.get("image_path"),
                body.get("path"),
                item.get("img_path"),
                item.get("image_path"),
            )
            item_type = str(item.get("type") or "").casefold()
            if not image_ref or item_type not in {"image", "figure", "chart"}:
                continue
            source = self._resolve_asset(content_list.parent, image_ref, root)
            if source is None:
                continue
            caption = self._join_text(
                body.get("caption"),
                body.get("image_caption"),
                body.get("image_footnote"),
                item.get("caption"),
                item.get("image_caption"),
                item.get("image_footnote"),
            )
            page_number = self._page_number(item, body)
            neighbors: list[str] = []
            for neighbor in items[max(0, index - 2) : index + 3]:
                if neighbor is item:
                    continue
                neighbor_content = neighbor.get("content")
                neighbor_body = (
                    neighbor_content
                    if isinstance(neighbor_content, dict)
                    else neighbor
                )
                neighbor_page = self._page_number(neighbor, neighbor_body)
                if page_number and neighbor_page and neighbor_page != page_number:
                    continue
                text = self._content_item_text(neighbor, neighbor_body)
                if text:
                    neighbors.append(text)
            self._merge_asset(
                assets,
                source,
                reference=image_ref,
                page_number=page_number,
                caption=caption,
                context="\n".join(neighbors),
            )

    def _collect_markdown_assets(
        self,
        root: Path,
        markdown_file: Path,
        text: str,
        assets: dict[str, dict[str, Any]],
    ) -> None:
        for match in _MARKDOWN_IMAGE_RE.finditer(text):
            alt_text, raw_target = match.groups()
            reference = self._markdown_target(raw_target)
            source = self._resolve_asset(markdown_file.parent, reference, root)
            if source is None:
                continue
            self._merge_asset(
                assets,
                source,
                reference=reference,
                caption=alt_text.strip(),
                context=self._markdown_context(text, match.start(), match.end()),
            )

    @staticmethod
    def _markdown_target(raw_target: str) -> str:
        target = unquote(raw_target.strip())
        if target.startswith("<") and ">" in target:
            return target[1 : target.find(">")].strip()
        return target.split(maxsplit=1)[0].strip("'\"")

    @staticmethod
    def _markdown_context(text: str, start: int, end: int) -> str:
        before = text[max(0, start - 1200) : start]
        after = text[end : end + 1200]
        heading = ""
        for line in reversed(before.splitlines()):
            if line.lstrip().startswith("#"):
                heading = line.strip()
                break
        before = _MARKDOWN_IMAGE_RE.sub("", before).strip()
        after = _MARKDOWN_IMAGE_RE.sub("", after).strip()
        return "\n".join(
            part for part in (heading, before[-800:], after[:800]) if part
        )[:2400]

    @staticmethod
    def _resolve_asset(base: Path, reference: str, root: Path) -> Path | None:
        if not reference:
            return None
        root_resolved = root.resolve()
        raw = Path(reference)
        candidate = raw.resolve() if raw.is_absolute() else (base / raw).resolve()
        try:
            candidate.relative_to(root_resolved)
        except ValueError:
            candidate = root_resolved / raw.name
        if candidate.is_file() and candidate.suffix.lower() in _IMAGE_SUFFIXES:
            return candidate
        matches = [
            path
            for path in root.rglob(raw.name)
            if path.is_file() and path.suffix.lower() in _IMAGE_SUFFIXES
        ]
        return matches[0] if matches else None

    @staticmethod
    def _merge_asset(
        assets: dict[str, dict[str, Any]],
        source: Path,
        *,
        reference: str,
        page_number: int | None = None,
        caption: str = "",
        context: str = "",
    ) -> None:
        key = str(source.resolve())
        current = assets.setdefault(
            key,
            {
                "source_path": key,
                "reference": reference,
                "page_number": page_number,
                "caption": "",
                "context": "",
            },
        )
        if page_number and not current.get("page_number"):
            current["page_number"] = page_number
        if caption and caption not in current["caption"]:
            current["caption"] = "\n".join(
                part for part in (current["caption"], caption) if part
            )[:2000]
        if context and context not in current["context"]:
            current["context"] = "\n".join(
                part for part in (current["context"], context) if part
            )[:6000]

    def _persist_assets(
        self,
        root: Path,
        file_path: Path,
        assets: dict[str, dict[str, Any]],
    ) -> list[dict[str, Any]]:
        if not assets:
            return []
        safe_stem = re.sub(
            r"[^0-9A-Za-z._-]+", "-", file_path.stem
        ).strip("-_")
        safe_stem = safe_stem[:72] or "document"
        source_key = sha256(
            str(file_path.resolve()).encode("utf-8")
        ).hexdigest()[:12]
        target_dir = (
            Path(get_settings().parsed_storage_dir)
            / "mineru-images"
            / f"{safe_stem}-{source_key}"
        )
        target_dir.mkdir(parents=True, exist_ok=True)

        persisted: list[dict[str, Any]] = []
        for value in assets.values():
            source = Path(value["source_path"])
            try:
                relative = source.relative_to(root).as_posix()
            except ValueError:
                relative = source.name
            prefix = sha256(relative.encode("utf-8")).hexdigest()[:12]
            target = target_dir / f"{prefix}-{source.name}"
            try:
                shutil.copy2(source, target)
            except OSError:
                continue
            mime_type = mimetypes.guess_type(target.name)[0] or "image/jpeg"
            persisted.append(
                {
                    "path": str(target),
                    "reference": value.get("reference") or relative,
                    "page_number": value.get("page_number"),
                    "caption": value.get("caption") or "",
                    "context": value.get("context") or "",
                    "mime_type": mime_type,
                }
            )
        return sorted(
            persisted,
            key=lambda item: (
                item.get("page_number") or 10**9,
                str(item.get("reference") or ""),
            ),
        )

    @staticmethod
    def _first_text(*values: Any) -> str:
        for value in values:
            if isinstance(value, str) and value.strip():
                return value.strip()
        return ""

    @classmethod
    def _join_text(cls, *values: Any) -> str:
        result: list[str] = []

        def append(value: Any) -> None:
            if isinstance(value, str) and value.strip():
                result.append(value.strip())
            elif isinstance(value, list):
                for item in value:
                    append(item)

        for value in values:
            append(value)
        return "\n".join(dict.fromkeys(result))[:2000]

    @classmethod
    def _content_item_text(
        cls,
        item: dict[str, Any],
        body: dict[str, Any],
    ) -> str:
        return cls._join_text(
            body.get("text"),
            body.get("content"),
            body.get("title"),
            body.get("caption"),
            body.get("table_caption"),
            item.get("text"),
            item.get("text_body"),
        )[:1200]

    @staticmethod
    def _page_number(item: dict[str, Any], body: dict[str, Any]) -> int | None:
        for source in (body, item):
            if source.get("page_idx") is not None:
                try:
                    return int(source["page_idx"]) + 1
                except (TypeError, ValueError):
                    pass
            if source.get("page") is not None:
                try:
                    value = int(source["page"])
                    return value if value >= 1 else value + 1
                except (TypeError, ValueError):
                    pass
        return None


def register(registry, _key_fn) -> None:
    for ct in MineruParser.content_types:
        registry.register(ct, MineruParser)
