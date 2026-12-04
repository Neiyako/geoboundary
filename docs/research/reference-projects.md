# 参考项目研究报告

> 研究阶段 · 2026-12-04
> 产品定位（用户 2026-12-04 明确）：**Skills + MCP 组合层**，复用现有开源项目，不重做一个 GIS 平台。
> 证据：固定提交 + 文件/行号或官方 URL；未执行参考仓库代码。
> 标签：证据 = `VERIFIED` / `PARTIALLY_VERIFIED` / `STRONGLY_SUPPORTED` / `HYPOTHESIS` / `INSUFFICIENT_EVIDENCE` / `NOT_RUN`；决定 = `PASS` / `CONDITIONAL_PASS` / `FAIL` / `OPTIONAL` / `DO_NOT_ADOPT` / `INSPIRATION` / `PATTERN`。

## 0. 结论摘要

**一句话：GeoBoundary 应做“边界数据能力层”，而不是“边界数据平台”。**

三个最有价值的参考项目：

1. **geoBoundaries** — 已经是完整的边界数据服务：catalog API 一次返回 719 条记录（ADM0–ADM5），每条记录含逐条 `boundaryLicense`、`licenseSource`、下载 URL、版本与 snapshot；`files.json` 提供 7,918 个文件的 sha256/bytes；`X-Content-SHA256` 可用于下载校验。GeoBoundary 只需约 200–350 行 HTTP 胶水 + 溯源/许可账本。
2. **wkls** — 已经是区域解析引擎：ISO/英文名链式访问、作用域搜索、父级/路径导航、`AmbiguousLocationError` 结构化候选、WKT/WKB/GeoJSON/Arrow 输出。GeoBoundary 只需 MCP 薄包装与“不得静默选择”的 Skill 策略。
3. **GeoQC** — 已经是边界质量引擎：空/无效几何、自交、环错误、重复顶点、重叠、缝隙、sliver、CRS/单位、属性规则、20 种拓扑规则、不可变报告与 issue 图层。GeoBoundary 只需适配器 + 三项补充检查（跨源逐单元一致性、覆盖完整性、溯源/许可）。

补充：**GeoDataCatalog** 是可靠的 WFS/REST/STAC 获取库，但其自带 geoBoundaries 层不可用、OSM 路径不产出边界多边形；适合作为可选获取依赖，不适合作为边界核心。

**不需要自建**：服务端数据 catalog、文件 manifest、版本/哈希基础设施、GIS 引擎、QA 规则引擎、下载框架、绘图库、98 个平铺 MCP 工具、数据镜像。客户端只保留每次下载的 `FetchReceipt` 与数据集级 `DatasetLockfile`（溯源收据，不是第二套 catalog）。

## 1. 方法与证据

- 参考仓库固定在具体提交，浅克隆后只读检查；未运行其代码或测试。
- 外部事实来自官方 API、官方文档、GitHub API、PyPI JSON；访问日期 2026-12-04。
- 证据格式：`path:line` 或 URL；在 `source-index.md` 中汇总。
- 许可结论见 `license-audit.md`；本文不重复法律判断。

## 2. Tier 1

### 2.1 GeoDataCatalog

**定位**：多协议地理数据获取库（WFS/WMS/WMTS/WCS/STAC/OSM/REST/Python 插件），MIT，0.1.0，未发布 PyPI。

**可复用面**：

- 公共 API：`load_catalog`、`GeoRequest`、`GeoDataCatalog.fetch/fetch_async`、`CatalogResults`、`LayerStatus`（`geodatacatalog/__init__.py:20-61`）。
- 可靠性机制：类型化状态、`Retry-After` 重试、WFS 分页、2×2 网格自动切分、边界去重、多 AOI 子请求、typed errors（`base.py:158-238`、`layers/wfs.py:209-360`、`catalog.py:185-241`）。
- 缓存：diskcache + TTL，默认 7 天/10GiB（`geodatacatalog.config.yml:8-10`）；缓存键含配置指纹与请求字段（`base.py:525-550`）。
- 测试：11 个测试模块、93 个测试函数，多个模块声明离线、无网络。

**边界场景缺口（关键）**：

- 自带 `geoboundaries` provider 不能工作：REST 处理器只识别 FeatureCollection/Feature/list/data key，而 geoBoundaries 返回单个 metadata 对象（含 `gjDownloadURL`），代码路径推断结果为 empty（`catalog.yml:705-714`、`layers/rest.py:182-188`、`SOURCES.md:388-394`；未执行其代码，NOT_RUN）。
- OSM 路径不产出行政边界：`osmnx.py:27-42` 把要素转成 centroid；Overpass 插件不做 relation→multipolygon 组装（`plugins/overpass.py:111-123,209-220`）。
- 无边界领域模型：无 admin level、ISO 交叉表、父子层级、期望要素数、有效性策略。

**许可/分发**：

- 软件 MIT；数据许可不在模型内（`explorer/registry.py:22-92` 无 license 字段）。
- 未发布 PyPI；需固定 commit 安装，且核心依赖较重（geopandas、owslib、pystac-client、rasterio、rioxarray 等 18 个）。

**结论：CONDITIONAL_PASS（可选获取依赖）**。

- 若需要 WFS/REST/STAC 获取，固定 commit 依赖，或把 geoBoundaries 写成 80–150 行 plugin（`PythonPluginLayer` 契约：`plugin.py:17-48`）。
- **不要 fork** 13k 行协议处理器；不要用其 CLI 作为 MCP 后端（无 `--json`）。
- 对 GeoBoundary 的边界主线，直接调 geoBoundaries HTTP API 更简单。

### 2.2 geoBoundaries

**定位**：全球行政边界数据集 + 数据服务，不是库。核心仓主要存数据与发布流程；构建/QA 脚本在 `geoBoundaryBot`。

**服务能力（2026-12-04 实测）**：

- `GET /api/catalog/current/boundaries`：1.7MB，719 条记录（ADM0–ADM5），每条含完整 metadata、`boundaryLicense`、`licenseSource`、`gjDownloadURL`、`simplifiedGeometryGeoJSON`、`staticDownloadLink`、`buildDate`。
- `GET /api/catalog/availability`：列出 gb20…gb80、current、nightly，含 snapshotId、boundaryCount、products、filesURL、sourceChanges。
- 版本化端点：`/api/gb80/...`、`/api/gb70/...`、`/api/gb40/...` 均可用；下载响应带 `X-GB-Snapshot` 与 `X-Content-SHA256`。
- `GET /data/current/files.json`：7,918 个文件，含 path/bytes/sha256/url；per-snapshot `manifest.json` 约 5.5MB。
- 简化几何已发布（mapshaper `-simplify dp interval=100 keep-shapes`，约 100m；吸附约 1m）；无需客户端再简化。

**ADM 覆盖（719 条记录）**：ADM0 233、ADM1 198、ADM2 180、ADM3 82、ADM4 22、ADM5 4；PRI 无 ADM0。ADM 覆盖随国家而异，必须运行时查询。

**产品现实**：README 仍写 gbOpen/gbAuthoritative/gbHumanitarian 可替换，但实测只有 gbOpen 可用；`gbAuthoritative`、`gbHumanitarian` 端点 404，catalog 的 products 均为 `['gbOpen']`。GeoBoundary 必须以运行时 catalog 为准，不能照抄 README。

**许可（关键）**：

- 719 条记录含 **24 种许可字符串**。完整分布（记录数、署名/ShareAlike/可再分发/需注明修改/特殊用途限制）见 `license-audit.md` §3.2：ODbL 1.0 213 条、CC BY 4.0 International 111 条、Public Domain 102 条、CC BY 3.0 IGO 95 条、CC BY 4.0（generic）53 条、CC BY-SA 2.0 33 条、CC0 25 条、CC BY 3.0 21 条；其余 16 种合计 66 条。Etalab、OGL、swisstopo、DL-DE-BY、INE、KOGL、Singapore ODL、Pixabay 等非标准许可必须人工复核。
- `gbLicenses.csv` 是 36 行兼容矩阵，含 gbOpen/gbAuthoritative/gbHumanitarian 资格与 attribution/share-alike/redistribution/indicate-changes/special-use 标志；但 **geoBoundaryBot 无 LICENSE**，不能整体 vendoring；应以 Skill 引用/链接。
- `releaseData/geoBoundariesOpen-meta.csv` 有 715 行，URL scheme 被剥离、licenseDetail 被清洗；不能作为许可/溯源事实源；应使用 live API。
- CGAZ 9 个二进制（GeoJSON/GPKG/ZIP，100–510MB）没有 per-composite metadata/license；其义务是各组成记录许可的并集，不能宣称单一许可。

**pygeoboundaries（官方生态客户端）— FAIL**：

- `_is_valid_adm` 调用 `/api/current/gbOpen/{ISO}/`，该端点今天返回 404；所有 per-country `get_adm/get_gdf` 在冷缓存下会抛 `KeyError`（`pygeoboundaries.py:27,61-70`）。
- 即使端点恢复，`get_adm` 只取 `features[0]`；SEN ADM1 实际 14 个要素，会静默丢 13 个（`pygeoboundaries.py:126-132`）。MLT ADM1 实测 68 个要素。
- `get_gdf` 硬编码 ADM0（`pygeoboundaries.py:203-259`）。
- 无超时、裸 except、print 错误、requests_cache 默认写当前工作目录、setup.py 使用已移除的 distutils。
- 捆绑的 `countries_iso_dict.py` 来自 `stefangabos/world_countries`（CC-BY-SA-4.0），与包本身 MIT 不同。

**geoBoundaryBot（构建/QA）**：

- 真实检查：zip 结构/shapefile sidecars；meta.txt 年份/ISO/ADM/精确许可/发布类型兼容/source URL；几何 EPSG:4326、经纬度范围、`is_valid` + `buffer(0)` 修复尝试、预览图（`gbZipCheck.py`、`gbMetaCheck.py:170-266`、`gbDataCheck.py:145-190`）。
- 不足：只在提交时检查，不检查已发布/简化/派生数据；无 feature count vs `admUnitCount`、重复/空要素检查；`unzipGB` 用 `extractall('tmp/')`，无 entry/size 上限；`os.system('git lfs pull --include=...')` 有 shell 注入面。
- **无 LICENSE**：代码不能复制；只能把检查清单转写为 Skill，并用自己的 shapely/geopandas 实现。

**结论：PASS（作为数据服务复用）**。

- 直接 HTTP 使用 catalog + per-boundary metadata + snapshot 文件；不要包 pygeoboundaries。
- 需要写约 200–350 行胶水：catalog 过滤、metadata 404 处理、下载 sha256 校验、逐条许可捕获、下载后校验、FetchReceipt/DatasetLockfile。
- 不要自建服务端 catalog/manifest/versioning/hash；geoBoundaries 的 `files.json`/snapshot manifest 是权威文件哈希源，客户端只记录溯源收据；不要镜像数据；不要运行 geoBoundaryBot 脚本处理不可信输入。
- CGAZ 只做 optional integration，必须显示“复合许可警告”，且走流式下载/后台任务。

### 2.3 gisMcp

**定位**：98 个平铺 GIS 工具的 FastMCP 服务器（Shapely 28、PySAL 18、Rasterio 18、GeoPandas 11、PyProj 11 + 数据下载/地图/保存）。

**问题（不要照抄）**：

- 工具数量是库 API 的镜像，不是用户意图；agent 难以选择。
- 输入/输出为未类型化 `Dict[str, Any]`，错误一半返回 dict、一半抛 `ValueError`；无 Pydantic、无 output schema。
- `save_results` 默认写 9 种格式、吞掉单格式失败、强制 EPSG:4326、给 GeoTIFF 伪造 `from_origin(0,0,1,1)`，仍返回 success。
- 依赖钉死：numpy<2、geopandas==1.1.1、rasterio==1.3.9、fiona==1.9.6、fastmcp==2.13.1；不适合直接 import。
- 唯一边界获取是 70 行 pygadm/GADM wrapper，只返回 `{status, file_path}`，无版本/许可/QA。

**可复用**：

- 传输层测试：`fastmcp.Client(server).call_tool(...)`，与真实模型走同一 schema/serialization 路径（`tests/conftest.py:21-25`、`test_shapely_functions.py:19-31`）。
- 文件输出契约：统一 outputs root、返回绝对路径、HTTP 模式 `/storage/download`；响应保持小，几何写文件。
- 作为**隔离的 stdio MCP 子进程**提供通用 GIS 原语（可选），不要作为库导入。

**结论：OPTIONAL / DO_NOT_IMPORT**。

## 3. Tier 2

### 3.1 wkls

**定位**：Overture 行政边界 SDK；Apache-2.0；1.4.0；依赖 sedonadb/pyarrow/geoarrow。

**能力**：

- 链式访问：`wkls.us.ca.sanfrancisco`；ISO/英文名；`.search()` 作用域搜索；`.parent`/`.path`；列表；`by_id`。
- 歧义：多行几何调用抛 `AmbiguousLocationError`；`.candidates` 是多行 `Wkl`；消息含可复制窄化链与 `by_id`（`core.py:68-91,563-658`；`tests/test_disambiguation.py:24-68`）。
- 格式：WKT/WKB/GeoJSON；`to_arrow_table()` 返回完整 Overture division_area schema + GeoArrow WKB OGC:CRS84（`core.py:1520-1583`）。
- 版本固定：`configure(overture_version=...)` 或 `WKLS_OVERTURE_VERSION`；S3 只保留最近两个 release。

**限制**：

- 只覆盖 Overture：country/dependency/region/county/locality/localadmin；最多 3 级；第 4 段是 parent narrower，不是更深行政级别（`core.py:939-958`；`scripts/generate_metadata.py:199-201`）。
- `search()` 是规范化子串匹配，不排序/不模糊；Levenshtein 只用于 did-you-mean。
- 几何每次从 S3 拉取，文档写 2–10 秒且不缓存；大州可 >1MB。
- Overture Divisions 数据是 **ODbL**（含 OSM），并含 geoBoundaries/Esri/LINZ 的 CC BY 4.0（见 `license-audit.md`）。

**结论：PASS（区域解析依赖）**。

- 用 wkls 做 resolve/search/candidates/geometry；MCP 返回 `resolved | ambiguous(candidates) | not_found` 判别结果。
- Skill 负责“不得静默选择、必须确认、Overture 覆盖边界”的策略。
- 缓存几何并固定 Overture 版本；对外说明网络延迟与版本漂移。

### 3.2 GeoQC

**定位**：类型化 GIS 质量工具包；MIT；0.2.0 alpha；Python >=3.12；依赖 geopandas/pyarrow/pyogrio/pyproj/shapely。

**能力**：

- 几何：空/无效、自交、环错误、重复顶点、重复要素。
- 拓扑：重叠、缝隙、sliver、最小面积、边界匹配、悬垂、精度网格等 20 种规则。
- CRS：存在性、允许列表、投影单位；metric 检查在无投影 CRS 时明确 skip，不猜。
- 报告：frozen `DatasetAuditResult`，含 status、quality_score、checks、score_deductions、issues；`to_dict()` 声明 `schema_version: "1.0"`；issue 图层含 fingerprint/severity/repair_risk/geometry_wkt/feature ids。
- 修复：before/after WKT、area/vertex delta、Hausdorff shape_shift、safe/review/dangerous 风险；`repair_geometries_safely` 只做重复顶点清理。
- API：`audit_dataset`、`audit_file`、`audit_geodataframe`、`audit_layers`、`load_quality_profile`、`write_issue_layers`、`compare_datasets`、`detect_spatial_duplicates`。

**限制**：

- 0.2.0 alpha；只有顶层 `geoqc` 导出被视为稳定；高级 API 可能变。需精确 pin + adapter 测试。
- `audit_dataset` 仍整层读入 GeoPandas；streaming 只在 FastAPI 几何校验路径，不是 canonical audit path。
- `compare_datasets` 做几何/属性/CRS/schema/聚合边界差异（added/removed/modified/unchanged）；CRS 不同只警告不重投影；无 provider/name/ISO 匹配；不在质量门内（`public_spatial.py:67`；`DatasetDifferenceReport`）。
- 无覆盖完整性（只查自身 union 的内部洞）、无数据集级 provenance/license。
- 与 wkls 共装：sedonadb 导入会加载 GDAL，可能触发 pyarrow `scheme file already registered`；装 pyogrio 可规避；Python 下限变 3.12。

**结论：CONDITIONAL_PASS（质量后端）**。条件：0.2.0 alpha 未上 PyPI，必须 pin git commit `634c295ea558e61e9856d1950da49237cd0b6a08` + adapter 测试 + Python >=3.12。

- 用 `audit_geodataframe`/`audit_dataset` 做边界质量；`QualityReport` 以 `DatasetAuditResult.to_dict()` 为 envelope，保留 schema_version/fingerprint/severity/repair_risk/quality_score（quality_score 仅信息，不作单一判定），只增加 comparison/coverage/provenance/license extensions；不另造平行报告模型。
- 只补三项：provider-aware 跨源对比、覆盖完整性、provenance/license。
- 不要采用 FastAPI 上传服务、RuleEngine 扩展点；不要自动应用重叠/缝隙修复到行政边界。

### 3.3 geo-mcp-servers

**定位**：125 个地理 MCP 服务器的 curated catalog（YAML + schema + health + skill），不是 GIS 引擎。

**可复用**：

- 机器可检查的信任字段：`official: true` 必须有 `vendor_orgs` 或 `vendor_domain`，CI 校验 URL host / GitHub owner。
- 健康分级：active/stale/archived/dead/hosted/unreachable/pending；带日期的 `health.json`。
- 漂移检测设计：gone/ownership CRITICAL、license HIGH、archived MEDIUM、new commits INFO；lockfile 对比。
- Skill 形态：读数据文件、按 category/tag 匹配、权衡 access/health、推荐 1–3 个或明确说没有；不凭空发明服务器。
- 生成文档 + CI `--check` 一致性模式。

**限制/反例**：

- 没有任何 boundary source（无 geoBoundaries/GADM/Natural Earth），无 boundary category；只有 PlaceRoot 提到 admin boundaries。
- `access` 枚举把服务器许可与数据开放性混在一起；不建模 dataset license/attribution/redistribution。
- drift lockfile 未提交，检测器实际无法触发；health 覆盖率 124/125，缺失项显示 “—”。
- health 用 repo push recency + URL liveness，不代表数据版本/新鲜度。

**结论：INSPIRATION + DISCOVERY DATA**。采用信任/健康/漂移/skill 模式，重铸为 dataset-level boundary source registry；不要把它当边界注册表。

### 3.4 geodatasets

**定位**：GeoPandas 的示例数据集注册表；BSD-3-Clause；78 个数据集；pooch 哈希缓存。

**可复用**：

- 元数据模式：`name, url, license, attribution, description, geometry_type, nrows, ncols, details, hash, filename, members`。
- 强制 hash + pooch registry + `Unzip(members=...)` + 缓存路径。
- 模糊名称查询 `Bunch.query_name`。

**限制**：

- 78 个数据集中 61 个 license 为字面 `NA`；无 bbox/CRS/admin level/ISO/version/validity 字段；只有 NYC boroughs、两个 ABS 条目、三个 Natural Earth 图层。
- 自述为 illustrative/educational，不是权威边界源。

**结论：PATTERN ONLY**。借 schema + pooch 机制，扩 bbox/level/ISO/version/license URL/provenance；不要作为生产边界注册表。

## 4. 支撑项目

### 4.1 pygeoboundaries — FAIL（不要作为核心）

见 2.2。MIT 代码，但 API 破坏、ADM1 截断、ADM0-only、无超时、缓存副作用、distutils、捆绑 CC-BY-SA 字典。仅作参考，或 fork 修复 ADM0 场景。

### 4.2 geoBoundaryBot — DO_NOT_COPY

无 LICENSE；构建管线是 k8s/PostGIS/git-LFS 数据工厂；QA 脚本不可 import、只查提交时、无 post-simplification 校验、解压/Shell 不安全。只把检查清单转写为 Skill。

### 4.3 gbWeb — 独立许可

网站模板 LICENSE 为 CC BY 3.0；与数据集许可无关。不要把它当数据许可依据。

## 5. 基础依赖蓝图

**最小核心**：GeoPandas + Pyogrio + Shapely + PyProj + pyarrow。

| 能力 | 归属 | 关键注意 |
|---|---|---|
| 矢量 I/O（GPKG/SHP/GeoJSON/FlatGeobuf） | `pyogrio.read_dataframe/write_dataframe` | pyogrio wheel 自带 GDAL，但驱动不全、版本可能旧；M/Z 会降级；不校验几何 |
| GeoParquet | GeoPandas/pyarrow | CRS 以 PROJJSON 存储；edges=planar；球面边被忽略 |
| CRS/轴序/投影/大地测量 | PyProj/PROJ | Shapely 不做 CRS；`Transformer.from_crs(..., always_xy=True)`；wheel 不含 transformation grids |
| 有效性/修复 | `shapely.is_valid/explain_validity/make_valid` | `make_valid` 是拓扑修复，不是地理事实；可能返回 GeometryCollection |
| clip/sjoin/overlay/sindex | GeoPandas/Shapely | clip 要求同 CRS，输出可能无效；sjoin 只警告不重投影 |
| 简化 | `shapely.simplify(preserve_topology=True)` / `coverage_simplify` | 后者要求无重叠、边匹配的 coverage |
| 距离/面积/Hausdorff | Shapely（平面）/ `pyproj.Geod`（大地） | 单位与椭球语义必须在 Skill 中说明 |
| 反经线 | `antimeridian` 包 | Shapely/GeoPandas 无原生处理；需 split/wrap 策略 |
| 大 SQL/GeoParquet | DuckDB spatial（可选） | 不是核心；自带 GDAL/PROJ，COPY SRS 不重投影 |

**不要采用**：`osgeo.gdal` Python 绑定（PyPI 仅 sdist，需 libgdal/headers）、Fiona（与 pyogrio 的 GDAL 冲突）、自写 GeoParquet/CRS/几何算法、把绘图库加入运行时（Cartopy/PyGMT 只在 Skill 中教 handoff）。

## 6. 跨项目结论

### 6.1 现有生态没有做的事（GeoBoundary 的最小自研范围）

1. **数据集级边界源注册表**：coverage、ADM levels、精度/简化、版本/日期、dataset license/attribution、QA 状态、endpoint。geo-mcp-servers 是 server-level；geodatasets 是 demo-level。
2. **带溯源的 fetch 契约**：source id、ADM level、dataset version/date、license/attribution、CRS、bbox、checksum、retrieval time。gisMcp/pygeoboundaries 都只返回 geometry/status。
3. **provider-aware 跨源逐单元对比**：同名/ISO/包含关系匹配、先重投影、逐单元 IoU/Hausdorff/对称差、报告哪一源不一致。GeoQC 有几何数学，无 provider 语义。
4. **覆盖完整性**：对照期望单元集（如某父级下全部县）判断缺哪些，而不是只查自身内部洞。
5. **许可/归属账本与阻断**：逐条记录许可、复合输出义务并集、非标准许可人工复核标志。
6. **安全下载/解压**：私有临时目录、entry/解压大小上限、拒绝绝对路径/`..`、无 shell 插值、SHA-256 校验。
7. **面向 agent 的 MCP 结果契约**：类型化 `resolved | ambiguous | not_found`、结构化错误、文件路径而非大 JSON。
8. **Skill 策略**：歧义确认、源/版本选择、许可/归属、QA 阈值、新鲜度、绘图 handoff。

### 6.2 采用建议（简表）

| 项目 | 判定 | 方式 |
|---|---|---|
| geoBoundaries | PASS | HTTP API 直接依赖；200–350 行 adapter；不自建 catalog/manifest |
| wkls | PASS | Python 依赖；MCP resolve 包装；Skill 管歧义 |
| GeoQC | CONDITIONAL_PASS | Python 依赖（pin git commit `634c295`；0.2.0 alpha 未上 PyPI）；adapter 输出 GeoQC envelope |
| GeoDataCatalog | CONDITIONAL_PASS | 可选获取依赖；不要 fork；如需 geoBoundaries plugin 80–150 行 |
| gisMcp | OPTIONAL | 隔离 stdio MCP 子进程；借测试/文件路径模式；不 import |
| geo-mcp-servers | INSPIRATION | 借信任/健康/漂移/skill；不做边界注册表 |
| geodatasets | PATTERN | 借 hash/pooch/schema；不做生产注册表 |
| pygeoboundaries | DO_NOT_ADOPT | 仅参考；或 fork 修复 |
| geoBoundaryBot | DO_NOT_COPY | 无许可；检查清单转 Skill |
| mapshaper | DO_NOT_ADOPT | 已发布简化几何；不在进程内跑 |

### 6.3 最大的架构风险

1. **范围膨胀**：又做 catalog、manifest、QA、GIS、MCP、SDK、CLI、绘图，最后每个都半成品。
2. **许可异质**：geoBoundaries 24 种许可、ODbL share-alike、Overture Divisions ODbL、CGAZ 无许可元数据；静默合并会制造法律风险。
3. **第三方客户端静默丢数据**：pygeoboundaries ADM1 只取 `features[0]`；这类 bug 与“质量优先”直接冲突。
4. **区域歧义/自然区域**：wkls 只覆盖 Overture 三级；Tibetan Plateau 等自然区域无权威边界，必须候选+来源+确认，不能 LLM 画多边形。
5. **上游不稳定**：geoBoundaries catalog 未写入静态 API 文档、仅 gbOpen；Overture 只留两个 release；GeoQC alpha。
6. **依赖冲突**：GDAL/SedonaDB/pyarrow 加载顺序；Python 3.12 下限；gisMcp 旧 pins。
7. **MCP/Skill 漂移**：工具 schema、Skill 文本、JSON Schema 三处不一致；需生成与契约测试。
8. **把几何有效当地理正确**：`make_valid`/`is_valid` 只说明拓扑，不说明边界事实。

### 6.4 建议的下一步（不在本轮实施）

1. 写 ADR-001（composition-first scope）与 ADR-002（工具面：M0 3 工具 + 1 resource；M1 起 4 工具 + 1 resource；异步启用时静态增加 `get_job_status`/`cancel_job`）。
2. 定义结果契约：`BoundarySource`、`BoundaryRecord`、`LicenseEvidence`、`FetchReceipt`、`DatasetLockfile`、`QualityReport`（GeoQC envelope）。
3. 实现 geoBoundaries HTTP adapter（catalog + snapshot + sha256 + per-record license）；离线 fixture 用合成或公有领域数据，真实 SEN ADM1（14 要素）、CHN ADM1、FRA ADM2 用 live/录制哈希测试，fixture 附许可清单。
4. 适配 GeoQC `audit_geodataframe`，保留 schema_version/fingerprint/severity。
5. 包装 wkls resolve/search，测试 18 个 Pennsylvania Franklin 歧义。
6. 建 3–4 个 MCP 工具 + 传输层契约测试。
7. 写 5 个 Skills，全部引用真实工具与参数。
8. 建离线 CI：单元、契约、几何回归、许可清单；不依赖实时数据源。

> 本轮只做研究，不开始实现；等待架构建议审阅。
