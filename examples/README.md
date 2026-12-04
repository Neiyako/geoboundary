# 可视化与交接示例

本目录的示例只读取**本地** GeoJSON/GeoPackage，从不自行下载数据。开始前请先用
MCP 工具或 Python SDK 取一份边界，或直接使用仓库内离线 fixture。

## 先取数据（二选一）

### 方式 A：离线 fixture（默认输入）

`tests/fixtures/geoboundaries/SEN_ADM1/boundary.geojson`，塞内加尔 14 个 ADM1 单元，
EPSG:4326。三个示例的默认输入都是它，因此无需网络即可试跑
`pygmt_handoff.py`。

### 方式 B：通过 MCP 或 Python SDK 获取

MCP：启动 `uv run geoboundary-mcp`，调用

```text
fetch_boundary(region_ref="SEN:ADM1", source="geoboundaries", output_dir="examples/out/fetch")
```

返回值中的 `dataset_path` 就是 `boundary.geojson` 的真实路径
（形如 `examples/out/fetch/geoboundaries-SEN-ADM1-<hash>/boundary.geojson`）。

Python SDK：

```python
from pathlib import Path

from geoboundary.sources.geoboundaries import GeoBoundariesSource

with GeoBoundariesSource() as source:
    result = source.fetch("SEN", "ADM1", output_dir=Path("examples/out/fetch"))
print(result.dataset_path)
```

把得到的路径作为示例的第一个位置参数传入即可。

## 运行

```bash
# 1) GeoPandas + Matplotlib，输出 examples/out/sen.png
uv run --with matplotlib python examples/geopandas_plot.py

# 2) Cartopy PlateCarree 投影，输出 examples/out/sen_cartopy.png
uv run --with matplotlib --with cartopy python examples/cartopy_plot.py

# 3) 默认输出 GeoJSON 交接文件与 .gmt 脚本（不导入 pygmt）
uv run python examples/pygmt_handoff.py

# 换用自己取到的数据，并交接到 GeoPackage
uv run --with matplotlib python examples/geopandas_plot.py \
  <dataset_path> -o examples/out/sen.png
uv run python examples/pygmt_handoff.py <dataset_path> \
  --output-dir examples/out/pygmt --format gpkg
```

`geopandas_plot.py` 和 `cartopy_plot.py` 接受第一位置参数（GeoJSON/GeoPackage，
GeoPackage 读取第一个图层）和 `-o/--output`。`pygmt_handoff.py` 接受
`--output-dir` 与 `--format {geojson,gpkg}`。

## 依赖矩阵

| 示例 | 必需 | 可选/外部工具 | 说明 |
|---|---|---|---|
| `geopandas_plot.py` | geopandas、matplotlib | — | matplotlib 不在项目依赖中 |
| `cartopy_plot.py` | geopandas、matplotlib、cartopy | — | 只绘制本地几何，不调用 `coastlines`/`stock_img`，不会隐式下载底图 |
| `pygmt_handoff.py` | geopandas（GeoPackage 输出还需 pyogrio） | GMT 6+（仅运行 .gmt 脚本时需要） | 不导入 pygmt；交接文件可由 PyGMT/GMT 读取 |

绘图依赖刻意不写入 `pyproject.toml`，推荐用 `uv run --with` 临时启用（见上方命令），
避免 `uv run` 同步项目环境时清掉手工安装的包。也可以写入环境：

```bash
uv pip install matplotlib
uv pip install matplotlib cartopy
# macOS 上 cartopy 也可以用 conda-forge：
conda install -c conda-forge cartopy matplotlib
```

缺少 matplotlib/cartopy 时，对应脚本打印安装提示并以退出码 **2** 结束；
输入不存在、读取或写出失败时退出码为 **1**；成功为 **0**。

## 预期输出

以默认 fixture 为例：

- `examples/out/sen.png`：塞内加尔 14 个 ADM1 单元的 GeoPandas 图。
- `examples/out/sen_cartopy.png`：同一数据的 Cartopy PlateCarree 图，带经纬网。
- `examples/out/pygmt/boundary_handoff.geojson`：单图层交接数据。
- `examples/out/pygmt/boundary_handoff.gmt`：可执行脚本，内嵌交接文件的绝对路径；
  装有 GMT 时运行 `bash examples/out/pygmt/boundary_handoff.gmt`，会在同目录生成
  `boundary_handoff.png`。
- 若使用 `--format gpkg`，交接文件为 `boundary_handoff.gpkg`，图层名为 `boundary`。

`examples/out/` 已被 `examples/.gitignore` 忽略，不会误提交生成物。
