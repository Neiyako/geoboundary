# 错误码契约

> 日期：2026-12-04
> 事实来源：`src/geoboundary/errors.py`、`src/geoboundary/jobs.py`、
> 各模块 `raise` 点、`src/geoboundary/mcp_server.py::_error_payload`。
> 本文把代码中真实存在的错误码标为“已实现”。尚未定义的 M4 契约码单独放在 §7，
> 不得被当作已经可用的契约。

## 1. 统一错误信封

MCP 工具失败时返回：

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

- 所有结构化错误继承 `GeoBoundaryError`，字段由 `to_dict()` 序列化：
  `code`、`message`、`recoverable`、`suggestions`。
- `ambiguous_region` 额外携带 `candidates`（`AmbiguousRegionError.to_dict()`）。
- 成功响应使用 `status: "ok"`（fetch/validate/export）或
  `resolved / ambiguous / not_found`（resolve）；错误恒为 `status: "error"`。
- `recoverable` 默认 `False`。网络/上游瞬态错误与未安装可选依赖显式标为
  `True`；它表示“原样重试可能成功”，不是“问题已解决”。
- `suggestions` 是给 agent 的动作提示，不是保证；agent 不得据 message 虚构成功。
- MCP 工具捕获 `GeoBoundaryError` 并返回其 `to_dict()`；其余异常由
  `_internal_error_payload()` 统一返回 `internal_error`（`mcp_server.py`），
  不泄漏 traceback。`internal_error` 不在 `errors.py` 中，属于 MCP 层兜底码。
- Job 层（`jobs.py`）的失败既可能是抛出的 `JobError`，也可能是写入
  `JobRecord.error` 的结构化字典；两者字段形状相同。

## 2. 已实现错误码：通用、网络与输入

| 错误码 | 含义 / 触发点 | `recoverable` | Agent 动作 |
|---|---|---|---|
| `source_error` | `SourceError` 默认码；数据源适配器失败且无更具体分类 | False | 读 message 与 suggestions；确认来源/版本；不要无脑重试，可换 `source` 或报告 |
| `http_error` | 上游 HTTP 4xx/5xx；`security.download` 的 5xx 重试耗尽后；geoBoundaries `metadata()` 直连的 429/4xx 也落这里 | True | 稍后重试/退避；核对边界 ID/版本；404 不重试 |
| `network_error` | 非超时的 `httpx.HTTPError` 传输失败；geoBoundaries `metadata()` 直连的超时也落这里 | True | 检查网络后重试 |
| `rate_limited` | HTTP 429 在 `max_retries` 次重试后仍失败（`RateLimitedError`，仅 `security.download` 路径） | True | 读取 `Retry-After`，指数退避；降低请求频率或改用缓存；不要并发猛打 |
| `timeout` | `httpx.TimeoutException` 在 `max_retries` 次重试后仍失败（`NetworkTimeoutError`，仅 `security.download` 路径） | True | 检查网络或提高 `timeout` 后重试；大任务改用异步 job |
| `insecure_url` | 下载 URL（含重定向后）的 scheme 不是 HTTPS | False | 拒绝该 URL；改用 HTTPS endpoint，不要降级 |
| `not_found` | 目标国家/ADM 记录、bbox 交集或 OSM polygon 不存在；也用于未知 job id | False | 先 `resolve_region`；核对 ISO3/ADM/bbox/admin_level；job 场景重新提交 |
| `missing_optional_dependency` | 未安装 `overture`（wkls）或 `osm`（osmnx）extra | True | 安装对应 extra，或改用 geoboundaries/naturalearth |
| `invalid_input` | 参数校验失败：ISO3、ADM、variant、scale、bbox、source、路径等 | False | 按 message/suggestions 修正；从 suggestions 选合法值 |
| `internal_error` | MCP 工具捕获到未映射的异常（`_internal_error_payload`） | False | 记录工具名/参数/错误信息；不要据此推断数据结论；修复后重试或报告 |
| `ambiguous_region` | 查询命中多个候选，拒绝静默选择；携带 `candidates` | False | 把候选呈给用户确认，再用候选 `id`/`path`/`osm_ref` 重新 fetch；不得自行选择 |

## 3. 已实现错误码：下载、压缩包与来源数据

### 3.1 下载与压缩包安全

| 错误码 | 含义 / 触发点 | `recoverable` | Agent 动作 |
|---|---|---|---|
| `unsafe_archive` | zip 路径穿越、绝对路径、盘符/UNC、重复条目、符号链接、加密条目、特殊文件、条目数/单条大小/解压总大小超限、异常压缩比 | False | 视为不可信输入；丢弃该压缩包，不重试同一字节；报告来源 |
| `download_too_large` | `Content-Length` 或流式累计字节超过 `max_bytes` | False | 改用 simplified 变体；CGAZ 用异步 job；提高上限需用户确认 |
| `checksum_mismatch` | 下载文件或导出输入与期望 SHA-256 不一致 | False | 丢弃文件并重新获取；核对上游快照或文件是否被修改 |
| `feature_count_mismatch` | 下载 GeoJSON 要素数与 metadata `admUnitCount` 不一致 | False | 拒绝交付；重新下载；检查上游是否截断 |

### 3.2 来源 metadata 与 payload（含 CGAZ）

| 错误码 | 含义 / 触发点 | `recoverable` | Agent 动作 |
|---|---|---|---|
| `catalog_schema_error` | geoBoundaries catalog 缺 `entries` 或结构不符合预期 | False | 刷新 catalog；换来源；报告上游变化 |
| `catalog_empty` | catalog 没有任何可解析条目 | False | 同上 |
| `metadata_invalid_json` | 边界 metadata 不是合法 JSON | False | 换 variant/source；报告上游 |
| `metadata_schema_error` | metadata 不是 JSON 对象，或 Natural Earth 缺 ISO 字段 | False | 同上 |
| `metadata_missing_download` | metadata 缺少下载 URL 字段 | False | 换 variant；检查上游记录 |
| `metadata_identity_mismatch` | metadata 返回的 ISO/ADM 与请求不一致 | False | 停止使用该响应；换来源或报告 |
| `payload_schema_error` | 下载内容不是 GeoJSON FeatureCollection，或缺 `features` 列表 | False | 丢弃内容；重新获取或换来源 |
| `archive_schema_error` | 压缩包内没有可识别数据文件（Natural Earth 需恰好 1 个 `.shp`；CGAZ 需 GeoJSON/GPKG/SHP） | False | 确认下载的是官方文件；换 scale/source |
| `archive_ambiguous` | CGAZ 压缩包包含多个数据文件，拒绝静默选择 | False | 不自动选择；人工确认或报告 |
| `archive_missing` | 注入的本地 CGAZ 压缩包路径不存在 | False | 修正路径或重新下载 |
| `payload_empty` | CGAZ 数据文件没有要素 | False | 重新下载；检查上游文件是否仍可用 |
| `payload_read_error` | CGAZ 数据文件无法读取（截断/格式不符） | False | 确认压缩包完整；换来源 |
| `write_failed` | CGAZ 边界写 GeoJSON 失败 | True | 检查磁盘空间/权限后重试 |
| `cancelled` | CGAZ 适配器在下载/处理中检测到协作式取消 | True | 未完成输出不构成数据集；用户仍需要时重新提交 fetch |

## 4. 已实现错误码：导出、manifest 与重放

| 错误码 | 含义 / 触发点 | `recoverable` | Agent 动作 |
|---|---|---|---|
| `invalid_output` | 输出路径是目录而不是文件 | False | 传文件路径 |
| `output_exists` | 目标文件已存在且 `overwrite=False` | False | 换输出路径，或显式 `overwrite=True` |
| `missing_manifest` | 导出时找不到 dataset `manifest.json` | False | 只导出 `fetch_boundary` 产出的 dataset 目录 |
| `manifest_invalid` | manifest 无法解析（export/compare/replay 共用） | False | 重新 fetch；不要手改 manifest |
| `dataset_missing` | 本地 dataset 路径/文件不存在（export/compare/replay 共用） | False | 修正路径或重新 fetch |
| `dataset_invalid` | 数据文件无法读取（export/compare） | False | 检查格式；重新 fetch |
| `dataset_empty` | 数据文件没有要素 | False | 换数据；不要导出空数据集 |
| `crs_missing` | 数据缺少 CRS（export/compare） | False | 重新获取或显式设置 CRS；缺 CRS 不能比较 |
| `verification_failed` | 导出回读的要素数与写出一致性检查失败 | False | 不信任输出；换输出路径重试并报告 |
| `output_verify_failed` | `simplify` 输出回读后要素数/CRS/有效性不一致 | False | 不信任输出；检查输出格式与磁盘空间后重试 |
| `output_path_conflict` | `simplify` 输出路径与输入文件相同 | False | 指定不同的输出路径 |
| `report_path_conflict` | `simplify` 报告路径与输入或输出文件相同 | False | 用 `--report` 指定独立的 JSON 报告路径 |
| `lockfile_missing` | 找不到 `lockfile.json`，无法离线重放 | False | 重新 fetch 生成 lockfile；不得宣称可复现 |
| `lockfile_invalid` | lockfile 无法解析 | False | 重新 fetch |
| `lockfile_incomplete` | manifest 引用的文件缺失，无法生成 lockfile | False | 重新 fetch |
| `manifest_missing` | replay 时找不到 manifest | False | 只重放 fetch 产物；重新 fetch |
| `export_error` | `ExportError` 默认码；当前 raise 点均给出更具体 code | False | 读 message；检查输出路径、输入数据与回读结果 |
| `replay_error` | `ReplayError` 默认码；当前 raise 点均给出更具体 code | False | 读 message；重新 fetch |

注意两对近名码不要混用：

- `missing_manifest` 是 export 找不到 manifest；`manifest_missing` 是 replay 找不到 manifest。
- `not_found` 指上游区域/记录不存在；`dataset_missing` 指本地 dataset 路径不存在。

## 5. 已实现错误码：对比与覆盖

| 错误码 | 含义 / 触发点 | `recoverable` | Agent 动作 |
|---|---|---|---|
| `comparison_error` | `ComparisonError` 默认码 | False | 读 message；检查输入、目标 CRS 与阈值 |
| `invalid_crs` | `target_crs` 无法解析 | False | 传合法 EPSG 代码或 WKT |
| `invalid_threshold` | 阈值不在 `[0, 1]` 内 | False | 修正参数后重试 |
| `coverage_error` | `CoverageError` 默认码 | False | 读 message |
| `expected_missing` | 未提供或提供了空的期望单元集 | False | 传 `reference_path`、`expected_units` 或 `expected_count` 且非空 |
| `expected_ambiguous` | 同时提供了多个期望来源 | False | 只保留一个期望来源 |
| `invalid_expected_count` | `expected_count` 为负数 | False | 传非负整数 |

## 6. 已实现错误码：Job 层

`jobs.py` 中的 `JobStatus` 为 `queued / running / succeeded / failed / cancelled`。
未知 `job_id` 目前由 `JobStore.get` 抛出 `NotFoundError`，错误码是 `not_found`，
**不是** `job_not_found`（见 §7）。被取消的 job 以 `status="cancelled"` 表示，
`error` 为 `None`；目前没有 `job_cancelled` 错误码。

| 错误码 | 含义 / 触发点 | `recoverable` | Agent 动作 |
|---|---|---|---|
| `job_error` | `JobError` 默认码 | False | 读 message；检查 job 参数与存储状态 |
| `invalid_job_state` | 对终态 job 更新，或非法状态转移 | False | 查询 job 读取持久结果；不要重复变更 |
| `job_exists` | `job_id` 已存在 | False | 换 job id，或查询已有 job |
| `store_closed` | `JobStore` 已关闭 | False | 重新打开 store |
| `runner_closed` | `JobRunner` 已关闭 | False | 新建 runner 后重新提交 |
| `invalid_limit` | `list(limit=...)` 小于 1 | True | 传正整数或不传 limit |
| `invalid_progress` | 进度不在 `[0.0, 1.0]`；job 会落盘为 failed | True | 传 `[0,1]` 内的比例；这是作业 bug，修复后重跑 |
| `invalid_workers` | `max_workers < 1` | True | 传正整数 |
| `invalid_parameters` / `invalid_result` / `invalid_error` | 参数、结果或错误不是 JSON 可序列化数据（`_dump_json` 动态生成 `invalid_<what>`） | True | 只传 dict/list/str/int/float/bool/None |
| `job_failed` | 写入 job `error` 的兜底码：作业内抛出未映射异常 | False | 读 `exception_type` 与 message；修复后重新提交 |
| `interrupted` | 写入 job `error`：`recover_interrupted()` 把上次进程遗留的 running job 标为 failed | True | 重新提交；任何部分输出都视为不完整，不得当成功 |

`interrupted` 不是 `GeoBoundaryError` 子类，只出现在 job 的 `error` 字典中；
agent 应通过 `get_job_status` 之类的查询接口读取，而不是等待它被抛出。

## 7. M4 新增错误码状态

六个 M4 契约码的当前状态：

| M4 错误码 | 状态 | 实现位置 |
|---|---|---|
| `rate_limited` | 已实现 | `errors.py::RateLimitedError`；`security.download` 在 429 重试耗尽后抛出 |
| `timeout` | 已实现 | `errors.py::NetworkTimeoutError`；`security.download` 在超时重试耗尽后抛出 |
| `interrupted` | 已实现 | `jobs.py::_interrupted_error`；`JobStore.recover_interrupted()` 写入 job error |
| `internal_error` | 已实现（MCP 层） | `mcp_server.py::_internal_error_payload`；未映射异常兜底 |
| `job_not_found` | 未实现 | 当前未知 job 返回 `not_found` |
| `job_cancelled` | 未实现 | 当前只有 `status="cancelled"`；CGAZ 适配器另有 `cancelled` 码 |

以下两个错误码仍未实现，实现后必须补 MCP 错误信封测试并更新本节：

| 错误码 | 预期含义 | 预期 `recoverable` | 预期 Agent 动作 | 当前替代行为 |
|---|---|---|---|---|
| `job_not_found` | `job_id` 未知、过期或已清理 | False | 重新提交 fetch 获取新 `job_id`；不要编造状态 | `JobStore.get` 抛 `NotFoundError`，码为 `not_found`；`test_mcp_jobs.py::test_unknown_job_returns_not_found` 固化了当前行为 |
| `job_cancelled` | job 被显式取消 | False | 如实报告“已取消/未完成”；用户仍需要时重新提交 | job 记录 `status="cancelled"`，`error=None`；CGAZ 适配器另有 `cancelled` 码 |

## 8. 命名与使用约定

- 错误码是公开契约，使用 snake_case；已发布的码不重命名，新码追加。
- 一个码只表达一种失败语义；跨模块共用时 message 必须说明模块上下文
  （例如 `manifest_invalid` 同时用于 export/compare/replay）。
- `recoverable=True` 只用于“原样重试可能成功”的瞬态错误；参数错误、安全检查失败、
  许可阻断不得标为可恢复。
- 许可未知或 `license_blocked` 时，只有用户明确确认后才能继续导出；agent 不得自行确认。
- `not_run` / `skipped` 的质量检查不是错误码，也不得被折算为 PASS。

## 9. 当前实现缺口

- `job_not_found`、`job_cancelled` 尚未实现；未知 job 仍返回 `not_found`，
  job 取消仍只有 `status="cancelled"`。CGAZ 适配器在协作式取消时会抛
  `SourceError(code="cancelled")`，但这不是 `job_cancelled`。
- `internal_error` 只在 MCP 层（`_internal_error_payload`）实现，`errors.py` 没有
  对应异常类；库调用方拿不到同名异常。
- geoBoundaries `metadata()` 仍直接使用 `httpx.Client.get`：429 落为 `http_error`，
  超时落为 `network_error`。`rate_limited` / `timeout` 目前只在
  `security.download`（缓存下载、CGAZ 下载等）路径生效。
- CGAZ `fetch()` 的 `progress` / `is_cancelled` 回调尚无直接单元测试；
  `test_mcp_jobs.py` 用 fake adapter 验证取消，未覆盖真实 `CgazSource` 回调。
- `scripts/check_skills.py` 的 M4 allowlist 仍包含已注册的
  `get_job_status` / `cancel_job`；现在冗余，稳定后应删除。
- `JobStore.update` 不强制进度单调递增；如果验收要求“进度单调”，需要额外实现与测试。
- 没有显式契约测试断言 MCP 响应中不存在 geometry/coordinates 或响应体积上界。
