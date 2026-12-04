"""ISO 3166 国家解析：pycountry 提供名称/代码记录，不提供边界几何。"""

from __future__ import annotations

from importlib.metadata import version

import pycountry

from .models import RegionCandidate

SOURCE_ID = "pycountry"


def match_countries(query: str) -> list[RegionCandidate]:
    text = query.strip()
    if not text:
        return []
    matches = _exact_matches(text)
    if not matches:
        matches = _substring_matches(text)
    seen: set[str] = set()
    candidates: list[RegionCandidate] = []
    for country in matches:
        iso3 = getattr(country, "alpha_3", None)
        if not iso3 or iso3 in seen:
            continue
        seen.add(iso3)
        candidates.append(_candidate(country))
    return candidates


def country_by_iso3(iso3: str) -> RegionCandidate | None:
    country = pycountry.countries.get(alpha_3=iso3.strip().upper())
    return _candidate(country) if country is not None else None


def country_by_iso2(iso2: str) -> RegionCandidate | None:
    country = pycountry.countries.get(alpha_2=iso2.strip().upper())
    return _candidate(country) if country is not None else None


def iso3_for_iso2(iso2: str | None) -> str | None:
    if not iso2:
        return None
    country = pycountry.countries.get(alpha_2=iso2.strip().upper())
    return getattr(country, "alpha_3", None) if country is not None else None


def iso2_for_iso3(iso3: str | None) -> str | None:
    if not iso3:
        return None
    country = pycountry.countries.get(alpha_3=iso3.strip().upper())
    return getattr(country, "alpha_2", None) if country is not None else None


def _exact_matches(text: str) -> list[pycountry.db.Country]:
    upper = text.upper()
    if len(upper) == 3:
        country = pycountry.countries.get(alpha_3=upper)
        if country is not None:
            return [country]
    if len(upper) == 2:
        country = pycountry.countries.get(alpha_2=upper)
        if country is not None:
            return [country]
    folded = text.casefold()
    return [
        country
        for country in pycountry.countries
        if any(
            (getattr(country, attr, None) or "").casefold() == folded
            for attr in ("name", "common_name", "official_name")
        )
    ]


def _substring_matches(text: str) -> list[pycountry.db.Country]:
    folded = text.casefold()
    return [
        country
        for country in pycountry.countries
        if any(
            folded in (getattr(country, attr, None) or "").casefold()
            for attr in ("name", "common_name", "official_name")
        )
    ]


def _candidate(country: pycountry.db.Country) -> RegionCandidate:
    iso3 = getattr(country, "alpha_3", None)
    iso2 = getattr(country, "alpha_2", None)
    official = getattr(country, "official_name", None) or getattr(
        country, "common_name", None
    )
    note = "ISO 3166-1 国家记录；pycountry 不提供边界几何"
    if official:
        note += f"；official_name={official}"
    return RegionCandidate(
        name=getattr(country, "name", iso3 or "unknown"),
        level="country",
        iso3=iso3,
        iso2=iso2,
        source=SOURCE_ID,
        id=iso3,
        definition_note=note,
        fetchable=False,
        evidence=[
            f"pycountry {version('pycountry')}",
            f"ISO 3166-1 alpha-2={iso2}, alpha-3={iso3}",
        ],
    )


__all__ = [
    "SOURCE_ID",
    "country_by_iso2",
    "country_by_iso3",
    "iso2_for_iso3",
    "iso3_for_iso2",
    "match_countries",
]
