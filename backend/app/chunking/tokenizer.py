from __future__ import annotations

from functools import lru_cache
from pathlib import Path
from typing import Protocol

from tokenizers import Tokenizer


class TokenCodec(Protocol):
    """Minimal tokenizer contract used by chunkers and unit tests."""

    def count(self, text: str) -> int: ...

    def split(self, text: str, max_tokens: int) -> list[str]: ...


class BgeTokenCodec:
    """Token counting and lossless hard splitting with the BGE tokenizer."""

    def __init__(self, tokenizer_path: str) -> None:
        path = Path(tokenizer_path).expanduser().resolve()
        if not path.is_file():
            raise RuntimeError(f"Chunk tokenizer does not exist: {path}")
        self.path = path
        self._tokenizer = _load_tokenizer(str(path))

    def count(self, text: str) -> int:
        if not text:
            return 0
        return len(self._encode(text).ids)

    def split(self, text: str, max_tokens: int) -> list[str]:
        """Split at tokenizer offsets while preserving the original text order."""
        if max_tokens < 1:
            raise ValueError("max_tokens must be positive")
        remaining = text.strip()
        parts: list[str] = []
        while remaining:
            encoding = self._encode(remaining)
            if len(encoding.ids) <= max_tokens:
                parts.append(remaining)
                break

            offsets = encoding.offsets[:max_tokens]
            end = max((offset_end for _offset_start, offset_end in offsets), default=0)
            if end <= 0:
                raise RuntimeError("Tokenizer returned unusable offsets for hard splitting")

            part = remaining[:end].strip()
            # Token offsets can share a character boundary. Re-encoding that
            # substring may therefore contain one more token than the slice.
            while part and len(self._encode(part).ids) > max_tokens:
                end -= 1
                part = remaining[:end].strip()
            if not part:
                raise RuntimeError("Tokenizer could not make progress while hard splitting")
            parts.append(part)
            remaining = remaining[end:].strip()
        return parts

    def _encode(self, text: str):
        return self._tokenizer.encode(text, add_special_tokens=False)


@lru_cache(maxsize=4)
def _load_tokenizer(path: str) -> Tokenizer:
    return Tokenizer.from_file(path)
