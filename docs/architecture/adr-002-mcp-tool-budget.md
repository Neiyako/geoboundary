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
