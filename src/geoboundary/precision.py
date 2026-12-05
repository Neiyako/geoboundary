"""几何精度画像：顶点密度、平均边长与面积。

用于识别"要素数量正确但几何被过度简化"的边界：geoBoundaries 的
simplified 与 full 可能来自同一份低精度上游（例如 Wikimedia SVG），
要素数一致并不代表几何精度足够。平均边长是跨源可比的粗糙度信号。
"""

from __future__ import annotations

import statistics
from typing import Any

import geopandas as gpd
from pyproj import Geod
from shapely.geometry import MultiPolygon, Polygon
from shapely.geometry.base import BaseGeometry

# 省级及以上制图的经验阈值：平均边长超过 5 km 时，边界折线明显可见。
MAX_MEAN_SEGMENT_KM = 5.0
_GEOD = Geod(ellps="WGS84")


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
    for (x1, y1), (x2, y2) in zip(coords, coords[1:], strict=False):
        _, _, distance = _GEOD.inv(x1, y1, x2, y2)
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


__all__ = ["MAX_MEAN_SEGMENT_KM", "profile_geometry"]
