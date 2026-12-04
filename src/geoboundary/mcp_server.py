"""MCP server：resolve_region、fetch_boundary、validate_boundary、export_boundary。"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from mcp.server.mcpserver import MCPServer

from . import __version__
from .errors import GeoBoundaryError, ValidationInputError
from .export import export_boundary as _export_boundary
from .models import SourceRegistry
from .quality import validate_dataset
from .registry import find_source, load_registry
from .resolve import resolve_region as _resolve_region
from .sources.geoboundaries import (
    GeoBoundariesSource,
    normalize_adm,
    normalize_iso3,
)
from .sources.naturalearth import NaturalEarthSource


def build_server(
    *,
    source: GeoBoundariesSource | None = None,
    naturalearth: NaturalEarthSource | None = None,
    registry: SourceRegistry | None = None,
) -> MCPServer:
    active_registry = registry or load_registry()
    adapters: dict[str, Any] = {}
    if source is not None:
        adapters["geoboundaries"] = source
    if naturalearth is not None:
        adapters["naturalearth"] = naturalearth

    def adapter_for(source_id: str) -> Any:
        if source_id not in adapters:
            if source_id == "geoboundaries":
                adapters[source_id] = GeoBoundariesSource()
            elif source_id == "naturalearth":
                adapters[source_id] = NaturalEarthSource()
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
            "边界数据组合层。先 resolve_region 确认区域，再 fetch_boundary "
            "选择来源获取，用 validate_boundary 验收，最后 export_boundary 导出。"
            "许可未知或 not_run 不得视为允许/通过。"
        ),
    )

    @server.tool()
    def resolve_region(
        query: str,
        level_hint: str | None = None,
        country_hint: str | None = None,
    ) -> dict[str, Any]:
        """用 ISO3 或国家名解析区域；歧义时返回候选，不静默选择。"""
        try:
            source_adapter = adapter_for("geoboundaries")
            result = _resolve_region(
                query,
                catalog=source_adapter.catalog(),
                level_hint=level_hint,
                country_hint=country_hint,
            )
        except GeoBoundaryError as exc:
            return _error_payload(exc)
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
    ) -> dict[str, Any]:
        """获取边界并校验来源哈希；variant 用于 geoBoundaries，scale/bbox 用于 Natural Earth。"""
        try:
            entry = find_source(active_registry, source)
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
                    f"数据源 {source!r} 当前状态为 {entry.status!r}，不可用于获取",
                )
            iso3, adm = _parse_region_ref(region_ref, level)
            adapter = adapter_for(source)
            destination = (
                Path(output_dir).expanduser() if output_dir else None
            )
            if source == "naturalearth":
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
        """返回数据集级 source registry（geoBoundaries / Natural Earth）。"""
        return json.dumps(
            active_registry.model_dump(mode="json"),
            ensure_ascii=False,
            indent=2,
        )

    return server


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
