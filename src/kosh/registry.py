"""Plugin registries: the expandability spine.

    Source -> Extractor -> Tokenizer -> Indexer -> Store -> Query -> Ranker -> Snippets

Each stage that can vary has a registry. A plugin registers itself with a
decorator and the engine looks it up by name, so adding a new file format,
ranking model or storage engine never touches the core:

    @extractors.register(".rtf", label="Rich Text")
    def extract_rtf(path, data): ...
"""
from __future__ import annotations

from typing import Any, Callable, Dict, List, Optional


class Registry:
    def __init__(self, kind: str) -> None:
        self.kind = kind
        self._items: Dict[str, Any] = {}
        self._meta: Dict[str, Dict[str, Any]] = {}

    def register(self, *names: str, **meta: Any) -> Callable[[Any], Any]:
        def deco(obj: Any) -> Any:
            for name in names:
                self._items[name.lower()] = obj
                self._meta[name.lower()] = dict(meta)
            return obj
        return deco

    def add(self, name: str, obj: Any, **meta: Any) -> None:
        self._items[name.lower()] = obj
        self._meta[name.lower()] = dict(meta)

    def get(self, name: str) -> Optional[Any]:
        return self._items.get(name.lower())

    def __contains__(self, name: str) -> bool:
        return name.lower() in self._items

    def names(self) -> List[str]:
        return sorted(self._items)

    def describe(self) -> List[Dict[str, Any]]:
        """Machine-readable list for the UI and pitch mode: what is live, what is planned."""
        out = []
        for name in self.names():
            meta = dict(self._meta.get(name, {}))
            meta.setdefault("status", "live")
            meta["name"] = name
            out.append(meta)
        return out


sources = Registry("source")
extractors = Registry("extractor")
rankers = Registry("ranker")
stores = Registry("store")


def plugin_overview() -> Dict[str, List[Dict[str, Any]]]:
    # Import side-effect modules so everything has registered itself.
    from . import extractors as _e  # noqa: F401
    from . import rank as _r  # noqa: F401
    from . import sources as _s  # noqa: F401
    from . import store as _st  # noqa: F401
    return {
        "sources": sources.describe(),
        "extractors": extractors.describe(),
        "rankers": rankers.describe(),
        "stores": stores.describe(),
    }
