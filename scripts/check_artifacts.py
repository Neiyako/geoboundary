"""发布产物门禁：拒绝 wheel/sdist 包含数据集或测试文件。"""

from __future__ import annotations

import sys
import tarfile
import zipfile
from pathlib import Path

DATASET_SUFFIXES = (".geojson", ".gpkg", ".parquet")


def _members(artifact: Path) -> list[str]:
    if artifact.suffix == ".whl":
        with zipfile.ZipFile(artifact) as archive:
            return archive.namelist()
    with tarfile.open(artifact) as archive:
        return archive.getnames()


def _problems(artifact: Path) -> list[str]:
    issues: list[str] = []
    for member in _members(artifact):
        normalized = member.removeprefix("./")
        name = Path(normalized).name
        if normalized.lower().endswith(DATASET_SUFFIXES):
            issues.append(f"{artifact.name}: dataset file {normalized}")
        if (
            "tests" in Path(normalized).parts
            or name.startswith("test_")
            or name.endswith("_test.py")
        ):
            issues.append(f"{artifact.name}: test file {normalized}")
    return issues


def scan_artifacts(dist: Path = Path("dist")) -> tuple[list[str], list[Path]]:
    artifacts = sorted([*dist.glob("*.whl"), *dist.glob("*.tar.gz")])
    problems: list[str] = []
    for artifact in artifacts:
        problems.extend(_problems(artifact))
    return problems, artifacts


def main(argv: list[str] | None = None) -> int:
    args = sys.argv[1:] if argv is None else argv
    dist = Path(args[0]) if args else Path("dist")
    problems, artifacts = scan_artifacts(dist)
    if not artifacts:
        print("artifact check failed: dist/ has no wheel or sdist")
        return 1
    for artifact in artifacts:
        print(f"{artifact.name}: {artifact.stat().st_size} bytes")
    if problems:
        print("artifact check failed:")
        for problem in problems:
            print(f"  - {problem}")
        return 1
    print(f"artifact check passed ({len(artifacts)} archives)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
