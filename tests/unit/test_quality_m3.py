from __future__ import annotations

import importlib.util
import json
from pathlib import Path

import geopandas as gpd
import pytest
from shapely.geometry import Polygon, mapping

from geoboundary.assess import assess_dataset
from geoboundary.errors import ValidationInputError
from geoboundary.geometry import normalize_geometry
from geoboundary.models import CheckStatus, Verdict
from geoboundary.quality.geoqc_adapter import validate_dataset


def _bowtie() -> Polygon:
    return Polygon([(0, 0), (1, 1), (1, 0), (0, 1), (0, 0)])


def _write_frame(path: Path, names: list[str]) -> Path:
    geometries = [
        Polygon([(index, 0), (index + 1, 0), (index + 1, 1), (index, 1)])
        for index in range(len(names))
    ]
    gpd.GeoDataFrame({"name": names}, geometry=geometries, crs="EPSG:4326").to_file(
        path, driver="GeoJSON"
    )
    return path


@pytest.mark.skipif(
    importlib.util.find_spec("geoqc") is None,
    reason="geoqc optional extra not installed",
)
def test_geoqc_report_preserves_fingerprint_severity_and_repair_risk(tmp_path):
    path = tmp_path / "bad.geojson"
    gpd.GeoDataFrame(
        {"name": ["bad"]}, geometry=[_bowtie()], crs="EPSG:4326"
    ).to_file(path, driver="GeoJSON")

    report = validate_dataset(path)

    assert report.backend == "geoqc"
    assert report.geoqc_schema_version == "1.0"
    assert report.quality_score is not None
    assert report.verdict is Verdict.FAILED
    assert report.issues
    issue = report.issues[0]
    assert issue.code
    assert issue.severity
    assert issue.repair_risk
    assert issue.fingerprint
    assert issue.feature_index == 0
    assert report.dataset_fingerprint


def test_validate_dataset_accepts_dataset_directory(tmp_path):
    boundary = _write_frame(tmp_path / "boundary.geojson", ["Alpha"])
    (tmp_path / "manifest.json").write_text(
        json.dumps({"layers": [{"path": boundary.name}]}),
        encoding="utf-8",
    )

    report = validate_dataset(tmp_path)

    assert report.dataset_path.endswith("boundary.geojson")
    assert report.dataset_fingerprint


def test_geometry_repair_record_keeps_hashes_area_and_type_change():
    _, profile, _ = normalize_geometry(mapping(_bowtie()))

    assert profile.repair_count == 1
    assert len(profile.repairs) == 1
    record = profile.repairs[0]
    assert "shapely.make_valid" in record.method
    assert record.original_sha256 != record.repaired_sha256
    assert record.geometry_type_before == "Polygon"
    assert record.geometry_type_after in {"MultiPolygon", "GeometryCollection"}
    assert record.area_before_m2 is not None
    assert record.area_after_m2 is not None
    assert record.area_delta_m2 is not None
    assert record.changed is True


def test_assess_with_reference_reports_missing_units(tmp_path):
    reference = _write_frame(tmp_path / "reference.geojson", ["Alpha", "Beta", "Gamma"])
    actual = _write_frame(tmp_path / "actual.geojson", ["Alpha", "Beta"])

    report = assess_dataset(actual, reference_path=reference)

    assert report.coverage is not None
    assert [unit.name for unit in report.coverage.missing] == ["Gamma"]
    assert report.comparison is not None
    assert report.comparison.left_only_count == 1
    assert report.verdict is Verdict.FAILED
    assert any(
        check.check_id == "coverage.missing" and check.status is CheckStatus.FAIL
        for check in report.checks
    )


def test_assess_replay_true_without_lockfile_is_not_run(tmp_path):
    actual = _write_frame(tmp_path / "actual.geojson", ["Alpha"])

    report = assess_dataset(actual, replay=True)

    assert report.replay is not None
    assert report.replay.status is Verdict.INSUFFICIENT_EVIDENCE
    assert report.verdict is Verdict.INSUFFICIENT_EVIDENCE
    assert any(
        check.check_id == "replay.overall" and check.status is CheckStatus.NOT_RUN
        for check in report.checks
    )


def test_assess_replay_detects_tampered_dataset(
    source_factory,
    handler_factory,
    sen_metadata,
    sen_boundary_bytes,
    sen_record,
):
    from geoboundary.sources.geoboundaries import METADATA_URL

    metadata = dict(sen_metadata)
    download_url = "https://example.test/geoBoundaries-SEN-ADM1_simplified.geojson"
    metadata["simplifiedGeometryGeoJSON"] = download_url
    handler = handler_factory(
        metadata,
        sen_boundary_bytes,
        metadata_url=METADATA_URL.format(iso3="SEN", adm="ADM1"),
        download_url=download_url,
        sha_header=sen_record["boundary_sha256"],
    )
    result = source_factory(handler).fetch("SEN", "ADM1")
    boundary = Path(result.dataset_path)
    boundary.write_bytes(boundary.read_bytes() + b" ")

    report = assess_dataset(result.dataset_path)

    assert report.replay is not None
    assert report.replay.status is Verdict.FAILED
    assert report.verdict is Verdict.FAILED
    assert any("boundary.geojson" in item for item in report.replay.differences)


def test_validate_dataset_loads_repair_records_from_manifest(tmp_path):
    boundary = _write_frame(tmp_path / "boundary.geojson", ["Alpha"])
    repair = {
        "feature_index": 0,
        "method": "shapely.make_valid",
        "original_sha256": "a" * 64,
        "repaired_sha256": "b" * 64,
        "geometry_type_before": "Polygon",
        "geometry_type_after": "MultiPolygon",
        "area_before_m2": 1.0,
        "area_after_m2": 2.0,
        "area_delta_m2": 1.0,
        "area_delta_ratio": 1.0,
        "changed": True,
    }
    (tmp_path / "manifest.json").write_text(
        json.dumps(
            {
                "layers": [{"path": boundary.name}],
                "processing": {"geometry": {"repairs": [repair]}},
            }
        ),
        encoding="utf-8",
    )

    report = validate_dataset(tmp_path)

    assert len(report.repairs) == 1
    assert report.repairs[0].original_sha256 == "a" * 64


def test_invalid_profile_file_is_structured_error(tmp_path):
    boundary = _write_frame(tmp_path / "boundary.geojson", ["Alpha"])
    profile = tmp_path / "profile.txt"
    profile.write_text("not a profile", encoding="utf-8")

    with pytest.raises(ValidationInputError):
        validate_dataset(boundary, profile=str(profile))


def test_unknown_profile_name_is_rejected(tmp_path):
    boundary = _write_frame(tmp_path / "boundary.geojson", ["Alpha"])

    with pytest.raises(ValidationInputError):
        validate_dataset(boundary, profile="not-a-real-profile")


@pytest.mark.skipif(
    importlib.util.find_spec("geoqc") is None,
    reason="geoqc optional extra not installed",
)
def test_preset_profile_is_materialized():
    import geoqc

    from geoboundary.quality.geoqc_adapter import _profile_args

    profile, preset = _profile_args(geoqc, "parcel")
    assert profile is not None
    assert profile.preset == "parcel"
    assert preset is None
    road, _ = _profile_args(geoqc, "road-network")
    assert road.preset == "road"


def test_sibling_layer_repairs_are_not_attached(tmp_path):
    boundary = _write_frame(tmp_path / "boundary.geojson", ["Alpha"])
    aux = _write_frame(tmp_path / "aux.geojson", ["Aux"])
    repair = {
        "feature_index": 0,
        "method": "shapely.make_valid",
        "original_sha256": "a" * 64,
        "repaired_sha256": "b" * 64,
        "geometry_type_before": "Polygon",
        "geometry_type_after": "MultiPolygon",
        "area_before_m2": 1.0,
        "area_after_m2": 2.0,
        "area_delta_m2": 1.0,
        "area_delta_ratio": 1.0,
        "changed": True,
    }
    (tmp_path / "manifest.json").write_text(
        json.dumps(
            {
                "layers": [{"path": boundary.name}],
                "processing": {"geometry": {"repairs": [repair]}},
            }
        ),
        encoding="utf-8",
    )

    report = validate_dataset(aux)

    assert report.repairs == []
    assert any(
        check.check_id == "manifest.repairs" and check.status is CheckStatus.WARN
        for check in report.checks
    )


def test_invalid_repair_entry_is_reported_not_silently_dropped(tmp_path):
    boundary = _write_frame(tmp_path / "boundary.geojson", ["Alpha"])
    (tmp_path / "manifest.json").write_text(
        json.dumps(
            {
                "layers": [{"path": boundary.name}],
                "processing": {"geometry": {"repairs": [{"new_field": "x"}]}},
            }
        ),
        encoding="utf-8",
    )

    report = validate_dataset(boundary)

    assert report.repairs == []
    assert any(
        check.check_id == "manifest.repairs" and check.status is CheckStatus.WARN
        for check in report.checks
    )


@pytest.mark.skipif(
    importlib.util.find_spec("geoqc") is None,
    reason="geoqc optional extra not installed",
)
def test_multilayer_gpkg_fallback_is_flagged(tmp_path):
    path = tmp_path / "multi.gpkg"
    alpha = gpd.GeoDataFrame(
        {"name": ["Alpha"]},
        geometry=[Polygon([(0, 0), (1, 0), (1, 1), (0, 1)])],
        crs="EPSG:4326",
    )
    alpha.to_file(path, driver="GPKG", layer="alpha")
    beta = gpd.GeoDataFrame(
        {"name": ["Beta"]},
        geometry=[Polygon([(2, 0), (3, 0), (3, 1), (2, 1)])],
        crs="EPSG:4326",
    )
    beta.to_file(path, driver="GPKG", layer="beta", mode="a")

    report = validate_dataset(path)

    assert report.backend == "geoqc"
    assert any(
        check.check_id == "geoqc.file_engine" and check.status is CheckStatus.WARN
        for check in report.checks
    )
    assert report.verdict is not Verdict.PASSED


@pytest.mark.skipif(
    importlib.util.find_spec("geoqc") is None,
    reason="geoqc optional extra not installed",
)
def test_warning_only_geoqc_findings_do_not_fail_verdict(tmp_path):
    path = tmp_path / "dup_vertex.geojson"
    duplicate_vertex = Polygon([(0, 0), (1, 0), (1, 0), (1, 1), (0, 1)])
    gpd.GeoDataFrame(
        {"name": ["dup"]}, geometry=[duplicate_vertex], crs="EPSG:4326"
    ).to_file(path, driver="GeoJSON")

    report = validate_dataset(path)

    severities = {(issue.severity or "").casefold() for issue in report.issues}
    if severities and not severities & {"error", "critical", "fatal"}:
        assert report.verdict is not Verdict.FAILED
        overall = next(
            check for check in report.checks if check.check_id == "geoqc.overall"
        )
        assert overall.status is not CheckStatus.FAIL


def test_validate_dataset_selects_explicit_gpkg_layer(tmp_path):
    from geoboundary.fingerprint import frame_fingerprint

    path = tmp_path / "multi.gpkg"
    alpha = gpd.GeoDataFrame(
        {"name": ["Alpha"]},
        geometry=[Polygon([(0, 0), (1, 0), (1, 1), (0, 1)])],
        crs="EPSG:4326",
    )
    beta = gpd.GeoDataFrame(
        {"name": ["Beta", "Gamma"]},
        geometry=[
            Polygon([(2, 0), (3, 0), (3, 1), (2, 1)]),
            Polygon([(4, 0), (5, 0), (5, 1), (4, 1)]),
        ],
        crs="EPSG:4326",
    )
    alpha.to_file(path, driver="GPKG", layer="alpha")
    beta.to_file(path, driver="GPKG", layer="beta", mode="a")

    report = validate_dataset(path, layer="beta")
    assert report.dataset_fingerprint == frame_fingerprint(
        gpd.read_file(path, layer="beta")
    )
    layers_check = next(
        check for check in report.checks if check.check_id == "dataset.layers"
    )
    assert layers_check.status is CheckStatus.NOT_RUN
    assert "alpha" in layers_check.message
    assert "beta" not in layers_check.message

    assessment = assess_dataset(path, layer="beta", expected_count=2)
    assert assessment.dataset_fingerprint == report.dataset_fingerprint
    assert assessment.coverage is not None
    assert assessment.coverage.actual_count == 2

    default = validate_dataset(path)
    default_layers = next(
        check for check in default.checks if check.check_id == "dataset.layers"
    )
    assert "beta" in default_layers.message
