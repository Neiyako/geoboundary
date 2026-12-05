"""验证 examples/ 下的示例可导入、可解析参数，并在无绘图依赖时正确跳过。"""

from __future__ import annotations

import importlib.util
import os
import subprocess
import sys
import types
from pathlib import Path

import geopandas as gpd
import pytest

ROOT = Path(__file__).resolve().parents[2]
EXAMPLES = ROOT / "examples"
FIXTURE = ROOT / "tests" / "fixtures" / "geoboundaries" / "SEN_ADM1" / "boundary.geojson"


def _load_module(name: str) -> types.ModuleType:
    spec = importlib.util.spec_from_file_location(f"example_{name}", EXAMPLES / f"{name}.py")
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _run(script: str, *args: str) -> subprocess.CompletedProcess[str]:
    env = os.environ.copy()
    env.setdefault("PYTHONUTF8", "1")
    env.setdefault("PYTHONIOENCODING", "utf-8")
    return subprocess.run(
        [sys.executable, str(EXAMPLES / script), *args],
        capture_output=True,
        encoding="utf-8",
        errors="replace",
        cwd=ROOT,
        check=False,
        env=env,
    )


@pytest.mark.parametrize("module_name", ["geopandas_plot", "cartopy_plot", "pygmt_handoff"])
def test_examples_import_and_parse_defaults(module_name: str) -> None:
    """三个脚本都应能在不安装 matplotlib/cartopy/pygmt 时导入并解析默认参数。"""
    module = _load_module(module_name)
    args = module.build_parser().parse_args([])
    assert Path(args.input) == FIXTURE
    assert FIXTURE.is_file()


def test_geopandas_plot_script_writes_png(tmp_path: Path) -> None:
    pytest.importorskip("matplotlib")
    output = tmp_path / "sen.png"
    result = _run("geopandas_plot.py", str(FIXTURE), "--output", str(output))
    assert result.returncode == 0, result.stderr
    assert "已写入" in result.stdout
    assert output.is_file()
    assert output.stat().st_size > 0


def test_cartopy_plot_script_writes_png(tmp_path: Path) -> None:
    pytest.importorskip("matplotlib")
    pytest.importorskip("cartopy")
    output = tmp_path / "sen_cartopy.png"
    result = _run("cartopy_plot.py", str(FIXTURE), "--output", str(output))
    assert result.returncode == 0, result.stderr
    assert "已写入" in result.stdout
    assert output.is_file()
    assert output.stat().st_size > 0


def test_pygmt_handoff_does_not_import_pygmt() -> None:
    source = (EXAMPLES / "pygmt_handoff.py").read_text(encoding="utf-8")
    assert "import pygmt" not in source


@pytest.mark.parametrize(
    ("file_format", "suffix"),
    [("geojson", ".geojson"), ("gpkg", ".gpkg")],
)
def test_pygmt_handoff_writes_handoff_and_script(
    tmp_path: Path, file_format: str, suffix: str
) -> None:
    output_dir = tmp_path / "handoff"
    result = _run(
        "pygmt_handoff.py",
        str(FIXTURE),
        "--output-dir",
        str(output_dir),
        "--format",
        file_format,
    )
    assert result.returncode == 0, result.stderr

    handoff = output_dir / f"boundary_handoff{suffix}"
    script = output_dir / "boundary_handoff.gmt"
    assert handoff.is_file()
    assert handoff.stat().st_size > 0
    assert script.is_file()
    assert script.stat().st_size > 0

    # .gmt 脚本必须引用刚生成文件的真实绝对路径，并且是可执行的 GMT 脚本。
    text = script.read_text(encoding="utf-8")
    assert str(handoff.resolve()) in text
    assert "gmt begin" in text
    assert "gmt plot" in text
    assert os.access(script, os.X_OK)

    # 交接文件应能被 GeoPandas 重新打开，且要素数与输入一致。
    frame = (
        gpd.read_file(handoff, layer="boundary")
        if file_format == "gpkg"
        else gpd.read_file(handoff)
    )
    assert len(frame) == 14
