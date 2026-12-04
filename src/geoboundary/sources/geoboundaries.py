"""geoBoundaries 数据源适配：catalog、metadata、下载、哈希与逐条许可。"""

from __future__ import annotations

import hashlib
import json
import math
import platform
import shutil
from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import httpx
from shapely.geometry import shape

from .. import __version__
from ..cache import Cache, default_home
from ..errors import (
    FeatureCountMismatchError,
    NotFoundError,
    SourceError,
    ValidationInputError,
)
from ..models import (
    BoundaryRecord,
    DatasetLayer,
    DatasetManifest,
    FetchProvenance,
    FetchResult,
    LicenseEvidence,
    utc_now,
)

CATALOG_URL = "https://www.geoboundaries.org/api/catalog/current/boundaries"
METADATA_URL = "https://www.geoboundaries.org/api/current/gbOpen/{iso3}/{adm}/"
SOURCE_ID = "geoboundaries"
VARIANT_FIELDS = {
    "simplified": "simplifiedGeometryGeoJSON",
    "full": "gjDownloadURL",
}
ATTRIBUTION = "geoBoundaries (https://www.geoboundaries.org/)"


@dataclass(frozen=True)
class CatalogEntry:
    key: str
    iso3: str
    adm: str
    metadata: Mapping[str, Any]


@dataclass(frozen=True)
class Catalog:
    version: str | None
    snapshot_id: str | None
    entries: tuple[CatalogEntry, ...]

    def find(self, iso3: str, adm: str) -> CatalogEntry | None:
        for entry in self.entries:
            if entry.iso3 == iso3 and entry.adm == adm:
                return entry
        return None

    def levels_for(self, iso3: str) -> list[str]:
        return sorted({entry.adm for entry in self.entries if entry.iso3 == iso3})

    def entries_for(self, iso3: str) -> list[CatalogEntry]:
        return [entry for entry in self.entries if entry.iso3 == iso3]

    def country_names(self) -> dict[str, str]:
        names: dict[str, str] = {}
        for iso3 in sorted({entry.iso3 for entry in self.entries}):
            candidates = self.entries_for(iso3)
            adm0 = next((entry for entry in candidates if entry.adm == "ADM0"), None)
            preferred = (adm0 or candidates[0]).metadata.get("boundaryName")
            if isinstance(preferred, str) and preferred.strip():
                names[iso3] = preferred.strip()
            else:
                names[iso3] = iso3
        return names


def parse_catalog(payload: Any) -> Catalog:
    if not isinstance(payload, dict) or not isinstance(payload.get("entries"), list):
        raise SourceError(
            "geoBoundaries catalog 格式不符合预期：缺少 entries 列表",
            code="catalog_schema_error",
        )
    entries: list[CatalogEntry] = []
    for raw in payload["entries"]:
        if not isinstance(raw, dict):
            continue
        metadata = raw.get("metadata")
        if not isinstance(metadata, dict):
            continue
        iso3 = str(raw.get("iso") or metadata.get("boundaryISO") or "").upper()
        adm = str(raw.get("adm") or metadata.get("boundaryType") or "").upper()
        if not iso3 or not adm:
            continue
        key = str(raw.get("key") or f"{iso3}_{adm}")
        entries.append(CatalogEntry(key=key, iso3=iso3, adm=adm, metadata=metadata))
    if not entries:
        raise SourceError("geoBoundaries catalog 没有可解析条目", code="catalog_empty")
    version = payload.get("version")
    snapshot_id = payload.get("snapshotId")
    return Catalog(
        version=str(version) if version else None,
        snapshot_id=str(snapshot_id) if snapshot_id else None,
        entries=tuple(entries),
    )


def normalize_iso3(value: str) -> str:
    iso3 = value.strip().upper()
    if len(iso3) != 3 or not iso3.isalpha():
        raise ValidationInputError(
            f"ISO3 国家代码应为 3 个字母，收到 {value!r}",
            suggestions=["例如 SEN、CHN、FRA"],
        )
    return iso3


def normalize_adm(value: str) -> str:
    adm = value.strip().upper()
    if not adm.startswith("ADM") or adm[3:] not in {"0", "1", "2", "3", "4", "5"}:
        raise ValidationInputError(
            f"ADM 级别格式应为 ADM0–ADM5，收到 {value!r}",
            suggestions=["例如 ADM1"],
        )
    return adm


def license_from_metadata(
    metadata: Mapping[str, Any],
    *,
    metadata_url: str,
) -> LicenseEvidence:
    name = _text(metadata.get("boundaryLicense"))
    source_url = _text(metadata.get("licenseSource"))
    detail = _text(metadata.get("licenseDetail"))
    boundary_source = _text(metadata.get("boundarySource"))
    attribution = ATTRIBUTION
    if boundary_source:
        attribution = f"{ATTRIBUTION}; source: {boundary_source}"
    evidence = [f"metadata: {metadata_url}"]
    if detail:
        evidence.append(f"licenseDetail: {detail}")
    if source_url:
        evidence.append(f"licenseSource: {source_url}")
    return LicenseEvidence(
        name=name,
        url=source_url,
        attribution=attribution,
        source_url=source_url,
        verified_at=utc_now(),
        evidence=evidence,
        **_license_flags(name),
    )


def _license_flags(name: str | None) -> dict[str, bool | None]:
    if name is None:
        return {
            "commercial_use": None,
            "redistribution_allowed": None,
            "share_alike": None,
            "must_indicate_changes": None,
            "special_use": None,
        }
    normalized = name.casefold()
    if "open database license" in normalized or "odbl" in normalized:
        return {
            "commercial_use": True,
            "redistribution_allowed": True,
            "share_alike": True,
            "must_indicate_changes": True,
            "special_use": True,
        }
    if normalized.startswith("public domain") or "cc0" in normalized:
        return {
            "commercial_use": True,
            "redistribution_allowed": True,
            "share_alike": False,
            "must_indicate_changes": False,
            "special_use": False,
        }
    if "attribution-sharealike" in normalized or "by-sa" in normalized:
        return {
            "commercial_use": True,
            "redistribution_allowed": True,
            "share_alike": True,
            "must_indicate_changes": True,
            "special_use": False,
        }
    if "creative commons attribution" in normalized or "cc by" in normalized:
        return {
            "commercial_use": True,
            "redistribution_allowed": True,
            "share_alike": False,
            "must_indicate_changes": True,
            "special_use": False,
        }
    # 非标准许可：不做推断，保持 None，等待人工复核。
    return {
        "commercial_use": None,
        "redistribution_allowed": None,
        "share_alike": None,
        "must_indicate_changes": None,
        "special_use": None,
    }


def _text(value: Any) -> str | None:
    if value is None:
        return None
    text = str(value).strip()
    return text or None


def _features_bbox(features: list[Any]) -> tuple[float, float, float, float] | None:
    minx = miny = math.inf
    maxx = maxy = -math.inf
    found = False
    for feature in features:
        if not isinstance(feature, dict):
            continue
        geometry = feature.get("geometry")
        if not isinstance(geometry, dict):
            continue
        try:
            bounds = shape(geometry).bounds
        except Exception:
            continue
        if len(bounds) != 4 or not all(math.isfinite(value) for value in bounds):
            continue
        minx = min(minx, bounds[0])
        miny = min(miny, bounds[1])
        maxx = max(maxx, bounds[2])
        maxy = max(maxy, bounds[3])
        found = True
    if not found:
        return None
    return (minx, miny, maxx, maxy)


class GeoBoundariesSource:
    def __init__(
        self,
        *,
        client: httpx.Client | None = None,
        cache: Cache | None = None,
        dataset_root: Path | None = None,
    ) -> None:
        self._owns_client = client is None
        self.client = client or httpx.Client(
            headers={"User-Agent": f"geoboundary/{__version__}"},
            timeout=60.0,
            follow_redirects=True,
        )
        self.cache = cache or Cache()
        self.dataset_root = Path(dataset_root) if dataset_root else default_home() / "datasets"

    def close(self) -> None:
        if self._owns_client:
            self.client.close()

    def __enter__(self) -> "GeoBoundariesSource":
        return self

    def __exit__(self, *_: object) -> None:
        self.close()

    def catalog(self, *, refresh: bool = False) -> Catalog:
        entry = self.cache.get(CATALOG_URL, client=self.client, refresh=refresh)
        payload = json.loads(entry.path.read_text(encoding="utf-8"))
        return parse_catalog(payload)

    def metadata(self, iso3: str, adm: str) -> tuple[dict[str, Any], str]:
        iso3 = normalize_iso3(iso3)
        adm = normalize_adm(adm)
        url = METADATA_URL.format(iso3=iso3, adm=adm)
        try:
            response = self.client.get(url, timeout=30.0, follow_redirects=True)
        except httpx.HTTPError as exc:
            raise SourceError(
                f"获取边界 metadata 失败：{exc}",
                code="network_error",
                recoverable=True,
                suggestions=["检查网络后重试"],
            ) from exc
        if response.status_code == 404:
            raise NotFoundError(
                f"geoBoundaries metadata 不存在：{iso3} {adm}",
                recoverable=False,
                suggestions=["确认 ISO3 与 ADM 级别", "先调用 resolve_region"],
            )
        if response.status_code >= 400:
            raise SourceError(
                f"获取边界 metadata 失败，HTTP {response.status_code}：{url}",
                code="http_error",
                recoverable=True,
                suggestions=["稍后重试"],
            )
        try:
            payload = response.json()
        except ValueError as exc:
            raise SourceError(
                "边界 metadata 不是合法 JSON",
                code="metadata_invalid_json",
                recoverable=False,
            ) from exc
        if not isinstance(payload, dict):
            raise SourceError("边界 metadata 不是 JSON 对象", code="metadata_schema_error")
        return payload, url

    def fetch(
        self,
        iso3: str,
        adm: str,
        *,
        variant: str = "simplified",
        output_dir: Path | None = None,
        refresh_catalog: bool = False,
        max_bytes: int = 200 * 1024 * 1024,
    ) -> FetchResult:
        iso3 = normalize_iso3(iso3)
        adm = normalize_adm(adm)
        if variant not in VARIANT_FIELDS:
            raise ValidationInputError(
                f"不支持的边界变体 {variant!r}",
                suggestions=[f"可选：{', '.join(sorted(VARIANT_FIELDS))}"],
            )

        catalog = self.catalog(refresh=refresh_catalog)
        entry = catalog.find(iso3, adm)
        warnings: list[str] = []
        try:
            metadata, metadata_url = self.metadata(iso3, adm)
        except NotFoundError:
            if entry is None:
                raise NotFoundError(
                    f"geoBoundaries 没有 {iso3} {adm} 的边界记录",
                    suggestions=["先调用 resolve_region 确认国家与可用层级"],
                ) from None
            metadata = dict(entry.metadata)
            metadata_url = METADATA_URL.format(iso3=iso3, adm=adm)
            warnings.append("逐条 metadata 接口返回 404，回退到 catalog 条目")

        self._check_identity(metadata, iso3, adm)
        if entry is None:
            warnings.append("catalog 未列出该边界；本次使用逐条 metadata")

        url_field = VARIANT_FIELDS[variant]
        download_url = _text(metadata.get(url_field))
        if download_url is None:
            raise SourceError(
                f"metadata 缺少下载字段 {url_field}",
                code="metadata_missing_download",
                suggestions=["尝试其他 variant", "检查上游记录"],
            )

        cached = self.cache.get(
            download_url,
            client=self.client,
            max_bytes=max_bytes,
        )
        payload = json.loads(cached.path.read_text(encoding="utf-8"))
        features = payload.get("features") if isinstance(payload, dict) else None
        if not isinstance(payload, dict) or payload.get("type") != "FeatureCollection":
            raise SourceError(
                "下载内容不是 GeoJSON FeatureCollection",
                code="payload_schema_error",
            )
        if not isinstance(features, list):
            raise SourceError(
                "下载内容缺少 features 列表",
                code="payload_schema_error",
            )
        feature_count = len(features)
        adm_unit_count = _as_int(metadata.get("admUnitCount"))
        if adm_unit_count is None:
            warnings.append("metadata 缺少 admUnitCount，无法断言要素完整性")
        elif feature_count != adm_unit_count:
            raise FeatureCountMismatchError(
                f"{iso3} {adm} 要素数 {feature_count} 与 "
                f"admUnitCount {adm_unit_count} 不一致；"
                "拒绝交付可能被截断的数据",
                suggestions=["重新下载", "检查上游快照是否变化"],
            )

        null_geometries = sum(
            1
            for feature in features
            if not isinstance(feature, dict) or not isinstance(feature.get("geometry"), dict)
        )
        if null_geometries:
            warnings.append(f"{null_geometries} 个要素缺少 geometry")
        bbox = _features_bbox(features)
        if bbox is None:
            warnings.append("无法计算边界 bbox")

        license_evidence = license_from_metadata(metadata, metadata_url=metadata_url)
        if license_evidence.name is None:
            warnings.append(
                "metadata 未提供 boundaryLicense；许可未知，禁止默认视为允许"
            )
        elif license_evidence.commercial_use is None:
            warnings.append(
                f"许可 {license_evidence.name!r} 未在 M0 标准映射中验证；"
                "输出前需人工复核原文"
            )

        dataset_id = f"geoboundaries-{iso3}-{adm}-{cached.sha256[:12]}"
        root = Path(output_dir).expanduser() if output_dir else self.dataset_root
        dataset_dir = root / dataset_id
        dataset_dir.mkdir(parents=True, exist_ok=True)
        boundary_path = dataset_dir / "boundary.geojson"
        if not boundary_path.exists() or _sha256_file(boundary_path) != cached.sha256:
            shutil.copy2(cached.path, boundary_path)

        metadata_bytes = json.dumps(
            metadata, ensure_ascii=False, indent=2, sort_keys=True
        ).encode("utf-8")
        metadata_path = dataset_dir / "metadata.json"
        metadata_path.write_bytes(metadata_bytes)

        record = BoundaryRecord(
            source_id=SOURCE_ID,
            iso3=iso3,
            adm_level=adm,
            boundary_id=_text(metadata.get("boundaryID")),
            name=_text(metadata.get("boundaryName")) or iso3,
            parent=_text(metadata.get("Continent")),
            year=_text(metadata.get("boundaryYear")),
            license=license_evidence,
            source_url=metadata_url,
            download_url=download_url,
            sha256=cached.sha256,
            bbox=bbox,
            feature_count=feature_count,
            adm_unit_count=adm_unit_count,
            warnings=warnings,
        )
        provenance = FetchProvenance(
            retrieved_at=utc_now(),
            release=catalog.version,
            snapshot_id=catalog.snapshot_id or _text(metadata.get("snapshotId")),
            source_url=metadata_url,
            download_url=download_url,
            sha256=cached.sha256,
            tool_version=__version__,
            parameters={"iso3": iso3, "adm": adm, "variant": variant},
        )
        manifest = DatasetManifest(
            dataset_id=dataset_id,
            created_at=utc_now(),
            layers=[
                DatasetLayer(
                    name="boundary",
                    path=boundary_path.name,
                    format="geojson",
                    feature_count=feature_count,
                    crs="EPSG:4326",
                    bbox=bbox,
                )
            ],
            sources=[record],
            licenses=[license_evidence],
            checksums={
                boundary_path.name: cached.sha256,
                metadata_path.name: hashlib.sha256(metadata_bytes).hexdigest(),
            },
            processing={
                "variant": variant,
                "download_url": download_url,
                "metadata_url": metadata_url,
            },
            provenance=provenance,
            quality=None,
            tool_versions={
                "geoboundary": __version__,
                "python": platform.python_version(),
                "httpx": httpx.__version__,
            },
        )
        manifest_path = dataset_dir / "manifest.json"
        manifest_path.write_text(manifest.model_dump_json(indent=2), encoding="utf-8")

        return FetchResult(
            dataset_path=str(boundary_path),
            manifest_path=str(manifest_path),
            dataset_id=dataset_id,
            boundary=record,
            provenance=provenance,
            warnings=warnings,
        )

    @staticmethod
    def _check_identity(metadata: Mapping[str, Any], iso3: str, adm: str) -> None:
        actual_iso = _text(metadata.get("boundaryISO"))
        actual_adm = _text(metadata.get("boundaryType"))
        if actual_iso and actual_iso.upper() != iso3:
            raise SourceError(
                f"metadata ISO 与请求不一致：请求 {iso3}，返回 {actual_iso}",
                code="metadata_identity_mismatch",
            )
        if actual_adm and actual_adm.upper() != adm:
            raise SourceError(
                f"metadata ADM 与请求不一致：请求 {adm}，返回 {actual_adm}",
                code="metadata_identity_mismatch",
            )


def _as_int(value: Any) -> int | None:
    try:
        return int(str(value).strip())
    except (TypeError, ValueError):
        return None


def _sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 256), b""):
            digest.update(chunk)
    return digest.hexdigest()


__all__ = [
    "CATALOG_URL",
    "METADATA_URL",
    "Catalog",
    "CatalogEntry",
    "GeoBoundariesSource",
    "license_from_metadata",
    "normalize_adm",
    "normalize_iso3",
    "parse_catalog",
]
