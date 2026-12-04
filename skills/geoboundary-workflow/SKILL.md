---
name: geoboundary-workflow
description: 当用户需要行政边界数据（国家/省/市）、边界来源与许可证据、或边界质量验收时使用；按 resolve → confirm → fetch → validate → export 顺序调用 GeoBoundary MCP 工具，歧义必须让用户确认，许可未知不得默认允许。
---

# GeoBoundary 工作流

## 适用

- 用户要某个国家/省/市的行政边界数据，且关心来源、版本、许可或质量。
- 用户要验收一个已有边界文件（GeoJSON/GPKG/GeoParquet）。
- 用户要比较不同来源的边界差异（M3 起支持逐单元对比）。

## 不适用

- 自然区域（高原/山脉/流域）没有权威边界时，不得用 LLM 生成多边形；只能返回候选定义与来源，要求用户确认。
- 绘图：只交付可靠数据与 handoff 示例，不把 Cartopy/PyGMT 加入运行时。
- 数据 catalog、GIS 引擎、QA 规则引擎的重建。

## 工具

| 工具 | 用途 |
|---|---|
| `resolve_region` | 国家/省/市/自然区域 → `resolved / ambiguous / not_found`；候选含 source/level/path/id/bbox/definition_note |
| `fetch_boundary` | 按 `source`（geoBoundaries / Natural Earth / wkls / OSM / CGAZ）获取，校验哈希，返回 dataset 路径与许可证据；CGAZ 或 `background=true` 返回 `job_id` |
| `get_job_status` | 查询后台作业的状态、进度、结果或结构化错误 |
| `cancel_job` | 取消后台作业；已结束的作业保持终态 |
| `validate_boundary` | 读取本地文件，返回带证据的质量报告 |
| `export_boundary` | 许可门禁通过后导出 GPKG/GeoParquet/GeoJSON，写 license summary sidecar |
| `geoboundary://sources` resource | 数据源注册表与许可/归属摘要 |
| `geoboundary://natural-regions` resource | 自然区域策展定义与来源（无多边形） |

## 工作流

1. **理解需求**：确认国家/层级（ADM0–ADM5）、用途（科研/商用/再分发）、输出格式与 CRS。
2. **解析区域**：调用 `resolve_region`。若状态是 `ambiguous`，把候选（名称、来源、层级、parent、id/path）列给用户并等待确认；不得自行选一个。自然区域候选 `fetchable=false`，只能给策展定义与来源，不得生成多边形（细则见 `region-resolution` Skill）。
3. **检查可用性**：确认候选的 `fetchable` 与 `definition_note` 中是否有所需层级；没有就说明缺失，不要伪造。
4. **选源**：读取 `geoboundary://sources`。ADM2–ADM5 用 geoBoundaries；ADM0/ADM1 可在 geoBoundaries 与 Natural Earth 间按覆盖、许可、时效选择（细则见 `source-selection` Skill）。读取逐条许可；若 `commercial_use` / `redistribution_allowed` 为 `null`，明确说“许可未验证”，不要推断允许。
5. **获取**：调用 `fetch_boundary`，用 `source` 选择来源；Natural Earth 可传 `scale=10m/50m/110m` 与 `bbox`；wkls 用候选 `path`（UUID），OSM 用 `place` + 候选 `id`（`osm_ref`）与可选 `admin_level`。CGAZ（ADM0–ADM2 全球复合）用 `region_ref="global"` + `level`，会返回 `job_id`；用 `get_job_status` 轮询到 `succeeded/failed/cancelled`，必要时 `cancel_job`，作业结果里的 `dataset_path` 才是交付路径。普通源也可传 `background=true` 转后台。记录返回的 `dataset_path`、`manifest_path`、`feature_count`、`sha256`、`snapshot_id` 与 warnings。OSM/wkls/CGAZ 含 ODbL 或复合许可，需提示 share-alike 与许可未知。
6. **验收**：调用 `validate_boundary`。报告 `verdict` 与每项 `fail`/`warn` 的证据；`not_run` 不得说成通过。几何有效 ≠ 地理正确（细则见 `boundary-quality` Skill）。
7. **导出**：只有用户需要文件时调用 `export_boundary`。默认 GPKG；许可未知会被阻断，除非用户明确确认；混合许可时报告义务并集与 share-alike。
8. **交付**：给出 dataset 路径、要素数、bbox、来源、许可与归属文本；如用户要发布，提醒保留 attribution、许可链接与 `*.license.json`。

## 硬规则

- 不虚构下载成功、不虚构要素数、不把 `admUnitCount` 缺失当作完整。
- 不静默合并不同来源或不同许可的边界；ODbL/CC BY-SA 的 share-alike 必须显式提示。
- 不把 `NA`、空字符串或未知许可当作允许。
- 不把 `not_run` / `skipped` 检查计为 `pass`。
- 后台作业未到终态时不得报告“获取成功”；`accepted` 不是完成，必须轮询 `get_job_status`。
- 不自动修复边界；修复必须由用户明确要求并保留 before/after 证据。
- 不把顶点数当作精度，不给单一未解释总分。

## 输出模板

```
数据源：geoBoundaries（snapshot …）/ Natural Earth v5.1.2（sha256 …）
区域：SEN ADM1（14 个单元）
文件：<dataset_path>
SHA-256：…
许可：CC BY 3.0 IGO；署名：geoBoundaries + 上游来源
质量：passed_with_warnings / failed / insufficient_evidence；证据：…
导出：<output_path>；许可摘要：<output_path>.license.json
```
