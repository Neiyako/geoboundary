from __future__ import annotations

import importlib.util
import json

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
        "features.count",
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


def test_validate_reports_invalid_geometry_instead_of_crashing(tmp_path):
    bowtie = Polygon([(0, 0), (1, 1), (1, 0), (0, 1), (0, 0)])
    path = tmp_path / "invalid.geojson"
    gpd.GeoDataFrame(
        {"name": ["bad", "good"]},
        geometry=[bowtie, _square(2)],
        crs="EPSG:4326",
    ).to_file(path, driver="GeoJSON", index=False)

    report = validate_dataset(path)

    assert report.verdict is Verdict.FAILED
    assert any(check.status is CheckStatus.FAIL for check in report.checks)
    assert all(
        check.check_id != "topology.overlaps"
        or check.status is not CheckStatus.FAIL
        for check in report.checks
    )


def test_validate_fails_on_empty_dataset(tmp_path):
    path = tmp_path / "empty.geojson"
    path.write_text(
        json.dumps({"type": "FeatureCollection", "features": []}), encoding="utf-8"
    )

    report = validate_dataset(path)

    assert report.verdict is Verdict.FAILED
    assert report.summary["fail"] >= 1


def test_validate_flags_declared_layers_it_did_not_audit(tmp_path):
    directory = tmp_path / "dataset"
    directory.mkdir()
    gpd.GeoDataFrame(
        {"name": ["a"]}, geometry=[_square(0)], crs="EPSG:4326"
    ).to_file(directory / "a.geojson", driver="GeoJSON", index=False)
    bowtie = Polygon([(0, 0), (1, 1), (1, 0), (0, 1), (0, 0)])
    gpd.GeoDataFrame(
        {"name": ["b"]}, geometry=[bowtie], crs="EPSG:4326"
    ).to_file(directory / "b.geojson", driver="GeoJSON", index=False)
    (directory / "manifest.json").write_text(
        json.dumps(
            {"layers": [{"path": "a.geojson"}, {"path": "b.geojson"}]}
        ),
        encoding="utf-8",
    )

    report = validate_dataset(directory)

    assert report.verdict is Verdict.INSUFFICIENT_EVIDENCE
    check = next(item for item in report.checks if item.check_id == "dataset.layers")
    assert check.status is CheckStatus.NOT_RUN
    assert "b.geojson" in check.message


@pytest.mark.skipif(
    importlib.util.find_spec("geoqc") is None,
    reason="geoqc optional extra not installed",
)
def test_configured_scope_skips_are_recorded_not_insufficient(tmp_path):
    path = tmp_path / "preset.geojson"
    gpd.GeoDataFrame(
        {"name": ["a", "b"]}, geometry=[_square(0), _square(1)], crs="EPSG:4326"
    ).to_file(path, driver="GeoJSON", index=False)

    report = validate_dataset(path, profile="administrative-boundary")

    assert report.verdict is not Verdict.INSUFFICIENT_EVIDENCE
    scope = next(
        item for item in report.checks if item.check_id == "geoqc.scope"
    )
    assert scope.observed["excluded_checks"]
