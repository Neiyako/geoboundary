# 故障排查

先定位错误属于哪一层：

1. **MCP 工具错误**：顶层 `status="error"`，看 `error.code`、`message`、`recoverable`、`suggestions`。
2. **作业错误**：`get_job_status` 顶层仍是 `status="ok"`，看 `job.status` 与 `job.error`。
3. **质量/许可结论**：工具调用成功（`status="ok"`）不代表数据合格；看 `report.verdict` 与 `license_summary.blocked`。
4. **重放结论**：`report.replay.status` 与 `report.replay.differences`。

CLI 用户还可以看退出码：`0` 成功、`1` 结构化错误、`2` 用法错误、`3` `plan` 歧义（[cli.md](cli.md) §9）。

完整错误码表见 [architecture/error-codes.md](architecture/error-codes.md)。

## 1. 区域解析

### 1.1 未知数据源 / 来源不可用

**症状**：`fetch_boundary` 返回 `status="error"`，`code="invalid_input"`，message 含“未知数据源”。

**原因**：`source` 不在 `src/geoboundary/data/sources.json`，或 registry 中 `status != "active"`。

**处理**：

- 读取 `geoboundary://sources`，使用 `id` 字段之一：`geoboundaries`、`naturalearth`、`wkls`、`osm`、`cgaz`。
- `wkls` 的别名 `overture` / `overture-wkls` 会被归一化；其他别名不支持。
- 来源存在但未安装可选依赖时，错误码是 `missing_optional_dependency`，不是 `invalid_input`。

### 1.2 区域歧义

**症状 A**：`resolve_region` 顶层 `status="ambiguous"`，`candidates` 有多个。

这不是错误。把候选（`name / source / level / parent / id / path / fetchable / definition_note`）列给用户确认；不得按顺序或名称相似度自行选择。

**症状 B**：`fetch_boundary(source="osm")` 返回 `status="error"`，`code="ambiguous_region"`，`error.candidates` 非空。

说明 OSM 查询命中多个多边形且没有传 `osm_ref`。用 `resolve_region(include_osm=true)` 或错误里的候选确认 `osm_ref`，再重新 fetch。

**症状 C**：`resolve_region` 顶层 `status="not_found"`。

这是解析结果，不是错误信封。检查 `sources_queried` 与 `warnings`；改用 ISO3、英文名或更具体的名称。若 `country_hint` 无法解析为国家，也会返回 `not_found`。

### 1.3 自然区域没有几何

**症状**：`resolve_region` 命中 `source="natural-regions"`，`status="ambiguous"`，候选 `fetchable=false`、`bbox=null`。

系统只返回策展定义与来源，不生成多边形。若用户需要几何，必须另选一个明确数据集（行政边界或科研数据集），并记录定义差异；不要用 LLM 生成边界。

## 2. 获取参数

| 症状 / 错误码 | 原因 | 处理 |
|---|---|---|
| `invalid_input`：geoBoundaries 不支持 bbox | `fetch_boundary(source="geoboundaries", bbox=...)` | 改用 `source="naturalearth"`，或去掉 bbox |
| `invalid_input`：Natural Earth 不使用 variant | 传了 `variant != "simplified"` | 改用 `scale="10m"|"50m"|"110m"`，保留默认 variant |
| `invalid_input`：Natural Earth 仅提供 ADM0/ADM1 | `level` 为 ADM2–ADM5 | 改用 geoBoundaries 获取更细层级 |
| `invalid_input`：不支持的 scale | 非 `10m/50m/110m` | 使用 `SCALES` 中的值 |
| `invalid_input`：CGAZ 不能按国家裁剪 | `source="cgaz"` 且 `region_ref` 不是 global | 用 `region_ref="global"` + `level="ADM0|ADM1|ADM2"`；单国改用 geoBoundaries |
| `invalid_input`：CGAZ 不支持 bbox | `source="cgaz"` 且传 `bbox` | 去掉 bbox；CGAZ 是全球复合数据 |
| `invalid_input`：ISO3 格式 | `region_ref` 不是 3 个字母 | 用 `SEN:ADM1` 或 `SEN`；先 `resolve_region` |
| `invalid_input`：ADM 级别格式 | `level` 不是 `ADM0`–`ADM5` | 用 `ADM0`–`ADM5` |
| `invalid_input`：wkls 区域引用需要 Overture id | `region_ref` 不含 UUID | 用候选 `path`（如 `wkls.by_id('<uuid>')`） |
| `invalid_input`：OSM 引用格式 | `osm_ref` 不是 `R/W/N` + 数字 | 用候选 `id`，如 `R12982139` |
| `not_found` | 上游没有该 ISO/ADM/scale/bbox 交集，或 OSM 无匹配 polygon | 核对层级与覆盖；Natural Earth ADM1 50m/110m 仅部分国家；先 resolve |

## 3. 许可阻断

**症状**：`export_boundary` 返回 `status="error"`，`code="license_blocked"`，`error.message` 是 `block_reasons` 的拼接。

常见原因：

- 没有许可证据；
- 许可名为空、`NA`、`unknown` 或不在标准映射中；
- `redistribution_allowed=false`；
- CGAZ 复合许可：所有权限标志为 `None`，默认阻断。

处理：

1. 读取 `license_summary.block_reasons` / `unknown` 原文，给用户看。
2. **不要由 agent 自行确认许可。** 只有用户明确阅读并接受许可原文后，才可传 `confirm_unknown_license=true`；交付必须披露未知项与复核人（导出结果会保留 warning）。
3. 能换来源就换来源：Natural Earth 为 Public Domain；geoBoundaries 逐条读取许可；OSM/wkls 为 ODbL（share-alike）。
4. `share_alike=true` 时提示：派生数据库需以相同许可发布，并说明修改。
5. 混合许可输出必须保留全部 attribution，不得静默合并。

## 4. 离线重放

### 4.1 缺 lockfile

**症状**：`validate_boundary(replay=true)` 成功返回，但 `report.replay.status="insufficient_evidence"`，`checks` 含 `lockfile.present` 为 `not_run`。

**原因**：dataset 目录没有 `lockfile.json`，或不是 `fetch_boundary` 产物。

**处理**：重新 `fetch_boundary` 生成 dataset；不要把无 lockfile 的数据称为“可复现”。直接调用 `load_lockfile()` 时则抛 `ReplayError(code="lockfile_missing")`。

### 4.2 重放失败（篡改/错配）

**症状**：`report.replay.status="failed"`，`differences` 非空。

按 `check_id` 定位：

| `check_id` | 含义 | 处理 |
|---|---|---|
| `manifest.sha256` | manifest 被改动 | 不要手改 manifest；重新 fetch |
| `file.sha256:{path}` / `file.size:{path}` | 数据文件被改动 | 丢弃并重新 fetch；不要复用被修改的文件 |
| `manifest.file:{name}` | manifest checksums 与实际文件不一致 | 同上 |
| `lockfile.coverage` | lockfile 未覆盖 manifest 引用的文件 | lockfile 不完整；重新 fetch 生成 |
| `dataset.fingerprint` | 内容指纹不一致 | 数据/来源/参数/工具版本发生变化；重新 fetch |
| `sources.identity` | 来源 id、URL、哈希、许可、release、snapshot 或参数不一致 | 重新 fetch；不要伪造来源字段 |
| `file.path:{path}` / `lockfile.manifest_path` | 路径逃逸 dataset 目录 | 拒绝该路径；检查 lockfile 是否被篡改 |
| `lockfile.parse` | lockfile 不是合法 JSON | 重新 fetch |

注意：`replay_dataset()` 缺 lockfile 时返回 `insufficient_evidence` 报告，不抛错；`load_lockfile()` 缺文件才抛 `lockfile_missing`。`write_lockfile()` 发现传入 manifest 与磁盘不一致时抛 `manifest_mismatch`。

### 4.3 同目录 lockfile 未被自动使用

**症状**：`validate_boundary(dataset_path=...)` 没有自动重放。

**原因**：自动重放仅当 `lockfile.json` 存在且覆盖被验收文件（`dataset_path` 是目录，或 lockfile 的 `files[].path` 包含该文件名）。同目录其他 dataset 的 lockfile 不会被误用。

**处理**：传 `replay=true` 强制，或把 `dataset_path` 指向该 lockfile 所属 dataset。

## 5. 作业

### 5.1 `accepted` 不是完成

**症状**：`fetch_boundary(source="cgaz")` 或 `background=true` 返回 `status="accepted"`、`job_id`。

**处理**：用 `get_job_status(job_id="...")` 轮询，直到 `job.status` 为 `succeeded` / `failed` / `cancelled`。在终态之前不得报告“获取成功”；只有 job 的 `result.dataset_path` 才是交付路径。

### 5.2 作业取消

**症状**：`cancel_job` 返回 `job.status="cancelled"`。

说明：取消是协作式的；`cancel_job` 立即持久化 `cancelled`，worker 不会把终态改成成功。被取消的 job `error=null`；没有 `job_cancelled` 错误码。CGAZ adapter 在检测到取消时可能抛 `SourceError(code="cancelled")`，但 job 最终仍以 `status="cancelled"` 表示。

**处理**：如实报告“已取消/未完成”；如果用户仍需要，重新提交 `fetch_boundary`。任何部分输出都不构成完整数据集。

### 5.3 作业中断

**症状**：进程重启后，`get_job_status` 的 `job.status="failed"`，`job.error.code="interrupted"`，message 说明上次进程在作业完成前停止。

**原因**：`JobStore.recover_interrupted()` 把遗留 `running` 作业标为 `failed`；不自动续跑。

**处理**：重新提交相同参数的 fetch；把中断前的任何输出视为不完整。不能把 `interrupted` 当成功。

### 5.4 未知 job / 非法状态

| 错误码 | 场景 | 处理 |
|---|---|---|
| `not_found` | `get_job_status` / `cancel_job` 的 `job_id` 不存在 | 重新提交 fetch 获取新 `job_id`；不要编造状态。注意：没有 `job_not_found` 码，当前就是 `not_found` |
| `invalid_job_state` | 对终态 job 更新，或非法状态转移 | 查询 job 读取持久结果；不要重复变更 |
| `job_exists` | 指定 `job_id` 已存在 | 换 id，或查询已有 job |
| `invalid_progress` | 进度不在 `[0,1]` | 作业 bug；修复后重跑 |
| `invalid_parameters` / `invalid_result` / `invalid_error` | 参数/结果/错误不是 JSON 可序列化 | 只用 dict/list/str/int/float/bool/None |
| `store_closed` / `runner_closed` | store/runner 已关闭 | 重新打开 store 或新建 runner |
| `job_failed` | 作业内未映射异常 | 看 `exception_type` 与 message，修复后重新提交 |

## 6. 可选依赖

| 症状 | 错误码 | 处理 |
|---|---|---|
| 显式 `fetch_boundary(source="wkls")` / `resolve_region` 需要 Overture | `missing_optional_dependency`（`recoverable=true`） | `uv sync --dev --extra overture`；或改用 geoBoundaries / Natural Earth |
| 显式 `fetch_boundary(source="osm")` / `resolve_region(include_osm=true)` | `missing_optional_dependency`（`recoverable=true`） | `uv sync --dev --extra osm`；或改用其他来源 |
| 质量后端不是 GeoQC | 不报错，`report.backend="builtin"` | 需要 GeoQC 时 `uv sync --dev --extra quality` |
| GeoQC 执行失败 | `report.backend="builtin+fallback"`，另有 `geoqc.run` 为 `not_run` | 检查 profile 与 GeoQC 安装；整体 verdict 会是 `insufficient_evidence`，不能说成通过 |

安装命令来自 `pyproject.toml` 的 extras 名与 README；adapter 的 suggestions 也是这两个 `uv sync --extra ...` 命令。

## 7. 数据完整性与 I/O

| 错误码 | 场景 | 处理 |
|---|---|---|
| `checksum_mismatch` | 下载文件与期望 SHA-256 不一致；导出输入与 manifest checksums 不一致 | 丢弃并重新获取；检查文件是否被修改；不要绕过校验 |
| `feature_count_mismatch` | geoBoundaries `feature_count != admUnitCount` | 拒绝交付；重新下载；检查上游是否截断 |
| `download_too_large` | `Content-Length` 或流式累计超过 `max_bytes` | 改用 `simplified`；CGAZ 用异步 job；提高上限需用户确认 |
| `unsafe_archive` | zip 路径穿越、绝对路径、符号链接、加密条目、超限、压缩炸弹等 | 视为不可信输入；丢弃，不重试同一字节；报告来源 |
| `unsafe_dataset_path` / `lockfile_incomplete` | manifest 引用路径逃逸或文件缺失 | 重新 fetch；不要手改 manifest |
| `missing_manifest` | 导出时找不到 dataset `manifest.json` | 只导出 `fetch_boundary` 产出的 dataset |
| `manifest_missing` | replay 或 CLI `inspect` 找不到 manifest | 只对 `fetch_boundary` 产物做重放/检查 |
| `manifest_invalid` / `dataset_invalid` / `dataset_empty` | manifest 或数据无法解析/为空 | 重新 fetch；不要导出空数据集 |
| `dataset_missing` | 本地 dataset 路径不存在 | 修正路径或重新 fetch |
| `output_exists` | 输出文件已存在且 `overwrite=false` | 换路径，或显式 `overwrite=true` |
| `invalid_output` | 输出路径是目录 | 传文件路径 |
| `verification_failed` | 导出回读的要素数或 CRS 不一致 | 不信任输出；换路径重试并报告 |
| `crs_missing` | 输入缺少 CRS | 重新获取或显式设置 CRS；缺 CRS 不能导出/对比 |
| `invalid_crs` | `target_crs` 无法解析 | 传合法 EPSG 或 WKT |
| `invalid_threshold` | `min_iou` / `containment_threshold` 不在 `[0,1]` | 修正阈值 |

## 8. 对比与覆盖

| 错误码 | 场景 | 处理 |
|---|---|---|
| `expected_missing` | 未提供或提供了空的期望单元集 | 传 `reference_path`、`expected_units` 或 `expected_count`，且非空 |
| `expected_ambiguous` | 同时提供多个期望来源 | 只保留一个：`reference_path` / `expected_units` / `expected_count` |
| `invalid_expected_count` | `expected_count` 为负数 | 传非负整数 |
| `coverage_error` / `comparison_error` | 覆盖/对比默认错误码 | 读 message；检查输入、CRS、阈值 |
| `dataset_missing` / `dataset_invalid` / `manifest_invalid` | 参考/实际 dataset 不存在、无法读取或 manifest 无法解析 | 修正路径或重新 fetch |

只给 `expected_count` 且数量一致时，整体 `insufficient_evidence`（`coverage.identity=not_run`），因为无法定位具体缺失/多余单元；不要把它说成覆盖通过。

## 9. 网络与上游

| 错误码 | 场景 | 处理 |
|---|---|---|
| `rate_limited` | `security.download` 在 429 重试耗尽后 | 读 `Retry-After`，指数退避；降低频率或改用缓存 |
| `timeout` | `security.download` 超时重试耗尽 | 检查网络或提高 `timeout`；大任务用异步 job |
| `http_error` | 上游 4xx/5xx；geoBoundaries metadata 直连 429 也落这里 | 稍后重试；核对 ID/版本；404 不重试 |
| `network_error` | 非超时的 `httpx.HTTPError` | 检查网络后重试 |
| `insecure_url` | 下载 URL（含重定向后）不是 HTTPS | 拒绝；改用 HTTPS endpoint |
| `source_error` | 适配器默认错误码 | 读 message/suggestions；确认来源与版本；可换 source |
| `internal_error` | MCP 层未映射异常 | 记录工具名、参数、错误文本；不要据此推断数据结论；修复后重试 |

CGAZ 大文件下载失败时，优先重提 job 而不是并发猛打；作业失败会持久化 `job.error`。

## 10. CLI 专属

| 症状 / 错误码 | 含义 | 处理 |
|---|---|---|
| 退出码 `2` | Typer 用法错误：缺必填参数、非法 enum（如 `--format kml`） | 看 stderr/help；`geoboundary <cmd> --help` |
| 退出码 `3` | `geoboundary plan` 命中 `ambiguous` | 把已列出的候选交给用户确认；再 `geoboundary fetch` |
| `not_found`（plan） | 解析没有候选 | 改 ISO3/英文名/更具体名称；去掉 `--level` 重试 |
| `manifest_missing`（inspect） | 目录没有 `manifest.json` | 只检查 `geoboundary fetch` 生成的 dataset，或传正确路径 |
| `confirmation_required`（cache） | `cache --clear` 未同时传 `--yes` | 用户确认后执行 `geoboundary cache --clear --yes` |
| `unsafe_cache_path` | 清理路径越出 `GEOBOUNDARY_HOME/cache` | 不要手改 `GEOBOUNDARY_HOME` 指向；只清理允许目录 |
| CLI OSM `ambiguous_region` | CLI fetch 没有 `--osm-ref` / `--admin-level`，按 place 命中多候选 | 用 MCP `fetch_boundary(osm_ref=...)` 或 SDK `fetch(..., osm_ref=...)` |
| CLI job 无输出 | `fetch --background` / CGAZ 由 `_run-job` 子进程执行，CLI 已退出 | 用 `geoboundary job <job_id> --wait <秒>` 查询，`--cancel` 取消；也可用 MCP `get_job_status`（同一 `GEOBOUNDARY_HOME`） |
| CLI 无 `--target-crs` / `--min-iou` / `--layer` | 这些选项未暴露 | 用 MCP 或 Python API；CLI 只覆盖常用参数 |

CLI 的 `--json` 错误信封与 MCP 相同；非 JSON 模式把 `[code] message` 与 suggestions 写到 stderr。详见 [cli.md](cli.md)。

## 11. 快速恢复清单

1. 读 `error.code` 与 `suggestions`；不要只读 message。
2. 区域问题先 `resolve_region`；歧义必须让用户确认。
3. 参数组合问题按 §2 修正；不要绕过来源限制。
4. 许可问题按 §3 处理；agent 不得自行确认。
5. 作业问题先轮询到终态；`accepted`、`running` 都不是成功。
6. 完整性问题先重新 fetch；不要手改 manifest/lockfile 或跳过哈希。
7. 重放失败按 `check_id` 定位；缺 lockfile 只能说 `insufficient_evidence`。
8. 质量结论只看 `report.verdict`；`not_run` / `skipped` 不是通过。

## 12. 本地环境（macOS / Windows）

| 症状 | 原因 | 处理 |
|---|---|---|
| `uv run pytest` 或脚本报 `ModuleNotFoundError: No module named 'geoboundary'`，但 `.venv` 已存在 | macOS 上 editable 安装的 `.pth` 带 `UF_HIDDEN`，Python 3.13 的 `site.addpackage` 会跳过隐藏文件 | `ls -lO .venv/lib/python3.13/site-packages/*.pth` 查看 `hidden`；执行 `chflags nohidden .venv/lib/python3.13/site-packages/_editable_impl_geoboundary.pth`，或删除 `.venv` 后重新 `uv sync` |
| 仓库移动目录后控制台脚本报旧路径 | `.venv` 内 console script 的 shebang 仍指向旧绝对路径 | 删除并重建 `.venv`：`rm -rf .venv && uv sync --locked --dev --extra quality`；或用 `uv run python -m pytest` |
| Windows 下 `uv run pytest` 通过但后台 job 立即退出 | 旧版本用 `start_new_session`（POSIX only） | 0.6.0+ 使用 `DETACHED_PROCESS`；升级后重试 |
| 中文字体显示方框 | 系统没有候选中文字体 | Windows 安装微软雅黑；Linux 安装 `fonts-noto-cjk`；macOS 使用苹方；或用 `GEOBOUNDARY_MAP_FONT` 指定 |

干净 CI 环境不会出现 `.pth` 隐藏标志问题；这是本地 venv 的诊断项，不要把它写进发布门禁。
