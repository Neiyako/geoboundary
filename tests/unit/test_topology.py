from __future__ import annotations

import geopandas as gpd
from shapely.geometry import Point, Polygon

from geoboundary.models import CheckStatus
from geoboundary.topology import coverage_checks, reprojection_check, structural_checks


def _frame(geometries: list[Polygon], crs: str = "EPSG:4326") -> gpd.GeoDataFrame:
    return gpd.GeoDataFrame(
        {"name": [f"unit-{index}" for index in range(len(geometries))]},
        geometry=geometries,
        crs=crs,
    )


def _square(x: float, size: float = 1.0) -> Polygon:
    return Polygon([(x, 0), (x + size, 0), (x + size, size), (x, size)])


def _status(checks, check_id: str) -> CheckStatus:
    return next(check.status for check in checks if check.check_id == check_id)


def test_structural_checks_pass_clean_square():
    checks = structural_checks(_frame([_square(0)]))

    assert _status(checks, "geometry.duplicate_vertices") is CheckStatus.PASS
    assert _status(checks, "geometry.degenerate") is CheckStatus.PASS
    assert _status(checks, "geometry.duplicate_geometries") is CheckStatus.PASS


def test_polygon_only_checks_are_not_run_for_point_data():
    frame = gpd.GeoDataFrame({"name": ["point"]}, geometry=[Point(0, 0)], crs="EPSG:4326")

    checks = structural_checks(frame)

    assert _status(checks, "geometry.duplicate_vertices") is CheckStatus.NOT_RUN
    assert _status(checks, "geometry.degenerate") is CheckStatus.NOT_RUN


def test_duplicate_vertices_are_reported_as_warning():
    geometry = Polygon([(0, 0), (1, 0), (1, 0), (1, 1), (0, 1)])
    checks = structural_checks(_frame([geometry]))

    assert _status(checks, "geometry.duplicate_vertices") is CheckStatus.WARN


def test_zero_area_polygon_fails_degenerate_check():
    geometry = Polygon([(0, 0), (1, 0), (2, 0), (0, 0)])
    checks = structural_checks(_frame([geometry]))

    assert _status(checks, "geometry.degenerate") is CheckStatus.FAIL


def test_duplicate_geometries_are_reported_as_warning():
    checks = structural_checks(_frame([_square(0), _square(0)]))

    assert _status(checks, "geometry.duplicate_geometries") is CheckStatus.WARN


def test_overlapping_units_fail_overlap_check():
    checks = coverage_checks(_frame([_square(0), _square(0.5)]))
    check = next(item for item in checks if item.check_id == "topology.overlaps")

    assert check.status is CheckStatus.FAIL
    assert check.observed["overlap_pairs"] == 1
    assert check.observed["top_pairs"][0]["area_m2"] > 0


def test_enclosed_hole_is_reported_as_gap_warning():
    donut = Polygon(
        [(0, 0), (1, 0), (1, 1), (0, 1)],
        [[(0.25, 0.25), (0.25, 0.5), (0.5, 0.5), (0.5, 0.25)]],
    )
    checks = coverage_checks(_frame([donut]))
    check = next(item for item in checks if item.check_id == "topology.gaps")

    assert check.status is CheckStatus.WARN
    assert check.observed["gap_count"] == 1


def test_overlap_can_be_skipped_when_geoqc_owns_it():
    checks = coverage_checks(_frame([_square(0), _square(0.5)]), include_overlaps=False)

    assert all(check.check_id != "topology.overlaps" for check in checks)
    assert any(check.check_id == "topology.gaps" for check in checks)


def test_reprojection_check_uses_metric_crs():
    check = reprojection_check(_frame([_square(0)]))

    assert check.status is CheckStatus.PASS
    assert str(check.observed["metric_crs"]).startswith("EPSG:326")


def test_coverage_checks_exclude_invalid_geometry_without_crashing():
    bowtie = Polygon([(0, 0), (1, 1), (1, 0), (0, 1), (0, 0)])
    checks = coverage_checks(_frame([bowtie, _square(2)]))
    overlap = next(item for item in checks if item.check_id == "topology.overlaps")

    assert overlap.status is not CheckStatus.FAIL
    assert overlap.observed["excluded_invalid_features"] == [0]


def test_coverage_checks_are_not_run_without_polygons():
    frame = gpd.GeoDataFrame({"name": ["p"]}, geometry=[Point(0, 0)], crs="EPSG:4326")

    checks = coverage_checks(frame)

    assert [check.status for check in checks] == [
        CheckStatus.NOT_RUN,
        CheckStatus.NOT_RUN,
    ]
