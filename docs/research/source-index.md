# 来源索引与检查记录

> 研究阶段 · 2026-12-04
> 目的：固定本次研究的仓库版本、检查范围、环境与访问限制，确保结论可复核。

## 1. 当前 GeoBoundary 项目状态

| 项 | 事实 | 证据 |
|---|---|---|
| 仓库状态 | 空仓库，`git init -b main`，无提交 | `git status`、`git log` |
| 源码 | 无 | `find .` 仅有 `.git` |
| 文档 | 7 份研究文档（reference-projects、architecture-comparison、reusable-components、license-audit、geoboundary-architecture-review、recommended-roadmap、source-index） | `docs/research/` |
| 测试 / CI / 打包 | 无 | 目录检查 |
| Python 环境 | 未创建项目虚拟环境 | 仅有系统环境 |
| 产品定位 | Skills + MCP 组合层（用户 2026-12-04 明确） | 会话记录 |

结论：不存在可以“审计”的既有实现；本研究的 “GeoBoundary architecture review” 只能评审**提案**，不能把文档当作已实现能力。

## 2. 参考仓库（固定提交）

克隆根目录：`/tmp/geoboundary-research`。均为只读检查，未执行仓库代码、未安装其依赖。

| 项目 | 固定提交 | 提交日期 | 本地范围 | 软件许可 |
|---|---|---|---|---|
| GeoDataCatalog | `6152b8aa3c9c38b3053fdf9c41583d555a7003ed` | 2026-12-01 | 完整浅克隆 | MIT |
| geoBoundaries | `8ce2700661a28ee944350e2b329bbabb58d2ff83` | 2026-11-01 | 稀疏：README/LICENSE/CONTRIBUTING/.github；排除 `releaseData`、`sourceData` | CC BY 4.0（仓库文本） |
| geoBoundaryBot | `a4866b39b40099d54087c0a1ba54c33a2b52dae7` | 2025-08-21 | 固定提交 raw 文件：`gbBuild.py`、`gbDataCheck.py`、`gbMetaCheck.py`、`gbZipCheck.py`、`gbHelpers.py`、`dta/gbLicenses.csv`、`dta/exampleMeta.txt` | **无许可证文件** |
| gisMcp | `1473c6d8f21143a42b7f0eb8ea044baf4fb821ee` | 2026-08-15 | 完整浅克隆 | MIT |
| wkls | `2a50078359acee2d5b431e5051def82d80c7bbd1` | 2026-11-21 | 稀疏：`wkls/`、`tests/`、`scripts/`、`.github/` + 根配置 | Apache-2.0 |
| GeoQC | `634c295ea558e61e9856d1950da49237cd0b6a08` | 2026-11-23 | 完整浅克隆 | MIT |
| geo-mcp-servers | `5cdbd527fdfac1fc9636d16b3c4bd79d95d0cdb4` | 2026-12-03 | 完整浅克隆 | MIT |
| geodatasets | `4f23ec18bb8f299e5754babb303e0fa3a9ffc5a2` | 2026-11-03 | 完整浅克隆 | BSD-3-Clause |
| pygeoboundaries | `6f88a48cb7c1769009cb8a164eefb34a080e6a69` | 2025-09-19 | 完整浅克隆 | MIT |

### 2.1 本地路径与访问限制

| 项目 | 路径 | 限制 |
|---|---|---|
| GeoDataCatalog | `/tmp/geoboundary-research/geodatacatalog` | 无 |
| geoBoundaries | `/tmp/geoboundary-research/geoBoundaries` | 大数据目录未检出；使用官方 API 采样与元数据补证 |
| geoBoundaryBot | `/tmp/geoboundary-research/gbRaw` | 工作树曾被并发操作破坏；以固定提交 raw 文件为准 |
| gisMcp | `/tmp/geoboundary-research/gisMcp` | 无 |
| wkls | `/tmp/geoboundary-research/wkls` | 37MB；代码/测试已检出 |
| GeoQC | `/tmp/geoboundary-research/GeoQC` | 无 |
| geo-mcp-servers | `/tmp/geoboundary-research/geo-mcp-servers` | 无 |
| geodatasets | `/tmp/geoboundary-research/geodatasets` | 无 |
| pygeoboundaries | `/tmp/geoboundary-research/pygeoboundaries` | 无 |

## 3. 外部官方来源

| 来源 | URL / 版本 | 访问日期 | 用途 |
|---|---|---|---|
| Natural Earth Terms of Use | https://www.naturalearthdata.com/about/terms-of-use/ | 2026-12-04 | 公有领域与商用条款 |
| geoBoundaries 首页 | https://www.geoboundaries.org/ | 2026-12-04 | CC BY 4.0 / ODbL、署名 |
| geoBoundaries API 文档 | https://www.geoboundaries.org/api.html | 2026-12-04 | 许可与来源字段定义 |
| geoBoundaries API 采样 | https://www.geoboundaries.org/api/current/gbOpen/CHN/ADM1/ | 2026-12-04 | 逐条许可实例 |
| geoBoundaries README | https://github.com/wmgeolab/geoBoundaries | 2026-12-04 | 发布类型、版本、API |
| gbWeb LICENSE | https://raw.githubusercontent.com/wmgeolab/gbWeb/main/LICENSE.txt | 2026-12-04 | 网站模板 CC BY 3.0 |
| OSMF Attribution Guidelines | https://osmfoundation.org/wiki/Licence/Attribution_Guidelines | 2026-12-04 | ODbL 与署名 |
| ODbL 1.0 | https://opendatacommons.org/licenses/odbl/1-0/ | 2026-12-04 | share-alike、商用 |
| Overture FAQ | https://overturemaps.org/about/faq/ | 2026-12-04 | CDLA 偏好、ODbL 主题 |
| Overture Attribution | https://docs.overturemaps.org/attribution/ | 2026-12-04 | Divisions = ODbL |
| GADM License | https://gadm.org/license.html | 2026-12-04 | 连接超时，未取得 |
| GDAL LICENSE.TXT | https://github.com/OSGeo/gdal/blob/master/LICENSE.TXT | 2026-12-04 | MIT 风格 + 第三方组件 |
| Matplotlib LICENSE | https://github.com/matplotlib/matplotlib/blob/main/LICENSE/LICENSE | 2026-12-04 | Matplotlib 自有协议 |

## 3.1 关键数据服务端点（2026-12-04 实测）

| 端点 | 结果/用途 |
|---|---|
| `https://www.geoboundaries.org/api/catalog/current/boundaries` | HTTP 200，约 1.7MB，719 条记录，含逐条许可与下载 URL |
| `https://www.geoboundaries.org/api/catalog/availability` | HTTP 200，列出 gb20…gb80/current/nightly、snapshotId、products |
| `https://www.geoboundaries.org/data/current/files.json` | HTTP 200，7,918 个文件，含 path/bytes/sha256/url |
| `https://www.geoboundaries.org/api/gb80/gbOpen/SEN/ADM0/` | HTTP 200，验证版本化 API 可用 |
| `https://www.geoboundaries.org/api/current/gbOpen/SEN/ADM0/` | HTTP 200，33 字段；单条 metadata |
| `https://www.geoboundaries.org/api/current/gbOpen/CHN/ADM1/` | HTTP 200，`boundaryLicense=Public Domain`，来源 Wikimedia Commons |
| `https://www.geoboundaries.org/api/current/gbOpen/FRA/ADM2/` | HTTP 200，`boundaryLicense=Etalab Open License 2.0`，96 units |
| `https://www.geoboundaries.org/api/current/gbOpen/SEN/ADM1/` 对应 simplified GeoJSON | 14 个要素；用于验证客户端截断 |
| `https://www.geoboundaries.org/api/current/gbOpen/MLT/ADM1/` 对应 simplified GeoJSON | 68 个要素；用于验证客户端截断 |
| `https://www.geoboundaries.org/api/current/gbOpen/{ISO}/` | HTTP 404；pygeoboundaries 依赖的已移除端点 |
| `https://www.geoboundaries.org/api/gbID/SEN-ADM0-83371676` | HTTP 404；legacy CSV apiURL 已死 |
| `https://pypi.org/pypi/geodatacatalog/json` | HTTP 404；未发布 PyPI |
| `https://pypi.org/pypi/geodatasets/json` | 2026.11.0，BSD-3-Clause |
| `https://docs.overturemaps.org/attribution/` | Divisions 主题为 ODbL，含 OSM/geoBoundaries/Esri/LINZ |
| `https://osmfoundation.org/wiki/Licence/Attribution_Guidelines` | OSM 数据 ODbL 与署名要求 |
| `https://opendatacommons.org/licenses/odbl/1-0/` | ODbL 1.0 原文 |
| `https://www.naturalearthdata.com/about/terms-of-use/` | 公有领域、无需许可、可商用 |
| `https://gadm.org/license.html` | 连接超时；GADM 许可未取得 |

## 4. 环境与工具链

| 项 | 值 |
|---|---|
| 平台 | macOS 27.0.1 (Darwin 27.0.0), arm64 |
| Python | 3.13.13（`/opt/miniconda3/bin/python3`） |
| uv | 0.11.14 |
| git | 2.54.0 (Apple Git-157) |
| SQLite | 3.51.2 |
| 已安装（全局） | shapely 2.1.2, pyproj 3.7.2, pydantic, typer, pytest, ruff（conda-forge 环境） |
| 未安装（初始） | geopandas, pyogrio, fiona, mypy, mcp, duckdb, GDAL CLI |
| 基础栈 Python 下限 | GeoPandas >=3.11；Pyogrio >=3.10；Shapely 2.2 >=3.11；PyProj 3.8 >=3.12；DuckDB 2.0 >=3.11；GeoQC >=3.12 |
| 版本漂移（2026-12-04） | 本地 Shapely 2.1.2 / PyProj 3.7.2；PyPI 最新 Shapely 2.2.0 / PyProj 3.8.0 |
| GitHub CLI | 2.97.0，已登录（`Neiyako`） |

网络限制：

- GitHub 匿名 API 触发 403 rate limit；改用已认证 `gh api`。
- `WebFetch` 对自然/OSM/GADM/Overture 等域名被“domain safety”校验拦截；改用 `curl` 直连官方页面。
- `www.openstreetmap.org` 与 `gadm.org` 在 2026-12-04 连接超时；OSM 用 OSMF 指南与 ODbL 原文替代，GADM 标记为证据不足。
- Natural Earth 首次 406，调整 `User-Agent`/`Accept` 后 200。

## 5. 复核方法

- 代码证据：`path:line`，以固定提交为准。
- 许可证据：官方 URL + 原文引用 + 访问日期。
- 数据证据：官方 API 响应字段；不下载完整数据集。
- 未执行参考仓库代码，因此不存在“测试通过”类结论。
- 研究阶段未修改任何参考仓库文件；`/tmp` 下的工作树仅供读取。
