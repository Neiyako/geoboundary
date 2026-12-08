"""几何精度基准：解析真值用例 + 可选真实参考数据。

用法：
    PYTHONPATH=src uv run python benchmarks/bench_accuracy.py \
        --json /tmp/accuracy.json --markdown /tmp/accuracy.md

    # 可选：对本地真实数据计算跨源指标（不提交数据集）
    PYTHONPATH=src uv run python benchmarks/bench_accuracy.py \
        --reference ~/data/reference.geojson --actual ~/data/actual.geojson \
        --json /tmp/accuracy.json

真值用例使用解析可计算的几何（正方形/缩放/平移/带洞多部件），期望值由公式给出，
不依赖任何外部数据。真实参考数据缺失时标记 NOT_RUN，绝不写成通过。
"""

from __future__ import annotations

import argparse
import json
import platform
import time
import tracemalloc
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import geopandas as gpd
import shapely
from shapely.geometry import MultiPolygon, Polygon, shape

from geoboundary import __version__
from geoboundary.compare import compare_boundaries
from geoboundary.crs import metric_crs_plan
from geoboundary.geometry import normalize_feature_collection
from geoboundary.simplify import simplify_dataset

ACCURACY_TOLERANCE = {
    "area_m2": 1e-3,
    "distance_m": 1e-6,
    "ratio": 1e-9,
}


@dataclass
class CaseResult:
    case_id: str
    description: str
    status: str
    expected: dict[str, Any] = field(default_factory=dict)
    observed: dict[str, Any] = field(default_factory=dict)
    tolerance: dict[str, Any] = field(default_factory=dict)
    evidence: str = ""
    elapsed_s: float = 0.0
    peak_memory_kb: float = 0.0


def _square(x0: float, y0: float, size: float) -> Polygon:
    return Polygon(
        [(x0, y0), (x0 + size, y0), (x0 + size, y0 + size), (x0, y0 + size)]
    )


def _pair_frame(geometries: list[Polygon]) -> gpd.GeoDataFrame:
    return gpd.GeoDataFrame(
        {"name": ["unit"] * len(geometries)},
        geometry=geometries,
        crs="EPSG:32631",
    )


def _polygon_counts(geometries: list[Any]) -> tuple[int, int]:
    polygons = holes = 0
    for geometry in geometries:
        if isinstance(geometry, Polygon):
            parts = [geometry]
        elif isinstance(geometry, MultiPolygon):
            parts = list(geometry.geoms)
        else:
            parts = []
        for part in parts:
            polygons += 1
            holes += len(part.interiors)
    return polygons, holes


def _measure(function: Callable[[], CaseResult]) -> CaseResult:
    tracemalloc.start()
    started = time.perf_counter()
    result = function()
    result.elapsed_s = round(time.perf_counter() - started, 4)
    _current, peak = tracemalloc.get_traced_memory()
    result.peak_memory_kb = round(peak / 1024.0, 1)
    tracemalloc.stop()
    return result


def _close(actual: float | None, expected: float, key: str) -> bool:
    if actual is None:
        return False
    tolerance = ACCURACY_TOLERANCE[key]
    return abs(float(actual) - expected) <= max(tolerance, abs(expected) * 1e-9)


def case_identical() -> CaseResult:
    frame = _pair_frame([_square(0, 0, 1000)])
    report = compare_boundaries(frame, frame, target_crs="EPSG:32631")
    match = report.matches[0]
    observed = {
        "iou": match.iou,
        "symmetric_difference_m2": match.symmetric_difference_m2,
        "hausdorff_m": match.hausdorff_m,
    }
    passed = (
        _close(match.iou, 1.0, "ratio")
        and _close(match.symmetric_difference_m2, 0.0, "area_m2")
        and _close(match.hausdorff_m, 0.0, "distance_m")
    )
    return CaseResult(
        case_id="identical",
        description="同一面：IoU=1、对称差=0、Hausdorff=0",
        status="PASS" if passed else "FAIL",
        expected={"iou": 1.0, "symmetric_difference_m2": 0.0, "hausdorff_m": 0.0},
        observed=observed,
        tolerance=ACCURACY_TOLERANCE,
        evidence="compare_boundaries(EPSG:32631) 解析真值",
    )


def case_translated_square() -> CaseResult:
    left = _pair_frame([_square(0, 0, 1000)])
    right = _pair_frame([_square(250, 0, 1000)])
    report = compare_boundaries(left, right, target_crs="EPSG:32631")
    match = report.matches[0]
    expected = {
        "iou": 0.6,
        "symmetric_difference_m2": 500_000.0,
        "hausdorff_m": 250.0,
        "centroid_distance_m": 250.0,
        "area_error_ratio": 0.0,
    }
    observed = {
        "iou": match.iou,
        "symmetric_difference_m2": match.symmetric_difference_m2,
        "hausdorff_m": match.hausdorff_m,
        "centroid_distance_m": match.centroid_distance_m,
        "area_error_ratio": match.area_error_ratio,
    }
    passed = (
        _close(match.iou, expected["iou"], "ratio")
        and _close(
            match.symmetric_difference_m2, expected["symmetric_difference_m2"], "area_m2"
        )
        and _close(match.hausdorff_m, expected["hausdorff_m"], "distance_m")
        and _close(
            match.centroid_distance_m, expected["centroid_distance_m"], "distance_m"
        )
        and _close(match.area_error_ratio, expected["area_error_ratio"], "ratio")
    )
    return CaseResult(
        case_id="translated_square",
        description="1000 m 方形平移 250 m：IoU=0.6、对称差=500000 m²、Hausdorff=250 m",
        status="PASS" if passed else "FAIL",
        expected=expected,
        observed=observed,
        tolerance=ACCURACY_TOLERANCE,
        evidence="解析公式；compare_boundaries(EPSG:32631)",
    )


def case_scaled_square() -> CaseResult:
    left = _pair_frame([_square(0, 0, 1000)])
    right = _pair_frame([_square(0, 0, 1100)])
    report = compare_boundaries(left, right, target_crs="EPSG:32631")
    match = report.matches[0]
    expected = {
        "iou": 1 / 1.21,
        "area_error_ratio": 0.21,
        "symmetric_difference_ratio": 210_000.0 / 1_210_000.0,
        "hausdorff_m": 100.0 * 2**0.5,
    }
    observed = {
        "iou": match.iou,
        "area_error_ratio": match.area_error_ratio,
        "symmetric_difference_ratio": (
            (match.symmetric_difference_m2 or 0.0) / 1_210_000.0
        ),
        "hausdorff_m": match.hausdorff_m,
    }
    passed = (
        _close(match.iou, expected["iou"], "ratio")
        and _close(match.area_error_ratio, expected["area_error_ratio"], "ratio")
        and _close(
            observed["symmetric_difference_ratio"],
            expected["symmetric_difference_ratio"],
            "ratio",
        )
        and _close(match.hausdorff_m, expected["hausdorff_m"], "distance_m")
    )
    return CaseResult(
        case_id="scaled_square",
        description="1000 m 方形放大到 1100 m：IoU≈0.8264、面积误差=0.21、Hausdorff=100√2 m",
        status="PASS" if passed else "FAIL",
        expected=expected,
        observed=observed,
        tolerance=ACCURACY_TOLERANCE,
        evidence="解析公式；对称差/原面积作为面积误差",
    )


def case_islands_and_holes(tmp_path: Path) -> CaseResult:
    main = Polygon(
        [(0, 0), (1, 0), (1, 1), (0, 1)],
        [[(0.3, 0.3), (0.3, 0.5), (0.5, 0.5), (0.5, 0.3)]],
    )
    island = Polygon([(1.2, 0), (1.25, 0), (1.25, 0.05), (1.2, 0.05)])
    source = tmp_path / "islands.geojson"
    gpd.GeoDataFrame(
        {"name": ["multi"]},
        geometry=[MultiPolygon([main, island])],
        crs="EPSG:4326",
    ).to_file(source, driver="GeoJSON", index=False)
    report = simplify_dataset(
        source,
        level="low",
        output_path=tmp_path / "islands.out.geojson",
        overwrite=True,
    )
    expected = {"polygons": 2, "holes": 1}
    output_polygons, output_holes = _polygon_counts(
        list(gpd.read_file(tmp_path / "islands.out.geojson").geometry)
    )
    observed = {
        "report_polygons": report.after.polygons,
        "report_holes": report.after.holes,
        "output_polygons": output_polygons,
        "output_holes": output_holes,
    }
    passed = (
        report.after.polygons == expected["polygons"]
        and report.after.holes == expected["holes"]
        and output_polygons == expected["polygons"]
        and output_holes == expected["holes"]
        and report.rejected_features == 0
    )
    return CaseResult(
        case_id="islands_and_holes",
        description="带洞主面 + 小岛在 low 简化后仍为 2 个面、1 个内环",
        status="PASS" if passed else "FAIL",
        expected=expected,
        observed=observed,
        tolerance={"count": 0},
        evidence="simplify_dataset(level=low)；部件/内环保护",
    )


def case_antimeridian() -> CaseResult:
    fixture = (
        Path(__file__).resolve().parents[1]
        / "tests"
        / "fixtures"
        / "antimeridian"
        / "antimeridian.geojson"
    )
    payload = json.loads(fixture.read_text(encoding="utf-8"))
    fixed, profile, _notes = normalize_feature_collection(payload)
    geometries = [shape(feature["geometry"]) for feature in fixed["features"]]
    expected = {"empty_after": 0, "invalid_after": 0, "antimeridian_fixed": 1}
    observed = {
        "empty_after": profile.empty_after,
        "invalid_after": profile.invalid_after,
        "antimeridian_fixed": profile.antimeridian_fixed,
        "geometries": len(geometries),
    }
    passed = (
        profile.empty_after == 0
        and profile.invalid_after == 0
        and profile.antimeridian_fixed >= 1
        and all(not geometry.is_empty for geometry in geometries)
    )
    return CaseResult(
        case_id="antimeridian",
        description="反经线 fixture 拆分后无空/无效几何",
        status="PASS" if passed else "FAIL",
        expected=expected,
        observed=observed,
        tolerance={"count": 0},
        evidence="geometry.normalize_feature_collection；tests/fixtures/antimeridian",
    )


def case_metric_crs() -> CaseResult:
    polar = gpd.GeoDataFrame(
        {"name": ["polar"]},
        geometry=[Polygon([(-180, -90), (180, -90), (180, -70), (-180, -70)])],
        crs="EPSG:4326",
    )
    plan = metric_crs_plan(polar)
    expected = {"method": "polar_equal_area", "crs": "EPSG:6932"}
    observed = {"method": plan.method, "crs": plan.crs}
    passed = observed == expected
    return CaseResult(
        case_id="metric_crs_polar",
        description="宽极区选择 EASE-Grid 2.0 南极等积投影 EPSG:6932",
        status="PASS" if passed else "FAIL",
        expected=expected,
        observed=observed,
        tolerance={"exact": True},
        evidence="crs.metric_crs_plan；理由写入报告",
    )


def real_reference_case(reference: Path | None, actual: Path | None) -> CaseResult:
    if reference is None or actual is None:
        return CaseResult(
            case_id="real_reference",
            description="本地真实参考数据跨源对比",
            status="NOT_RUN",
            evidence="未提供 --reference/--actual；不虚构参考数据，不计为通过",
        )
    report = compare_boundaries(reference, actual)
    return CaseResult(
        case_id="real_reference",
        description="本地真实参考数据跨源对比（指标仅描述差异，不宣判真值）",
        status="MEASURED",
        observed={
            "verdict": report.verdict.value,
            "comparison_crs": report.comparison_crs,
            "matched_count": report.matched_count,
            "left_only_count": report.left_only_count,
            "right_only_count": report.right_only_count,
            "boundary_iou": report.boundary_iou,
            "boundary_symmetric_difference_m2": report.boundary_symmetric_difference_m2,
            "boundary_hausdorff_m": report.boundary_hausdorff_m,
        },
        evidence="compare_boundaries；参考数据版本/许可由调用方 manifest 负责",
    )


def run(reference: Path | None, actual: Path | None, workdir: Path) -> dict[str, Any]:
    results = [
        _measure(case_identical),
        _measure(case_translated_square),
        _measure(case_scaled_square),
        _measure(lambda: case_islands_and_holes(workdir)),
        _measure(case_antimeridian),
        _measure(case_metric_crs),
        _measure(lambda: real_reference_case(reference, actual)),
    ]
    summary = {
        "PASS": sum(1 for item in results if item.status == "PASS"),
        "FAIL": sum(1 for item in results if item.status == "FAIL"),
        "MEASURED": sum(1 for item in results if item.status == "MEASURED"),
        "NOT_RUN": sum(1 for item in results if item.status == "NOT_RUN"),
    }
    return {
        "schema_version": "1.0",
        "generated_at": datetime.now(UTC).isoformat(),
        "tool_versions": {
            "geoboundary": __version__,
            "python": platform.python_version(),
            "geopandas": gpd.__version__,
            "shapely": shapely.__version__,
        },
        "summary": summary,
        "cases": [item.__dict__ for item in results],
        "limits": [
            "解析真值用例只验证指标实现，不代表任何真实行政边界的空间准确度。",
            "真实参考数据按本地路径读取，不随仓库分发；缺失时 NOT_RUN。",
            "不同来源的行政边界定义可能不同，跨源差异不等于处理误差。",
        ],
    }


def render_markdown(payload: dict[str, Any]) -> str:
    lines = [
        "# GeoBoundary 精度基准",
        "",
        f"- 生成时间：{payload['generated_at']}",
        f"- 版本：{payload['tool_versions']['geoboundary']}",
        f"- 汇总：PASS {payload['summary']['PASS']} / FAIL {payload['summary']['FAIL']} / "
        f"MEASURED {payload['summary']['MEASURED']} / NOT_RUN {payload['summary']['NOT_RUN']}",
        "",
        "| 用例 | 状态 | 说明 | 耗时 s | 峰值内存 KB |",
        "|---|---|---|---:|---:|",
    ]
    for case in payload["cases"]:
        lines.append(
            f"| `{case['case_id']}` | {case['status']} | {case['description']} | "
            f"{case['elapsed_s']} | {case['peak_memory_kb']} |"
        )
    lines.extend(["", "## 限制", ""])
    lines.extend(f"- {item}" for item in payload["limits"])
    return "\n".join(lines) + "\n"


def main() -> int:
    parser = argparse.ArgumentParser(description="GeoBoundary 几何精度基准")
    parser.add_argument("--json", type=Path, help="JSON 报告输出路径")
    parser.add_argument("--markdown", type=Path, help="Markdown 报告输出路径")
    parser.add_argument("--reference", type=Path, help="本地真实参考数据路径")
    parser.add_argument("--actual", type=Path, help="本地待测数据路径")
    args = parser.parse_args()

    import tempfile

    with tempfile.TemporaryDirectory(prefix="gb-bench-") as tmp:
        payload = run(args.reference, args.actual, Path(tmp))
    if args.json:
        args.json.parent.mkdir(parents=True, exist_ok=True)
        args.json.write_text(
            json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8"
        )
    if args.markdown:
        args.markdown.parent.mkdir(parents=True, exist_ok=True)
        args.markdown.write_text(render_markdown(payload), encoding="utf-8")
    print(json.dumps(payload["summary"], ensure_ascii=False))
    return 1 if payload["summary"]["FAIL"] else 0


if __name__ == "__main__":
    raise SystemExit(main())
