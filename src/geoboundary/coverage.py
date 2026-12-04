"""覆盖完整性：期望单元集 vs 实际单元集，检出缺失、多余与几何差异。"""

from __future__ import annotations

from collections import Counter
from collections.abc import Sequence
from pathlib import Path

import geopandas as gpd

from .compare import (
    DEFAULT_COMPARISON_CRS,
    DEFAULT_CONTAINMENT_THRESHOLD,
    DEFAULT_MIN_IOU,
    compare_boundaries,
    load_unit_refs,
    normalize_unit_name,
)
from .errors import CoverageError
from .models import ComparisonReport, CoverageReport, UnitRef, Verdict, utc_now


def check_coverage(
    actual: str | Path | gpd.GeoDataFrame,
    expected: str | Path | gpd.GeoDataFrame | None = None,
    *,
    expected_units: Sequence[str] | None = None,
    expected_count: int | None = None,
    name_column: str | None = None,
    id_column: str | None = None,
    target_crs: str = DEFAULT_COMPARISON_CRS,
    min_iou: float = DEFAULT_MIN_IOU,
    containment_threshold: float = DEFAULT_CONTAINMENT_THRESHOLD,
    layer: str | None = None,
) -> CoverageReport:
    """检查实际数据是否覆盖期望单元集；缺失/多余单元会指名输出。"""
    provided = [
        item
        for item in (expected is not None, expected_units is not None, expected_count is not None)
        if item
    ]
    if not provided:
        raise CoverageError(
            "覆盖检查需要期望单元集：reference_path、expected_units 或 expected_count",
            code="expected_missing",
            suggestions=[
                "传入参考 dataset 路径以获得逐单元缺失/多余清单",
                "只有期望数量时只能做数量检查，不能定位缺失单元",
            ],
        )
    if len(provided) > 1:
        raise CoverageError(
            "expected、expected_units、expected_count 只能提供一个",
            code="expected_ambiguous",
        )
    actual_path = str(actual) if not isinstance(actual, gpd.GeoDataFrame) else "<GeoDataFrame>"

    if expected is not None:
        return _compare_with_reference(
            actual,
            expected,
            name_column=name_column,
            id_column=id_column,
            target_crs=target_crs,
            min_iou=min_iou,
            containment_threshold=containment_threshold,
            layer=layer,
        )
    if expected_units is not None:
        return _compare_with_names(
            actual,
            expected_units,
            actual_path=actual_path,
            name_column=name_column,
            id_column=id_column,
            layer=layer,
        )
    return _compare_with_count(
        actual,
        expected_count=expected_count if expected_count is not None else 0,
        actual_path=actual_path,
        name_column=name_column,
        id_column=id_column,
        layer=layer,
    )


def coverage_from_comparison(comparison: ComparisonReport) -> CoverageReport:
    """从逐单元对比结果派生覆盖报告，避免重复读取与重复计算。"""
    actual_path = comparison.right_path or "<GeoDataFrame>"
    missing = list(comparison.left_only)
    extra = list(comparison.right_only)
    geometry_mismatches = [
        match for match in comparison.matches if match.status == "geometry_mismatch"
    ]
    if missing or extra:
        verdict = Verdict.FAILED
    elif geometry_mismatches:
        verdict = Verdict.PASSED_WITH_WARNINGS
    elif comparison.matched_count == 0 and comparison.left_feature_count > 0:
        verdict = Verdict.FAILED
    else:
        verdict = Verdict.PASSED

    warnings = list(comparison.warnings)
    if missing:
        warnings.append(f"缺失 {len(missing)} 个期望单元")
    if extra:
        warnings.append(f"出现 {len(extra)} 个期望集之外的单元")
    if geometry_mismatches:
        warnings.append(f"{len(geometry_mismatches)} 个单元几何与参考数据集不一致")
    evidence = [
        f"expected dataset: {comparison.left_path}（{comparison.left_feature_count} 单元）",
        f"actual dataset: {comparison.right_path}（{comparison.right_feature_count} 单元）",
        f"matched: {comparison.matched_count}",
    ]
    if missing:
        evidence.append("missing: " + ", ".join(_ref_label(item) for item in missing))
    if extra:
        evidence.append("extra: " + ", ".join(_ref_label(item) for item in extra))
    return CoverageReport(
        generated_at=utc_now(),
        actual_path=actual_path,
        expected_path=comparison.left_path,
        expected_source="dataset",
        actual_count=comparison.right_feature_count,
        expected_count=comparison.left_feature_count,
        matched_count=comparison.matched_count,
        missing=missing,
        extra=extra,
        geometry_mismatches=geometry_mismatches,
        verdict=verdict,
        warnings=warnings,
        evidence=evidence,
    )


def _compare_with_reference(
    actual: str | Path | gpd.GeoDataFrame,
    expected: str | Path | gpd.GeoDataFrame,
    *,
    name_column: str | None,
    id_column: str | None,
    target_crs: str,
    min_iou: float,
    containment_threshold: float,
    layer: str | None,
) -> CoverageReport:
    comparison = compare_boundaries(
        expected,
        actual,
        target_crs=target_crs,
        name_column=name_column,
        id_column=id_column,
        min_iou=min_iou,
        containment_threshold=containment_threshold,
        layer=layer,
    )
    return coverage_from_comparison(comparison)


def _compare_with_names(
    actual: str | Path | gpd.GeoDataFrame,
    expected_units: Sequence[str],
    *,
    actual_path: str,
    name_column: str | None,
    id_column: str | None,
    layer: str | None,
) -> CoverageReport:
    expected_norm = [
        (str(item), normalize_unit_name(item)) for item in expected_units if str(item).strip()
    ]
    if not expected_norm:
        raise CoverageError(
            "expected_units 不能为空",
            code="expected_missing",
        )
    actual_refs = load_unit_refs(
        actual,
        name_column=name_column,
        id_column=id_column,
        layer=layer,
    )
    expected_counts = Counter(key for _, key in expected_norm if key)
    actual_counts = Counter(
        normalize_unit_name(ref.name) for ref in actual_refs if ref.name
    )
    seen_expected: Counter[str] = Counter()
    missing: list[UnitRef] = []
    for original, key in expected_norm:
        if not key:
            missing.append(UnitRef(name=original, unit_id=None, index=-1, bbox=None))
            continue
        seen_expected[key] += 1
        if seen_expected[key] > actual_counts.get(key, 0):
            missing.append(
                UnitRef(name=original, unit_id=None, index=-1, bbox=None)
            )
    seen_actual: Counter[str] = Counter()
    extra: list[UnitRef] = []
    unidentified: list[UnitRef] = []
    for ref in actual_refs:
        key = normalize_unit_name(ref.name)
        if not key:
            unidentified.append(ref)
            extra.append(ref)
            continue
        seen_actual[key] += 1
        if seen_actual[key] > expected_counts.get(key, 0):
            extra.append(ref)
    matched_count = sum(
        min(expected_counts[key], actual_counts[key]) for key in expected_counts
    )
    warnings: list[str] = []
    if extra:
        warnings.append(f"{len(extra)} 个实际单元不在 expected_units 中")
    if unidentified:
        warnings.append(
            f"{len(unidentified)} 个实际单元名称规范化后为空，已计为 extra（无法确认身份）"
        )
    if any(not key for _, key in expected_norm):
        warnings.append("部分 expected_units 规范化后为空，无法可靠匹配")
    if not any(ref.name for ref in actual_refs):
        warnings.append("实际数据没有可识别的名称列，无法按名称匹配")
    verdict = Verdict.FAILED if missing or extra else Verdict.PASSED
    evidence = [
        f"expected units(list): {len(expected_norm)}",
        f"actual units: {len(actual_refs)}",
        f"matched: {matched_count}",
    ]
    if missing:
        evidence.append("missing: " + ", ".join(_ref_label(item) for item in missing))
    if extra:
        evidence.append("extra: " + ", ".join(_ref_label(item) for item in extra))
    return CoverageReport(
        generated_at=utc_now(),
        actual_path=actual_path,
        expected_path=None,
        expected_source="list",
        actual_count=len(actual_refs),
        expected_count=len(expected_norm),
        matched_count=matched_count,
        missing=missing,
        extra=extra,
        geometry_mismatches=[],
        verdict=verdict,
        warnings=warnings,
        evidence=evidence,
    )


def _compare_with_count(
    actual: str | Path | gpd.GeoDataFrame,
    *,
    expected_count: int,
    actual_path: str,
    name_column: str | None,
    id_column: str | None,
    layer: str | None,
) -> CoverageReport:
    if expected_count < 0:
        raise CoverageError(
            f"expected_count 不能为负数：{expected_count}",
            code="invalid_expected_count",
        )
    actual_refs = load_unit_refs(
        actual,
        name_column=name_column,
        id_column=id_column,
        layer=layer,
    )
    actual_count = len(actual_refs)
    warnings: list[str] = []
    differences: list[str] = []
    if actual_count != expected_count:
        verdict = Verdict.FAILED
        differences.append(
            f"actual {actual_count} 个单元，期望 {expected_count} 个"
        )
    else:
        verdict = Verdict.INSUFFICIENT_EVIDENCE
        warnings.append(
            "仅校验了数量，未提供期望单元名称或参考 dataset；"
            "无法确认具体缺失/多余单元"
        )
    evidence = [
        f"expected count: {expected_count}",
        f"actual count: {actual_count}",
        "count-only 检查未校验单元身份，matched_count 记为 0",
    ]
    return CoverageReport(
        generated_at=utc_now(),
        actual_path=actual_path,
        expected_path=None,
        expected_source="count",
        actual_count=actual_count,
        expected_count=expected_count,
        matched_count=0,
        missing=[],
        extra=[],
        geometry_mismatches=[],
        verdict=verdict,
        warnings=[*warnings, *differences],
        evidence=evidence,
    )


def _ref_label(ref: UnitRef) -> str:
    if ref.name:
        return ref.name
    if ref.unit_id:
        return ref.unit_id
    return f"index={ref.index}"


__all__ = ["check_coverage", "coverage_from_comparison"]
