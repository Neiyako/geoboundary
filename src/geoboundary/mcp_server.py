"""MCP server：resolve_region、fetch_boundary、validate_boundary + sources resource。"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from mcp.server.mcpserver import MCPServer

from . import __version__
from .errors import GeoBoundaryError, ValidationInputError
from .models import BoundarySource
from .quality import validate_dataset
from .resolve import resolve_region as _resolve_region
from .sources.geoboundaries import (
    GeoBoundariesSource,
    normalize_adm,
    normalize_iso3,
)

SOURCE_REGISTRY = [
    BoundarySource(
        id="geoboundaries",
        name="geoBoundaries",
        provider="William & Mary geoLab",
        coverage="全球行政边界；逐条记录覆盖范围不同",
        levels=["ADM0", "ADM1", "ADM2", "ADM3", "ADM4", "ADM5"],
        variants=["simplified", "full"],
        endpoint="https://www.geoboundaries.org",
        license=(
            "逐条记录；gbOpen 为 CC BY 4.0 / ODbL"
            "（catalog 实测 24 种许可字符串）"
        ),
        attribution="geoBoundaries (https://www.geoboundaries.org/)",
        authority="逐条记录的上游来源；学术/人道主义汇编",
        freshness="catalog version + snapshotId",
        status="active",
        notes="M0 唯一数据源；Natural Earth 计划在 M1 加入。",
    )
]


def build_server(*, source: GeoBoundariesSource | None = None) -> MCPServer:
    gb = source or GeoBoundariesSource()
    server = MCPServer(
        name="geoboundary",
        version=__version__,
        instructions=(
            "边界数据组合层。先 resolve_region 确认区域，再 fetch_boundary 获取，"
            "最后 validate_boundary 验收。许可未知或 not_run 不得视为允许/通过。"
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
            result = _resolve_region(
                query,
                catalog=gb.catalog(),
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
        output_dir: str | None = None,
    ) -> dict[str, Any]:
        """获取边界；校验 SHA-256 与要素数，返回 dataset 路径与许可证据。"""
        try:
            iso3, adm = _parse_region_ref(region_ref, level)
            result = gb.fetch(
                iso3,
                adm,
                variant=variant,
                output_dir=Path(output_dir).expanduser() if output_dir else None,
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

    @server.resource(
        "geoboundary://sources",
        name="boundary_sources",
        title="Boundary data sources",
        mime_type="application/json",
    )
    def boundary_sources() -> str:
        """返回数据源注册表（M0 仅 geoBoundaries）。"""
        return json.dumps(
            [item.model_dump(mode="json") for item in SOURCE_REGISTRY],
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
