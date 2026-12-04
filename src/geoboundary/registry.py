"""数据集级 source registry：随包分发，资源与 fetch 分发共用同一份。"""

from __future__ import annotations

from importlib.resources import files
from pathlib import Path

from .models import BoundarySource, SourceRegistry

REGISTRY_RESOURCE = ("geoboundary", "data/sources.json")


def load_registry(path: str | Path | None = None) -> SourceRegistry:
    if path is None:
        text = files(REGISTRY_RESOURCE[0]).joinpath(REGISTRY_RESOURCE[1]).read_text(
            encoding="utf-8"
        )
    else:
        text = Path(path).expanduser().read_text(encoding="utf-8")
    return SourceRegistry.model_validate_json(text)


def find_source(registry: SourceRegistry, source_id: str) -> BoundarySource | None:
    for entry in registry.sources:
        if entry.id == source_id:
            return entry
    return None


def active_source_ids(registry: SourceRegistry) -> list[str]:
    return [entry.id for entry in registry.sources if entry.status == "active"]


__all__ = ["REGISTRY_RESOURCE", "active_source_ids", "find_source", "load_registry"]
