from __future__ import annotations

from collections.abc import Sequence
from datetime import UTC, datetime
from enum import StrEnum
from typing import Any

from pydantic import BaseModel, ConfigDict, Field


def utc_now() -> datetime:
    return datetime.now(UTC)


class CheckStatus(StrEnum):
    PASS = "pass"
    WARN = "warn"
    FAIL = "fail"
    SKIPPED = "skipped"
    NOT_RUN = "not_run"


class Verdict(StrEnum):
    PASSED = "passed"
    PASSED_WITH_WARNINGS = "passed_with_warnings"
    FAILED = "failed"
    INSUFFICIENT_EVIDENCE = "insufficient_evidence"


class ResolveStatus(StrEnum):
    RESOLVED = "resolved"
    AMBIGUOUS = "ambiguous"
    NOT_FOUND = "not_found"


class GeoModel(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)


class LicenseEvidence(GeoModel):
    """逐条边界许可证据；未知值保持 None，绝不默认“允许”。"""

    name: str | None = None
    url: str | None = None
    attribution: str | None = None
    commercial_use: bool | None = None
    redistribution_allowed: bool | None = None
    share_alike: bool | None = None
    must_indicate_changes: bool | None = None
    special_use: bool | None = None
    source_url: str | None = None
    verified_at: datetime | None = None
    evidence: list[str] = Field(default_factory=list)


class BoundarySource(GeoModel):
    id: str
    name: str
    provider: str
    coverage: str | None = None
    levels: list[str] = Field(default_factory=list)
    variants: list[str] = Field(default_factory=list)
    endpoint: str
    license: str | None = None
    attribution: str | None = None
    authority: str | None = None
    freshness: str | None = None
    status: str = "active"
    notes: str | None = None


class SourceRegistry(GeoModel):
    schema_version: str = "1.0"
    sources: list[BoundarySource]


class RegionCandidate(GeoModel):
    name: str
    level: str | None = None
    parent: str | None = None
    iso3: str | None = None
    iso2: str | None = None
    source: str
    id: str | None = None
    path: str | None = None
    bbox: tuple[float, float, float, float] | None = None
    definition_note: str | None = None
    fetchable: bool = True
    evidence: list[str] = Field(default_factory=list)


class ResolveResult(GeoModel):
    status: ResolveStatus
    query: str
    candidates: list[RegionCandidate] = Field(default_factory=list)
    sources_queried: list[str] = Field(default_factory=list)
    warnings: list[str] = Field(default_factory=list)
    message: str | None = None


class NaturalRegionDefinition(GeoModel):
    """自然区域的策展定义；只给出文字定义与来源，不携带多边形。"""

    id: str
    name: str
    aliases: list[str] = Field(default_factory=list)
    kind: str
    definition: str
    source: str
    source_url: str
    source_version: str
    authority: str | None = None
    notes: str | None = None


class NaturalRegionRegistry(GeoModel):
    schema_version: str = "1.0"
    regions: list[NaturalRegionDefinition]


class RepairRecord(GeoModel):
    """几何修复证据：原/修复后哈希、方法、面积与类型变化。"""

    feature_index: int
    method: str
    original_sha256: str
    repaired_sha256: str
    geometry_type_before: str | None = None
    geometry_type_after: str | None = None
    area_before_m2: float | None = None
    area_after_m2: float | None = None
    area_delta_m2: float | None = None
    area_delta_ratio: float | None = None
    changed: bool = True


class GeometryProfile(GeoModel):
    """几何处理策略与前后计数；用于证明反经线/多部件/空洞处理没有静默丢数据。"""

    strategy: str
    features: int = 0
    parts: int = 0
    holes: int = 0
    invalid_before: int = 0
    invalid_after: int = 0
    empty_before: int = 0
    empty_after: int = 0
    antimeridian_fixed: int = 0
    make_valid_applied: int = 0
    repair_count: int = 0
    repairs: list[RepairRecord] = Field(default_factory=list)
    notes: list[str] = Field(default_factory=list)


class FetchProvenance(GeoModel):
    retrieved_at: datetime
    release: str | None = None
    snapshot_id: str | None = None
    source_url: str
    download_url: str
    sha256: str
    tool_version: str
    parameters: dict[str, Any] = Field(default_factory=dict)


class BoundaryRecord(GeoModel):
    source_id: str
    iso3: str | None = None
    iso2: str | None = None
    adm_level: str
    boundary_id: str | None = None
    name: str
    parent: str | None = None
    year: str | None = None
    license: LicenseEvidence
    source_url: str | None = None
    download_url: str
    sha256: str | None = None
    bbox: tuple[float, float, float, float] | None = None
    feature_count: int
    adm_unit_count: int | None = None
    warnings: list[str] = Field(default_factory=list)


class QualityCheck(GeoModel):
    check_id: str
    category: str
    status: CheckStatus
    message: str
    threshold: str | None = None
    observed: Any = None
    evidence: str | None = None


class QualityIssue(GeoModel):
    """单条质量发现；保留 GeoQC 的 fingerprint、severity 与 repair_risk。"""

    code: str
    message: str
    category: str | None = None
    severity: str | None = None
    fingerprint: str | None = None
    repair_risk: str | None = None
    recommendation: str | None = None
    feature_index: int | None = None
    evidence: str | None = None


class QualityCategoryScore(GeoModel):
    category: str
    score: float
    issue_count: int


class UnitRef(GeoModel):
    name: str | None = None
    unit_id: str | None = None
    index: int
    bbox: tuple[float, float, float, float] | None = None


class UnitMatch(GeoModel):
    left_index: int
    right_index: int
    left_name: str | None = None
    right_name: str | None = None
    left_id: str | None = None
    right_id: str | None = None
    match_method: str
    iou: float
    symmetric_difference_m2: float | None = None
    hausdorff_m: float | None = None
    centroid_distance_m: float | None = None
    area_error_ratio: float | None = None
    status: str = "match"
    evidence: str | None = None


class ComparisonReport(GeoModel):
    schema_version: str = "1.0"
    generated_at: datetime
    left_path: str
    right_path: str
    left_name: str
    right_name: str
    left_source: str | None = None
    right_source: str | None = None
    left_crs: str | None = None
    right_crs: str | None = None
    comparison_crs: str
    crs_converted: bool = False
    left_feature_count: int
    right_feature_count: int
    matched_count: int
    left_only_count: int
    right_only_count: int
    geometry_mismatch_count: int
    boundary_iou: float | None = None
    boundary_symmetric_difference_m2: float | None = None
    boundary_hausdorff_m: float | None = None
    boundary_area_error_ratio: float | None = None
    min_iou: float = 0.9
    containment_threshold: float = 0.8
    matches: list[UnitMatch] = Field(default_factory=list)
    left_only: list[UnitRef] = Field(default_factory=list)
    right_only: list[UnitRef] = Field(default_factory=list)
    verdict: Verdict
    warnings: list[str] = Field(default_factory=list)


class CoverageReport(GeoModel):
    schema_version: str = "1.0"
    generated_at: datetime
    actual_path: str
    expected_path: str | None = None
    expected_source: str
    actual_count: int
    expected_count: int | None = None
    matched_count: int = 0
    missing: list[UnitRef] = Field(default_factory=list)
    extra: list[UnitRef] = Field(default_factory=list)
    geometry_mismatches: list[UnitMatch] = Field(default_factory=list)
    verdict: Verdict
    warnings: list[str] = Field(default_factory=list)
    evidence: list[str] = Field(default_factory=list)


class ReplayCheck(GeoModel):
    check_id: str
    status: CheckStatus
    message: str
    expected: str | None = None
    actual: str | None = None
    evidence: str | None = None


class ReplayReport(GeoModel):
    schema_version: str = "1.0"
    generated_at: datetime
    dataset_path: str
    lockfile_path: str | None = None
    manifest_path: str | None = None
    status: Verdict
    manifest_sha256: str | None = None
    expected_manifest_sha256: str | None = None
    dataset_fingerprint: str | None = None
    expected_dataset_fingerprint: str | None = None
    checks: list[ReplayCheck] = Field(default_factory=list)
    differences: list[str] = Field(default_factory=list)
    warnings: list[str] = Field(default_factory=list)


class LockedFile(GeoModel):
    path: str
    sha256: str
    size_bytes: int


class LockedSource(GeoModel):
    source_id: str
    release: str | None = None
    snapshot_id: str | None = None
    source_url: str | None = None
    download_url: str | None = None
    sha256: str | None = None
    license_name: str | None = None
    license_url: str | None = None
    parameters: dict[str, Any] = Field(default_factory=dict)


class DatasetLock(GeoModel):
    schema_version: str = "1.0"
    dataset_id: str
    created_at: datetime
    manifest_path: str = "manifest.json"
    manifest_sha256: str
    dataset_fingerprint: str
    files: list[LockedFile] = Field(default_factory=list)
    sources: list[LockedSource] = Field(default_factory=list)
    tool_versions: dict[str, str] = Field(default_factory=dict)
    parameters: dict[str, Any] = Field(default_factory=dict)


class QualityReport(GeoModel):
    schema_version: str = "1.0"
    dataset_path: str
    backend: str
    generated_at: datetime
    checks: list[QualityCheck]
    verdict: Verdict
    summary: dict[str, int] = Field(default_factory=dict)
    dataset_fingerprint: str | None = None
    geoqc_schema_version: str | None = None
    quality_score: float | None = None
    category_scores: list[QualityCategoryScore] = Field(default_factory=list)
    issues: list[QualityIssue] = Field(default_factory=list)
    repairs: list[RepairRecord] = Field(default_factory=list)
    coverage: CoverageReport | None = None
    comparison: ComparisonReport | None = None
    replay: ReplayReport | None = None


def summarize_checks(checks: Sequence[QualityCheck]) -> dict[str, int]:
    summary = {status.value: 0 for status in CheckStatus}
    for check in checks:
        summary[check.status.value] += 1
    return summary


def derive_verdict(checks: Sequence[QualityCheck]) -> Verdict:
    statuses = {check.status for check in checks}
    if CheckStatus.FAIL in statuses:
        return Verdict.FAILED
    # skipped/not_run 是证据缺口，优先级高于 warning：缺证据不能折算成通过。
    if not checks or CheckStatus.SKIPPED in statuses or CheckStatus.NOT_RUN in statuses:
        return Verdict.INSUFFICIENT_EVIDENCE
    if CheckStatus.WARN in statuses:
        return Verdict.PASSED_WITH_WARNINGS
    return Verdict.PASSED


class DatasetLayer(GeoModel):
    name: str
    path: str
    format: str
    feature_count: int
    crs: str | None = None
    bbox: tuple[float, float, float, float] | None = None


class DatasetManifest(GeoModel):
    dataset_id: str
    created_at: datetime
    layers: list[DatasetLayer]
    sources: list[BoundaryRecord]
    licenses: list[LicenseEvidence]
    checksums: dict[str, str] = Field(default_factory=dict)
    processing: dict[str, Any] = Field(default_factory=dict)
    provenance: FetchProvenance | None = None
    quality: QualityReport | None = None
    tool_versions: dict[str, str] = Field(default_factory=dict)


class FetchResult(GeoModel):
    dataset_path: str
    manifest_path: str
    dataset_id: str
    boundary: BoundaryRecord
    provenance: FetchProvenance
    warnings: list[str] = Field(default_factory=list)
    crs: str = "EPSG:4326"


class LicenseObligations(GeoModel):
    """复合输出的许可义务并集；未知值保持 None，不推断允许。"""

    attribution: list[str] = Field(default_factory=list)
    share_alike: bool = False
    must_indicate_changes: bool = False
    commercial_use: bool | None = None
    redistribution_allowed: bool | None = None


class LicenseSummary(GeoModel):
    licenses: list[LicenseEvidence]
    obligations: LicenseObligations
    unknown: list[str] = Field(default_factory=list)
    blocked: bool = False
    block_reasons: list[str] = Field(default_factory=list)
    warnings: list[str] = Field(default_factory=list)


class ExportLayer(GeoModel):
    name: str
    source_dataset: str
    feature_count: int
    crs: str | None = None


class ExportResult(GeoModel):
    output_path: str
    format: str
    layers: list[ExportLayer]
    feature_count: int
    crs: str | None = None
    license_summary: LicenseSummary
    license_summary_path: str
    warnings: list[str] = Field(default_factory=list)
    verified: bool = False


class SimplifyStats(GeoModel):
    """简化前后的几何统计；面积在报告声明的米制 CRS 下计算。"""

    vertices: int = 0
    polygons: int = 0
    holes: int = 0
    area_m2: float = 0.0
    mean_segment_m: float | None = None


class SimplifyDeviation(GeoModel):
    """简化前后偏差；距离/面积单位均为米。"""

    hausdorff_m_max: float | None = None
    hausdorff_m_mean: float | None = None
    symmetric_difference_m2: float | None = None
    symmetric_difference_ratio: float | None = None
    iou: float | None = None
    area_delta_m2: float | None = None
    area_delta_ratio: float | None = None
    measured_features: int = 0
    failed_features: int = 0


class SimplifyCoverage(GeoModel):
    """简化前后的拓扑覆盖指标；无法测量（含无效几何）时字段为 None。"""

    overlap_area_m2_before: float | None = None
    overlap_area_m2_after: float | None = None
    gap_area_m2_before: float | None = None
    gap_area_m2_after: float | None = None
    overlap_pairs_before: int | None = None
    overlap_pairs_after: int | None = None


class SimplifyReport(GeoModel):
    """精度感知简化的完整证据；输入/输出 SHA-256 与 CRS 选择理由不可省略。"""

    schema_version: str = "1.0"
    generated_at: datetime
    input_path: str
    input_sha256: str
    input_crs: str | None
    feature_count: int
    level: str
    tolerance_m: float | None
    target_scale_denominator: int | None
    metric_crs: str
    metric_crs_method: str
    metric_crs_reason: str
    method: str
    coverage_valid: bool
    repaired_features: int = 0
    rejected_features: int = 0
    before: SimplifyStats
    after: SimplifyStats
    deviation: SimplifyDeviation
    topology: SimplifyCoverage | None = None
    output_path: str
    output_sha256: str
    output_crs: str
    warnings: list[str] = Field(default_factory=list)
    notes: list[str] = Field(default_factory=list)
    tool_versions: dict[str, str] = Field(default_factory=dict)


__all__ = [
    "BoundaryRecord",
    "BoundarySource",
    "CheckStatus",
    "ComparisonReport",
    "CoverageReport",
    "DatasetLayer",
    "DatasetLock",
    "DatasetManifest",
    "ExportLayer",
    "ExportResult",
    "FetchProvenance",
    "FetchResult",
    "GeoModel",
    "GeometryProfile",
    "LicenseEvidence",
    "LicenseObligations",
    "LicenseSummary",
    "LockedFile",
    "LockedSource",
    "NaturalRegionDefinition",
    "NaturalRegionRegistry",
    "QualityCategoryScore",
    "QualityCheck",
    "QualityIssue",
    "QualityReport",
    "RegionCandidate",
    "ReplayCheck",
    "ReplayReport",
    "RepairRecord",
    "ResolveResult",
    "ResolveStatus",
    "SourceRegistry",
    "SimplifyCoverage",
    "SimplifyDeviation",
    "SimplifyReport",
    "SimplifyStats",
    "UnitMatch",
    "UnitRef",
    "Verdict",
    "derive_verdict",
    "summarize_checks",
    "utc_now",
]
