"""Natural Earth 数据源适配：10m/50m/110m、固定哈希、AOI 裁剪。"""

from __future__ import annotations

import hashlib
import json
import math
import platform
import shutil
import tempfile
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path

import geopandas as gpd
import httpx
from shapely.geometry import box

from .. import __version__
from ..cache import Cache, default_home
from ..errors import NotFoundError, SourceError, ValidationInputError
from ..licensing import license_flags
from ..lockfile import write_lockfile
from ..models import (
    BoundaryRecord,
    DatasetLayer,
    DatasetManifest,
    FetchProvenance,
    FetchResult,
    LicenseEvidence,
    utc_now,
)
from ..precision import profile_geometry
from ..security import safe_extract_zip, transfer_callback
from .geoboundaries import normalize_adm, normalize_iso3

SOURCE_ID = "naturalearth"
NE_VERSION = "5.1.2"
NE_BASE = f"https://naciscdn.org/naturalearth/{NE_VERSION}"
NE_TERMS_URL = "https://www.naturalearthdata.com/about/terms-of-use/"
NE_DOWNLOADS_URL = "https://www.naturalearthdata.com/downloads/"
NE_ATTRIBUTION = (
    "Made with Natural Earth. Free vector and raster map data @ naturalearthdata.com."
)


@dataclass(frozen=True)
class NaturalEarthFile:
    level: str
    scale: str
    url: str
    sha256: str
    size_bytes: int


def _file(level: str, scale: str, filename: str, sha256: str, size_bytes: int) -> NaturalEarthFile:
    return NaturalEarthFile(
        level=level,
        scale=scale,
        url=f"{NE_BASE}/{scale}/cultural/{filename}",
        sha256=sha256,
        size_bytes=size_bytes,
    )


# 固定 Natural Earth v5.1.2 官方 CDN 文件哈希（2026-12-04 实测）。
NATURAL_EARTH_FILES: dict[tuple[str, str], NaturalEarthFile] = {
    ("ADM0", "10m"): _file(
        "ADM0",
        "10m",
        "ne_10m_admin_0_countries.zip",
        "ce1ac7036499a0edd641fbc093cd209a98f96a49d2eca8480aaacad35138a7f6",
        4_930_492,
    ),
    ("ADM0", "50m"): _file(
        "ADM0",
        "50m",
        "ne_50m_admin_0_countries.zip",
        "5fed433373581fa648920435f937d95f2d3c0200e067409c6478dcdf1b853139",
        799_734,
    ),
    ("ADM0", "110m"): _file(
        "ADM0",
        "110m",
        "ne_110m_admin_0_countries.zip",
        "0f243aeac8ac6cf26f0417285b0bd33ac47f1b5bdb719fd3e0df37d03ea37110",
        214_976,
    ),
    ("ADM1", "10m"): _file(
        "ADM1",
        "10m",
        "ne_10m_admin_1_states_provinces.zip",
        "efc59726337323058f9446210adc96673179cd344e053666ee3d28cb58ba2b05",
        14_909_524,
    ),
    ("ADM1", "50m"): _file(
        "ADM1",
        "50m",
        "ne_50m_admin_1_states_provinces.zip",
        "61f79e6705e62a55d6bcf698394295a589af5e24a4b2684c6519dd35c1300bf6",
        911_408,
    ),
    ("ADM1", "110m"): _file(
        "ADM1",
        "110m",
        "ne_110m_admin_1_states_provinces.zip",
        "82f8e4db91152e98884c00704de31be618d8bd8c84dade2123e72e948d74e195",
        49_304,
    ),
}

SCALES = ("10m", "50m", "110m")
_ISO_COLUMNS = {
    "ADM0": ("ADM0_A3", "ISO_A3", "ADM0_A3_US", "GU_A3", "SU_A3"),
    "ADM1": ("adm0_a3", "ADM0_A3", "sov_a3"),
}
_NAME_COLUMNS = {
    "ADM0": ("NAME", "ADMIN", "NAME_LONG", "name"),
    "ADM1": ("admin", "ADMIN", "geonunit"),
}


class NaturalEarthSource:
    def __init__(
        self,
        *,
        client: httpx.Client | None = None,
        cache: Cache | None = None,
        dataset_root: Path | None = None,
        files: Mapping[tuple[str, str], NaturalEarthFile] | None = None,
    ) -> None:
        self._owns_client = client is None
        self.client = client or httpx.Client(
            headers={"User-Agent": f"geoboundary/{__version__}"},
            timeout=120.0,
            follow_redirects=True,
        )
        self.cache = cache or Cache()
        self.dataset_root = Path(dataset_root) if dataset_root else default_home() / "datasets"
        self.files = dict(files) if files is not None else dict(NATURAL_EARTH_FILES)

    def close(self) -> None:
        if self._owns_client:
            self.client.close()

    def __enter__(self) -> NaturalEarthSource:
        return self

    def __exit__(self, *_: object) -> None:
        self.close()

    def fetch(
        self,
        iso3: str,
        adm: str,
        *,
        scale: str = "10m",
        bbox: Sequence[float] | None = None,
        output_dir: Path | None = None,
        max_bytes: int = 200 * 1024 * 1024,
        progress: Callable[[float, str], None] | None = None,
        is_cancelled: Callable[[], bool] | None = None,
    ) -> FetchResult:
        iso3 = normalize_iso3(iso3)
        adm = normalize_adm(adm)
        if adm not in {"ADM0", "ADM1"}:
            raise ValidationInputError(
                f"Natural Earth 仅提供 ADM0/ADM1，收到 {adm}",
                suggestions=["改用 geoBoundaries 获取更细层级"],
            )
        if scale not in SCALES:
            raise ValidationInputError(
                f"不支持的 Natural Earth 比例尺 {scale!r}",
                suggestions=[f"可选：{', '.join(SCALES)}"],
            )
        spec = self.files.get((adm, scale))
        if spec is None:
            raise ValidationInputError(
                f"Natural Earth 没有 {scale} 的 {adm} 文件",
                suggestions=[f"可选比例尺：{', '.join(SCALES)}"],
            )
        bounds = _normalize_bbox(bbox)

        warnings: list[str] = []
        cached = self.cache.get(
            spec.url,
            client=self.client,
            max_bytes=max_bytes,
            expected_sha256=spec.sha256,
            on_bytes=transfer_callback(progress, is_cancelled),
        )
        frame = self._read_filtered(cached.path, iso3, adm, scale, max_bytes=max_bytes)
        if frame.empty:
            raise NotFoundError(
                f"Natural Earth {NE_VERSION} {scale} {adm} 没有 {iso3} 的记录",
                suggestions=[
                    "确认 ISO3 与层级",
                    "ADM1 的 50m/110m 仅覆盖部分国家，优先使用 10m",
                ],
            )

        matched_feature_count = len(frame)
        country_name = _first_text(frame, _NAME_COLUMNS[adm]) or iso3
        source_bbox = _frame_bbox(frame)
        clip_dropped = 0
        if bounds is not None:
            clipped = frame.geometry.intersection(box(*bounds))
            keep = ~clipped.is_empty
            clip_dropped = int((~keep).sum())
            if clip_dropped:
                warnings.append(
                    f"AOI 裁剪：{clip_dropped} 个要素完全落在 bbox 外，已显式丢弃"
                    f"（裁剪前 {matched_feature_count} 个）"
                )
            frame = frame.loc[keep].copy()
            frame["geometry"] = clipped.loc[keep].values
            frame = gpd.GeoDataFrame(frame, geometry="geometry", crs="EPSG:4326")
            if frame.empty:
                raise NotFoundError(
                    f"bbox {list(bounds)} 与 {iso3} {adm} 边界无交集",
                    suggestions=["扩大 bbox 或去掉 bbox 重新获取"],
                )

        invalid_count = int((~frame.geometry.is_valid).sum())
        if invalid_count:
            warnings.append(f"{invalid_count} 个几何未通过有效性检查；导出前先 validate_boundary")
        null_count = int(frame.geometry.isna().sum())
        if null_count:
            warnings.append(f"{null_count} 个要素缺少 geometry")
        warnings.append(
            "Natural Earth 不发布 admUnitCount；无法据此断言国家内单元完整性"
        )

        feature_count = len(frame)
        output_bbox = _frame_bbox(frame) or source_bbox
        license_evidence = _license_evidence(spec)
        params = {
            "iso3": iso3,
            "adm": adm,
            "scale": scale,
            "bbox": list(bounds) if bounds is not None else None,
        }
        params_digest = hashlib.sha256(
            json.dumps(params, sort_keys=True).encode("utf-8")
        ).hexdigest()[:8]
        dataset_id = (
            f"naturalearth-{iso3}-{adm}-{scale}-{spec.sha256[:12]}-{params_digest}"
        )
        root = Path(output_dir).expanduser() if output_dir else self.dataset_root
        dataset_dir = root / dataset_id
        dataset_dir.mkdir(parents=True, exist_ok=True)
        boundary_path = dataset_dir / "boundary.geojson"
        frame.to_file(boundary_path, driver="GeoJSON", index=False)
        boundary_sha = _sha256_file(boundary_path)

        metadata = {
            "source": SOURCE_ID,
            "version": NE_VERSION,
            "file": {
                "url": spec.url,
                "sha256": spec.sha256,
                "size_bytes": spec.size_bytes,
            },
            "query": params,
            "counts": {
                "matched_features": matched_feature_count,
                "after_clip": feature_count,
                "clip_dropped": clip_dropped,
            },
            "license": license_evidence.model_dump(mode="json"),
            "attribution": NE_ATTRIBUTION,
        }
        metadata_bytes = json.dumps(
            metadata, ensure_ascii=False, indent=2, sort_keys=True
        ).encode("utf-8")
        metadata_path = dataset_dir / "metadata.json"
        metadata_path.write_bytes(metadata_bytes)

        record = BoundaryRecord(
            source_id=SOURCE_ID,
            iso3=iso3,
            adm_level=adm,
            boundary_id=f"ne-{NE_VERSION}-{scale}-{adm}-{iso3}",
            name=country_name,
            parent=None,
            year=None,
            license=license_evidence,
            source_url=NE_DOWNLOADS_URL,
            download_url=spec.url,
            sha256=spec.sha256,
            bbox=output_bbox,
            feature_count=feature_count,
            adm_unit_count=None,
            warnings=warnings,
        )
        provenance = FetchProvenance(
            retrieved_at=utc_now(),
            release=f"Natural Earth v{NE_VERSION}",
            snapshot_id=f"sha256:{spec.sha256[:16]}",
            source_url=NE_DOWNLOADS_URL,
            download_url=spec.url,
            sha256=spec.sha256,
            tool_version=__version__,
            parameters={
                **params,
                "matched_features": matched_feature_count,
                "clip_dropped": clip_dropped,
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
                    feature_count=feature_count,
                    crs="EPSG:4326",
                    bbox=output_bbox,
                )
            ],
            sources=[record],
            licenses=[license_evidence],
            checksums={
                boundary_path.name: boundary_sha,
                metadata_path.name: hashlib.sha256(metadata_bytes).hexdigest(),
            },
            processing={
                "scale": scale,
                "bbox": list(bounds) if bounds is not None else None,
                "file_url": spec.url,
                "file_sha256": spec.sha256,
                "matched_features": matched_feature_count,
                "clip_dropped": clip_dropped,
                "precision": profile_geometry(frame),
            },
            provenance=provenance,
            quality=None,
            tool_versions={
                "geoboundary": __version__,
                "python": platform.python_version(),
                "geopandas": gpd.__version__,
                "httpx": httpx.__version__,
            },
        )
        manifest_path = dataset_dir / "manifest.json"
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

    def _read_filtered(
        self,
        archive: Path,
        iso3: str,
        adm: str,
        scale: str,
        *,
        max_bytes: int,
    ) -> gpd.GeoDataFrame:
        unpack_root = Path(
            tempfile.mkdtemp(prefix=".geoboundary-ne-", dir=self.cache.root)
        )
        try:
            paths = safe_extract_zip(
                archive,
                unpack_root,
                max_total_bytes=max_bytes,
                max_entry_bytes=max_bytes,
            )
            shapefiles = [path for path in paths if path.suffix.lower() == ".shp"]
            if len(shapefiles) != 1:
                raise SourceError(
                    f"Natural Earth 压缩包应包含 1 个 .shp，实际 {len(shapefiles)} 个",
                    code="archive_schema_error",
                )
            frame = gpd.read_file(shapefiles[0])
        finally:
            shutil.rmtree(unpack_root, ignore_errors=True)

        column = _find_column(frame, _ISO_COLUMNS[adm])
        if column is None:
            raise SourceError(
                f"Natural Earth 文件缺少 ISO 字段：{_ISO_COLUMNS[adm]}",
                code="metadata_schema_error",
            )
        mask = frame[column].astype("string").str.upper() == iso3
        filtered = frame.loc[mask].copy()
        if filtered.crs is None:
            filtered = filtered.set_crs("EPSG:4326", allow_override=True)
        elif filtered.crs.to_string() != "EPSG:4326":
            filtered = filtered.to_crs("EPSG:4326")
        return filtered


def _normalize_bbox(bbox: Sequence[float] | None) -> tuple[float, float, float, float] | None:
    if bbox is None:
        return None
    try:
        values = tuple(float(value) for value in bbox)
    except (TypeError, ValueError) as exc:
        raise ValidationInputError(
            f"bbox 必须是 4 个数字，收到 {bbox!r}",
            suggestions=["格式：[minx, miny, maxx, maxy]，EPSG:4326"],
        ) from exc
    if len(values) != 4:
        raise ValidationInputError(
            f"bbox 必须有 4 个值，收到 {len(values)} 个",
            suggestions=["格式：[minx, miny, maxx, maxy]"],
        )
    minx, miny, maxx, maxy = values
    if not all(math.isfinite(value) for value in values):
        raise ValidationInputError("bbox 包含非有限数值")
    if not (-180 <= minx < maxx <= 180 and -90 <= miny < maxy <= 90):
        raise ValidationInputError(
            f"bbox 范围无效：{list(values)}",
            suggestions=[
                "minx < maxx 且 miny < maxy；经度 [-180,180]，纬度 [-90,90]",
                "跨反经线请拆成两个 bbox",
            ],
        )
    return (minx, miny, maxx, maxy)


def _find_column(frame: gpd.GeoDataFrame, candidates: Sequence[str]) -> str | None:
    lookup = {str(column).casefold(): str(column) for column in frame.columns}
    for name in candidates:
        found = lookup.get(name.casefold())
        if found is not None:
            return found
    return None


def _first_text(frame: gpd.GeoDataFrame, candidates: Sequence[str]) -> str | None:
    column = _find_column(frame, candidates)
    if column is None:
        return None
    for value in frame[column]:
        text = str(value).strip()
        if text and text.casefold() not in {"nan", "none", "nat", "<na>"}:
            return text
    return None


def _frame_bbox(frame: gpd.GeoDataFrame) -> tuple[float, float, float, float] | None:
    minx, miny, maxx, maxy = frame.total_bounds
    if not all(math.isfinite(value) for value in (minx, miny, maxx, maxy)):
        return None
    return (float(minx), float(miny), float(maxx), float(maxy))


def _license_evidence(spec: NaturalEarthFile) -> LicenseEvidence:
    return LicenseEvidence(
        name="Public Domain",
        url=NE_TERMS_URL,
        attribution=NE_ATTRIBUTION,
        source_url=NE_DOWNLOADS_URL,
        verified_at=utc_now(),
        evidence=[
            f"terms: {NE_TERMS_URL}",
            f"file: {spec.url}",
            f"sha256: {spec.sha256}",
            f"version: Natural Earth v{NE_VERSION}",
        ],
        **license_flags("Public Domain"),
    )


def _sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 256), b""):
            digest.update(chunk)
    return digest.hexdigest()


__all__ = [
    "NATURAL_EARTH_FILES",
    "NE_ATTRIBUTION",
    "NE_TERMS_URL",
    "NE_VERSION",
    "NaturalEarthFile",
    "NaturalEarthSource",
]
