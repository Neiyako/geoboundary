"""用 Cartopy（PlateCarree）+ Matplotlib 绘制边界数据集。

只读取本地文件，不下载数据（不调用 coastlines/stock_img，避免隐式取数）。
cartopy 与 matplotlib 都是可选依赖，缺失时给出安装提示并以 2 退出。
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

import geopandas as gpd

ROOT = Path(__file__).resolve().parents[1]
DEFAULT_INPUT = ROOT / "tests" / "fixtures" / "geoboundaries" / "SEN_ADM1" / "boundary.geojson"
DEFAULT_OUTPUT = ROOT / "examples" / "out" / "sen_cartopy.png"


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="读取 GeoJSON/GeoPackage 边界并用 Cartopy PlateCarree 投影绘制为 PNG。",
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
        import cartopy.crs as ccrs
        import matplotlib

        matplotlib.use("Agg")  # 无显示环境也能保存 PNG
        import matplotlib.pyplot as plt
    except ImportError:
        print(
            "缺少 cartopy 或 matplotlib，无法绘图。安装：uv pip install matplotlib cartopy；"
            "或临时运行：uv run --with matplotlib --with cartopy "
            "python examples/cartopy_plot.py"
            "（未加入项目依赖；macOS 也可用 conda install -c conda-forge "
            "cartopy matplotlib）。",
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

    fig = plt.figure(figsize=(10, 8))
    ax = fig.add_subplot(1, 1, 1, projection=ccrs.PlateCarree())
    ax.add_geometries(
        frame.geometry,
        crs=ccrs.PlateCarree(),
        facecolor="#cfe3f3",
        edgecolor="#1f4e79",
        linewidth=0.8,
    )

    minx, miny, maxx, maxy = frame.total_bounds
    pad_x = max((maxx - minx) * 0.05, 0.05)
    pad_y = max((maxy - miny) * 0.05, 0.05)
    ax.set_extent(
        [minx - pad_x, maxx + pad_x, miny - pad_y, maxy + pad_y],
        crs=ccrs.PlateCarree(),
    )
    gridlines = ax.gridlines(draw_labels=True, linewidth=0.3, color="0.5", alpha=0.6)
    gridlines.top_labels = False
    gridlines.right_labels = False

    crs_label = frame.crs.to_string() if frame.crs else "unknown CRS"
    title = args.title or f"{args.input.name} ({len(frame)} features, {crs_label})"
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
