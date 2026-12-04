"""geoBoundaries CGAZ 复合数据源适配：ADM0–ADM2 大文件、安全解压与组合许可证据。

CGAZ 是 geoBoundaries 全部记录的复合产物，没有 per-composite metadata/license；
本 adapter 不宣称单一许可，许可证据保持未知并阻断导出，直到人工复核组成记录。
"""

from __future__ import annotations

import hashlib
import json
import math
import platform
import shutil
import tempfile
from collections.abc import Callable, Mapping, Sequence
from pathlib import Path

import geopandas as gpd
import httpx

from .. import __version__
from ..cache import Cache, default_home
from ..errors import SourceError, ValidationInputError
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
from ..security import safe_extract_zip
from .geoboundaries import normalize_adm

SOURCE_ID = "cgaz"
CGAZ_LEVELS = ("ADM0", "ADM1", "ADM2")
CGAZ_BASE_URL = "https://github.com/wmgeolab/geoBoundaries/raw/main/releaseData/CGAZ"
CGAZ_RELEASE_URL = "https://github.com/wmgeolab/geoBoundaries/tree/main/releaseData/CGAZ"
CGAZ_URL_TEMPLATE = CGAZ_BASE_URL + "/geoBoundariesCGAZ_{adm}.zip"
CGAZ_RELEASE = "CGAZ main (unpinned)"
CGAZ_LICENSE_NAME = "CGAZ composite (per-record licenses; union)"
CGAZ_ATTRIBUTION = (
    "geoBoundaries CGAZ (https://www.geoboundaries.org/); "
    "component records retain their own licenses"
)
DEFAULT_MAX_BYTES = 800 * 1024 * 1024
_ARCHIVE_SUFFIXES = (".geojson", ".gpkg", ".shp")
ProgressCallback = Callable[[float, str], None]
CancelCheck = Callable[[], bool]


def normalize_cgaz_adm(value: str) -> str:
    """CGAZ 只发布 ADM0/ADM1/ADM2 三个复合层级。"""
    adm = normalize_adm(value)
    if adm not in CGAZ_LEVELS:
        raise ValidationInputError(
            f"CGAZ 仅提供 ADM0/ADM1/ADM2，收到 {value!r}",
            suggestions=["使用 ADM0、ADM1 或 ADM2"],
        )
    return adm


def cgaz_license_evidence() -> LicenseEvidence:
    """复合许可证据：所有权限标志保持 None，由许可门禁阻断导出。"""
    return LicenseEvidence(
        name=CGAZ_LICENSE_NAME,
        url=CGAZ_RELEASE_URL,
        attribution=CGAZ_ATTRIBUTION,
        commercial_use=None,
        redistribution_allowed=None,
        share_alike=None,
        must_indicate_changes=None,
        special_use=None,
        source_url=CGAZ_RELEASE_URL,
        verified_at=utc_now(),
        evidence=[
            "CGAZ 复合文件没有 per-composite metadata/license；不得宣称单一许可",
            "许可义务是各组成 geoBoundaries 记录许可的并集，需逐条回溯原始记录",
            "权限标志全部保持 None（未知），export_boundary 默认阻断直到人工复核",
            f"composite: {CGAZ_RELEASE_URL}",
        ],
    )


class CgazSource:
    """下载、解压并固化 CGAZ 复合边界，返回带 lockfile 的 dataset。

    ``urls`` 可为各层级注入替代 URL（离线测试用 MockTransport）；
    ``archives`` 可直接注入本地 zip 文件路径（完全离线，仍走安全解压与哈希）。
    """

    def __init__(
        self,
        *,
        client: httpx.Client | None = None,
        cache: Cache | None = None,
        dataset_root: Path | None = None,
        urls: Mapping[str, str] | None = None,
        archives: Mapping[str, Path] | None = None,
    ) -> None:
        self._owns_client = client is None
        self.client = client or httpx.Client(
            headers={"User-Agent": f"geoboundary/{__version__}"},
            timeout=300.0,
            follow_redirects=True,
        )
        self.cache = cache or Cache()
        self.dataset_root = Path(dataset_root) if dataset_root else default_home() / "datasets"
        self.urls = {normalize_cgaz_adm(adm): str(url) for adm, url in (urls or {}).items()}
        self.archives = {
            normalize_cgaz_adm(adm): Path(path) for adm, path in (archives or {}).items()
        }

    def close(self) -> None:
        if self._owns_client:
            self.client.close()

    def __enter__(self) -> CgazSource:
        return self

    def __exit__(self, *_: object) -> None:
        self.close()

    def url_for(self, adm: str) -> str:
        adm = normalize_cgaz_adm(adm)
        return self.urls.get(adm) or CGAZ_URL_TEMPLATE.format(adm=adm)

    def fetch(
        self,
        adm: str,
        *,
        output_dir: Path | None = None,
        max_bytes: int = DEFAULT_MAX_BYTES,
        refresh: bool = False,
        progress: ProgressCallback | None = None,
        is_cancelled: CancelCheck | None = None,
    ) -> FetchResult:
        adm = normalize_cgaz_adm(adm)
        download_url = self.url_for(adm)
        warnings: list[str] = [
            "CGAZ 复合数据没有 per-composite 许可元数据；"
            "义务是各组成记录许可的并集，不能宣称单一许可",
            "许可未知：export_boundary 默认阻断，需人工复核组成记录后再导出",
        ]

        def report(fraction: float, message: str) -> None:
            if progress is not None:
                progress(fraction, message)

        def check_cancelled() -> None:
            if is_cancelled is not None and is_cancelled():
                raise SourceError(
                    "CGAZ 获取已取消；未完成的输出不构成数据集",
                    code="cancelled",
                    recoverable=True,
                    suggestions=["重新提交 fetch_boundary"],
                )

        def on_bytes(received: int, total: int | None) -> None:
            check_cancelled()
            if total:
                fraction = 0.05 + 0.55 * min(received / total, 1.0)
            else:
                fraction = min(0.60, 0.05 + 0.55 * received / max_bytes)
            report(fraction, f"下载中：{received / 1024 / 1024:.1f} MB")

        report(0.01, f"准备获取 CGAZ {adm}")
        injected = self.archives.get(adm)
        if injected is not None:
            archive_path = injected
            report(0.30, "使用注入的本地压缩包")
            if not archive_path.is_file():
                raise SourceError(
                    f"注入的 CGAZ 压缩包不存在：{archive_path}",
                    code="archive_missing",
                )
        else:
            cached = self.cache.get(
                download_url,
                client=self.client,
                max_bytes=max_bytes,
                refresh=refresh,
                on_bytes=on_bytes,
            )
            archive_path = cached.path
            report(0.60, "缓存命中" if cached.from_cache else "下载完成")

        check_cancelled()
        archive_sha = _sha256_file(archive_path)
        report(0.62, "校验并解压压缩包")
        frame, source_format = self._read_archive(archive_path, max_bytes=max_bytes)
        check_cancelled()
        report(0.78, f"写入边界：{len(frame)} 个要素")

        null_count = int(frame.geometry.isna().sum())
        if null_count:
            warnings.append(f"{null_count} 个要素缺少 geometry")
        invalid_count = int((~frame.geometry.is_valid & frame.geometry.notna()).sum())
        if invalid_count:
            warnings.append(f"{invalid_count} 个几何未通过有效性检查；导出前先 validate_boundary")
        if source_format != "geojson":
            warnings.append(
                f"源文件格式为 {source_format}；已转换为 boundary.geojson，属性字段原样保留"
            )

        feature_count = len(frame)
        bbox = _frame_bbox(frame)
        if bbox is None:
            warnings.append("无法计算边界 bbox")
        license_evidence = cgaz_license_evidence()

        dataset_id = f"cgaz-{adm.lower()}-{archive_sha[:12]}"
        root = Path(output_dir).expanduser() if output_dir else self.dataset_root
        dataset_dir = root / dataset_id
        dataset_dir.mkdir(parents=True, exist_ok=True)
        boundary_path = dataset_dir / "boundary.geojson"
        try:
            frame.to_file(boundary_path, driver="GeoJSON", index=False)
        except Exception as exc:
            raise SourceError(
                f"CGAZ 边界写入 GeoJSON 失败：{exc}",
                code="write_failed",
                recoverable=True,
            ) from exc
        boundary_sha = _sha256_file(boundary_path)
        check_cancelled()
        report(0.92, "写入 manifest 与 lockfile")

        metadata = {
            "source": SOURCE_ID,
            "adm_level": adm,
            "release": CGAZ_RELEASE,
            "source_url": CGAZ_RELEASE_URL,
            "download_url": download_url,
            "archive": {
                "sha256": archive_sha,
                "format": source_format,
                "injected": injected is not None,
            },
            "counts": {
                "features": feature_count,
                "null_geometries": null_count,
                "invalid_geometries": invalid_count,
            },
            "bbox": list(bbox) if bbox is not None else None,
            "crs": "EPSG:4326",
            "license": license_evidence.model_dump(mode="json"),
            "warnings": warnings,
            "retrieved_at": utc_now().isoformat(),
        }
        metadata_bytes = json.dumps(metadata, ensure_ascii=False, indent=2, sort_keys=True).encode(
            "utf-8"
        )
        metadata_path = dataset_dir / "metadata.json"
        metadata_path.write_bytes(metadata_bytes)

        record = BoundaryRecord(
            source_id=SOURCE_ID,
            iso3=None,
            adm_level=adm,
            boundary_id=f"cgaz-{adm.lower()}",
            name=f"geoBoundaries CGAZ {adm} composite",
            parent=None,
            year=None,
            license=license_evidence,
            source_url=CGAZ_RELEASE_URL,
            download_url=download_url,
            sha256=archive_sha,
            bbox=bbox,
            feature_count=feature_count,
            adm_unit_count=None,
            warnings=warnings,
        )
        provenance = FetchProvenance(
            retrieved_at=utc_now(),
            release=CGAZ_RELEASE,
            snapshot_id=f"sha256:{archive_sha[:16]}",
            source_url=CGAZ_RELEASE_URL,
            download_url=download_url,
            sha256=archive_sha,
            tool_version=__version__,
            parameters={
                "adm": adm,
                "archive_sha256": archive_sha,
                "boundary_sha256": boundary_sha,
                "source_format": source_format,
                "archive_injected": injected is not None,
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
                    bbox=bbox,
                )
            ],
            sources=[record],
            licenses=[license_evidence],
            checksums={
                boundary_path.name: boundary_sha,
                metadata_path.name: hashlib.sha256(metadata_bytes).hexdigest(),
            },
            processing={
                "adm": adm,
                "release": CGAZ_RELEASE,
                "source_url": CGAZ_RELEASE_URL,
                "download_url": download_url,
                "archive_sha256": archive_sha,
                "source_format": source_format,
                "archive_injected": injected is not None,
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

    def _read_archive(
        self,
        archive: Path,
        *,
        max_bytes: int,
    ) -> tuple[gpd.GeoDataFrame, str]:
        unpack_root = Path(tempfile.mkdtemp(prefix=".geoboundary-cgaz-", dir=self.cache.root))
        try:
            paths = safe_extract_zip(
                archive,
                unpack_root,
                max_total_bytes=max_bytes,
                max_entry_bytes=max_bytes,
            )
            data_path = _select_data_path(paths)
            frame = _read_frame(data_path)
        finally:
            shutil.rmtree(unpack_root, ignore_errors=True)

        if frame.empty:
            raise SourceError(
                "CGAZ 数据文件没有要素；拒绝交付空数据集",
                code="payload_empty",
                suggestions=["重新下载", "检查上游 CGAZ 文件是否仍可用"],
            )
        if frame.crs is None:
            frame = frame.set_crs("EPSG:4326", allow_override=True)
        elif frame.crs.to_string() not in {"EPSG:4326", "OGC:CRS84"}:
            frame = frame.to_crs("EPSG:4326")
        return frame, data_path.suffix.lower().lstrip(".")


def _select_data_path(paths: Sequence[Path]) -> Path:
    candidates = [path for path in paths if path.suffix.lower() in _ARCHIVE_SUFFIXES]
    if not candidates:
        json_candidates = [path for path in paths if path.suffix.lower() == ".json"]
        if len(json_candidates) == 1:
            return json_candidates[0]
        raise SourceError(
            "CGAZ 压缩包没有 GeoJSON/GPKG/shapefile 数据文件",
            code="archive_schema_error",
            suggestions=["确认下载的是 geoBoundariesCGAZ_{ADM}.zip 官方文件"],
        )
    if len(candidates) > 1:
        names = ", ".join(sorted(path.name for path in candidates))
        raise SourceError(
            f"CGAZ 压缩包包含多个数据文件，拒绝静默选择：{names}",
            code="archive_ambiguous",
        )
    return candidates[0]


def _read_frame(path: Path) -> gpd.GeoDataFrame:
    try:
        return gpd.read_file(path)
    except Exception as exc:
        raise SourceError(
            f"CGAZ 数据文件无法读取：{path.name}：{exc}",
            code="payload_read_error",
            suggestions=["确认压缩包未被截断", "检查数据格式是否为 GeoJSON/GPKG/shapefile"],
        ) from exc


def _frame_bbox(frame: gpd.GeoDataFrame) -> tuple[float, float, float, float] | None:
    minx, miny, maxx, maxy = frame.total_bounds
    if not all(math.isfinite(value) for value in (minx, miny, maxx, maxy)):
        return None
    return (float(minx), float(miny), float(maxx), float(maxy))


def _sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 256), b""):
            digest.update(chunk)
    return digest.hexdigest()


__all__ = [
    "CGAZ_ATTRIBUTION",
    "CGAZ_BASE_URL",
    "CGAZ_LEVELS",
    "CGAZ_LICENSE_NAME",
    "CGAZ_RELEASE",
    "CGAZ_RELEASE_URL",
    "CGAZ_URL_TEMPLATE",
    "DEFAULT_MAX_BYTES",
    "CgazSource",
    "cgaz_license_evidence",
    "normalize_cgaz_adm",
]
