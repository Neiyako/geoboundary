"""轻量 Python SDK：把 resolve/fetch/validate/export 串成面向对象接口。

设计约束（与 MCP 层保持一致）：
- ``resolve`` 返回全部候选，绝不静默选择；歧义必须由调用方显式确认。
- ``fetch`` 只接受一个 Region（或单元素列表）；多候选直接抛 AmbiguousRegionError。
- 适配器可注入；未注入的适配器按需创建，``close()`` 只关闭本实例创建的适配器。
- 异步方法统一通过 ``asyncio.to_thread`` 执行，不阻塞事件循环。

重实现（resolve_region/assess_dataset/export_boundary）全部延迟导入，
避免仅导入 SDK 时加载 geopandas/httpx 等重依赖。
"""

from __future__ import annotations

import asyncio
import re
import threading
from collections.abc import Sequence
from pathlib import Path
from typing import TYPE_CHECKING, Any

from .errors import AmbiguousRegionError, GeoBoundaryError, ValidationInputError
from .models import FetchResult, QualityReport, RegionCandidate

if TYPE_CHECKING:
    import geopandas as gpd

    from .export import ExportResult
    from .models import BoundaryRecord, FetchProvenance, NaturalRegionRegistry
    from .sources.cgaz import CgazSource
    from .sources.geoboundaries import Catalog, GeoBoundariesSource
    from .sources.naturalearth import NaturalEarthSource
    from .sources.osm import OsmSource
    from .sources.wkls import WklsSource

_KNOWN_SOURCES = frozenset(
    {"geoboundaries", "naturalearth", "wkls", "osm", "cgaz", "tianditu"}
)
_SOURCE_ALIASES = {"overture": "wkls", "overture-wkls": "wkls"}
_ISO3_TAIL = re.compile(r"([A-Za-z]{3})")


class Region:
    """单个区域候选的不可变视图；保留原始 RegionCandidate 以便回传解析层。"""

    __slots__ = ("_candidate",)

    def __init__(self, candidate: RegionCandidate) -> None:
        if not isinstance(candidate, RegionCandidate):
            raise TypeError(
                f"Region 需要 RegionCandidate，收到 {type(candidate).__name__}"
            )
        self._candidate = candidate

    @classmethod
    def from_candidate(cls, candidate: RegionCandidate) -> Region:
        """从 models.RegionCandidate 构造 Region。"""
        return cls(candidate)

    def to_candidate(self) -> RegionCandidate:
        """返回底层 RegionCandidate（frozen model，可安全共享）。"""
        return self._candidate

    @property
    def name(self) -> str:
        return self._candidate.name

    @property
    def iso3(self) -> str | None:
        return self._candidate.iso3

    @property
    def level(self) -> str | None:
        return self._candidate.level

    @property
    def source(self) -> str:
        return self._candidate.source

    @property
    def fetchable(self) -> bool:
        return self._candidate.fetchable

    @property
    def path(self) -> str | None:
        return self._candidate.path

    @property
    def id(self) -> str | None:
        return self._candidate.id

    @property
    def bbox(self) -> tuple[float, float, float, float] | None:
        return self._candidate.bbox

    def __eq__(self, other: object) -> bool:
        return isinstance(other, Region) and self._candidate == other._candidate

    def __hash__(self) -> int:
        return hash(
            (
                self._candidate.source,
                self._candidate.id,
                self._candidate.path,
                self._candidate.name,
                self._candidate.iso3,
                self._candidate.level,
            )
        )

    def __repr__(self) -> str:
        return (
            f"Region(name={self.name!r}, iso3={self.iso3!r}, "
            f"source={self.source!r}, level={self.level!r})"
        )


class BoundaryDataset:
    """FetchResult 的薄封装：属性直接映射，验收/导出/读取复用真实实现。"""

    __slots__ = ("_result",)

    def __init__(self, result: FetchResult) -> None:
        if not isinstance(result, FetchResult):
            raise TypeError(f"BoundaryDataset 需要 FetchResult，收到 {type(result).__name__}")
        self._result = result

    @property
    def fetch_result(self) -> FetchResult:
        return self._result

    @property
    def dataset_path(self) -> str:
        return self._result.dataset_path

    @property
    def manifest_path(self) -> str:
        return self._result.manifest_path

    @property
    def dataset_id(self) -> str:
        return self._result.dataset_id

    @property
    def boundary(self) -> BoundaryRecord:
        return self._result.boundary

    @property
    def provenance(self) -> FetchProvenance:
        return self._result.provenance

    @property
    def warnings(self) -> list[str]:
        return list(self._result.warnings)

    def validate(self, **kwargs: Any) -> QualityReport:
        """调用 assess.assess_dataset；kwargs 透传 profile/reference_path 等。"""
        from .assess import assess_dataset

        return assess_dataset(self.dataset_path, **kwargs)

    def export(self, output_path: str | Path, **kwargs: Any) -> ExportResult:
        """调用 export.export_boundary 导出本数据集（默认 GeoPackage）。"""
        from .export import export_boundary

        return export_boundary([self.dataset_path], output_path, **kwargs)

    def load_frame(self) -> gpd.GeoDataFrame:
        """读取边界文件为 GeoDataFrame。"""
        import geopandas as gpd

        return gpd.read_file(self.dataset_path)

    def __repr__(self) -> str:
        return (
            f"BoundaryDataset(dataset_id={self.dataset_id!r}, "
            f"dataset_path={self.dataset_path!r})"
        )


class GeoBoundary:
    """边界数据组合层 SDK；适配器可注入，未注入者按需创建并由本实例持有。"""

    def __init__(
        self,
        *,
        geoboundaries: GeoBoundariesSource | None = None,
        naturalearth: NaturalEarthSource | None = None,
        wkls: WklsSource | None = None,
        osm: OsmSource | None = None,
        cgaz: CgazSource | None = None,
        dataset_root: str | Path | None = None,
        catalog: Catalog | None = None,
        natural_regions: NaturalRegionRegistry | None = None,
    ) -> None:
        self.dataset_root = (
            Path(dataset_root).expanduser() if dataset_root is not None else None
        )
        self._adapters: dict[str, Any] = {}
        for source_id, adapter in (
            ("geoboundaries", geoboundaries),
            ("naturalearth", naturalearth),
            ("wkls", wkls),
            ("osm", osm),
            ("cgaz", cgaz),
        ):
            if adapter is not None:
                self._adapters[source_id] = adapter
        self._owned: set[str] = set()
        self._catalog = catalog
        self._natural_regions = natural_regions
        self._lock = threading.Lock()

    # -- 资源管理 ---------------------------------------------------------

    def __enter__(self) -> GeoBoundary:
        return self

    def __exit__(self, *_: object) -> None:
        self.close()

    def close(self) -> None:
        """关闭本实例创建的适配器；注入的适配器由调用方自行管理。"""
        with self._lock:
            for source_id in sorted(self._owned):
                adapter = self._adapters.pop(source_id, None)
                closer = getattr(adapter, "close", None)
                if callable(closer):
                    closer()
            self._owned.clear()

    # -- 同步 API ---------------------------------------------------------

    def resolve(
        self,
        query: str,
        level_hint: str | None = None,
        country_hint: str | None = None,
    ) -> list[Region]:
        """解析区域并返回全部候选（可能为空），绝不替调用方选择。

        wkls/osm 仅在显式注入对应适配器时参与解析，避免可选依赖产生隐式网络访问。
        geoboundaries catalog 不可用时退化为 pycountry + 自然区域候选。
        """
        from .resolve import resolve_region

        wkls = self._adapters.get("wkls")
        osm = self._adapters.get("osm")
        result = resolve_region(
            query,
            catalog=self._catalog_for_resolve(),
            level_hint=level_hint,
            country_hint=country_hint,
            natural_regions=self._natural_regions,
            wkls=wkls,
            osm=osm,
            include_wkls=wkls is not None,
            include_osm=osm is not None,
        )
        return [Region.from_candidate(candidate) for candidate in result.candidates]

    def fetch(
        self,
        region: Region | RegionCandidate | Sequence[Region | RegionCandidate],
        source: str = "geoboundaries",
        level: str = "ADM1",
        variant: str = "simplified",
        scale: str = "10m",
        bbox: Sequence[float] | None = None,
        output_dir: str | Path | None = None,
        osm_ref: str | None = None,
        admin_level: str | None = None,
    ) -> BoundaryDataset:
        """按来源获取单个区域的边界；多候选或空列表直接拒绝。"""
        candidate = _single_candidate(region)
        source_id = _normalize_source_id(source)
        if source_id == "geoboundaries" and bbox is not None:
            raise ValidationInputError(
                "geoBoundaries 不支持 bbox 裁剪；请改用 source='naturalearth'",
            )
        if source_id == "cgaz" and bbox is not None:
            raise ValidationInputError(
                "CGAZ 不支持 bbox 裁剪；请改用 source='naturalearth'",
            )
        if source_id == "osm" and bbox is not None:
            raise ValidationInputError(
                "OSM 不支持 bbox 裁剪；请改用 source='naturalearth'",
            )
        if source_id == "naturalearth" and variant != "simplified":
            raise ValidationInputError(
                "Natural Earth 不使用 variant；请改用 scale=10m/50m/110m",
            )
        if source_id == "tianditu" and bbox is not None:
            raise ValidationInputError(
                "天地图按行政区名称获取，不支持 bbox 裁剪",
            )
        destination = (
            Path(output_dir).expanduser() if output_dir is not None else None
        )
        adapter = self._adapter(source_id)

        if source_id == "geoboundaries":
            result = adapter.fetch(
                _require_iso3(candidate),
                level,
                variant=variant,
                output_dir=destination,
            )
        elif source_id == "naturalearth":
            result = adapter.fetch(
                _require_iso3(candidate),
                level,
                scale=scale,
                bbox=bbox,
                output_dir=destination,
            )
        elif source_id == "wkls":
            reference = candidate.path or candidate.id
            if not reference:
                raise ValidationInputError(
                    "wkls 候选缺少 id/path，无法按 id 获取几何",
                    suggestions=["先调用 resolve() 确认 wkls 候选"],
                )
            result = adapter.fetch(reference, output_dir=destination)
        elif source_id == "osm":
            result = adapter.fetch(
                candidate.name,
                osm_ref=osm_ref or candidate.id,
                admin_level=admin_level,
                output_dir=destination,
            )
        elif source_id == "tianditu":
            result = adapter.fetch(candidate.name, output_dir=destination)
        else:  # cgaz：全球复合数据，region 只用于满足统一签名
            result = adapter.fetch(level, output_dir=destination)
        return BoundaryDataset(result)

    def validate(
        self,
        path_or_dataset: str | Path | BoundaryDataset,
        **kwargs: Any,
    ) -> QualityReport:
        """验收数据集；kwargs 透传 assess.assess_dataset。"""
        from .assess import assess_dataset

        return assess_dataset(_dataset_path(path_or_dataset), **kwargs)

    def export(
        self,
        dataset: BoundaryDataset
        | str
        | Path
        | Sequence[BoundaryDataset | str | Path],
        output_path: str | Path,
        **kwargs: Any,
    ) -> ExportResult:
        """导出数据集（可传多个数据集合并）；kwargs 透传 export.export_boundary。"""
        from .export import export_boundary

        return export_boundary(_dataset_paths(dataset), output_path, **kwargs)

    # -- 异步 API（线程池执行，不阻塞事件循环） ---------------------------

    async def aresolve(
        self,
        query: str,
        level_hint: str | None = None,
        country_hint: str | None = None,
    ) -> list[Region]:
        return await asyncio.to_thread(
            self.resolve,
            query,
            level_hint=level_hint,
            country_hint=country_hint,
        )

    async def afetch(
        self,
        region: Region | RegionCandidate | Sequence[Region | RegionCandidate],
        source: str = "geoboundaries",
        level: str = "ADM1",
        variant: str = "simplified",
        scale: str = "10m",
        bbox: Sequence[float] | None = None,
        output_dir: str | Path | None = None,
        osm_ref: str | None = None,
        admin_level: str | None = None,
    ) -> BoundaryDataset:
        return await asyncio.to_thread(
            self.fetch,
            region,
            source=source,
            level=level,
            variant=variant,
            scale=scale,
            bbox=bbox,
            output_dir=output_dir,
            osm_ref=osm_ref,
            admin_level=admin_level,
        )

    async def avalidate(
        self,
        path_or_dataset: str | Path | BoundaryDataset,
        **kwargs: Any,
    ) -> QualityReport:
        return await asyncio.to_thread(self.validate, path_or_dataset, **kwargs)

    async def aexport(
        self,
        dataset: BoundaryDataset
        | str
        | Path
        | Sequence[BoundaryDataset | str | Path],
        output_path: str | Path,
        **kwargs: Any,
    ) -> ExportResult:
        return await asyncio.to_thread(self.export, dataset, output_path, **kwargs)

    # -- 内部实现 ---------------------------------------------------------

    def _adapter(self, source_id: str) -> Any:
        with self._lock:
            adapter = self._adapters.get(source_id)
            if adapter is None:
                adapter = _create_adapter(source_id, self.dataset_root)
                self._adapters[source_id] = adapter
                self._owned.add(source_id)
            return adapter

    def _catalog_for_resolve(self) -> Catalog | None:
        if self._catalog is not None:
            return self._catalog
        adapter = self._adapters.get("geoboundaries")
        if adapter is None:
            adapter = self._adapter("geoboundaries")
        catalog_fn = getattr(adapter, "catalog", None)
        if not callable(catalog_fn):
            return None
        try:
            return catalog_fn()
        except GeoBoundaryError:
            # catalog 不可用时仍可用 pycountry/自然区域候选，与 MCP 层行为一致。
            return None


def _create_adapter(source_id: str, dataset_root: Path | None) -> Any:
    if source_id == "geoboundaries":
        from .sources.geoboundaries import GeoBoundariesSource

        return GeoBoundariesSource(dataset_root=dataset_root)
    if source_id == "naturalearth":
        from .sources.naturalearth import NaturalEarthSource

        return NaturalEarthSource(dataset_root=dataset_root)
    if source_id == "wkls":
        from .sources.wkls import WklsSource

        return WklsSource(dataset_root=dataset_root)
    if source_id == "osm":
        from .sources.osm import OsmSource

        return OsmSource(dataset_root=dataset_root)
    if source_id == "tianditu":
        from .sources.tianditu import TiandituSource

        return TiandituSource(dataset_root=dataset_root)
    from .sources.cgaz import CgazSource

    return CgazSource(dataset_root=dataset_root)


def _normalize_source_id(value: str) -> str:
    normalized = value.strip().lower()
    normalized = _SOURCE_ALIASES.get(normalized, normalized)
    if normalized not in _KNOWN_SOURCES:
        raise ValidationInputError(
            f"未知数据源 {value!r}",
            suggestions=["可选：" + ", ".join(sorted(_KNOWN_SOURCES))],
        )
    return normalized


def _single_candidate(region: object) -> RegionCandidate:
    if isinstance(region, Region):
        return region.to_candidate()
    if isinstance(region, RegionCandidate):
        return region
    if isinstance(region, Sequence) and not isinstance(region, (str, bytes)):
        items = list(region)
        if len(items) > 1:
            raise AmbiguousRegionError(
                f"fetch 只接受单个区域，收到 {len(items)} 个候选；请先确认一个",
                candidates=[
                    _single_candidate(item).model_dump(mode="json") for item in items
                ],
                suggestions=["让用户从 resolve() 的候选列表中选择一个 Region 再 fetch"],
            )
        if not items:
            raise ValidationInputError(
                "fetch 需要至少一个 Region",
                suggestions=["先调用 resolve() 获取候选"],
            )
        return _single_candidate(items[0])
    raise ValidationInputError(
        f"不支持的 region 类型 {type(region).__name__}；需要 Region 或单元素候选列表",
        suggestions=["使用 resolve() 的返回值"],
    )


def _require_iso3(candidate: RegionCandidate) -> str:
    if candidate.iso3:
        return candidate.iso3
    for value in (candidate.id, candidate.path):
        if not value:
            continue
        match = _ISO3_TAIL.fullmatch(value.rsplit("/", 1)[-1].strip())
        if match is not None:
            return match.group(1).upper()
    raise ValidationInputError(
        f"候选 {candidate.name!r} 缺少 ISO3，无法按国家获取",
        suggestions=["使用 resolve() 返回的 geoboundaries/naturalearth 候选"],
    )


def _dataset_path(value: object) -> str | Path:
    if isinstance(value, BoundaryDataset):
        return value.dataset_path
    if isinstance(value, (str, Path)):
        return value
    raise ValidationInputError(
        f"不支持的 dataset 类型 {type(value).__name__}；需要 BoundaryDataset 或路径",
        suggestions=["使用 fetch() 的返回值或本地数据集路径"],
    )


def _dataset_paths(dataset: object) -> list[str | Path]:
    if isinstance(dataset, (BoundaryDataset, str, Path)):
        return [_dataset_path(dataset)]
    if isinstance(dataset, Sequence) and not isinstance(dataset, (str, bytes)):
        paths = [_dataset_path(item) for item in dataset]
        if not paths:
            raise ValidationInputError(
                "export 需要至少一个数据集",
                suggestions=["先调用 fetch() 获取数据集"],
            )
        return paths
    raise ValidationInputError(
        f"不支持的 dataset 类型 {type(dataset).__name__}；需要 BoundaryDataset 或路径",
        suggestions=["使用 fetch() 的返回值或本地数据集路径"],
    )


__all__ = ["BoundaryDataset", "GeoBoundary", "Region"]
