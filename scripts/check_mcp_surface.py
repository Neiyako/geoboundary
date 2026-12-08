#!/usr/bin/env python3
"""CI 校验：MCP 工具表面必须完整、可发现且注解与实现一致。

检查项：
- tools/list 恰好暴露六个工具，描述非空；
- 每个工具显式声明四个 Tool Annotations，且都是严格 bool；
- 注解以 camelCase 进入协议序列化（readOnlyHint 等），不是内部配置；
- input schema 是 object，必填参数齐全。
"""

from __future__ import annotations

import asyncio
import re
from pathlib import Path

from geoboundary.mcp_server import build_server

ROOT = Path(__file__).resolve().parents[1]
DOC_TABLES = (ROOT / "README.md", ROOT / "docs" / "mcp.md")

# 与 docs/mcp.md、README 的注解表保持一致；改实现时必须同步改这里。
EXPECTED_ANNOTATIONS: dict[str, dict[str, bool]] = {
    "resolve_region": {
        "read_only_hint": False,
        "destructive_hint": False,
        "idempotent_hint": True,
        "open_world_hint": True,
    },
    "fetch_boundary": {
        "read_only_hint": False,
        "destructive_hint": False,
        "idempotent_hint": False,
        "open_world_hint": True,
    },
    "get_job_status": {
        "read_only_hint": True,
        "destructive_hint": False,
        "idempotent_hint": True,
        "open_world_hint": False,
    },
    "cancel_job": {
        "read_only_hint": False,
        "destructive_hint": True,
        "idempotent_hint": True,
        "open_world_hint": False,
    },
    "validate_boundary": {
        "read_only_hint": True,
        "destructive_hint": False,
        "idempotent_hint": True,
        "open_world_hint": False,
    },
    "export_boundary": {
        "read_only_hint": False,
        "destructive_hint": True,
        "idempotent_hint": False,
        "open_world_hint": False,
    },
}

REQUIRED_PARAMETERS: dict[str, frozenset[str]] = {
    "resolve_region": frozenset({"query"}),
    "fetch_boundary": frozenset({"region_ref"}),
    "get_job_status": frozenset({"job_id"}),
    "cancel_job": frozenset({"job_id"}),
    "validate_boundary": frozenset({"dataset_path"}),
    "export_boundary": frozenset({"output_path"}),
}

_WIRE_NAMES = {
    "read_only_hint": "readOnlyHint",
    "destructive_hint": "destructiveHint",
    "idempotent_hint": "idempotentHint",
    "open_world_hint": "openWorldHint",
}

_DOC_ROW_RE = re.compile(
    r"^\|\s*`([a-z_]+)`\s*\|"
    r"\s*(true|false)\s*\|\s*(true|false)\s*\|"
    r"\s*(true|false)\s*\|\s*(true|false)\s*\|",
    re.MULTILINE,
)


def _documented_rows(path: Path) -> dict[str, tuple[bool, ...]]:
    if not path.is_file():
        return {}
    return {
        match.group(1): tuple(value == "true" for value in match.groups()[1:])
        for match in _DOC_ROW_RE.finditer(path.read_text(encoding="utf-8"))
    }


def main() -> int:
    tools = asyncio.run(build_server().list_tools())
    problems: list[str] = []
    by_name = {tool.name: tool for tool in tools}

    expected_names = set(EXPECTED_ANNOTATIONS)
    missing = expected_names - set(by_name)
    extra = set(by_name) - expected_names
    if missing:
        problems.append(f"缺少工具：{', '.join(sorted(missing))}")
    if extra:
        problems.append(f"未登记的工具：{', '.join(sorted(extra))}")

    for name, expected in EXPECTED_ANNOTATIONS.items():
        tool = by_name.get(name)
        if tool is None:
            continue
        if not tool.description or not tool.description.strip():
            problems.append(f"{name}: 工具描述为空")
        schema = tool.input_schema
        if schema.get("type") != "object":
            problems.append(f"{name}: input schema 根类型必须是 object")
        properties = schema.get("properties") or {}
        required = set(schema.get("required") or [])
        for parameter in sorted(REQUIRED_PARAMETERS[name] - set(properties)):
            problems.append(f"{name}: schema 缺少必填参数 {parameter}")
        for parameter in sorted(REQUIRED_PARAMETERS[name] - required):
            problems.append(f"{name}: 参数 {parameter} 未标记为 required")

        annotations = tool.annotations
        if annotations is None:
            problems.append(f"{name}: 缺少 Tool Annotations")
            continue
        wire = annotations.model_dump(mode="json", by_alias=True, exclude_none=True)
        for attribute, expected_value in expected.items():
            actual = getattr(annotations, attribute)
            wire_name = _WIRE_NAMES[attribute]
            if type(actual) is not bool:
                problems.append(
                    f"{name}.{attribute}: 必须是 bool，实际为 {type(actual).__name__}"
                )
            elif actual is not expected_value:
                problems.append(
                    f"{name}.{attribute}: 期望 {expected_value}，实际 {actual}"
                )
            if wire_name not in wire:
                problems.append(
                    f"{name}.{attribute}: 未进入协议序列化（缺少 {wire_name}）"
                )

    expected_rows = {
        name: tuple(
            flags[attribute]
            for attribute in (
                "read_only_hint",
                "destructive_hint",
                "idempotent_hint",
                "open_world_hint",
            )
        )
        for name, flags in EXPECTED_ANNOTATIONS.items()
    }
    for path in DOC_TABLES:
        rows = _documented_rows(path)
        if rows != expected_rows:
            problems.append(
                f"{path.relative_to(ROOT)}: 工具注解表与实现不一致"
            )

    if problems:
        print("MCP surface check failed:")
        for problem in problems:
            print(f"  - {problem}")
        return 1
    print(
        f"MCP surface check passed ({len(by_name)} tools, "
        "four boolean annotations each)"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
