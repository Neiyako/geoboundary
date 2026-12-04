"""区域解析：合并 pycountry、geoBoundaries、wkls（Overture）、OSM 与自然区域候选。

协议：resolved | ambiguous(candidates) | not_found。任何多候选情况都必须让用户确认，
不得静默选择第一个；自然区域只返回策展定义，不生成多边形。
"""

from __future__ import annotations

from collections.abc import Sequence

from .countries import (
    country_by_iso2,
    country_by_iso3,
    iso3_for_iso2,
    match_countries,
)
from .errors import OptionalDependencyError
from .models import NaturalRegionRegistry, RegionCandidate, ResolveResult, ResolveStatus
from .natural_regions import match_natural_regions
from .sources.geoboundaries import CATALOG_URL, Catalog, normalize_adm

NATURAL_SOURCE = "natural-regions"
WKLS_SOURCE = "wkls"
OSM_SOURCE = "osm"

_LEVEL_TO_ADM = {
    "country": "ADM0",
    "dependency": "ADM0",
    "region": "ADM1",
    "county": "ADM2",
    "localadmin": "ADM2",
    "locality": "ADM2",
}


def resolve_region(
    query: str,
    *,
    catalog: Catalog | None = None,
    level_hint: str | None = None,
    country_hint: str | None = None,
    natural_regions: NaturalRegionRegistry | None = None,
    wkls: object | None = None,
    osm: object | None = None,
    include_wkls: bool = True,
    include_osm: bool = False,
    include_natural_regions: bool = True,
) -> ResolveResult:
    text = query.strip()
    if not text:
        return ResolveResult(
            status=ResolveStatus.NOT_FOUND,
            query=query,
            message="查询为空",
        )

    normalized_level: str | None = None
    if level_hint:
        normalized_level = normalize_adm(level_hint)

    warnings: list[str] = []
    sources_queried: list[str] = []
    candidates: list[RegionCandidate] = []

    natural_candidates: list[RegionCandidate] = []
    if include_natural_regions:
        sources_queried.append(NATURAL_SOURCE)
        natural_candidates = match_natural_regions(text, registry=natural_regions)
        candidates.extend(natural_candidates)

    sources_queried.append("pycountry")
    pycountry_candidates = match_countries(text)

    catalog_candidates: list[RegionCandidate] = []
    if catalog is not None:
        sources_queried.append("geoboundaries")
        catalog_candidates = _catalog_candidates(text, catalog, normalized_level)
        sources_queried.extend(
            candidate.source for candidate in catalog_candidates
            if candidate.source not in sources_queried
        )

    country_map: dict[str, RegionCandidate] = {}
    for candidate in catalog_candidates:
        if candidate.iso3:
            country_map[candidate.iso3] = candidate
    for candidate in pycountry_candidates:
        if candidate.iso3 and candidate.iso3 in country_map:
            country_map[candidate.iso3] = _enrich(country_map[candidate.iso3], candidate)
        elif candidate.iso3:
            country_map[candidate.iso3] = candidate

    if include_wkls:
        rows, note = _query_wkls(text, wkls)
        if note:
            warnings.append(note)
        if rows is not None:
            sources_queried.append(WKLS_SOURCE)
            for candidate in rows:
                iso3 = candidate.iso3 or iso3_for_iso2(candidate.iso2)
                if candidate.level in {"country", "dependency"} and iso3 in country_map:
                    country_map[iso3] = _enrich(country_map[iso3], candidate)
                else:
                    candidates.append(candidate)

    if include_osm:
        rows, note = _query_osm(text, osm)
        if note:
            warnings.append(note)
        if rows is not None:
            sources_queried.append(OSM_SOURCE)
            candidates.extend(rows)

    candidates = [*country_map.values(), *candidates]

    if country_hint:
        hint = _resolve_country_hint(country_hint, catalog)
        if hint is None:
            return ResolveResult(
                status=ResolveStatus.NOT_FOUND,
                query=query,
                sources_queried=_unique(sources_queried),
                warnings=warnings,
                message=f"country_hint={country_hint!r} 无法解析为国家",
            )
        candidates = [
            candidate
            for candidate in candidates
            if candidate.iso3 == hint or candidate.iso2 == country_hint.strip().upper()
        ]

    if normalized_level:
        candidates = _filter_by_level(candidates, normalized_level)

    candidates = _dedupe(candidates)

    if not candidates:
        return ResolveResult(
            status=ResolveStatus.NOT_FOUND,
            query=query,
            sources_queried=_unique(sources_queried),
            warnings=warnings,
            message=(
                "已查询 "
                + ", ".join(_unique(sources_queried))
                + "，未匹配到区域；可尝试 ISO3、英文名或更具体的名称"
            ),
        )

    if len(candidates) == 1 and not natural_candidates:
        return ResolveResult(
            status=ResolveStatus.RESOLVED,
            query=query,
            candidates=candidates,
            sources_queried=_unique(sources_queried),
            warnings=warnings,
        )

    if natural_candidates:
        message = (
            "自然区域只有策展定义与来源，没有单一权威几何；"
            "请确认定义后再决定是否寻找外部数据集，系统不会生成多边形"
        )
    else:
        message = (
            f"命中 {len(candidates)} 个候选；请让用户确认一个候选，"
            "再用其 path/id 获取几何，不得静默选择第一个"
        )
    return ResolveResult(
        status=ResolveStatus.AMBIGUOUS,
        query=query,
        candidates=candidates,
        sources_queried=_unique(sources_queried),
        warnings=warnings,
        message=message,
    )


def _catalog_candidates(
    text: str,
    catalog: Catalog,
    normalized_level: str | None,
) -> list[RegionCandidate]:
    names = catalog.country_names()
    matched = _match_countries(text, names)
    if not matched:
        return []
    if normalized_level:
        matched = {
            iso3 for iso3 in matched if normalized_level in catalog.levels_for(iso3)
        }
    return [
        _catalog_candidate(iso3, names[iso3], catalog, normalized_level)
        for iso3 in sorted(matched)
    ]


def _match_countries(text: str, names: dict[str, str]) -> set[str]:
    upper = text.strip().upper()
    if len(upper) == 3 and upper in names:
        return {upper}
    folded = text.strip().casefold()
    exact = {iso3 for iso3, name in names.items() if name.casefold() == folded}
    if exact:
        return exact
    return {iso3 for iso3, name in names.items() if folded in name.casefold()}


def _catalog_candidate(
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
    country = country_by_iso3(iso3)
    return RegionCandidate(
        name=name,
        level="country",
        iso3=iso3,
        iso2=country.iso2 if country else None,
        source="geoboundaries",
        id=iso3,
        path=f"geoboundaries/{iso3}",
        definition_note=definition_note,
        fetchable=True,
        evidence=[f"catalog: {CATALOG_URL}", f"entries: {', '.join(keys)}"],
    )


def _enrich(primary: RegionCandidate, extra: RegionCandidate) -> RegionCandidate:
    evidence = [*primary.evidence]
    for item in extra.evidence:
        if item not in evidence:
            evidence.append(item)
    note = primary.definition_note
    if extra.definition_note:
        note = f"{note}；{extra.definition_note}" if note else extra.definition_note
    return primary.model_copy(
        update={
            "iso2": primary.iso2 or extra.iso2,
            "evidence": evidence,
            "definition_note": note,
        }
    )


def _query_wkls(
    query: str, resolver: object | None
) -> tuple[list[RegionCandidate] | None, str | None]:
    if resolver is None:
        try:
            from .sources.wkls import WklsSource
        except OptionalDependencyError as exc:
            return None, f"{exc.message}；已跳过 Overture 候选"
        resolver = WklsSource()
    try:
        return list(resolver.resolve(query)), None  # type: ignore[attr-defined]
    except OptionalDependencyError as exc:
        return None, f"{exc.message}；已跳过 Overture 候选"
    except Exception as exc:  # 外部查询失败不应吞掉其他来源的候选
        return None, f"wkls 解析失败，已跳过 Overture 候选：{exc}"


def _query_osm(
    query: str, resolver: object | None
) -> tuple[list[RegionCandidate] | None, str | None]:
    if resolver is None:
        try:
            from .sources.osm import OsmSource
        except OptionalDependencyError as exc:
            return None, f"{exc.message}；已跳过 OSM 候选"
        resolver = OsmSource()
    try:
        return list(resolver.resolve(query)), None  # type: ignore[attr-defined]
    except OptionalDependencyError as exc:
        return None, f"{exc.message}；已跳过 OSM 候选"
    except Exception as exc:
        return None, f"OSM 解析失败，已跳过候选：{exc}"


def _resolve_country_hint(hint: str, catalog: Catalog | None) -> str | None:
    text = hint.strip()
    if not text:
        return None
    upper = text.upper()
    if len(upper) == 3:
        return upper
    if len(upper) == 2:
        return iso3_for_iso2(upper)
    if catalog is not None:
        matched = _match_countries(text, catalog.country_names())
        if len(matched) == 1:
            return next(iter(matched))
    country = country_by_iso3(text) or country_by_iso2(text)
    if country is not None:
        return country.iso3
    matches = match_countries(text)
    if len(matches) == 1:
        return matches[0].iso3
    return None


def _filter_by_level(
    candidates: Sequence[RegionCandidate], normalized_level: str
) -> list[RegionCandidate]:
    filtered: list[RegionCandidate] = []
    for candidate in candidates:
        if candidate.source == "geoboundaries":
            # catalog 候选已按 levels_for 过滤，level 字段表示国家而非数据层级。
            filtered.append(candidate)
            continue
        if candidate.level == "natural_region":
            continue
        expected = _LEVEL_TO_ADM.get(candidate.level or "")
        if expected is not None and expected != normalized_level:
            continue
        if (
            expected is None
            and candidate.source == "pycountry"
            and normalized_level != "ADM0"
        ):
            continue
        filtered.append(candidate)
    return filtered


def _dedupe(candidates: Sequence[RegionCandidate]) -> list[RegionCandidate]:
    seen: set[tuple[str, str | None, str | None]] = set()
    unique: list[RegionCandidate] = []
    for candidate in candidates:
        key = (candidate.source, candidate.id, candidate.path)
        if key in seen:
            continue
        seen.add(key)
        unique.append(candidate)
    return unique


def _unique(values: Sequence[str]) -> list[str]:
    seen: set[str] = set()
    result: list[str] = []
    for value in values:
        if value not in seen:
            seen.add(value)
            result.append(value)
    return result


__all__ = ["resolve_region"]
