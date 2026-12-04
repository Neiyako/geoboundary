from __future__ import annotations

from geoboundary.registry import active_source_ids, find_source, load_registry


def test_registry_contains_four_sources():
    registry = load_registry()
    ids = [entry.id for entry in registry.sources]
    assert ids == ["geoboundaries", "naturalearth", "wkls", "osm"]
    assert registry.schema_version == "1.0"


def test_naturalearth_registry_metadata():
    entry = find_source(load_registry(), "naturalearth")
    assert entry is not None
    assert entry.provider == "Natural Earth (naciscdn.org)"
    assert entry.levels == ["ADM0", "ADM1"]
    assert entry.variants == ["10m", "50m", "110m"]
    assert entry.license == "Public Domain"
    assert entry.status == "active"
    assert entry.freshness and "5.1.2" in entry.freshness
    assert entry.attribution


def test_active_sources():
    assert active_source_ids(load_registry()) == [
        "geoboundaries",
        "naturalearth",
        "wkls",
        "osm",
    ]
    assert find_source(load_registry(), "missing") is None


def test_optional_sources_registered():
    registry = load_registry()
    wkls = find_source(registry, "wkls")
    osm = find_source(registry, "osm")
    assert wkls is not None and "ODbL" in (wkls.license or "")
    assert wkls.notes and "overture" in wkls.notes
    assert osm is not None and "ODbL" in (osm.license or "")
    assert osm.notes and "centroid" in osm.notes
