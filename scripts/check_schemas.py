"""检查仓库内 JSON Schema 与当前 Pydantic 模型是否一致。"""

from __future__ import annotations

import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))

from generate_schemas import SCHEMAS  # noqa: E402


def main() -> int:
    output = ROOT / "schemas"
    problems: list[str] = []
    expected_files = {f"{name}.schema.json" for name in SCHEMAS}
    existing_files = {path.name for path in output.glob("*.schema.json")}
    for missing in sorted(expected_files - existing_files):
        problems.append(f"缺少 schema：{missing}")
    for extra in sorted(existing_files - expected_files):
        problems.append(f"多余 schema（模型已删除？）：{extra}")
    for name, model in SCHEMAS.items():
        path = output / f"{name}.schema.json"
        if not path.is_file():
            continue
        expected = model.model_json_schema()
        actual = json.loads(path.read_text(encoding="utf-8"))
        if actual != expected:
            problems.append(f"schema 已过期：{path.relative_to(ROOT)}")
    if problems:
        print("schema check failed:")
        for problem in problems:
            print(f"  - {problem}")
        print("run: uv run python scripts/generate_schemas.py")
        return 1
    print(f"schema check passed ({len(SCHEMAS)} schemas)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
