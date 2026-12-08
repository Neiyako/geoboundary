"""天地图官方行政区划 adapter。

数据来自自然资源部国家地理信息公共服务平台（天地图）v2/administrative。
这是中国行政边界的官方在线来源，优先于商业/众包汇编；但使用与再分发须
遵守天地图服务条款，因此许可证据保持 unknown，导出默认阻断。

需要环境变量 ``TIANDITU_TOKEN``（在 https://console.tianditu.gov.cn/api/key 申请）。
未配置时直接报错，不回退到其他源，避免静默降低精度。
"""

from __future__ import annotations

import hashlib
import json
import os
import platform
import re
import shutil
import subprocess
import urllib.parse
from pathlib import Path
from typing import Any

import geopandas as gpd
import httpx
from shapely import make_valid, wkt
from shapely.geometry import MultiPolygon, Polygon, mapping
from shapely.geometry.base import BaseGeometry
from shapely.ops import unary_union

from .. import __version__
from ..cache import default_home
from ..errors import AmbiguousRegionError, NotFoundError, SourceError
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
from ..precision import profile_geometry

SOURCE_ID = "tianditu"
API_URL = "https://api.tianditu.gov.cn/v2/administrative"
TOKEN_ENV = "TIANDITU_TOKEN"
TOKEN_CONSOLE = "https://console.tianditu.gov.cn/api/key"
TERMS_URL = "https://www.tianditu.gov.cn/"
ATTRIBUTION = "天地图·国家地理信息公共服务平台（自然资源部）"
CRS_NOTE = "天地图经纬度为 CGCS2000；与 WGS84 差异小于 1 m，按 EPSG:4326 记录"
_BROWSER_UA = (
    "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) "
    "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/122.0 Safari/537.36"
)
# 天地图 v2 level：1=国家，4=省，3=市，2=县（按接口实测推断）。
_ADM_BY_LEVEL = {"1": "ADM0", "2": "ADM3", "3": "ADM2", "4": "ADM1"}


def _redact_token(value: object, token: str) -> str:
    """错误信息不得回显天地图 token（curl stderr 可能包含完整 URL）。"""
    text = str(value)
    return text.replace(token, "***") if token else text


def normalize_name(value: object) -> str:
    text = str(value or "").strip().replace(" ", "")
    for suffix in ("特别行政区", "自治区", "自治州", "自治县", "市", "省", "县", "区"):
        if text.endswith(suffix) and len(text) > len(suffix):
            return text[: -len(suffix)]
    return text


def _polygonal(geometry: BaseGeometry) -> BaseGeometry:
    if isinstance(geometry, (Polygon, MultiPolygon)):
        return geometry
    polygons = [
        part
        for part in getattr(geometry, "geoms", [])
        if isinstance(part, (Polygon, MultiPolygon))
    ]
    if not polygons:
        return geometry
    return unary_union(polygons)


class TiandituSource:
    def __init__(
        self,
        *,
        client: httpx.Client | None = None,
        token: str | None = None,
        dataset_root: Path | None = None,
    ) -> None:
        self._owns_client = False
        self.client = client
        self.token = token
        self.dataset_root = Path(dataset_root) if dataset_root else None

    def close(self) -> None:
        if self._owns_client and self.client is not None:
            self.client.close()

    def __enter__(self) -> TiandituSource:
        return self

    def __exit__(self, *_: object) -> None:
        self.close()

    def _auth_token(self) -> str:
        token = (self.token or os.environ.get(TOKEN_ENV) or "").strip()
        if not token:
            raise SourceError(
                "缺少天地图 token，无法获取官方行政区划",
                code="missing_config",
                suggestions=[
                    f"申请 token：{TOKEN_CONSOLE}",
                    f"设置环境变量 {TOKEN_ENV} 后重试",
                    "无 token 时可改用 naturalearth（10m，非官方）并核对精度",
                ],
            )
        return token

    def _query(self, keyword: str) -> list[dict[str, Any]]:
        token = self._auth_token()
        params = {
            "keyword": keyword,
            "childLevel": 0,
            "extensions": "true",
            "tk": token,
        }
        payload = (
            self._query_httpx(params)
            if self.client is not None
            else self._query_curl(params)
        )
        if payload.get("status") != 200:
            detail = payload.get("message") or payload.get("status")
            raise SourceError(
                f"天地图返回错误：{_redact_token(detail, token)}",
                code="source_error",
            )
        data = payload.get("data") or {}
        districts = data.get("district") or []
        if not isinstance(districts, list):
            raise SourceError("天地图响应缺少 district 列表", code="payload_schema_error")
        return [item for item in districts if isinstance(item, dict)]

    def _query_httpx(self, params: dict[str, Any]) -> dict[str, Any]:
        assert self.client is not None
        token = str(params.get("tk") or "")
        try:
            response = self.client.get(API_URL, params=params, timeout=60.0)
        except httpx.HTTPError as exc:
            raise SourceError(
                f"天地图请求失败：{_redact_token(exc, token)}",
                code="network_error",
                recoverable=True,
            ) from exc
        if response.status_code != 200:
            raise SourceError(
                f"天地图返回 HTTP {response.status_code}",
                code="network_error",
                recoverable=True,
                suggestions=["天地图 WAF 可能拒绝非浏览器 TLS 指纹；使用系统 curl 或申请白名单"],
            )
        try:
            return response.json()
        except ValueError as exc:
            raise SourceError("天地图响应不是 JSON", code="payload_schema_error") from exc

    def _query_curl(self, params: dict[str, Any]) -> dict[str, Any]:
        curl = shutil.which("curl")
        if curl is None:
            raise SourceError(
                "天地图 WAF 需要 curl 的 TLS 指纹，但系统未找到 curl",
                code="missing_tool",
                suggestions=["安装 curl 后重试", "或改用 naturalearth 并核对精度"],
            )
        url = f"{API_URL}?{urllib.parse.urlencode(params)}"
        # token 放在 stdin 的 curl 配置里，不出现在进程参数中。
        config = f'url = "{url}"\nheader = "User-Agent: {_BROWSER_UA}"\n'
        try:
            completed = subprocess.run(
                [curl, "-sS", "--max-time", "60", "--config", "-"],
                input=config,
                text=True,
                encoding="utf-8",
                capture_output=True,
                timeout=90,
                check=False,
            )
        except subprocess.TimeoutExpired as exc:
            raise SourceError(
                "天地图请求超时",
                code="network_error",
                recoverable=True,
            ) from exc
        if completed.returncode != 0:
            stderr = _redact_token(
                completed.stderr.strip()[:200], str(params.get("tk") or "")
            )
            raise SourceError(
                f"curl 请求天地图失败：{stderr}",
                code="network_error",
                recoverable=True,
            )
        try:
            return json.loads(completed.stdout)
        except ValueError as exc:
            raise SourceError(
                "天地图响应不是 JSON（可能被 WAF 拦截）",
                code="payload_schema_error",
            ) from exc

    @staticmethod
    def _select(query: str, districts: list[dict[str, Any]]) -> dict[str, Any]:
        if not districts:
            raise NotFoundError(
                f"天地图没有匹配 {query!r} 的行政区划",
                suggestions=["确认名称或改用行政区划代码", "检查 token 权限"],
            )
        exact = [
            item
            for item in districts
            if normalize_name(item.get("name")) == normalize_name(query)
        ]
        if len(exact) == 1:
            return exact[0]
        if len(districts) == 1:
            return districts[0]
        candidates = [
            {
                "name": item.get("name"),
                "gb": item.get("gb"),
                "level": item.get("level"),
                "has_boundary": bool(item.get("boundary")),
            }
            for item in districts[:20]
        ]
        raise AmbiguousRegionError(
            f"天地图对 {query!r} 返回多个候选，拒绝静默选择",
            candidates=candidates,
            suggestions=["用完整行政区名称或 gb 代码重试"],
        )

    def resolve(self, query: str) -> list[RegionCandidate]:
        candidates: list[RegionCandidate] = []
        for item in self._query(query):
            boundary = item.get("boundary")
            bbox = None
            if boundary:
                try:
                    bbox = tuple(wkt.loads(boundary).bounds)
                except Exception:
                    bbox = None
            level = str(item.get("level")) if item.get("level") is not None else None
            candidates.append(
                RegionCandidate(
                    name=str(item.get("name") or query),
                    level=_ADM_BY_LEVEL.get(level or "", level),
                    source=SOURCE_ID,
                    id=str(item.get("gb") or "") or None,
                    path=f"tianditu:{item.get('gb')}" if item.get("gb") else None,
                    bbox=bbox,
                    definition_note="天地图官方行政区划边界",
                    fetchable=bool(boundary),
                )
            )
        return candidates

    def fetch(self, region_ref: str, *, output_dir: Path | None = None) -> FetchResult:
        districts = self._query(region_ref)
        chosen = self._select(region_ref, districts)
        boundary_wkt = chosen.get("boundary")
        if not boundary_wkt:
            raise NotFoundError(
                f"天地图候选 {chosen.get('name')!r} 没有边界几何",
                suggestions=["改用其他名称或层级"],
            )
        try:
            geometry = make_valid(wkt.loads(str(boundary_wkt)))
        except Exception as exc:
            raise SourceError(
                f"天地图边界 WKT 解析失败：{exc}",
                code="payload_schema_error",
            ) from exc
        geometry = _polygonal(geometry)
        if geometry.is_empty:
            raise SourceError("天地图边界为空", code="payload_schema_error")

        name = str(chosen.get("name") or region_ref)
        gb_code = str(chosen.get("gb") or "")
        if gb_code and not re.fullmatch(r"[0-9]{6,12}", gb_code):
            raise SourceError(
                "天地图返回的行政区划代码不合法，拒绝用于路径",
                code="payload_schema_error",
            )
        level = str(chosen.get("level") or "")
        adm_level = _ADM_BY_LEVEL.get(level, f"tianditu-level-{level or 'unknown'}")
        frame = gpd.GeoDataFrame(
            [{"name": name, "gb": gb_code, "level": level}],
            geometry=[geometry],
            crs="EPSG:4326",
        )
        precision = profile_geometry(frame)
        minx, miny, maxx, maxy = (float(value) for value in geometry.bounds)
        bbox = (minx, miny, maxx, maxy)

        feature = {
            "type": "Feature",
            "properties": {"name": name, "gb": gb_code, "level": level},
            "geometry": mapping(geometry),
        }
        boundary_payload = {"type": "FeatureCollection", "features": [feature]}
        boundary_bytes = json.dumps(
            boundary_payload, ensure_ascii=False, indent=2
        ).encode("utf-8")
        sha256 = hashlib.sha256(boundary_bytes).hexdigest()

        metadata = {
            "query": region_ref,
            "name": name,
            "gb": gb_code,
            "level": level,
            "api": API_URL,
            "boundary_format": "WKT",
            "crs_note": CRS_NOTE,
        }
        metadata_bytes = json.dumps(
            metadata, ensure_ascii=False, sort_keys=True, indent=2
        ).encode("utf-8")

        dataset_id = f"tianditu-{gb_code or 'region'}-{sha256[:12]}"
        root = Path(output_dir).expanduser() if output_dir else (
            self.dataset_root or default_home() / "datasets"
        )
        dataset_dir = root / dataset_id
        if not dataset_dir.resolve().is_relative_to(root.resolve()):
            raise SourceError(
                "dataset 路径越界，拒绝写入",
                code="unsafe_dataset_path",
            )
        dataset_dir.mkdir(parents=True, exist_ok=True)
        boundary_path = dataset_dir / "boundary.geojson"
        boundary_path.write_bytes(boundary_bytes)
        metadata_path = dataset_dir / "metadata.json"
        metadata_path.write_bytes(metadata_bytes)

        warnings = [
            "天地图为官方在线服务；使用与再分发须遵守天地图服务条款",
            CRS_NOTE,
        ]
        coarse = precision.get("max_feature_mean_segment_km")
        if coarse and coarse > 5.0:
            warnings.append(
                f"几何平均边长 {coarse} km，制图前请核对精度是否满足比例尺要求"
            )

        license_evidence = LicenseEvidence(
            name="天地图服务条款",
            url=TERMS_URL,
            attribution=ATTRIBUTION,
            commercial_use=None,
            redistribution_allowed=None,
            share_alike=None,
            source_url=API_URL,
            evidence=[
                f"天地图 v2/administrative; gb={gb_code}; level={level}",
                "参考坐标系 CGCS2000；与 WGS84 差异小于 1 m",
            ],
        )
        record = BoundaryRecord(
            source_id=SOURCE_ID,
            adm_level=adm_level,
            boundary_id=gb_code or None,
            name=name,
            license=license_evidence,
            source_url=API_URL,
            download_url=API_URL,
            sha256=sha256,
            bbox=bbox,
            feature_count=1,
            adm_unit_count=None,
            warnings=list(warnings),
        )
        provenance = FetchProvenance(
            retrieved_at=utc_now(),
            source_url=API_URL,
            download_url=API_URL,
            sha256=sha256,
            tool_version=__version__,
            parameters={"keyword": region_ref, "gb": gb_code, "level": level},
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
            checksums={
                boundary_path.name: sha256,
                metadata_path.name: hashlib.sha256(metadata_bytes).hexdigest(),
            },
            processing={
                "source": SOURCE_ID,
                "query": region_ref,
                "gb": gb_code,
                "level": level,
                "precision": precision,
                "crs_note": CRS_NOTE,
            },
            provenance=provenance,
            tool_versions={
                "geoboundary": __version__,
                "python": platform.python_version(),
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


__all__ = ["API_URL", "SOURCE_ID", "TOKEN_CONSOLE", "TOKEN_ENV", "TiandituSource"]
