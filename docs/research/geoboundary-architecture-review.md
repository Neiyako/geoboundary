# GeoBoundary 架构审查

> 研究阶段 · 2026-12-04
> 审查对象：**原 19 部分项目规格**（当前仓库没有实现代码）。
> 结论：原规格是一份能力清单，不是可执行的 M0–M5 计划；按原样实施会重复造轮子。应收敛为 Skills + MCP 组合层。

## 1. 当前项目的真实状态

| 项 | 事实 | 证据 |
|---|---|---|
| 仓库 | 空仓库，`git init -b main`，无提交 | `git log`、`git status` |
| 产品代码 | 无 | 目录只有 `.git` 与 `docs/research/` |
| 测试/CI/打包 | 无 | 无 `pyproject.toml`、`tests/`、`.github/workflows` |
| MCP/Skills | 无 | 无 server、`SKILL.md` |
| 已有文档 | 本研究文档 + 许可/来源索引 | `docs/research/` |

因此：

- **Implemented：无。**
- **Tested：无。**
- **Verified：仅研究事实**（参考项目行为、许可、API）。
- **Not implemented：所有产品能力。**

本审查不能声称“现有架构运行良好/存在性能问题”；只能审查规格本身。

## 2. 原规格中值得保留的部分

1. **Local-first**：本地执行、本地缓存、不上传用户数据。与组合层完全兼容。
2. **Quality-first**：不允许无依据声称完整；缺失图层必须显式标记；几何修复必须留痕。
3. **Multi-source**：保留原始数据、来源、版本；不无条件拼接不同来源边界。
4. **Reproducibility**：manifest/lockfile、SHA-256、处理参数、软件版本。
5. **Agent-native**：MCP 是一等接口；JSON Schema 是契约；Skills 是知识层；Python SDK 是程序化接口。
6. **科学可视化 handoff**：不取代 Cartopy/Matplotlib/PyGMT，只交付可靠数据。

这些原则应保留；问题在**实现范围**。

## 3. 原规格的主要问题

### 3.1 把“能力清单”当成了“建设清单”

原规格列出 10 类能力、11 个模块、13 个 MCP 工具、7 个 Skills、6 个 Milestone。但研究证据显示：

- **数据 catalog/versioning/manifest**：geoBoundaries 已提供 catalog（719 条）、availability、snapshot、`files.json`（7,918 文件）、`X-Content-SHA256`。自建会漂移。
- **区域解析**：wkls 已提供链式解析、搜索、父子层级、结构化歧义候选、WKT/WKB/GeoJSON/Arrow。
- **质量引擎**：GeoQC 已提供 20 种拓扑规则、不可变报告、issue 图层、修复溯源、475 个测试、90.25% 覆盖率门。
- **GIS 引擎**：GeoPandas/Pyogrio/Shapely/PyProj 已覆盖 I/O、CRS、有效性、clip、sjoin、simplify、距离。
- **获取框架**：GeoDataCatalog 已覆盖 WFS/REST/STAC、缓存、重试、AOI 裁剪；geoBoundaries 自身有完整下载服务。
- **绘图**：Cartopy/PyGMT/Matplotlib 已成熟，GeoBoundary 不应拥有绘图能力。

按原规格全量建设，GeoBoundary 会在每个方向都弱于现有项目，并承担数倍维护成本。

### 3.2 13 个 MCP 工具是“库 API 镜像”，不是“意图接口”

gisMcp 的 98 个平铺工具是反例：agent 难以选择、schema 未类型化、错误模式不一致。边界任务真正需要的意图只有：

1. 解析区域（含歧义）。
2. 取边界（带 provenance/license）。
3. 验边界（质量报告）。
4. 可选导出（格式/CRS/归属）。

工具太多会把“选源/验收/追问”的智能从 Skill 挤进工具参数，反而更难用。

### 3.3 7 个 Skills 有过早拆分风险

原规格的 7 个 Skill 中，“boundary-acquisition”“geometry-processing”更像工具实现细节，不是用户意图；拆太细会导致 Skill 之间重复、工具引用漂移。建议 5 个，按决策边界拆：

- 端到端工作流
- 区域解析/歧义
- 源选择/许可
- 质量验收
- 科研导出

### 3.4 存储布局是“平台化”的

原规格的 `~/.geoboundary/{cache,raw,normalized,processed,datasets,metadata,jobs,logs,references}` + SQLite 是平台设计。组合层只需要：

```
~/.geoboundary/
  cache/            # 内容哈希缓存（pooch/HTTP）
  datasets/<id>/    # dataset.gpkg + manifest.json + quality/
  logs/             # 可选
  jobs.sqlite       # 仅当有大文件异步任务
```

原始文件不可变；派生文件单独存放；不为每个阶段建目录。

### 3.5 Provider 插件框架过早

原规格要求统一 Provider 接口 + 插件生态。研究显示：

- geoBoundaries 是 HTTP 数据服务，不需要插件框架；200–350 行 adapter 足够。
- Natural Earth 是静态文件，配置/pooch 即可。
- OSM 用 osmnx；Overture 用 wkls；都不需要 GeoBoundary 定义插件协议。
- 真正需要抽象的是**数据集级 source registry**（10–15 字段），不是代码插件生命周期。

### 3.6 质量分数/单一总分不可取

原规格已提醒“不要简单合成总分”，但 13 个工具与 6 类 QA 仍暗示一个统一评分。应改为：

- 每项检查：`status`（pass/warn/fail/skipped/not_run）、阈值、观测值、证据。
- 报告级：`passed / passed_with_warnings / failed / insufficient_evidence`。
- 任何 `not_run` 不得计为 pass。
- 几何有效 ≠ 地理正确；修复必须记录原几何哈希、方法、面积差、类型变化。

## 4. 建议的目标架构（组合层）

```
┌─────────────────────────────────────────────────────────┐
│ Skills (5)                                              │
│ workflow · region-resolution · source-selection         │
│ boundary-quality · scientific-export                    │
└───────────────────────┬─────────────────────────────────┘
                        │ 调用真实 MCP 工具
┌───────────────────────▼─────────────────────────────────┐
│ MCP Server (thin)                                       │
│ resolve_region · fetch_boundary · validate_boundary     │
│ export_boundary (optional) · boundary_sources resource  │
│ get_job_status (仅大文件异步)                            │
└───────────────────────┬─────────────────────────────────┘
                        │ 同一 Python core
┌───────────────────────▼─────────────────────────────────┐
│ GeoBoundary Core (thin glue, ~1–2k LOC)                 │
│ models · source registry · adapters · license ledger    │
│ provenance · cross-source compare · coverage            │
│ safe download/cache · optional jobs                     │
└───────┬───────────────┬───────────────┬─────────────────┘
        │               │               │
┌───────▼──────┐ ┌──────▼──────┐ ┌──────▼──────────────┐
│ geoBoundaries│ │ wkls        │ │ GeoQC               │
│ HTTP service │ │ Overture    │ │ quality engine      │
└──────────────┘ └─────────────┘ └─────────────────────┘
        │               │               │
┌───────▼───────────────▼───────────────▼─────────────────┐
│ GeoPandas · Pyogrio · Shapely · PyProj · pyarrow        │
│ (所有 GIS I/O、CRS、几何、裁剪、简化、测量)              │
└─────────────────────────────────────────────────────────┘
```

### 4.1 建议目录（实现时再创建）

```
src/geoboundary/
  __init__.py
  models.py            # Pydantic：Source/Record/License/Provenance/Report
  registry.py          # dataset-level boundary source registry
  resolve.py           # wkls + geoBoundaries + pycountry 合并候选
  sources/
    geoboundaries.py
    natural_earth.py
    osm.py             # optional, osmnx
    overture.py        # optional, wkls
  quality/
    geoqc_adapter.py
    compare.py         # provider-aware
    coverage.py
    license.py
  security.py          # 安全下载/解压
  cache.py
  jobs.py              # optional
  mcp_server.py
  cli.py               # optional
skills/
  geoboundary-workflow/SKILL.md
  region-resolution/SKILL.md
  source-selection/SKILL.md
  boundary-quality/SKILL.md
  scientific-export/SKILL.md
schemas/               # 由 Pydantic 生成
tests/
  unit/ contract/ fixtures/ regression/
```

不创建 `discovery/ processing/ exporters/ adapters/ sdk/` 等空模块；需要时再建。

### 4.2 MCP 工具契约（建议）

| 工具/资源 | 输入 | 输出 | 说明 |
|---|---|---|---|
| `resolve_region` | `query`, `level_hint?`, `country_hint?` | `{status: resolved|ambiguous|not_found, candidates[]}` | 候选含 source/level/path/id/bbox/definition_note；不静默选择 |
| `fetch_boundary` | `region_ref`, `source?`, `level?`, `variant?`, `output_dir?` | `{dataset_path, manifest, provenance, warnings}` 或 `{job_id}` | 小文件同步；CGAZ/大文件异步；带 license/sha256 |
| `validate_boundary` | `dataset_path`, `profile?` | `{quality_report, verdict, checks[]}` | GeoQC + 跨源/覆盖/溯源/许可检查 |
| `export_boundary` | `dataset_path`, `format`, `crs?` | `{output_path, attribution, license_summary}` | 默认 GeoPackage；导出前许可检查 |
| `boundary_sources` resource | — | registry JSON | 数据文件 + schema；Skill 读取 |

`get_job_status` 仅在 `fetch_boundary` 返回 `job_id` 时需要；不预先暴露。

### 4.3 核心数据模型（建议）

- `BoundarySource`：id、name、provider、coverage、levels、variants、endpoint、license、attribution、authority、freshness、status、notes。
- `RegionCandidate`：name、level、parent、iso3、source、id/path、bbox、definition_note、evidence。
- `BoundaryRecord`：source_id、iso3、adm_level、boundary_id、name、parent、year、license、source_url、download_url、sha256、bbox、feature_count。
- `LicenseEvidence`：name、url、attribution、commercial_use、redistribution_allowed、share_alike、special_use、verified_at、evidence。
- `FetchProvenance`：retrieved_at、release、snapshot_id、source_url、sha256、tool_version、parameters。
- `QualityCheck` / `QualityReport`：check_id、category、status、threshold、observed、evidence、message；schema_version。
- `DatasetManifest`：dataset_id、created_at、layers、sources、licenses、checksums、processing、quality、tool_versions。
- `Job`（仅异步）：job_id、state、progress、created/updated、error。

### 4.4 区域解析策略

- 行政区：wkls（Overture）+ geoBoundaries catalog（ISO/ADM）+ pycountry（ISO 补全）。
- 自然区域（高原/山脉/流域/海域）：维护一个**策展注册表**，每个区域有定义、来源、版本、适用范围；返回候选定义，要求用户确认。**禁止 LLM 生成边界多边形。**
- BBOX/自定义 GeoJSON：直接透传，记录原样。
- 状态：`resolved` / `ambiguous` / `unresolved`；歧义候选必须可操作（id/path/来源）。

### 4.5 选源策略

- 硬约束：覆盖、ADM 级别、许可策略、输出尺度、数据可用性。
- 软证据：权威性、精度、几何细节、拓扑一致性、新鲜度、版本稳定性、下载成本。
- 输出：候选、推荐理由、被拒候选与原因、覆盖警告、许可警告、置信度。
- 禁止：单一未解释总分；静默合并不同来源；把顶点数当精度。

### 4.6 质量策略

- 复用 GeoQC：有效性、自交、环、重复顶点、重叠、缝隙、sliver、CRS、属性、拓扑规则。
- 补充三项：
  1. provider-aware 跨源逐单元对比（同名/ISO/包含匹配，先重投影，IoU/Hausdorff/对称差）。
  2. 覆盖完整性（期望单元集 vs 实际，缺失/多余）。
  3. provenance/license 完整性（source/version/checksum/attribution）。
- 结论：`passed / passed_with_warnings / failed / insufficient_evidence`；`not_run` 不计 pass。
- 修复：默认不自动修改边界；只在用户明确要求时 preview/apply，保留 before/after 与风险等级。

### 4.7 可复现性

- Manifest + lockfile：source、release/snapshot、URL、SHA-256、license、retrieval time、processing params、library versions。
- 原始文件不可变；派生文件独立；支持离线重放。
- 不镜像数据；依赖官方 snapshot URL + 本地缓存。

### 4.8 安全

- HTTPS 优先；下载大小上限；超时；重试上限；私有临时目录；entry/解压大小上限；拒绝绝对路径/`..`；不执行下载内容；不 shell 插值；Provider 元数据视为不可信数据。
- 不运行 geoBoundaryBot/pygeoboundaries 的脚本处理不可信输入。

### 4.9 测试

- 单元：模型/许可/解析/缓存。
- Provider 契约：录制的 fixture（SEN ADM1=14、MLT ADM1=68、CHN ADM1、FRA ADM2=96）。
- 几何回归：无效几何、反经线、空洞、多部件、简化。
- MCP 契约：`Client.call_tool` 走真实 schema/serialization。
- 离线 CI：不依赖实时外部数据；live 测试单独标记。
- 许可门禁：依赖扫描 + 数据集清单；未知许可阻断。

## 5. 保留 / 重构 / 简化 / 新增 / 委托 / 独特

| 类别 | 内容 |
|---|---|
| **保留** | local-first、quality-first、multi-source、显式缺失、provenance、license、agent-native |
| **重构** | Provider 插件框架 → dataset-level source registry + 少量 adapter；13 工具 → 4–5；7 Skills → 5；平台存储 → 缓存 + dataset sidecar |
| **简化** | 模块数、schema 数、job 系统、provider 数量、M0 范围 |
| **新增** | 许可账本、provenance 信封、跨源逐单元对比、覆盖完整性、安全下载、MCP 契约测试 |
| **委托** | GIS I/O/CRS/几何/QA 规则/绘图/下载框架/MCP 框架 |
| **独特** | 面向 agent 的边界意图解析、歧义协议、许可/来源决策、质量证据与可复现交付 |

## 6. 风险登记

| 风险 | 影响 | 缓解 |
|---|---|---|
| 范围膨胀 | 每个方向半成品 | 4 工具 + 5 Skills + 2–3 provider；其余不做 |
| 第三方客户端静默丢数据 | 错误交付 | 不用 pygeoboundaries 核心；断言要素数 vs admUnitCount |
| 许可异质/ODbL | 法律风险 | 逐条许可、义务并集、未知阻断、Skill 解释 |
| 上游 API 不稳定 | 抓取失败 | snapshot/version 固定、fallback、契约 fixture |
| 自然区域无权威边界 | 幻觉/争议 | 策展定义 + 来源 + 用户确认 |
| GDAL/SedonaDB 冲突 | 运行时崩溃 | pyogrio 共装 + CI 加载测试；可选依赖隔离 |
| MCP/Skill/Schema 漂移 | agent 调用失败 | schema 生成 + 契约测试 + Skill 引用检查 |
| 大文件/慢几何 | 超时 | 同步小文件、异步 CGAZ、缓存、超时/流式 |
| 把有效性当正确性 | 错误科学结论 | 报告分层：几何/拓扑/来源一致性/覆盖 |
| 政治/争议边界 | 产品风险 | 保留来源定义，不合并，不裁决；明确标注 |

## 7. 需要用户确认的决策

1. 确认 **composition-first**：不重建 catalog/GIS/QA/绘图平台。
2. 确认工具预算：4 个核心工具 + 1 resource（大文件再加 job status）。
3. 确认主 provider：geoBoundaries 为 P0；Natural Earth 为 P1；wkls/Overture、OSM 为 P1/P2；GADM 暂缓。
4. 确认 Python 下限：GeoQC 需要 >=3.12；若必须 3.11，则 GeoQC 只能作为可选外部工具。
5. 确认项目自身开源许可（代码建议 Apache-2.0 或 MIT；需所有者决定）。
6. 确认是否接受 ODbL 数据（wkls/Overture）作为可选源，并在输出中显示 share-alike。

> 在以上确认前，不进入 M0 实现。
