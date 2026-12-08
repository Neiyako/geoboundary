from __future__ import annotations

import json
import shutil
from pathlib import Path

import geopandas as gpd
import pytest
from shapely.geometry import box

from geoboundary.errors import ChecksumError, ExportError, LicenseBlockedError, ValidationInputError
from geoboundary.export import export_boundary
from geoboundary.sources.geoboundaries import METADATA_URL


@pytest.fixture
def gb_sen_result(
    source_factory,
    handler_factory,
    sen_metadata,
    sen_boundary_bytes,
    sen_record,
):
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
    return source_factory(handler).fetch("SEN", "ADM1")


def _dataset_dir(result) -> Path:
    return Path(result.manifest_path).parent


def _rewrite_license(dataset_dir: Path, **updates) -> None:
    path = dataset_dir / "manifest.json"
    manifest = json.loads(path.read_text(encoding="utf-8"))
    license_doc = dict(manifest["licenses"][0])
    license_doc.update(updates)
    manifest["licenses"] = [license_doc]
    for source in manifest["sources"]:
        source["license"] = license_doc
    path.write_text(json.dumps(manifest, ensure_ascii=False, indent=2), encoding="utf-8")


def test_export_gpkg(gb_sen_result, tmp_path):
    output = tmp_path / "sen.gpkg"
    result = export_boundary([_dataset_dir(gb_sen_result)], output)

    assert result.verified is True
    assert result.format == "gpkg"
    assert result.feature_count == 14
    assert result.crs == "EPSG:4326"
    assert output.is_file()
    layer = result.layers[0]
    written = gpd.read_file(output, layer=layer.name)
    assert len(written) == 14
    assert written.crs.to_epsg() == 4326
    assert {"shapeName", "shapeISO", "shapeID"}.issubset(written.columns)

    summary = json.loads(Path(result.license_summary_path).read_text(encoding="utf-8"))
    assert summary["license_summary"]["obligations"]["attribution"]
    assert summary["license_summary"]["blocked"] is False
    assert not summary["license_summary"]["unknown"]


def test_export_geoparquet(gb_sen_result, tmp_path):
    output = tmp_path / "sen.parquet"
    result = export_boundary(
        [_dataset_dir(gb_sen_result)], output, output_format="geoparquet"
    )
    assert result.verified is True
    written = gpd.read_parquet(output)
    assert len(written) == 14
    assert written.crs.to_epsg() == 4326


def test_export_geojson(gb_sen_result, tmp_path):
    output = tmp_path / "sen.geojson"
    result = export_boundary(
        [_dataset_dir(gb_sen_result)], output, output_format="geojson"
    )
    assert result.verified is True
    written = gpd.read_file(output)
    assert len(written) == 14
    assert written.crs.to_epsg() == 4326


def test_export_geojson_rejects_projected_crs(gb_sen_result, tmp_path):
    with pytest.raises(ValidationInputError):
        export_boundary(
            [_dataset_dir(gb_sen_result)],
            tmp_path / "sen.geojson",
            output_format="geojson",
            target_crs="EPSG:3857",
        )


def test_export_existing_output_requires_overwrite(gb_sen_result, tmp_path):
    output = tmp_path / "sen.gpkg"
    output.write_bytes(b"existing")
    with pytest.raises(ExportError) as excinfo:
        export_boundary([_dataset_dir(gb_sen_result)], output)
    assert excinfo.value.code == "output_exists"

    result = export_boundary(
        [_dataset_dir(gb_sen_result)], output, overwrite=True
    )
    assert result.verified is True


def test_export_missing_manifest(gb_sen_result, tmp_path):
    orphan = tmp_path / "orphan"
    orphan.mkdir()
    shutil.copy2(gb_sen_result.dataset_path, orphan / "boundary.geojson")
    with pytest.raises(ExportError) as excinfo:
        export_boundary([orphan / "boundary.geojson"], tmp_path / "orphan.gpkg")
    assert excinfo.value.code == "missing_manifest"


def test_export_rejects_file_outside_manifest(gb_sen_result, tmp_path):
    dataset_dir = _dataset_dir(gb_sen_result)
    evil = dataset_dir / "evil.geojson"
    gpd.GeoDataFrame(
        {"name": ["evil"]},
        geometry=[box(0, 0, 0.1, 0.1)],
        crs="EPSG:4326",
    ).to_file(evil, driver="GeoJSON")
    with pytest.raises(ExportError) as excinfo:
        export_boundary([evil], tmp_path / "evil.gpkg")
    assert excinfo.value.code == "dataset_not_in_manifest"


def test_export_tampered_dataset(gb_sen_result, tmp_path):
    dataset_dir = _dataset_dir(gb_sen_result)
    tampered = tmp_path / "tampered"
    shutil.copytree(dataset_dir, tampered)
    with (tampered / "boundary.geojson").open("ab") as handle:
        handle.write(b" ")
    with pytest.raises(ChecksumError):
        export_boundary([tampered], tmp_path / "tampered.gpkg")


def test_export_unknown_license_blocked_then_confirmed(gb_sen_result, tmp_path):
    dataset_dir = _dataset_dir(gb_sen_result)
    unknown = tmp_path / "unknown"
    shutil.copytree(dataset_dir, unknown)
    _rewrite_license(
        unknown,
        name="Mystery License 9.9",
        url=None,
        commercial_use=None,
        redistribution_allowed=None,
        share_alike=None,
        must_indicate_changes=None,
        special_use=None,
    )
    with pytest.raises(LicenseBlockedError):
        export_boundary([unknown], tmp_path / "unknown.gpkg")

    result = export_boundary(
        [unknown],
        tmp_path / "unknown.gpkg",
        confirm_unknown_license=True,
    )
    assert result.license_summary.blocked is False
    assert result.license_summary.unknown
    assert any("显式确认" in warning for warning in result.warnings)


def test_export_missing_license_evidence_blocks(gb_sen_result, tmp_path):
    dataset_dir = _dataset_dir(gb_sen_result)
    no_license = tmp_path / "no-license"
    shutil.copytree(dataset_dir, no_license)
    manifest_path = no_license / "manifest.json"
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    manifest["licenses"] = []
    manifest["sources"] = []
    manifest_path.write_text(
        json.dumps(manifest, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    with pytest.raises(LicenseBlockedError):
        export_boundary([no_license], tmp_path / "no-license.gpkg")


def test_export_multiple_geojson_merges_with_source_column(
    gb_sen_result,
    ne_source_factory,
    tmp_path,
):
    ne_result = ne_source_factory().fetch("SEN", "ADM1", scale="10m")
    output = tmp_path / "merged.geojson"
    result = export_boundary(
        [_dataset_dir(gb_sen_result), _dataset_dir(ne_result)],
        output,
        output_format="geojson",
    )
    assert result.verified is True
    assert result.feature_count == 28
    written = gpd.read_file(output)
    assert len(written) == 28
    assert "_source_dataset" in written.columns
    assert any("合并为单图层" in warning for warning in result.warnings)


def test_export_mixed_cc_by_and_odbl(
    gb_sen_result,
    ne_source_factory,
    tmp_path,
):
    ne_result = ne_source_factory().fetch("SEN", "ADM1", scale="10m")
    ne_dir = tmp_path / "ne-odbl"
    shutil.copytree(_dataset_dir(ne_result), ne_dir)
    _rewrite_license(
        ne_dir,
        name="ODbL 1.0",
        url="https://opendatacommons.org/licenses/odbl/1-0/",
        attribution="OpenStreetMap contributors",
        commercial_use=True,
        redistribution_allowed=True,
        share_alike=True,
        must_indicate_changes=True,
        special_use=True,
    )

    output = tmp_path / "mixed.gpkg"
    result = export_boundary(
        [_dataset_dir(gb_sen_result), ne_dir],
        output,
    )
    assert result.feature_count == 28
    assert len(result.layers) == 2
    assert result.license_summary.obligations.share_alike is True
    assert len(result.license_summary.obligations.attribution) == 2
    assert any("ODbL" in warning for warning in result.license_summary.warnings)
    assert any("2 种不同许可" in warning for warning in result.license_summary.warnings)
    assert len(gpd.list_layers(output)) == 2


def test_export_refuses_symlinked_license_sidecar(gb_sen_result, tmp_path):
    output = tmp_path / "out.gpkg"
    victim = tmp_path / "victim.txt"
    victim.write_text("keep", encoding="utf-8")
    sidecar = Path(f"{output}.license.json")
    try:
        sidecar.symlink_to(victim)
    except (OSError, NotImplementedError):
        pytest.skip("symlink not supported on this platform")

    with pytest.raises(ExportError) as excinfo:
        export_boundary([_dataset_dir(gb_sen_result)], output)
    assert excinfo.value.code == "invalid_output"
    assert victim.read_text(encoding="utf-8") == "keep"
    assert not output.exists()


def test_export_sidecar_conflict_blocks_before_writing_output(gb_sen_result, tmp_path):
    output = tmp_path / "out.gpkg"
    sidecar = Path(f"{output}.license.json")
    sidecar.write_text("{}", encoding="utf-8")

    with pytest.raises(ExportError) as excinfo:
        export_boundary([_dataset_dir(gb_sen_result)], output)
    assert excinfo.value.code == "output_exists"
    assert not output.exists()

    result = export_boundary([_dataset_dir(gb_sen_result)], output, overwrite=True)
    assert result.verified is True
    assert output.is_file()


def test_export_rejects_manifest_layer_path_escape(gb_sen_result, tmp_path):
    dataset_dir = _dataset_dir(gb_sen_result)
    outside = tmp_path / "outside.geojson"
    shutil.copy2(gb_sen_result.dataset_path, outside)
    manifest_path = dataset_dir / "manifest.json"
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    manifest["layers"][0]["path"] = "../../outside.geojson"
    manifest_path.write_text(
        json.dumps(manifest, ensure_ascii=False, indent=2), encoding="utf-8"
    )

    with pytest.raises(ExportError) as excinfo:
        export_boundary([dataset_dir], tmp_path / "out.gpkg")
    assert excinfo.value.code == "manifest_invalid"


def test_export_rejects_layer_with_multiple_datasets(gb_sen_result, tmp_path):
    dataset_dir = _dataset_dir(gb_sen_result)
    with pytest.raises(ValidationInputError) as excinfo:
        export_boundary([dataset_dir, dataset_dir], tmp_path / "multi.gpkg", layer="one")
    assert excinfo.value.code == "invalid_input"


def test_export_rejects_invalid_target_crs(gb_sen_result, tmp_path):
    with pytest.raises(ValidationInputError) as excinfo:
        export_boundary(
            [_dataset_dir(gb_sen_result)],
            tmp_path / "bad-crs.gpkg",
            target_crs="definitely-not-a-crs",
        )
    assert excinfo.value.code == "invalid_input"
