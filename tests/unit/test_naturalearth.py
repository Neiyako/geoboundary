from __future__ import annotations

import json
from pathlib import Path

import pytest

from geoboundary.errors import ChecksumError, NotFoundError, ValidationInputError
from geoboundary.sources.naturalearth import NATURAL_EARTH_FILES


def test_file_registry_is_complete_and_pinned():
    assert set(NATURAL_EARTH_FILES) == {
        (level, scale)
        for level in ("ADM0", "ADM1")
        for scale in ("10m", "50m", "110m")
    }
    for spec in NATURAL_EARTH_FILES.values():
        assert len(spec.sha256) == 64
        assert spec.url.startswith("https://naciscdn.org/naturalearth/5.1.2/")
        assert spec.size_bytes > 0


def test_fetch_sen_adm1(ne_source_factory, ne_records):
    record = next(item for item in ne_records if item["fixture"] == "SEN_ADM1")
    result = ne_source_factory().fetch("SEN", "ADM1", scale="10m")

    assert result.boundary.source_id == "naturalearth"
    assert result.boundary.feature_count == 14
    assert result.boundary.adm_unit_count is None
    assert result.boundary.license.name == "Public Domain"
    assert result.boundary.license.redistribution_allowed is True
    assert result.boundary.license.share_alike is False
    assert result.boundary.sha256 == record["zip_sha256"]
    assert result.provenance.release == "Natural Earth v5.1.2"
    assert result.provenance.parameters["scale"] == "10m"
    assert any("admUnitCount" in warning for warning in result.warnings)
    assert Path(result.dataset_path).is_file()
    assert Path(result.manifest_path).is_file()

    manifest = json.loads(Path(result.manifest_path).read_text(encoding="utf-8"))
    assert manifest["checksums"]["boundary.geojson"]
    assert manifest["checksums"]["metadata.json"]
    assert manifest["processing"]["file_sha256"] == record["zip_sha256"]
    assert manifest["sources"][0]["feature_count"] == 14
    assert manifest["licenses"][0]["name"] == "Public Domain"


def test_fetch_sen_adm0(ne_source_factory):
    result = ne_source_factory().fetch("SEN", "ADM0", scale="110m")
    assert result.boundary.feature_count == 1
    assert result.boundary.name == "Senegal"
    assert result.boundary.bbox is not None


def test_aoi_clip_keeps_dakar(ne_source_factory):
    result = ne_source_factory().fetch(
        "SEN",
        "ADM1",
        scale="10m",
        bbox=[-17.55, 14.62, -17.4, 14.88],
    )
    assert result.boundary.feature_count == 1
    assert any("AOI 裁剪" in warning for warning in result.warnings)
    manifest = json.loads(Path(result.manifest_path).read_text(encoding="utf-8"))
    assert manifest["processing"]["clip_dropped"] == 13
    assert manifest["processing"]["matched_features"] == 14
    assert manifest["processing"]["bbox"] == [-17.55, 14.62, -17.4, 14.88]


def test_aoi_outside_country_raises(ne_source_factory):
    with pytest.raises(NotFoundError):
        ne_source_factory().fetch(
            "SEN",
            "ADM1",
            scale="10m",
            bbox=[10.0, 10.0, 11.0, 11.0],
        )


def test_unknown_country_raises_not_found(ne_source_factory):
    with pytest.raises(NotFoundError):
        ne_source_factory().fetch("FRA", "ADM1", scale="10m")


def test_unsupported_level_and_scale(ne_source_factory):
    with pytest.raises(ValidationInputError):
        ne_source_factory().fetch("SEN", "ADM2", scale="10m")
    with pytest.raises(ValidationInputError):
        ne_source_factory().fetch("SEN", "ADM1", scale="5m")


def test_invalid_bbox(ne_source_factory):
    with pytest.raises(ValidationInputError):
        ne_source_factory().fetch("SEN", "ADM1", bbox=[0, 0, 1])
    with pytest.raises(ValidationInputError):
        ne_source_factory().fetch("SEN", "ADM1", bbox=[-10, -10, 10, -20])


def test_checksum_mismatch(ne_source_factory):
    with pytest.raises(ChecksumError):
        ne_source_factory(wrong_sha=True).fetch("SEN", "ADM1", scale="10m")
