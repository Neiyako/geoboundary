from __future__ import annotations

import hashlib
import json
from pathlib import Path

import httpx
import pytest

from geoboundary.cache import Cache
from geoboundary.errors import (
    ChecksumError,
    FeatureCountMismatchError,
    NotFoundError,
    SourceError,
    ValidationInputError,
)
from geoboundary.sources.geoboundaries import (
    CATALOG_URL,
    METADATA_URL,
    GeoBoundariesSource,
    normalize_adm,
    normalize_iso3,
    parse_catalog,
)


def test_parse_catalog(catalog_payload):
    catalog = parse_catalog(catalog_payload)
    assert catalog.version == "gb80"
    assert catalog.snapshot_id
    entry = catalog.find("SEN", "ADM1")
    assert entry is not None
    assert "ADM1" in catalog.levels_for("SEN")
    assert catalog.country_names()["SEN"] == "Senegal"


def _sen_source(
    source_factory,
    handler_factory,
    sen_metadata,
    sen_boundary_bytes,
    sen_record,
    *,
    metadata_status: int = 200,
    sha_header: str | None = "valid",
    adm_unit_count: int | None = None,
    license_name: str | None = None,
):
    metadata = dict(sen_metadata)
    download_url = "https://example.test/geoBoundaries-SEN-ADM1_simplified.geojson"
    metadata["simplifiedGeometryGeoJSON"] = download_url
    if adm_unit_count is not None:
        metadata["admUnitCount"] = str(adm_unit_count)
    if license_name is not None:
        metadata["boundaryLicense"] = license_name
    header = sen_record["boundary_sha256"] if sha_header == "valid" else sha_header
    handler = handler_factory(
        metadata,
        sen_boundary_bytes,
        metadata_url=METADATA_URL.format(iso3="SEN", adm="ADM1"),
        download_url=download_url,
        metadata_status=metadata_status,
        sha_header=header,
    )
    return source_factory(handler)


def test_fetch_sen_adm1(
    source_factory,
    handler_factory,
    sen_metadata,
    sen_boundary_bytes,
    sen_record,
):
    source = _sen_source(
        source_factory,
        handler_factory,
        sen_metadata,
        sen_boundary_bytes,
        sen_record,
    )
    result = source.fetch("SEN", "ADM1")

    assert result.boundary.feature_count == 14
    assert result.boundary.adm_unit_count == 14
    assert result.boundary.license.name.startswith("Creative Commons Attribution 3.0")
    assert result.boundary.license.commercial_use is True
    assert result.boundary.license.share_alike is False
    assert result.boundary.sha256 == sen_record["boundary_sha256"]
    assert result.boundary.bbox is not None
    assert result.provenance.release == "gb80"
    assert Path(result.dataset_path).is_file()
    assert Path(result.manifest_path).is_file()

    manifest = json.loads(Path(result.manifest_path).read_text(encoding="utf-8"))
    assert manifest["checksums"]["boundary.geojson"] == sen_record["boundary_sha256"]
    assert manifest["processing"]["variant"] == "simplified"
    assert manifest["provenance"]["release"] == "gb80"
    assert manifest["provenance"]["snapshot_id"]
    assert manifest["provenance"]["sha256"] == sen_record["boundary_sha256"]
    assert manifest["sources"][0]["feature_count"] == 14


def test_checksum_mismatch(
    source_factory,
    handler_factory,
    sen_metadata,
    sen_boundary_bytes,
    sen_record,
):
    source = _sen_source(
        source_factory,
        handler_factory,
        sen_metadata,
        sen_boundary_bytes,
        sen_record,
        sha_header="0" * 64,
    )
    with pytest.raises(ChecksumError):
        source.fetch("SEN", "ADM1")


def test_feature_count_mismatch(
    source_factory,
    handler_factory,
    sen_metadata,
    sen_boundary_bytes,
    sen_record,
):
    source = _sen_source(
        source_factory,
        handler_factory,
        sen_metadata,
        sen_boundary_bytes,
        sen_record,
        adm_unit_count=99,
    )
    with pytest.raises(FeatureCountMismatchError):
        source.fetch("SEN", "ADM1")


def test_metadata_404_falls_back_to_catalog(
    source_factory,
    handler_factory,
    catalog_payload,
    sen_boundary_bytes,
    sen_record,
):
    catalog = parse_catalog(catalog_payload)
    entry = catalog.find("SEN", "ADM1")
    assert entry is not None
    download_url = entry.metadata["simplifiedGeometryGeoJSON"]
    handler = handler_factory(
        {},
        sen_boundary_bytes,
        metadata_url=METADATA_URL.format(iso3="SEN", adm="ADM1"),
        download_url=download_url,
        metadata_status=404,
        sha_header=sen_record["boundary_sha256"],
    )
    source = source_factory(handler)
    result = source.fetch("SEN", "ADM1")

    assert any("回退" in warning for warning in result.warnings)
    assert result.boundary.feature_count == 14


def test_unknown_license_keeps_flags_none(
    source_factory,
    handler_factory,
    sen_metadata,
    sen_boundary_bytes,
    sen_record,
):
    source = _sen_source(
        source_factory,
        handler_factory,
        sen_metadata,
        sen_boundary_bytes,
        sen_record,
        license_name="Mystery License 9.9",
    )
    result = source.fetch("SEN", "ADM1")

    assert result.boundary.license.commercial_use is None
    assert result.boundary.license.redistribution_allowed is None
    assert result.boundary.license.share_alike is None
    assert any("未在标准映射" in warning for warning in result.warnings)


def test_second_fetch_hits_download_cache(
    source_factory,
    handler_factory,
    sen_metadata,
    sen_boundary_bytes,
    sen_record,
):
    metadata = dict(sen_metadata)
    download_url = "https://example.test/geoBoundaries-SEN-ADM1_simplified.geojson"
    metadata["simplifiedGeometryGeoJSON"] = download_url
    base = handler_factory(
        metadata,
        sen_boundary_bytes,
        metadata_url=METADATA_URL.format(iso3="SEN", adm="ADM1"),
        download_url=download_url,
        sha_header=sen_record["boundary_sha256"],
    )
    downloads = {"count": 0}

    def handler(request: httpx.Request) -> httpx.Response:
        if str(request.url) == download_url:
            downloads["count"] += 1
        return base(request)

    source = source_factory(handler)
    source.fetch("SEN", "ADM1")
    source.fetch("SEN", "ADM1")
    assert downloads["count"] == 1


def test_unknown_boundary_raises_not_found(source_factory):
    source = source_factory(lambda request: httpx.Response(404))
    with pytest.raises(NotFoundError):
        source.fetch("XXX", "ADM1")


def test_normalizers():
    assert normalize_iso3(" sen ") == "SEN"
    assert normalize_adm("adm1") == "ADM1"
    with pytest.raises(ValidationInputError):
        normalize_iso3("SENEGAL")


def test_corrupt_cached_catalog_returns_structured_error(tmp_path):
    cache = Cache(tmp_path / "cache")
    bad = b"<html>not json</html>"
    digest = hashlib.sha256(bad).hexdigest()
    (cache.root / digest).write_bytes(bad)
    entry_dir = cache.root / Cache._key(CATALOG_URL)
    entry_dir.mkdir(parents=True, exist_ok=True)
    (entry_dir / "meta.json").write_text(
        json.dumps(
            {
                "url": CATALOG_URL,
                "sha256": digest,
                "size_bytes": len(bad),
                "content_type": None,
                "fetched_at": "2026-01-01T00:00:00+00:00",
            }
        ),
        encoding="utf-8",
    )
    client = httpx.Client(
        transport=httpx.MockTransport(lambda request: httpx.Response(404))
    )
    source = GeoBoundariesSource(
        client=client, cache=cache, dataset_root=tmp_path / "datasets"
    )
    with pytest.raises(SourceError) as excinfo:
        source.catalog()
    assert excinfo.value.code == "catalog_invalid"
