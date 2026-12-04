from __future__ import annotations

import os
from pathlib import Path

import geopandas as gpd
import pytest

from geoboundary.cache import Cache
from geoboundary.export import export_boundary
from geoboundary.sources.geoboundaries import GeoBoundariesSource
from geoboundary.sources.naturalearth import NaturalEarthSource

pytestmark = [
    pytest.mark.live,
    pytest.mark.skipif(
        os.environ.get("GEOBOUNDARY_LIVE") != "1",
        reason="需要真实网络；设置 GEOBOUNDARY_LIVE=1 运行",
    ),
]

NE_ADM1_SHA256 = "efc59726337323058f9446210adc96673179cd344e053666ee3d28cb58ba2b05"


def test_live_two_source_sen_adm1(tmp_path):
    with (
        GeoBoundariesSource(
            cache=Cache(tmp_path / "gb-cache"),
            dataset_root=tmp_path / "gb",
        ) as geoboundaries,
        NaturalEarthSource(
            cache=Cache(tmp_path / "ne-cache"),
            dataset_root=tmp_path / "ne",
        ) as naturalearth,
    ):
        gb = geoboundaries.fetch("SEN", "ADM1")
        ne = naturalearth.fetch("SEN", "ADM1", scale="10m")

    assert gb.boundary.feature_count == 14
    assert gb.boundary.adm_unit_count == 14
    assert ne.boundary.feature_count == 14
    assert ne.boundary.sha256 == NE_ADM1_SHA256
    assert ne.provenance.release == "Natural Earth v5.1.2"
    assert ne.boundary.license.name == "Public Domain"

    output = tmp_path / "mixed.gpkg"
    result = export_boundary(
        [Path(gb.manifest_path).parent, Path(ne.manifest_path).parent],
        output,
    )
    assert result.verified is True
    assert result.feature_count == 28
    assert len(result.layers) == 2
    assert len(result.license_summary.obligations.attribution) == 2
    assert result.license_summary.obligations.share_alike is False
    for layer in result.layers:
        assert len(gpd.read_file(output, layer=layer.name)) == 14
