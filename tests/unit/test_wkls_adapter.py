from __future__ import annotations

import json
from pathlib import Path

import pytest

from geoboundary.errors import ValidationInputError
from geoboundary.sources.wkls import WklsSource, parse_wkls_id

FRANKLIN_PA = "11111111-1111-4111-8111-111111111111"
FRANKLIN_PA_2 = "22222222-2222-4222-8222-222222222222"
FRANKLIN_OH = "33333333-3333-4333-8333-333333333333"
PENNSYLVANIA = "44444444-4444-4444-8444-444444444444"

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
US_COUNTRY_ROW = {
    "id": "66666666-6666-4666-8666-666666666666",
    "country": "US",
    "region": None,
    "subtype": "country",
    "name_primary": "United States",
    "name_en": "United States",
    "parent_id": None,
}
SQUARE = {
    "type": "Polygon",
    "coordinates": [[[-80.1, 41.3], [-79.9, 41.3], [-79.9, 41.5], [-80.1, 41.5], [-80.1, 41.3]]],
}


class _Result:
    def __init__(self, rows: list[dict], geojson: dict | None = None) -> None:
        self._rows = rows
        self._geojson = geojson

    def to_dicts(self) -> list[dict]:
        return self._rows

    def geojson(self) -> dict:
        assert self._geojson is not None
        return self._geojson


class FakeWklsModule:
    def search(self, query: str) -> _Result:
        mapping = {
            "Franklin": FRANKLIN_ROWS,
            "PA": [PENNSYLVANIA_ROW],
            "Pennsylvania": [PENNSYLVANIA_ROW],
        }
        return _Result(mapping.get(query, []))

    def by_id(self, row_id: str) -> _Result:
        rows = [row for row in FRANKLIN_ROWS if row["id"] == row_id]
        return _Result(
            rows,
            {
                "type": "Feature",
                "properties": rows[0] if rows else {},
                "geometry": SQUARE,
            },
        )

    def overture_version(self) -> str:
        return "2026-09-23.0"

    def countries(self) -> _Result:
        return _Result([US_COUNTRY_ROW])

    def regions(self) -> _Result:
        return _Result([PENNSYLVANIA_ROW])


def test_code_query_uses_exact_country_and_region_codes():
    source = WklsSource(wkls_module=FakeWklsModule())
    pennsylvania = source.resolve("PA")
    assert [candidate.id for candidate in pennsylvania] == [PENNSYLVANIA]
    united_states = source.resolve("US")
    assert [candidate.id for candidate in united_states] == [US_COUNTRY_ROW["id"]]
    assert source.resolve("SEN") == []


def test_resolve_franklin_pa_filters_by_region():
    source = WklsSource(wkls_module=FakeWklsModule())
    candidates = source.resolve("Franklin, PA")
    assert len(candidates) == 2
    assert {candidate.id for candidate in candidates} == {FRANKLIN_PA, FRANKLIN_PA_2}
    assert {candidate.level for candidate in candidates} == {"locality", "county"}
    assert all(candidate.iso2 == "US" and candidate.iso3 == "USA" for candidate in candidates)
    assert all(candidate.fetchable for candidate in candidates)


def test_fetch_by_id_writes_polygon_dataset(tmp_path):
    source = WklsSource(
        wkls_module=FakeWklsModule(),
        dataset_root=tmp_path / "datasets",
    )
    result = source.fetch(f"wkls.by_id('{FRANKLIN_PA}')")
    assert result.boundary.source_id == "wkls"
    assert result.boundary.iso3 == "USA"
    assert result.boundary.adm_level == "locality"
    assert result.boundary.feature_count == 1
    assert result.boundary.license.share_alike is True
    assert "ODbL" in (result.boundary.license.name or "")
    assert result.provenance.release == "2026-09-23.0"

    payload = json.loads(Path(result.dataset_path).read_text(encoding="utf-8"))
    geometry = payload["features"][0]["geometry"]
    assert geometry["type"] in {"Polygon", "MultiPolygon"}

    manifest = json.loads(Path(result.manifest_path).read_text(encoding="utf-8"))
    assert manifest["processing"]["geometry"]["strategy"]
    assert manifest["sources"][0]["source_id"] == "wkls"


def test_parse_id_rejects_non_uuid():
    with pytest.raises(ValidationInputError):
        parse_wkls_id("Franklin, PA")
