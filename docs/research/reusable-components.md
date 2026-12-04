# 可复用组件与自研边界

> 研究阶段 · 2026-12-04
> 原则：能依赖就不包装，能包装就不重写，能写进 Skill 就不写进代码。每个组件必须有明确职责；不引入“有趣但无用”的依赖。

## 0. 分类图例

| 类别 | 含义 |
|---|---|
| **直接依赖** | 在运行时 import，GeoBoundary 只做参数与结果适配 |
| **架构启发** | 借鉴设计模式，不复制代码 |
| **可选集成** | 仅在特定场景启用，默认不进入核心依赖 |
| **薄胶水** | GeoBoundary 必须自己写的小块代码（通常 50–350 行） |
| **放进 Skill** | 属于判断/策略/流程知识，不应硬编码 |
| **不采用** | 许可证、维护性、架构或安全原因明确排除 |

## 1. 直接依赖（运行时）

| 组件 | 版本/许可 | 职责 | 关键 API | 优先级 |
|---|---|---|---|---|
| GeoPandas | >=1.2 / BSD-3-Clause | GeoDataFrame、clip、sjoin、overlay、dissolve、to_crs、文件/Parquet I/O | `read_file`, `to_file`, `to_parquet`, `to_crs`, `clip`, `sjoin`, `overlay` | P0 |
| Pyogrio | >=0.13 / MIT | 矢量 I/O 引擎（GeoPackage/Shapefile/GeoJSON/FlatGeobuf） | `read_dataframe`, `write_dataframe`, `read_info`, `list_layers` | P0 |
| Shapely | >=2.1 / BSD-3-Clause（GEOS LGPL-2.1） | 平面几何、有效性、修复、简化、距离、STRtree | `is_valid`, `make_valid`, `simplify`, `coverage_simplify`, `hausdorff_distance`, `STRtree` | P0 |
| PyProj | >=3.7 / MIT | CRS、投影、轴序、大地测量 | `CRS.from_user_input`, `Transformer.from_crs(..., always_xy=True)`, `Geod` | P0 |
| pyarrow | >=21 / Apache-2.0 | GeoParquet、Arrow 交换、pyogrio `use_arrow` | `Table`, `parquet` | P0 |
| Pydantic | >=2 / MIT | 工具输入/输出、manifest、schema 生成 | `BaseModel`, `Field`, `model_json_schema` | P0 |
| MCP Python SDK | 官方 / MIT | MCP server/client 契约 | `FastMCP`, `Client`（测试） | P0 |
| Typer | >=0.16 / MIT | 可选 CLI | `Typer`, `Option` | P1 |
| antimeridian | 0.5 / Apache-2.0 | ±180° 分割/修复 | `fix_geojson`, `bbox`, `centroid` | P1 |
| pooch | 待依赖审计确认 | 静态数据哈希缓存/解压 | `create`, `retrieve`, `Unzip` | P1 |
| pycountry | LGPL-2.1（动态导入） | ISO2/ISO3/名称补全 | `countries.get`, `lookup` | P2 |

注意：

- **不要**把 `osgeo.gdal` 加入依赖：PyPI 仅 sdist，需要 libgdal/headers；pyogrio wheel 已带 GDAL。GDAL CLI 只作 fallback。
- **不要**同时安装 Fiona 与 pyogrio：两个 GDAL 副本会冲突。
- Shapely 不做 CRS；所有 CRS 操作走 PyProj/GeoPandas。
- `make_valid` 是拓扑修复，不是地理事实修复；必须记录原几何、方法、面积差、类型变化。
- pyproj wheel 不含 transformation grids；需要高精度转换时用 `TransformerGroup` 检查并显式下载/警告。

## 2. 架构启发（借模式，不复制代码）

| 来源 | 模式 | 如何用 |
|---|---|---|
| geoBoundaries | catalog + availability + snapshot + `files.json` + `X-Content-SHA256` | 直接消费；不建第二套 catalog/manifest/hash 基础设施 |
| geoBoundaries | 逐条 `boundaryLicense/licenseSource/licenseDetail` + 36 行许可矩阵 | 建立 `LicenseEvidence` 与聚合账本；不 vendoring 无许可的 CSV/PDF |
| wkls | `AmbiguousLocationError.candidates` + 可复制窄化链 | MCP resolve 返回 `resolved/ambiguous/not_found`；Skill 要求确认 |
| GeoQC | frozen `DatasetAuditResult` + `schema_version` + fingerprint/severity/repair_risk + issue layers | 直接适配报告；不另造报告模型；保留字段语义 |
| GeoDataCatalog | YAML source registry + typed status + retry + cache TTL | 可选获取；或借鉴其错误/重试设计 |
| geo-mcp-servers | `official` 必须由 `vendor_orgs/vendor_domain` 证明；health/漂移分级；生成文档 + CI 校验 | 用于 dataset-level source registry 的信任字段与 CI |
| geodatasets | 强制 hash + pooch registry + archive member 提取 | 静态 Natural Earth/测试 fixture |
| gisMcp | 传输层 `Client.call_tool` 测试；统一 outputs root + 文件路径返回 | MCP 契约测试与结果交付 |

## 3. 可选集成

| 组件 | 许可 | 场景 | 注意 |
|---|---|---|---|
| **wkls** | Apache-2.0；数据 ODbL | 区域解析 + Overture 几何 | 只覆盖 Overture 三级；几何 2–10s 不缓存；S3 只留两个 release；需固定版本/缓存 |
| **GeoQC** | MIT | 边界质量检查/修复报告 | 0.2.0 alpha；Python >=3.12；只 import 顶层 `geoqc.*`；pin + adapter 测试；整层读入 |
| **GeoDataCatalog** | MIT | WFS/REST/STAC 获取 | 0.1.0 未上 PyPI；18 个核心依赖；自带 geoBoundaries/OSM 边界路径不可用；固定 commit |
| **osmnx** | 待依赖审计确认；OSM 数据 ODbL | OSM 行政边界多边形 | 用 `features_from_place/features_from_polygon` + `boundary=administrative`；不要用 GeoDataCatalog 的 OSMNXLayer（会转 centroid） |
| **gisMcp** | MIT | 通用 GIS 原语（buffer/clip/raster） | 仅作隔离 stdio MCP 子进程；不 import；旧 pins；98 工具不适合主界面 |
| **pycountry** | LGPL-2.1 | 国家名/ISO 补全 | 动态导入；避免复制 pygeoboundaries 的 CC-BY-SA 字典 |
| **Cartopy / PyGMT / Matplotlib** | BSD-3 / BSD-3 / Matplotlib 自有协议 | 科研绘图 handoff | 只在 Skill 中教用法；不进运行时依赖；GeoBoundary 返回 GeoDataFrame/文件 |

## 4. 薄胶水（GeoBoundary 自己写的最小代码）

| 模块 | 内容 | 预估 | 验收 |
|---|---|---|---|
| `models.py` | `BoundarySource`、`BoundaryRecord`、`LicenseEvidence`、`FetchProvenance`、`QualityReport`、`DatasetManifest` | 150–250 行 | JSON Schema 生成；字段含 source/version/license/checksum/CRS/bbox |
| `sources/geoboundaries.py` | catalog 缓存/过滤、metadata 404 处理、下载、sha256 校验、逐条许可、provenance sidecar | 200–350 行 | SEN ADM1=14 要素；CHN ADM1；FRA ADM2=96；校验失败可复现 |
| `sources/natural_earth.py` | 静态 zip/GeoJSON + pooch hash + 简化级别（10m/50m/110m） | 80–150 行 | 下载哈希匹配；裁剪到 AOI 后统计 |
| `sources/osm.py`（可选） | osmnx `features_from_place/polygon` + `boundary=administrative` + admin_level | 100–150 行 | 返回多边形而非 centroid；关系组装成功 |
| `sources/overture.py`（可选） | wkls resolve + `to_arrow_table` + 版本固定/缓存 | 100–150 行 | 18 Franklin 歧义可枚举；几何缓存到 GPKG |
| `resolve.py` | wkls + geoBoundaries catalog + pycountry 合并候选；`resolved/ambiguous/not_found` | 100–150 行 | 不静默选择；候选带 source/level/path/id |
| `quality/geoqc_adapter.py` | `audit_geodataframe` + 报告映射 + schema_version/fingerprint | 100–200 行 | 输入有效/无效 fixture，报告可复现 |
| `quality/compare.py` | 同名/ISO/包含匹配 + 先重投影 + 复用 GeoQC IoU/Hausdorff/对称差 | 100–200 行 | 两源同单元对比，输出逐单元差异；CRS 不同先转换 |
| `quality/coverage.py` | 期望单元集 vs 实际集合；缺失/多余/几何差 | 80–150 行 | 人为删一个县，能报出缺失 |
| `quality/license.py` | 许可聚合、义务并集、未知/非标准许可标记 | 80–150 行 | 混合 CC BY + ODbL 输出显示 share-alike；未知不默认允许 |
| `security.py` | 私有 temp、entry/size caps、路径穿越拒绝、无 shell、HTTPS、超时 | 80–120 行 | 恶意 zip fixture 被拒绝；无文件写出 |
| `cache.py` | pooch/HTTP 缓存、内容哈希、ETag/Last-Modified（可选） | 80–120 行 | 二次请求命中；哈希不匹配报错 |
| `mcp_server.py` | 3–4 工具 + 1 resource；Pydantic 输入输出；结构化错误 | 200–300 行 | `Client.call_tool` 契约测试 |
| `skills/*/SKILL.md` | 5 个策略 Skill | 文档 | 每个引用的工具/参数真实存在 |

**不需要写**：GeoDataFrame 容器、格式解析、CRS 引擎、几何算法、拓扑规则引擎、通用下载框架、数据 catalog、文件 manifest 基础设施、绘图。

## 5. 放进 Skill 的知识

| Skill | 负责的判断 | 不负责 |
|---|---|---|
| `geoboundary-workflow` | 端到端顺序：理解→解析→确认→选源→获取→验证→报告；何时停止/追问 | 不实现 GIS 操作 |
| `region-resolution` | 国家/ADM/别名/多语言/自然区域；歧义必须确认；Overture 覆盖边界；自然区域需候选定义+来源 | 不猜边界多边形 |
| `source-selection` | 覆盖、ADM 级别、精度、权威性、新鲜度、许可、商用/再分发限制；硬约束优先，不给单一总分 | 不写 provider 代码 |
| `boundary-quality` | GeoQC profile/CRS/阈值；几何有效≠地理正确；NOT_RUN≠PASS；跨源差异/覆盖完整性；修复需人工复核 | 不实现规则引擎 |
| `scientific-export` | 输出格式（GeoPackage 默认/GeoParquet/GeoJSON/Shapefile）、CRS、简化、Cartopy/PyGMT/Matplotlib handoff、归属文本 | 不捆绑绘图库/GMT |

Skill 必须遵守：

- 只引用真实存在的 MCP 工具与参数；工具 schema 与 Skill 同步生成/测试。
- 不虚构数据源、不虚构下载成功、不把 `NA` 当许可。
- 对不确定的区域/许可/质量，明确说“不确定”并给候选/证据。

## 6. 不采用清单

| 对象 | 原因 |
|---|---|
| pygeoboundaries 作为核心 | 端点 404、ADM1 只取 `features[0]`、ADM0-only、无超时、缓存副作用、distutils、捆绑 CC-BY-SA 字典 |
| geoBoundaryBot 代码 | 无 LICENSE；不可 import；仅提交时 QA；zip/shell 不安全 |
| gisMcp 直接 import / 98 工具主界面 / save_results | 旧 pins；未类型化契约；错误模式不一致；保存伪造 CRS/transform |
| GeoQC FastAPI 上传服务 | 浏览器上传场景；本地 agent 应 import |
| GeoQC RuleEngine 作为扩展点 | canonical audit 不走它；会造无用间接层 |
| geodatasets 作为生产注册表 | 78 demo，61 个 license NA，无边界层级/版本 |
| mapshaper | 已发布简化几何；无需在客户端跑 |
| Fiona / osgeo.gdal | 与 pyogrio GDAL 冲突；PyPI GDAL 仅 sdist |
| 自建 catalog/manifest/version/hash | geoBoundaries 已提供；重复会漂移 |
| 自建 QA 规则引擎/GIS 引擎/绘图 | GeoQC/GeoPandas/Shapely/Cartopy/PyGMT 已覆盖 |
| 把数据集打包进 wheel | 许可/体积/更新问题；运行时下载+缓存 |

## 7. 最小依赖组合

**核心运行时**：

```
pydantic
httpx            # 或 requests；许可证需在依赖审计中确认
geopandas
pyogrio
shapely
pyproj
pyarrow
mcp
```

**质量（可选但推荐）**：

```
geoqc==0.2.0     # Python >=3.12；pin + adapter 测试
```

**区域解析（可选）**：

```
wkls             # 拉入 sedonadb/pyarrow/geoarrow；与 pyogrio 共装需 CI 验证
```

**获取（可选）**：

```
geodatacatalog @ git+<pinned-commit>   # 未上 PyPI；重依赖
osmnx                                   # OSM 边界
antimeridian
pooch
```

**开发**：

```
pytest, pytest-asyncio/anyio, respx, ruff, mypy, pip-licenses
```

**不要**把 Cartopy/PyGMT/Matplotlib、GIS MCP、DuckDB 放进核心运行时。

## 8. 集成风险与验收

| 风险 | 验收/缓解 |
|---|---|
| wkls + GeoQC 共装触发 pyarrow/GDAL 加载错误 | CI 中同时 import 两者并读一个本地 Parquet；确保 pyogrio 先可用 |
| GeoQC alpha API 变化 | 只 import 顶层导出；pin 0.2.0；快照 `DatasetAuditResult.to_dict()` |
| geoBoundaries catalog 未文档化 | 固定 snapshot + fallback 到 per-boundary endpoint；契约测试 |
| pygeoboundaries 静默丢要素 | 不使用；adapter 自己解析 FeatureCollection 并断言 `len(features)` |
| Overture 只留两个 release | 固定版本 + 缓存 + 报告版本；不承诺长期可重放 |
| GDAL 驱动缺失 | 明确支持格式列表；必要时 ogr2ogr fallback；不在进程内装 osgeo |
| 许可未知/复合 | 导出前检查；未知/NA 阻断或要求用户确认；复合输出列义务并集 |
| 任一依赖无许可证 | 依赖审计门禁；无许可证代码不复制 |
