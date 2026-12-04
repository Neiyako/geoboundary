"""真实跨源验收：CGAZ ADM1（全球）筛出 SEN，与 geoBoundaries SEN ADM1 逐单元对比。"""

from __future__ import annotations

import os
import time

import geopandas as gpd
import pytest

from geoboundary.cache import Cache
from geoboundary.compare import compare_boundaries
from geoboundary.sources.cgaz import CgazSource
from geoboundary.sources.geoboundaries import GeoBoundariesSource

pytestmark = [
    pytest.mark.live,
    pytest.mark.skipif(
        os.environ.get("GEOBOUNDARY_LIVE") != "1",
        reason="需要真实网络；设置 GEOBOUNDARY_LIVE=1 运行",
    ),
]


def test_live_cgaz_adm1_subset_vs_geoboundaries_sen(tmp_path):
    started = time.perf_counter()
    with CgazSource(
        cache=Cache(tmp_path / "cgaz-cache"),
        dataset_root=tmp_path / "cgaz",
    ) as cgaz:
        cgaz_result = cgaz.fetch("ADM1", max_bytes=800 * 1024 * 1024)
    with GeoBoundariesSource(
        cache=Cache(tmp_path / "gb-cache"),
        dataset_root=tmp_path / "gb",
    ) as geoboundaries:
        gb_result = geoboundaries.fetch("SEN", "ADM1")

    frame = gpd.read_file(cgaz_result.dataset_path)
    assert "shapeGroup" in frame.columns
    subset = frame[frame["shapeGroup"] == "SEN"].copy()
    assert len(subset) >= 10
    subset_path = tmp_path / "cgaz_sen_adm1.geojson"
    subset.to_file(subset_path, driver="GeoJSON")

    comparison = compare_boundaries(subset_path, gb_result.dataset_path)
    elapsed = time.perf_counter() - started
    print(
        f"CGAZ global rows={len(frame)} SEN={len(subset)} "
        f"GB={gb_result.boundary.feature_count} matched={comparison.matched_count} "
        f"left_only={comparison.left_only_count} right_only={comparison.right_only_count} "
        f"mismatch={comparison.geometry_mismatch_count} elapsed={elapsed:.1f}s"
    )

    assert gb_result.boundary.feature_count == 14
    assert comparison.matched_count >= 10
    assert comparison.matched_count + comparison.left_only_count == len(subset)
    assert comparison.matched_count + comparison.right_only_count == 14
