# 第三方组件与数据许可声明（THIRD_PARTY_NOTICES）

> 日期：2026-12-05
> 依据：`scripts/license_audit.py`（`uv run --no-sync python scripts/license_audit.py --json`）
> 与已安装包的元数据。以下内容是工程记录，不是法律意见。

## 1. 项目自身许可

项目代码与文档采用 **MIT License**，版权声明为 `Copyright (c) 2026 Neiyako`，全文见
[LICENSE](LICENSE)。决策记录见
[docs/architecture/adr-003-mit-license.md](docs/architecture/adr-003-mit-license.md)。

MIT 只覆盖本项目代码与文档，不覆盖：

- 运行时获取的边界数据；
- 第三方依赖；
- `tests/fixtures/` 中的测试数据；
- `maps/` 样例中的上游地图数据。

## 2. 运行时依赖（`project.dependencies`）

| 包 | 审计版本 | 许可证 | 备注 |
|---|---|---|---|
| pydantic | 2.14.4 | MIT | 冻结 Pydantic v2 模型基础 |
| httpx | 0.29.0 | BSD-3-Clause | HTTP 下载与 geoBoundaries API |
| geopandas | 1.2.1 | BSD-3-Clause | 矢量数据读写与投影 |
| pyogrio | 0.13.0 | MIT | GeoPackage/GeoParquet I/O 后端 |
| shapely | 2.2.0 | BSD-3-Clause | 几何校验与修复 |
| pyproj | 3.8.0 | MIT | CRS 与重投影 |
| pyarrow | 26.0.1 | Apache-2.0 | GeoParquet 与列式数据 |
| mcp | 2.3.0 | MIT | MCP Python SDK |
| pycountry | 26.2.16 | LGPL-2.1-only | 国家/ISO 记录；LGPL 义务随上游包分发 |
| antimeridian | 0.5.0 | Apache-2.0 | 跨 180° 几何拆分 |
| typer | 0.29.3 | MIT | CLI 入口（`geoboundary.cli:main`） |

说明：

- 上表版本是审计环境中的安装版本；发布包的版本约束以 `pyproject.toml` 与 `uv.lock` 为准。
- `scripts/license_audit.py` 只审计 `pyproject.toml` 声明的直接依赖；传递依赖由
  `uv.lock` 固定，分发者打包时应另行核对。CLI 栈的传递依赖包括 `click`
  （BSD-3-Clause）、`rich`（MIT）与 `shellingham`（ISC）。
- GeoPandas、Pyogrio、PyArrow 等上游 wheel 可能自带 GDAL/PROJ/Arrow 原生库；本项目不
  内置或重分发这些二进制，相关许可证与 NOTICE 以上游发行包为准。

## 3. 开发与文档依赖

| 包 | 用途 | 许可证 |
|---|---|---|
| pytest / pytest-asyncio | 测试 | MIT / Apache-2.0 |
| ruff | lint/format | MIT |
| mypy | 类型检查 | MIT |
| matplotlib | 制图脚本与渲染测试 | PSF-2.0（Matplotlib License） |

`matplotlib` 自 0.6.0 起进入 `dependency-groups.dev`；它不进入运行时依赖，也不随 wheel
强制安装。

## 4. 可选依赖（`project.optional-dependencies`）

| 包 | 版本 | 许可证 | Extra | 备注 |
|---|---|---|---|---|
| geoqc | 0.2.0 | MIT | `quality` | 固定 git commit `634c295ea558e61e9856d1950da49237cd0b6a08` |
| wkls | 1.4.0 | Apache-2.0 | `overture` | 许可来自 M2 元数据核对 |
| osmnx | 2.2.0 | MIT | `osm` | 许可来自 M2 元数据核对 |

可选依赖只在显式安装对应 extra 时进入环境；未安装时相关工具返回
`missing_optional_dependency`，不会静默降级。

## 5. 数据许可（不随包分发）

本项目不在 wheel/sdist 中打包运行时边界数据集；数据由适配器在运行时下载或读取，并在每个
dataset 的 `manifest.json` / `*.license.json` 中保留逐条许可、来源、版本与校验证据。

| 来源 | 许可要点 | 义务 |
|---|---|---|
| geoBoundaries | 逐条读取 `boundaryLicense / licenseSource / licenseDetail`；常见 CC BY 4.0、ODbL、Public Domain | 按每条记录署名；share-alike 时派生数据库义务 |
| Natural Earth v5.1.2 | Public Domain | 建议署名 “Made with Natural Earth” |
| OSM（osmnx / Overpass） | ODbL 1.0 | 署名与 share-alike |
| Overture Divisions（wkls） | ODbL 1.0 + CC BY 4.0 义务并集 | 署名与 share-alike |
| CGAZ | 复合文件没有 per-composite 许可；义务是组成记录许可的并集 | 不宣称单一许可；导出默认阻断 |
| 天地图 | 官方服务，需 `TIANDITU_TOKEN`；CGCS2000 | 遵守服务条款；导出前人工复核；公开图件送审 |
| 阿里云 DataV | 源自高德开放平台；用于中国国界/省界制图样例 | 公开图件送审并标注审图号；不声称官方标准画法图 |
| Zenodo 6784501 | CC BY 4.0（青藏高原范围） | 署名与许可提示 |
| AWS elevation-tiles-prod | SRTM/ETOPO/NED 衍生的 terrarium 瓦片 | 按上游说明署名 |

地图样例的逐图来源注记见 [maps/README.md](maps/README.md) 与各图右下角来源栏。
`maps/data/` 与 `maps/out/` 被 `.gitignore` 忽略，不随仓库分发。

## 6. 测试 fixture 与发行包边界

`tests/fixtures/` 中的 GeoJSON/ZIP 仅用于离线测试与契约验证，来源与逐条许可记录在
`tests/fixtures/README.md`，不是运行时数据，也不应作为发布内容再分发。

发行策略要求 wheel 与 sdist 都不包含 `tests/` 或 `*.geojson` / `*.gpkg` / `*.parquet`
数据集。0.6.0 构建实测：

- wheel（`geoboundary-0.6.0-py3-none-any.whl`）：不含测试与数据集，符合要求；
- sdist（`geoboundary-0.6.0.tar.gz`）：已在 `[tool.hatch.build.targets.sdist]` 排除
  `tests/` 与数据集文件，符合要求；
- CI 通过 `scripts/check_artifacts.py` 在 Ubuntu/macOS/Windows 上重复校验。

完整证据见 [docs/requirements.md](docs/requirements.md)、[docs/precision.md](docs/precision.md)
与 `docs/architecture/` 的里程碑记录。
