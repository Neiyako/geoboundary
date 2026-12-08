from __future__ import annotations

import importlib.util
import sys
from pathlib import Path
from types import ModuleType


def _load_benchmark() -> ModuleType:
    path = Path(__file__).parents[2] / "benchmarks" / "bench_accuracy.py"
    spec = importlib.util.spec_from_file_location("bench_accuracy", path)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


def test_accuracy_benchmark_cases_pass(tmp_path):
    benchmark = _load_benchmark()

    payload = benchmark.run(None, None, tmp_path)

    assert payload["summary"]["FAIL"] == 0
    assert payload["summary"]["PASS"] >= 6
    assert payload["summary"]["NOT_RUN"] == 1
    cases = {case["case_id"]: case for case in payload["cases"]}
    assert cases["translated_square"]["observed"]["iou"] == 0.6
    assert cases["scaled_square"]["observed"]["area_error_ratio"] == 0.21
    assert cases["real_reference"]["status"] == "NOT_RUN"
