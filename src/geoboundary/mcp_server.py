"""MCP server：区域解析、边界获取（含异步 job）、质量验收与导出。"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from mcp.server.mcpserver import MCPServer

from . import __version__
from .assess import assess_dataset
from .errors import GeoBoundaryError, ValidationInputError
from .export import export_boundary as _export_boundary
from .jobs import (
    JobResult,
    JobRunner,
    JobStore,
    default_jobs_path,
)
from .models import NaturalRegionRegistry, SourceRegistry
from .natural_regions import load_natural_regions
from .registry import find_source, load_registry
from .resolve import resolve_region as _resolve_region
from .sources.cgaz import CgazSource, normalize_cgaz_adm
from .sources.geoboundaries import (
    GeoBoundariesSource,
    normalize_adm,
    normalize_iso3,
)
from .sources.naturalearth import NaturalEarthSource
from .sources.osm import OsmSource
from .sources.tianditu import TiandituSource
from .sources.wkls import WklsSource

_CGAZ_GLOBAL_REFS = frozenset({"global", "all", "world", "*"})


def build_server(
    *,
    source: GeoBoundariesSource | None = None,
    naturalearth: NaturalEarthSource | None = None,
    wkls: WklsSource | None = None,
    osm: OsmSource | None = None,
    cgaz: CgazSource | None = None,
    registry: SourceRegistry | None = None,
    natural_regions: NaturalRegionRegistry | None = None,
    jobs: JobStore | None = None,
    runner: JobRunner | None = None,
    job_workers: int = 4,
) -> MCPServer:
    active_registry = registry or load_registry()
    active_natural_regions = natural_regions or load_natural_regions()
    adapters: dict[str, Any] = {}
    if source is not None:
        adapters["geoboundaries"] = source
    if naturalearth is not None:
        adapters["naturalearth"] = naturalearth
    if wkls is not None:
        adapters["wkls"] = wkls
    if osm is not None:
        adapters["osm"] = osm
    if cgaz is not None:
        adapters["cgaz"] = cgaz

    job_state: dict[str, Any] = {
        "store": runner.store if runner is not None else jobs,
        "runner": runner,
    }

    def job_store() -> JobStore:
        store = job_state.get("store")
        if store is None:
            store = JobStore(default_jobs_path())
            store.recover_interrupted()
            job_state["store"] = store
        return store

    def job_runner() -> JobRunner:
        active = job_state.get("runner")
        if active is None:
            active = JobRunner(job_store(), max_workers=job_workers)
            job_state["runner"] = active
        return active

    def adapter_for(source_id: str) -> Any:
        source_id = _normalize_source_id(source_id)
        if source_id not in adapters:
            if source_id == "geoboundaries":
                adapters[source_id] = GeoBoundariesSource()
            elif source_id == "naturalearth":
                adapters[source_id] = NaturalEarthSource()
            elif source_id == "wkls":
                adapters[source_id] = WklsSource()
            elif source_id == "osm":
                adapters[source_id] = OsmSource()
            elif source_id == "cgaz":
                adapters[source_id] = CgazSource()
            elif source_id == "tianditu":
                adapters[source_id] = TiandituSource()
            else:
                raise ValidationInputError(
                    f"未知数据源 {source_id!r}",
                    suggestions=[
                        "可选："
                        + ", ".join(item.id for item in active_registry.sources)
                    ],
                )
        return adapters[source_id]

    def fetch_parameters(
        region_ref: str,
        level: str,
        variant: str,
        source: str,
        scale: str,
        bbox: list[float] | None,
        output_dir: str | None,
        osm_ref: str | None,
        admin_level: str | None,
    ) -> dict[str, Any]:
        source_id = _normalize_source_id(source)
        entry = find_source(active_registry, source_id)
        if entry is None:
            raise ValidationInputError(
                f"未知数据源 {source!r}",
                suggestions=[
                    "可选：" + ", ".join(item.id for item in active_registry.sources)
                ],
            )
        if entry.status != "active":
            raise ValidationInputError(
                f"数据源 {source_id!r} 当前状态为 {entry.status!r}，不可用于获取",
            )
        parameters: dict[str, Any] = {
            "source_id": source_id,
            "region_ref": region_ref,
            "level": level,
            "variant": variant,
            "scale": scale,
            "bbox": bbox,
            "output_dir": output_dir,
            "osm_ref": osm_ref,
            "admin_level": admin_level,
        }
        if source_id == "cgaz":
            if region_ref.strip().lower() not in _CGAZ_GLOBAL_REFS:
                raise ValidationInputError(
                    "CGAZ 是全球复合数据，不能按国家/地区裁剪",
                    suggestions=[
                        "region_ref 使用 global，用 level=ADM0/ADM1/ADM2 选择层级",
                        "需要单个国家时改用 source='geoboundaries'",
                    ],
                )
            if bbox is not None:
                raise ValidationInputError(
                    "CGAZ 不支持 bbox 裁剪；请改用 source='naturalearth'",
                )
            parameters["adm"] = normalize_cgaz_adm(level)
        elif source_id == "naturalearth":
            if variant != "simplified":
                raise ValidationInputError(
                    "Natural Earth 不使用 variant；请改用 scale=10m/50m/110m",
                )
        elif source_id == "geoboundaries" and bbox is not None:
            raise ValidationInputError(
                "geoBoundaries 不支持 bbox 裁剪；请改用 source='naturalearth'",
            )
        elif source_id == "tianditu" and bbox is not None:
            raise ValidationInputError(
                "天地图按行政区名称获取，不支持 bbox 裁剪",
            )
        elif source_id == "osm" and bbox is not None:
            raise ValidationInputError(
                "OSM 不支持 bbox 裁剪；请改用 source='naturalearth'",
            )
        return parameters

    def run_fetch(
        parameters: dict[str, Any],
        progress: Any = None,
        is_cancelled: Any = None,
    ) -> dict[str, Any]:
        source_id = str(parameters["source_id"])
        adapter = adapter_for(source_id)
        destination = (
            Path(str(parameters["output_dir"])).expanduser()
            if parameters.get("output_dir")
            else None
        )
        if source_id == "cgaz":
            result = adapter.fetch(
                str(parameters["adm"]),
                output_dir=destination,
                progress=progress,
                is_cancelled=is_cancelled,
            )
        elif source_id == "wkls":
            result = adapter.fetch(
                str(parameters["region_ref"]),
                output_dir=destination,
            )
        elif source_id == "osm":
            result = adapter.fetch(
                str(parameters["region_ref"]),
                osm_ref=parameters.get("osm_ref"),
                admin_level=parameters.get("admin_level"),
                output_dir=destination,
            )
        elif source_id == "tianditu":
            result = adapter.fetch(
                str(parameters["region_ref"]),
                output_dir=destination,
            )
        else:
            iso3, adm = _parse_region_ref(
                str(parameters["region_ref"]), str(parameters["level"])
            )
            if source_id == "naturalearth":
                result = adapter.fetch(
                    iso3,
                    adm,
                    scale=str(parameters.get("scale") or "10m"),
                    bbox=parameters.get("bbox"),
                    output_dir=destination,
                )
            else:
                result = adapter.fetch(
                    iso3,
                    adm,
                    variant=str(parameters.get("variant") or "simplified"),
                    output_dir=destination,
                )
        return result.model_dump(mode="json")

    server = MCPServer(
        name="geoboundary",
        version=__version__,
        instructions=(
            "边界数据组合层。先 resolve_region 确认区域（歧义时让用户选择），"
            "再 fetch_boundary 选择来源获取；CGAZ 或 background=true 会返回 job_id，"
            "用 get_job_status 轮询、cancel_job 取消。随后用 validate_boundary 验收，"
            "最后 export_boundary 导出。自然区域只返回策展定义，不生成多边形；"
            "许可未知或 not_run 不得视为允许/通过。"
        ),
    )

    @server.tool()
    def resolve_region(
        query: str,
        level_hint: str | None = None,
        country_hint: str | None = None,
        include_wkls: bool = True,
        include_osm: bool = False,
    ) -> dict[str, Any]:
        """解析国家/省/市/自然区域；歧义时返回候选，不静默选择。"""
        catalog_warning: str | None = None
        try:
            catalog = adapter_for("geoboundaries").catalog()
        except GeoBoundaryError as exc:
            catalog = None
            catalog_warning = (
                f"geoBoundaries catalog 不可用，已跳过该来源：{exc.message}"
            )
        try:
            result = _resolve_region(
                query,
                catalog=catalog,
                level_hint=level_hint,
                country_hint=country_hint,
                natural_regions=active_natural_regions,
                wkls=adapter_for("wkls") if include_wkls else None,
                osm=adapter_for("osm") if include_osm else None,
                include_wkls=include_wkls,
                include_osm=include_osm,
            )
        except GeoBoundaryError as exc:
            return _error_payload(exc)
        except Exception as exc:
            return _internal_error_payload(exc)
        if catalog_warning:
            result = result.model_copy(
                update={"warnings": [catalog_warning, *result.warnings]}
            )
        return result.model_dump(mode="json")

    @server.tool()
    def fetch_boundary(
        region_ref: str,
        level: str = "ADM1",
        variant: str = "simplified",
        source: str = "geoboundaries",
        scale: str = "10m",
        bbox: list[float] | None = None,
        output_dir: str | None = None,
        osm_ref: str | None = None,
        admin_level: str | None = None,
        background: bool = False,
    ) -> dict[str, Any]:
        """按来源获取边界；CGAZ 或 background=true 时返回 job_id，用 get_job_status 轮询。"""
        try:
            parameters = fetch_parameters(
                region_ref,
                level,
                variant,
                source,
                scale,
                bbox,
                output_dir,
                osm_ref,
                admin_level,
            )
            use_job = background or parameters["source_id"] == "cgaz"
            if use_job:
                record = job_runner().submit(run_fetch, parameters)
                return {
                    "status": "accepted",
                    "job_id": record.job_id,
                    "poll_with": "get_job_status",
                    "message": (
                        "获取已提交为后台作业；用 get_job_status(job_id) 查询进度与结果，"
                        "取消用 cancel_job(job_id)"
                    ),
                }
            result = run_fetch(parameters)
        except GeoBoundaryError as exc:
            return _error_payload(exc)
        except Exception as exc:  # 未映射异常也必须返回结构化错误
            return _internal_error_payload(exc)
        return {"status": "ok", **result}

    @server.tool()
    def get_job_status(job_id: str) -> dict[str, Any]:
        """查询后台获取作业的状态、进度、结果或结构化错误。"""
        try:
            record = job_store().get(job_id)
        except GeoBoundaryError as exc:
            return _error_payload(exc)
        except Exception as exc:
            return _internal_error_payload(exc)
        job = JobResult.from_record(record)
        return {"status": "ok", "job": job.model_dump(mode="json")}

    @server.tool()
    def cancel_job(job_id: str) -> dict[str, Any]:
        """请求取消后台作业；已结束的作业保持终态，不会被降级。"""
        try:
            active = job_state.get("runner")
            record = (
                active.cancel(job_id)
                if active is not None
                else job_store().cancel(job_id)
            )
        except GeoBoundaryError as exc:
            return _error_payload(exc)
        except Exception as exc:
            return _internal_error_payload(exc)
        job = JobResult.from_record(record)
        return {"status": "ok", "job": job.model_dump(mode="json")}

    @server.tool()
    def validate_boundary(
        dataset_path: str,
        profile: str | None = None,
        reference_path: str | None = None,
        expected_units: list[str] | None = None,
        expected_count: int | None = None,
        replay: bool | None = None,
        name_column: str | None = None,
        id_column: str | None = None,
        target_crs: str = "EPSG:6933",
        min_iou: float = 0.9,
    ) -> dict[str, Any]:
        """质量报告；可选覆盖完整性、跨源逐单元对比与离线重放。"""
        try:
            report = assess_dataset(
                dataset_path,
                profile=profile,
                reference_path=reference_path,
                expected_units=expected_units,
                expected_count=expected_count,
                replay=replay,
                name_column=name_column,
                id_column=id_column,
                target_crs=target_crs,
                min_iou=min_iou,
            )
        except GeoBoundaryError as exc:
            return _error_payload(exc)
        except Exception as exc:
            return _internal_error_payload(exc)
        return {"status": "ok", "report": report.model_dump(mode="json")}

    @server.tool()
    def export_boundary(
        output_path: str,
        dataset_path: str | None = None,
        dataset_paths: list[str] | None = None,
        output_format: str = "gpkg",
        layer: str | None = None,
        target_crs: str | None = None,
        confirm_unknown_license: bool = False,
        overwrite: bool = False,
    ) -> dict[str, Any]:
        """导出 GPKG/GeoParquet/GeoJSON；许可未知或被禁止时阻断，除非显式确认。"""
        try:
            paths: list[str] = list(dataset_paths or [])
            if dataset_path:
                paths.insert(0, dataset_path)
            result = _export_boundary(
                paths,
                output_path,
                output_format=output_format,
                layer=layer,
                target_crs=target_crs,
                confirm_unknown_license=confirm_unknown_license,
                overwrite=overwrite,
            )
        except GeoBoundaryError as exc:
            return _error_payload(exc)
        except Exception as exc:
            return _internal_error_payload(exc)
        return {"status": "ok", **result.model_dump(mode="json")}

    @server.resource(
        "geoboundary://sources",
        name="boundary_sources",
        title="Boundary data sources",
        mime_type="application/json",
    )
    def boundary_sources() -> str:
        """返回数据集级 source registry（geoBoundaries / Natural Earth / wkls / OSM / CGAZ）。"""
        return json.dumps(
            active_registry.model_dump(mode="json"),
            ensure_ascii=False,
            indent=2,
        )

    @server.resource(
        "geoboundary://natural-regions",
        name="natural_regions",
        title="Curated natural region definitions",
        mime_type="application/json",
    )
    def natural_region_registry() -> str:
        """返回自然区域策展定义与来源；不包含多边形。"""
        return json.dumps(
            active_natural_regions.model_dump(mode="json"),
            ensure_ascii=False,
            indent=2,
        )

    return server


def _normalize_source_id(value: str) -> str:
    normalized = value.strip().lower()
    if normalized in {"wkls", "overture", "overture-wkls"}:
        return "wkls"
    return normalized


def _parse_region_ref(region_ref: str, level: str) -> tuple[str, str]:
    text = region_ref.strip()
    if not text:
        raise ValidationInputError(
            "region_ref 不能为空",
            suggestions=["例如 SEN 或 SEN:ADM1"],
        )
    if ":" in text:
        iso_part, _, level_part = text.partition(":")
        return normalize_iso3(iso_part), normalize_adm(level_part)
    return normalize_iso3(text), normalize_adm(level)


def _error_payload(exc: GeoBoundaryError) -> dict[str, Any]:
    return {"status": "error", "error": exc.to_dict()}


def _internal_error_payload(exc: Exception) -> dict[str, Any]:
    return {
        "status": "error",
        "error": {
            "code": "internal_error",
            "message": f"{type(exc).__name__}: {exc}",
            "recoverable": False,
            "suggestions": [
                "这是未映射的内部错误，不代表数据或质量结论；不要据此继续推断",
                "记录输入与错误信息后重试或报告问题",
            ],
        },
    }


def main() -> None:
    build_server().run(transport="stdio")


__all__ = ["build_server", "main"]
