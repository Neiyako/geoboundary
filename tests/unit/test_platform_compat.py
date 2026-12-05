"""跨平台兼容：中文字体、后台进程参数与发布产物门禁。"""

from __future__ import annotations

import importlib.util
import os
import subprocess
import tarfile
import zipfile
from pathlib import Path

import pytest

from geoboundary import cli

ROOT = Path(__file__).resolve().parents[2]


def _load(name: str, path: Path):
    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec)
    assert spec.loader is not None
    spec.loader.exec_module(module)
    return module


@pytest.fixture(scope="module")
def render_module():
    return _load(
        "render_multielement_maps",
        ROOT / "scripts" / "render_multielement_maps.py",
    )


def test_cjk_font_candidates_cover_three_platforms(render_module):
    candidates = set(render_module.CJK_FONT_CANDIDATES)
    assert {"PingFang SC", "Microsoft YaHei", "Noto Sans CJK SC"} <= candidates


def test_select_cjk_font_prefers_available_candidate(render_module):
    assert (
        render_module.select_cjk_font({"DejaVu Sans", "Noto Sans CJK SC"})
        == "Noto Sans CJK SC"
    )
    assert render_module.select_cjk_font({"DejaVu Sans"}) == "DejaVu Sans"


def test_select_cjk_font_override_must_exist(render_module):
    assert (
        render_module.select_cjk_font({"DejaVu Sans"}, override="DejaVu Sans")
        == "DejaVu Sans"
    )
    with pytest.raises(SystemExit, match="Missing Font"):
        render_module.select_cjk_font({"DejaVu Sans"}, override="Missing Font")


def test_job_process_kwargs_match_platform():
    kwargs = cli._job_process_kwargs()
    if os.name == "nt":
        assert kwargs["creationflags"] & subprocess.DETACHED_PROCESS
    else:
        assert kwargs == {"start_new_session": True}


def test_artifact_gate_flags_datasets_and_tests(tmp_path):
    module = _load("check_artifacts", ROOT / "scripts" / "check_artifacts.py")

    wheel = tmp_path / "demo-0.1.0-py3-none-any.whl"
    with zipfile.ZipFile(wheel, "w") as archive:
        archive.writestr("demo/__init__.py", "")
        archive.writestr("tests/fixtures/area.geojson", "{}")

    sdist = tmp_path / "demo-0.1.0.tar.gz"
    with tarfile.open(sdist, "w:gz") as archive:
        info = tarfile.TarInfo("demo/tests/test_demo.py")
        archive.addfile(info)

    problems, artifacts = module.scan_artifacts(tmp_path)

    assert artifacts == [wheel, sdist]
    assert any("dataset file tests/fixtures/area.geojson" in item for item in problems)
    assert any("test file tests/fixtures/area.geojson" in item for item in problems)
    assert any("test file demo/tests/test_demo.py" in item for item in problems)
