# CLI

Typer CLI 已实现，入口为 `geoboundary`（`pyproject.toml: geoboundary = "geoboundary.cli:main"`）。它薄封装同一 core（`resolve` / `fetch` / `assess` / `export`），不复制业务判定。

```bash
uv run geoboundary --help
uv run geoboundary --version
```

- `--version` / `-V`：输出 `geoboundary <version>` 并退出 0。
- 无参数时显示帮助（`no_args_is_help=True`）。
- 所有命令都支持 `--json`（`sources` 除外，它始终输出 JSON）；错误在 `--json` 下输出统一错误信封。

## 1. 命令总表

| 命令 | 用途 | 关键参数 |
|---|---|---|
| `geoboundary fetch` | 按来源获取边界；CGAZ 或 `--background` 转作业 | `region_ref`、`--source`、`--level`、`--variant`、`--scale`、`--bbox`、`--osm-ref`、`--admin-level`、`--output-dir`、`--background`、`--json` |
| `geoboundary job` | 查询或取消后台作业；可阻塞等待 | `job_id`、`--cancel`、`--wait`、`--json` |
| `geoboundary plan` | 解析区域并列出候选；歧义退出码 3 | `query`、`--level`、`--json` |
| `geoboundary validate` | 质量报告 + 覆盖 + 对比 + 重放 | `path`、`--reference`、`--expected-units`、`--expected-count`、`--replay/--no-replay`、`--profile`、`--json` |
| `geoboundary inspect` | 查看 manifest 与 lockfile 摘要 | `path`、`--json` |
| `geoboundary simplify` | 按精度等级简化并输出偏差报告 | `path`、`--level`、`--tolerance-m`、`--target-scale`、`--metric-crs`、`--output`、`--report`、`--layer`、`--overwrite`、`--json` |
| `geoboundary export` | 许可门禁后导出 GPKG/GeoParquet/GeoJSON | `path`、`output`、`--format`、`--confirm-unknown-license`、`--overwrite`、`--json` |
| `geoboundary providers` | 来源注册表摘要表 | `--json` |
| `geoboundary sources` | 完整 source registry JSON | 无选项 |
| `geoboundary cache` | 查看缓存；`--clear --yes` 清空 | `--clear`、`--yes`、`--json` |

内部命令 `geoboundary _run-job <job_id>` 为隐藏命令，由 `fetch --background` / CGAZ 自动派生的子进程调用；不应作为用户 API。

## 2. `fetch`

```text
geoboundary fetch REGION_REF [OPTIONS]
```

参数/选项：

| 名称 | 类型 | 默认 | 说明 |
|---|---|---|---|
| `REGION_REF` | 位置参数，必填 | — | ISO3、ISO3:ADMx、`global`（CGAZ）、wkls Overture id 或中文行政区名（tianditu） |
| `--source` / `-s` | string | `geoboundaries` | `geoboundaries|naturalearth|wkls|osm|cgaz|tianditu`；`overture`/`overture-wkls` 归一化为 `wkls` |
| `--level` | string | `ADM1` | ADM0–ADM5；CGAZ 仅 ADM0–ADM2 |
| `--variant` | string | `simplified` | geoBoundaries：`simplified|full` |
| `--scale` | string | `10m` | Natural Earth：`10m|50m|110m` |
| `--bbox` | string | 无 | `xmin,ymin,xmax,ymax`（EPSG:4326，仅 Natural Earth） |
| `--osm-ref` | string | 无 | 仅 OSM：要素引用（`R123`/`W123`/`N123`），转发给 `OsmSource.fetch(osm_ref=...)` |
| `--admin-level` | string | 无 | 仅 OSM：作为 `boundary=administrative` 要素的 `admin_level` tag 过滤（如 `8`） |
| `--output-dir` | path | 无 | 数据集输出根目录；默认 `GEOBOUNDARY_HOME/datasets` |
| `--background` | bool | false | 提交后台作业并立即返回 `job_id` |
| `--json` | bool | false | 输出 JSON |

行为：

- 同步成功输出（JSON）：`{"status":"ok", ...FetchResult}`，含 `dataset_path`、`manifest_path`、`dataset_id`、`boundary`、`provenance`、`warnings`。
- `--background` 或 `--source cgaz`：立即输出 `{"status":"accepted","job_id":"...","poll_with":"geoboundary job <job_id> 或 MCP get_job_status","message":"..."}`。作业由独立子进程执行，写入 `GEOBOUNDARY_HOME/jobs.sqlite3`；进程退出不影响作业。用 `geoboundary job <job_id> --wait <秒>` 轮询（见 §2.1）。
- `--bbox` 会校验 4 个有限数字且 `minx < maxx`、`miny < maxy`；格式错误为 `invalid_input`。
- 与 MCP 相同的参数限制：geoBoundaries/CGAZ 拒绝 bbox；Natural Earth 拒绝非 `simplified` variant；CGAZ 要求 `REGION_REF=global`。
- CLI 的 OSM 分支支持 `--osm-ref` / `--admin-level`，并在 `_run_fetch` 中转发给 `OsmSource.fetch()`；多候选且未给 `--osm-ref` 时返回 `ambiguous_region`。
- CLI 的 wkls 分支直接按 `REGION_REF` 取 id，需传候选 `path`（含 UUID）。

## 2.1 `job`

```text
geoboundary job JOB_ID [OPTIONS]
```

| 名称 | 类型 | 默认 | 说明 |
|---|---|---|---|
| `JOB_ID` | 位置参数，必填 | — | `fetch --background` 或 CGAZ 返回的 `job_id` |
| `--cancel` | bool | false | 请求取消作业；已终态保持原状态 |
| `--wait` | float | 无 | 最多等待 N 秒直到终态；`0` 表示只查一次 |
| `--json` | bool | false | 输出 JSON |

- JSON：`{"status":"ok","job":{job_id,status,progress,message,created_at,updated_at,parameters,result,error}}`，`job` 来自 `JobRecord`。
- 非 JSON：打印 `job_id`、`状态`、`进度`、`说明`，以及 `result` / `error`（存在时）。
- 未知 job：`not_found`，退出 1。
- `--wait` 只在未取消时轮询；到终态或超时返回当前记录。
- 与 MCP `get_job_status` / `cancel_job` 共用同一作业库；`cancel` 为持久化取消。

## 3. `plan`

```text
geoboundary plan QUERY [--level TEXT] [--json]
```

- 调用 `resolve_region(query, level_hint=level, natural_regions=...)`；catalog 不可用时追加 warning，不中断。
- 输出 `ResolveResult`：`status` 为 `resolved | ambiguous | not_found`，候选含 `name/source/level/id/path/fetchable` 等。
- `resolved`：退出码 0。
- `ambiguous`：先输出候选，再以退出码 3 结束；绝不自动选择。
- `not_found`：在 `--json` 下转为错误信封 `code="not_found"`，退出码 1；非 JSON 模式把错误写到 stderr。
- CLI 没有 `--country-hint`、`--include-wkls`、`--include-osm`；`resolve_region` 使用默认 `include_wkls=True`、`include_osm=False`。未安装 wkls 时只产生 warning。

## 4. `validate`

```text
geoboundary validate PATH [OPTIONS]
```

| 名称 | 类型 | 默认 | 说明 |
|---|---|---|---|
| `PATH` | 位置参数，必填 | — | 数据集目录或数据文件路径 |
| `--reference` | path | 无 | 参考数据集路径；触发跨源逐单元对比 + 覆盖 |
| `--expected-units` | string | 无 | 逗号分隔的期望单元名；空列表报 `invalid_input` |
| `--expected-count` | int ≥ 0 | 无 | 期望单元数量（只能做数量检查） |
| `--replay/--no-replay` | bool | 无 | 强制开启/关闭离线重放；默认按 lockfile 自动判断 |
| `--profile` | string | 无 | GeoQC 内置 preset 或 `.json`/`.yaml` profile 路径 |
| `--json` | bool | false | 输出 JSON |

- 成功 JSON：`{"status":"ok","report":...QualityReport}`。
- 未暴露 `--target-crs`、`--min-iou`、`--name-column`、`--id-column`；使用 `assess_dataset` 默认值（`EPSG:6933`、`0.9`）。
- `--expected-units` 与 `--expected-count` / `--reference` 同时提供时，core 返回 `expected_ambiguous`。
- 质量结论只看 `report.verdict`；`not_run` / `skipped` 不是通过。

## 5. `inspect`

```text
geoboundary inspect PATH [--json]
```

读取 dataset 目录或文件所在目录的 `manifest.json`；可选读取 `lockfile.json`。输出（JSON）：

```json
{
  "status": "ok",
  "dataset_path": "...",
  "manifest_path": ".../manifest.json",
  "dataset_id": "...",
  "created_at": "...",
  "layers": [],
  "sources": [],
  "licenses": [],
  "checksums": {},
  "lockfile": {
    "present": true,
    "path": ".../lockfile.json",
    "dataset_id": "...",
    "created_at": "...",
    "dataset_fingerprint": "...",
    "manifest_sha256": "...",
    "files": [],
    "sources": []
  }
}
```

- lockfile 不存在时 `lockfile.present=false`，但仍退出 0。
- lockfile 存在但不可解析时 `lockfile.error` 是错误字典，退出 0（摘要仍可用）。
- 缺 manifest 抛 `manifest_missing`，退出 1。
- 这是摘要，不重新计算质量或重放。

## 6. `simplify`

```text
geoboundary simplify PATH [OPTIONS]
```

按精度等级简化边界，输出派生文件与 JSON 偏差报告。默认不修改输入。

| 名称 | 类型 | 默认 | 说明 |
|---|---|---|---|
| `PATH` | 位置参数，必填 | — | 数据集目录或 `GeoJSON/GPKG/SHP/Parquet` 文件 |
| `--level` / `-l` | string | `high` | `low`（1:500 万，1000 m）、`medium`（1:100 万，200 m）、`high`（1:25 万，50 m）、`native`（不简化） |
| `--tolerance-m` | float | 无 | 显式简化参数（米），覆盖等级预设；与 `native` 互斥；实际最大偏移看报告 Hausdorff |
| `--target-scale` | int | 无 | 目标比例尺分母；容差 = 0.2 mm × 分母 |
| `--metric-crs` | string | 自动 | 显式米制投影 CRS（如 `EPSG:32631`）；自动选择理由写入报告 |
| `--output` / `-o` | path | `<输入名>.<level>.<后缀>` | 输出文件 |
| `--report` | path | `<输出>.simplify.json` | JSON 报告路径 |
| `--layer` | string | 无 | GPKG 输入/输出图层名 |
| `--overwrite` | bool | false | 允许覆盖已存在输出 |
| `--json` | bool | false | 输出 JSON 报告 |

行为：

- 多要素且 coverage 有效时使用 `shapely.coverage_simplify` 保持共享弧；否则逐要素
  `simplify(preserve_topology=True)`，并在报告的 `warnings` 中说明。
- 简化后若某要素的部件数/内环数减少、为空或无效，保留原几何并计入 `rejected_features`；
  绝不静默丢弃岛屿或填充孔洞。
- 输入只接受 Polygon/MultiPolygon；空几何或混合几何类型直接报 `invalid_input`，不写输出。
- `native` 保留原始几何（包括无效几何，只写 warning），不做 `make_valid`。
- 报告包含输入/输出 SHA-256（Shapefile 合并侧车）、`metric_crs` 选择理由、前后
  顶点/面/内环/面积/平均段长，以及 Hausdorff、对称差、IoU、面积误差与简化前后
  重叠/缝隙面积；GeoJSON 输出按 RFC 7946 转为 EPSG:4326。
- 输出路径不得等于输入；`--report` 不得等于输入或输出；已存在的报告默认需要
  `--overwrite`。容差必须是有限正数。
- 退出码：成功 0；输入/输出错误 1；不存在“部分成功”。

## 7. `export`

```text
geoboundary export PATH OUTPUT [OPTIONS]
```

| 名称 | 类型 | 默认 | 说明 |
|---|---|---|---|
| `PATH` | 位置参数，必填 | — | 数据集目录或数据文件路径 |
| `OUTPUT` | 位置参数，必填 | — | 输出文件路径 |
| `--format` | enum | `gpkg` | `gpkg|geoparquet|geojson` |
| `--confirm-unknown-license` | bool | false | 显式确认未知许可（仍需人工复核原文） |
| `--overwrite` | bool | false | 覆盖已存在输出 |
| `--json` | bool | false | 输出 JSON |

- 成功 JSON：`{"status":"ok", ...ExportResult}`。
- 许可未知/被禁止 → `license_blocked`，退出 1；agent 不得自行加 `--confirm-unknown-license`。
- 没有 `--target-crs` 选项：默认沿用输入 CRS；GeoJSON 强制 `EPSG:4326`。
- 没有 `--layer` 选项：单数据集导出；GPKG 图层名由 `dataset_id` 生成。

## 8. `providers` / `sources`

```bash
geoboundary providers [--json]
geoboundary sources
```

- `providers`：JSON 为 `{"status":"ok","providers":[{id,name,levels,status,license}]}`；表格输出含 `id/name/levels/status/license`。
- `sources`：直接输出完整 `SourceRegistry` JSON（`schema_version` + `sources`），没有 `--json` 选项，也没有 `status` 包装；等价 MCP `geoboundary://sources`。

## 9. `cache`

```bash
geoboundary cache [--json]
geoboundary cache --clear --yes [--json]
```

- 默认显示 `GEOBOUNDARY_HOME/cache` 的目录、大小、条目（从 `*/meta.json` 读取 `url/sha256/size_bytes/fetched_at`）。
- `--clear` 必须同时传 `--yes`；否则错误码 `confirmation_required`，退出 1。
- 清理范围严格限制在 `GEOBOUNDARY_HOME/cache`；符号链接只删除链接本身，不跟随；越界路径报 `unsafe_cache_path`。
- JSON：
  - 摘要：`{"status":"ok","cache":{"dir","exists","size_bytes","entries"}}`
  - 清理：`{"status":"ok","cache":{"dir","cleared":true,"removed_entries","size_bytes"}}`

## 10. 退出码

| 退出码 | 含义 | 触发 |
|---|---|---|
| `0` | 成功 | 命令完成；`--version`；`plan` 的 `resolved`；`inspect` 缺 lockfile 但 manifest 可用；`cache` 摘要/清理成功 |
| `1` | 结构化错误或运行失败 | `GeoBoundaryError`（如 `invalid_input`、`license_blocked`、`not_found`、`manifest_missing`、`confirmation_required`）；未映射异常转为 `internal_error` |
| `2` | CLI 用法错误 | Typer 缺必填参数、非法 enum（如 `--format kml`） |
| `3` | 区域歧义 | `plan` 返回 `ambiguous`，先列出候选再退出 |

`--json` 下退出码 1 仍输出 `{"status":"error","error":{...}}` 到 stdout；非 JSON 模式把错误与建议写到 stderr。

## 11. 限制

- OSM 精确取数可用 `--osm-ref` / `--admin-level`（或 MCP / Python SDK 的同名参数）。
- CLI 的 `validate` / `export` 没有 `--layer` 选项（`simplify` 支持 `--layer` 选择 GPKG 图层）；需要审计指定图层时用 Python API `assess_dataset(path, layer=...)` / `GeoBoundary.validate(..., layer=...)`，导出指定图层名时用 MCP `export_boundary(layer=...)`。
- CLI 没有 `--target-crs`、`--min-iou`、`--name-column`、`--id-column`；需要这些时用 MCP 或 Python API。
- CLI 的 job 由独立子进程执行（`_run-job`），不是 MCP server 的线程池；两者共用同一 `GEOBOUNDARY_HOME/jobs.sqlite3`。用 `geoboundary job <job_id> --wait <秒>` 查询，`--cancel` 取消。
- CLI JSON 输出是命令级契约，不是 JSON Schema 文件；字段来自上述 Pydantic 模型。
