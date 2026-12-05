# GeoBoundary

面向 agent 的边界数据组合层：解析区域、获取边界、验证质量，并让每个结果都带来源、许可与校验证据。不重建 GIS 引擎、数据 catalog 或绘图平台。

## 状态

M6（生产加固：真实数据、性能、端到端、作业可靠性、安全/许可、文档一致性）已实现，
结论 **PASS**，验收记录见
[docs/architecture/m6-verification.md](docs/architecture/m6-verification.md)。
M5（Python SDK、CLI、示例、文档与发布）已实现，结论 **CONDITIONAL_PASS**（本地门禁与
产物通过；GitHub Actions 实跑与 Cartopy/PyGMT 渲染未验证），验收记录见
[docs/architecture/m5-verification.md](docs/architecture/m5-verification.md)。
M4（异步作业、CGAZ、安全下载/解压、错误码契约）已实现，结论 **PASS**（真实 CGAZ 下载已
执行），验收记录见 [docs/architecture/m4-verification.md](docs/architecture/m4-verification.md)。
M3（质量、对比与可复现）已实现，2026-12-04；结论 **PASS**（真实 CGAZ vs
geoBoundaries 跨源验收已执行，启发式限制见文档）。验收记录见
[docs/architecture/m3-verification.md](docs/architecture/m3-verification.md)。
M2 验收见 [docs/architecture/m2-verification.md](docs/architecture/m2-verification.md)
（结论 **CONDITIONAL_PASS**，wkls 实时几何 fetch 未验证）。
M1 验收见 [docs/architecture/m1-verification.md](docs/architecture/m1-verification.md)。
设计依据见 `docs/research/` 与 `docs/architecture/`。

## 安装

```bash
uv sync --dev
# 可选：GeoQC 0.2.0（未发布到 PyPI，固定 commit）
uv sync --dev --extra quality
# 可选：Overture 区域解析（wkls）
uv sync --dev --extra overture
# 可选：OSM 行政边界（osmnx）
uv sync --dev --extra osm
```

## MCP 工具

| 工具 | 作用 |
|---|---|
| `resolve_region` | 合并 pycountry、geoBoundaries、wkls、OSM 与自然区域；歧义时返回候选，不静默选择 |
| `fetch_boundary` | 按 `source`（geoBoundaries / Natural Earth / wkls / OSM / CGAZ）获取；校验哈希，写入 dataset manifest。CGAZ 或 `background=true` 返回 `job_id` |
| `get_job_status` | 查询后台作业状态、进度、结果与结构化错误 |
| `cancel_job` | 取消后台作业；终态不可降级 |
| `validate_boundary` | 读取本地边界文件，输出带证据的质量报告；可选覆盖完整性、跨源逐单元对比与离线重放 |
| `export_boundary` | 许可门禁通过后导出 GeoPackage/GeoParquet/GeoJSON，并写 `*.license.json` |

资源：`geoboundary://sources` 返回数据集级 source registry；`geoboundary://natural-regions`
返回自然区域策展定义与来源（无多边形）。

启动：

```bash
uv run geoboundary-mcp
```

## 数据源与许可

- **geoBoundaries**：逐条读取 `boundaryLicense / licenseSource / licenseDetail`；gbOpen 为 CC BY 4.0 / ODbL，实际许可逐条不同。
- **Natural Earth v5.1.2**：Public Domain；10m/50m/110m 文件使用固定 SHA-256，ADM1 10m 覆盖 251 个国家和地区，支持 `bbox` AOI 裁剪。
- **Overture（wkls，可选）**：本地元数据解析 country/region/county/locality，按 id 取几何；ODbL + CC BY 4.0 义务并集。
- **OSM（osmnx，可选）**：Nominatim/Overpass 行政边界；只返回多边形并记录 `admin_level`，拒绝 centroid；ODbL 1.0 share-alike。
- **天地图（官方）**：`source="tianditu"`，需 `TIANDITU_TOKEN`；中国行政边界优先使用，CGCS2000，导出前需人工复核服务条款。
- **CGAZ（geoBoundaries 复合数据）**：ADM0–ADM2 单文件 100–550MB，必须异步 job；复合文件没有 per-composite license，义务是组成记录许可的并集，导出默认阻断。
- **自然区域**：高原/山脉/流域/海域只提供策展定义、来源与版本，不生成多边形。
- **精度**：fetch 与 validate 记录 `processing.precision`（顶点数、平均段长、最粗要素）；平均段长 > 5 km 触发 WARN。geoBoundaries CHN ADM1 上游仅约 110 顶点，省级制图应改用官方源或 Natural Earth 10m。
- 未知、`NA` 或非标准许可不会默认允许：`export_boundary` 会阻断，除非调用方显式确认。
- 混合许可导出生成义务并集（attribution、share-alike、修改说明），不静默合并来源。

```bash
# Natural Earth 示例：Senegal ADM1，AOI 仅取 Dakar 附近
fetch_boundary(region_ref="SEN:ADM1", source="naturalearth", scale="10m",
               bbox=[-17.55, 14.62, -17.4, 14.88])
export_boundary(dataset_path="<dataset_path>", output_path="sen.gpkg")

# Overture 示例：先解析，再把候选 path 传给 fetch_boundary
resolve_region(query="Franklin, PA")
fetch_boundary(region_ref="wkls.by_id('<uuid>')", source="wkls")

# OSM 示例：确认候选 id 后按 osm_ref 取多边形
fetch_boundary(region_ref="Franklin, PA", source="osm", osm_ref="R123456")

# CGAZ 示例：全球复合数据，返回 job_id，用 get_job_status 轮询
fetch_boundary(region_ref="global", level="ADM1", source="cgaz")
get_job_status(job_id="<job_id>")
```

## 异步作业

CGAZ 或 `background=true` 的获取会写入 SQLite 作业库（默认
`~/.geoboundary/jobs.sqlite3`，可用 `GEOBOUNDARY_HOME` 覆盖），由线程池执行：

- `fetch_boundary` 立即返回 `status=accepted` + `job_id`；`accepted` 不是完成。
- `get_job_status` 返回 `queued/running/succeeded/failed/cancelled`、`progress`、`message`、
  `result` 或结构化 `error`。
- `cancel_job` 协作式取消；已成功/失败的作业保持终态。
- 进程重启时，遗留的 `running` 作业标记为 `failed` + `interrupted`，不会伪装成成功。
- 下载按相位与字节上报进度；所有下载走 HTTPS、大小上限、有界重试与安全解压。

## 几何策略

跨 180° 的反经线几何用 `antimeridian` 拆分；无效几何用 `shapely.make_valid` 修复；
多部件与内环（空洞）保留，不合并、不填充。处理计数写入 manifest 的
`processing.geometry`（`GeometryProfile`），证据见
[docs/architecture/m2-verification.md](docs/architecture/m2-verification.md)。

## 质量、对比与复现

- **GeoQC 全量适配**：优先 `audit_dataset`（文件级），回退 `audit_geodataframe`（内存）；保留
  `schema_version`、issue `fingerprint`、`severity`、`repair_risk`。GeoQC 的 `skipped` 检查
  按 `insufficient_evidence` 处理，不折算为通过。
- **覆盖完整性**：`validate_boundary(..., reference_path=...)` 逐单元列出 `missing / extra /
  geometry_mismatches`；只给 `expected_count` 时只能做数量检查，明确标为证据不足。
- **跨源对比**：同名（去重音/行政后缀）、ISO+名称、几何包含三种匹配；先重投影到
  `EPSG:6933`，逐单元输出 IoU、对称差面积、Hausdorff 距离与质心距离，并标明左右来源。
- **lockfile 与离线重放**：每次 fetch 写 `lockfile.json`；`validate_boundary(..., replay=true)`
  校验 manifest、数据文件、来源字段与内容指纹。篡改任一文件都会失败并列出期望/实际差异。
- **几何修复记录**：manifest `processing.geometry.repairs` 保留原/修复后哈希、方法、面积差与
  几何类型变化。

## Skills

`geoboundary-workflow`、`source-selection`、`region-resolution`、`boundary-quality`、
`scientific-export`。

## 开发

```bash
uv run pytest
uv run ruff check .
uv run mypy src
```

## 许可

项目自身代码许可待所有者决定（见 [ADR-001](docs/architecture/adr-001-composition-first.md)）。数据集许可逐条记录，不随包分发任何数据。
