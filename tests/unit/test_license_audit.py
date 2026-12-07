from __future__ import annotations

import importlib.util
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]


def _load_module():
    spec = importlib.util.spec_from_file_location(
        "license_audit", ROOT / "scripts" / "license_audit.py"
    )
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


AUDIT = _load_module()


def test_compound_expressions_require_all_allowed_components() -> None:
    assert AUDIT._accepted("MIT") is True
    assert AUDIT._accepted("MIT License") is True
    assert AUDIT._accepted("MIT AND GPL-3.0-only") is False
    assert AUDIT._accepted("GPL-3.0-only") is False
    assert AUDIT._accepted("Apache-2.0 OR GPL-2.0-only") is True
    assert AUDIT._accepted("(MIT OR Apache-2.0) AND BSD-3-Clause") is True
    assert AUDIT._accepted("MIT AND (Apache-2.0 OR GPL-3.0-only)") is True
