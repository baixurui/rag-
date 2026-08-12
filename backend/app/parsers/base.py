from __future__ import annotations

from dataclasses import dataclass, field
from typing import Protocol, runtime_checkable


@dataclass
class ParsedDocument:
    text: str
    title: str = ""
    metadata: dict = field(default_factory=dict)


@runtime_checkable
class Parser(Protocol):
    def parse(self, file_path: str, content_type: str) -> ParsedDocument: ...

    @staticmethod
    def content_types() -> frozenset[str]: ...
