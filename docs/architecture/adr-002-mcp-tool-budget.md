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
| M0 | `validate_boundary` | 质量报告；`fail` 与 `not_run` 都带证据，不折算成 `pass` |
| M1 | `export_boundary` | 导出前做许可检查；默认 GeoPackage |
| M4 | `get_job_status` | 仅在 CGAZ/大文件返回 `job_id` 时增加，不预先暴露 |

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
