"""wkls（Overture Maps Divisions）可选 adapter。

wkls 仅在安装 ``overture`` extra 时可用；模块顶层不导入 wkls，
保证未安装时其他来源仍可工作。解析只读本地元数据，取几何时才访问 Overture。
"""

from __future__ import annotations

import contextlib
import hashlib
import json
import os
import platform
import re
from importlib.metadata import PackageNotFoundError, version
from pathlib import Path
from typing import Any

from shapely.geometry import shape

from .. import __version__
from ..cache import default_home
from ..countries import iso2_for_iso3, iso3_for_iso2
from ..errors import NotFoundError, OptionalDependencyError, ValidationInputError
from ..geometry import normalize_geometry
from ..lockfile import write_lockfile
from ..models import (
    BoundaryRecord,
    DatasetLayer,
    DatasetManifest,
    FetchProvenance,
    FetchResult,
    LicenseEvidence,
    RegionCandidate,
    utc_now,
)

SOURCE_ID = "wkls"
OVERTURE_URL = "https://overturemaps.org/"
OVERTURE_LICENSE_URL = "https://overturemaps.org/license/"
ODBL_URL = "https://opendatacommons.org/licenses/odbl/1-0/"
ATTRIBUTION = (
    "© OpenStreetMap contributors (ODbL 1.0); Overture Maps Foundation; "
    "geoBoundaries, Esri Community Maps contributors, LINZ (CC BY 4.0)"
)
UUID_PATTERN = re.compile(
    r"[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-"
    r"[0-9a-fA-F]{4}-[0-9a-fA-F]{12}"
)


class WklsSource:
    def __init__(
        self,
        *,
        wkls_module: Any | None = None,
        dataset_root: Path | None = None,
    ) -> None:
        self._module = wkls_module
        self.dataset_root = (
            Path(dataset_root) if dataset_root else default_home() / "datasets"
        )

    @property
    def module(self) -> Any:
        if self._module is None:
            self._module = _import_wkls()
        return self._module

    def resolve(self, query: str) -> list[RegionCandidate]:
        module = self.module
        name, qualifiers = _split_query(query)
        if not name:
            return []
        if qualifiers:
            rows = _safe_rows(module, name)
            filters = _qualifier_filters(module, qualifiers)
            rows = [row for row in rows if _row_matches(row, filters)]
        elif _is_code(name):
            rows = _code_rows(module, name)
        else:
            rows = _safe_rows(module, name)
        return [_candidate(row) for row in rows if isinstance(row, dict)]

    def fetch(
        self,
        region_ref: str,
        *,
        output_dir: Path | None = None,
        normalize: bool = True,
    ) -> FetchResult:
        row_id = parse_wkls_id(region_ref)
        module = self.module
        try:
            row_result = module.by_id(row_id)
            rows = row_result.to_dicts()
            geojson_payload = row_result.geojson()
        except Exception as exc:
            raise NotFoundError(
                f"wkls 无法按 id 获取几何：{row_id}：{exc}",
                suggestions=["先调用 resolve_region 确认候选 id", "检查 Overture release"],
            ) from exc
        row = rows[0] if rows and isinstance(rows[0], dict) else {}
        geometry_json = _extract_geometry(geojson_payload)
        warnings: list[str] = []
        if normalize:
            geometry_json, profile, geometry_notes = normalize_geometry(geometry_json)
            warnings.extend(geometry_notes)
        else:
            profile = None

        geometry = shape(geometry_json)
        bbox = geometry.bounds if not geometry.is_empty else None
        payload = {
            "type": "FeatureCollection",
            "features": [
                {"type": "Feature", "properties": row, "geometry": geometry_json}
            ],
        }
        encoded = json.dumps(payload, ensure_ascii=False, sort_keys=True).encode("utf-8")
        sha256 = hashlib.sha256(encoded).hexdigest()

        dataset_id = f"wkls-{row_id[:12]}-{sha256[:12]}"
        root = Path(output_dir).expanduser() if output_dir else self.dataset_root
        dataset_dir = root / dataset_id
        dataset_dir.mkdir(parents=True, exist_ok=True)
        boundary_path = dataset_dir / "boundary.geojson"
        boundary_path.write_bytes(encoded)
        manifest_path = dataset_dir / "manifest.json"

        overture_version = _overture_version(module)
        iso2 = _text(row.get("country"))
        license_evidence = _license_evidence()
        record = BoundaryRecord(
            source_id=SOURCE_ID,
            iso3=iso3_for_iso2(iso2),
            iso2=iso2,
            adm_level=_text(row.get("subtype")) or "unknown",
            boundary_id=row_id,
            name=_text(row.get("name_en")) or _text(row.get("name_primary")) or row_id,
            parent=_text(row.get("region")) or iso2,
            license=license_evidence,
            source_url=OVERTURE_URL,
            download_url=OVERTURE_URL,
            sha256=sha256,
            bbox=bbox,
            feature_count=1,
            adm_unit_count=None,
            warnings=warnings,
        )
        provenance = FetchProvenance(
            retrieved_at=utc_now(),
            release=overture_version,
            snapshot_id=None,
            source_url=OVERTURE_URL,
            download_url="s3://overturemaps-us-west-2/release/theme=divisions/",
            sha256=sha256,
            tool_version=__version__,
            parameters={
                "wkls_id": row_id,
                "hash_scope": "normalized_local_geojson",
                "overture_version": overture_version,
            },
        )
        manifest = DatasetManifest(
            dataset_id=dataset_id,
            created_at=utc_now(),
            layers=[
                DatasetLayer(
                    name="boundary",
                    path=boundary_path.name,
                    format="geojson",
                    feature_count=1,
                    crs="EPSG:4326",
                    bbox=bbox,
                )
            ],
            sources=[record],
            licenses=[license_evidence],
            checksums={boundary_path.name: sha256},
            processing={
                "wkls_id": row_id,
                "overture_version": overture_version,
                "geometry": profile.model_dump(mode="json") if profile else None,
            },
            provenance=provenance,
            tool_versions={
                "geoboundary": __version__,
                "wkls": _package_version("wkls"),
                "python": platform.python_version(),
            },
        )
        manifest_path.write_text(manifest.model_dump_json(indent=2), encoding="utf-8")
        write_lockfile(dataset_dir, manifest)
        return FetchResult(
            dataset_path=str(boundary_path),
            manifest_path=str(manifest_path),
            dataset_id=dataset_id,
            boundary=record,
            provenance=provenance,
            warnings=warnings,
        )


def parse_wkls_id(region_ref: str) -> str:
    match = UUID_PATTERN.search(region_ref)
    if match is None:
        raise ValidationInputError(
            f"wkls 区域引用需要 Overture id：{region_ref!r}",
            suggestions=["使用 resolve_region 返回候选的 path，例如 wkls.by_id('<uuid>')"],
        )
    return match.group(0).lower()


def _import_wkls() -> Any:
    try:
        import wkls
    except ImportError as exc:
        raise OptionalDependencyError(
            "wkls 未安装，无法查询 Overture 行政边界",
            recoverable=True,
            suggestions=["uv sync --extra overture", "改用 geoboundaries/naturalearth"],
        ) from exc
    return wkls


def _split_query(query: str) -> tuple[str, list[str]]:
    parts = [part.strip() for part in query.split(",") if part.strip()]
    if not parts:
        return "", []
    return parts[0], parts[1:]


def _qualifier_filters(module: Any, qualifiers: list[str]) -> dict[str, set[str]]:
    filters: dict[str, set[str]] = {"country": set(), "region": set(), "name": set()}
    for qualifier in qualifiers:
        folded = qualifier.casefold()
        upper = qualifier.upper()
        if len(qualifier) == 2 and qualifier.isalpha():
            filters["country"].add(upper)
            filters["region"].add(upper)
        elif len(qualifier) == 3 and qualifier.isalpha():
            iso2 = iso2_for_iso3(upper)
            if iso2:
                filters["country"].add(iso2)
        for row in _safe_rows(module, qualifier):
            if not isinstance(row, dict):
                continue
            if not any(
                str(row.get(field) or "").casefold() == folded
                for field in ("name_en", "name_primary")
            ):
                continue
            subtype = row.get("subtype")
            if subtype == "region":
                region = str(row.get("region") or "").upper()
                if region:
                    filters["region"].add(region)
            elif subtype in {"country", "dependency"}:
                country = str(row.get("country") or "").upper()
                if country:
                    filters["country"].add(country)
            filters["name"].add(folded)
    return filters


def _safe_rows(module: Any, query: str) -> list[dict[str, Any]]:
    try:
        return list(module.search(query).to_dicts())
    except (ValueError, AttributeError):
        return []


def _is_code(value: str) -> bool:
    return len(value) in {2, 3} and value.isalpha()


def _code_rows(module: Any, code: str) -> list[dict[str, Any]]:
    """按 ISO2/ISO3 代码精确查找国家与一级地区，避免 search 的子串爆炸。"""
    upper = code.upper()
    iso2 = upper if len(upper) == 2 else iso2_for_iso3(upper)
    if not iso2:
        return []
    rows: list[dict[str, Any]] = []
    with contextlib.suppress(ValueError, AttributeError):
        rows.extend(
            row
            for row in module.countries().to_dicts()
            if str(row.get("country") or "").upper() == iso2
        )
    with contextlib.suppress(ValueError, AttributeError):
        rows.extend(
            row
            for row in module.regions().to_dicts()
            if _region_matches_code(row, iso2)
        )
    if not rows:
        rows = [
            row
            for row in _safe_rows(module, code)
            if _row_code_matches(row, iso2)
        ]
    return _dedupe_rows(rows)


def _region_matches_code(row: dict[str, Any], iso2: str) -> bool:
    if row.get("subtype") != "region":
        return False
    region = str(row.get("region") or "").upper()
    return region == iso2 or region.endswith(f"-{iso2}")


def _row_code_matches(row: dict[str, Any], iso2: str) -> bool:
    subtype = row.get("subtype")
    if subtype in {"country", "dependency"}:
        return str(row.get("country") or "").upper() == iso2
    return _region_matches_code(row, iso2)


def _dedupe_rows(rows: list[dict[str, Any]]) -> list[dict[str, Any]]:
    seen: set[str] = set()
    unique: list[dict[str, Any]] = []
    for row in rows:
        row_id = str(row.get("id") or "")
        if row_id in seen:
            continue
        seen.add(row_id)
        unique.append(row)
    return unique


def _row_matches(row: dict[str, Any], filters: dict[str, set[str]]) -> bool:
    if not any(filters.values()):
        return True
    country = str(row.get("country") or "").upper()
    region = str(row.get("region") or "").upper()
    if country in filters["country"]:
        return True
    if region in filters["region"]:
        return True
    if any(region.endswith(f"-{code}") for code in filters["region"]):
        return True
    names = [
        str(row.get(field) or "").casefold()
        for field in ("name_en", "name_primary")
    ]
    return any(name and name in filters["name"] for name in names)


def _candidate(row: dict[str, Any]) -> RegionCandidate:
    row_id = _text(row.get("id")) or "unknown"
    iso2 = _text(row.get("country"))
    subtype = _text(row.get("subtype"))
    region = _text(row.get("region"))
    name = _text(row.get("name_en")) or _text(row.get("name_primary")) or row_id
    note = (
        f"Overture Divisions（wkls 本地元数据）：subtype={subtype}；"
        f"country={iso2}；region={region}；几何按 id 获取，不返回 bbox 猜测"
    )
    return RegionCandidate(
        name=name,
        level=subtype,
        parent=region or iso2,
        iso3=iso3_for_iso2(iso2),
        iso2=iso2,
        source=SOURCE_ID,
        id=row_id,
        path=f"wkls.by_id('{row_id}')",
        bbox=None,
        definition_note=note,
        fetchable=True,
        evidence=[
            f"wkls row: id={row_id}, parent_id={row.get('parent_id')}",
            f"overture release: {os.environ.get('WKLS_OVERTURE_VERSION', 'auto')}",
        ],
    )


def _extract_geometry(payload: Any) -> dict[str, Any]:
    if isinstance(payload, str):
        payload = json.loads(payload)
    if not isinstance(payload, dict):
        raise ValidationInputError("wkls 返回的 GeoJSON 不是对象")
    if payload.get("type") == "Feature":
        geometry = payload.get("geometry")
    elif payload.get("type") == "FeatureCollection":
        features = payload.get("features")
        if not isinstance(features, list) or len(features) != 1:
            raise ValidationInputError(
                f"wkls 返回 {len(features) if isinstance(features, list) else 0} 个要素；"
                "按 id 获取应恰好 1 个"
            )
        geometry = features[0].get("geometry")
    else:
        geometry = payload
    if not isinstance(geometry, dict):
        raise ValidationInputError("wkls 返回的几何为空或格式不支持")
    return geometry


def _license_evidence() -> LicenseEvidence:
    return LicenseEvidence(
        name="Overture Maps Divisions (ODbL 1.0 + CC BY 4.0)",
        url=OVERTURE_LICENSE_URL,
        attribution=ATTRIBUTION,
        commercial_use=True,
        redistribution_allowed=True,
        share_alike=True,
        must_indicate_changes=True,
        special_use=True,
        source_url=OVERTURE_URL,
        verified_at=utc_now(),
        evidence=[
            f"license: {OVERTURE_LICENSE_URL}",
            f"ODbL: {ODBL_URL}",
            "Overture Divisions 由 OSM (ODbL) 与 geoBoundaries/Esri/LINZ "
            "(CC BY 4.0) 等来源合成；义务取并集",
        ],
    )


def _overture_version(module: Any) -> str | None:
    try:
        value = module.overture_version()
    except Exception:
        value = None
    if isinstance(value, str) and value:
        return value
    return os.environ.get("WKLS_OVERTURE_VERSION") or None


def _package_version(name: str) -> str:
    try:
        return version(name)
    except PackageNotFoundError:
        return "not-installed"


def _text(value: Any) -> str | None:
    if value is None:
        return None
    text = str(value).strip()
    return text or None


__all__ = ["ATTRIBUTION", "SOURCE_ID", "WklsSource", "parse_wkls_id"]
