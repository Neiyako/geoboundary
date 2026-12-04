#!/usr/bin/env python3
"""CI 校验：skills/*/SKILL.md 引用的 MCP 工具与参数必须真实存在。

工具清单来自 ``geoboundary.mcp_server.build_server()`` 注册的真实工具与其
input schema；参数名即 schema ``properties`` 的键。文档只在行内代码或围栏代码
块中识别 ``tool_name(kwarg=value, ...)`` 形式的调用，正文与环境变量赋值忽略。

M4 的 ``get_job_status`` / ``cancel_job`` 可能尚未注册，按小 allowlist 放行，
但其参数同样要逐个校验。任何缺失的工具或参数都会以 ``file:line`` 形式输出并
返回非零退出码。
"""

from __future__ import annotations

import argparse
import asyncio
import re
import sys
from collections.abc import Iterator, Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from geoboundary.mcp_server import build_server

INLINE_CODE_RE = re.compile(r"`([^`\n]+)`")
FENCE_RE = re.compile(r"^\s{0,3}(`{3,}|~{3,})")
CALL_RE = re.compile(r"(?<![\w.])([A-Za-z_][A-Za-z0-9_]*)\s*\(")
KWARG_RE = re.compile(r"^\s*([A-Za-z_][A-Za-z0-9_]*)\s*=(?!=)")

# M4 job tools may not be registered yet; keep the allowlist deliberately small.
M4_TOOL_PARAMETERS: dict[str, frozenset[str]] = {
    "get_job_status": frozenset({"job_id"}),
    "cancel_job": frozenset({"job_id"}),
}

CLOSING_BRACKETS = {")": "(", "]": "[", "}": "{"}
OPENING_BRACKETS = set(CLOSING_BRACKETS.values())


@dataclass(frozen=True)
class ToolCall:
    """A tool invocation found in a skill document."""

    path: Path
    line: int
    tool: str
    parameters: tuple[str, ...]


@dataclass(frozen=True)
class Finding:
    """A missing tool or parameter reference."""

    path: Path
    line: int
    tool: str
    parameter: str | None
    message: str


@dataclass(frozen=True)
class CheckResult:
    """Outcome of scanning one repository root."""

    findings: tuple[Finding, ...]
    skill_files: int
    tool_calls: int
    tools: frozenset[str]

    @property
    def ok(self) -> bool:
        return not self.findings


def iter_code_segments(text: str) -> Iterator[tuple[str, int]]:
    """Yield ``(segment_text, first_line_number)`` for fenced and inline code.

    Prose outside backticks is never scanned. Unclosed fences are treated as
    extending to the end of the document so malformed skills are still checked.
    """
    lines = text.splitlines()
    fence_char: str | None = None
    fence_line = 0
    buffer: list[str] = []

    for number, line in enumerate(lines, start=1):
        fence = FENCE_RE.match(line)
        if fence_char is None:
            if fence is not None:
                fence_char = fence.group(1)[0]
                fence_line = number + 1
                buffer = []
                continue
            for inline in INLINE_CODE_RE.finditer(line):
                yield inline.group(1), number
            continue

        if fence is not None and fence.group(1)[0] == fence_char:
            yield "\n".join(buffer), fence_line
            fence_char = None
            buffer = []
            continue
        buffer.append(line)

    if fence_char is not None and buffer:
        yield "\n".join(buffer), fence_line


def _quote_opens(text: str, index: int) -> bool:
    """Heuristic: ``'`` inside a word is an apostrophe, not a string opener."""
    char = text[index]
    if char == "`":
        return True
    if char == '"':
        return True
    if index == 0:
        return True
    previous = text[index - 1]
    return not (previous.isalnum() or previous == "_")


def _mask_strings(text: str) -> str:
    """Replace quoted string contents with spaces, preserving offsets and newlines."""
    chars = list(text)
    quote: str | None = None
    index = 0
    while index < len(chars):
        char = chars[index]
        if quote is not None:
            if char == "\\" and index + 1 < len(chars):
                chars[index] = " "
                if chars[index + 1] != "\n":
                    chars[index + 1] = " "
                index += 2
                continue
            if char == quote:
                quote = None
            elif char != "\n":
                chars[index] = " "
        elif char in {"'", '"', "`"} and _quote_opens(text, index):
            quote = char
        index += 1
    return "".join(chars)


def _find_matching_paren(text: str, open_index: int) -> int | None:
    """Return the index of the ``)`` matching ``text[open_index]``, if any."""
    depth = 0
    quote: str | None = None
    index = open_index
    while index < len(text):
        char = text[index]
        if quote is not None:
            if char == "\\":
                index += 2
                continue
            if char == quote:
                quote = None
        elif char in {"'", '"', "`"} and _quote_opens(text, index):
            quote = char
        elif char == "(":
            depth += 1
        elif char == ")":
            depth -= 1
            if depth == 0:
                return index
        index += 1
    return None


def _split_top_level(arguments: str) -> list[str]:
    """Split a call argument list on top-level commas."""
    parts: list[str] = []
    depth = 0
    quote: str | None = None
    start = 0
    index = 0
    while index < len(arguments):
        char = arguments[index]
        if quote is not None:
            if char == "\\":
                index += 2
                continue
            if char == quote:
                quote = None
        elif char in {"'", '"', "`"} and _quote_opens(arguments, index):
            quote = char
        elif char in OPENING_BRACKETS:
            depth += 1
        elif char in CLOSING_BRACKETS:
            depth = max(0, depth - 1)
        elif char == "," and depth == 0:
            parts.append(arguments[start:index])
            start = index + 1
        index += 1
    parts.append(arguments[start:])
    return parts


def extract_keyword_arguments(arguments: str) -> tuple[str, ...]:
    """Return keyword argument names from a call's argument text."""
    names: list[str] = []
    for argument in _split_top_level(arguments):
        match = KWARG_RE.match(argument)
        if match is not None:
            names.append(match.group(1))
    return tuple(names)


def parse_calls(segment: str, first_line: int) -> list[tuple[str, int, tuple[str, ...]]]:
    """Find ``name(kwarg=...)`` calls inside one code segment."""
    masked = _mask_strings(segment)
    calls: list[tuple[str, int, tuple[str, ...]]] = []
    for match in CALL_RE.finditer(masked):
        tool = match.group(1)
        open_index = match.end() - 1
        close_index = _find_matching_paren(segment, open_index)
        arguments = (
            segment[open_index + 1 : close_index]
            if close_index is not None
            else segment[open_index + 1 :]
        )
        line = first_line + segment.count("\n", 0, match.start())
        calls.append((tool, line, extract_keyword_arguments(arguments)))
    return calls


def parse_skill_file(path: Path, display_path: Path | None = None) -> list[ToolCall]:
    """Parse all tool calls from one SKILL.md file."""
    shown = display_path if display_path is not None else path
    calls: list[ToolCall] = []
    text = path.read_text(encoding="utf-8")
    for segment, first_line in iter_code_segments(text):
        for tool, line, parameters in parse_calls(segment, first_line):
            calls.append(ToolCall(path=shown, line=line, tool=tool, parameters=parameters))
    return calls


async def _list_tool_schemas(server: Any) -> dict[str, frozenset[str]]:
    tools = await server.list_tools()
    return {
        tool.name: frozenset((tool.input_schema or {}).get("properties", {}))
        for tool in tools
    }


def collect_tool_schemas() -> dict[str, frozenset[str]]:
    """Build the real MCP server and return ``tool name -> parameter names``."""
    return asyncio.run(_list_tool_schemas(build_server()))


def check_skills(
    root: Path,
    tool_parameters: Mapping[str, frozenset[str]] | None = None,
) -> CheckResult:
    """Scan ``root/skills/*/SKILL.md`` and report unknown tools/parameters."""
    skills_root = root / "skills"
    if not skills_root.is_dir():
        raise FileNotFoundError(f"skills directory not found: {skills_root}")

    schemas = (
        dict(tool_parameters) if tool_parameters is not None else collect_tool_schemas()
    )
    findings: list[Finding] = []
    skill_files = 0
    tool_calls = 0

    for skill_path in sorted(skills_root.glob("*/SKILL.md")):
        skill_files += 1
        display_path = skill_path.relative_to(root)
        for call in parse_skill_file(skill_path, display_path):
            tool_calls += 1
            allowed = schemas.get(call.tool)
            if allowed is None:
                allowed = M4_TOOL_PARAMETERS.get(call.tool)
            if allowed is None:
                findings.append(
                    Finding(
                        path=call.path,
                        line=call.line,
                        tool=call.tool,
                        parameter=None,
                        message=f"{call.path}:{call.line}: missing tool '{call.tool}'",
                    )
                )
                continue
            for parameter in call.parameters:
                if parameter not in allowed:
                    findings.append(
                        Finding(
                            path=call.path,
                            line=call.line,
                            tool=call.tool,
                            parameter=parameter,
                            message=(
                                f"{call.path}:{call.line}: tool '{call.tool}' "
                                f"has no parameter '{parameter}'"
                            ),
                        )
                    )

    return CheckResult(
        findings=tuple(findings),
        skill_files=skill_files,
        tool_calls=tool_calls,
        tools=frozenset(schemas),
    )


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Verify that MCP tools/parameters referenced by skills/*/SKILL.md exist."
    )
    parser.add_argument(
        "--root",
        type=Path,
        default=Path(__file__).resolve().parents[1],
        help="repository root containing skills/ (default: repository root)",
    )
    args = parser.parse_args(argv)
    root = args.root.resolve()

    try:
        result = check_skills(root)
    except FileNotFoundError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2

    if result.findings:
        for finding in result.findings:
            print(finding.message, file=sys.stderr)
        print(
            f"FAIL: {len(result.findings)} missing tool/parameter reference(s) "
            f"in {result.skill_files} skill file(s)",
            file=sys.stderr,
        )
        return 1

    print(
        f"OK: {result.skill_files} skill file(s), {result.tool_calls} tool call(s), "
        f"{len(result.tools)} registered tool(s)"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
