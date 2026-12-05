# MCP 接口

`src/geoboundary/mcp_server.py` 用 `MCPServer` 注册 6 个工具和 2 个资源。工具 schema 由 Python 函数签名生成；本文的参数名、默认值与返回字段均按源码与运行时 schema 核对。

## 1. 工具总表

| 工具 | 作用 | 成功 `status` |
|---|---|---|
| `resolve_region` | 合并多来源解析国家/省/市/自然区域 | `resolved` / `ambiguous` / `not_found` |
| `fetch_boundary` | 按来源获取边界；CGAZ 或 `background=true` 转异步 job | `ok` 或 `accepted` |
| `get_job_status` | 查询后台作业状态、进度、结果与错误 | `ok` |
| `cancel_job` | 请求取消后台作业 | `ok` |
| `validate_boundary` | 质量报告；可选覆盖、对比与离线重放 | `ok` |
| `export_boundary` | 许可门禁后导出 GPKG/GeoParquet/GeoJSON | `ok` |

工具失败统一返回 `status="error"` 的错误信封（见 §8）。

## 2. `resolve_region`

参数：

| 参数 | 类型 | 默认 | 说明 |
|---|---|---|---|
| `query` | string | 必填 | 地名、ISO3、自然区域名等 |
| `level_hint` | string \| null | `null` | 归一化为 `ADM0`–`ADM5` 后过滤候选 |
| `country_hint` | string \| null | `null` | ISO3/ISO2/国家名，限定候选国家 |
| `include_wkls` | boolean | `true` | 是否查询 Overture（wkls）候选 |
| `include_osm` | boolean | `false` | 是否查询 OSM（Nominatim）候选 |

返回 `ResolveResult`：

```json
{
  "status": "resolved | ambiguous | not_found",
  "query": "...",
  "candidates": [],
  "sources_queried": [],
  "warnings": [],
  "message": null
}
```

`RegionCandidate` 字段：`name`、`level`、`parent`、`iso3`、`iso2`、`source`、`id`、`path`、`bbox`、`definition_note`、`fetchable`、`evidence`。

语义：

- 恰好一个候选且没有自然区域命中 → `resolved`。
- 多个候选，或命中自然区域 → `ambiguous`；`message` 要求让用户确认，不得静默选择第一个。
- 没有候选 → `not_found`；这不是错误信封，`sources_queried` 与 `warnings` 用于说明查过哪些来源。
- 自然区域候选 `source="natural-regions"`、`level="natural_region"`、`fetchable=false`、`bbox=null`；系统不生成多边形。
- geoBoundaries catalog 获取失败不会中断解析：结果会带 `warnings`，其他来源仍可用。
- `include_wkls=true` 但未安装 `overture` extra 时，只追加 warning 并跳过该来源；`include_osm=true` 同理。

## 3. `fetch_boundary`

参数：

| 参数 | 类型 | 默认 | 说明 |
|---|---|---|---|
| `region_ref` | string | 必填 | `ISO3` 或 `ISO3:ADMx`；wkls 用候选 `path`（含 UUID）；OSM 用 place；tianditu 用中文行政区名（如 `江苏省`） |
| `level` | string | `"ADM1"` | geoBoundaries `ADM0`–`ADM5`；Natural Earth `ADM0/ADM1`；CGAZ `ADM0/ADM1/ADM2` |
| `variant` | string | `"simplified"` | 仅 geoBoundaries 使用：`simplified` / `full` |
| `source` | string | `"geoboundaries"` | `geoboundaries` / `naturalearth` / `wkls` / `osm` / `cgaz` / `tianditu` |
| `scale` | string | `"10m"` | 仅 Natural Earth：`10m` / `50m` / `110m` |
| `bbox` | number[] \| null | `null` | 仅 Natural Earth 支持 AOI 裁剪 |
| `output_dir` | string \| null | `null` | 自定义 dataset 根目录；默认 `~/.geoboundary/datasets` |
| `osm_ref` | string \| null | `null` | 仅 OSM：`R123` / `W123` / `N123`（无前缀按 R） |
| `admin_level` | string \| null | `null` | 仅 OSM：作为 `admin_level` tag 过滤 |
| `background` | boolean | `false` | `true` 时任意来源都转异步 job |

`source` 归一化：`wkls`、`overture`、`overture-wkls` 都映射到 `wkls`；其余按小写处理。

参数约束（均返回 `invalid_input`）：

- 未知 source，或 registry 中 `status != "active"` 的 source。
- `region_ref` 为空。
- geoBoundaries 传 `bbox`。
- Natural Earth 传 `variant != "simplified"`（应改用 `scale`）。
- CGAZ：`region_ref` 不在 `{global, all, world, *}`；或传 `bbox`。
- `region_ref` 的 ISO3 不是 3 个字母，或 `level` 不是 `ADM0`–`ADM5`。

成功（同步）返回：

```json
{
  "status": "ok",
  "dataset_path": ".../boundary.geojson",
  "manifest_path": ".../manifest.json",
  "dataset_id": "...",
  "boundary": { "...": "BoundaryRecord" },
  "provenance": { "...": "FetchProvenance" },
  "warnings": []
}
```

`BoundaryRecord` 关键字段：`source_id`、`iso3`、`iso2`、`adm_level`、`boundary_id`、`name`、`parent`、`year`、`license`、`source_url`、`download_url`、`sha256`、`bbox`、`feature_count`、`adm_unit_count`、`warnings`。

`FetchProvenance` 字段：`retrieved_at`、`release`、`snapshot_id`、`source_url`、`download_url`、`sha256`、`tool_version`、`parameters`。

异步返回：

```json
{
  "status": "accepted",
  "job_id": "...",
  "poll_with": "get_job_status",
  "message": "..."
}
```

`accepted` **不是完成**，必须轮询到终态；job 的 `result` 与同步成功体相同（含 `dataset_path`、`manifest_path`、`boundary`、`provenance`、`warnings`）。

其他行为：

- CGAZ 恒走 job，即使 `background=false`；结果里 `boundary.source_id="cgaz"`，许可权限标志为 `null`。
- 所有适配器写 `boundary.geojson` + `manifest.json` + `lockfile.json`；geoBoundaries / Natural Earth / CGAZ 另写 `metadata.json`，wkls / OSM 不写；dataset 目录名由 `dataset_id` 决定。
- 响应不内联 geometry/coordinates，只返回路径、要素数、bbox 与摘要（ADR-002）。

## 4. `get_job_status`

参数：`job_id`（string，必填）。

返回：

```json
{
  "status": "ok",
  "job": {
    "job_id": "...",
    "status": "queued | running | succeeded | failed | cancelled",
    "progress": 0.0,
    "message": "...",
    "created_at": "...",
    "updated_at": "...",
    "result": null,
    "error": null
  }
}
```

- `result` 只在 `succeeded` 时有值；`error` 只在 `failed` 时为结构化错误字典。
- 未知 job 返回错误信封 `code="not_found"`（不是 `job_not_found`；见 [error-codes.md](architecture/error-codes.md) §7）。

## 5. `cancel_job`

参数：`job_id`（string，必填）。

返回与 `get_job_status` 相同的 `{"status":"ok","job":...}`。语义：

- 请求取消 `queued` / `running` 作业；`JobRunner.cancel()` 置协作标志、尝试撤销排队 future，并立即持久化 `cancelled`。
- 已处于终态（`succeeded` / `failed` / `cancelled`）的作业保持原状态，不降级已成功结果。
- 被取消的 job `status="cancelled"`，`error=null`；没有 `job_cancelled` 错误码。
- 未知 job 返回 `not_found`。

## 6. `validate_boundary`

参数：

| 参数 | 类型 | 默认 | 说明 |
|---|---|---|---|
| `dataset_path` | string | 必填 | 本地 GeoJSON/GPKG/Parquet 文件或 dataset 目录 |
| `profile` | string \| null | `null` | GeoQC 内置 preset 或 `.json`/`.yaml` profile 路径 |
| `reference_path` | string \| null | `null` | 参考 dataset；触发逐单元对比 + 覆盖 |
| `expected_units` | string[] \| null | `null` | 期望单元名称列表 |
| `expected_count` | integer \| null | `null` | 期望单元数量（只能做数量检查） |
| `replay` | boolean \| null | `null` | `null` 自动判断；`true` 强制；`false` 关闭 |
| `name_column` | string \| null | `null` | 自定义名称列 |
| `id_column` | string \| null | `null` | 自定义 id 列 |
| `target_crs` | string | `"EPSG:6933"` | 对比/覆盖的统一投影 |
| `min_iou` | number | `0.9` | 逐单元匹配的 IoU 阈值 |

约束与语义：

- `reference_path`、`expected_units`、`expected_count` 最多提供一个；同时提供返回 `expected_ambiguous`。
- 只给 `expected_count`：数量一致时 `coverage.count=pass`、`coverage.identity=not_run`，整体 `insufficient_evidence`；数量不一致时 `failed`。
- `profile` 内置名称：`parcel`、`road-network`（兼容 `road`）、`administrative-boundary`（兼容 `admin-boundary` / `admin_boundary`）、`point-survey`（兼容 `point_survey`）。也接受 profile 文件路径。
- `replay=null` 时仅当同目录存在 `lockfile.json` 且覆盖被验收文件（或 `dataset_path` 是目录）才自动重放；避免误用同目录他人的 lockfile。
- `replay=true` 但缺 lockfile：报告 `replay.status="insufficient_evidence"`，`replay.checks[].check_id="lockfile.present"` 为 `not_run`；这不是工具错误。
- 质量后端：优先 GeoQC（文件级 `audit_dataset`，失败回退 `audit_geodataframe`）；未安装或都失败时回退内置检查，`backend` 为 `builtin` / `builtin+fallback`。

返回：

```json
{
  "status": "ok",
  "report": {
    "schema_version": "1.0",
    "dataset_path": "...",
    "backend": "geoqc | builtin | builtin+fallback",
    "generated_at": "...",
    "checks": [],
    "verdict": "passed | passed_with_warnings | failed | insufficient_evidence",
    "summary": {},
    "dataset_fingerprint": "...",
    "geoqc_schema_version": null,
    "quality_score": null,
    "category_scores": [],
    "issues": [],
    "repairs": [],
    "coverage": null,
    "comparison": null,
    "replay": null
  }
}
```

`QualityCheck` 字段：`check_id`、`category`、`status`（`pass|warn|fail|skipped|not_run`）、`message`、`threshold`、`observed`、`evidence`。

`verdict` 推导（`derive_verdict`）：

- 任一 `fail` → `failed`；
- 无检查，或存在 `skipped` / `not_run` → `insufficient_evidence`（证据缺口优先于 warning）；
- 存在 `warn` → `passed_with_warnings`；
- 全部 `pass` → `passed`。

`coverage` / `comparison` / `replay` 仅在实际触发时出现；结构和示例见 [api.md](api.md)。

## 7. `export_boundary`

参数：

| 参数 | 类型 | 默认 | 说明 |
|---|---|---|---|
| `output_path` | string | 必填 | 输出文件路径（不能是目录） |
| `dataset_path` | string \| null | `null` | 单个 dataset 文件或目录 |
| `dataset_paths` | string[] \| null | `null` | 多个 dataset；`dataset_path` 会插到列表最前 |
| `output_format` | string | `"gpkg"` | `gpkg`/`geopackage`、`parquet`/`geoparquet`、`geojson`/`json` |
| `layer` | string \| null | `null` | GeoPackage 图层名；多数据集且格式非 `gpkg` 时返回 `invalid_input`；非 GPKG 格式固定为 `boundary` |
| `target_crs` | string \| null | `null` | 缺省沿用首个输入 CRS；GeoJSON 强制 `EPSG:4326` |
| `confirm_unknown_license` | boolean | `false` | 显式确认未知许可后才放行 |
| `overwrite` | boolean | `false` | 输出已存在时必须显式设为 `true` |

语义：

- `dataset_path` 与 `dataset_paths` 至少提供一个，否则 `invalid_input`。
- 每个输入必须有 `manifest.json`；缺失返回 `missing_manifest`，解析失败返回 `manifest_invalid`。
- 导出前复核 manifest `checksums`；任一文件 SHA-256 不一致抛 `checksum_mismatch`。
- 许可门禁：未知/`NA`/非标准许可默认 `license_blocked`；`redistribution_allowed=false` 始终阻断。只有用户明确确认后，才可传 `confirm_unknown_license=true`，结果仍保留 warning。
- 格式：
  - GeoPackage：每个 dataset 一个图层，图层名由 `dataset_id` 清洗生成；`layer` 可指定 GPKG 图层名，多数据集 + 非 GPKG 会被拒绝。
  - GeoParquet：单图层 `boundary`；多数据集合并并新增 `_source_dataset` 列。
  - GeoJSON：单图层 `boundary`；强制 `EPSG:4326`，传其他 `target_crs` 返回 `invalid_input`。
- 写出后回读校验要素数与 CRS；不一致抛 `verification_failed`。
- 输出已存在且 `overwrite=false` → `output_exists`。

成功返回 `ExportResult`：

```json
{
  "status": "ok",
  "output_path": "...",
  "format": "gpkg | geoparquet | geojson",
  "layers": [
    {"name": "...", "source_dataset": "...", "feature_count": 14, "crs": "..."}
  ],
  "feature_count": 14,
  "crs": "...",
  "license_summary": {"...": "LicenseSummary"},
  "license_summary_path": "<output_path>.license.json",
  "warnings": [],
  "verified": true
}
```

## 8. 错误信封

所有工具失败返回：

```json
{
  "status": "error",
  "error": {
    "code": "invalid_input",
    "message": "...",
    "recoverable": false,
    "suggestions": ["..."]
  }
}
```

- 所有 `GeoBoundaryError` 子类通过 `to_dict()` 序列化：`code`、`message`、`recoverable`、`suggestions`。
- `ambiguous_region` 额外带 `candidates` 列表（每个候选是 `_row_payload` 字典）。
- 未映射异常由 `_internal_error_payload()` 返回 `code="internal_error"`，不泄漏 traceback；它不代表数据或质量结论。
- 错误码、`recoverable` 语义与逐条动作见 [architecture/error-codes.md](architecture/error-codes.md)。

## 9. 状态语义速查

| 位置 | 值 | 含义 |
|---|---|---|
| `resolve_region` 顶层 | `resolved` | 恰好一个候选 |
| `resolve_region` 顶层 | `ambiguous` | 多候选或自然区域；必须让用户确认 |
| `resolve_region` 顶层 | `not_found` | 没匹配到候选（不是错误信封） |
| `fetch_boundary` 顶层 | `ok` | 同步获取完成 |
| `fetch_boundary` 顶层 | `accepted` | 已提交 job；**未完成** |
| job | `queued` | 已创建，尚未开始 |
| job | `running` | 正在执行；`progress` 在 `[0,1]` |
| job | `succeeded` | 终态；`progress=1.0`，`result` 有值 |
| job | `failed` | 终态；`error` 有结构化错误 |
| job | `cancelled` | 终态；`error=null` |
| `validate_boundary` / `export_boundary` 顶层 | `ok` | 工具执行完成；数据质量看 `report.verdict`，许可看 `license_summary` |
| 任意工具 | `error` | 工具失败；看 `error.code` |

## 10. 资源

### `geoboundary://sources`

- 名称：`boundary_sources`；MIME：`application/json`。
- 返回 `SourceRegistry`：`schema_version`（`"1.0"`）与 `sources` 列表。
- 每个 `BoundarySource`：`id`、`name`、`provider`、`coverage`、`levels`、`variants`、`endpoint`、`license`、`attribution`、`authority`、`freshness`、`status`、`notes`。
- 当前顺序（契约测试固化）：`geoboundaries`、`naturalearth`、`wkls`、`osm`、`cgaz`。

### `geoboundary://natural-regions`

- 名称：`natural_regions`；MIME：`application/json`。
- 返回 `NaturalRegionRegistry`：`schema_version`（`"1.0"`）与 `regions` 列表。
- 每个 `NaturalRegionDefinition`：`id`、`name`、`aliases`、`kind`、`definition`、`source`、`source_url`、`source_version`、`authority`、`notes`。
- 不包含 geometry/coordinates/bbox；自然区域只供定义确认，不供取几何。
