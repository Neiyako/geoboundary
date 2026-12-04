from __future__ import annotations

import json
from pathlib import Path

import pytest
from pandas import Series
from shapely.geometry import Point, Polygon

from geoboundary.errors import AmbiguousRegionError, NotFoundError
from geoboundary.sources.osm import OsmSource

SQUARE = Polygon(
    [(-80.1, 41.3), (-79.9, 41.3), (-79.9, 41.5), (-80.1, 41.5), (-80.1, 41.3)]
)
SQUARE_2 = Polygon(
    [(-80.3, 41.3), (-80.2, 41.3), (-80.2, 41.4), (-80.3, 41.4), (-80.3, 41.3)]
)

GEOCODE_ROWS = [
    {
        "osmid": 1,
        "element_type": "relation",
        "name": "Franklin",
        "display_name": "Franklin, Venango County, Pennsylvania, United States",
        "addresstype": "city",
        "geometry": SQUARE,
    },
    {
        "osmid": 2,
        "element_type": "relation",
        "name": "Franklin Township",
        "display_name": "Franklin Township, Erie County, Pennsylvania, United States",
        "addresstype": "municipality",
        "geometry": SQUARE_2,
    },
    {
        "osmid": 3,
        "element_type": "node",
        "name": "Franklin",
        "display_name": "Franklin, PA, USA",
        "addresstype": "city",
        "geometry": Point(-80.0, 41.4),
    },
]

FEATURE_ROWS = [
    {
        "osmid": 1,
        "element_type": "relation",
        "name": "Franklin",
        "admin_level": "8",
        "boundary": "administrative",
        "geometry": SQUARE,
    },
    {
        "osmid": 2,
        "element_type": "relation",
        "name": "Franklin Township",
        "admin_level": "8",
        "boundary": "administrative",
        "geometry": SQUARE_2,
    },
    {
        "osmid": 3,
        "element_type": "node",
        "name": "Franklin",
        "admin_level": "8",
        "boundary": "administrative",
        "geometry": Point(-80.0, 41.4),
    },
]


class FakeFrame:
    def __init__(self, rows: list[dict]) -> None:
        self._rows = rows

    def iterrows(self):
        return list(enumerate(self._rows))


class FakeOsmnx:
    def __init__(self, *, features: list[dict] | None = None) -> None:
        self.features = FEATURE_ROWS if features is None else features

    def geocode_to_gdf(self, query: str, which_result=None) -> FakeFrame:
        return FakeFrame(GEOCODE_ROWS)

    def features_from_place(self, place: str, tags: dict) -> FakeFrame:
        level = tags.get("admin_level")
        rows = [
            row for row in self.features
            if level is None or str(row.get("admin_level")) == str(level)
        ]
        return FakeFrame(rows)


def test_resolve_returns_polygons_not_points():
    source = OsmSource(osmnx_module=FakeOsmnx())
    candidates = source.resolve("Franklin, PA")
    assert len(candidates) == 2
    assert {candidate.id for candidate in candidates} == {"R1", "R2"}
    assert all(candidate.path == f"osm:{candidate.id}" for candidate in candidates)
    assert all(candidate.bbox is not None for candidate in candidates)
    assert all("非 centroid" in (candidate.definition_note or "") for candidate in candidates)


def test_fetch_by_osm_ref_records_admin_level(tmp_path):
    source = OsmSource(
        osmnx_module=FakeOsmnx(),
        dataset_root=tmp_path / "datasets",
    )
    result = source.fetch("Franklin, PA", osm_ref="R1")
    assert result.boundary.source_id == "osm"
    assert result.boundary.boundary_id == "R1"
    assert result.boundary.adm_level == "admin_level=8"
    assert result.boundary.license.share_alike is True
    assert "ODbL" in (result.boundary.license.name or "")
    assert result.provenance.parameters["admin_level"] == "8"

    payload = json.loads(Path(result.dataset_path).read_text(encoding="utf-8"))
    assert payload["features"][0]["geometry"]["type"] == "Polygon"
    assert payload["features"][0]["properties"]["admin_level"] == "8"

    manifest = json.loads(Path(result.manifest_path).read_text(encoding="utf-8"))
    assert manifest["processing"]["admin_level"] == "8"
    assert manifest["processing"]["geometry"]["strategy"]


def test_fetch_without_ref_refuses_to_pick_first():
    source = OsmSource(osmnx_module=FakeOsmnx())
    with pytest.raises(AmbiguousRegionError) as exc_info:
        source.fetch("Franklin, PA")
    assert len(exc_info.value.candidates) == 2
    assert exc_info.value.to_dict()["candidates"]


def test_fetch_point_only_is_not_found():
    source = OsmSource(
        osmnx_module=FakeOsmnx(features=[FEATURE_ROWS[2]]),
    )
    with pytest.raises(NotFoundError):
        source.fetch("Franklin, PA")


class FakeMultiIndexOsmnx:
    """真实 osmnx features 返回 (element, id) MultiIndex，而不是 osmid 列。"""

    def features_from_place(self, place: str, tags: dict) -> FakeFrame:
        row = Series(
            {
                "admin_level": "5",
                "name": "Dakar",
                "boundary": "administrative",
                "geometry": SQUARE,
            }
        )
        row.name = ("relation", 12982139)
        return FakeFrame([row])


def test_fetch_supports_osmnx_multiindex(tmp_path):
    source = OsmSource(
        osmnx_module=FakeMultiIndexOsmnx(),
        dataset_root=tmp_path / "datasets",
    )
    result = source.fetch("Dakar, Senegal", osm_ref="R12982139")
    assert result.boundary.boundary_id == "R12982139"
    assert result.boundary.adm_level == "admin_level=5"
