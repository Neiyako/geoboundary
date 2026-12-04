"""MCP server：resolve_region、fetch_boundary、validate_boundary、export_boundary。"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from mcp.server.mcpserver import MCPServer

from . import __version__
from .errors import GeoBoundaryError, ValidationInputError
from .export import export_boundary as _export_boundary
from .models import NaturalRegionRegistry, SourceRegistry
from .natural_regions import load_natural_regions
from .quality import validate_dataset
from .registry import find_source, load_registry
from .resolve import resolve_region as _resolve_region
from .sources.geoboundaries import (
    GeoBoundariesSource,
    normalize_adm,
    normalize_iso3,
)
from .sources.naturalearth import NaturalEarthSource
from .sources.osm import OsmSource
from .sources.wkls import WklsSource


def build_server(
    *,
    source: GeoBoundariesSource | None = None,
    naturalearth: NaturalEarthSource | None = None,
    wkls: WklsSource | None = None,
    osm: OsmSource | None = None,
    registry: SourceRegistry | None = None,
    natural_regions: NaturalRegionRegistry | None = None,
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
            else:
                raise ValidationInputError(
                    f"未知数据源 {source_id!r}",
                    suggestions=[
                        "可选："
                        + ", ".join(item.id for item in active_registry.sources)
                    ],
                )
        return adapters[source_id]

    server = MCPServer(
        name="geoboundary",
        version=__version__,
        instructions=(
            "边界数据组合层。先 resolve_region 确认区域（歧义时让用户选择），"
            "再 fetch_boundary 选择来源获取，用 validate_boundary 验收，"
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
    ) -> dict[str, Any]:
        """按来源获取边界；wkls/osm 使用 resolve_region 返回的 id/path。"""
        try:
            source_id = _normalize_source_id(source)
            entry = find_source(active_registry, source_id)
            if entry is None:
                raise ValidationInputError(
                    f"未知数据源 {source!r}",
                    suggestions=[
                        "可选："
                        + ", ".join(item.id for item in active_registry.sources)
                    ],
                )
            if entry.status != "active":
                raise ValidationInputError(
                    f"数据源 {source_id!r} 当前状态为 {entry.status!r}，不可用于获取",
                )
            adapter = adapter_for(source_id)
            destination = (
                Path(output_dir).expanduser() if output_dir else None
            )
            if source_id == "wkls":
                result = adapter.fetch(
                    region_ref,
                    output_dir=destination,
                )
            elif source_id == "osm":
                result = adapter.fetch(
                    region_ref,
                    osm_ref=osm_ref,
                    admin_level=admin_level,
                    output_dir=destination,
                )
            else:
                iso3, adm = _parse_region_ref(region_ref, level)
                if source_id == "naturalearth":
                    if variant != "simplified":
                        raise ValidationInputError(
                            "Natural Earth 不使用 variant；请改用 scale=10m/50m/110m",
                        )
                    result = adapter.fetch(
                        iso3,
                        adm,
                        scale=scale,
                        bbox=bbox,
                        output_dir=destination,
                    )
                else:
                    if bbox is not None:
                        raise ValidationInputError(
                            "geoBoundaries 不支持 bbox 裁剪；请改用 source='naturalearth'",
                        )
                    result = adapter.fetch(
                        iso3,
                        adm,
                        variant=variant,
                        output_dir=destination,
                    )
        except GeoBoundaryError as exc:
            return _error_payload(exc)
        return {"status": "ok", **result.model_dump(mode="json")}

    @server.tool()
    def validate_boundary(
        dataset_path: str,
        profile: str | None = None,
    ) -> dict[str, Any]:
        """读取本地边界文件并输出质量报告；FAIL 与 not_run 都带证据。"""
        try:
            report = validate_dataset(dataset_path, profile=profile)
        except GeoBoundaryError as exc:
            return _error_payload(exc)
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
        return {"status": "ok", **result.model_dump(mode="json")}

    @server.resource(
        "geoboundary://sources",
        name="boundary_sources",
        title="Boundary data sources",
        mime_type="application/json",
    )
    def boundary_sources() -> str:
        """返回数据集级 source registry（geoBoundaries / Natural Earth / wkls / OSM）。"""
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


def main() -> None:
    build_server().run(transport="stdio")


__all__ = ["build_server", "main"]
