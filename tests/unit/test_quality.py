from __future__ import annotations

import importlib.util

import geopandas as gpd
import pytest
from shapely.geometry import Polygon

from geoboundary.models import CheckStatus, Verdict
from geoboundary.quality.geoqc_adapter import _builtin_checks, validate_dataset


def _square(x: float, size: float = 1.0) -> Polygon:
    return Polygon([(x, 0), (x + size, 0), (x + size, size), (x, size)])


def test_builtin_checks_flag_invalid_geometry():
    bowtie = Polygon([(0, 0), (1, 1), (1, 0), (0, 1), (0, 0)])
    frame = gpd.GeoDataFrame({"name": ["bad"]}, geometry=[bowtie], crs="EPSG:4326")
    checks = {check.check_id: check for check in _builtin_checks(frame)}

    assert checks["geometry.valid"].status is CheckStatus.FAIL
    assert checks["geometry.valid"].evidence


def test_validate_dataset_reads_fixture(fixtures_root):
    report = validate_dataset(fixtures_root / "SEN_ADM1" / "boundary.geojson")
    assert report.dataset_path.endswith("boundary.geojson")
    assert report.backend in {"builtin", "geoqc", "builtin+fallback"}
    assert report.checks
    assert report.verdict in {
        "passed",
        "passed_with_warnings",
        "failed",
        "insufficient_evidence",
    }


@pytest.mark.skipif(
    importlib.util.find_spec("geoqc") is None,
    reason="geoqc optional extra not installed",
)
def test_validate_dataset_uses_geoqc_when_installed(fixtures_root):
    report = validate_dataset(fixtures_root / "SEN_ADM1" / "boundary.geojson")
    assert report.backend == "geoqc"
    assert report.checks


def test_validate_reports_topology_evidence_without_fake_skips(tmp_path):
    path = tmp_path / "clean.geojson"
    gpd.GeoDataFrame(
        {"name": ["a", "b"]}, geometry=[_square(0), _square(1)], crs="EPSG:4326"
    ).to_file(path, driver="GeoJSON", index=False)

    report = validate_dataset(path)
    checks = {check.check_id: check for check in report.checks}

    assert report.summary["skipped"] == 0
    assert report.verdict is not Verdict.INSUFFICIENT_EVIDENCE
    for check_id in (
        "geometry.rings",
        "geometry.duplicate_vertices",
        "geometry.degenerate",
        "geometry.duplicate_geometries",
        "geometry.reprojected_valid",
        "topology.gaps",
    ):
        assert check_id in checks


def test_validate_fails_on_overlapping_units(tmp_path):
    path = tmp_path / "overlap.geojson"
    gpd.GeoDataFrame(
        {"name": ["a", "b"]}, geometry=[_square(0), _square(0.5)], crs="EPSG:4326"
    ).to_file(path, driver="GeoJSON", index=False)

    report = validate_dataset(path)

    assert report.verdict is Verdict.FAILED
    assert any(
        check.status is CheckStatus.FAIL
        and check.check_id in {"topology", "topology.overlaps"}
        for check in report.checks
    )
