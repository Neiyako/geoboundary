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


class QualityReport(GeoModel):
    schema_version: str = "1.0"
    dataset_path: str
    backend: str
    generated_at: datetime
    checks: list[QualityCheck]
    verdict: Verdict
    summary: dict[str, int] = Field(default_factory=dict)


def summarize_checks(checks: Sequence[QualityCheck]) -> dict[str, int]:
    summary = {status.value: 0 for status in CheckStatus}
    for check in checks:
        summary[check.status.value] += 1
    return summary


def derive_verdict(checks: Sequence[QualityCheck]) -> Verdict:
    statuses = {check.status for check in checks}
    if CheckStatus.FAIL in statuses:
        return Verdict.FAILED
    if CheckStatus.WARN in statuses:
        return Verdict.PASSED_WITH_WARNINGS
    if not checks or CheckStatus.SKIPPED in statuses or CheckStatus.NOT_RUN in statuses:
        return Verdict.INSUFFICIENT_EVIDENCE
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


__all__ = [
    "BoundaryRecord",
    "BoundarySource",
    "CheckStatus",
    "DatasetLayer",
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
    "NaturalRegionDefinition",
    "NaturalRegionRegistry",
    "QualityCheck",
    "QualityReport",
    "RegionCandidate",
    "ResolveResult",
    "ResolveStatus",
    "SourceRegistry",
    "Verdict",
    "derive_verdict",
    "summarize_checks",
    "utc_now",
]
