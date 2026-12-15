from __future__ import annotations

import json
import subprocess
from pathlib import Path

import geopandas as gpd
import httpx
import pytest
from shapely.geometry import Polygon

from geoboundary.errors import AmbiguousRegionError, SourceError
from geoboundary.precision import MAX_MEAN_SEGMENT_KM, profile_geometry
from geoboundary.quality import validate_dataset
from geoboundary.sources.tianditu import TiandituSource


def test_coarse_polygon_is_flagged():
    coarse = Polygon([(118, 32), (119, 32), (119, 33), (118, 33), (118, 32)])
    frame = gpd.GeoDataFrame({"name": ["coarse"]}, geometry=[coarse], crs="EPSG:4326")
    profile = profile_geometry(frame)

    assert profile["vertices"] == 5
    assert profile["max_feature_mean_segment_km"] > MAX_MEAN_SEGMENT_KM
    assert profile["coarse_features"][0]["name"] == "coarse"
    assert profile["area_km2"] > 9000


def test_profile_geometry_handles_3d_coordinates():
    polygon = Polygon(
        [(118, 32, 100), (119, 32, 200), (119, 33, 300), (118, 33, 400), (118, 32, 100)]
    )
    frame = gpd.GeoDataFrame({"name": ["threed"]}, geometry=[polygon], crs="EPSG:4326")

    profile = profile_geometry(frame)

    assert profile["vertices"] == 5
    assert profile["mean_segment_km"] is not None
    assert profile["area_km2"] > 9000


def test_validate_dataset_handles_3d_coordinates(tmp_path: Path):
    polygon = Polygon(
        [(118, 32, 100), (119, 32, 200), (119, 33, 300), (118, 33, 400), (118, 32, 100)]
    )
    path = tmp_path / "threed.geojson"
    gpd.GeoDataFrame({"name": ["threed"]}, geometry=[polygon], crs="EPSG:4326").to_file(
        path, driver="GeoJSON"
    )

    report = validate_dataset(path)
    precision = next(item for item in report.checks if item.check_id == "geometry.precision")

    assert precision.status.value in {"pass", "warn"}
    assert precision.observed["vertices"] == 5


def test_dense_polygon_passes_threshold():
    ring = []
    for step in range(720):
        ring.append((118 + 0.1 * step / 720, 32))
    for step in range(240):
        ring.append((118.1, 32 + 0.05 * step / 240))
    for step in range(720):
        ring.append((118.1 - 0.1 * step / 720, 32.05))
    for step in range(240):
        ring.append((118, 32.05 - 0.05 * step / 240))
    dense = Polygon(ring)
    frame = gpd.GeoDataFrame({"name": ["dense"]}, geometry=[dense], crs="EPSG:4326")
    profile = profile_geometry(frame)

    assert profile["max_feature_mean_segment_km"] < MAX_MEAN_SEGMENT_KM
    assert not profile["coarse_features"]


def test_validate_dataset_reports_low_precision(tmp_path: Path):
    coarse = Polygon([(118, 32), (119, 32), (119, 33), (118, 33), (118, 32)])
    path = tmp_path / "coarse.geojson"
    gpd.GeoDataFrame({"name": ["coarse"]}, geometry=[coarse], crs="EPSG:4326").to_file(
        path, driver="GeoJSON"
    )
    report = validate_dataset(path)
    checks = {check.check_id: check for check in report.checks}

    assert "geometry.precision" in checks
    assert checks["geometry.precision"].status.value == "warn"
    assert "平均边长" in checks["geometry.precision"].message


def _tianditu_client(payload: dict) -> httpx.Client:
    def handler(request: httpx.Request) -> httpx.Response:
        assert request.url.params["tk"] == "secret-token-123"
        return httpx.Response(200, json=payload)

    return httpx.Client(transport=httpx.MockTransport(handler))


def test_tianditu_fetch_writes_manifest(tmp_path: Path):
    boundary = "POLYGON((118.7 32.0,118.8 32.0,118.8 32.1,118.7 32.1,118.7 32.0))"
    payload = {
        "status": 200,
        "message": "成功",
        "data": {
            "district": [
                {"name": "测试市", "gb": "156000000", "level": 3, "boundary": boundary}
            ]
        },
    }
    client = _tianditu_client(payload)
    source = TiandituSource(client=client, token="secret-token-123", dataset_root=tmp_path)
    try:
        result = source.fetch("测试市")
    finally:
        client.close()

    assert Path(result.dataset_path).is_file()
    manifest = json.loads(Path(result.manifest_path).read_text(encoding="utf-8"))
    assert manifest["sources"][0]["source_id"] == "tianditu"
    assert manifest["sources"][0]["boundary_id"] == "156000000"
    assert manifest["processing"]["precision"]["vertices"] > 0
    assert "secret-token-123" not in json.dumps(manifest, ensure_ascii=False)
    assert "天地图" in result.boundary.license.name


def test_tianditu_missing_token(monkeypatch, tmp_path: Path):
    monkeypatch.delenv("TIANDITU_TOKEN", raising=False)
    source = TiandituSource(dataset_root=tmp_path)
    with pytest.raises(SourceError) as excinfo:
        source.fetch("江苏省")
    assert excinfo.value.code == "missing_config"
    source.close()


def test_tianditu_ambiguous_candidates(tmp_path: Path):
    payload = {
        "status": 200,
        "message": "成功",
        "data": {
            "district": [
                {"name": "甲市", "gb": "1", "level": 3, "boundary": "POLYGON EMPTY"},
                {"name": "乙市", "gb": "2", "level": 3, "boundary": "POLYGON EMPTY"},
            ]
        },
    }
    client = _tianditu_client(payload)
    source = TiandituSource(client=client, token="secret-token-123", dataset_root=tmp_path)
    try:
        with pytest.raises(AmbiguousRegionError) as excinfo:
            source.fetch("丙市")
    finally:
        client.close()
    assert len(excinfo.value.candidates) == 2


def test_profile_geometry_reprojects_custom_crs():
    from pyproj import CRS

    albers = CRS.from_proj4(
        "+proj=aea +lat_1=31 +lat_2=34.5 +lat_0=32.8 +lon_0=119 "
        "+datum=WGS84 +units=m +no_defs"
    )
    square = Polygon([(0, 0), (10_000, 0), (10_000, 10_000), (0, 10_000)])
    frame = gpd.GeoDataFrame({"name": ["albers"]}, geometry=[square], crs=albers)

    profile = profile_geometry(frame)

    assert profile["mean_segment_km"] == pytest.approx(10.0, rel=0.05)
    assert profile["coarse_features"][0]["mean_segment_km"] > MAX_MEAN_SEGMENT_KM


def test_profile_geometry_accepts_string_index():
    ring_a = Polygon([(118, 32), (119, 32), (119, 33), (118, 33)])
    ring_b = Polygon([(120, 32), (121, 32), (121, 33), (120, 33)])
    frame = gpd.GeoDataFrame(
        {"name": ["a", "b"]}, geometry=[ring_a, ring_b], crs="EPSG:4326"
    ).set_index("name")

    profile = profile_geometry(frame)

    assert profile["features"] == 2
    assert [item["index"] for item in profile["coarse_features"]] == [0, 1]


def test_validate_string_indexed_parquet(tmp_path: Path):
    ring = Polygon([(118, 32), (119, 32), (119, 33), (118, 33)])
    frame = gpd.GeoDataFrame(
        {"name": ["a"]}, geometry=[ring], crs="EPSG:4326"
    ).set_index("name")
    path = tmp_path / "indexed.parquet"
    frame.to_parquet(path)

    report = validate_dataset(path)

    assert "geometry.precision" in {check.check_id for check in report.checks}


def test_precision_check_measures_features_beyond_first_sample():
    from geoboundary.quality.geoqc_adapter import _precision_check

    fine = Polygon([(0, 0), (0.01, 0), (0.01, 0.01), (0, 0.01), (0, 0)])
    coarse = Polygon([(118, 32), (119, 32), (119, 33), (118, 33), (118, 32)])
    geometries = [fine] * 5001
    geometries[4000] = coarse
    frame = gpd.GeoDataFrame(
        {"name": ["x"] * 5001}, geometry=geometries, crs="EPSG:4326"
    )

    check = _precision_check(frame)

    assert check.status.value == "warn"
    assert "仅抽样" not in check.message


def test_tianditu_curl_decodes_utf8(monkeypatch):
    captured: dict[str, object] = {}
    monkeypatch.setattr(
        "geoboundary.sources.tianditu.shutil.which", lambda name: "/usr/bin/curl"
    )

    def fake_run(*args, **kwargs):
        captured.update(kwargs)
        return subprocess.CompletedProcess(
            args=args,
            returncode=0,
            stdout='{"status": 200, "data": {"district": []}}',
            stderr="",
        )

    monkeypatch.setattr("geoboundary.sources.tianditu.subprocess.run", fake_run)
    source = TiandituSource(token="secret-token-123")
    try:
        payload = source._query_curl({"keyword": "x", "tk": "t"})
    finally:
        source.close()

    assert captured["encoding"] == "utf-8"
    assert payload["status"] == 200
