"""自然区域注册表：只返回策展定义与来源，绝不生成或推断多边形。"""

from __future__ import annotations

import re
from importlib.resources import files
from pathlib import Path

from .models import (
    NaturalRegionDefinition,
    NaturalRegionRegistry,
    RegionCandidate,
)

RESOURCE = ("geoboundary", "data/natural_regions.json")
SOURCE_ID = "natural-regions"


def load_natural_regions(path: str | Path | None = None) -> NaturalRegionRegistry:
    if path is None:
        text = files(RESOURCE[0]).joinpath(RESOURCE[1]).read_text(encoding="utf-8")
    else:
        text = Path(path).expanduser().read_text(encoding="utf-8")
    return NaturalRegionRegistry.model_validate_json(text)


def match_natural_regions(
    query: str,
    *,
    registry: NaturalRegionRegistry | None = None,
) -> list[RegionCandidate]:
    text = query.strip().casefold()
    if not text:
        return []
    active = registry or load_natural_regions()
    exact = [region for region in active.regions if _exact_match(text, region)]
    matches = exact or [
        region for region in active.regions if _substring_match(text, region)
    ]
    return [_candidate(region) for region in matches]


def _exact_match(text: str, region: NaturalRegionDefinition) -> bool:
    names = [region.name, *region.aliases]
    return any(text == name.casefold() for name in names)


def _substring_match(text: str, region: NaturalRegionDefinition) -> bool:
    names = [region.name, *region.aliases]
    for name in names:
        folded = name.casefold()
        if _has_cjk(folded):
            if len(folded) >= 2 and (folded in text or text in folded):
                return True
            continue
        if len(folded) < 3:
            continue
        pattern = rf"(?<![a-z]){re.escape(folded)}(?![a-z])"
        if re.search(pattern, text):
            return True
    return False


def _has_cjk(value: str) -> bool:
    return any("一" <= char <= "鿿" for char in value)


def _candidate(region: NaturalRegionDefinition) -> RegionCandidate:
    source_note = f"{region.source}（{region.source_version}）"
    note = (
        f"自然区域（{region.kind}）策展定义：{region.definition} "
        f"来源：{source_note}。仅有文字定义，没有单一权威几何。"
    )
    evidence = [f"source: {region.source_url}", f"version: {region.source_version}"]
    if region.authority:
        evidence.append(f"authority: {region.authority}")
    if region.notes:
        evidence.append(region.notes)
    return RegionCandidate(
        name=region.name,
        level="natural_region",
        parent=region.kind,
        source=SOURCE_ID,
        id=region.id,
        bbox=None,
        definition_note=note,
        fetchable=False,
        evidence=evidence,
    )


__all__ = ["RESOURCE", "SOURCE_ID", "load_natural_regions", "match_natural_regions"]
