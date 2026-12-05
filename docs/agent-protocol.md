# Agent 运行时协议

本协议定义 agent 调用 GeoBoundary MCP 的顺序、证据状态、许可门禁与交接格式。工具契约以
`docs/mcp.md` 与 `schemas/` 为准；本文只规定“怎么用、什么时候停、如何交接”。

## 1. 角色

| 角色 | 职责 |
|---|---|
| 用户 | 给出区域、用途、精度与发布要求；确认歧义候选与许可例外 |
| Agent | 编排工具、解释证据、阻断不合规导出、报告未完成项 |
| GeoBoundary MCP | 解析、获取、校验、导出；返回 manifest/lockfile/license/quality |

## 2. 状态机

```text
REQUEST
  -> RESOLVE        resolve_region
  -> CONFIRM        歧义时等待用户选择；唯一候选可继续
  -> FETCH          fetch_boundary（CGAZ/background 返回 job_id）
  -> JOB_POLL       get_job_status，直到 succeeded/failed/cancelled
  -> VALIDATE       validate_boundary（可选 reference_path/replay）
  -> EXPORT         export_boundary（许可门禁通过）
  -> REPORT         输出结论、证据路径、 warnings、next_actions
```

任何一步失败都进入 `REPORT`，不得跳步或把失败写成完成。

## 3. 工具契约

| 工具 | 关键输入 | 成功输出 | 失败/边界 |
|---|---|---|---|
| `resolve_region` | `query`、可选 `country`/`level` | 候选列表、来源、置信信息 | 多候选必须让用户确认 |
| `fetch_boundary` | `region_ref`、`source`、`scale`/`level`、`bbox` | `dataset_path`、`manifest_path`、`job_id` | `accepted` 不是完成 |
| `get_job_status` | `job_id` | 状态、进度、结果或结构化错误 | 终态不可降级 |
| `cancel_job` | `job_id` | 取消结果 | 已终态作业不接受取消 |
| `validate_boundary` | `dataset_path`、可选 `reference_path`、`replay` | 质量报告、覆盖/对比/重放证据 | `skipped` → `insufficient_evidence` |
| `export_boundary` | `dataset_path`、`output_path` | 导出文件 + `*.license.json` | 未知许可/CGAZ 默认阻断 |

## 4. 证据状态

| 状态 | 含义 | 允许的说法 |
|---|---|---|
| `PASS` | 检查实际运行且通过 | “已验证通过”，附证据路径 |
| `CONDITIONAL_PASS` | 通过但有明确限制 | “在 X 限制下通过” |
| `FAIL` | 检查实际运行且失败 | “未通过”，附失败项 |
| `INSUFFICIENT_EVIDENCE` | 证据不足（如仅数量、GeoQC skipped） | “证据不足”，不得说通过 |
| `NOT_RUN` | 未运行（如 live 网络测试未开启） | “未运行”，不得说通过 |

## 5. 精度协议

- 读取 manifest 的 `processing.precision`：
  `vertices / segments / mean_segment_km / max_segment_km / max_feature_mean_segment_km`；
- 阈值 `5.0 km`；超过时报告 WARN，并说明最粗要素；
- 中国国界：不得用 Natural Earth；优先官方 SHP / 天地图，其次 DataV；公开图件需审图号；
- 跨源对比先重投影到 `EPSG:6933`，逐单元报告 IoU、对称差面积、Hausdorff 与质心距离。

## 6. 许可协议

- 每个结果必须带 `license` 证据；混合来源做义务并集（署名、share-alike、修改说明）；
- 未知、`NA`、非标准许可不默认允许；`export_boundary` 阻断，除非用户显式确认并记录；
- CGAZ 复合文件没有 per-composite 许可，导出默认阻断；
- 天地图需人工复核服务条款；ODbL 数据（OSM/wkls）保留署名与 share-alike；
- token 不进入 manifest、日志或回复。

## 7. 作业协议

1. `fetch_boundary` 返回 `status=accepted` + `job_id`；
2. 用 `get_job_status` 轮询，向用户展示 `progress` 与 `message`；
3. 终态：
   - `succeeded`：读取 `result.dataset_path`，继续 validate；
   - `failed`：报告结构化 `error.code` 与 `recoverable`；
   - `cancelled`：停止，不重试；
4. 进程重启后的 `running` 作业会被标记为 `failed + interrupted`，不得当作成功；
5. 用户要求取消时调用 `cancel_job`，不要直接杀进程。

## 8. 错误处理

错误码见 [architecture/error-codes.md](architecture/error-codes.md)。协议要求：

- 保留原始 `code`、`message`、`recoverable`、`suggestions`；
- 网络错误可重试一次，仍失败则报告，不无限重试；
- 区域歧义、许可例外、审图号缺失必须停下来问用户；
- 不把 `missing_optional_dependency` 静默降级成其他数据源。

## 9. 制图发布协议

```text
resolve -> fetch -> validate -> render -> review_number -> publish
```

- 中国国界图件：使用官方/天地图/DataV，图面注明来源；公开前送审并标注审图号；
- 没有审图号时，明确写“未送审”，不得声称官方标准画法图；
- 图中不得出现“不代表主权立场”之类弱化表述；边界线型层级：国界 > 省界 > 区域范围；
- 输出 `map_metadata.json` 记录来源、投影、配色与关闭图层。

## 10. 交接格式

多 agent 或人工接力时，交接包至少包含：

```json
{
  "task": "区域/用途/精度要求",
  "region": {"query": "...", "resolved": "...", "source": "..."},
  "dataset_path": "...",
  "manifest_path": "...",
  "lockfile_path": "...",
  "license_path": "...",
  "quality_verdict": "PASS | CONDITIONAL_PASS | FAIL | INSUFFICIENT_EVIDENCE | NOT_RUN",
  "precision": {"mean_segment_km": 0.0, "threshold_km": 5.0},
  "warnings": [],
  "open_questions": [],
  "next_actions": []
}
```

## 11. 不变量

- 不编造几何、来源、许可或校验结果；
- 不跳过用户对歧义候选与许可例外的确认；
- 不把 `NOT_RUN` / `INSUFFICIENT_EVIDENCE` 写成 `PASS`；
- 不在回复中泄露 token、密钥或私有路径；
- 不在未送审的情况下把中国国界图件标为“官方”或“合规”。
