"""生成公开结果模型的 JSON Schema。"""

from __future__ import annotations

import json
from pathlib import Path

from geoboundary.models import (
    BoundaryRecord,
    BoundarySource,
    ComparisonReport,
    CoverageReport,
    DatasetLock,
    DatasetManifest,
    ExportResult,
    FetchProvenance,
    FetchResult,
    GeometryProfile,
    LicenseEvidence,
    LicenseSummary,
    LockedFile,
    LockedSource,
    NaturalRegionRegistry,
    QualityCategoryScore,
    QualityIssue,
    QualityReport,
    RegionCandidate,
    RepairRecord,
    ReplayCheck,
    ReplayReport,
    ResolveResult,
    SimplifyCoverage,
    SimplifyDeviation,
    SimplifyReport,
    SimplifyStats,
    SourceRegistry,
    UnitMatch,
    UnitRef,
)

SCHEMAS = {
    "boundary_source": BoundarySource,
    "source_registry": SourceRegistry,
    "region_candidate": RegionCandidate,
    "resolve_result": ResolveResult,
    "natural_region_registry": NaturalRegionRegistry,
    "geometry_profile": GeometryProfile,
    "repair_record": RepairRecord,
    "license_evidence": LicenseEvidence,
    "license_summary": LicenseSummary,
    "fetch_provenance": FetchProvenance,
    "boundary_record": BoundaryRecord,
    "quality_issue": QualityIssue,
    "quality_category_score": QualityCategoryScore,
    "quality_report": QualityReport,
    "unit_ref": UnitRef,
    "unit_match": UnitMatch,
    "comparison_report": ComparisonReport,
    "coverage_report": CoverageReport,
    "replay_check": ReplayCheck,
    "replay_report": ReplayReport,
    "locked_file": LockedFile,
    "locked_source": LockedSource,
    "dataset_lock": DatasetLock,
    "dataset_manifest": DatasetManifest,
    "fetch_result": FetchResult,
    "export_result": ExportResult,
    "simplify_stats": SimplifyStats,
    "simplify_deviation": SimplifyDeviation,
    "simplify_coverage": SimplifyCoverage,
    "simplify_report": SimplifyReport,
}


def main() -> None:
    output = Path(__file__).resolve().parents[1] / "schemas"
    output.mkdir(parents=True, exist_ok=True)
    for name, model in SCHEMAS.items():
        payload = json.dumps(model.model_json_schema(), ensure_ascii=False, indent=2)
        (output / f"{name}.schema.json").write_text(payload + "\n", encoding="utf-8")
    print(f"wrote {len(SCHEMAS)} schemas to {output}")


if __name__ == "__main__":
    main()
