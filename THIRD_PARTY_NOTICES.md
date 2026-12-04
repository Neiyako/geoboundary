# 第三方组件声明（THIRD_PARTY_NOTICES）

> 日期：2026-12-04
> 依据：`scripts/license_audit.py`（`uv run --no-sync python scripts/license_audit.py --json`，
> 2026-12-04 执行；14 个直接依赖全部通过白名单）。许可证文本来自已安装包的元数据，不是法律意见。

## 1. 项目自身许可

项目代码与文档的许可证**尚未决定**（ADR-001《组合层优先》开放项 1）。仓库中没有 `LICENSE`
文件；本文件不授予项目自身代码或文档的任何使用权。在所有者确认前，不得假定项目适用 MIT、
Apache-2.0 或其他任何许可。

## 2. 运行时依赖（`project.dependencies`）

| 包 | 审计版本 | 许可证 | 备注 |
|---|---|---|---|
| pydantic | 2.14.4 | MIT | 冻结 Pydantic v2 模型基础 |
| httpx | 0.29.0 | BSD-3-Clause | HTTP 下载与 geoBoundaries API |
| geopandas | 1.2.1 | BSD-3-Clause | 矢量数据读写与投影 |
| pyogrio | 0.13.0 | MIT License | GeoPackage/GeoParquet I/O 后端 |
| shapely | 2.2.0 | BSD-3-Clause | 几何校验与修复 |
| pyproj | 3.8.0 | MIT | CRS 与重投影 |
| pyarrow | 26.0.1 | Apache-2.0 | GeoParquet 与列式数据 |
| mcp | 2.3.0 | MIT | MCP Python SDK |
| pycountry | 26.2.16 | LGPL-2.1-only | 国家/ISO 记录；LGPL 义务随上游包分发 |
| antimeridian | 0.5.0 | Apache-2.0 | 跨 180° 几何拆分 |
| typer | 0.29.3 | MIT | CLI 入口（`geoboundary.cli:main`） |

说明：

- 上表版本是审计环境中的安装版本；发布包的版本约束以 `pyproject.toml` 和 `uv.lock` 为准。
- `scripts/license_audit.py` 只审计 `pyproject.toml` 声明的直接依赖；传递依赖由
  `uv.lock` 固定，但其许可证需由分发者在打包时另行核对。CLI 栈的传递依赖包括
  `click`（BSD-3-Clause）、`rich`（MIT）与 `shellingham`（ISC），均在上游发行包中分发。
- GeoPandas、Pyogrio、PyArrow 等上游 wheel 可能自带 GDAL/PROJ/Arrow 原生库；本项目不
  内置或重分发这些二进制，相关许可证与 NOTICE 以上游发行包为准。

## 3. 可选依赖（`project.optional-dependencies`）

| 包 | 版本 | 许可证 | Extra | 备注 |
|---|---|---|---|---|
| geoqc | 0.2.0 | MIT | `quality` | 固定 git commit `634c295ea558e61e9856d1950da49237cd0b6a08`；审计时已安装 |
| wkls | 1.4.0 | Apache-2.0 | `overture` | 审计环境未安装（`not_installed`）；许可来自 M2 元数据核对 |
| osmnx | 2.2.0 | MIT | `osm` | 审计环境未安装（`not_installed`）；许可来自 M2 元数据核对 |

可选依赖只在显式安装对应 extra 时进入环境；未安装时相关工具返回
`missing_optional_dependency`，不会静默降级。

## 4. 数据许可（不随包分发）

本项目**不在 wheel 中打包任何运行时边界数据集**；数据由适配器在运行时下载或读取，并在每个
dataset 的 `manifest.json` / `*.license.json` 中保留逐条许可、来源、版本与校验证据。

| 来源 | 许可要点 | 义务 |
|---|---|---|
| geoBoundaries | 逐条读取 `boundaryLicense / licenseSource / licenseDetail`；常见 CC BY 4.0、ODbL、Public Domain，不能假设统一许可 | 按每条记录署名；share-alike 时派生数据库义务 |
| Natural Earth | Public Domain（v5.1.2） | 建议署名 “Made with Natural Earth” |
| OSM（osmnx） | ODbL 1.0 | 署名与 share-alike |
| Overture Divisions（wkls） | ODbL 1.0 + CC BY 4.0 义务并集 | 署名与 share-alike |
| CGAZ | 复合文件没有 per-composite 许可；义务是组成记录许可的并集 | 不宣称单一许可；导出默认阻断 |

完整证据见 `docs/research/license-audit.md`、`README.md` 与 `docs/architecture/` 的里程碑记录。

## 5. 测试 fixture 与发行包边界

`tests/fixtures/` 中的 GeoJSON/ZIP 仅用于离线测试与契约验证，来源与逐条许可记录在
`tests/fixtures/README.md`，不是运行时数据，也不应作为发布内容再分发。

发行策略要求 wheel 与 sdist 都不包含 `tests/` 或 `*.geojson` / `*.gpkg` / `*.parquet`
数据集。2026-12-04 的 0.5.0 本地构建实测：

- wheel（`geoboundary-0.5.0-py3-none-any.whl`）：不含测试与数据集，符合要求。
- sdist（`geoboundary-0.5.0.tar.gz`）：hatchling 默认文件收集仍带入整个 `tests/` 目录
  （含 `tests/fixtures/**/*.geojson` 与 Natural Earth ZIP），**当前不符合发布要求**；
  需在打包配置中排除 `tests/` 后重新构建。CI 已加入产物断言，未排除时构建步骤会失败。

在排除完成前，不得把当前 sdist 作为正式发行物发布。
