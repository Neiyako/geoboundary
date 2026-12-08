"""OSM 可选 adapter（osmnx）：只接受行政边界多边形，拒绝用 centroid 代替。

解析用 Nominatim 的 geocode_to_gdf（返回多边形候选）；
取数用 features_from_place / features_from_polygon 并限定
``boundary=administrative`` 与可选 ``admin_level``，使 admin_level 可追溯。
"""

from __future__ import annotations

import hashlib
import json
import math
import platform
import re
from importlib.metadata import PackageNotFoundError, version
from pathlib import Path
from typing import Any

from shapely.geometry import GeometryCollection, MultiPolygon, Polygon, shape
from shapely.ops import unary_union

from .. import __version__
from ..cache import default_home
from ..errors import (
    AmbiguousRegionError,
    NotFoundError,
    OptionalDependencyError,
    ValidationInputError,
)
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

SOURCE_ID = "osm"
OSM_COPYRIGHT_URL = "https://www.openstreetmap.org/copyright"
ODBL_URL = "https://opendatacommons.org/licenses/odbl/1-0/"
ATTRIBUTION = "© OpenStreetMap contributors"
OSM_REF_PATTERN = re.compile(r"^(?:osm:)?([NWR])?(\d+)$", re.IGNORECASE)


class OsmSource:
    def __init__(
        self,
        *,
        osmnx_module: Any | None = None,
        dataset_root: Path | None = None,
        cache_root: Path | None = None,
    ) -> None:
        self._module = osmnx_module
        self.dataset_root = (
            Path(dataset_root) if dataset_root else default_home() / "datasets"
        )
        self.cache_root = (
            Path(cache_root) if cache_root else default_home() / "cache" / "osm"
        )
        if self._module is not None:
            _configure_cache(self._module, self.cache_root)

    @property
    def module(self) -> Any:
        if self._module is None:
            self._module = _import_osmnx()
            _configure_cache(self._module, self.cache_root)
        return self._module

    def resolve(self, query: str) -> list[RegionCandidate]:
        osmnx = self.module
        frame = osmnx.geocode_to_gdf(query, which_result=None)
        candidates: list[RegionCandidate] = []
        for _, row in frame.iterrows():
            geometry = row.get("geometry")
            if not isinstance(geometry, (Polygon, MultiPolygon)):
                continue
            if geometry.is_empty:
                continue
            element_type, osmid = _osm_identity(row)
            osm_ref = _osm_ref(element_type, osmid)
            addresstype = _row_value(row, "addresstype", "type")
            name = (
                _row_value(row, "name", "display_name")
                or f"{query} ({osm_ref})"
            )
            display_name = _row_value(row, "display_name")
            bounds = geometry.bounds
            candidates.append(
                RegionCandidate(
                    name=str(name),
                    level=str(addresstype) if addresstype else None,
                    parent=str(display_name) if display_name else None,
                    source=SOURCE_ID,
                    id=osm_ref,
                    path=f"osm:{osm_ref}",
                    bbox=(bounds[0], bounds[1], bounds[2], bounds[3]),
                    definition_note=(
                        "OSM Nominatim 返回的多边形（非 centroid）；"
                        f"addresstype={addresstype}；"
                        "admin_level 在 fetch 时从 boundary=administrative 要素读取"
                    ),
                    fetchable=True,
                    evidence=[
                        f"display_name: {display_name}",
                        f"osm: {osm_ref}",
                    ],
                )
            )
        return candidates

    def fetch(
        self,
        place: str,
        *,
        osm_ref: str | None = None,
        admin_level: str | int | None = None,
        output_dir: Path | None = None,
        normalize: bool = True,
    ) -> FetchResult:
        osmnx = self.module
        tags: dict[str, str] = {"boundary": "administrative"}
        if admin_level is not None:
            tags["admin_level"] = str(admin_level)
        frame = osmnx.features_from_place(place, tags=tags)
        rows = _select_rows(frame, osm_ref)
        if not rows:
            raise NotFoundError(
                f"OSM 未找到匹配 polygon 的行政边界：{place}"
                + (f"（{osm_ref}）" if osm_ref else ""),
                suggestions=["先调用 resolve_region 确认 OSM 候选", "放宽 admin_level"],
            )
        if len(rows) > 1:
            raise AmbiguousRegionError(
                f"OSM 查询命中 {len(rows)} 个候选，拒绝静默选择",
                candidates=[_row_payload(row, place) for row in rows],
                suggestions=["用 resolve_region 确认后传入 osm_ref"],
            )

        row = rows[0]
        geometry = _polygon_only(row.get("geometry"))
        admin = _row_value(row, "admin_level")
        warnings: list[str] = []
        if admin is None or str(admin).strip() == "":
            warnings.append(
                "OSM 要素缺少 admin_level；无法追溯行政层级，需人工核对"
            )
        if normalize:
            geometry_json, profile, notes = normalize_geometry(
                json.loads(json.dumps(geometry.__geo_interface__))
            )
            warnings.extend(notes)
        else:
            geometry_json = json.loads(json.dumps(geometry.__geo_interface__))
            profile = None
        normalized = shape(geometry_json)
        if normalized.is_empty:
            raise ValidationInputError(
                "OSM 几何修复后为空；拒绝交付空边界",
                suggestions=["换用其他 OSM 候选或 source"],
            )

        element_type, osmid = _osm_identity(row)
        resolved_ref = _osm_ref(element_type, osmid)
        if not re.fullmatch(r"[RWN][0-9]+", resolved_ref):
            raise ValidationInputError(
                "OSM 返回的要素 ID 不合法，拒绝用于路径",
                suggestions=["换一个 OSM 候选或改用其他 source"],
            )
        name = str(_row_value(row, "name", "display_name") or place)
        payload = {
            "type": "FeatureCollection",
            "features": [
                {
                    "type": "Feature",
                    "properties": {
                        "name": name,
                        "osm_ref": resolved_ref,
                        "admin_level": None if admin is None else str(admin),
                        "place_query": place,
                    },
                    "geometry": geometry_json,
                }
            ],
        }
        encoded = json.dumps(payload, ensure_ascii=False, sort_keys=True).encode("utf-8")
        sha256 = hashlib.sha256(encoded).hexdigest()
        dataset_id = f"osm-{resolved_ref}-{sha256[:12]}"
        root = Path(output_dir).expanduser() if output_dir else self.dataset_root
        dataset_dir = root / dataset_id
        if not dataset_dir.resolve().is_relative_to(root.resolve()):
            raise ValidationInputError(
                "dataset 路径越界，拒绝写入",
                suggestions=["检查 output_dir 与 OSM 要素 ID"],
            )
        dataset_dir.mkdir(parents=True, exist_ok=True)
        boundary_path = dataset_dir / "boundary.geojson"
        boundary_path.write_bytes(encoded)
        manifest_path = dataset_dir / "manifest.json"

        source_url = f"https://www.openstreetmap.org/{element_type}/{osmid}"
        license_evidence = _license_evidence()
        record = BoundaryRecord(
            source_id=SOURCE_ID,
            iso3=None,
            iso2=None,
            adm_level=(
                f"admin_level={admin}" if admin is not None else "administrative"
            ),
            boundary_id=resolved_ref,
            name=name,
            parent=None,
            license=license_evidence,
            source_url=source_url,
            download_url="https://overpass-api.de/api/interpreter",
            sha256=sha256,
            bbox=normalized.bounds,
            feature_count=1,
            adm_unit_count=None,
            warnings=warnings,
        )
        provenance = FetchProvenance(
            retrieved_at=utc_now(),
            release=None,
            snapshot_id=None,
            source_url=source_url,
            download_url="https://overpass-api.de/api/interpreter",
            sha256=sha256,
            tool_version=__version__,
            parameters={
                "place": place,
                "osm_ref": resolved_ref,
                "admin_level": None if admin is None else str(admin),
                "hash_scope": "normalized_local_geojson",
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
                    bbox=normalized.bounds,
                )
            ],
            sources=[record],
            licenses=[license_evidence],
            checksums={boundary_path.name: sha256},
            processing={
                "place": place,
                "osm_ref": resolved_ref,
                "admin_level": None if admin is None else str(admin),
                "geometry": profile.model_dump(mode="json") if profile else None,
            },
            provenance=provenance,
            tool_versions={
                "geoboundary": __version__,
                "osmnx": _package_version("osmnx"),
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


def parse_osm_ref(value: str | None) -> str | None:
    if not value:
        return None
    match = OSM_REF_PATTERN.match(value.strip())
    if match is None:
        raise ValidationInputError(
            f"OSM 引用格式应为 R123/W123/N123，收到 {value!r}",
            suggestions=["使用 resolve_region 返回的 osm_* id"],
        )
    prefix = (match.group(1) or "R").upper()
    return f"{prefix}{match.group(2)}"


def _import_osmnx() -> Any:
    try:
        import osmnx
    except ImportError as exc:
        raise OptionalDependencyError(
            "osmnx 未安装，无法查询 OSM 行政边界",
            recoverable=True,
            suggestions=["uv sync --extra osm", "改用 geoboundaries/naturalearth"],
        ) from exc
    return osmnx


def _configure_cache(module: Any, root: Path) -> None:
    """把 osmnx 的默认 ./cache 改到 GeoBoundary 缓存目录，避免污染工作目录。"""
    settings = getattr(module, "settings", None)
    if settings is None:
        return
    try:
        root.mkdir(parents=True, exist_ok=True)
        settings.use_cache = True
        settings.cache_folder = str(root)
    except Exception:
        return


def _select_rows(frame: Any, osm_ref: str | None) -> list[Any]:
    rows: list[Any] = []
    wanted = parse_osm_ref(osm_ref) if osm_ref else None
    for _, row in frame.iterrows():
        geometry = row.get("geometry")
        if not isinstance(geometry, (Polygon, MultiPolygon)):
            continue
        if geometry.is_empty:
            continue
        if wanted is not None:
            element_type, osmid = _osm_identity(row)
            if _osm_ref(element_type, osmid) != wanted:
                continue
        rows.append(row)
    return rows


def _row_payload(row: Any, place: str) -> dict[str, Any]:
    element_type, osmid = _osm_identity(row)
    osm_ref = _osm_ref(element_type, osmid)
    admin = _row_value(row, "admin_level")
    return {
        "name": str(_row_value(row, "name", "display_name") or place),
        "id": osm_ref,
        "path": f"osm:{osm_ref}",
        "level": f"admin_level={admin}" if admin is not None else "administrative",
        "source": SOURCE_ID,
    }


def _osm_ref(element_type: Any, osmid: Any) -> str:
    prefix = {"node": "N", "way": "W", "relation": "R"}.get(
        str(element_type).lower(), "R"
    )
    return f"{prefix}{osmid}"


def _osm_identity(row: Any) -> tuple[Any, Any]:
    """兼容 geocode_to_gdf 的 osm_id 列与 features_from_place 的 (element, id) 索引。"""
    element_type = _row_value(row, "element_type", "osm_type")
    osmid = _row_value(row, "osmid", "osm_id")
    if osmid is None:
        index = getattr(row, "name", None)
        if isinstance(index, tuple) and len(index) == 2:
            element_type = element_type or index[0]
            osmid = index[1]
    return element_type or "relation", osmid


def _row_value(row: Any, *names: str) -> Any:
    for name in names:
        value = row.get(name)
        if value is None:
            continue
        if isinstance(value, float) and math.isnan(value):
            continue
        return value
    return None


def _polygon_only(geometry: Any) -> Polygon | MultiPolygon:
    if isinstance(geometry, (Polygon, MultiPolygon)):
        return geometry
    if isinstance(geometry, GeometryCollection):
        parts = [
            part
            for part in geometry.geoms
            if isinstance(part, (Polygon, MultiPolygon)) and not part.is_empty
        ]
        if parts:
            merged = unary_union(parts)
            if isinstance(merged, (Polygon, MultiPolygon)):
                return merged
    raise ValidationInputError(
        f"OSM 结果为 {type(geometry).__name__}，不是多边形；"
        "拒绝用 centroid 或点代替边界",
        suggestions=["换用 admin_level 更具体的候选", "改用 geoBoundaries/Natural Earth"],
    )


def _license_evidence() -> LicenseEvidence:
    return LicenseEvidence(
        name="Open Database License (ODbL) 1.0",
        url=ODBL_URL,
        attribution=ATTRIBUTION,
        commercial_use=True,
        redistribution_allowed=True,
        share_alike=True,
        must_indicate_changes=True,
        special_use=True,
        source_url=OSM_COPYRIGHT_URL,
        verified_at=utc_now(),
        evidence=[
            f"copyright: {OSM_COPYRIGHT_URL}",
            f"license: {ODBL_URL}",
            "OSM 数据以 ODbL 1.0 提供：派生数据库需相同许可发布并署名",
        ],
    )


def _package_version(name: str) -> str:
    try:
        return version(name)
    except PackageNotFoundError:
        return "not-installed"


__all__ = ["ATTRIBUTION", "SOURCE_ID", "OsmSource", "parse_osm_ref"]
