from __future__ import annotations

import importlib.util

import geopandas as gpd
import pytest
from shapely.geometry import Polygon

from geoboundary.models import CheckStatus
from geoboundary.quality.geoqc_adapter import _builtin_checks, validate_dataset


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
