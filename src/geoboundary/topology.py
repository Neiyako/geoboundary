"""同一图层内的拓扑证据。

GeoQC 可用时，重叠/缝隙由 GeoQC 的声明的拓扑规则计算；本模块始终补充
GeoQC 默认不覆盖的结构检查：环闭合、连续重复顶点、退化面、重投影后有效性，
并在 GeoQC 缺失时回退计算重叠面积与被包围缝隙。

所有面积/距离都在米制投影下计算；阈值是显式常量，不随数据静默变化。
"""

from __future__ import annotations

from typing import Any

import geopandas as gpd
import shapely
from shapely.geometry import MultiPolygon, Polygon
from shapely.geometry.base import BaseGeometry
from shapely.strtree import STRtree

from .crs import metric_crs_plan
from .models import CheckStatus, QualityCheck

MIN_OVERLAP_AREA_M2 = 1.0
MIN_GAP_AREA_M2 = 1.0
MAX_REPORTED_PAIRS = 5


def structural_checks(frame: gpd.GeoDataFrame) -> list[QualityCheck]:
    """环闭合、连续重复顶点、退化面；不修改输入。"""
    rings_total = 0
    unclosed: list[int] = []
    duplicate_total = 0
    duplicate_features: list[int] = []
    degenerate: list[int] = []
    for index, geometry in enumerate(frame.geometry):
        polygons = _polygons(geometry)
        for polygon in polygons:
            for ring in (polygon.exterior, *polygon.interiors):
                rings_total += 1
                coordinates = list(ring.coords)
                if not coordinates:
                    continue
                if coordinates[0] != coordinates[-1]:
                    unclosed.append(index)
                duplicates = _consecutive_duplicates(coordinates)
                if duplicates:
                    duplicate_total += duplicates
                    duplicate_features.append(index)
            if polygon.area == 0.0:
                degenerate.append(index)

    checks = [
        QualityCheck(
            check_id="geometry.rings",
            category="geometry",
            status=CheckStatus.FAIL if unclosed else CheckStatus.PASS,
            message=(
                f"{len(set(unclosed))} 个要素存在未闭合环"
                if unclosed
                else f"{rings_total} 个环全部闭合"
            ),
            threshold="所有环首尾坐标一致",
            observed={"rings": rings_total, "unclosed_features": sorted(set(unclosed))[:20]},
            evidence=f"要素索引: {sorted(set(unclosed))[:20]}" if unclosed else None,
        ),
        QualityCheck(
            check_id="geometry.duplicate_vertices",
            category="geometry",
            status=CheckStatus.WARN if duplicate_total else CheckStatus.PASS,
            message=(
                f"连续重复顶点 {duplicate_total} 处，涉及 {len(set(duplicate_features))} 个要素"
                if duplicate_total
                else "未发现连续重复顶点"
            ),
            threshold="0 处连续重复顶点",
            observed={
                "duplicates": duplicate_total,
                "features": sorted(set(duplicate_features))[:20],
            },
        ),
        QualityCheck(
            check_id="geometry.degenerate",
            category="geometry",
            status=CheckStatus.FAIL if degenerate else CheckStatus.PASS,
            message=(
                f"零面积面要素 {len(set(degenerate))} 个"
                if degenerate
                else "未发现零面积面要素"
            ),
            threshold="0 个零面积面",
            observed={"features": sorted(set(degenerate))[:20]},
        ),
        _duplicate_geometry_check(frame),
    ]
    return checks


def _duplicate_geometry_check(frame: gpd.GeoDataFrame) -> QualityCheck:
    fingerprints: dict[bytes, int] = {}
    for geometry in frame.geometry:
        if geometry is None or geometry.is_empty:
            continue
        fingerprint = shapely.to_wkb(geometry)
        fingerprints[fingerprint] = fingerprints.get(fingerprint, 0) + 1
    duplicate_count = sum(count - 1 for count in fingerprints.values() if count > 1)
    return QualityCheck(
        check_id="geometry.duplicate_geometries",
        category="geometry",
        status=CheckStatus.WARN if duplicate_count else CheckStatus.PASS,
        message=(
            f"完全重复的几何 {duplicate_count} 个"
            if duplicate_count
            else "未发现完全重复的几何"
        ),
        threshold="0 个重复几何",
        observed={"duplicates": duplicate_count},
    )


def reprojection_check(frame: gpd.GeoDataFrame) -> QualityCheck:
    """重投影到米制 CRS 后重新验证几何有效性。"""
    if frame.crs is None:
        return QualityCheck(
            check_id="geometry.reprojected_valid",
            category="geometry",
            status=CheckStatus.NOT_RUN,
            message="数据缺少 CRS，无法验证重投影后的几何有效性",
        )
    try:
        plan = metric_crs_plan(frame)
        projected = frame.to_crs(plan.crs)
    except Exception as exc:
        return QualityCheck(
            check_id="geometry.reprojected_valid",
            category="geometry",
            status=CheckStatus.NOT_RUN,
            message=f"无法重投影到米制 CRS：{exc}",
        )
    invalid = [
        index
        for index, geometry in enumerate(projected.geometry)
        if geometry is not None and not geometry.is_empty and not geometry.is_valid
    ]
    return QualityCheck(
        check_id="geometry.reprojected_valid",
        category="geometry",
        status=CheckStatus.FAIL if invalid else CheckStatus.PASS,
        message=(
            f"重投影到 {plan.crs} 后 {len(invalid)} 个几何无效"
            if invalid
            else f"重投影到 {plan.crs} 后全部几何有效"
        ),
        threshold="0 个无效几何",
        observed={
            "metric_crs": plan.crs,
            "metric_crs_reason": plan.reason,
            "invalid_features": invalid[:20],
        },
        evidence=f"要素索引: {invalid[:20]}" if invalid else None,
    )


def coverage_checks(
    frame: gpd.GeoDataFrame,
    *,
    min_overlap_m2: float = MIN_OVERLAP_AREA_M2,
    min_gap_m2: float = MIN_GAP_AREA_M2,
    include_overlaps: bool = True,
) -> list[QualityCheck]:
    """回退拓扑检查：相邻单元重叠面积与被包围缝隙。

    GeoQC 可用时重叠由 ``NO_OVERLAP`` 规则承担（``include_overlaps=False``），
    本函数只补缝隙；GeoQC 缺失时两者都算。缝隙可能是合法水域或飞地，
    因此按 WARN 报告。
    """
    if frame.crs is None:
        missing: list[QualityCheck] = []
        if include_overlaps:
            missing.append(
                QualityCheck(
                    check_id="topology.overlaps",
                    category="topology",
                    status=CheckStatus.NOT_RUN,
                    message="数据缺少 CRS，无法在米制投影下计算重叠",
                )
            )
        missing.append(
            QualityCheck(
                check_id="topology.gaps",
                category="topology",
                status=CheckStatus.NOT_RUN,
                message="数据缺少 CRS，无法在米制投影下计算缝隙",
            )
        )
        return missing
    plan = metric_crs_plan(frame)
    projected = frame.to_crs(plan.crs)
    geometries: list[BaseGeometry] = []
    original_indices: list[int] = []
    for index, geometry in enumerate(projected.geometry):
        if isinstance(geometry, (Polygon, MultiPolygon)) and not geometry.is_empty:
            geometries.append(geometry)
            original_indices.append(index)
    if not geometries:
        return []

    union = shapely.union_all(geometries)
    gaps: list[tuple[float, Any]] = []
    for part in _polygons(union):
        for ring in part.interiors:
            area = float(Polygon(ring).area)
            if area > min_gap_m2:
                gaps.append((area, ring))
    gaps.sort(key=lambda item: item[0], reverse=True)

    checks: list[QualityCheck] = []
    if include_overlaps:
        tree = STRtree(geometries)
        overlaps: list[tuple[float, int, int]] = []
        for left_index in range(len(geometries)):
            left = geometries[left_index]
            for right_index in tree.query(left, predicate="intersects"):
                right_index = int(right_index)
                if right_index <= left_index:
                    continue
                area = float(left.intersection(geometries[right_index]).area)
                if area > min_overlap_m2:
                    overlaps.append((area, left_index, right_index))
        overlaps.sort(reverse=True)
        checks.append(
            QualityCheck(
                check_id="topology.overlaps",
                category="topology",
                status=CheckStatus.FAIL if overlaps else CheckStatus.PASS,
                message=(
                    f"{len(overlaps)} 对单元重叠面积超过 {min_overlap_m2:g} m²"
                    if overlaps
                    else f"未发现超过 {min_overlap_m2:g} m² 的单元重叠"
                ),
                threshold=f"重叠面积 ≤ {min_overlap_m2:g} m²",
                observed={
                    "metric_crs": plan.crs,
                    "overlap_pairs": len(overlaps),
                    "top_pairs": [
                        {
                            "left_index": original_indices[left],
                            "right_index": original_indices[right],
                            "area_m2": round(area, 3),
                        }
                        for area, left, right in overlaps[:MAX_REPORTED_PAIRS]
                    ],
                },
            )
        )

    checks.append(
        QualityCheck(
            check_id="topology.gaps",
            category="topology",
            status=CheckStatus.WARN if gaps else CheckStatus.PASS,
            message=(
                f"{len(gaps)} 个被包围缝隙超过 {min_gap_m2:g} m²；"
                "可能是合法水域/飞地，需人工判断"
                if gaps
                else f"未发现超过 {min_gap_m2:g} m² 的被包围缝隙"
            ),
            threshold=f"被包围缝隙 ≤ {min_gap_m2:g} m²（WARN）",
            observed={
                "metric_crs": plan.crs,
                "gap_count": len(gaps),
                "top_gaps": [
                    {"area_m2": round(area, 3), "bounds": list(Polygon(ring).bounds)}
                    for area, ring in gaps[:MAX_REPORTED_PAIRS]
                ],
            },
        )
    )
    return checks


def _polygons(geometry: BaseGeometry | None) -> list[Polygon]:
    if geometry is None or geometry.is_empty:
        return []
    if isinstance(geometry, Polygon):
        return [geometry]
    if isinstance(geometry, MultiPolygon):
        return list(geometry.geoms)
    parts = getattr(geometry, "geoms", None)
    if parts is None:
        return []
    result: list[Polygon] = []
    for part in parts:
        result.extend(_polygons(part))
    return result


def _consecutive_duplicates(coordinates: list[tuple[float, ...]]) -> int:
    """统计连续相同坐标；闭合环首尾相同属规范要求，不计入。"""
    body = coordinates[:-1] if coordinates[0] == coordinates[-1] else coordinates
    return sum(1 for first, second in zip(body, body[1:], strict=False) if first == second)


__all__ = [
    "MIN_GAP_AREA_M2",
    "MIN_OVERLAP_AREA_M2",
    "coverage_checks",
    "reprojection_check",
    "structural_checks",
]
