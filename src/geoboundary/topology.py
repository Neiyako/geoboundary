"""同一图层内的拓扑证据。

GeoQC 可用时，重叠/缝隙由 GeoQC 声明的拓扑规则计算；本模块始终补充
GeoQC 默认不覆盖的结构检查：连续重复顶点、退化面、重复几何、重投影后有效性，
并在 GeoQC 缺失时回退计算重叠面积与被包围缝隙。

无效面不参与 union/intersection（与 GeoQC 的做法一致），其数量写入检查的
observed 字段；无效几何本身由 ``geometry.valid`` 检查报告。所有面积/距离都在
米制投影下计算；阈值是显式常量，不随数据静默变化。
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
    """连续重复顶点、退化面、重复几何；不修改输入。

    环闭合不在此检查：shapely/GEOS 在构造环时自动闭合，未闭合的源文件在
    读取阶段就会失败，此处再报“环全部闭合”只是空证据。
    """
    polygons_total = 0
    duplicate_total = 0
    duplicate_features: list[int] = []
    degenerate: list[int] = []
    for index, geometry in enumerate(frame.geometry):
        polygons = _polygons(geometry)
        for polygon in polygons:
            polygons_total += 1
            for ring in (polygon.exterior, *polygon.interiors):
                coordinates = list(ring.coords)
                if not coordinates:
                    continue
                duplicates = _consecutive_duplicates(coordinates)
                if duplicates:
                    duplicate_total += duplicates
                    duplicate_features.append(index)
            if polygon.area == 0.0:
                degenerate.append(index)

    if polygons_total:
        duplicate_status = (
            CheckStatus.WARN if duplicate_total else CheckStatus.PASS
        )
        duplicate_message = (
            f"连续重复顶点 {duplicate_total} 处，涉及 {len(set(duplicate_features))} 个要素"
            if duplicate_total
            else "未发现连续重复顶点"
        )
        degenerate_status = (
            CheckStatus.FAIL if degenerate else CheckStatus.PASS
        )
        degenerate_message = (
            f"零面积面要素 {len(set(degenerate))} 个"
            if degenerate
            else "未发现零面积面要素"
        )
    else:
        duplicate_status = CheckStatus.NOT_RUN
        duplicate_message = "没有面要素，无法检查连续重复顶点"
        degenerate_status = CheckStatus.NOT_RUN
        degenerate_message = "没有面要素，无法检查零面积面"

    return [
        QualityCheck(
            check_id="geometry.duplicate_vertices",
            category="geometry",
            status=duplicate_status,
            message=duplicate_message,
            threshold="0 处连续重复顶点",
            observed={
                "duplicates": duplicate_total,
                "features": sorted(set(duplicate_features))[:20],
            },
        ),
        QualityCheck(
            check_id="geometry.degenerate",
            category="geometry",
            status=degenerate_status,
            message=degenerate_message,
            threshold="0 个零面积面",
            observed={"features": sorted(set(degenerate))[:20]},
        ),
        _duplicate_geometry_check(frame),
    ]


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
    if frame.empty:
        return QualityCheck(
            check_id="geometry.reprojected_valid",
            category="geometry",
            status=CheckStatus.NOT_RUN,
            message="数据没有要素，无法验证重投影后的几何有效性",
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
    因此按 WARN 报告。无效面被排除并记录数量，不参与 union/intersection。
    """
    if frame.crs is None:
        return _not_run_checks(
            include_overlaps, "数据缺少 CRS，无法在米制投影下计算拓扑"
        )
    try:
        plan = metric_crs_plan(frame)
        projected = frame.to_crs(plan.crs)
    except Exception as exc:
        return _not_run_checks(
            include_overlaps, f"无法在米制投影下计算拓扑：{exc}"
        )

    geometries: list[BaseGeometry] = []
    original_indices: list[int] = []
    invalid_indices: list[int] = []
    for index, geometry in enumerate(projected.geometry):
        if not isinstance(geometry, (Polygon, MultiPolygon)) or geometry.is_empty:
            continue
        if not geometry.is_valid:
            invalid_indices.append(index)
            continue
        geometries.append(geometry)
        original_indices.append(index)
    excluded_note = (
        f"；已排除 {len(invalid_indices)} 个无效面（见 geometry.valid）"
        if invalid_indices
        else ""
    )
    if not geometries:
        return _not_run_checks(
            include_overlaps,
            "没有有效的面要素，无法计算拓扑" + excluded_note,
            invalid_indices=invalid_indices,
        )

    checks: list[QualityCheck] = []
    if include_overlaps:
        checks.append(
            _overlap_check(
                geometries,
                original_indices,
                plan,
                min_overlap_m2,
                invalid_indices,
                excluded_note,
            )
        )
    checks.append(
        _gap_check(geometries, plan, min_gap_m2, invalid_indices, excluded_note)
    )
    return checks


def _overlap_check(
    geometries: list[BaseGeometry],
    original_indices: list[int],
    plan: Any,
    min_overlap_m2: float,
    invalid_indices: list[int],
    excluded_note: str,
) -> QualityCheck:
    failed_pairs = 0
    overlaps: list[tuple[float, int, int]] = []
    try:
        tree = STRtree(geometries)
        for left_index in range(len(geometries)):
            left = geometries[left_index]
            for right_index in tree.query(left, predicate="intersects"):
                right_index = int(right_index)
                if right_index <= left_index:
                    continue
                try:
                    area = float(left.intersection(geometries[right_index]).area)
                except Exception:
                    failed_pairs += 1
                    continue
                if area > min_overlap_m2:
                    overlaps.append((area, left_index, right_index))
    except Exception as exc:
        return QualityCheck(
            check_id="topology.overlaps",
            category="topology",
            status=CheckStatus.NOT_RUN,
            message=f"无法计算单元重叠（GEOS 错误：{exc}）{excluded_note}",
            observed={
                "metric_crs": plan.crs,
                "excluded_invalid_features": invalid_indices[:20],
            },
        )
    overlaps.sort(reverse=True)
    if failed_pairs:
        status = CheckStatus.NOT_RUN
        message = (
            f"{failed_pairs} 对相交单元的叠面积无法计算，重叠证据不完整"
            + excluded_note
        )
    elif overlaps:
        status = CheckStatus.FAIL
        message = (
            f"{len(overlaps)} 对单元重叠面积超过 {min_overlap_m2:g} m²"
            + excluded_note
        )
    else:
        status = CheckStatus.PASS
        message = (
            f"未发现超过 {min_overlap_m2:g} m² 的单元重叠" + excluded_note
        )
    return QualityCheck(
        check_id="topology.overlaps",
        category="topology",
        status=status,
        message=message,
        threshold=f"重叠面积 ≤ {min_overlap_m2:g} m²",
        observed={
            "metric_crs": plan.crs,
            "overlap_pairs": len(overlaps),
            "failed_pairs": failed_pairs,
            "excluded_invalid_features": invalid_indices[:20],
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


def _gap_check(
    geometries: list[BaseGeometry],
    plan: Any,
    min_gap_m2: float,
    invalid_indices: list[int],
    excluded_note: str,
) -> QualityCheck:
    try:
        union = shapely.union_all(geometries)
        gaps: list[tuple[float, Any]] = []
        for part in _polygons(union):
            for ring in part.interiors:
                area = float(Polygon(ring).area)
                if area > min_gap_m2:
                    gaps.append((area, ring))
    except Exception as exc:
        return QualityCheck(
            check_id="topology.gaps",
            category="topology",
            status=CheckStatus.NOT_RUN,
            message=f"无法计算被包围缝隙（GEOS 错误：{exc}）{excluded_note}",
            observed={
                "metric_crs": plan.crs,
                "excluded_invalid_features": invalid_indices[:20],
            },
        )
    gaps.sort(key=lambda item: item[0], reverse=True)
    return QualityCheck(
        check_id="topology.gaps",
        category="topology",
        status=CheckStatus.WARN if gaps else CheckStatus.PASS,
        message=(
            f"{len(gaps)} 个被包围缝隙超过 {min_gap_m2:g} m²；"
            f"可能是合法水域/飞地，需人工判断{excluded_note}"
            if gaps
            else f"未发现超过 {min_gap_m2:g} m² 的被包围缝隙{excluded_note}"
        ),
        threshold=f"被包围缝隙 ≤ {min_gap_m2:g} m²（WARN）",
        observed={
            "metric_crs": plan.crs,
            "gap_count": len(gaps),
            "excluded_invalid_features": invalid_indices[:20],
            "top_gaps": [
                {"area_m2": round(area, 3), "bounds": list(Polygon(ring).bounds)}
                for area, ring in gaps[:MAX_REPORTED_PAIRS]
            ],
        },
    )


def _not_run_checks(
    include_overlaps: bool,
    message: str,
    *,
    invalid_indices: list[int] | None = None,
) -> list[QualityCheck]:
    observed = {"excluded_invalid_features": (invalid_indices or [])[:20]}
    checks: list[QualityCheck] = []
    if include_overlaps:
        checks.append(
            QualityCheck(
                check_id="topology.overlaps",
                category="topology",
                status=CheckStatus.NOT_RUN,
                message=message,
                observed=observed,
            )
        )
    checks.append(
        QualityCheck(
            check_id="topology.gaps",
            category="topology",
            status=CheckStatus.NOT_RUN,
            message=message,
            observed=observed,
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
