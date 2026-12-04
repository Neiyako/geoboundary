"""核心路径基准：fingerprint / compare / coverage / validate（合成网格，可复现）。

用法：
    PYTHONPATH=src uv run --no-sync python benchmarks/bench_core.py
    PYTHONPATH=src uv run --no-sync python benchmarks/bench_core.py --sizes 1000 5000 --json

不承诺 SLA；只记录同一台机器上的相对成本，供 M6 验收与回归对比。
"""

from __future__ import annotations

import argparse
import json
import math
import tempfile
import time
from collections.abc import Callable
from pathlib import Path

import geopandas as gpd
from shapely.geometry import Polygon

from geoboundary.compare import compare_boundaries
from geoboundary.coverage import check_coverage
from geoboundary.fingerprint import frame_fingerprint
from geoboundary.quality.geoqc_adapter import validate_dataset


def _grid(count: int) -> gpd.GeoDataFrame:
    side = max(1, math.ceil(math.sqrt(count)))
    names: list[str] = []
    geometries: list[Polygon] = []
    for index in range(count):
        row, column = divmod(index, side)
        x = column * 0.01
        y = row * 0.01
        names.append(f"Unit {index:05d}")
        geometries.append(
            Polygon([(x, y), (x + 0.009, y), (x + 0.009, y + 0.009), (x, y + 0.009)])
        )
    return gpd.GeoDataFrame({"name": names}, geometry=geometries, crs="EPSG:4326")


def _time(fn: Callable[[], object]) -> float:
    started = time.perf_counter()
    fn()
    return round(time.perf_counter() - started, 3)


def _benchmark(count: int, *, with_validate: bool) -> dict[str, object]:
    frame = _grid(count)
    shifted = frame.copy()
    shifted.geometry = frame.geometry.translate(0.0001, 0.0001)
    names = frame["name"].tolist()
    result: dict[str, object] = {"units": count}
    result["fingerprint_s"] = _time(lambda: frame_fingerprint(frame))
    result["compare_s"] = _time(
        lambda: compare_boundaries(frame, shifted, min_iou=0.9)
    )
    result["coverage_s"] = _time(
        lambda: check_coverage(frame, expected_units=names)
    )
    if with_validate:
        with tempfile.TemporaryDirectory(prefix="geoboundary-bench-") as directory:
            path = Path(directory) / "grid.geojson"
            frame.to_file(path, driver="GeoJSON")
            result["validate_s"] = _time(lambda: validate_dataset(path))
    return result


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--sizes", nargs="+", type=int, default=[1000, 5000])
    parser.add_argument("--json", action="store_true")
    parser.add_argument("--skip-validate", action="store_true")
    args = parser.parse_args()

    rows = [
        _benchmark(size, with_validate=not args.skip_validate)
        for size in args.sizes
    ]
    if args.json:
        print(json.dumps(rows, ensure_ascii=False, indent=2))
        return
    header = f"{'units':>6} {'fingerprint':>12} {'compare':>10} {'coverage':>10} {'validate':>10}"
    print(header)
    for row in rows:
        print(
            f"{row['units']:>6} {row['fingerprint_s']:>12} {row['compare_s']:>10}"
            f" {row['coverage_s']:>10} {row.get('validate_s', '-'):>10}"
        )


if __name__ == "__main__":
    main()
