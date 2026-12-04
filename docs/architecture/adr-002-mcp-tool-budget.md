# ADR-002：MCP 工具预算与结果契约

- 状态：Provisional（2026-12-04）
- 相关：ADR-001、`docs/research/geoboundary-architecture-review.md` §4.2

## 背景

gisMcp 把库 API 平铺成 98 个工具，agent 难以选择，schema 未类型化，错误模式不一致。边界任务真正的意图只有四个：解析区域、取边界、验边界、可选导出。

## 决策

### 工具预算

| 阶段 | 工具 | 说明 |
|---|---|---|
| M0 | `resolve_region` | 国家/地区查询；返回 `resolved / ambiguous / not_found`，歧义给候选，不静默选择 |
| M0 | `fetch_boundary` | 同步获取小文件；返回 dataset 路径、manifest、provenance、逐条许可 |
| M0 | `validate_boundary` | 质量报告；`fail` 与 `not_run` 都带证据，不折算成 `pass`；M3 起可选覆盖/对比/重放 |
| M1 | `export_boundary` | 导出前做许可检查；默认 GeoPackage |
| M4 | `get_job_status` | 仅在 CGAZ/大文件返回 `job_id` 时增加 |
| M4 | `cancel_job` | 与 `get_job_status` 成对；异步作业必须可取消 |

资源：`geoboundary://sources` 返回数据集级 source registry（M0 仅 geoBoundaries）。

### 结果契约

- 所有工具返回结构化 JSON；错误使用统一 `{status, error: {code, message, recoverable, suggestions}}`。
- 大几何不内联在工具响应中，只返回文件路径、要素数、bbox 和摘要。
- 每次 fetch 必须携带：source、release/snapshot、URL、SHA-256、逐条许可、feature_count 与 `admUnitCount` 断言结果。
- 许可未知保持 `null`；报告 verdict 只能是 `passed / passed_with_warnings / failed / insufficient_evidence`。
- MCP 契约测试直接走 `Client.call_tool`，不手写 schema 断言。

## 后果

- 工具数量受控，策略留在 Skills；新增工具需要 ADR 或明确里程碑。
- 结构化错误让 agent 可恢复；但工具内部异常仍需测试覆盖，避免只在 happy path 上工作。
- M0 不实现异步 job；大文件在 M4 之前会被同步超时/大小上限拦截，这是有意的范围限制。

## M1 实现状态（2026-12-04）

- `fetch_boundary` 增加 `source` 参数，分发到 geoBoundaries 或 Natural Earth；`variant` 仅用于前者，`scale`/`bbox` 仅用于后者。
- `export_boundary` 已实现：GeoPackage（默认，多数据集多图层）、GeoParquet、GeoJSON；导出前校验 manifest 与文件 SHA-256。
- 许可未知/`NA`/非标准：默认阻断并返回 `license_blocked`；只有显式 `confirm_unknown_license=true` 才放行，并保留警告。
- 混合许可：`LicenseSummary` 输出 attribution、share-alike、修改说明的义务并集；ODbL 单独提示。
- `geoboundary://sources` 返回随包分发的 `data/sources.json`（geoBoundaries、Natural Earth v5.1.2），resource 与 fetch 分发共用同一份注册表。
- Natural Earth 采用 pooch 风格的固定 SHA-256 注册表，但复用现有 HTTPS/大小上限/安全解压下载路径，不额外引入 pooch 依赖；哈希不匹配即失败，不降级为“下载最新”。

## M2 实现状态（2026-12-04，验收 CONDITIONAL_PASS）

- 工具数量保持 4 个：`resolve_region` 扩展合并 pycountry/geoBoundaries/wkls/OSM/自然区域候选；`fetch_boundary` 增加 `source="wkls"|"osm"`、`osm_ref` 与 `admin_level`。
- 新增资源 `geoboundary://natural-regions`：自然区域只有策展定义、来源与版本，不带几何。
- 歧义协议不变：`resolved | ambiguous | not_found`；自然区域命中固定返回 `ambiguous` 且候选 `fetchable=false`。
- 可选依赖不进入主依赖：`overture` extra 提供 wkls，`osm` extra 提供 osmnx；未安装时解析返回 warning，不中断其他来源。
- OSM/wkls fetch 统一走 `GeometryProfile`（antimeridian + make_valid），处理计数写入 manifest `processing.geometry`。
- 许可：OSM ODbL 1.0；Overture Divisions 按 ODbL + CC BY 4.0 并集；导出仍由同一 license 门禁阻断/提示 share-alike。

## M3 实现状态（2026-12-04，验收 CONDITIONAL_PASS）

- 工具数量仍为 4；`validate_boundary` 增加 8 个可选参数：
  `reference_path`、`expected_units`、`expected_count`、`replay`、`name_column`、
  `id_column`、`target_crs`、`min_iou`。
- 覆盖完整性：`coverage.missing / coverage.extra / coverage.geometry`，数量-only 检查
  另加 `coverage.identity=not_run`。
- 跨源对比：重投影到 `EPSG:6933`，逐单元 IoU、对称差、Hausdorff、质心距离；
  匹配顺序为 ISO+名称 → 名称（一侧缺 ISO 时）→ 几何包含。
- 离线重放：fetch 写 `lockfile.json`；`replay=true` 或缺省检测到覆盖该文件的 lockfile
  时校验 manifest、逐文件哈希、来源身份与内容指纹。
- verdict 优先级：`failed` > `insufficient_evidence`（含 skipped/not_run）>
  `passed_with_warnings` > `passed`；warning 不能掩盖证据缺口。

## M4 实现状态（2026-12-04，验收 PASS）

- 工具数量 6：4 个核心工具 + `get_job_status` + `cancel_job`。这是 ADR 预算的唯一一次
  成对扩展；两者只服务异步作业，不引入新的数据能力。
- `fetch_boundary` 增加 `background`；CGAZ 恒走异步作业，返回 `status=accepted` 与
  `job_id`。作业库为 SQLite WAL，支持进度、取消与重启恢复（遗留 running 标记
  `failed/interrupted`）。
- CGAZ 作为第 5 个数据源注册，ADM0–ADM2；复合许可是组成记录义务并集，权限未知，
  导出默认阻断。
- 所有工具增加未映射异常兜底 `internal_error`；下载/解压安全边界见
  `docs/architecture/m4-verification.md`。

## M5 实现状态

- M5 只增加 Python SDK 与 CLI，不新增 MCP 工具或资源；CLI 复用核心函数，不复制业务逻辑。
