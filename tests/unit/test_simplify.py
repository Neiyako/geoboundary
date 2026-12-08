from __future__ import annotations

import json
from pathlib import Path

import geopandas as gpd
import pytest
from shapely.geometry import MultiPolygon, Point, Polygon

from geoboundary.errors import ExportError, ValidationInputError
from geoboundary.precision import PrecisionLevel, precision_policy
from geoboundary.simplify import dataset_sha256, simplify_dataset


def _write(frame: gpd.GeoDataFrame, path: Path) -> Path:
    frame.to_file(path, driver="GeoJSON", index=False)
    return path


def _square(x: float, size: float = 1.0) -> Polygon:
    return Polygon([(x, 0), (x + size, 0), (x + size, size), (x, size)])


def test_precision_policy_presets_and_overrides():
    high = precision_policy("high")
    assert high.level is PrecisionLevel.HIGH
    assert high.tolerance_m == 50.0
    assert high.target_scale_denominator == 250_000

    custom = precision_policy("high", tolerance_m=12.5)
    assert custom.tolerance_m == 12.5

    scaled = precision_policy("high", target_scale_denominator=100_000)
    assert scaled.tolerance_m == pytest.approx(20.0)

    with pytest.raises(ValidationInputError):
        precision_policy("native", tolerance_m=1.0)
    with pytest.raises(ValidationInputError):
        precision_policy("unknown")


def test_simplify_preserves_islands_and_holes(tmp_path):
    main = Polygon(
        [(0, 0), (1, 0), (1, 1), (0, 1)],
        [[(0.3, 0.3), (0.3, 0.5), (0.5, 0.5), (0.5, 0.3)]],
    )
    island = Polygon([(1.2, 0), (1.25, 0), (1.25, 0.05), (1.2, 0.05)])
    source = _write(
        gpd.GeoDataFrame(
            {"name": ["multi"]}, geometry=[MultiPolygon([main, island])], crs="EPSG:4326"
        ),
        tmp_path / "input.geojson",
    )
    report_path = tmp_path / "report.json"

    report = simplify_dataset(
        source,
        level="low",
        output_path=tmp_path / "out.geojson",
        report_path=report_path,
    )

    assert report.before.polygons == 2
    assert report.before.holes == 1
    assert report.after.polygons == 2
    assert report.after.holes == 1
    assert report.rejected_features == 0
    assert report.deviation.hausdorff_m_max is not None
    assert report.deviation.hausdorff_m_max <= 1_000.0
    assert report.output_crs == "EPSG:4326"
    assert json.loads(report_path.read_text(encoding="utf-8"))["feature_count"] == 1

    output = gpd.read_file(tmp_path / "out.geojson")
    assert output.crs is not None and output.crs.to_epsg() == 4326
    assert len(output) == 1
    assert output.geometry.iloc[0].is_valid


def test_simplify_gpkg_output_returns_to_input_crs(tmp_path):
    source = _write(
        gpd.GeoDataFrame({"name": ["a"]}, geometry=[_square(0)], crs="EPSG:4326"),
        tmp_path / "a.geojson",
    )
    output = tmp_path / "out.gpkg"

    report = simplify_dataset(source, level="high", output_path=output)

    assert report.output_crs == "EPSG:4326"
    result = gpd.read_file(output)
    assert result.crs is not None and result.crs.to_epsg() == 4326


def test_simplify_gpkg_custom_layer_roundtrip(tmp_path):
    source = _write(
        gpd.GeoDataFrame({"name": ["a"]}, geometry=[_square(0)], crs="EPSG:4326"),
        tmp_path / "a.geojson",
    )
    output = tmp_path / "out.gpkg"

    simplify_dataset(source, level="high", output_path=output, layer="custom")

    result = gpd.read_file(output, layer="custom")
    assert len(result) == 1


def test_simplify_preserves_shared_boundary(tmp_path):
    left = _square(0)
    right = _square(1)
    source = _write(
        gpd.GeoDataFrame(
            {"name": ["left", "right"]}, geometry=[left, right], crs="EPSG:4326"
        ),
        tmp_path / "adjacent.geojson",
    )

    simplify_dataset(
        source,
        level="low",
        output_path=tmp_path / "out.geojson",
    )

    output = gpd.read_file(tmp_path / "out.geojson")
    intersection = output.geometry.iloc[0].intersection(output.geometry.iloc[1])
    assert intersection.length > 0.5
    assert intersection.area < 1e-12


def test_native_keeps_invalid_geometry_without_repair(tmp_path):
    bowtie = Polygon([(0, 0), (1, 1), (1, 0), (0, 1)])
    source = _write(
        gpd.GeoDataFrame({"name": ["bad"]}, geometry=[bowtie], crs="EPSG:4326"),
        tmp_path / "bad.geojson",
    )

    report = simplify_dataset(
        source,
        level="native",
        output_path=tmp_path / "out.geojson",
    )

    assert report.method == "native"
    assert report.repaired_features == 0
    assert report.before.vertices == report.after.vertices
    assert report.deviation.hausdorff_m_max is None
    assert report.deviation.symmetric_difference_m2 is None
    assert report.deviation.failed_features == 1
    assert any("无效几何" in warning for warning in report.warnings)


def test_native_rejects_tolerance(tmp_path):
    source = _write(
        gpd.GeoDataFrame({"name": ["a"]}, geometry=[_square(0)], crs="EPSG:4326"),
        tmp_path / "a.geojson",
    )

    with pytest.raises(ValidationInputError):
        simplify_dataset(source, level="native", tolerance_m=10.0)


def test_existing_output_requires_overwrite(tmp_path):
    source = _write(
        gpd.GeoDataFrame({"name": ["a"]}, geometry=[_square(0)], crs="EPSG:4326"),
        tmp_path / "a.geojson",
    )
    output = tmp_path / "out.geojson"
    output.write_text("{}", encoding="utf-8")

    with pytest.raises(ExportError):
        simplify_dataset(source, level="high", output_path=output)


def test_non_finite_tolerance_is_rejected(tmp_path):
    source = _write(
        gpd.GeoDataFrame({"name": ["a"]}, geometry=[_square(0)], crs="EPSG:4326"),
        tmp_path / "a.geojson",
    )

    for value in (float("nan"), float("inf")):
        with pytest.raises(ValidationInputError):
            simplify_dataset(
                source,
                level="high",
                tolerance_m=value,
                output_path=tmp_path / "out.geojson",
            )


def test_negative_target_scale_is_rejected_with_explicit_tolerance():
    with pytest.raises(ValidationInputError):
        precision_policy("high", tolerance_m=10.0, target_scale_denominator=-500)


def test_output_path_cannot_overwrite_input(tmp_path):
    source = _write(
        gpd.GeoDataFrame({"name": ["a"]}, geometry=[_square(0)], crs="EPSG:4326"),
        tmp_path / "a.geojson",
    )

    with pytest.raises(ExportError) as exc:
        simplify_dataset(source, level="high", output_path=source)

    assert exc.value.code == "output_path_conflict"


def test_report_path_cannot_clobber_input_or_output(tmp_path):
    source = _write(
        gpd.GeoDataFrame({"name": ["a"]}, geometry=[_square(0)], crs="EPSG:4326"),
        tmp_path / "a.geojson",
    )
    output = tmp_path / "out.geojson"

    with pytest.raises(ExportError) as exc:
        simplify_dataset(
            source, level="high", output_path=output, report_path=source
        )
    assert exc.value.code == "report_path_conflict"

    with pytest.raises(ExportError) as exc:
        simplify_dataset(
            source, level="high", output_path=output, report_path=output
        )
    assert exc.value.code == "report_path_conflict"


def test_mixed_geometry_is_rejected(tmp_path):
    source = _write(
        gpd.GeoDataFrame(
            {"name": ["polygon", "point"]},
            geometry=[_square(0), Point(5, 5)],
            crs="EPSG:4326",
        ),
        tmp_path / "mixed.geojson",
    )

    with pytest.raises(ValidationInputError):
        simplify_dataset(source, level="high", output_path=tmp_path / "out.geojson")


def test_topology_snapshot_records_clean_adjacent_units(tmp_path):
    source = _write(
        gpd.GeoDataFrame(
            {"name": ["left", "right"]},
            geometry=[_square(0), _square(1)],
            crs="EPSG:4326",
        ),
        tmp_path / "adjacent.geojson",
    )

    report = simplify_dataset(
        source, level="high", output_path=tmp_path / "out.geojson"
    )

    assert report.topology is not None
    assert report.topology.overlap_area_m2_before == pytest.approx(0.0)
    assert report.topology.overlap_pairs_before == 0
    assert report.topology.overlap_area_m2_after == pytest.approx(0.0)


def test_shapefile_provenance_covers_sidecar_files(tmp_path):
    source = tmp_path / "in.shp"
    gpd.GeoDataFrame(
        {"name": ["a"]}, geometry=[_square(0)], crs="EPSG:4326"
    ).to_file(source, driver="ESRI Shapefile", index=False)
    output = tmp_path / "out.shp"

    report = simplify_dataset(source, level="high", output_path=output)

    assert dataset_sha256(output) == report.output_sha256
    dbf = output.with_suffix(".dbf")
    dbf.write_bytes(dbf.read_bytes() + b"\0")
    assert dataset_sha256(output) != report.output_sha256
