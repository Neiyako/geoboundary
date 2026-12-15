"""边界质量报告：优先 GeoQC（文件级/内存级），缺失时回退内置 Shapely 检查。"""

from __future__ import annotations

import hashlib
import json
from pathlib import Path
from typing import Any

import geopandas as gpd
import shapely
from shapely.validation import explain_validity

from ..errors import ValidationInputError
from ..fingerprint import frame_fingerprint
from ..models import (
    CheckStatus,
    QualityCategoryScore,
    QualityCheck,
    QualityIssue,
    QualityReport,
    RepairRecord,
    derive_verdict,
    summarize_checks,
    utc_now,
)
from ..precision import MAX_MEAN_SEGMENT_KM, profile_geometry
from ..security import safe_child_path
from ..topology import coverage_checks, reprojection_check, structural_checks

_GEOMETRY_TYPES = {"Polygon", "MultiPolygon"}
_STATUS_MAP = {
    "passed": CheckStatus.PASS,
    "pass": CheckStatus.PASS,
    "failed": CheckStatus.FAIL,
    "fail": CheckStatus.FAIL,
    "error": CheckStatus.FAIL,
    "skipped": CheckStatus.SKIPPED,
    "not_run": CheckStatus.NOT_RUN,
}
_FAIL_SEVERITIES = {"error", "critical", "fatal"}
_WARN_SEVERITIES = {"warning", "warn"}
# 这些 SKIPPED 是 profile 的配置范围，不是数据证据缺口；过滤掉但必须
# 在 geoqc.scope 检查中显式记录，避免把“未评估”伪装成“已通过”。
_CONFIG_SCOPE_SKIP_MARKERS = (
    "Check not selected by quality profile",
    "No attribute schema configured",
    "No spatial rules were configured",
)
_PROFILE_PRESETS = {
    "parcel": "parcel",
    "road": "road",
    "road-network": "road",
    "admin-boundary": "admin_boundary",
    "admin_boundary": "admin_boundary",
    "administrative-boundary": "admin_boundary",
    "point-survey": "point_survey",
    "point_survey": "point_survey",
}


def validate_dataset(
    dataset_path: str | Path,
    *,
    profile: str | None = None,
    layer: str | None = None,
) -> QualityReport:
    path = Path(dataset_path).expanduser()
    if not path.exists():
        raise ValidationInputError(
            f"数据集不存在：{path}",
            suggestions=["先调用 fetch_boundary，或传入可读的本地路径"],
        )
    data_path = _resolve_data_path(path)
    unattested_layers = _unattested_layers(path, data_path, layer=layer)
    read_layer = layer if data_path.suffix.casefold() in {".gpkg", ".gdb"} else None
    try:
        if data_path.suffix.casefold() == ".parquet":
            frame = gpd.read_parquet(data_path)
        else:
            frame = gpd.read_file(data_path, layer=read_layer)
    except Exception as exc:
        raise ValidationInputError(
            f"无法读取数据集：{exc}",
            suggestions=["确认格式受 pyogrio 支持（GeoJSON/GPKG/Parquet）"],
        ) from exc

    fingerprint = frame_fingerprint(frame)
    repairs, repair_notes = _load_repairs(path, data_path)
    geoqc = _run_geoqc(data_path, frame, profile, layer=read_layer)
    if geoqc is not None:
        backend, checks, issues, quality_score, category_scores, schema_version = geoqc
    else:
        backend = "builtin"
        checks = _builtin_checks(frame)
        issues = []
        quality_score = None
        category_scores = []
        schema_version = None

    checks.extend(structural_checks(frame))
    checks.append(reprojection_check(frame))
    checks.extend(coverage_checks(frame, include_overlaps=backend != "geoqc"))
    if not any(check.check_id == "features.count" for check in checks):
        checks.append(_feature_count_check(frame))
    if unattested_layers:
        checks.append(
            QualityCheck(
                check_id="dataset.layers",
                category="structure",
                status=CheckStatus.NOT_RUN,
                message=(
                    f"数据集包含多个图层，本次只审计 {data_path.name}；"
                    f"未审计：{', '.join(unattested_layers[:10])}"
                ),
                observed={
                    "audited": data_path.name,
                    "unattested": unattested_layers[:20],
                },
            )
        )

    if repair_notes:
        checks.append(
            QualityCheck(
                check_id="manifest.repairs",
                category="manifest",
                status=CheckStatus.WARN,
                message=f"manifest 有 {len(repair_notes)} 条修复记录无法使用",
                evidence="; ".join(repair_notes[:5]),
            )
        )
    if not any(check.check_id == "geometry.precision" for check in checks):
        checks.append(_precision_check(frame))
    verdict = derive_verdict(checks)
    return QualityReport(
        dataset_path=str(data_path),
        backend=backend,
        generated_at=utc_now(),
        checks=checks,
        verdict=verdict,
        summary=summarize_checks(checks),
        dataset_fingerprint=fingerprint,
        geoqc_schema_version=schema_version,
        quality_score=quality_score,
        category_scores=category_scores,
        issues=issues,
        repairs=repairs,
    )


def _resolve_data_path(path: Path) -> Path:
    if not path.is_dir():
        return path
    manifest_path = path / "manifest.json"
    if manifest_path.is_file():
        try:
            manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
        except Exception:
            manifest = None
        if isinstance(manifest, dict):
            raw_layers = manifest.get("layers") or []
            for layer in raw_layers:
                if not isinstance(layer, dict) or not isinstance(layer.get("path"), str):
                    continue
                candidate = safe_child_path(path, layer["path"])
                if candidate is not None and candidate.is_file():
                    return candidate
    candidates = [
        candidate
        for pattern in ("*.geojson", "*.gpkg", "*.parquet")
        for candidate in sorted(path.glob(pattern))
        if candidate.is_file()
    ]
    if len(candidates) > 1:
        names = ", ".join(item.name for item in candidates[:8])
        raise ValidationInputError(
            f"dataset 目录包含多个候选边界文件，无法确定审计对象：{names}",
            suggestions=["传入具体的文件路径", "或在 manifest.layers[].path 中声明唯一图层"],
        )
    if candidates:
        return candidates[0]
    raise ValidationInputError(
        f"dataset 目录中没有可读取的边界文件：{path}",
        suggestions=["确认目录包含 boundary.geojson 或 manifest.layers[].path"],
    )


def _unattested_layers(
    dataset: Path,
    data_path: Path,
    *,
    layer: str | None = None,
) -> list[str]:
    """数据集声明的其他图层；未审计的图层必须显式记录，不能让结论暗示已覆盖。"""
    if dataset.is_dir():
        manifest_path = dataset / "manifest.json"
        if not manifest_path.is_file():
            return []
        try:
            manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
        except Exception:
            return []
        if not isinstance(manifest, dict):
            return []
        names: list[str] = []
        for layer in manifest.get("layers") or []:
            if not isinstance(layer, dict) or not isinstance(layer.get("path"), str):
                continue
            candidate = safe_child_path(dataset, layer["path"])
            if (
                candidate is not None
                and candidate.is_file()
                and candidate.resolve() != data_path.resolve()
            ):
                names.append(str(layer["path"]))
        return names
    if data_path.suffix.casefold() == ".gpkg":
        try:
            import pyogrio

            names = [
                str(row[0]) for row in pyogrio.list_layers(data_path) if len(row)
            ]
        except Exception:
            return []
        if len(names) <= 1:
            return []
        audited = layer if layer is not None else names[0]
        return [name for name in names if name != audited]
    return []


def _run_geoqc(
    path: Path,
    frame: gpd.GeoDataFrame,
    profile: str | None,
    *,
    layer: str | None = None,
) -> tuple[
    str,
    list[QualityCheck],
    list[QualityIssue],
    float | None,
    list[QualityCategoryScore],
    str | None,
] | None:
    try:
        import geoqc
    except ImportError:
        return None

    try:
        profile_arg, preset_arg = _profile_args(geoqc, profile, path=path)
    except ValidationInputError:
        raise
    except Exception as exc:
        raise ValidationInputError(
            f"质量 profile 无法加载：{exc}",
            suggestions=["传入 .json/.yaml profile 文件或内置 profile 名称"],
        ) from exc
    errors: list[str] = []
    if path.is_file():
        try:
            audit_kwargs: dict[str, Any] = {
                "profile": profile_arg,
                "preset": preset_arg,
            }
            if layer is not None:
                audit_kwargs["layer"] = layer
            result = geoqc.audit_dataset(path, **audit_kwargs)
        except Exception as exc:
            errors.append(f"audit_dataset: {exc}")
        else:
            return _map_geoqc(result, backend="geoqc", engine="file")
    try:
        result = geoqc.audit_geodataframe(
            frame,
            dataset_name=path.stem,
            profile=profile_arg,
            preset=preset_arg,
        )
    except Exception as exc:
        errors.append(f"audit_geodataframe: {exc}")
    else:
        return _map_geoqc(
            result,
            backend="geoqc",
            engine="memory",
            fallback_reason=errors[0] if errors else None,
        )

    checks = _builtin_checks(frame)
    checks.append(
        QualityCheck(
            check_id="geoqc.run",
            category="backend",
            status=CheckStatus.NOT_RUN,
            message="GeoQC 执行失败，已回退内置检查：" + "；".join(errors),
        )
    )
    return "builtin+fallback", checks, [], None, [], None


def _profile_args(
    geoqc: Any,
    profile: str | None,
    *,
    path: Path | None = None,
) -> tuple[Any, str | None]:
    """解析 profile：文件走 load_quality_profile，内置名称映射到 preset 配置。

    未显式指定时使用行政边界默认配置：几何、CRS 与拓扑检查必须运行；
    ``no_overlap`` 为错误，缝隙/重复几何由内置检查以 WARN 报告。
    """
    if profile is None:
        if path is None:
            return None, None
        return _default_boundary_profile(geoqc, path), None
    candidate = Path(profile).expanduser()
    if candidate.is_file():
        try:
            return geoqc.load_quality_profile(candidate), None
        except Exception as exc:
            raise ValidationInputError(
                f"质量 profile 无法加载：{candidate}：{exc}",
                suggestions=["确认文件是有效的 GeoQC JSON/YAML profile"],
            ) from exc
    key = profile.strip().casefold()
    preset = _PROFILE_PRESETS.get(key)
    if preset is not None:
        try:
            return geoqc.QualityProfile(name=preset, preset=preset), None
        except Exception as exc:
            raise ValidationInputError(
                f"无法构造内置 profile {profile!r}：{exc}",
            ) from exc
    raise ValidationInputError(
        f"未知质量 profile {profile!r}",
        suggestions=[
            "内置名称：parcel、road-network、administrative-boundary、point-survey",
            "或传入 .json/.yaml profile 文件路径",
        ],
    )


def _default_boundary_profile(geoqc: Any, path: Path) -> Any:
    """行政边界默认质量配置：几何/CRS/拓扑必跑，属性与跨图层检查不参与。

    GeoQC 只承载 ``no_overlap``（重叠是明确的拓扑错误）；缝隙与重复几何由
    ``topology.coverage_checks`` / ``structural_checks`` 以 WARN 报告，避免
    GeoQC 把 warning 级规则静默记为 passed 而丢失证据。
    """
    rules = [
        geoqc.TopologyRule(
            rule_type=geoqc.TopologyRuleType.NO_OVERLAP,
            layer=layer,
        )
        for layer in _layer_names(path)
    ]
    return geoqc.QualityProfile(
        name="administrative-boundary",
        enabled_checks=("geometry", "crs", "topology"),
        topology_rules=tuple(rules),
    )


def _layer_names(path: Path) -> list[str]:
    """读取文件图层名；GeoQC 对单文件图层的命名与 pyogrio 一致。"""
    try:
        import pyogrio

        names = [str(row[0]) for row in pyogrio.list_layers(path) if len(row)]
        if names:
            return names
    except Exception:
        pass
    return [path.stem]


def _map_geoqc(
    result: Any,
    *,
    backend: str,
    engine: str,
    fallback_reason: str | None = None,
) -> tuple[
    str,
    list[QualityCheck],
    list[QualityIssue],
    float | None,
    list[QualityCategoryScore],
    str | None,
]:
    raw_checks = list(getattr(result, "checks", ()) or ())
    raw_issues = list(getattr(result, "issues", ()) or ())
    issues = _map_issues(raw_issues)

    checks: list[QualityCheck] = [
        QualityCheck(
            check_id="geoqc.engine",
            category="backend",
            status=CheckStatus.PASS,
            message=f"GeoQC engine={engine}",
            observed={"engine": engine, "backend": backend},
        )
    ]
    excluded_checks: list[str] = []
    for item in raw_checks:
        raw_status = getattr(item, "status", None)
        status = _STATUS_MAP.get(_value(raw_status) or "", CheckStatus.NOT_RUN)
        issues_in_check = list(getattr(item, "issues", ()) or ())
        if status is CheckStatus.FAIL and issues_in_check:
            severities = {
                (_value(getattr(issue, "severity", None)) or "").casefold()
                for issue in issues_in_check
            }
            if severities & _WARN_SEVERITIES and not severities & _FAIL_SEVERITIES:
                status = CheckStatus.WARN
        evidence_parts = [
            str(getattr(issue, "message", issue))[:200]
            for issue in issues_in_check[:3]
        ]
        reason = getattr(item, "reason", None)
        reason_text = str(reason or "")
        check_name = str(getattr(item, "name", "geoqc.check"))
        if status is CheckStatus.SKIPPED and any(
            marker in reason_text for marker in _CONFIG_SCOPE_SKIP_MARKERS
        ):
            excluded_checks.append(check_name)
            continue
        if reason and not evidence_parts:
            evidence_parts.append(reason_text)
        checks.append(
            QualityCheck(
                check_id=check_name,
                category="geoqc",
                status=status,
                message=str(reason or _status_message(status)),
                observed=dict(getattr(item, "counts", {}) or {}),
                evidence="; ".join(evidence_parts) or None,
            )
        )

    if excluded_checks:
        checks.append(
            QualityCheck(
                check_id="geoqc.scope",
                category="backend",
                status=CheckStatus.PASS,
                message=(
                    "质量 profile 未启用以下检查（配置范围，非数据缺陷）："
                    + ", ".join(sorted(set(excluded_checks)))
                ),
                observed={"excluded_checks": sorted(set(excluded_checks))},
            )
        )

    existing_check_ids = {check.check_id for check in checks}
    for issue_check in _checks_from_issues(issues):
        if issue_check.check_id not in existing_check_ids:
            checks.append(issue_check)

    if not raw_checks:
        checks.append(
            QualityCheck(
                check_id="geoqc.checks",
                category="geoqc",
                status=CheckStatus.NOT_RUN,
                message="GeoQC 未返回细分检查集，不能据此判定全部检查通过",
            )
        )
    if fallback_reason is not None:
        checks.append(
            QualityCheck(
                check_id="geoqc.file_engine",
                category="backend",
                status=CheckStatus.WARN,
                message=(
                    "文件级审计失败，已回退内存审计（可能只覆盖默认图层）："
                    + fallback_reason
                ),
            )
        )

    overall_status = _STATUS_MAP.get(
        _value(getattr(result, "status", None)) or "", CheckStatus.NOT_RUN
    )
    if overall_status is CheckStatus.FAIL and issues:
        severities = {(issue.severity or "").casefold() for issue in issues}
        if severities & _WARN_SEVERITIES and not severities & _FAIL_SEVERITIES:
            overall_status = CheckStatus.WARN
    checks.append(
        QualityCheck(
            check_id="geoqc.overall",
            category="geoqc",
            status=overall_status,
            message=f"GeoQC 总体状态：{_value(getattr(result, 'status', None))}",
            observed={
                "quality_score": getattr(result, "quality_score", None),
                "issue_count": len(issues),
                "is_clean": getattr(result, "is_clean", None),
            },
        )
    )

    category_scores = [
        QualityCategoryScore(
            category=str(getattr(item, "category", "unknown")),
            score=float(getattr(item, "score", 0.0)),
            issue_count=int(getattr(item, "issue_count", 0)),
        )
        for item in getattr(result, "category_scores", ()) or ()
    ]
    schema_version = getattr(result, "schema_version", None)
    quality_score = getattr(result, "quality_score", None)
    return (
        backend,
        checks,
        issues,
        float(quality_score) if quality_score is not None else None,
        category_scores,
        str(schema_version) if schema_version is not None else None,
    )


def _map_issues(raw_issues: list[Any]) -> list[QualityIssue]:
    issues: list[QualityIssue] = []
    seen: set[tuple[str, str | None, int | None, str, int | None]] = set()
    for item in raw_issues:
        code = str(getattr(item, "code", "geoqc.issue"))
        message = str(getattr(item, "message", item))
        fingerprint = getattr(item, "fingerprint", None)
        if callable(fingerprint):
            fingerprint = fingerprint()
        feature_index = getattr(item, "feature_index", None)
        if feature_index is None:
            indices = getattr(item, "feature_indices", ())
            if indices:
                feature_index = int(indices[0])
        geometry_wkt = str(getattr(item, "geometry_wkt", "") or "")
        related_index = getattr(item, "related_feature_index", None)
        key = (
            code,
            str(fingerprint) if fingerprint is not None else None,
            feature_index,
            geometry_wkt,
            int(related_index) if related_index is not None else None,
        )
        if key in seen:
            continue
        seen.add(key)
        if fingerprint is None:
            fingerprint = hashlib.sha256(
                f"{code}:{message}:{feature_index}".encode()
            ).hexdigest()[:24]
        severity = _value(getattr(item, "severity", None))
        repair_risk = _value(getattr(item, "repair_risk", None))
        issues.append(
            QualityIssue(
                code=code,
                message=message,
                category=_value(getattr(item, "category", None)),
                severity=severity,
                fingerprint=str(fingerprint),
                repair_risk=repair_risk,
                recommendation=_value(getattr(item, "recommendation", None)),
                feature_index=feature_index,
            )
        )
    return issues


def _checks_from_issues(issues: list[QualityIssue]) -> list[QualityCheck]:
    groups: dict[str, list[QualityIssue]] = {}
    for issue in issues:
        groups.setdefault(issue.category or "geoqc", []).append(issue)
    checks: list[QualityCheck] = []
    for category, items in groups.items():
        severities = {(item.severity or "").casefold() for item in items}
        if severities & _FAIL_SEVERITIES:
            status = CheckStatus.FAIL
        elif severities & _WARN_SEVERITIES:
            status = CheckStatus.WARN
        else:
            status = CheckStatus.PASS
        checks.append(
            QualityCheck(
                check_id=f"geoqc.{category}",
                category="geoqc",
                status=status,
                message=f"{category}: {len(items)} 条发现",
                observed={"issue_count": len(items)},
                evidence="; ".join(item.message[:200] for item in items[:3]),
            )
        )
    return checks


def _status_message(status: CheckStatus) -> str:
    return {
        CheckStatus.PASS: "通过",
        CheckStatus.WARN: "有警告",
        CheckStatus.FAIL: "未通过",
        CheckStatus.SKIPPED: "检查未配置或跳过",
        CheckStatus.NOT_RUN: "检查未运行",
    }[status]


def _value(value: Any) -> str | None:
    if value is None:
        return None
    raw = getattr(value, "value", value)
    return str(raw)


def _load_repairs(path: Path, data_path: Path) -> tuple[list[RepairRecord], list[str]]:
    """只附加 manifest 明确声明属于该数据文件的修复记录。"""
    directory = path if path.is_dir() else path.parent
    manifest_path = directory / "manifest.json"
    if not manifest_path.is_file():
        return [], []
    try:
        manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    except Exception as exc:
        return [], [f"manifest.json 无法解析：{exc}"]
    if not isinstance(manifest, dict):
        return [], ["manifest.json 不是 JSON 对象"]
    raw_layers = manifest.get("layers") or []
    layer_paths = {
        str(layer.get("path"))
        for layer in raw_layers
        if isinstance(layer, dict) and layer.get("path")
    }
    processing = manifest.get("processing")
    geometry = processing.get("geometry") if isinstance(processing, dict) else None
    raw_repairs = geometry.get("repairs") if isinstance(geometry, dict) else None
    if not isinstance(raw_repairs, list) or not raw_repairs:
        return [], []
    if layer_paths and data_path.name not in layer_paths:
        return [], [f"manifest 未声明 {data_path.name}，修复记录未附加"]
    if not layer_paths:
        return [], ["manifest 未声明图层，修复记录未附加"]
    repairs: list[RepairRecord] = []
    notes: list[str] = []
    for index, item in enumerate(raw_repairs):
        try:
            repairs.append(RepairRecord.model_validate(item))
        except Exception as exc:
            notes.append(f"repairs[{index}] 无效：{str(exc)[:160]}")
    return repairs, notes


def _precision_check(frame: gpd.GeoDataFrame) -> QualityCheck:
    # 必须全量测量：抽样可能漏掉粗要素并给出错误的 PASS。
    precision = profile_geometry(frame)
    coarse_km = precision.get("max_feature_mean_segment_km")
    if precision.get("vertices"):
        status = (
            CheckStatus.WARN
            if coarse_km is not None and coarse_km > MAX_MEAN_SEGMENT_KM
            else CheckStatus.PASS
        )
        message = (
            f"最粗要素平均边长 {coarse_km} km（阈值 {MAX_MEAN_SEGMENT_KM} km）；"
            f"顶点 {precision['vertices']}，要素 {precision['features']}"
        )
        evidence = "; ".join(
            f"{item['name'] or item['index']}: {item['mean_segment_km']} km"
            for item in precision.get("coarse_features", [])
        ) or None
    else:
        status = CheckStatus.WARN
        message = "没有可评估的面几何，无法计算边界精度"
        evidence = None
    return QualityCheck(
        check_id="geometry.precision",
        category="geometry",
        status=status,
        message=message,
        threshold=f"最粗要素平均边长 ≤ {MAX_MEAN_SEGMENT_KM} km",
        observed={
            "vertices": precision.get("vertices"),
            "mean_segment_km": precision.get("mean_segment_km"),
            "max_feature_mean_segment_km": coarse_km,
            "coarse_features": precision.get("coarse_features", []),
        },
        evidence=evidence,
    )


def _feature_count_check(frame: gpd.GeoDataFrame) -> QualityCheck:
    feature_count = len(frame)
    return QualityCheck(
        check_id="features.count",
        category="structure",
        status=CheckStatus.PASS if feature_count > 0 else CheckStatus.FAIL,
        message=f"要素数 {feature_count}",
        threshold=">0",
        observed=feature_count,
    )


def _builtin_checks(frame: gpd.GeoDataFrame) -> list[QualityCheck]:
    checks: list[QualityCheck] = [_feature_count_check(frame)]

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

    checks.append(_precision_check(frame))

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
