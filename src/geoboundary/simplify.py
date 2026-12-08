"""精度感知简化：共享弧保持、显式容差、前后偏差与岛屿/内环保护。

设计约束（与 V3 第三阶段对应）：

- 容差来自目标比例尺（0.2 mm × 分母）或调用方显式给定，单位米；
- 先在局部米制 CRS 下简化，再回到输入 CRS；GeoJSON 输出固定 EPSG:4326；
- 多要素时优先 ``shapely.coverage_simplify`` 保持共享边界；覆盖无效时退回
  ``simplify(preserve_topology=True)`` 并记录；
- 简化后若部件数/内环数减少、几何为空或无效，保留原几何并计数，不静默丢弃；
- 输入/输出 SHA-256、CRS 选择理由、前后统计与偏差全部写入报告。
"""

from __future__ import annotations

import platform
from pathlib import Path

import geopandas as gpd
import shapely
from shapely.geometry import MultiPolygon, Polygon
from shapely.geometry.base import BaseGeometry

from . import __version__
from .crs import metric_crs_plan
from .errors import ExportError, ValidationInputError
from .fingerprint import file_sha256
from .geometry import polygonal_only
from .models import (
    SimplifyDeviation,
    SimplifyReport,
    SimplifyStats,
    utc_now,
)
from .precision import PrecisionLevel, precision_policy
from .security import safe_child_path

SUPPORTED_SUFFIXES = {".geojson", ".gpkg", ".shp", ".parquet"}


def simplify_dataset(
    input_path: str | Path,
    *,
    level: str = "high",
    tolerance_m: float | None = None,
    target_scale_denominator: int | None = None,
    metric_crs: str | None = None,
    output_path: str | Path | None = None,
    report_path: str | Path | None = None,
    layer: str | None = None,
    overwrite: bool = False,
) -> SimplifyReport:
    """按精度等级简化边界数据，返回含前后偏差的完整报告。"""
    source = _resolve_input(Path(input_path).expanduser())
    frame = _read_frame(source, layer=layer)
    if frame.empty:
        raise ValidationInputError(
            f"输入数据没有要素：{source}",
            suggestions=["确认边界文件包含至少一个面要素"],
        )
    if frame.crs is None:
        raise ValidationInputError(
            f"输入数据缺少 CRS，无法选择米制投影：{source}",
            suggestions=["先设置或重投影 CRS，再调用 simplify"],
        )
    policy = precision_policy(
        level,
        tolerance_m=tolerance_m,
        target_scale_denominator=target_scale_denominator,
    )
    plan = metric_crs_plan(frame, preferred=metric_crs)
    input_crs = frame.crs.to_string()
    input_sha = file_sha256(source)

    warnings: list[str] = []
    notes: list[str] = []
    metric = frame.to_crs(plan.crs)
    original = [geometry for geometry in metric.geometry]

    if policy.level is PrecisionLevel.NATIVE:
        simplified = list(original)
        processed = list(original)
        invalid_count = sum(
            1
            for geometry in original
            if geometry is not None and not geometry.is_empty and not geometry.is_valid
        )
        if invalid_count:
            warnings.append(
                f"native 保留原始几何：{invalid_count} 个无效几何未修复；"
                "需要修复时改用 high/medium/low 或先人工处理"
            )
        method = "native"
        coverage_valid = False
        repaired_count = 0
        rejected_count = 0
    else:
        repaired, repaired_count = _repair_invalid(original, warnings)
        processed = repaired
        if repaired_count:
            notes.append(
                f"{repaired_count} 个无效几何已用 shapely.make_valid 修复；"
                "修复改变了几何，输出 SHA-256 与输入不同"
            )
        tolerance = policy.tolerance_m
        if tolerance is None or tolerance <= 0:
            raise ValidationInputError(
                f"简化容差必须为正数，收到 {tolerance!r}",
            )
        if len(repaired) > 1 and hasattr(shapely, "coverage_is_valid"):
            coverage_valid = bool(shapely.coverage_is_valid(repaired))
        else:
            coverage_valid = False
        simplified, method, rejected_count = _simplify_geometries(
            repaired, tolerance, coverage_valid=coverage_valid, warnings=warnings
        )
        if rejected_count:
            notes.append(
                f"{rejected_count} 个要素简化后部件/内环减少或无效，已保留原几何"
            )

    simplified_frame = metric.copy()
    simplified_frame["geometry"] = simplified
    before_stats = geometry_stats(processed)
    after_stats = geometry_stats(simplified)
    deviation = deviation_stats(processed, simplified)
    if (
        policy.tolerance_m is not None
        and deviation.hausdorff_m_max is not None
        and deviation.hausdorff_m_max > policy.tolerance_m
    ):
        warnings.append(
            f"实际最大边界偏移 {deviation.hausdorff_m_max:.1f} m 超过简化容差参数 "
            f"{policy.tolerance_m:g} m；coverage/共享弧简化可能放大偏移，"
            "应以报告中的 Hausdorff 为准，不能把容差当作精度保证"
        )

    target = _output_target(source, output_path, policy.level.value)
    if target.exists() and not overwrite:
        raise ExportError(
            f"输出文件已存在：{target}",
            code="output_exists",
            suggestions=["使用 --overwrite 或指定新的 --output 路径"],
        )
    output_frame = simplified_frame
    desired_crs = (
        "EPSG:4326" if target.suffix.casefold() == ".geojson" else input_crs
    )
    if not _crs_matches(output_frame.crs.to_string(), desired_crs):
        output_frame = output_frame.to_crs(desired_crs)
        if target.suffix.casefold() == ".geojson":
            warnings.append("GeoJSON 输出按 RFC 7946 转为 EPSG:4326")
    output_crs = desired_crs
    target.parent.mkdir(parents=True, exist_ok=True)
    output_layer = _layer_name(target, layer)
    if target.suffix.casefold() == ".parquet":
        output_frame.to_parquet(target, index=False)
    else:
        output_frame.to_file(
            target,
            driver=_driver(target),
            layer=output_layer,
            index=False,
        )
    _verify_output(
        target,
        expected_features=len(output_frame),
        expected_crs=output_crs,
        require_valid=policy.level is not PrecisionLevel.NATIVE,
        layer=output_layer,
    )
    output_sha = file_sha256(target)

    report = SimplifyReport(
        generated_at=utc_now(),
        input_path=str(source),
        input_sha256=input_sha,
        input_crs=input_crs,
        feature_count=len(frame),
        level=policy.level.value,
        tolerance_m=policy.tolerance_m,
        target_scale_denominator=policy.target_scale_denominator,
        metric_crs=plan.crs,
        metric_crs_method=plan.method,
        metric_crs_reason=plan.reason,
        method=method,
        coverage_valid=coverage_valid,
        repaired_features=repaired_count,
        rejected_features=rejected_count,
        before=before_stats,
        after=after_stats,
        deviation=deviation,
        output_path=str(target),
        output_sha256=output_sha,
        output_crs=output_crs,
        warnings=warnings,
        notes=notes,
        tool_versions={
            "geoboundary": __version__,
            "python": platform.python_version(),
            "geopandas": gpd.__version__,
            "shapely": shapely.__version__,
        },
    )
    if report_path is not None:
        destination = Path(report_path).expanduser()
        destination.parent.mkdir(parents=True, exist_ok=True)
        destination.write_text(report.model_dump_json(indent=2), encoding="utf-8")
    return report


def geometry_stats(geometries: list[BaseGeometry]) -> SimplifyStats:
    """统计环坐标点、面/内环数量、面积与平均段长（米制输入）。"""
    vertices = polygons = holes = 0
    area = 0.0
    length = 0.0
    for geometry in geometries:
        if geometry is None or geometry.is_empty:
            continue
        for polygon in _polygons(geometry):
            polygons += 1
            area += float(polygon.area)
            rings = [polygon.exterior, *polygon.interiors]
            holes += len(polygon.interiors)
            for ring in rings:
                vertices += len(ring.coords)
                length += float(ring.length)
    segments = max(0, vertices - (polygons + holes))
    return SimplifyStats(
        vertices=vertices,
        polygons=polygons,
        holes=holes,
        area_m2=area,
        mean_segment_m=(length / segments) if segments else None,
    )


def deviation_stats(
    before: list[BaseGeometry],
    after: list[BaseGeometry],
) -> SimplifyDeviation:
    """逐要素计算 Hausdorff、对称差、IoU 与面积差；单位均为米。"""
    hausdorffs: list[float] = []
    symmetric = intersection = union = 0.0
    before_area = after_area = 0.0
    for original, simplified in zip(before, after, strict=True):
        if original is None or simplified is None:
            continue
        if original.is_empty or simplified.is_empty:
            continue
        before_area += float(original.area)
        after_area += float(simplified.area)
        try:
            hausdorffs.append(float(shapely.hausdorff_distance(original, simplified)))
            symmetric += float(original.symmetric_difference(simplified).area)
            intersection += float(original.intersection(simplified).area)
            union += float(original.union(simplified).area)
        except Exception:
            continue
    area_delta = after_area - before_area
    return SimplifyDeviation(
        hausdorff_m_max=max(hausdorffs) if hausdorffs else None,
        hausdorff_m_mean=(sum(hausdorffs) / len(hausdorffs)) if hausdorffs else None,
        symmetric_difference_m2=symmetric,
        symmetric_difference_ratio=(symmetric / union) if union else None,
        iou=(intersection / union) if union else None,
        area_delta_m2=area_delta,
        area_delta_ratio=(area_delta / before_area) if before_area else None,
    )


def _repair_invalid(
    geometries: list[BaseGeometry],
    warnings: list[str],
) -> tuple[list[BaseGeometry], int]:
    repaired: list[BaseGeometry] = []
    count = 0
    for index, geometry in enumerate(geometries):
        if geometry is None or geometry.is_empty:
            raise ValidationInputError(
                f"要素 {index} 为空或缺少几何，无法简化",
                suggestions=["先用 validate 检查并清理空几何"],
            )
        if geometry.is_valid:
            repaired.append(geometry)
            continue
        count += 1
        candidate = polygonal_only(shapely.make_valid(geometry))
        if candidate.is_empty or not candidate.is_valid:
            raise ValidationInputError(
                f"要素 {index} 经 make_valid 后仍无效，中止简化",
                suggestions=["先人工修复该要素，或退回原始数据"],
            )
        repaired.append(candidate)
    if count:
        warnings.append(
            f"{count} 个无效几何已在米制 CRS 下修复；修复改变了几何，报告记录前后 SHA-256"
        )
    return repaired, count


def _simplify_geometries(
    geometries: list[BaseGeometry],
    tolerance: float,
    *,
    coverage_valid: bool,
    warnings: list[str],
) -> tuple[list[BaseGeometry], str, int]:
    if coverage_valid:
        try:
            result = list(shapely.coverage_simplify(geometries, tolerance))
            method = "coverage_simplify"
        except Exception as exc:
            warnings.append(f"coverage_simplify 失败，退回逐要素拓扑保持简化：{exc}")
            result = [
                shapely.simplify(geometry, tolerance, preserve_topology=True)
                for geometry in geometries
            ]
            method = "per_feature_simplify"
            coverage_valid = False
        if len(result) != len(geometries):
            warnings.append(
                "coverage_simplify 返回的几何数量与输入不一致，退回逐要素简化"
            )
            result = [
                shapely.simplify(geometry, tolerance, preserve_topology=True)
                for geometry in geometries
            ]
            method = "per_feature_simplify"
            coverage_valid = False
    else:
        result = [
            shapely.simplify(geometry, tolerance, preserve_topology=True)
            for geometry in geometries
        ]
        method = "per_feature_simplify"
        if len(geometries) > 1:
            warnings.append(
                "要素集合不是有效 coverage，无法保证共享弧一致；已逐要素保持拓扑简化"
            )
    accepted: list[BaseGeometry] = []
    rejected = 0
    for original, candidate in zip(geometries, result, strict=True):
        cleaned = polygonal_only(candidate) if candidate is not None else candidate
        if (
            cleaned is None
            or cleaned.is_empty
            or not cleaned.is_valid
            or not _polygons(cleaned)
        ):
            accepted.append(original)
            rejected += 1
            continue
        if _part_count(cleaned) < _part_count(original) or _hole_count(
            cleaned
        ) < _hole_count(original):
            accepted.append(original)
            rejected += 1
            continue
        accepted.append(cleaned)
    if rejected and coverage_valid:
        method = "coverage_simplify_with_fallback"
    return accepted, method, rejected


def _resolve_input(path: Path) -> Path:
    if path.is_dir():
        manifest_path = path / "manifest.json"
        if manifest_path.is_file():
            try:
                import json

                manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
            except Exception:
                manifest = None
            if isinstance(manifest, dict):
                for layer in manifest.get("layers") or []:
                    if not isinstance(layer, dict) or not isinstance(
                        layer.get("path"), str
                    ):
                        continue
                    candidate = safe_child_path(path, layer["path"])
                    if candidate is not None and candidate.is_file():
                        return candidate
        candidates = [
            candidate
            for suffix in sorted(SUPPORTED_SUFFIXES)
            for candidate in sorted(path.glob(f"*{suffix}"))
            if candidate.is_file()
        ]
        if len(candidates) != 1:
            raise ValidationInputError(
                f"目录中应恰好有一个边界文件，实际 {len(candidates)} 个：{path}",
                suggestions=["传入具体文件路径", "或指定 dataset 目录中的 boundary.geojson"],
            )
        return candidates[0]
    if not path.is_file():
        raise ValidationInputError(
            f"输入文件不存在：{path}",
        )
    if path.suffix.casefold() not in SUPPORTED_SUFFIXES:
        raise ValidationInputError(
            f"不支持的文件格式 {path.suffix!r}",
            suggestions=[f"支持：{', '.join(sorted(SUPPORTED_SUFFIXES))}"],
        )
    return path


def _read_frame(path: Path, *, layer: str | None) -> gpd.GeoDataFrame:
    try:
        if path.suffix.casefold() == ".parquet":
            return gpd.read_parquet(path)
        read_layer = layer if path.suffix.casefold() == ".gpkg" else None
        return gpd.read_file(path, layer=read_layer)
    except Exception as exc:
        raise ValidationInputError(
            f"无法读取输入数据：{path}：{exc}",
            suggestions=["确认格式受 pyogrio 支持（GeoJSON/GPKG/SHP/Parquet）"],
        ) from exc


def _output_target(source: Path, output_path: str | Path | None, level: str) -> Path:
    if output_path is not None:
        return Path(output_path).expanduser()
    suffix = source.suffix if source.suffix.casefold() in SUPPORTED_SUFFIXES else ".geojson"
    return source.with_name(f"{source.stem}.{level}{suffix}")


def _driver(path: Path) -> str:
    suffix = path.suffix.casefold()
    if suffix == ".geojson":
        return "GeoJSON"
    if suffix == ".gpkg":
        return "GPKG"
    if suffix == ".shp":
        return "ESRI Shapefile"
    raise ValidationInputError(
        f"不支持的输出格式 {path.suffix!r}",
        suggestions=["支持：.geojson、.gpkg、.shp、.parquet"],
    )


def _layer_name(path: Path, layer: str | None) -> str | None:
    if path.suffix.casefold() == ".gpkg":
        return layer or "boundary"
    return None


def _verify_output(
    path: Path,
    *,
    expected_features: int,
    expected_crs: str,
    require_valid: bool,
    layer: str | None,
) -> None:
    try:
        if path.suffix.casefold() == ".parquet":
            frame = gpd.read_parquet(path)
        else:
            frame = gpd.read_file(path, layer=layer)
    except Exception as exc:
        raise ExportError(
            f"输出无法回读：{path}：{exc}",
            code="output_verify_failed",
        ) from exc
    if len(frame) != expected_features:
        raise ExportError(
            f"输出要素数不一致：期望 {expected_features}，实际 {len(frame)}",
            code="output_verify_failed",
        )
    if frame.crs is None or not _crs_matches(frame.crs.to_string(), expected_crs):
        raise ExportError(
            f"输出 CRS 不一致：期望 {expected_crs}，实际 {frame.crs}",
            code="output_verify_failed",
        )
    if require_valid:
        invalid = [
            index
            for index, geometry in enumerate(frame.geometry)
            if geometry is not None and not geometry.is_empty and not geometry.is_valid
        ]
        if invalid:
            raise ExportError(
                f"输出包含 {len(invalid)} 个无效几何，拒绝交付",
                code="output_verify_failed",
            )


def _crs_matches(actual: str, expected: str) -> bool:
    from pyproj import CRS

    try:
        return CRS.from_user_input(actual).equals(CRS.from_user_input(expected))
    except Exception:
        return actual == expected


def _polygons(geometry: BaseGeometry) -> list[Polygon]:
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


def _part_count(geometry: BaseGeometry) -> int:
    return len(_polygons(geometry))


def _hole_count(geometry: BaseGeometry) -> int:
    return sum(len(polygon.interiors) for polygon in _polygons(geometry))


__all__ = [
    "SUPPORTED_SUFFIXES",
    "deviation_stats",
    "geometry_stats",
    "simplify_dataset",
]
