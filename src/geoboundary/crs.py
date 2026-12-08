"""CRS 策略：交换坐标固定 EPSG:4326；面积/距离计算选择局部米制投影并记录理由。

选择顺序（未显式指定时）：

1. 经度/纬度跨度均 ≤ 6° 且纬度在 UTM 有效范围（80°S–84°N）内 → 对应 UTM 分区；
2. 跨度 ≤ 30° 且不跨反经线 → 以范围中心构造局部 LAEA（等积、米制）；
3. 极区（|纬度| ≥ 60°）→ NSIDC EASE-Grid 2.0 北极/南极等积投影；
4. 其余（跨反经线、全球或超宽范围）→ EPSG:6933 全球等积。

输入已是米制投影时，只有等积或局部投影（UTM/LAEA/AEA 等）才沿用；
Web Mercator 等全球形变投影在高纬会把面积/距离放大多倍，不用于测量。

这些选择用于几何测量，不改变数据的交换 CRS；调用方必须把选择结果写入报告。
"""

from __future__ import annotations

import math
import warnings
from collections.abc import Iterator
from dataclasses import dataclass, replace
from typing import Any

from pyproj import CRS
from shapely.geometry import MultiPolygon, Polygon
from shapely.geometry.base import BaseGeometry

from .errors import ValidationInputError

DEFAULT_CRS = "EPSG:4326"
GLOBAL_EQUAL_AREA_CRS = "EPSG:6933"
NORTH_POLAR_EQUAL_AREA_CRS = "EPSG:6931"
SOUTH_POLAR_EQUAL_AREA_CRS = "EPSG:6932"

UTM_MAX_SPAN_DEGREES = 6.0
LAEA_MAX_SPAN_DEGREES = 30.0
UTM_MIN_LATITUDE = -80.0
UTM_MAX_LATITUDE = 84.0
POLAR_MIN_ABS_LATITUDE = 60.0

# 自动沿用输入投影时只接受等积或局部米制投影。全球墨卡托（EPSG:3857）
# 等形变投影的尺度随纬度变化，不能把其平面坐标当作地面米。
_REUSABLE_PROJECTIONS = frozenset(
    {
        "aea",
        "bonne",
        "cea",
        "eck1",
        "eck2",
        "eck3",
        "eck4",
        "eck5",
        "eck6",
        "eqearth",
        "etmerc",
        "hammer",
        "igh",
        "laea",
        "moll",
        "poly",
        "qsc",
        "robin",
        "sinu",
        "tmerc",
        "utm",
        "wag4",
        "wag5",
        "wag6",
        "wag7",
    }
)


@dataclass(frozen=True)
class MetricCRSPlan:
    """米制 CRS 选择结果；``method`` 与 ``reason`` 用于写入报告。"""

    crs: str
    method: str
    reason: str


def is_projected_metre(value: str | CRS) -> bool:
    """判断 CRS 是否为米制投影坐标系；地理坐标系与英尺投影均返回 False。"""
    try:
        crs = value if isinstance(value, CRS) else CRS.from_user_input(value)
    except Exception:
        return False
    if not crs.is_projected:
        return False
    axis = crs.axis_info[0] if crs.axis_info else None
    factor = getattr(axis, "unit_conversion_factor", None) if axis is not None else None
    if factor is None:
        return False
    return abs(float(factor) - 1.0) <= 1e-9


def is_measurement_projection(value: str | CRS) -> bool:
    """投影是否适合直接用于面积/距离测量（等积或局部米制）。"""
    try:
        with warnings.catch_warnings():
            warnings.simplefilter("ignore", UserWarning)
            proj4 = CRS.from_user_input(value).to_proj4()
    except Exception:
        return False
    for token in proj4.split():
        if token.startswith("+proj="):
            return token.partition("=")[2].casefold() in _REUSABLE_PROJECTIONS
    return False


def metric_crs_plan(
    source: Any,
    *,
    preferred: str | None = None,
) -> MetricCRSPlan:
    """为 GeoDataFrame/几何集合/单个几何选择米制 CRS。

    ``preferred`` 必须是米制投影 CRS；显式指定时不做自动选择，直接记录为
    ``method="explicit"``。自动选择只读取 WGS84 经纬度范围，不改变输入；
    WGS84 以外的坐标会抛 ``ValidationInputError``，不静默按度处理。
    """
    if preferred is not None:
        if not is_projected_metre(preferred):
            raise ValidationInputError(
                f"metric_crs 必须是米制投影坐标系，收到 {preferred!r}",
                suggestions=["例如 EPSG:32631（UTM 31N）、EPSG:6933（全球等积）"],
            )
        return MetricCRSPlan(
            crs=CRS.from_user_input(preferred).to_string(),
            method="explicit",
            reason="调用方显式指定米制 CRS",
        )

    existing = getattr(source, "crs", None)
    reuse_note: str | None = None
    if existing is not None and is_projected_metre(existing):
        if is_measurement_projection(existing):
            return MetricCRSPlan(
                crs=CRS.from_user_input(existing).to_string(),
                method="input_projected",
                reason="输入已是等积/局部米制投影，沿用原 CRS，避免重复转换",
            )
        reuse_note = (
            f"输入投影 {CRS.from_user_input(existing).to_string()} 不是等积/局部米制投影，"
            "未沿用以避免测量尺度失真"
        )

    plan = _auto_plan(source)
    if reuse_note is not None:
        plan = replace(plan, reason=f"{plan.reason}；{reuse_note}")
    return plan


def _auto_plan(source: Any) -> MetricCRSPlan:
    bounds = _wgs84_bounds(source)
    if bounds is None:
        return MetricCRSPlan(
            crs=GLOBAL_EQUAL_AREA_CRS,
            method="global_equal_area",
            reason="范围为空或无法读取坐标，使用全球等积投影作为保守默认",
        )
    minx, miny, maxx, maxy = bounds
    width = maxx - minx
    height = maxy - miny
    center_lon = (minx + maxx) / 2.0
    center_lat = (miny + maxy) / 2.0
    crosses_antimeridian = _crosses_antimeridian(source)

    if (
        not crosses_antimeridian
        and width <= UTM_MAX_SPAN_DEGREES
        and height <= UTM_MAX_SPAN_DEGREES
        and miny >= UTM_MIN_LATITUDE
        and maxy <= UTM_MAX_LATITUDE
    ):
        zone = _utm_zone(center_lon)
        epsg = (32600 if center_lat >= 0 else 32700) + zone
        return MetricCRSPlan(
            crs=f"EPSG:{epsg}",
            method="utm",
            reason=(
                f"范围跨度 {width:.2f}°×{height:.2f}° ≤ {UTM_MAX_SPAN_DEGREES:g}°，"
                f"纬度范围在 UTM 有效范围（80°S–84°N）内，"
                f"中心 ({center_lon:.3f}, {center_lat:.3f}) 位于 UTM {zone}"
                f"{'N' if center_lat >= 0 else 'S'} 分区"
            ),
        )

    if (
        not crosses_antimeridian
        and width <= LAEA_MAX_SPAN_DEGREES
        and height <= LAEA_MAX_SPAN_DEGREES
    ):
        proj4 = (
            f"+proj=laea +lat_0={center_lat:.6f} +lon_0={center_lon:.6f} "
            "+datum=WGS84 +units=m +no_defs"
        )
        try:
            crs = CRS.from_proj4(proj4).to_string()
        except Exception as exc:
            raise ValidationInputError(
                f"无法为范围 {bounds} 构造局部 LAEA 投影：{exc}",
                suggestions=["检查坐标是否为有效 WGS84 经纬度"],
            ) from exc
        return MetricCRSPlan(
            crs=crs,
            method="local_laea",
            reason=(
                f"范围跨度 {width:.2f}°×{height:.2f}° 超出单 UTM 分区，"
                f"以中心 ({center_lon:.3f}, {center_lat:.3f}) 构造局部等积 LAEA"
            ),
        )

    if abs(center_lat) >= POLAR_MIN_ABS_LATITUDE:
        polar = (
            NORTH_POLAR_EQUAL_AREA_CRS
            if center_lat >= 0
            else SOUTH_POLAR_EQUAL_AREA_CRS
        )
        return MetricCRSPlan(
            crs=polar,
            method="polar_equal_area",
            reason=(
                f"范围跨越 {width:.1f}° 且中心纬度 {center_lat:.3f}°，"
                "使用 NSIDC EASE-Grid 2.0 极区等积投影"
            ),
        )

    return MetricCRSPlan(
        crs=GLOBAL_EQUAL_AREA_CRS,
        method="global_equal_area",
        reason=(
            f"范围跨度 {width:.1f}°×{height:.1f}°"
            f"（实际跨反经线={crosses_antimeridian}），"
            "使用 EPSG:6933 全球等积投影"
        ),
    )


def _utm_zone(longitude: float) -> int:
    zone = int(math.floor((longitude + 180.0) / 6.0)) + 1
    return min(60, max(1, zone))


def _wgs84_bounds(source: Any) -> tuple[float, float, float, float] | None:
    """读取 WGS84 经纬度范围；GeoDataFrame 若非 4326 则先重投影。"""
    if hasattr(source, "to_crs") and hasattr(source, "total_bounds"):
        frame = source
        crs = getattr(frame, "crs", None)
        if crs is None:
            raise ValidationInputError(
                "数据缺少 CRS，无法自动选择米制投影",
                suggestions=[
                    "先设置或重投影 CRS",
                    "或通过 metric_crs 显式指定米制投影",
                ],
            )
        if not CRS.from_user_input(crs).equals(CRS.from_epsg(4326)):
            frame = frame.to_crs(DEFAULT_CRS)
        bounds = tuple(float(value) for value in frame.total_bounds)
    elif isinstance(source, BaseGeometry):
        bounds = tuple(float(value) for value in source.bounds)
    elif isinstance(source, (list, tuple)) and source:
        geometries = [item for item in source if isinstance(item, BaseGeometry)]
        if not geometries:
            return None
        from shapely.ops import unary_union

        bounds = tuple(float(value) for value in unary_union(geometries).bounds)
    else:
        return None
    result = _finite_bounds(bounds)
    if result is None:
        return None
    minx, miny, maxx, maxy = result
    if minx < -180.0 or maxx > 180.0 or miny < -90.0 or maxy > 90.0:
        raise ValidationInputError(
            f"坐标超出 WGS84 经纬度范围：({minx:.6f}, {miny:.6f}) - "
            f"({maxx:.6f}, {maxy:.6f})",
            suggestions=[
                "确认数据 CRS 标注正确",
                "经度应在 -180..180、纬度应在 -90..90；0..360 经度需先归一化",
            ],
        )
    return result


def _crosses_antimeridian(source: Any) -> bool:
    """按实际顶点经度跳变判断是否跨反经线，不用 bbox 宽度推断。"""
    for geometry in _wgs84_geometries(source):
        for coordinates in _ring_coordinates(geometry):
            for first, second in zip(coordinates, coordinates[1:], strict=False):
                if abs(second[0] - first[0]) > 180.0:
                    return True
    return False


def _wgs84_geometries(source: Any) -> list[BaseGeometry]:
    if hasattr(source, "to_crs") and hasattr(source, "total_bounds"):
        frame = source
        crs = getattr(frame, "crs", None)
        if crs is None:
            raise ValidationInputError(
                "数据缺少 CRS，无法判断是否跨反经线",
                suggestions=["先设置或重投影 CRS"],
            )
        if not CRS.from_user_input(crs).equals(CRS.from_epsg(4326)):
            frame = frame.to_crs(DEFAULT_CRS)
        return [
            geometry
            for geometry in frame.geometry
            if isinstance(geometry, BaseGeometry) and not geometry.is_empty
        ]
    if isinstance(source, BaseGeometry):
        return [] if source.is_empty else [source]
    if isinstance(source, (list, tuple)):
        return [
            item
            for item in source
            if isinstance(item, BaseGeometry) and not item.is_empty
        ]
    return []


def _ring_coordinates(geometry: BaseGeometry) -> Iterator[list[tuple[float, ...]]]:
    if isinstance(geometry, Polygon):
        polygons = [geometry]
    elif isinstance(geometry, MultiPolygon):
        polygons = list(geometry.geoms)
    else:
        parts = getattr(geometry, "geoms", None)
        if parts is not None:
            for part in parts:
                yield from _ring_coordinates(part)
        return
    for polygon in polygons:
        yield list(polygon.exterior.coords)
        for ring in polygon.interiors:
            yield list(ring.coords)


def _finite_bounds(
    bounds: tuple[float, ...],
) -> tuple[float, float, float, float] | None:
    if len(bounds) != 4 or not all(math.isfinite(value) for value in bounds):
        return None
    minx, miny, maxx, maxy = bounds[0], bounds[1], bounds[2], bounds[3]
    if minx > maxx or miny > maxy:
        return None
    return (minx, miny, maxx, maxy)


__all__ = [
    "DEFAULT_CRS",
    "GLOBAL_EQUAL_AREA_CRS",
    "MetricCRSPlan",
    "is_measurement_projection",
    "is_projected_metre",
    "metric_crs_plan",
]
