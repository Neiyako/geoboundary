from __future__ import annotations

import json
from pathlib import Path

from shapely.geometry import shape

from geoboundary.geometry import normalize_feature_collection
from geoboundary.models import ResolveStatus
from geoboundary.natural_regions import load_natural_regions, match_natural_regions
from geoboundary.resolve import resolve_region

FIXTURE = Path(__file__).parents[1] / "fixtures" / "antimeridian" / "antimeridian.geojson"


def test_registry_covers_required_kinds():
    kinds = {region.kind for region in load_natural_regions().regions}
    assert {"plateau", "mountain_range", "drainage_basin", "sea"} <= kinds


def test_tibetan_plateau_returns_definition_not_polygon():
    candidates = match_natural_regions("Tibetan Plateau")
    assert len(candidates) == 1
    candidate = candidates[0]
    assert candidate.id == "tibetan-plateau"
    assert candidate.fetchable is False
    assert candidate.bbox is None
    assert candidate.path is None
    assert "策展定义" in (candidate.definition_note or "")
    assert any("wikipedia.org" in item for item in candidate.evidence)


def test_chinese_alias_matches():
    candidates = match_natural_regions("青藏高原")
    assert [candidate.id for candidate in candidates] == ["tibetan-plateau"]


def test_unknown_natural_region_has_no_candidate():
    assert match_natural_regions("Atlantis Plateau") == []


def test_resolve_natural_region_is_ambiguous_not_resolved():
    result = resolve_region("Tibetan Plateau", include_wkls=False)
    assert result.status is ResolveStatus.AMBIGUOUS
    assert result.candidates[0].source == "natural-regions"
    assert result.candidates[0].fetchable is False
    assert "不会生成多边形" in (result.message or "")


def test_antimeridian_fixture_has_no_empty_geometry():
    payload = json.loads(FIXTURE.read_text(encoding="utf-8"))
    fixed, profile, notes = normalize_feature_collection(payload)
    geometries = [shape(feature["geometry"]) for feature in fixed["features"]]
    assert all(not geometry.is_empty for geometry in geometries)
    assert all(geometry.is_valid for geometry in geometries)
    assert profile.antimeridian_fixed == 1
    assert profile.empty_after == 0
    assert profile.invalid_after == 0
    assert profile.make_valid_applied >= 1
    assert profile.parts >= 4
    assert profile.holes >= 1
    assert notes


def test_multipart_and_holes_preserved():
    payload = json.loads(FIXTURE.read_text(encoding="utf-8"))
    fixed, profile, _ = normalize_feature_collection(payload)
    multipart = next(
        feature for feature in fixed["features"]
        if feature["properties"]["name"] == "multipart_with_hole"
    )
    geometry = shape(multipart["geometry"])
    assert geometry.geom_type == "MultiPolygon"
    assert len(geometry.geoms) == 2
    assert len(geometry.geoms[0].interiors) == 1
    assert profile.holes >= 1
