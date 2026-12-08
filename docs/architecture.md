# 架构

GeoBoundary 是**面向 agent 的边界数据组合层**，不是 GIS 引擎、数据 catalog 或绘图平台。它把区域解析、来源获取、几何处理、质量验收、跨源对比、可复现锁定与许可门禁组合成一条可审计流水线；策略与判断放在 Skills，代码只做薄胶水。

设计依据：

- [ADR-001：组合层优先](architecture/adr-001-composition-first.md)
- [ADR-002：MCP 工具预算与结果契约](architecture/adr-002-mcp-tool-budget.md)
- [ADR-003：项目代码与文档采用 MIT 许可证](architecture/adr-003-mit-license.md)
- [需求与验收记录](requirements.md)
- [精度与合规确认](precision.md)
- [2026-12-05 开发日志](worklog.md)
- [数据源与许可](sources.md)
- 验收记录：[M1](architecture/m1-verification.md)、[M2](architecture/m2-verification.md)、[M3](architecture/m3-verification.md)、[M4](architecture/m4-verification.md)

## 1. 分层

```text
Agent / MCP client                 Human / scripts
        │  stdio (MCP)                │  CLI (Typer)
        ▼                             ▼
mcp_server.py                   cli.py
        └──────────────┬──────────────┘
                       ▼
        composition core（resolve / sources / geometry /
        quality / compare / coverage / lockfile / jobs /
        security / export）
                       │
                       ▼
        sdk.py（GeoBoundary / BoundaryDataset / Region 薄封装）
```

- **接口层**：`mcp_server.py` 暴露 6 个工具和 2 个资源；`cli.py` 暴露 `fetch/job/plan/validate/inspect/export/providers/sources/cache`；`sdk.py` 提供 `GeoBoundary` / `BoundaryDataset` / `Region`。工具数量受 ADR-002 约束，新增 MCP 工具需要 ADR 或明确里程碑。
- **组合层**：`resolve.py`、`assess.py`、`export.py` 编排各底层模块，不重复实现上游能力；CLI/SDK 只调用这些实现，不复制判定逻辑。
- **适配层**：`sources/*.py` 负责各来源的 metadata、下载、许可证据与 dataset 落盘；下载型 adapter（geoBoundaries / Natural Earth / CGAZ）复用 `cache.py`、`security.py`，wkls / OSM 使用各自的本地元数据或 osmnx 缓存；所有 adapter 都写 `lockfile.json`。
- **契约层**：`models.py` 定义所有输出模型（`extra="forbid"`、`frozen=True`），`errors.py` 定义稳定错误码。

## 2. 模块地图

| 模块 | 职责 | 关键入口 |
|---|---|---|
| `mcp_server.py` | MCP server、工具注册、错误信封、job 集成 | `build_server()`、`main()` |
| `cli.py` | Typer CLI：fetch/job/plan/validate/inspect/export/providers/sources/cache；JSON 输出与退出码 | `app`、`main()` |
| `sdk.py` | 薄 OO 封装：`GeoBoundary` / `BoundaryDataset` / `Region`；同步 + `asyncio.to_thread` 异步 | `GeoBoundary.resolve/fetch/validate/export` |
| `resolve.py` | 合并 pycountry / geoBoundaries / wkls / OSM / 自然区域候选 | `resolve_region()` |
| `countries.py` | pycountry 国家匹配与 ISO 转换 | `match_countries()` 等 |
| `natural_regions.py` | 自然区域策展定义匹配（无多边形） | `load_natural_regions()`、`match_natural_regions()` |
| `registry.py` | 随包分发的 source registry | `load_registry()`、`find_source()` |
| `sources/geoboundaries.py` | catalog、metadata、下载、逐条许可、`admUnitCount` 断言 | `GeoBoundariesSource.fetch()` |
| `sources/naturalearth.py` | v5.1.2 固定哈希文件、10m/50m/110m、bbox 裁剪 | `NaturalEarthSource.fetch()` |
| `sources/wkls.py` | Overture Divisions 本地元数据解析与按 id 取几何 | `WklsSource.resolve()`、`fetch()` |
| `sources/osm.py` | Nominatim/Overpass 行政边界，只接受多边形 | `OsmSource.resolve()`、`fetch()` |
| `sources/cgaz.py` | CGAZ 复合 zip 下载/安全解压/组合许可 | `CgazSource.fetch()` |
| `geometry.py` | `antimeridian.fix_geojson` + `shapely.make_valid`，保留多部件与内环 | `normalize_geometry()`、`normalize_feature_collection()` |
| `crs.py` | 交换 CRS 固定 4326；按范围选择米制 UTM/局部 LAEA/极区 EASE/全球等积并记录理由 | `metric_crs_plan()`、`is_projected_metre()` |
| `topology.py` | 重复顶点、退化面、重复几何、重投影后有效性；无效面隔离；GeoQC 缺失时回退重叠/缝隙 | `structural_checks()`、`coverage_checks()`、`reprojection_check()` |
| `simplify.py` | 精度等级简化：显式容差、共享弧、部件/内环保护、前后偏差报告 | `simplify_dataset()` |
| `quality/geoqc_adapter.py` | GeoQC 文件级/内存级审计，缺失时内置检查回退 | `validate_dataset()` |
| `assess.py` | 质量 + 覆盖 + 对比 + 重放编排 | `assess_dataset()` |
| `compare.py` | 跨源逐单元匹配（name / iso+name / containment）与 IoU/Hausdorff | `compare_boundaries()` |
| `coverage.py` | 期望单元集 vs 实际单元集 | `check_coverage()`、`coverage_from_comparison()` |
| `lockfile.py` | `lockfile.json` 写入、离线重放与篡改检测 | `write_lockfile()`、`load_lockfile()`、`replay_dataset()` |
| `fingerprint.py` | 文件 SHA-256 与跨容器格式的内容指纹 | `file_sha256()`、`frame_fingerprint()` |
| `jobs.py` | SQLite WAL 作业库、线程池、进度与协作式取消 | `JobStore`、`JobRunner` |
| `security.py` | HTTPS 强制、有界重试、大小上限、安全 zip 解压 | `download()`、`safe_extract_zip()` |
| `cache.py` | 按 URL 缓存并在命中时复核 SHA-256 | `Cache` |
| `licensing.py` | 逐条许可证据聚合为义务并集与导出阻断 | `summarize_licenses()`、`ensure_exportable()` |
| `export.py` | GPKG/GeoParquet/GeoJSON 导出、回读校验、许可 sidecar | `export_boundary()` |
| `models.py` | 所有 Pydantic 契约模型与 verdict 推导 | `derive_verdict()` 等 |
| `errors.py` | `GeoBoundaryError` 及结构化子类 | 见 [error-codes.md](architecture/error-codes.md) |

## 3. 数据流

### 3.1 解析

```text
query
  ├─ natural_regions.match_natural_regions()  → 策展定义（fetchable=false）
  ├─ countries.match_countries()              → pycountry 国家候选
  ├─ geoBoundaries catalog                    → 国家候选（按 level_hint 过滤）
  ├─ wkls.resolve()（可选 include_wkls）       → Overture 行政单元候选
  └─ osm.resolve()（可选 include_osm）         → OSM 多边形候选
        │
        ▼
ResolveResult(status=resolved|ambiguous|not_found, candidates, sources_queried, warnings)
```

约束：多候选或命中自然区域时必须返回 `ambiguous`，不得静默选择第一个；自然区域永不生成多边形。

### 3.2 获取

```text
fetch_boundary(region_ref, level, variant, source, scale, bbox, ...)
  ├─ fetch_parameters(): 校验 source/level/bbox/variant 组合
  ├─ source in {geoboundaries, naturalearth, wkls, osm}: 同步执行
  └─ source == cgaz 或 background=true: JobRunner.submit(run_fetch)
        │
        ▼
adapter.fetch()
  ├─ 下载型来源：Cache.get(url) → HTTPS 下载、大小上限、SHA-256 复核
  ├─ 解析/裁剪/几何规范化（wkls/OSM 走 GeometryProfile）
  ├─ 写 boundary.geojson（多数 adapter 另写 metadata.json；wkls/OSM 不写）
  └─ 写 manifest.json + lockfile.json
        │
        ▼
FetchResult(dataset_path, manifest_path, dataset_id, boundary, provenance, warnings)
```

- `boundary.geojson` 是所有 adapter 的统一落盘格式；GeoPackage/Parquet/Shapefile 输入（CGAZ）会转换后保留属性字段。
- geoBoundaries 的 `feature_count` 必须与 metadata `admUnitCount` 一致，否则拒绝交付（`feature_count_mismatch`）。
- Natural Earth 不发布 `admUnitCount`，报告会显式写入 warning，不能据此断言完整性。
- wkls/OSM 只生成单要素 dataset，几何经过 `GeometryProfile` 处理并写入 `processing.geometry`。
- CGAZ 只接受 `region_ref=global`，按 `level=ADM0/ADM1/ADM2` 选择复合层级；许可标志保持 `None`。

### 3.3 验收

```text
assess_dataset(dataset_path, ...)
  ├─ quality.validate_dataset()        → backend=geoqc|builtin|builtin+fallback
  ├─ reference_path / expected_units / expected_count
  │     ├─ compare.compare_boundaries()（reference_path）
  │     └─ coverage.check_coverage()
  ├─ replay（None 自动判断 / true 强制 / false 关闭）
  │     └─ lockfile.replay_dataset()
  └─ derive_verdict() + summarize_checks()
        │
        ▼
QualityReport(checks, verdict, summary, coverage, comparison, replay, ...)
```

### 3.4 导出

```text
export_boundary(dataset_paths, output_path, ...)
  ├─ 读取 manifest.json 与数据文件
  ├─ 校验 manifest.checksums 的 SHA-256
  ├─ licensing.summarize_licenses() + ensure_exportable()
  ├─ 重投影（GeoJSON 强制 EPSG:4326；默认沿用首个输入 CRS）
  ├─ 写临时文件 → 回读校验要素数与 CRS → 原子替换
  └─ 写 <output_path>.license.json
        │
        ▼
ExportResult(output_path, format, layers, feature_count, license_summary, verified=true)
```

## 4. 异步作业

- 触发：`source="cgaz"` 恒走 job；任意来源可传 `background=true`。
- MCP 层：`JobRunner` 用线程池在 server 进程内执行，`cancel_job` 协作式取消。
- CLI 层：`fetch --background` / CGAZ 先持久化 `JobStore` 记录，再用独立子进程执行隐藏命令 `_run-job`；CLI 退出后作业继续，`geoboundary job --wait/--cancel` 或 MCP `get_job_status` 可读取同一 `GEOBOUNDARY_HOME/jobs.sqlite3`。
- 状态：`queued → running → succeeded | failed | cancelled`；终态不可变。
- 存储：SQLite WAL，默认 `~/.geoboundary/jobs.sqlite3`，`GEOBOUNDARY_HOME` 可覆盖。
- 取消：协作式；`cancel_job` 置取消标志并持久化 `cancelled`，worker 不会把已取消作业改写成成功。
- 重启：`JobStore.recover_interrupted()` 把遗留 `running` 作业标为 `failed`，`error.code="interrupted"`；不自动续跑。
- 进度：`progress` 限定 `[0.0, 1.0]`；结果、错误与参数必须 JSON 可序列化。

## 5. 边界与不变量

- **不重建**：不实现 GIS 引擎、catalog、QA 规则引擎、绘图库、数据镜像或 Web 应用。
- **不默认允许**：未知/`NA`/非标准许可保持 `None`，导出默认阻断。
- **不静默选择**：区域歧义、OSM 多候选、CGAZ 多数据文件都返回结构化候选/错误。
- **不折算证据**：`not_run` / `skipped` 不当作 `pass`；`accepted` 不当作获取完成。
- **不改上游字节**：原始下载内容保持在 cache；dataset 中写副本并记录哈希；修改必须另存派生文件。
- **可复现优先**：每次 fetch 写 `manifest.json` + `lockfile.json`；重放只做本地校验，不重新下载。
