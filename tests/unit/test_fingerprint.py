from __future__ import annotations

import geopandas as gpd
from shapely.geometry import Point, Polygon

from geoboundary.fingerprint import frame_fingerprint


def _frame(geometries, crs: str | None = "EPSG:4326") -> gpd.GeoDataFrame:
    return gpd.GeoDataFrame({"name": ["a"] * len(geometries)}, geometry=geometries, crs=crs)


def test_null_and_empty_geometries_differ():
    null_frame = _frame([None, Point(0, 0)])
    empty_frame = _frame([Polygon(), Point(0, 0)])
    assert frame_fingerprint(null_frame) != frame_fingerprint(empty_frame)


def test_empty_geometry_types_differ():
    assert frame_fingerprint(_frame([Polygon()])) != frame_fingerprint(_frame([Point()]))


def test_fingerprint_includes_crs():
    point = Point(0, 0)
    assert frame_fingerprint(_frame([point], "EPSG:4326")) != frame_fingerprint(
        _frame([point], "EPSG:3857")
    )
    assert frame_fingerprint(_frame([point], None)) != frame_fingerprint(
        _frame([point], "EPSG:4326")
    )


def test_fingerprint_stable_for_same_content():
    frame_a = _frame([Point(0, 0), Polygon([(0, 0), (1, 0), (1, 1)])])
    frame_b = _frame([Point(0, 0), Polygon([(0, 0), (1, 0), (1, 1)])])
    assert frame_fingerprint(frame_a) == frame_fingerprint(frame_b)
