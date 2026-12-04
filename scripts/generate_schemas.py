"""生成公开结果模型的 JSON Schema。"""

from __future__ import annotations

import json
from pathlib import Path

from geoboundary.models import (
    BoundaryRecord,
    BoundarySource,
    DatasetManifest,
    FetchProvenance,
    FetchResult,
    LicenseEvidence,
    QualityReport,
    RegionCandidate,
    ResolveResult,
)

SCHEMAS = {
    "boundary_source": BoundarySource,
    "region_candidate": RegionCandidate,
    "resolve_result": ResolveResult,
    "license_evidence": LicenseEvidence,
    "fetch_provenance": FetchProvenance,
    "boundary_record": BoundaryRecord,
    "quality_report": QualityReport,
    "dataset_manifest": DatasetManifest,
    "fetch_result": FetchResult,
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
