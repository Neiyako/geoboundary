"""区域解析：M0 仅支持 geoBoundaries 的 ISO3 与国家名。"""

from __future__ import annotations

from .models import RegionCandidate, ResolveResult, ResolveStatus
from .sources.geoboundaries import CATALOG_URL, Catalog, normalize_adm


def resolve_region(
    query: str,
    *,
    catalog: Catalog,
    level_hint: str | None = None,
    country_hint: str | None = None,
) -> ResolveResult:
    text = query.strip()
    if not text:
        return ResolveResult(
            status=ResolveStatus.NOT_FOUND,
            query=query,
            message="查询为空",
        )

    names = catalog.country_names()
    matched = _match_countries(text, names)
    if not matched:
        return ResolveResult(
            status=ResolveStatus.NOT_FOUND,
            query=query,
            message=(
                "geoBoundaries catalog 未匹配到国家；"
                "M0 仅解析国家（ISO3 或名称）"
            ),
        )

    if country_hint:
        hinted = _match_countries(country_hint, names)
        if hinted:
            matched &= hinted
        if not matched:
            return ResolveResult(
                status=ResolveStatus.NOT_FOUND,
                query=query,
                message=f"country_hint={country_hint!r} 与查询候选不匹配",
            )

    normalized_level: str | None = None
    if level_hint:
        normalized_level = normalize_adm(level_hint)
        matched = {iso3 for iso3 in matched if normalized_level in catalog.levels_for(iso3)}
        if not matched:
            return ResolveResult(
                status=ResolveStatus.NOT_FOUND,
                query=query,
                message=f"候选国家没有 {normalized_level} 级别的数据",
            )

    candidates = [
        _candidate(iso3, names[iso3], catalog, normalized_level)
        for iso3 in sorted(matched)
    ]
    if len(candidates) == 1:
        return ResolveResult(
            status=ResolveStatus.RESOLVED,
            query=query,
            candidates=candidates,
        )
    return ResolveResult(
        status=ResolveStatus.AMBIGUOUS,
        query=query,
        candidates=candidates,
        message=(
            "多个国家匹配；请让用户确认一个候选，"
            "再用其 iso3 调用 fetch_boundary"
        ),
    )


def _match_countries(text: str, names: dict[str, str]) -> set[str]:
    upper = text.strip().upper()
    if len(upper) == 3 and upper in names:
        return {upper}
    folded = text.strip().casefold()
    exact = {iso3 for iso3, name in names.items() if name.casefold() == folded}
    if exact:
        return exact
    return {iso3 for iso3, name in names.items() if folded in name.casefold()}


def _candidate(
    iso3: str,
    name: str,
    catalog: Catalog,
    level_hint: str | None,
) -> RegionCandidate:
    levels = catalog.levels_for(iso3)
    keys = [entry.key for entry in catalog.entries_for(iso3)][:3]
    definition_note = f"geoBoundaries 国家候选；可用层级：{', '.join(levels)}"
    if level_hint:
        definition_note += f"；已按 {level_hint} 过滤"
    return RegionCandidate(
        name=name,
        level="country",
        iso3=iso3,
        source="geoboundaries",
        id=iso3,
        path=f"geoboundaries/{iso3}",
        definition_note=definition_note,
        evidence=[f"catalog: {CATALOG_URL}", f"entries: {', '.join(keys)}"],
    )


__all__ = ["resolve_region"]
