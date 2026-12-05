"""生成可复现的边界几何精度报告。

用法：
    uv run python scripts/report_precision.py
    uv run python scripts/report_precision.py \
        --dataset fixture=tests/fixtures/geoboundaries/CHN_ADM1/boundary.geojson \
        --dataset datav=maps/data/china_boundary/datav_100000_full.json \
        --output docs/architecture/evidence/precision.json
"""

from __future__ import annotations

import argparse
import json
import sys
from datetime import UTC, datetime
from pathlib import Path

import geopandas as gpd
from shapely import make_valid

from geoboundary.precision import MAX_MEAN_SEGMENT_KM, profile_geometry

ROOT = Path(__file__).resolve().parents[1]

DEFAULT_DATASETS = (
    ("fixture_CHN_ADM1", "tests/fixtures/geoboundaries/CHN_ADM1/boundary.geojson"),
    ("datav_china_provinces", "maps/data/china_boundary/datav_100000_full.json"),
    (
        "naturalearth_CHN_ADM1",
        "maps/data/ne_adm1/naturalearth-CHN-ADM1-10m-efc597263373-3450f2e1/boundary.geojson",
    ),
    (
        "naturalearth_DEU_ADM1",
        "maps/data/ne_adm1/naturalearth-DEU-ADM1-10m-efc597263373-282ac95b/boundary.geojson",
    ),
    ("osm_shandong", "maps/data/osm/shandong_prefectures.geojson"),
)


def _load(path: Path) -> gpd.GeoDataFrame:
    frame = gpd.read_file(path)
    frame = frame.copy()
    frame["geometry"] = [
        make_valid(geometry) if geometry is not None else geometry
        for geometry in frame.geometry
    ]
    return frame


def _report_one(label: str, path: Path) -> dict:
    if not path.is_file():
        return {"label": label, "path": str(path), "status": "missing"}
    raw = gpd.read_file(path)
    invalid = sum(not geometry.is_valid for geometry in raw.geometry)
    frame = _load(path)
    profile = profile_geometry(frame)
    return {
        "label": label,
        "path": str(path.relative_to(ROOT)) if path.is_relative_to(ROOT) else str(path),
        "status": "measured",
        "invalid_geometries": invalid,
        "profile": profile,
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--dataset",
        action="append",
        default=[],
        metavar="LABEL=PATH",
        help="待测数据集，可重复；默认使用内置样例路径",
    )
    parser.add_argument("--output", type=Path, default=None, help="输出 JSON 路径")
    args = parser.parse_args(argv)

    datasets = DEFAULT_DATASETS
    if args.dataset:
        datasets = tuple(item.split("=", 1) for item in args.dataset)

    report = {
        "generated_at": datetime.now(UTC).isoformat(),
        "threshold_km": MAX_MEAN_SEGMENT_KM,
        "method": (
            "WGS84 geodesic (pyproj.Geod); "
            "invalid geometries repaired with shapely.make_valid"
        ),
        "datasets": [_report_one(label, Path(path)) for label, path in datasets],
    }

    text = json.dumps(report, ensure_ascii=False, indent=2)
    if args.output:
        args.output.parent.mkdir(parents=True, exist_ok=True)
        args.output.write_text(text + "\n", encoding="utf-8")
        print(f"written: {args.output}")
    else:
        print(text)

    for item in report["datasets"]:
        if item["status"] != "measured":
            print(f"{item['label']}: {item['status']}", file=sys.stderr)
            continue
        profile = item["profile"]
        print(
            f"{item['label']}: features={profile['features']} "
            f"vertices={profile['vertices']} "
            f"mean_segment_km={profile['mean_segment_km']} "
            f"max_feature_mean_segment_km={profile['max_feature_mean_segment_km']} "
            f"invalid={item['invalid_geometries']}"
        )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
