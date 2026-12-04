"""依赖许可审计：只允许白名单 SPDX 许可，未知/缺失许可直接失败。"""

from __future__ import annotations

import json
import sys
import tomllib
from importlib.metadata import PackageNotFoundError, metadata, version
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]

ALLOWED = {
    "MIT",
    "MIT-0",
    "BSD-2-Clause",
    "BSD-3-Clause",
    "Apache-2.0",
    "ISC",
    "PSF-2.0",
    "Python-2.0",
    "MPL-2.0",
    "LGPL-2.1-only",
    "LGPL-2.1-or-later",
    "LGPL-3.0-only",
    "LGPL-3.0-or-later",
    "CC0-1.0",
    "Unlicense",
    "Zlib",
    "0BSD",
}
# 元数据字段缺失时的已知包映射；新增依赖必须同时更新这里与 docs 记录。
KNOWN_FALLBACK = {
    "pycountry": "LGPL-2.1-only",
    "pyogrio": "MIT",
    "httpx": "BSD-3-Clause",
    "pydantic": "MIT",
    "pydantic-core": "MIT",
    "geopandas": "BSD-3-Clause",
    "shapely": "BSD-3-Clause",
    "pyproj": "MIT",
    "pyarrow": "Apache-2.0",
    "mcp": "MIT",
    "antimeridian": "Apache-2.0",
    "typer": "MIT",
    "geoqc": "MIT",
}
_NAME_MAP = {
    "geopandas": "geopandas",
    "pyogrio": "pyogrio",
    "shapely": "shapely",
    "pyproj": "pyproj",
    "pyarrow": "pyarrow",
    "mcp": "mcp",
    "pycountry": "pycountry",
    "antimeridian": "antimeridian",
    "typer": "typer",
    "pydantic": "pydantic",
    "httpx": "httpx",
}


def _requirements() -> list[str]:
    data = tomllib.loads((ROOT / "pyproject.toml").read_text(encoding="utf-8"))
    project = data.get("project", {})
    names: list[str] = []
    for requirement in project.get("dependencies", []):
        name = _name_from_requirement(requirement)
        if name:
            names.append(name)
    for group in project.get("optional-dependencies", {}).values():
        for requirement in group:
            name = _name_from_requirement(requirement)
            if name and name not in names:
                names.append(name)
    return names


def _name_from_requirement(requirement: str) -> str | None:
    text = requirement.strip()
    if not text or text.startswith("-"):
        return None
    for marker in ("[", ">", "<", "=", "!", "~", ";", " "):
        index = text.find(marker)
        if index > 0:
            text = text[:index]
    return text.strip().lower() or None


def _license_of(package: str) -> str | None:
    try:
        info = metadata(package)
    except PackageNotFoundError:
        return None
    expression = info.get("License-Expression")
    if expression:
        return expression.strip()
    raw = (info.get("License") or "").strip()
    if raw:
        first = raw.splitlines()[0].strip()
        if first and len(first) < 120:
            return first
    classifiers = [
        item for item in (info.get_all("Classifier") or []) if item.startswith("License ::")
    ]
    for classifier in classifiers:
        if "MIT" in classifier:
            return "MIT"
        if "BSD" in classifier:
            return "BSD-3-Clause"
        if "Apache" in classifier:
            return "Apache-2.0"
        if "GNU Lesser" in classifier or "LGPL" in classifier:
            return "LGPL-2.1-only"
        if "Mozilla" in classifier:
            return "MPL-2.0"
    return None


def _accepted(license_text: str | None) -> bool:
    if not license_text:
        return False
    normalized = license_text.replace(" ", "-").upper()
    return any(
        normalized == item.upper().replace(" ", "-")
        or normalized.startswith(item.upper().replace(" ", "-"))
        for item in ALLOWED
    )


def main() -> int:
    rows: list[dict[str, str | None]] = []
    problems: list[str] = []
    for requirement in _requirements():
        package = _NAME_MAP.get(requirement, requirement)
        try:
            installed = version(package)
        except PackageNotFoundError:
            rows.append(
                {
                    "package": package,
                    "version": None,
                    "license": None,
                    "status": "not_installed",
                }
            )
            continue
        license_text = _license_of(package) or KNOWN_FALLBACK.get(package)
        accepted = _accepted(license_text)
        if not accepted:
            problems.append(f"{package}=={installed}: 许可未知或不在白名单：{license_text!r}")
        rows.append(
            {
                "package": package,
                "version": installed,
                "license": license_text,
                "status": "ok" if accepted else "blocked",
            }
        )
    if "--json" in sys.argv:
        print(json.dumps(rows, ensure_ascii=False, indent=2))
    else:
        for row in rows:
            print(
                f"{row['package']:24} {str(row['version'] or '-'):12} "
                f"{str(row['license'] or '-'):24} {row['status']}"
            )
    if problems:
        print("\nlicense audit failed:", file=sys.stderr)
        for problem in problems:
            print(f"  - {problem}", file=sys.stderr)
        return 1
    print(f"\nlicense audit passed ({len(rows)} packages)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
