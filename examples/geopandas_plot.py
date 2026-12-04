"""用 GeoPandas + Matplotlib 快速查看一个边界数据集。

只读取本地文件，不下载数据；matplotlib 是可选依赖，缺失时给出安装提示并以 2 退出。
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

import geopandas as gpd

ROOT = Path(__file__).resolve().parents[1]
DEFAULT_INPUT = ROOT / "tests" / "fixtures" / "geoboundaries" / "SEN_ADM1" / "boundary.geojson"
DEFAULT_OUTPUT = ROOT / "examples" / "out" / "sen.png"


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="读取 GeoJSON/GeoPackage 边界并用 GeoPandas 绘制为 PNG。",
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
        "-o",
        "--output",
        type=Path,
        default=DEFAULT_OUTPUT,
        help="输出 PNG 路径",
    )
    parser.add_argument("--title", default=None, help="图标题；默认使用文件名与要素数")
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)

    try:
        import matplotlib

        matplotlib.use("Agg")  # 无显示环境也能保存 PNG
        import matplotlib.pyplot as plt
    except ImportError:
        print(
            "缺少 matplotlib，无法绘图。安装：uv pip install matplotlib；"
            "或临时运行：uv run --with matplotlib python examples/geopandas_plot.py"
            "（未加入项目依赖，按需启用）。",
            file=sys.stderr,
        )
        return 2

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

    fig, ax = plt.subplots(figsize=(10, 8))
    frame.plot(ax=ax, facecolor="#cfe3f3", edgecolor="#1f4e79", linewidth=0.8)
    ax.set_aspect("equal")
    ax.set_xlabel("Longitude")
    ax.set_ylabel("Latitude")
    crs = frame.crs.to_string() if frame.crs else "unknown CRS"
    title = args.title or f"{args.input.name} ({len(frame)} features, {crs})"
    ax.set_title(title)
    fig.tight_layout()

    args.output.parent.mkdir(parents=True, exist_ok=True)
    fig.savefig(args.output, dpi=150)
    plt.close(fig)

    if not args.output.is_file() or args.output.stat().st_size == 0:
        print(f"PNG 未生成：{args.output}", file=sys.stderr)
        return 1
    print(f"已写入 {args.output}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
