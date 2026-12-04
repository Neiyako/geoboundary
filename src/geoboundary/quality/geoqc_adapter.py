"""边界质量报告：优先 GeoQC，缺失时用内置 Shapely 检查并披露后端。"""

from __future__ import annotations

from collections.abc import Callable
from pathlib import Path
from typing import Any

import geopandas as gpd
import shapely
from shapely.validation import explain_validity

from ..errors import ValidationInputError
from ..models import (
    CheckStatus,
    QualityCheck,
    QualityReport,
    derive_verdict,
    summarize_checks,
    utc_now,
)

_GEOMETRY_TYPES = {"Polygon", "MultiPolygon"}
_STATUS_MAP = {
    "passed": CheckStatus.PASS,
    "failed": CheckStatus.FAIL,
    "error": CheckStatus.FAIL,
    "skipped": CheckStatus.SKIPPED,
}


def validate_dataset(dataset_path: str | Path, *, profile: str | None = None) -> QualityReport:
    path = Path(dataset_path).expanduser()
    if not path.exists():
        raise ValidationInputError(
            f"数据集不存在：{path}",
            suggestions=["先调用 fetch_boundary，或传入可读的本地路径"],
        )
    try:
        frame = gpd.read_file(path)
    except Exception as exc:
        raise ValidationInputError(
            f"无法读取数据集：{exc}",
            suggestions=["确认格式受 pyogrio 支持（GeoJSON/GPKG/Parquet）"],
        ) from exc

    backend = "builtin"
    checks: list[QualityCheck]
    audit_geodataframe: Callable[..., Any] | None = None
    try:
        from geoqc import audit_geodataframe as _audit_geodataframe
    except ImportError:
        pass
    else:
        audit_geodataframe = _audit_geodataframe

    if audit_geodataframe is not None:
        try:
            result = audit_geodataframe(
                frame,
                dataset_name=path.stem,
                preset=profile or None,
            )
            checks = _map_geoqc(result)
            backend = "geoqc"
        except Exception as exc:
            checks = _builtin_checks(frame)
            checks.append(
                QualityCheck(
                    check_id="geoqc.run",
                    category="backend",
                    status=CheckStatus.NOT_RUN,
                    message=f"GeoQC 执行失败，已回退内置检查：{exc}",
                )
            )
            backend = "builtin+fallback"
    else:
        checks = _builtin_checks(frame)

    verdict = derive_verdict(checks)
    return QualityReport(
        dataset_path=str(path),
        backend=backend,
        generated_at=utc_now(),
        checks=checks,
        verdict=verdict,
        summary=summarize_checks(checks),
    )


def _map_geoqc(result: Any) -> list[QualityCheck]:
    checks: list[QualityCheck] = []
    for item in getattr(result, "checks", ()):
        raw_status = getattr(item, "status", None)
        status_value = str(getattr(raw_status, "value", raw_status))
        status = _STATUS_MAP.get(status_value, CheckStatus.NOT_RUN)
        counts = dict(getattr(item, "counts", {}) or {})
        issues = tuple(getattr(item, "issues", ()) or ())
        evidence_parts: list[str] = []
        for issue in issues[:3]:
            message = getattr(issue, "message", None) or str(issue)
            evidence_parts.append(str(message)[:200])
        reason = getattr(item, "reason", None)
        if reason and not evidence_parts:
            evidence_parts.append(str(reason))
        checks.append(
            QualityCheck(
                check_id=str(getattr(item, "name", "geoqc.check")),
                category="geoqc",
                status=status,
                message=reason or ("通过" if status is CheckStatus.PASS else "未通过"),
                observed=counts,
                evidence="; ".join(evidence_parts) or None,
            )
        )
    if not checks:
        checks.append(
            QualityCheck(
                check_id="geoqc.checks",
                category="geoqc",
                status=CheckStatus.NOT_RUN,
                message="GeoQC 返回空检查集，不能据此判定通过",
            )
        )
    return checks


def _builtin_checks(frame: gpd.GeoDataFrame) -> list[QualityCheck]:
    checks: list[QualityCheck] = []
    feature_count = len(frame)
    checks.append(
        QualityCheck(
            check_id="features.count",
            category="structure",
            status=CheckStatus.PASS if feature_count > 0 else CheckStatus.FAIL,
            message=f"要素数 {feature_count}",
            threshold=">0",
            observed=feature_count,
        )
    )

    crs = frame.crs.to_string() if frame.crs is not None else None
    checks.append(
        QualityCheck(
            check_id="crs.defined",
            category="crs",
            status=CheckStatus.PASS if crs else CheckStatus.FAIL,
            message=f"CRS: {crs}" if crs else "缺少 CRS 定义",
            observed=crs,
        )
    )

    geometries = list(frame.geometry)
    null_indices = [index for index, geom in enumerate(geometries) if geom is None]
    empty_indices = [
        index for index, geom in enumerate(geometries) if geom is not None and geom.is_empty
    ]
    checks.append(
        QualityCheck(
            check_id="geometry.null",
            category="geometry",
            status=CheckStatus.FAIL if null_indices else CheckStatus.PASS,
            message=f"空几何对象 {len(null_indices)} 个",
            observed=null_indices[:20],
            evidence=f"索引: {null_indices[:20]}" if null_indices else None,
        )
    )
    checks.append(
        QualityCheck(
            check_id="geometry.empty",
            category="geometry",
            status=CheckStatus.FAIL if empty_indices else CheckStatus.PASS,
            message=f"空几何 {len(empty_indices)} 个",
            observed=empty_indices[:20],
            evidence=f"索引: {empty_indices[:20]}" if empty_indices else None,
        )
    )

    invalid_indices: list[int] = []
    reasons: list[str] = []
    for index, geom in enumerate(geometries):
        if geom is None or geom.is_empty:
            continue
        if not geom.is_valid:
            invalid_indices.append(index)
            if len(reasons) < 5:
                reasons.append(f"{index}: {explain_validity(geom)}")
    checks.append(
        QualityCheck(
            check_id="geometry.valid",
            category="geometry",
            status=CheckStatus.FAIL if invalid_indices else CheckStatus.PASS,
            message=f"无效几何 {len(invalid_indices)} 个",
            threshold="0 个无效几何",
            observed={"invalid": len(invalid_indices), "indices": invalid_indices[:20]},
            evidence="; ".join(reasons) or None,
        )
    )

    bad_types = sorted(
        {
            geom.geom_type
            for geom in geometries
            if geom is not None and not geom.is_empty and geom.geom_type not in _GEOMETRY_TYPES
        }
    )
    checks.append(
        QualityCheck(
            check_id="geometry.polygonal",
            category="geometry",
            status=CheckStatus.WARN if bad_types else CheckStatus.PASS,
            message=(
                f"非面要素类型：{', '.join(bad_types)}"
                if bad_types
                else "全部为 Polygon/MultiPolygon"
            ),
            observed=bad_types,
        )
    )

    valid_wkb = [
        shapely.to_wkb(geom)
        for geom in geometries
        if geom is not None and not geom.is_empty
    ]
    duplicate_count = len(valid_wkb) - len(set(valid_wkb))
    checks.append(
        QualityCheck(
            check_id="geometry.duplicates",
            category="geometry",
            status=CheckStatus.WARN if duplicate_count else CheckStatus.PASS,
            message=f"完全重复的几何 {duplicate_count} 个",
            observed=duplicate_count,
        )
    )

    attribute_columns = [column for column in frame.columns if column != frame.geometry.name]
    checks.append(
        QualityCheck(
            check_id="attributes.present",
            category="attributes",
            status=CheckStatus.WARN if not attribute_columns else CheckStatus.PASS,
            message=f"非几何属性列 {len(attribute_columns)} 个",
            observed=attribute_columns[:20],
        )
    )

    return checks


__all__ = ["validate_dataset"]
