---
name: scientific-export
description: 当需要把边界数据用于科研交付、论文/报告复现、跨源一致性说明或长期归档时使用；必须同时保留 manifest、lockfile、许可摘要与质量证据，逐条披露跨源差异、缺失单元和未运行检查，不得把 not_run 或几何相似当作通过。
---

# 科研级边界导出与复现

## 适用

- 用户要把边界数据用于论文、报告、模型输入或长期归档。
- 需要说明“两个来源为什么不一样”“少了哪个县”“这份数据能不能复现”。
- 需要交付 GeoPackage/GeoParquet，并附带许可、来源与校验证据。

## 不适用

- 只需要选数据源：用 `source-selection`。
- 只需要解析区域：用 `region-resolution`。
- 只问单个文件几何是否有效：用 `boundary-quality`。
- 没有参考单元集却要求逐单元缺失清单：只能做数量检查，必须标明证据不足。

## 工作流

1. **固定输入**
   - `fetch_boundary(...)` 返回的 dataset 目录必须包含 `manifest.json` 与 `lockfile.json`。
   - 记录 `dataset_id`、`source`、`release`、`snapshot_id`、`download_url`、`sha256`、许可与 `tool_versions`。
   - 不复制、不改写上游数据；需要修改时另存派生文件并说明方法。

2. **质量验收**
   - `validate_boundary(dataset_path)`：逐项读取 `checks`、`issues`、`repairs`、`verdict`。
   - GeoQC 的 `fingerprint / severity / repair_risk` 必须保留；`skipped` 或 `not_run` 不得说成通过。
   - 有 `repairs` 时，披露原哈希、方法、面积差与几何类型变化。

3. **覆盖与跨源对比**
   - 有参考数据集：`validate_boundary(dataset_path, reference_path=ref, replay=true)`。
   - 只有期望名称：`expected_units=[...]`；只有数量：`expected_count=n`，并明确“无法定位具体缺失单元”。
   - 读取 `coverage.missing / extra / geometry_mismatches` 与 `comparison.matches`：
     - `match_method`（name / iso+name / containment）必须保留；
     - 逐单元报告 `iou`、`symmetric_difference_m2`、`hausdorff_m`；
     - 不判断哪个来源“权威”，只报告哪一源与另一源不一致及证据。
   - CRS 不同时先重投影到 `target_crs`（默认 EPSG:6933），并在交付中写明转换。

4. **离线重放**
   - `validate_boundary(dataset_path, replay=true)`：
     - `passed`：manifest、数据文件、来源与内容指纹均与 lockfile 一致；
     - `failed`：逐条给出期望/实际哈希或字段差异；
     - `insufficient_evidence`：缺 lockfile，不能称为可复现。
   - 归档时必须同时保存 `manifest.json`、`lockfile.json`、`*.license.json` 与质量报告。

5. **导出**
   - 先通过许可门禁，再调用 `export_boundary(...)`。
   - 默认 GeoPackage；多数据集保留独立图层；GeoJSON 强制 EPSG:4326。
   - 输出 `*.license.json` 必须与数据一起交付；share-alike 时说明派生数据库义务。
   - 导出后回读校验要素数与 CRS；不要把导出成功当作质量通过。

## 交付清单

| 文件 | 作用 |
|---|---|
| `boundary.geojson` / 导出文件 | 数据本体 |
| `manifest.json` | 来源、许可、哈希、处理参数 |
| `lockfile.json` | 固定输入与内容指纹，支持离线重放 |
| `*.license.json` | 复合输出许可义务与 attribution |
| 质量报告 | checks / issues / repairs / verdict |
| 对比与覆盖报告 | 逐单元差异、缺失/多余、CRS 转换 |

## 硬规则

- `not_run`、`skipped`、`insufficient_evidence` ≠ `pass`。
- 几何 IoU/Hausdorff 相似 ≠ 地理或行政正确。
- 不隐藏缺失单元、不静默合并不同许可、不删除 attribution。
- 不把自然区域的策展定义当作官方边界多边形。
- 不把没有 lockfile 的数据称为“可复现”。
- 不虚构来源、版本、哈希或检查结果。
