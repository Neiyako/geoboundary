"""把边界数据交接给 PyGMT/GMT：写出手递文件与可直接运行的 .gmt 脚本。

本示例刻意不导入 pygmt：只依赖 GeoPandas 读数据并写出 GeoJSON/GeoPackage，
再由纯 GMT 6+ 脚本绘图。示例本身不下载任何数据。

运行后会在输出目录得到：
- <stem>_handoff.geojson 或 <stem>_handoff.gpkg：交接数据；
- <stem>_handoff.gmt：使用上述文件真实路径的 GMT 绘图脚本（可执行）；
- 若本机装有 GMT，执行 `bash <stem>_handoff.gmt` 会生成 <stem>_handoff.png。
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

import geopandas as gpd

ROOT = Path(__file__).resolve().parents[1]
DEFAULT_INPUT = ROOT / "tests" / "fixtures" / "geoboundaries" / "SEN_ADM1" / "boundary.geojson"
DEFAULT_OUTPUT_DIR = ROOT / "examples" / "out" / "pygmt"


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="把本地边界数据写成 PyGMT/GMT 交接文件和 .gmt 绘图脚本。",
        formatter_class=argparse.ArgumentDefaultsHelpFormatter,
    )
    parser.add_argument(
        "input",
        nargs="?",
        type=Path,
        default=DEFAULT_INPUT,
        help="GeoJSON 或 GeoPackage 路径",
    )
    parser.add_argument(
        "--output-dir",
        type=Path,
        default=DEFAULT_OUTPUT_DIR,
        help="交接文件与 .gmt 脚本的输出目录",
    )
    parser.add_argument(
        "--format",
        choices=("geojson", "gpkg"),
        default="geojson",
        help="交接数据格式；GeoJSON 对 GMT/GDAL 兼容性最好",
    )
    return parser


def write_handoff(frame: gpd.GeoDataFrame, path: Path, file_format: str) -> None:
    """写出单图层交接文件；GeoPackage 固定图层名为 boundary。"""
    if file_format == "gpkg":
        frame.to_file(path, layer="boundary", driver="GPKG")
    else:
        frame.to_file(path, driver="GeoJSON")


def write_gmt_script(
    data_path: Path,
    script_path: Path,
    bounds: tuple[float, float, float, float],
    output_stem: str,
) -> None:
    """生成纯 GMT 脚本；数据路径使用解析后的真实绝对路径。"""
    minx, miny, maxx, maxy = bounds
    content = f"""#!/usr/bin/env bash
# 由 examples/pygmt_handoff.py 自动生成；只依赖 GMT 6+（需带 GDAL/OGR 支持读取矢量文件）。
set -euo pipefail
cd "$(dirname "$0")"

DATA="{data_path}"
OUTPUT="{output_stem}"

gmt begin "$OUTPUT" png
  gmt basemap -R{minx:.6f}/{maxx:.6f}/{miny:.6f}/{maxy:.6f} -JQ14c -Baf -BWSne
  gmt plot "$DATA" -W0.8p,black -Glightsteelblue
gmt end

echo "已生成 $(pwd)/${{OUTPUT}}.png"
"""
    script_path.write_text(content, encoding="utf-8")
    script_path.chmod(0o755)


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)

    if not args.input.is_file():
        print(f"输入文件不存在：{args.input}", file=sys.stderr)
        return 1

    try:
        frame = gpd.read_file(args.input)
    except Exception as exc:  # 文件损坏、驱动缺失等统一转为可读错误
        print(f"读取失败：{exc}", file=sys.stderr)
        return 1

    if frame.empty:
        print(f"输入没有要素：{args.input}", file=sys.stderr)
        return 1

    args.output_dir.mkdir(parents=True, exist_ok=True)
    suffix = ".gpkg" if args.format == "gpkg" else ".geojson"
    handoff_path = args.output_dir / f"{args.input.stem}_handoff{suffix}"
    script_path = args.output_dir / f"{args.input.stem}_handoff.gmt"

    try:
        write_handoff(frame, handoff_path, args.format)
    except Exception as exc:
        print(f"写出交接文件失败：{exc}", file=sys.stderr)
        return 1
    if not handoff_path.is_file() or handoff_path.stat().st_size == 0:
        print(f"交接文件未生成：{handoff_path}", file=sys.stderr)
        return 1

    # 读回验证交接文件可被重新打开，且要素数一致。
    try:
        check = (
            gpd.read_file(handoff_path, layer="boundary")
            if args.format == "gpkg"
            else gpd.read_file(handoff_path)
        )
    except Exception as exc:
        print(f"交接文件读回失败：{exc}", file=sys.stderr)
        return 1
    if len(check) != len(frame):
        print(
            f"交接文件要素数不一致：写入 {len(frame)}，读回 {len(check)}",
            file=sys.stderr,
        )
        return 1

    minx, miny, maxx, maxy = (float(value) for value in frame.total_bounds)
    bounds = (minx, miny, maxx, maxy)
    write_gmt_script(handoff_path.resolve(), script_path.resolve(), bounds, script_path.stem)
    if not script_path.is_file() or script_path.stat().st_size == 0:
        print(f"GMT 脚本未生成：{script_path}", file=sys.stderr)
        return 1

    print(f"已写入交接数据 {handoff_path}")
    print(f"已写入 GMT 脚本 {script_path}")
    print(f"运行：bash {script_path}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
