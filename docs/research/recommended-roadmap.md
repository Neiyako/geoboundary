# 建议路线图（M0–M5）

> 研究阶段 · 2026-12-04
> 前提：GeoBoundary 定位为 **Skills + MCP 组合层**；不重建 catalog/GIS/QA/绘图平台。
> 规模：S（几天）/ M（1–2 周）/ L（2–4 周+），不承诺具体日期。
> 每个 Milestone 必须通过实际测试才能宣布完成；`NOT_RUN ≠ PASS`。

## 0. 路线图总览

| 阶段 | 主题 | 核心交付 | 规模 | 验收门槛 |
|---|---|---|---|---|
| M0 | 组合层地基 | 结果契约 + geoBoundaries adapter + 3 个 MCP 工具 + 1 个 Skill + 离线 fixture | M | SEN ADM1=14 要素；许可/sha256/snapshot 可追溯；MCP 契约测试通过 |
| M1 | 获取与许可 | source registry + Natural Earth + export + license ledger + 4 个工具 | M | 两源获取；导出 GPKG/GeoParquet；未知许可被阻断 |
| M2 | 区域解析与处理 | wkls resolve + 歧义协议 + 自然区域注册表 + OSM 可选 + 3 个 Skills | M | 歧义返回候选不静默选择；OSM 返回多边形非 centroid |
| M3 | 质量与可复现 | GeoQC 全量适配 + 跨源对比 + 覆盖完整性 + manifest/lockfile + 5 个 Skills | L | 跨源逐单元差异；缺失单元可检出；离线重放 |
| M4 | Agent 表面 | 4–5 工具 + 1 resource + 异步 CGAZ + 安全检查 + 契约/技能测试 | M | 恶意 zip 被拒；job 可取消；Skill 引用的工具全部存在 |
| M5 | 生态与发布 | Python SDK、CLI、Cartopy/PyGMT 示例、文档、CI、release | L | 示例可运行；CI 全绿；无数据打包；许可审计通过 |

**不进入路线图**：自建数据 catalog、文件 manifest 基础设施、GIS 引擎、QA 规则引擎、绘图库、数据镜像、Web 应用、98 个平铺工具。

## 1. M0 — 组合层地基

### 目标

用最小垂直切片证明“组合层可行”，而不是先搭完整架构。

### 交付

1. ADR-001（composition-first scope）与 ADR-002（MCP 工具预算）。
2. Pydantic 结果契约：`BoundarySource`、`RegionCandidate`、`BoundaryRecord`、`LicenseEvidence`、`FetchProvenance`、`QualityReport`、`DatasetManifest`。
3. `sources/geoboundaries.py`：
   - catalog 缓存与过滤（ISO/ADM）。
   - per-boundary metadata 404 处理。
   - `simplifiedGeometryGeoJSON` / `gjDownloadURL` 下载。
   - `sha256` / `X-Content-SHA256` 校验。
   - 逐条 `boundaryLicense/licenseSource/licenseDetail` 捕获。
   - 下载后 `feature_count` vs `admUnitCount` 断言。
4. MCP 工具：`resolve_region`（先只支持 geoBoundaries ISO/名称）、`fetch_boundary`、`validate_boundary`（GeoQC 适配）。
5. 1 个 Skill：`geoboundary-workflow`（最小版）。
6. 离线 fixture：SEN ADM1（14 要素）、CHN ADM1、FRA ADM2（96）。
7. MCP 契约测试：`Client.call_tool` 走真实 schema。

### 验收

- `fetch_boundary(SEN, ADM1)` 返回 14 个要素，不是 1 个。
- manifest 含 `release`、`snapshotId`、`source_url`、`sha256`、`license`、`retrieved_at`。
- 篡改下载文件后校验失败，错误可读。
- `validate_boundary` 对无效几何给出 FAIL 与证据；`not_run` 不计 PASS。
- 无网络时 fixture 测试通过；live 测试单独标记。

### 明确不做

- 不做 wkls/OSM/Overture/CGAZ。
- 不做自然区域。
- 不做 CLI/SDK。
- 不做缓存框架（先用简单内容哈希缓存）。

## 2. M1 — 获取、注册表与许可

### 目标

把“能取一个源”扩展为“可比较的多个源”，并把许可变成硬约束。

### 交付

1. dataset-level source registry（YAML/JSON）：id、name、provider、coverage、levels、variants、endpoint、license、attribution、authority、freshness、status。
2. Natural Earth adapter：10m/50m/110m，pooch hash，AOI 裁剪。
3. `export_boundary`：GeoPackage（默认）、GeoParquet、GeoJSON；保留 CRS/属性/图层；输出 attribution/license summary。
4. License ledger：
   - 逐条记录许可；
   - 复合输出义务并集；
   - 未知/`NA`/非标准许可阻断或要求确认；
   - ODbL share-alike 提示。
5. 第 2 个 Skill：`source-selection`。
6. 工具数：4（resolve/fetch/validate/export）+ resource。

### 验收

- 同一区域可从 geoBoundaries 与 Natural Earth 获取，输出各自 license/provenance。
- 混合 CC BY + ODbL 输出时，摘要显示 share-alike 与 attribution，不静默合并。
- 未知许可不会默认“允许”。
- GeoPackage 在 QGIS/GeoPandas 中可读；CRS/图层/属性正确。
- 导出不包含未经许可的数据。

## 3. M2 — 区域解析与处理

### 目标

让 agent 能处理“国家/省/市/自然区域/自定义多边形”，并明确歧义。

### 交付

1. `resolve_region` 扩展：wkls（Overture）+ geoBoundaries + pycountry 合并候选。
2. 歧义协议：`resolved | ambiguous(candidates) | not_found`；候选含 source/level/path/id/bbox/definition_note。
3. 自然区域注册表：高原/山脉/流域/海域的策展定义 + 来源 + 版本；不生成 LLM 多边形。
4. OSM 可选 adapter：osmnx `features_from_place/features_from_polygon` + `boundary=administrative` + admin_level；返回多边形，不转 centroid。
5. 第 3、4 个 Skills：`region-resolution`、`boundary-quality`。
6. 反经线/多部件/空洞处理：用 antimeridian + Shapely，记录策略。

### 验收

- 查询 “Franklin, PA” 返回多个候选，不静默选一个；用户确认后可按 id/path 取几何。
- 查询 “Tibetan Plateau” 返回候选定义与来源，状态 ambiguous/unresolved，不返回伪造多边形。
- OSM 结果包含多边形而非点；admin_level 可追溯。
- 反经线 fixture 不产生空几何或拓扑异常。

## 4. M3 — 质量、对比与可复现

### 目标

把“取到数据”变成“可解释、可复现、可验收的数据”。

### 交付

1. GeoQC 全量适配：`audit_geodataframe`/`audit_dataset`；保留 `schema_version`、fingerprint、severity、repair_risk。
2. provider-aware 跨源对比：同名/ISO/包含匹配；先重投影；逐单元 IoU/Hausdorff/对称差；报告哪一源不一致。
3. 覆盖完整性：期望单元集 vs 实际；缺失/多余/几何差。
4. Manifest + lockfile：source/release/snapshot/URL/sha256/license/params/tool versions；离线重放。
5. 第 5 个 Skill：`scientific-export`。
6. 质量报告：`passed / passed_with_warnings / failed / insufficient_evidence`。

### 验收

- 两源同单元对比输出逐单元差异；CRS 不同先转换再算。
- 人为删除一个县，覆盖检查报缺失。
- 篡改 manifest 或源文件，重放失败并指出差异。
- `not_run` 检查不会让报告变成 `passed`。
- 几何修复记录原哈希、方法、面积差、类型变化。

## 5. M4 — Agent 表面与安全

### 目标

让 MCP/Skills 真正可被 agent 稳定调用，并处理大文件/不可信输入。

### 交付

1. 工具面：4 个核心工具 + `boundary_sources` resource；`fetch_boundary` 对 CGAZ/大文件返回 `job_id`；`get_job_status` 仅在需要时增加。
2. 异步 job：SQLite 持久化、进度、取消、失败恢复；不无限等待。
3. 安全下载/解压：私有 temp、entry/size caps、拒绝绝对路径/`..`、无 shell、HTTPS、超时、重试上限。
4. 结构化错误：统一错误码/消息/可恢复建议；不混用 dict/异常。
5. 契约测试：MCP `Client.call_tool`；Skill 引用检查（工具/参数存在）。
6. 文档：MCP 工具说明、资源、错误码、Skills 安装。

### 验收

- 恶意 zip（路径穿越/超大 entry/zip bomb）被拒，无文件写出。
- CGAZ 后台任务可查询进度、取消、重启后状态可恢复。
- 断网/超时/429 返回结构化错误，不挂死。
- Skill 中不存在的工具/参数被 CI 检出。
- MCP 工具响应不内联大几何，只返回路径/摘要。

## 6. M5 — SDK、CLI、可视化与发布

### 目标

在不扩大核心的前提下，提供人类与科研生态入口。

### 交付

1. Python SDK（薄）：`GeoBoundary`、`BoundaryDataset`、`Region`、`QualityReport`、`DatasetManifest`；同步 + 异步（适用时）。
2. Typer CLI：`fetch/plan/validate/inspect/export/providers/sources/cache`；JSON 输出；退出码。
3. 可视化示例：Cartopy `add_geometries`、GeoPandas `.plot()`、PyGMT 文件 handoff；**不把绘图库加入运行时**。
4. 文档：Quick Start、Architecture、Sources、MCP、Skills、API、Troubleshooting、Reproducibility。
5. CI：ruff、mypy/pyright、unit、contract、offline integration、schema、license；live 测试单独。
6. Release：wheel/sdist；不打包数据；保留 GDAL/LICENSE 文本；版本与变更日志。

### 验收

- 示例在干净环境可运行；输出 GeoPackage/GeoParquet 可被 QGIS/GeoPandas 读取。
- CLI `--json` 输出稳定；退出码可被自动化使用。
- CI 无实时数据依赖；许可门禁通过。
- 文档与真实工具/schema 一致；无虚构功能。

## 7. 优先级建议（P0–P3）

### P0 — 正确性与架构关键

| # | 建议 | 问题 | 方案 | 参考 | 复杂度 | 依赖 | 验收 |
|---|---|---|---|---|---|---|---|
| P0-1 | MCP 结果契约与 provenance 信封 | 现有工具只返回 status/geometry，agent 无法验证来源 | Pydantic 模型 + 统一错误/文件路径 | gisMcp 反例；geoBoundaries metadata | S | Pydantic/MCP SDK | 每个结果含 source/license/version/checksum |
| P0-2 | geoBoundaries HTTP adapter | pygeoboundaries 坏且截断 | catalog+metadata+download+sha256+license | geoBoundaries API | M | httpx | SEN 14/MLT 68/FRA 96 要素 |
| P0-3 | 许可账本与导出阻断 | 许可异质，静默合并风险 | 逐条许可 + 义务并集 + 未知阻断 | gbLicenses.csv 模式 | M | P0-1 | 混合许可输出显示 share-alike |
| P0-4 | GeoQC 适配 | 自建 QA 引擎成本高 | `audit_geodataframe` + 报告映射 | GeoQC | S–M | GeoQC 0.2.0 | 无效几何 FAIL + 证据 |
| P0-5 | 离线 fixture + MCP 契约测试 | 无测试无法宣布完成 | 录制数据 + `Client.call_tool` | gisMcp 测试模式 | S | Pytest | 无网络测试通过 |
| P0-6 | 安全下载/解压 | 不可信 zip/shell 风险 | 私有 temp + caps + 路径校验 + 无 shell | geoBoundaryBot 反例 | S | stdlib | 恶意 fixture 被拒 |

### P1 — 首个可用版本

| # | 建议 | 问题 | 方案 | 参考 | 复杂度 | 依赖 | 验收 |
|---|---|---|---|---|---|---|---|
| P1-1 | wkls 区域解析 + 歧义 | 国家/层级/同名歧义 | `Wkl` + `AmbiguousLocationError.candidates` | wkls | S | wkls | 18 Franklin 候选 |
| P1-2 | dataset-level source registry | 无边界源对比模型 | 10–15 字段 YAML + CI schema | geo-mcp-servers 信任字段 | S | Pydantic | schema 校验 + 官方性检查 |
| P1-3 | Natural Earth adapter | 静态底图/海岸线 | pooch hash + 10m/50m/110m | geodatasets 模式 | S | pooch | 哈希匹配 + AOI 裁剪 |
| P1-4 | 跨源逐单元对比 | GeoQC 无 provider 语义 | 同名/ISO/包含匹配 + 重投影 + IoU/Hausdorff | GeoQC 几何数学 | M | GeoQC/PyProj | 两源差异报告 |
| P1-5 | 覆盖完整性 | 只查内部洞，不查缺单元 | 期望单元集 vs 实际 | geoBoundaries admUnitCount | S | Shapely | 删一县可检出 |
| P1-6 | 5 个 Skills | agent 需要策略而不只是工具 | 真实工具引用 + 确认/阻断规则 | geo-mcp-servers Skill | M | P0/P1 工具 | CI 引用检查 |

### P2 — 有价值的扩展

| # | 建议 | 说明 | 复杂度 |
|---|---|---|---|
| P2-1 | OSM adapter（osmnx） | 多边形而非 centroid；ODbL 提示 | M |
| P2-2 | Overture via wkls | 固定版本/缓存；ODbL + CC BY 并集 | M |
| P2-3 | CGAZ 异步/流式 | 100–510MB；job/cancel/断点 | M |
| P2-4 | CLI/SDK | 薄封装同一 core；JSON/退出码 | M |
| P2-5 | Cartopy/PyGMT 示例 | Skill handoff，不进运行时 | S |

### P3 — 实验/以后

| # | 建议 | 说明 |
|---|---|---|
| P3-1 | DuckDB spatial 后端 | 仅为大 GeoParquet/SQL；非核心 |
| P3-2 | 更多 provider | GADM 仅在许可核实后；其他需审查 |
| P3-3 | 远程缓存/共享 | 本地优先，非必需 |
| P3-4 | 预览图/报告 UI | 先保证数据正确，再考虑展示 |

## 8. 里程碑完成定义（Definition of Done）

一个 Milestone 只有在以下全部满足时才算完成：

1. **Implemented**：功能代码存在，接口与文档一致。
2. **Tested**：单元/契约/离线集成测试实际执行并通过；记录命令与结果。
3. **Verified**：用固定 fixture 或官方 API 验证关键数字（要素数、哈希、许可字段）。
4. **No silent loss**：要素数、图层、缺失项、许可未知都有显式输出。
5. **License**：新增依赖/数据源有许可记录；未知许可不默认允许。
6. **No fake**：无伪造下载、无伪造数据、无隐藏失败、无 TODO 冒充完成。
7. **Docs**：README/架构/工具说明与实现一致。

## 9. 下一步精确任务（审阅通过后）

1. 写 `docs/architecture/adr-001-composition-first.md`、`adr-002-mcp-tool-budget.md`。
2. 建 `pyproject.toml`（Python >=3.12；依赖按最小组合；锁定版本）。
3. 实现 `models.py` + `schema` 生成脚本 + 模型单元测试。
4. 实现 `sources/geoboundaries.py` + 离线 fixture（SEN/MLT/CHN/FRA）+ 哈希/许可测试。
5. 适配 GeoQC `audit_geodataframe` + 报告快照测试。
6. 实现 `mcp_server.py` 三个工具 + `Client.call_tool` 契约测试。
7. 写 `geoboundary-workflow` Skill（只引用已存在工具）。
8. 跑 `pytest`、`ruff`、`mypy`；记录实际结果。
9. 再决定是否进入 M1；未通过不宣布完成。

> 本轮不执行以上任务；等待架构建议审阅。

## 7. M6 — 生产加固与真实数据验收（本会话假定，待用户确认）

> 原路线图止于 M5；本会话按用户“持续工作直到 M6”的要求，先把 M6 定义为
> **生产加固**，不新增产品面，只补齐证据与可靠性。范围可在用户确认后调整。

### 交付

1. 真实数据验收：CGAZ 全球 ADM1 与 geoBoundaries 单国 ADM1 的跨源逐单元对比；
   live 测试可用 `GEOBOUNDARY_LIVE=1` 复现。
2. 性能记录：对 1k–5k 单元规模的 compare/coverage/validate/fingerprint 计时，
   写入验收文档；不承诺 SLA，只给出可复现数字。
3. 端到端离线集成：fetch → 两源 validate（含 replay）→ export 全链路测试。
4. 作业可靠性：重启恢复、多线程/多进程访问 SQLite 作业库的验证。
5. 安全与依赖复核：现有 zip/下载防护回归、许可审计、发布产物不含数据。
6. 文档一致性：README / docs / CLI / MCP 表面交叉检查。

### 验收

- live 与离线测试都有明确命令与结果；`NOT_RUN` 项逐条列出，不折算为 PASS。
- 基准有实际耗时数字与机器/版本说明。
- 无未处理的高危安全问题；许可审计通过。
- 结论只使用 PASS / CONDITIONAL_PASS / FAIL / INSUFFICIENT_EVIDENCE。

### 明确不做

- 不新增 Web 应用、数据镜像、GIS/QA 引擎。
- 不承诺多机分布式作业队列；本地 SQLite 作业库是本项目边界。
