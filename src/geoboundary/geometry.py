"""几何处理策略：反经线修复、无效几何修复，保留多部件与空洞。

策略固定为 ``antimeridian.fix_geojson`` + ``shapely.make_valid``：
- 反经线：只修复跨越 180° 的环，拆分为东西两侧的多部件；
- 无效几何：仅在上游数据无效时调用 make_valid，并记录次数；
- 多部件：不合并、不丢弃，逐部件保留；
- 空洞：保留内环，不填充。
"""

from __future__ import annotations

import copy
import hashlib
import warnings
from dataclasses import asdict, dataclass, field
from typing import Any

import antimeridian
from pyproj import Geod
from shapely import make_valid, to_wkb
from shapely.geometry import GeometryCollection, MultiPolygon, Polygon, mapping, shape
from shapely.geometry.base import BaseGeometry
from shapely.ops import unary_union

from .models import GeometryProfile, RepairRecord

STRATEGY = (
    "antimeridian.fix_geojson（拆分跨 180° 环） + shapely.make_valid（仅在无效时）; "
    "保留多部件与内环（空洞），不合并、不填充"
)
MAX_REPAIR_RECORDS = 100
_GEOD = Geod(ellps="WGS84")


@dataclass
class _Counters:
    features: int
    parts: int = 0
    holes: int = 0
    invalid_before: int = 0
    invalid_after: int = 0
    empty_before: int = 0
    empty_after: int = 0
    antimeridian_fixed: int = 0
    make_valid_applied: int = 0
    repair_count: int = 0
    repairs: list[RepairRecord] = field(default_factory=list)


def normalize_feature_collection(
    payload: dict[str, Any],
) -> tuple[dict[str, Any], GeometryProfile, list[str]]:
    """返回修复后的 FeatureCollection、处理计数与警告；不修改输入。"""
    if payload.get("type") != "FeatureCollection":
        raise ValueError("输入不是 GeoJSON FeatureCollection")
    features = payload.get("features")
    if not isinstance(features, list):
        raise ValueError("FeatureCollection 缺少 features 列表")

    profile = _Counters(features=len(features))
    notes: list[str] = []
    fixed_features: list[dict[str, Any]] = []
    for index, feature in enumerate(features):
        if not isinstance(feature, dict):
            notes.append(f"feature[{index}] 不是对象，已保留原样")
            fixed_features.append(feature)
            continue
        fixed = copy.deepcopy(feature)
        geometry_json = fixed.get("geometry")
        if not isinstance(geometry_json, dict):
            profile.empty_before += 1
            profile.empty_after += 1
            notes.append(f"feature[{index}] 缺少 geometry")
            fixed_features.append(fixed)
            continue

        try:
            original = shape(geometry_json)
        except Exception as exc:
            profile.empty_before += 1
            profile.empty_after += 1
            notes.append(f"feature[{index}] geometry 无法解析：{exc}")
            fixed_features.append(fixed)
            continue

        if original.is_empty:
            profile.empty_before += 1
        if not original.is_valid:
            profile.invalid_before += 1

        methods: list[str] = []
        crossed = _crosses_antimeridian(original)
        repaired = _fix_antimeridian(geometry_json, profile, notes, index, crossed)
        if crossed and repaired != geometry_json:
            methods.append("antimeridian.fix_geojson")
        geometry = shape(repaired)
        if not geometry.is_valid:
            geometry = _polygonal_only(make_valid(geometry))
            profile.make_valid_applied += 1
            methods.append("shapely.make_valid")
            notes.append(f"feature[{index}] 几何无效，已调用 make_valid")
        if not geometry.is_valid:
            profile.invalid_after += 1
            notes.append(f"feature[{index}] make_valid 后仍然无效；保留原样")
            geometry = original
            methods = []
        if geometry.is_empty:
            profile.empty_after += 1
            notes.append(f"feature[{index}] 修复后为空，已保留原几何")
            geometry = original
            methods = []

        _record_repair(profile, notes, index, original, geometry, methods)

        profile.parts += _part_count(geometry)
        profile.holes += _hole_count(geometry)
        fixed["geometry"] = mapping(geometry)
        fixed_features.append(fixed)

    return (
        {"type": "FeatureCollection", "features": fixed_features},
        GeometryProfile(strategy=STRATEGY, **asdict(profile)),
        notes,
    )


def normalize_geometry(
    geometry_json: dict[str, Any],
) -> tuple[dict[str, Any], GeometryProfile, list[str]]:
    collection, profile, notes = normalize_feature_collection(
        {
            "type": "FeatureCollection",
            "features": [
                {"type": "Feature", "properties": {}, "geometry": copy.deepcopy(geometry_json)}
            ],
        }
    )
    return collection["features"][0]["geometry"], profile, notes


def _record_repair(
    profile: _Counters,
    notes: list[str],
    index: int,
    original: BaseGeometry,
    repaired: BaseGeometry,
    methods: list[str],
) -> None:
    original_hash = _geometry_hash(original)
    repaired_hash = _geometry_hash(repaired)
    if not methods and original_hash == repaired_hash:
        return
    profile.repair_count += 1
    if len(profile.repairs) >= MAX_REPAIR_RECORDS:
        if profile.repair_count == MAX_REPAIR_RECORDS:
            notes.append(
                f"修复记录超过 {MAX_REPAIR_RECORDS} 条，后续仅计数，"
                "完整清单需从原始数据复核"
            )
        return
    area_before = _geodesic_area_m2(original)
    area_after = _geodesic_area_m2(repaired)
    area_delta = (
        area_after - area_before
        if area_before is not None and area_after is not None
        else None
    )
    area_ratio = (
        area_delta / area_before
        if area_delta is not None and area_before not in (None, 0)
        else None
    )
    profile.repairs.append(
        RepairRecord(
            feature_index=index,
            method="+".join(methods) if methods else "geometry_rebuild",
            original_sha256=original_hash,
            repaired_sha256=repaired_hash,
            geometry_type_before=original.geom_type,
            geometry_type_after=repaired.geom_type,
            area_before_m2=area_before,
            area_after_m2=area_after,
            area_delta_m2=area_delta,
            area_delta_ratio=area_ratio,
            changed=original_hash != repaired_hash,
        )
    )


def _geometry_hash(geometry: BaseGeometry) -> str:
    return hashlib.sha256(to_wkb(geometry)).hexdigest()


def _geodesic_area_m2(geometry: BaseGeometry) -> float | None:
    if geometry.is_empty:
        return None
    try:
        area, _ = _GEOD.geometry_area_perimeter(geometry)
    except Exception:
        return None
    return abs(float(area))


def _fix_antimeridian(
    geometry_json: dict[str, Any],
    profile: _Counters,
    notes: list[str],
    index: int,
    crossed: bool,
) -> dict[str, Any]:
    try:
        with warnings.catch_warnings():
            warnings.simplefilter("ignore", antimeridian.FixWindingWarning)
            fixed = antimeridian.fix_geojson(
                {
                    "type": "Feature",
                    "properties": {},
                    "geometry": copy.deepcopy(geometry_json),
                }
            )
        if crossed and fixed.get("geometry") != geometry_json:
            profile.antimeridian_fixed += 1
            notes.append(f"feature[{index}] 检测到反经线跨越，已拆分")
        return fixed.get("geometry") or geometry_json
    except Exception as exc:
        notes.append(f"feature[{index}] 反经线修复失败，保留原几何：{exc}")
        return geometry_json


def _crosses_antimeridian(geometry: BaseGeometry) -> bool:
    polygons: list[Polygon] = []
    if isinstance(geometry, Polygon):
        polygons = [geometry]
    elif isinstance(geometry, MultiPolygon):
        polygons = list(geometry.geoms)
    elif isinstance(geometry, GeometryCollection):
        polygons = [
            part for part in geometry.geoms if isinstance(part, Polygon)
        ]
    for polygon in polygons:
        for ring in [polygon.exterior, *polygon.interiors]:
            coordinates = list(ring.coords)
            for first, second in zip(coordinates, coordinates[1:], strict=False):
                if abs(second[0] - first[0]) > 180:
                    return True
    return False


def _polygonal_only(geometry: BaseGeometry) -> BaseGeometry:
    if isinstance(geometry, (Polygon, MultiPolygon)):
        return geometry
    if isinstance(geometry, GeometryCollection):
        parts = [
            part
            for part in geometry.geoms
            if isinstance(part, (Polygon, MultiPolygon)) and not part.is_empty
        ]
        if not parts:
            return geometry
        merged = unary_union(parts)
        return _polygonal_only(merged)
    return geometry


def _part_count(geometry: BaseGeometry) -> int:
    if isinstance(geometry, Polygon):
        return 1
    if isinstance(geometry, MultiPolygon):
        return len(geometry.geoms)
    if isinstance(geometry, GeometryCollection):
        return sum(_part_count(part) for part in geometry.geoms)
    return 0


def _hole_count(geometry: BaseGeometry) -> int:
    if isinstance(geometry, Polygon):
        return len(geometry.interiors)
    if isinstance(geometry, MultiPolygon):
        return sum(len(part.interiors) for part in geometry.geoms)
    if isinstance(geometry, GeometryCollection):
        return sum(_hole_count(part) for part in geometry.geoms)
    return 0


def polygonal_only(geometry: BaseGeometry) -> BaseGeometry:
    """保留面部件；给简化等下游处理复用，不改变几何边界。"""
    return _polygonal_only(geometry)


__all__ = [
    "STRATEGY",
    "normalize_feature_collection",
    "normalize_geometry",
    "polygonal_only",
]
