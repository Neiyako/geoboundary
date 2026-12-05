"""真实 wkls（Overture Divisions）验收：解析国家并从 Overture 取多边形几何。"""

from __future__ import annotations

import importlib.util
import json
import os
from pathlib import Path

import pytest
from shapely.geometry import shape

from geoboundary.sources.wkls import WklsSource

pytestmark = [
    pytest.mark.live,
    pytest.mark.skipif(
        os.environ.get("GEOBOUNDARY_LIVE") != "1",
        reason="需要真实网络；设置 GEOBOUNDARY_LIVE=1 运行",
    ),
    pytest.mark.skipif(
        importlib.util.find_spec("wkls") is None,
        reason="overture optional extra not installed",
    ),
]


def test_live_wkls_resolve_and_fetch_senegal(tmp_path):
    source = WklsSource(dataset_root=tmp_path / "wkls")

    candidates = source.resolve("SEN")
    assert candidates, "wkls 应返回塞内加尔候选"
    country = next((item for item in candidates if item.level == "country"), None)
    assert country is not None
    assert country.path is not None and country.path.startswith("wkls.by_id('")

    result = source.fetch(country.path, output_dir=tmp_path / "out")

    assert result.boundary.feature_count == 1
    assert result.boundary.iso2 == "SN"
    assert result.boundary.license.share_alike is True
    assert Path(result.manifest_path).is_file()
    assert (Path(result.manifest_path).parent / "lockfile.json").is_file()

    payload = json.loads(Path(result.dataset_path).read_text(encoding="utf-8"))
    assert payload["type"] == "FeatureCollection"
    assert len(payload["features"]) == 1
    geometry = shape(payload["features"][0]["geometry"])
    assert geometry.geom_type in {"Polygon", "MultiPolygon"}
    assert not geometry.is_empty
    assert geometry.area > 0.01

    bbox = result.boundary.bbox or list(geometry.bounds)
    minx, miny, maxx, maxy = bbox
    assert -18.0 < minx < -11.0
    assert -18.0 < maxx < -11.0
    assert 12.0 < miny < 17.0
    assert 12.0 < maxy < 17.0
