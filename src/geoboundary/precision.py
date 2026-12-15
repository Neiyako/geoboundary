"""几何精度画像：顶点密度、平均边长与面积。

用于识别"要素数量正确但几何被过度简化"的边界：geoBoundaries 的
simplified 与 full 可能来自同一份低精度上游（例如 Wikimedia SVG），
要素数一致并不代表几何精度足够。平均边长是跨源可比的粗糙度信号。
"""

from __future__ import annotations

import math
import statistics
from dataclasses import dataclass
from enum import StrEnum
from typing import Any

import geopandas as gpd
from pyproj import Geod
from shapely.geometry import MultiPolygon, Polygon
from shapely.geometry.base import BaseGeometry

from .errors import ValidationInputError

# 省级及以上制图的经验阈值：平均边长超过 5 km 时，边界折线明显可见。
MAX_MEAN_SEGMENT_KM = 5.0
_GEOD = Geod(ellps="WGS84")

# 0.2 mm 是常见印刷地图上人眼可分辨的最小线宽；容差 = 0.2 mm × 比例尺分母。
CARTOGRAPHIC_TOLERANCE_MM = 0.2


class PrecisionLevel(StrEnum):
    """处理精度等级（GeoBoundary 的处理策略，不是数据源精度承诺）。"""

    LOW = "low"
    MEDIUM = "medium"
    HIGH = "high"
    NATIVE = "native"


@dataclass(frozen=True)
class PrecisionPolicy:
    level: PrecisionLevel
    target_scale_denominator: int | None
    tolerance_m: float | None
    description: str


PRECISION_POLICIES: dict[PrecisionLevel, PrecisionPolicy] = {
    PrecisionLevel.LOW: PrecisionPolicy(
        level=PrecisionLevel.LOW,
        target_scale_denominator=5_000_000,
        tolerance_m=1_000.0,
        description="快速预览：1:500 万目标比例尺，简化参数 1000 m",
    ),
    PrecisionLevel.MEDIUM: PrecisionPolicy(
        level=PrecisionLevel.MEDIUM,
        target_scale_denominator=1_000_000,
        tolerance_m=200.0,
        description="一般地图展示：1:100 万目标比例尺，简化参数 200 m",
    ),
    PrecisionLevel.HIGH: PrecisionPolicy(
        level=PrecisionLevel.HIGH,
        target_scale_denominator=250_000,
        tolerance_m=50.0,
        description="科研分析与详细制图：1:25 万目标比例尺，简化参数 50 m",
    ),
    PrecisionLevel.NATIVE: PrecisionPolicy(
        level=PrecisionLevel.NATIVE,
        target_scale_denominator=None,
        tolerance_m=None,
        description="保留原始几何，不做简化",
    ),
}


def precision_policy(
    level: str | PrecisionLevel,
    *,
    tolerance_m: float | None = None,
    target_scale_denominator: int | None = None,
) -> PrecisionPolicy:
    """解析精度等级；显式容差/比例尺覆盖预设，并保持参数自洽。"""
    try:
        parsed = PrecisionLevel(str(level).casefold())
    except ValueError as exc:
        raise ValidationInputError(
            f"未知精度等级 {level!r}",
            suggestions=["可选：low、medium、high、native"],
        ) from exc
    base = PRECISION_POLICIES[parsed]
    if parsed is PrecisionLevel.NATIVE:
        if tolerance_m is not None or target_scale_denominator is not None:
            raise ValidationInputError(
                "native 等级保留原始几何，不接受容差或目标比例尺",
                suggestions=["需要简化时改用 low/medium/high，或显式传 tolerance_m"],
            )
        return base
    scale = target_scale_denominator
    tolerance = tolerance_m
    if scale is not None and scale <= 0:
        raise ValidationInputError(
            f"目标比例尺分母必须为正数，收到 {scale!r}",
        )
    if tolerance is None:
        if scale is None:
            scale = base.target_scale_denominator
        if scale is None or scale <= 0:
            raise ValidationInputError(
                f"目标比例尺分母必须为正数，收到 {scale!r}",
            )
        tolerance = CARTOGRAPHIC_TOLERANCE_MM / 1000.0 * float(scale)
    elif not math.isfinite(tolerance) or tolerance <= 0:
        raise ValidationInputError(
            f"简化容差必须为有限正数（米），收到 {tolerance}",
        )
    description = base.description
    if (
        tolerance != base.tolerance_m
        or (scale or base.target_scale_denominator)
        != base.target_scale_denominator
    ):
        description = (
            f"自定义策略：目标比例尺 1:{scale:,}，简化参数 {tolerance:g} m"
            if scale
            else f"自定义策略：简化参数 {tolerance:g} m"
        )
    return PrecisionPolicy(
        level=parsed,
        target_scale_denominator=scale,
        tolerance_m=float(tolerance),
        description=description,
    )


def _polygons(geometry: BaseGeometry | None) -> list[Polygon]:
    if geometry is None or geometry.is_empty:
        return []
    if isinstance(geometry, Polygon):
        return [geometry]
    if isinstance(geometry, MultiPolygon):
        return list(geometry.geoms)
    geoms = getattr(geometry, "geoms", None)
    if geoms is not None:
        result: list[Polygon] = []
        for part in geoms:
            result.extend(_polygons(part))
        return result
    return []


def _ring_stats(ring) -> tuple[int, float, float]:
    """返回 (段数, 总长 km, 最长段 km)。"""
    coords = list(ring.coords)
    if len(coords) < 2:
        return 0, 0.0, 0.0
    total = 0.0
    longest = 0.0
    for first, second in zip(coords, coords[1:], strict=False):
        _, _, distance = _GEOD.inv(first[0], first[1], second[0], second[1])
        length = abs(distance) / 1000.0
        total += length
        longest = max(longest, length)
    return len(coords) - 1, total, longest


def _feature_stats(geometry: BaseGeometry | None) -> dict[str, float]:
    polygons = _polygons(geometry)
    vertices = segments = 0
    length_km = longest_km = 0.0
    holes = 0
    for polygon in polygons:
        rings = [polygon.exterior, *polygon.interiors]
        holes += len(polygon.interiors)
        for ring in rings:
            ring_segments, ring_length, ring_longest = _ring_stats(ring)
            segments += ring_segments
            length_km += ring_length
            longest_km = max(longest_km, ring_longest)
    vertices = segments + sum(1 for _ in polygons) + holes  # 每个环的闭合点
    return {
        "polygons": len(polygons),
        "holes": holes,
        "vertices": vertices,
        "segments": segments,
        "length_km": length_km,
        "longest_km": longest_km,
        "mean_segment_km": (length_km / segments) if segments else 0.0,
    }


def profile_geometry(
    frame: gpd.GeoDataFrame,
    *,
    coarse_threshold_km: float = MAX_MEAN_SEGMENT_KM,
) -> dict[str, Any]:
    """计算数据集的几何精度画像；字段可序列化进 manifest。"""
    notes: list[str] = []
    if frame.crs is None:
        notes.append("CRS 未定义；坐标按 WGS84 经纬度解释")
    elif not frame.crs.is_geographic:
        # 自定义投影（如 Albers）的 to_epsg() 可能为 None，不能当作经纬度。
        frame = frame.to_crs(4326)
        notes.append("已重投影到 EPSG:4326 计算测地线长度")

    per_feature: list[dict[str, Any]] = []
    total_vertices = total_segments = 0
    total_length = 0.0
    longest = 0.0
    total_area = 0.0
    polygons = holes = 0
    name_column = next(
        (column for column in ("shapeName", "name", "NAME", "NAME_ZH") if column in frame.columns),
        None,
    )
    for position, (_index, row) in enumerate(frame.iterrows()):
        stats = _feature_stats(row.geometry)
        total_vertices += int(stats["vertices"])
        total_segments += int(stats["segments"])
        total_length += stats["length_km"]
        longest = max(longest, stats["longest_km"])
        polygons += int(stats["polygons"])
        holes += int(stats["holes"])
        if stats["polygons"]:
            area, _ = _GEOD.geometry_area_perimeter(row.geometry)
            total_area += abs(area) / 1e6
        name = row[name_column] if name_column else None
        per_feature.append(
            {
                "index": position,
                "name": None if name is None else str(name),
                "mean_segment_km": round(stats["mean_segment_km"], 3),
                "vertices": int(stats["vertices"]),
            }
        )

    means = [item["mean_segment_km"] for item in per_feature if item["vertices"] >= 2]
    coarse = sorted(
        (item for item in per_feature if item["mean_segment_km"] > coarse_threshold_km),
        key=lambda item: item["mean_segment_km"],
        reverse=True,
    )
    return {
        "features": len(frame),
        "polygons": polygons,
        "holes": holes,
        "vertices": total_vertices,
        "segments": total_segments,
        "mean_segment_km": round(total_length / total_segments, 3) if total_segments else None,
        "max_segment_km": round(longest, 3) if total_segments else None,
        "max_feature_mean_segment_km": max(means) if means else None,
        "median_feature_mean_segment_km": (
            round(statistics.median(means), 3) if means else None
        ),
        "area_km2": round(total_area, 3) if total_area else None,
        "coarse_threshold_km": coarse_threshold_km,
        "coarse_features": coarse[:5],
        "evaluated_with": "WGS84 geodesic (pyproj.Geod)",
        "notes": notes,
    }


__all__ = [
    "CARTOGRAPHIC_TOLERANCE_MM",
    "MAX_MEAN_SEGMENT_KM",
    "PRECISION_POLICIES",
    "PrecisionLevel",
    "PrecisionPolicy",
    "precision_policy",
    "profile_geometry",
]
