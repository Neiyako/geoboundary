"""验收编排：质量报告 + 覆盖完整性 + 跨源对比 + 离线重放。"""

from __future__ import annotations

from collections.abc import Sequence
from pathlib import Path

from .compare import (
    DEFAULT_COMPARISON_CRS,
    DEFAULT_CONTAINMENT_THRESHOLD,
    DEFAULT_MIN_IOU,
    compare_boundaries,
)
from .coverage import check_coverage, coverage_from_comparison
from .errors import CoverageError, GeoBoundaryError
from .lockfile import LOCKFILE_NAME, load_lockfile, replay_dataset
from .models import (
    CheckStatus,
    ComparisonReport,
    CoverageReport,
    QualityCheck,
    QualityReport,
    ReplayReport,
    Verdict,
    derive_verdict,
    summarize_checks,
)
from .quality import validate_dataset

_VERDICT_STATUS = {
    Verdict.PASSED: CheckStatus.PASS,
    Verdict.PASSED_WITH_WARNINGS: CheckStatus.WARN,
    Verdict.FAILED: CheckStatus.FAIL,
    Verdict.INSUFFICIENT_EVIDENCE: CheckStatus.NOT_RUN,
}


def assess_dataset(
    dataset_path: str | Path,
    *,
    profile: str | None = None,
    reference_path: str | Path | None = None,
    expected_units: Sequence[str] | None = None,
    expected_count: int | None = None,
    replay: bool | None = None,
    compare: bool = True,
    name_column: str | None = None,
    id_column: str | None = None,
    target_crs: str = DEFAULT_COMPARISON_CRS,
    min_iou: float = DEFAULT_MIN_IOU,
    containment_threshold: float = DEFAULT_CONTAINMENT_THRESHOLD,
    layer: str | None = None,
) -> QualityReport:
    """在质量报告基础上追加覆盖、对比与重放；未提供的检查不参与判定。"""
    report = validate_dataset(dataset_path, profile=profile, layer=layer)
    checks = list(report.checks)
    coverage_report: CoverageReport | None = None
    comparison_report: ComparisonReport | None = None
    replay_report: ReplayReport | None = None

    if (
        reference_path is not None
        or expected_units is not None
        or expected_count is not None
    ):
        provided = sum(
            item is not None
            for item in (reference_path, expected_units, expected_count)
        )
        if provided > 1:
            raise CoverageError(
                "reference_path、expected_units、expected_count 只能提供一个",
                code="expected_ambiguous",
            )
        if reference_path is not None:
            comparison_result = compare_boundaries(
                reference_path,
                dataset_path,
                target_crs=target_crs,
                name_column=name_column,
                id_column=id_column,
                min_iou=min_iou,
                containment_threshold=containment_threshold,
                layer=layer,
            )
            coverage_report = coverage_from_comparison(comparison_result)
            checks.extend(_coverage_checks(coverage_report))
            if compare:
                comparison_report = comparison_result
                checks.extend(_comparison_checks(comparison_result))
        else:
            coverage_report = check_coverage(
                dataset_path,
                expected_units=expected_units,
                expected_count=expected_count,
                name_column=name_column,
                id_column=id_column,
                target_crs=target_crs,
                min_iou=min_iou,
                containment_threshold=containment_threshold,
                layer=layer,
            )
            checks.extend(_coverage_checks(coverage_report))

    directory = _dataset_dir(dataset_path)
    if replay is None:
        replay = _should_auto_replay(dataset_path, directory)
    if replay:
        replay_report = replay_dataset(dataset_path)
        checks.extend(_replay_checks(replay_report))

    verdict = derive_verdict(checks)
    return report.model_copy(
        update={
            "checks": checks,
            "verdict": verdict,
            "summary": summarize_checks(checks),
            "coverage": coverage_report,
            "comparison": comparison_report,
            "replay": replay_report,
        }
    )


def _coverage_checks(report: CoverageReport) -> list[QualityCheck]:
    checks: list[QualityCheck] = []
    if report.expected_source == "count":
        counts_match = report.verdict is not Verdict.FAILED
        checks.append(
            QualityCheck(
                check_id="coverage.count",
                category="coverage",
                status=CheckStatus.PASS if counts_match else CheckStatus.FAIL,
                message=(
                    f"期望 {report.expected_count} 个单元，实际 {report.actual_count} 个；"
                    + (
                        "数量一致，但不能定位具体缺失/多余单元"
                        if counts_match
                        else "数量不一致"
                    )
                ),
                observed={
                    "expected": report.expected_count,
                    "actual": report.actual_count,
                },
            )
        )
        checks.append(
            QualityCheck(
                check_id="coverage.identity",
                category="coverage",
                status=CheckStatus.NOT_RUN,
                message="仅提供期望数量，无法确认具体单元身份",
                observed=report.actual_count,
            )
        )
        return checks
    if report.missing:
        checks.append(
            QualityCheck(
                check_id="coverage.missing",
                category="coverage",
                status=CheckStatus.FAIL,
                message=f"缺失 {len(report.missing)} 个期望单元",
                threshold="缺失 0 个",
                observed=[_label(item) for item in report.missing],
                evidence="; ".join(_label(item) for item in report.missing),
            )
        )
    else:
        checks.append(
            QualityCheck(
                check_id="coverage.missing",
                category="coverage",
                status=CheckStatus.PASS,
                message="没有缺失单元" if report.expected_count else "未提供期望单元集",
                observed=0,
            )
        )
    if report.extra:
        checks.append(
            QualityCheck(
                check_id="coverage.extra",
                category="coverage",
                status=CheckStatus.FAIL,
                message=f"{len(report.extra)} 个单元不在期望集中",
                threshold="多余 0 个",
                observed=[_label(item) for item in report.extra],
                evidence="; ".join(_label(item) for item in report.extra),
            )
        )
    else:
        checks.append(
            QualityCheck(
                check_id="coverage.extra",
                category="coverage",
                status=CheckStatus.PASS,
                message="没有多余单元",
                observed=0,
            )
        )
    if report.geometry_mismatches:
        checks.append(
            QualityCheck(
                check_id="coverage.geometry",
                category="coverage",
                status=CheckStatus.WARN,
                message=f"{len(report.geometry_mismatches)} 个单元几何与参考不一致",
                observed=[
                    {
                        "left": item.left_name,
                        "right": item.right_name,
                        "iou": item.iou,
                    }
                    for item in report.geometry_mismatches
                ],
            )
        )
    elif report.expected_source == "dataset":
        checks.append(
            QualityCheck(
                check_id="coverage.geometry",
                category="coverage",
                status=CheckStatus.PASS,
                message="匹配单元的几何 IoU 均达到阈值",
            )
        )
    return checks


def _comparison_checks(report: ComparisonReport) -> list[QualityCheck]:
    status = _VERDICT_STATUS[report.verdict]
    checks = [
        QualityCheck(
            check_id="comparison.units",
            category="comparison",
            status=status,
            message=(
                f"matched {report.matched_count}；left_only {report.left_only_count}；"
                f"right_only {report.right_only_count}；"
                f"geometry_mismatch {report.geometry_mismatch_count}"
            ),
            observed={
                "left_source": report.left_source,
                "right_source": report.right_source,
                "matched": report.matched_count,
                "left_only": report.left_only_count,
                "right_only": report.right_only_count,
                "geometry_mismatch": report.geometry_mismatch_count,
            },
        ),
        QualityCheck(
            check_id="comparison.crs",
            category="comparison",
            status=CheckStatus.PASS,
            message=(
                f"left {report.left_crs} -> right {report.right_crs}，"
                f"统一到 {report.comparison_crs}"
            ),
            observed={
                "left_crs": report.left_crs,
                "right_crs": report.right_crs,
                "comparison_crs": report.comparison_crs,
                "converted": report.crs_converted,
            },
            evidence="; ".join(report.warnings[:3]) or None,
        ),
    ]
    if report.boundary_iou is not None:
        checks.append(
            QualityCheck(
                check_id="comparison.boundary_iou",
                category="comparison",
                status=(
                    CheckStatus.PASS
                    if report.boundary_iou >= report.min_iou
                    else CheckStatus.WARN
                ),
                message=f"整体边界 IoU {report.boundary_iou:.6f}",
                threshold=f">= {report.min_iou}",
                observed=report.boundary_iou,
                evidence=(
                    f"symmetric_difference_m2={report.boundary_symmetric_difference_m2}; "
                    f"hausdorff_m={report.boundary_hausdorff_m}"
                ),
            )
        )
    return checks


def _replay_checks(report: ReplayReport) -> list[QualityCheck]:
    checks: list[QualityCheck] = []
    for item in report.checks:
        checks.append(
            QualityCheck(
                check_id=f"replay.{item.check_id}",
                category="replay",
                status=item.status,
                message=item.message,
                observed={"expected": item.expected, "actual": item.actual},
                evidence=item.evidence,
            )
        )
    checks.append(
        QualityCheck(
            check_id="replay.overall",
            category="replay",
            status=_VERDICT_STATUS[report.status],
            message=f"离线重放状态：{report.status.value}",
            observed={
                "dataset_fingerprint": report.dataset_fingerprint,
                "expected_fingerprint": report.expected_dataset_fingerprint,
                "differences": len(report.differences),
            },
            evidence="; ".join(report.differences[:5]) or None,
        )
    )
    return checks


def _dataset_dir(path: str | Path) -> Path:
    resolved = Path(path).expanduser()
    return resolved if resolved.is_dir() else resolved.parent


def _should_auto_replay(dataset_path: str | Path, directory: Path) -> bool:
    """仅当 lockfile 明确覆盖被验收的文件时才自动重放，避免误用同目录他人 lockfile。"""
    if not (directory / LOCKFILE_NAME).is_file():
        return False
    resolved = Path(dataset_path).expanduser()
    if resolved.is_dir():
        return True
    try:
        lock = load_lockfile(dataset_path)
    except GeoBoundaryError:
        return False
    return any(item.path == resolved.name for item in lock.files)


def _label(ref: object) -> str:
    name = getattr(ref, "name", None)
    unit_id = getattr(ref, "unit_id", None)
    return str(name or unit_id or getattr(ref, "index", "?"))


__all__ = ["assess_dataset"]
