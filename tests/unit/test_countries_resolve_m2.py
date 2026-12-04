from __future__ import annotations

import pytest

from geoboundary.countries import match_countries
from geoboundary.models import ResolveStatus
from geoboundary.resolve import resolve_region
from geoboundary.sources.geoboundaries import parse_catalog
from geoboundary.sources.wkls import WklsSource

FRANKLIN_PA = "11111111-1111-4111-8111-111111111111"
FRANKLIN_PA_2 = "22222222-2222-4222-8222-222222222222"
FRANKLIN_OH = "33333333-3333-4333-8333-333333333333"
PENNSYLVANIA = "44444444-4444-4444-8444-444444444444"
SENEGAL = "55555555-5555-4555-8555-555555555555"

FRANKLIN_ROWS = [
    {
        "id": FRANKLIN_PA,
        "country": "US",
        "region": "PA",
        "subtype": "locality",
        "name_primary": "Franklin",
        "name_en": "Franklin",
        "parent_id": None,
    },
    {
        "id": FRANKLIN_PA_2,
        "country": "US",
        "region": "PA",
        "subtype": "county",
        "name_primary": "Franklin County",
        "name_en": "Franklin County",
        "parent_id": None,
    },
    {
        "id": FRANKLIN_OH,
        "country": "US",
        "region": "OH",
        "subtype": "locality",
        "name_primary": "Franklin",
        "name_en": "Franklin",
        "parent_id": None,
    },
]
PENNSYLVANIA_ROW = {
    "id": PENNSYLVANIA,
    "country": "US",
    "region": "PA",
    "subtype": "region",
    "name_primary": "Pennsylvania",
    "name_en": "Pennsylvania",
    "parent_id": None,
}
SENEGAL_ROW = {
    "id": SENEGAL,
    "country": "SN",
    "region": None,
    "subtype": "country",
    "name_primary": "Senegal",
    "name_en": "Senegal",
    "parent_id": None,
}


class _SearchResult:
    def __init__(self, rows: list[dict]) -> None:
        self._rows = rows

    def to_dicts(self) -> list[dict]:
        return self._rows


class FakeWklsModule:
    def search(self, query: str) -> _SearchResult:
        mapping = {
            "Franklin": FRANKLIN_ROWS,
            "PA": [PENNSYLVANIA_ROW],
            "Pennsylvania": [PENNSYLVANIA_ROW],
            "Senegal": [SENEGAL_ROW],
            "SEN": [],
        }
        return _SearchResult(mapping.get(query, []))


@pytest.fixture
def catalog(catalog_payload):
    return parse_catalog(catalog_payload)


@pytest.fixture
def wkls():
    return WklsSource(wkls_module=FakeWklsModule())


def test_pycountry_iso_and_name():
    assert [item.iso3 for item in match_countries("SEN")] == ["SEN"]
    assert [item.iso3 for item in match_countries("senegal")] == ["SEN"]


def test_pycountry_substring_is_ambiguous():
    iso3 = {item.iso3 for item in match_countries("Guin")}
    assert {"GIN", "GNB", "GNQ", "PNG"} <= iso3


def test_pycountry_does_not_invent_city():
    assert match_countries("Franklin, PA") == []


def test_catalog_candidate_merges_pycountry(catalog):
    result = resolve_region("SEN", catalog=catalog, include_wkls=False)
    assert result.status is ResolveStatus.RESOLVED
    candidate = result.candidates[0]
    assert candidate.source == "geoboundaries"
    assert candidate.iso2 == "SN"
    assert candidate.fetchable is True
    assert any("pycountry" in item for item in candidate.evidence)


def test_country_without_boundary_source_is_not_fetchable(catalog):
    result = resolve_region("Monaco", catalog=catalog, include_wkls=False)
    assert result.status is ResolveStatus.RESOLVED
    candidate = result.candidates[0]
    assert candidate.source == "pycountry"
    assert candidate.fetchable is False
    assert candidate.iso3 == "MCO"


def test_franklin_pa_returns_multiple_candidates(catalog, wkls):
    result = resolve_region("Franklin, PA", catalog=catalog, wkls=wkls)
    assert result.status is ResolveStatus.AMBIGUOUS
    assert len(result.candidates) == 2
    assert {candidate.id for candidate in result.candidates} == {
        FRANKLIN_PA,
        FRANKLIN_PA_2,
    }
    assert all(candidate.source == "wkls" for candidate in result.candidates)
    assert all(candidate.level in {"locality", "county"} for candidate in result.candidates)
    assert all(
        candidate.path and candidate.path.startswith("wkls.by_id(")
        for candidate in result.candidates
    )
    assert all(candidate.bbox is None for candidate in result.candidates)


def test_wkls_country_row_merges_into_catalog_candidate(catalog, wkls):
    result = resolve_region("Senegal", catalog=catalog, wkls=wkls)
    assert result.status is ResolveStatus.RESOLVED
    assert len(result.candidates) == 1
    candidate = result.candidates[0]
    assert candidate.source == "geoboundaries"
    assert any("wkls row" in item for item in candidate.evidence)


def test_level_hint_still_filters_merged_result(catalog, wkls):
    result = resolve_region("SEN", catalog=catalog, level_hint="ADM5", wkls=wkls)
    assert result.status is ResolveStatus.NOT_FOUND
