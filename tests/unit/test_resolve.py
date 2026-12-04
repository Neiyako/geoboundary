from __future__ import annotations

import pytest

from geoboundary.models import ResolveStatus
from geoboundary.resolve import resolve_region
from geoboundary.sources.geoboundaries import parse_catalog


@pytest.fixture
def catalog(catalog_payload):
    return parse_catalog(catalog_payload)


def test_iso3_resolves(catalog):
    result = resolve_region("SEN", catalog=catalog, include_wkls=False)
    assert result.status is ResolveStatus.RESOLVED
    assert result.candidates[0].iso3 == "SEN"
    assert result.candidates[0].source == "geoboundaries"


def test_exact_name_resolves(catalog):
    result = resolve_region("senegal", catalog=catalog, include_wkls=False)
    assert result.status is ResolveStatus.RESOLVED
    assert result.candidates[0].iso3 == "SEN"


def test_substring_returns_ambiguity(catalog):
    result = resolve_region("Guin", catalog=catalog, include_wkls=False)
    assert result.status is ResolveStatus.AMBIGUOUS
    iso3_codes = {candidate.iso3 for candidate in result.candidates}
    assert {"GIN", "GNB", "GNQ", "PNG"} <= iso3_codes


def test_not_found(catalog):
    result = resolve_region("Atlantis", catalog=catalog, include_wkls=False)
    assert result.status is ResolveStatus.NOT_FOUND
    assert not result.candidates


def test_level_hint_filters(catalog):
    resolved = resolve_region(
        "SEN", catalog=catalog, level_hint="ADM1", include_wkls=False
    )
    assert resolved.status is ResolveStatus.RESOLVED
    missing = resolve_region(
        "SEN", catalog=catalog, level_hint="ADM5", include_wkls=False
    )
    assert missing.status is ResolveStatus.NOT_FOUND


def test_country_hint_filters(catalog):
    result = resolve_region(
        "Guinea", catalog=catalog, country_hint="GNB", include_wkls=False
    )
    assert result.status is ResolveStatus.NOT_FOUND
