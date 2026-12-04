# 架构对比矩阵

> 研究阶段 · 2026-12-04
> 目的：在“Skills + MCP 组合层”定位下，比较各参考项目的可复用性，而不是评选最强的 GIS 平台。
> 评级：● 强 / ◐ 部分 / ○ 缺失或不可用 / — 不适用。评级附证据或限制说明；不使用数字总分。

## 1. 能力矩阵

| 维度 | geoBoundaries | GeoDataCatalog | gisMcp | wkls | GeoQC | geo-mcp-servers | geodatasets | GeoBoundary 应做什么 |
|---|---|---|---|---|---|---|---|---|
| 区域解析 | ◐ 仅国家/ADM + ISO/英名映射；无自然区域 | ○ 仅 geocode AOI | ○ 3 个别名后直传 pygadm | ● 链式/搜索/父级/歧义候选；限 Overture 三级 | ○ | ○ | ○ | 薄包装 wkls + geoBoundaries catalog；Skill 管歧义/自然区域 |
| Provider 抽象 | — 数据服务本身 | ● YAML + Python plugin + 多协议 | ◐ 按库分模块，不是 provider 抽象 | — 单一 Overture | — | ◐ server catalog，不是 dataset | ◐ 简单 registry | 数据集级 source registry（小 schema），不建插件框架 |
| 数据发现 | ● catalog 719 条 + availability | ● 159 sources + 搜索 | ◐ 数据管线需显式调用 | ◐ 列表/搜索 Overture | — | ● 125 MCP servers | ◐ 78 demo datasets | 只需边界源短名单 + 官方 catalog |
| 数据获取 | ● 版本化 API + snapshot + files.json | ● WFS/REST/STAC/OSM 传输 | ◐ GADM/GBIF/ERA5 等下载 wrapper | ● Overture S3 几何（2–10s） | — | — | ● pooch 下载 | geoBoundaries adapter + 可选 GeoDataCatalog；不建下载框架 |
| 几何处理 | ◐ 发布简化几何；无客户端校验 | ◐ clip 到 AOI | ● 通用 Shapely/GeoPandas/Rasterio 工具 | ◐ WKT/WKB/GeoJSON/Arrow；无 QA | ● 有效性/拓扑/修复 | — | — | 委托 GeoPandas/Shapely/GeoQC；只写边界语义 |
| 质量保证 | ◐ 提交时 QA；不查发布/派生 | ○ 仅 typed errors | ○ 无 QA | ○ | ● 475 tests、20 拓扑规则、不可变报告 | ◐ 健康/漂移，不是数据质量 | ○ | 用 GeoQC；补跨源对比/覆盖完整性/溯源许可 |
| 溯源 | ● per-record license/source/date/id；server-side | ○ 无 license 字段 | ○ 只 status/file_path | ◐ version/path；无 license | ◐ 报告 metadata；无 source/license | ◐ 信任/漂移字段 | ◐ hash + license（61 NA） | 带 provenance 的 fetch 契约 + manifest sidecar |
| 缓存 | — server-side snapshot | ● diskcache TTL；静态资源弱 | ◐ storage root | ○ 几何不缓存 | — | ● health.json | ● pooch hash cache | 组合 pooch/HTTP cache；不建第三个缓存框架 |
| MCP 集成 | ○ | ○（可 wrap） | ● 98 工具但反模式 | ○（可 wrap） | ○（可 wrap） | ● catalog + skill | ○ | 3–4 个意图级工具 + 1 resource |
| Python SDK | ◐ pygeoboundaries 已坏 | ● 小而稳的 API | — | ● 强、链式 | ● 强、类型化 | — | ● get_path/get_url | 薄 core，MCP/CLI 共用 |
| CLI | ○ | ◐ 人类可读，无 JSON | ○ | ○ | ● check/audit/fix，退出码 | ◐ 维护脚本 | ○ | 可选 Typer CLI，输出 JSON |
| 测试 | — 数据仓库 | ● 93 离线测试 | ● 105 传输层测试 | ● 歧义/层级测试 | ● 475 tests、覆盖率门 90.25% | ◐ schema/CI/health | ◐ 轻量 | 离线 fixture + MCP 契约测试 |
| 许可 | ◐ 逐条 24 种；CGAZ 无元数据 | ● MIT 代码；数据无 license | ● MIT；数据无 license | ● Apache-2.0；数据 ODbL | ● MIT | ● MIT；access 混淆 | ● BSD-3；数据 61 NA | 许可账本 + 导出阻断 |
| 可维护性 | ● 活跃数据服务 | ◐ 0.1.0、未上 PyPI、依赖重 | ○ 旧 pins、fork | ● 活跃 1.4.0 | ◐ 0.2.0 alpha | ● 活跃 catalog | ● 活跃 demo | 固定版本 + 契约测试 |

## 2. 按维度的关键证据与限制

### 2.1 区域解析

- **wkls**：最强。`Wkl` 支持链式/搜索/父级/路径；`AmbiguousLocationError.candidates` 直接给 agent 结构化候选（`wkls/core.py:68-91,563-658`）。限制：只覆盖 Overture 的 country/region/county/locality/localadmin，最多 3 级；`search()` 是子串匹配不排序；几何 2–10s 且不缓存。
- **geoBoundaries**：有 234 个 ISO3→英文名，但无自然区域/别名消歧；ADM 覆盖国家差异大（ADM5 仅 4 条）。
- **GeoDataCatalog**：`geocode_aoi` 可把地名变 AOI，但不是行政层级解析。
- **GeoBoundary 结论**：wkls 做解析，geoBoundaries 做国家/ADM 交叉验证；自然区域（高原/山脉/流域）必须用“候选定义 + 来源 + 用户确认”，不能用 LLM 画多边形。

### 2.2 Provider 抽象与数据发现

- **GeoDataCatalog** 的 YAML + plugin 是唯一成熟的多协议抽象；但 13k 行、18 个核心依赖、0.1.0 未发布 PyPI；自带 geoBoundaries 层因 REST 处理器不认识 metadata→download URL 而返回空。
- **geo-mcp-servers** 的 catalog 是 server-level，字段无 coverage/ADM/version/dataset license；零个 boundary source。
- **geodatasets** 是 demo-level，78 条中 61 条 license 为 `NA`。
- **GeoBoundary 结论**：不要建通用 provider 框架；建一个 **dataset-level boundary source registry**（YAML/JSON，10–15 字段），用 CI schema 校验；采集逻辑按 provider 写 80–200 行 adapter。

### 2.3 数据获取

- **geoBoundaries** 已提供 catalog/availability/files.json/snapshot/hash；这是最强的“不要重造”证据。一个 1.7MB catalog GET 可替代 pygeoboundaries 的 per-country 调用。
- **GeoDataCatalog** 适合 WFS/REST/STAC；其 geoBoundaries 与 OSM 边界路径均不可用。
- **wkls** 从 Overture S3 拉几何，慢且不缓存；需要 GeoBoundary 自己的缓存/固定版本。
- **gisMcp** 的下载 wrapper 只返回 `{status, file_path}`，无许可/版本，是反例。
- **GeoBoundary 结论**：geoBoundaries 直连 HTTP；Natural Earth 用静态文件/pooch；OSM 用 osmnx（不要用 GeoDataCatalog 的 OSM 层）；Overture 可选 wkls；CGAZ 大文件流式/后台。

### 2.4 几何处理与 QA

- **GeoPandas/Shapely/PyProj/Pyogrio** 已覆盖 I/O、CRS、有效性、clip、sjoin、simplify、距离；GeoBoundary 不应写算法。
- **GeoQC** 已覆盖边界 QA 的大部分；但 `audit_dataset` 整层读入、`compare_datasets` 不重投影/无 provider 语义、无覆盖完整性/溯源。
- **geoBoundaries** 的 QA 是提交时脚本，不能 import；`buffer(0)` 修复只说明拓扑可修，不说明地理正确。
- **GeoBoundary 结论**：GeoQC 做后端；补三项薄检查（跨源逐单元、覆盖完整性、provenance/license）；不建规则引擎。

### 2.5 溯源与许可

- **geoBoundaries** 是唯一提供逐条 `boundaryLicense/licenseSource/licenseDetail` 的服务；但 CGAZ 无 per-composite 元数据，CSV 有 URL scheme 剥离。
- **geodatasets** 有 hash + license 字段，但 61/78 为 `NA`，不能当授权。
- **geodatacatalog/gisMcp** 完全不建模数据许可。
- **geo-mcp-servers** 把 server license 与 data openness 混为一个 `access` 枚举。
- **GeoBoundary 结论**：许可账本是核心差异化，不是附属功能；每个输出携带 license/attribution/version/checksum/retrieval time；复合输出显示义务并集；未知许可不得默认允许。

### 2.6 MCP 与 Skill

- **gisMcp** 证明“把库 API 平铺成 98 个工具”会让 agent 难以选择，且契约未类型化。
- **geo-mcp-servers** 证明“零工具 Skill + 数据文件”也能提供发现/推荐能力；其 Skill 明确“没有就直说，不要发明”。
- **GeoBoundary 结论**：3–4 个意图级工具（`resolve_region`、`fetch_boundary`、`validate_boundary`、可选 `export_boundary`）+ 1 个 `boundary_sources` resource；`get_job_status` 仅在异步大下载时增加。其余策略放 Skills。

## 3. 组合适配度矩阵

| 项目 | 最适合的角色 | 明确不要 | 预估胶水 |
|---|---|---|---|
| geoBoundaries | 主数据服务（catalog/metadata/download） | pygeoboundaries 核心；geoBoundaryBot 代码；CGAZ 单许可叙事 | 200–350 行 |
| wkls | 区域解析 + Overture 几何 | 非 Overture/更深层级；无缓存高频调用 | 100–150 行 |
| GeoQC | 质量后端 + 报告 schema | FastAPI 上传服务；RuleEngine 扩展点；自动边界修复 | 100–200 行 |
| GeoDataCatalog | 可选 WFS/REST/STAC 获取 | 边界 catalog；fork；CLI 解析 | 80–150 行（plugin） |
| gisMcp | 隔离的通用 GIS MCP 子进程 | 直接 import；98 工具主界面；save_results | 0（子进程） |
| geo-mcp-servers | 信任/健康/漂移/Skill 模式 + 邻近服务器发现 | 边界数据集注册表；access 许可模型 | 数据文件 |
| geodatasets | 元数据/hash/pooch 模式 + 测试 fixture | 生产边界注册表 | 数据文件 |
| pygeoboundaries | 参考 | 生产依赖 | 0 |
| geoBoundaryBot | 检查清单参考 | 代码复制/运行 | 0 |
| 基础栈 | 所有 GIS 操作 | 自写引擎/格式/算法 | 0 |

## 4. 现有生态的空白（GeoBoundary 的唯一自研区）

| 空白 | 现有最接近 | 为什么不够 | 最小实现 |
|---|---|---|---|
| 数据集级边界源注册表 | geo-mcp-servers（server-level）、geodatasets（demo） | 无 coverage/ADM/version/dataset license/QA | 10–15 字段 YAML + CI schema |
| 带 provenance 的 fetch 契约 | geoBoundaries API（server-side）、wkls（几何） | 没有客户端侧统一信封 | Pydantic `BoundaryRecord` + sidecar |
| provider-aware 跨源对比 | GeoQC `compare_datasets` | 不重投影、无 name/ISO/provider 匹配、不在质量门 | 100–200 行匹配 + 复用 GeoQC 几何数学 |
| 覆盖完整性 | GeoQC `TOP-NO-GAP` | 只查自身内部洞，不查期望单元缺失 | 期望单元集 + 集合/几何差 |
| 许可/归属账本 | geoBoundaries 逐条 metadata | 无聚合、无阻断、复合输出无义务并集 | license 模型 + policy + Skill |
| 安全下载/解压 | 无 | pygeoboundaries/geoBoundaryBot 均有风险 | 私有 temp + caps + sha256 + 无 shell |
| MCP 结果契约 | gisMcp（未类型化） | 无 schema/错误/文件路径规范 | 3–4 工具 + Pydantic + 契约测试 |
| Skill 策略 | geoDataCatalog/geo-mcp-servers 有雏形 | 非边界专用 | 4–5 个边界 Skill |

## 5. 结论

- **架构上不要比赛功能数量**：GeoBoundary 的竞争力来自“让 agent 可靠地组合这些工具”，而不是再实现它们。
- **最危险的对比结论**：如果 GeoBoundary 按原 19 部分规格全量建设，它会同时弱于 geoBoundaries（数据）、wkls（解析）、GeoQC（QA）、GeoPandas（GIS）、GeoDataCatalog（获取），且维护成本高一个数量级。
- **最小可行组合**：geoBoundaries HTTP + wkls + GeoQC + GeoPandas/Pyogrio + 4 个 MCP 工具 + 5 个 Skill + 许可/溯源账本。
