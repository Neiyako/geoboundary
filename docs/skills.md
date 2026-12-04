# Skills

仓库有 5 个 Skill，位于 `skills/<name>/SKILL.md`。它们是策略与判断层；工具本身只返回证据，不替代 Skill 的业务规则。

| Skill | 何时触发 | 主要工具/资源 |
|---|---|---|
| [`geoboundary-workflow`](../skills/geoboundary-workflow/SKILL.md) | 需要行政边界数据、来源与许可证据、或边界质量验收；按完整流程作业 | `resolve_region`、`fetch_boundary`、`get_job_status`、`cancel_job`、`validate_boundary`、`export_boundary`、`geoboundary://sources`、`geoboundary://natural-regions` |
| [`source-selection`](../skills/source-selection/SKILL.md) | 在 geoBoundaries / Natural Earth / wkls / OSM / CGAZ 之间选源；判断许可能否商用、再分发或发布 | `resolve_region`、`fetch_boundary`、`export_boundary`、`geoboundary://sources`、`validate_boundary` |
| [`region-resolution`](../skills/region-resolution/SKILL.md) | 同名地区、省/市/县、自然区域，或需要合并 pycountry / geoBoundaries / wkls / OSM 候选 | `resolve_region`、`fetch_boundary` |
| [`boundary-quality`](../skills/boundary-quality/SKILL.md) | 验收边界文件、解释 `QualityReport`、处理无效几何/反经线/多部件/空洞 | `validate_boundary`、`export_boundary` |
| [`scientific-export`](../skills/scientific-export/SKILL.md) | 科研交付、论文/报告复现、跨源一致性说明、长期归档 | `fetch_boundary`、`validate_boundary`、`export_boundary` |

## 1. `geoboundary-workflow`（总流程）

触发：用户要某个国家/省/市的行政边界，且关心来源、版本、许可或质量；或要验收已有 GeoJSON/GPKG/GeoParquet；或要比较不同来源的边界差异。

流程：

```text
resolve_region → 用户确认（ambiguous 时） → fetch_boundary
→ validate_boundary → export_boundary（仅用户需要文件时）
```

关键规则：

- `resolve_region` 返回 `ambiguous` 时，把候选列给用户等待确认；不得自行选第一个。
- `fetch_boundary` 的 `accepted` 不是完成；必须用 `get_job_status` 轮询到 `succeeded/failed/cancelled`，必要时 `cancel_job`。
- 自然区域候选 `fetchable=false`，只能返回策展定义与来源，不得生成多边形。
- 未知/`NA`/非标准许可不得当作允许；`not_run` / `skipped` 不得计为通过。
- 不自动修复边界；修复必须由用户明确要求并保留 before/after 证据。

## 2. `source-selection`（选源与许可）

触发：同一区域可用多个来源，需要按层级、覆盖、许可、时效或权威性选择；用户要商用、再分发或公开发布；输出混合许可需要义务并集。

流程：

1. 读取 `geoboundary://sources`，核对 `id / levels / variants / license / freshness / status`；`status != "active"` 不得取数。
2. 按层级选源：ADM2–ADM5 只有 geoBoundaries；ADM0/ADM1 可用 geoBoundaries 或 Natural Earth；城市/县/乡镇级 Overture 单元用 wkls；需要 OSM `admin_level` 与实时众包边界用 OSM。
3. 核对覆盖：Natural Earth 的 ADM1 50m/110m 仅部分国家；Overture/OSM 覆盖取决于元数据与社区完整度。
4. 核对许可：Natural Earth 为 Public Domain；geoBoundaries 逐条读取；OSM/wkls 含 ODbL share-alike；未知许可默认阻断。
5. AOI 与大小：只有 Natural Earth 支持 `bbox`；Natural Earth 10m ADM1 约 15 MB，需确认下载/缓存成本。
6. 导出前必须已有 `manifest.json`；`license_summary.blocked=true` 时停止并把 `block_reasons` 原文给用户。

## 3. `region-resolution`（歧义协议）

触发：模糊地名（`Franklin, PA`、`Springfield`、`Georgia`、`PA`）；需要判断名称是国家、行政区、城市还是自然区域；需要合并多来源候选；用户要求自然区域（青藏高原、喜马拉雅、亚马孙流域、里海）的“边界”。

协议：

| `resolve_region` 状态 | 下一步 |
|---|---|
| `resolved` | 检查候选 `fetchable=true` 才可取几何 |
| `ambiguous` | 把候选按 `source` 分组展示，等待用户确认；不得按相似度或顺序自行选择 |
| `not_found` | 报告 `sources_queried` 与 `warnings`，建议 ISO3 / 英文名 / 更具体名称 |

确认后取几何的映射：

| 候选来源 | `fetch_boundary` 用法 |
|---|---|
| geoBoundaries | `region_ref="SEN:ADM1"`, `source="geoboundaries"` |
| Natural Earth | `region_ref="SEN:ADM1"`, `source="naturalearth"`, `scale="10m"` |
| wkls / Overture | `region_ref=<candidate.path>`（含 UUID）, `source="wkls"` |
| OSM | `region_ref=<place>`, `source="osm"`, `osm_ref=<candidate.id>`, 可选 `admin_level` |

自然区域：候选 `fetchable=false`，只有定义、来源与版本；不得生成、推断或“画一个大概”的多边形。

## 4. `boundary-quality`（质量验收）

触发：用户问“这个边界文件能不能用/质量如何/有没有问题”；`fetch_boundary` 或 `export_boundary` 之后需要验收；几何出现无效、自相交、空几何、反经线跨越、多部件或空洞；需要解释 `passed / passed_with_warnings / failed / insufficient_evidence`。

流程：

1. `validate_boundary(dataset_path)` 接受本地文件或 dataset 目录。
2. 逐项读取 `check_id / category / status / message / threshold / observed / evidence`。
3. 判定：
   - 任一 `fail` → `failed`，停止导出；
   - 只有 `warn` → `passed_with_warnings`，逐条披露；
   - 存在 `not_run` / `skipped` 或没有检查 → `insufficient_evidence`；
   - 全部 `pass` → `passed`，但仍不等于地理正确。
4. 核对 manifest `processing.geometry`（若存在）：
   - `antimeridian_fixed > 0`：说明哪些要素跨 180°，已拆分为多部件；
   - `parts` / `holes`：多部件与空洞数量；空洞不得被填充；
   - `make_valid_applied > 0`：上游几何无效，已修复；保留原哈希/修复记录；
   - `empty_after > 0`：停止交付，检查是否丢失几何。
5. `feature_count`、`bbox`、`sha256` 必须与 manifest 一致；不一致视为不可复现。

## 5. `scientific-export`（科研级导出与复现）

触发：用户要把边界用于论文、报告、模型输入或长期归档；需要说明“两个来源为什么不一样”“少了哪个县”“这份数据能不能复现”；需要交付 GeoPackage/GeoParquet 并附带许可、来源与校验证据。

流程：

1. **固定输入**：确认 dataset 目录含 `manifest.json` 与 `lockfile.json`；记录 `dataset_id`、`source`、`release`、`snapshot_id`、`download_url`、`sha256`、许可与 `tool_versions`。
2. **质量验收**：读取 `checks`、`issues`、`repairs`、`verdict`；GeoQC 的 `fingerprint / severity / repair_risk` 必须保留；`skipped` / `not_run` 不得说成通过。
3. **覆盖与跨源对比**：
   - `validate_boundary(dataset_path, reference_path=ref, replay=true)`；
   - 只有期望名称用 `expected_units=[...]`；只有数量用 `expected_count=n`，并明确“无法定位具体缺失单元”；
   - 保留 `match_method`（name / iso+name / containment）、`iou`、`symmetric_difference_m2`、`hausdorff_m`；不判断哪个来源“权威”。
4. **离线重放**：`validate_boundary(dataset_path, replay=true)`；`passed` 才算与 lockfile 一致；`failed` 给出期望/实际差异；`insufficient_evidence` 不得称为可复现。
5. **导出**：许可门禁通过后调用 `export_boundary`；默认 GPKG，多数据集保留独立图层，GeoJSON 强制 EPSG:4326；`*.license.json` 必须与数据一起交付。
6. **交付清单**：数据文件、`manifest.json`、`lockfile.json`、`*.license.json`、质量报告、对比/覆盖报告。

## 6. Skill 引用校验

`scripts/check_skills.py` 从真实 MCP server 读取工具与参数 schema，扫描 `skills/*/SKILL.md` 的代码段；缺失工具或参数会以 `file:line` 报错并返回非零退出码。M4 验收记录：

```text
uv run python scripts/check_skills.py
OK: 5 skill file(s), 9 tool call(s), 6 registered tool(s)
```

见 [m4-verification.md](architecture/m4-verification.md) §2.5。

## 7. 共同硬规则

- 不虚构下载成功、要素数、来源、版本、哈希或检查结果。
- 不静默选择歧义候选，不静默合并不同来源或不同许可。
- 不把 `not_run` / `skipped` / `insufficient_evidence` 计为通过。
- 不把自然区域定义当作官方边界多边形。
- 不把没有 `lockfile.json` 的数据称为“可复现”。
- 不把 `accepted` 当作获取完成；不把几何有效当作地理正确。
