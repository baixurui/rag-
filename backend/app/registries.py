from __future__ import annotations

import importlib
import pkgutil
from collections.abc import Callable
from typing import Any


class Registry:
    def __init__(self) -> None:
        self._items: dict[str, Any] = {}

    def register(self, key: str, factory: Any) -> None:
        self._items[key] = factory

    def get(self, key: str, default: Any = None) -> Any:
        return self._items.get(key, default)

    def keys(self):
        return self._items.keys()

    def __contains__(self, key: str) -> bool:
        return key in self._items


parser_registry = Registry()
llm_registry = Registry()
vector_store_registry = Registry()
chunker_registry = Registry()


def _discover(package_path: str, registry: Registry, key_fn: Callable[[Any], str], multi: bool = False) -> None:
    try:
        package = importlib.import_module(package_path)
    except ModuleNotFoundError:
        return

    for _, name, is_pkg in pkgutil.iter_modules(package.__path__, package.__name__ + "."):
        if name.startswith("_"):
            continue
        try:
            mod = importlib.import_module(name)
        except ImportError:
            continue
        if hasattr(mod, "register"):
            mod.register(registry, key_fn)


def _discover_module(module_path: str, registry: Registry, key_fn: Callable[[Any], str]) -> None:
    try:
        mod = importlib.import_module(module_path)
    except ModuleNotFoundError:
        return
    if hasattr(mod, "register"):
        mod.register(registry, key_fn)


def discover_all() -> None:
    _discover("app.parsers", parser_registry, lambda p: p.content_types())
    _discover_module("app.clients.llm_client", llm_registry, lambda c: c.backend_name())
    _discover("app.vector_stores", vector_store_registry, lambda v: v.store_name())
    _discover("app.chunking", chunker_registry, lambda c: c.name)
