# 常见问题（FAQ）

本页回答安装、数据源、行政级别、许可、精度、离线与 MCP 部署相关问题。答案对应
v0.7.1，具体命令与行为以仓库代码和 [README](../README.md) 为准。

## GeoBoundary 是什么？

GeoBoundary 是一个面向 AI agent 的行政边界数据组合层，提供 Python SDK、CLI 与 MCP
server。它把“选源 → 获取 → 校验 → 许可门禁 → 导出”串成一条可审计链路，并让每个结果
携带来源、SHA-256、许可义务、精度画像与质量结论。它不生产新的边界数据，也不重建 GIS
引擎、数据 catalog 或绘图平台。

## 它和 geoBoundaries、Natural Earth、geopandas 有什么区别？

- **geoBoundaries / Natural Earth / OSM / Overture**：上游数据源，提供边界文件本身。
  GeoBoundary 把它们作为可替换来源，逐 dataset 记录许可与获取证据。
- **geopandas / shapely**：几何读写与空间运算库。GeoBoundary 依赖它们处理几何，不替代
  它们。
- **QGIS**：桌面 GIS。GeoBoundary 不提供 GUI，但导出的 GeoPackage / GeoParquet /
  GeoJSON 可直接在 QGIS 中打开。
- **地理编码服务**：把地址转成坐标。GeoBoundary 解析的是行政区域，不做地址地理编码。

## 支持哪些国家和行政级别？

区域解析覆盖国家代码、国家名称、一级行政区名称与自然区域；数据源覆盖范围取决于上游。
行政级别支持 ADM0–ADM5，CGAZ 仅支持 ADM0–ADM2。解析结果有歧义时返回候选列表，不静默
选择；CLI 以退出码 3 表示需要用户确认。

## 支持哪些数据源？如何选择？

| 数据源 | 接入方式 | 适用场景 |
|---|---|---|
| geoBoundaries | 内置 | 全球 ADM0–ADM5，逐条许可 |
| Natural Earth | 内置 | 全球底图与国界；中国国界不采用 |
| Overture Maps | `--extra overture`（wkls） | 更新的全球行政区划 |
| OpenStreetMap | `--extra osm`（osmnx） | 社区维护的精细行政边界 |
| CGAZ | 内置 | geoBoundaries 复合全球数据，ADM0–ADM2 |
| 天地图 | 内置，需 `TIANDITU_TOKEN` | 中国官方服务，导出前人工复核 |

选源建议与逐源行为见 [sources.md](sources.md)；质量与跨源差异可用
`validate_boundary` 对比。

## 中国国界和省级边界如何合规获取？

中国国界不使用 Natural Earth：其画法按麦克马洪线绘制并缺失藏南。应使用天地图、本地官方
SHP 或阿里云 DataV，并在公开前按《地图管理条例》送审、标注审图号。仓库的精度证据显示：
阿里云 DataV 中国省级数据包含藏南、台湾与九段线要素，但平均段长 5.336 km 仍略高于 5 km
阈值；正式出版应优先使用国家基础地理信息中心 1:100 万 BOUA 或自然资源部标准画法图。
详见 [precision.md](precision.md)。

## 导出哪些格式？坐标系是什么？

支持 GeoPackage（`.gpkg`）、GeoParquet（`.parquet`）与 GeoJSON（`.geojson`）。GeoJSON
仅支持 EPSG:4326；GeoPackage 与 GeoParquet 可保留其他坐标系。每次导出都会写同名
`*.license.json`，记录该 dataset 的许可与义务。

## 如何在 GeoJSON、GeoPackage 与 GeoParquet 之间转换？

先获取或准备带 `manifest.json` 的数据集，再运行
`uv run geoboundary export <dataset_path> <output> --format gpkg|geoparquet|geojson`
（或 SDK `dataset.export(...)`）。导出必须通过许可门禁并写出 `<output>.license.json`；
GeoJSON 固定 EPSG:4326，GeoPackage 与 GeoParquet 默认沿用输入 CRS，SDK/MCP 导出可显式
指定目标 CRS。

## 许可门禁会阻断哪些导出？

每个 dataset 逐条读取 `boundaryLicense / licenseSource / licenseDetail`；未知或 `NA`
许可默认阻断导出，CGAZ 复合文件的许可义务取并集且默认阻断，天地图导出前需人工复核服务
条款。项目代码与文档为 MIT，但 MIT 不改变上游数据的许可义务。许可映射见
[sources.md](sources.md) 与 [THIRD_PARTY_NOTICES.md](../THIRD_PARTY_NOTICES.md)。

## 质量报告包含什么？精度阈值是多少？

质量报告包含几何有效性、覆盖完整性、跨源逐单元对比与精度画像。精度用 WGS84 测地线计算
顶点数、平均段长、最长段、最粗要素平均段长与面积；平均段长超过
`MAX_MEAN_SEGMENT_KM = 5.0` 时给出 WARN，不静默放行。安装 `quality` extra 后使用 GeoQC
后端，否则回退到内置 Shapely 检查并在报告中标注 `backend="builtin"`。

## 如何比较两个边界数据集，或检查拓扑与精度？

运行 `uv run geoboundary validate <dataset_path> --reference <reference_path> --json`
（或 `assess_dataset`、`GeoBoundary.validate`、MCP `validate_boundary`）。报告包含几何
有效性、空/重复几何、连续重复顶点、单元重叠、被包围缝隙、重投影后有效性、WGS84 测地线
精度画像（最粗要素平均段长超过 5 km 给 WARN）、覆盖缺失/多余单元，以及逐单元 IoU、
Hausdorff、对称差与面积误差。`geoboundary simplify` 另行给出简化前后偏差证据。详见
[precision.md](precision.md) 与 [api.md](api.md)。

## 是否支持离线校验与重放？

支持。每个 dataset 带 `manifest.json`、`lockfile.json` 与文件指纹；已缓存的数据可在无网络
环境下校验与重放。远程获取、缓存与锁文件的实现见
[reproducibility.md](reproducibility.md)。

## 如何在 Claude Desktop、Cursor 等 MCP 客户端中使用？

启动 `uv run geoboundary-mcp`，在客户端配置中注册该命令即可。MCP server 提供 6 个工具
（`resolve_region`、`fetch_boundary`、`get_job_status`、`cancel_job`、
`validate_boundary`、`export_boundary`）和 2 个资源（`geoboundary://sources`、
`geoboundary://natural-regions`）。完整部署与系统提示词见
[agent-deployment.md](agent-deployment.md) 与 [agent-protocol.md](agent-protocol.md)。

## 是否发布到 PyPI？如何安装？

项目尚未发布到 PyPI，请从源码安装：

```bash
git clone https://github.com/Neiyako/geoboundary.git
cd geoboundary
uv sync --locked --dev --extra quality
```

可选后端用 `--extra overture` 或 `--extra osm`。要求 Python 3.12+ 与
[uv](https://docs.astral.sh/uv/)。

## 数据会随 Python 包分发吗？

不会。wheel 与 sdist 不包含任何运行时边界数据集，`tests/`、`benchmarks/` 与
`*.geojson`、`*.gpkg`、`*.parquet` 也不进入发行包。数据在运行时获取并按 dataset 记录
许可。

## 如何引用 GeoBoundary？

软件引用元数据见 [CITATION.cff](../CITATION.cff)；同时必须遵守所获取上游数据的许可与署名
条款（见 dataset 的 `*.license.json` 与
[THIRD_PARTY_NOTICES.md](../THIRD_PARTY_NOTICES.md)）。制图样例还标注 Natural Earth、
OpenStreetMap、阿里云 DataV 与天地图等来源。

## 项目明确不做什么？

不内置或再分发边界数据集；不重建 GIS 引擎、catalog、绘图库或 Web 平台；不承诺上游数据
正确性；不做地址地理编码；不做 3D 渲染（仅 2D/2.5D 制图）。边界、目标与验收证据见
[requirements.md](requirements.md)。
