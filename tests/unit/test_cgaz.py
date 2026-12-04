from __future__ import annotations

import hashlib
import io
import json
import os
import stat
import zipfile
from pathlib import Path

import geopandas as gpd
import httpx
import pytest
from shapely.geometry import Polygon

from geoboundary.cache import Cache
from geoboundary.errors import SourceError, UnsafeArchiveError, ValidationInputError
from geoboundary.licensing import summarize_licenses
from geoboundary.sources.cgaz import (
    CGAZ_LICENSE_NAME,
    CGAZ_RELEASE,
    CGAZ_RELEASE_URL,
    CGAZ_URL_TEMPLATE,
    CgazSource,
    normalize_cgaz_adm,
)

FAKE_URL = "https://example.test/geoBoundariesCGAZ_ADM1.zip"


def _feature_collection() -> dict:
    return {
        "type": "FeatureCollection",
        "features": [
            {
                "type": "Feature",
                "properties": {"shapeName": "Alpha", "shapeID": "A"},
                "geometry": {
                    "type": "Polygon",
                    "coordinates": [
                        [[-10.0, 0.0], [-9.0, 0.0], [-9.0, 1.0], [-10.0, 1.0], [-10.0, 0.0]]
                    ],
                },
            },
            {
                "type": "Feature",
                "properties": {"shapeName": "Beta", "shapeID": "B"},
                "geometry": {
                    "type": "Polygon",
                    "coordinates": [
                        [[-8.0, 0.0], [-7.0, 0.0], [-7.0, 1.0], [-8.0, 1.0], [-8.0, 0.0]]
                    ],
                },
            },
        ],
    }


def _zip_bytes(entries: list[tuple[str, bytes]]) -> bytes:
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w") as bundle:
        for name, data in entries:
            info = zipfile.ZipInfo(name)
            info.external_attr = (stat.S_IFREG | 0o600) << 16
            bundle.writestr(info, data)
    return buffer.getvalue()


def _geojson_zip() -> bytes:
    payload = json.dumps(_feature_collection()).encode("utf-8")
    return _zip_bytes([("geoBoundariesCGAZ_ADM1.geojson", payload)])


def _shapefile_zip(tmp_path: Path) -> bytes:
    frame = gpd.GeoDataFrame(
        {"shapeName": ["Alpha", "Beta"], "shapeID": ["A", "B"]},
        geometry=[
            Polygon([(-10.0, 0.0), (-9.0, 0.0), (-9.0, 1.0), (-10.0, 1.0)]),
            Polygon([(-8.0, 0.0), (-7.0, 0.0), (-7.0, 1.0), (-8.0, 1.0)]),
        ],
        crs="EPSG:4326",
    )
    source_dir = tmp_path / "shapefile-source"
    source_dir.mkdir()
    frame.to_file(source_dir / "geoBoundariesCGAZ_ADM0.shp")
    entries = [(path.name, path.read_bytes()) for path in sorted(source_dir.iterdir())]
    return _zip_bytes(entries)


def _gpkg_zip(tmp_path: Path) -> bytes:
    frame = gpd.GeoDataFrame(
        {"shapeName": ["Alpha", "Beta"], "shapeID": ["A", "B"]},
        geometry=[
            Polygon([(-10.0, 0.0), (-9.0, 0.0), (-9.0, 1.0), (-10.0, 1.0)]),
            Polygon([(-8.0, 0.0), (-7.0, 0.0), (-7.0, 1.0), (-8.0, 1.0)]),
        ],
        crs="EPSG:4326",
    )
    gpkg_path = tmp_path / "geoBoundariesCGAZ_ADM2.gpkg"
    frame.to_file(gpkg_path, driver="GPKG")
    return _zip_bytes([(gpkg_path.name, gpkg_path.read_bytes())])


def _client(payloads: dict[str, bytes], calls: dict[str, int] | None = None) -> httpx.Client:
    def handler(request: httpx.Request) -> httpx.Response:
        url = str(request.url)
        if calls is not None:
            calls[url] = calls.get(url, 0) + 1
        data = payloads.get(url)
        if data is None:
            return httpx.Response(404)
        return httpx.Response(200, content=data, headers={"Content-Type": "application/zip"})

    return httpx.Client(transport=httpx.MockTransport(handler))


def _source(
    tmp_path: Path,
    *,
    client: httpx.Client | None = None,
    urls: dict[str, str] | None = None,
    archives: dict[str, Path] | None = None,
) -> CgazSource:
    return CgazSource(
        client=client or _client({}),
        cache=Cache(tmp_path / "cache"),
        dataset_root=tmp_path / "datasets",
        urls=urls,
        archives=archives,
    )


def test_fetch_geojson_archive_writes_dataset_and_blocks_license(tmp_path):
    payload = _geojson_zip()
    archive_sha = hashlib.sha256(payload).hexdigest()
    source = _source(tmp_path, client=_client({FAKE_URL: payload}), urls={"ADM1": FAKE_URL})
    result = source.fetch("ADM1")

    assert result.boundary.source_id == "cgaz"
    assert result.boundary.adm_level == "ADM1"
    assert result.boundary.feature_count == 2
    assert result.boundary.adm_unit_count is None
    assert result.boundary.bbox == (-10.0, 0.0, -7.0, 1.0)
    assert result.boundary.name == "geoBoundaries CGAZ ADM1 composite"

    license_evidence = result.boundary.license
    assert license_evidence.name == CGAZ_LICENSE_NAME
    for flag in (
        "commercial_use",
        "redistribution_allowed",
        "share_alike",
        "must_indicate_changes",
        "special_use",
    ):
        assert getattr(license_evidence, flag) is None
    assert any("并集" in item for item in license_evidence.evidence)
    assert any("阻断" in warning for warning in result.warnings)

    summary = summarize_licenses([license_evidence])
    assert summary.blocked is True
    assert summary.unknown
    assert any(CGAZ_LICENSE_NAME in item for item in summary.unknown)
    assert summary.obligations.redistribution_allowed is None
    assert summary.obligations.commercial_use is None

    assert result.provenance.release == CGAZ_RELEASE
    assert result.provenance.source_url == CGAZ_RELEASE_URL
    assert result.provenance.download_url == FAKE_URL
    assert result.provenance.sha256 == archive_sha
    assert result.provenance.snapshot_id == f"sha256:{archive_sha[:16]}"

    dataset_dir = Path(result.manifest_path).parent
    boundary_path = Path(result.dataset_path)
    metadata_path = dataset_dir / "metadata.json"
    lockfile_path = dataset_dir / "lockfile.json"
    assert boundary_path.is_file()
    assert metadata_path.is_file()
    assert lockfile_path.is_file()

    boundary = gpd.read_file(boundary_path)
    assert len(boundary) == 2
    assert str(boundary.crs) == "EPSG:4326"

    metadata = json.loads(metadata_path.read_text(encoding="utf-8"))
    assert metadata["adm_level"] == "ADM1"
    assert metadata["archive"]["sha256"] == archive_sha
    assert metadata["counts"]["features"] == 2
    assert metadata["license"]["name"] == CGAZ_LICENSE_NAME
    assert metadata["license"]["commercial_use"] is None

    manifest = json.loads(Path(result.manifest_path).read_text(encoding="utf-8"))
    assert manifest["dataset_id"] == result.dataset_id
    assert manifest["layers"][0]["feature_count"] == 2
    assert manifest["checksums"]["boundary.geojson"]
    assert manifest["checksums"]["metadata.json"]
    assert manifest["licenses"][0]["name"] == CGAZ_LICENSE_NAME
    assert manifest["provenance"]["release"] == CGAZ_RELEASE
    assert manifest["provenance"]["snapshot_id"] == result.provenance.snapshot_id
    assert {"geoboundary", "python", "geopandas", "httpx"} <= set(manifest["tool_versions"])

    lock = json.loads(lockfile_path.read_text(encoding="utf-8"))
    assert lock["dataset_id"] == result.dataset_id
    assert (
        lock["manifest_sha256"]
        == hashlib.sha256(Path(result.manifest_path).read_bytes()).hexdigest()
    )
    assert lock["sources"][0]["license_name"] == CGAZ_LICENSE_NAME
    assert lock["sources"][0]["release"] == CGAZ_RELEASE
    assert lock["sources"][0]["snapshot_id"] == result.provenance.snapshot_id
    assert lock["parameters"]["adm"] == "ADM1"


def test_fetch_shapefile_archive_reads_cgaz_format(tmp_path):
    payload = _shapefile_zip(tmp_path)
    source = _source(tmp_path, client=_client({FAKE_URL: payload}), urls={"ADM0": FAKE_URL})
    result = source.fetch("ADM0")

    assert result.boundary.feature_count == 2
    assert result.boundary.adm_level == "ADM0"
    assert result.provenance.parameters["source_format"] == "shp"
    assert any("shp" in warning for warning in result.warnings)
    manifest = json.loads(Path(result.manifest_path).read_text(encoding="utf-8"))
    assert manifest["processing"]["source_format"] == "shp"


def test_fetch_gpkg_archive_reads_cgaz_format(tmp_path):
    payload = _gpkg_zip(tmp_path)
    source = _source(tmp_path, client=_client({FAKE_URL: payload}), urls={"ADM2": FAKE_URL})
    result = source.fetch("ADM2")

    assert result.boundary.feature_count == 2
    assert result.boundary.adm_level == "ADM2"
    assert result.provenance.parameters["source_format"] == "gpkg"
    assert result.provenance.parameters["archive_injected"] is False


def test_fetch_accepts_injected_local_archive(tmp_path):
    archive = tmp_path / "injected-cgaz.zip"
    archive.write_bytes(_geojson_zip())
    source = _source(tmp_path, archives={"ADM2": archive})
    result = source.fetch("ADM2")

    assert result.boundary.feature_count == 2
    assert result.boundary.adm_level == "ADM2"
    assert result.provenance.download_url == CGAZ_URL_TEMPLATE.format(adm="ADM2")
    assert result.provenance.parameters["archive_injected"] is True
    assert Path(result.manifest_path).is_file()
    assert (Path(result.manifest_path).parent / "lockfile.json").is_file()


def test_second_fetch_hits_cache(tmp_path):
    payload = _geojson_zip()
    calls: dict[str, int] = {}
    source = _source(
        tmp_path,
        client=_client({FAKE_URL: payload}, calls=calls),
        urls={"ADM1": FAKE_URL},
    )
    source.fetch("ADM1")
    source.fetch("ADM1")
    assert calls[FAKE_URL] == 1


def test_malicious_zip_rejected(tmp_path):
    payload = _zip_bytes([("../evil.geojson", b'{"type": "FeatureCollection", "features": []}')])
    source = _source(tmp_path, client=_client({FAKE_URL: payload}), urls={"ADM0": FAKE_URL})

    with pytest.raises(UnsafeArchiveError):
        source.fetch("ADM0")
    assert not list(tmp_path.rglob("evil.geojson"))


def test_missing_injected_archive_raises(tmp_path):
    source = _source(tmp_path, archives={"ADM0": tmp_path / "missing.zip"})
    with pytest.raises(SourceError) as excinfo:
        source.fetch("ADM0")
    assert excinfo.value.code == "archive_missing"


def test_normalize_cgaz_adm():
    assert normalize_cgaz_adm(" adm1 ") == "ADM1"
    for bad in ("ADM3", "ADM4", "ADM5"):
        with pytest.raises(ValidationInputError):
            normalize_cgaz_adm(bad)
    with pytest.raises(ValidationInputError):
        normalize_cgaz_adm("province")


@pytest.mark.live
@pytest.mark.skipif(
    os.environ.get("GEOBOUNDARY_LIVE") != "1",
    reason="需要真实网络；设置 GEOBOUNDARY_LIVE=1 运行",
)
def test_live_fetch_cgaz_adm0(tmp_path):
    with CgazSource(
        cache=Cache(tmp_path / "cache"),
        dataset_root=tmp_path / "datasets",
    ) as source:
        result = source.fetch("ADM0", max_bytes=800 * 1024 * 1024)

    assert result.boundary.feature_count > 100
    assert result.provenance.release == CGAZ_RELEASE
    assert result.provenance.download_url.endswith("geoBoundariesCGAZ_ADM0.zip")
    assert Path(result.manifest_path).is_file()
    assert (Path(result.manifest_path).parent / "lockfile.json").is_file()
