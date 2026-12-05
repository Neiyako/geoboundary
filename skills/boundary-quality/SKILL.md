---
name: boundary-quality
description: 当需要验收边界文件质量、解释 QualityReport、处理几何无效/反经线/多部件/空洞，或判断能否导出时使用；结论只来自 validate_boundary 的证据，not_run/skipped 不得计为通过，几何修复必须保留前后证据。
---

# 边界质量验收

## 适用

- 用户问“这个边界文件能不能用/质量如何/有没有问题”。
- `fetch_boundary` 或 `export_boundary` 之后需要验收。
- 几何出现无效、自相交、空几何、反经线跨越、多部件或空洞。
- 需要向用户解释 `passed / passed_with_warnings / failed / insufficient_evidence`。

## 不适用

- 选择数据源：用 `source-selection` Skill。
- 解析区域/歧义：用 `region-resolution` Skill。
- 跨来源逐单元对比：M3 起提供；当前不要伪造 IoU/Hausdorff 结果。

## 工作流

1. **确认输入**：`validate_boundary(dataset_path)` 接受本地 GeoJSON/GPKG/GeoParquet 文件或 dataset 目录。
2. **读取报告**：逐项看 `check_id / category / status / message / threshold / observed / evidence`。
3. **判定 verdict**：
   - 任一 `fail` → `failed`；停止导出，先向用户说明失败项与证据。
   - 只有 `warn` → `passed_with_warnings`；逐条披露风险。
   - 存在 `not_run` / `skipped` 或没有检查 → `insufficient_evidence`；不得说“通过”。
   - 全部 `pass` → `passed`；仍不等于地理正确。
4. **几何策略核对**：读取 manifest 的 `processing.geometry`（若存在）：
   - `antimeridian_fixed > 0`：说明哪些要素跨越 180°，已拆分为多部件；
   - `parts` / `holes`：确认多部件与空洞数量；空洞不得被填充；
   - `make_valid_applied > 0`：说明上游几何无效，已修复；保留原哈希/修复记录；
   - `empty_after > 0`：停止交付，检查是否丢失几何。
   - `processing.precision` / `geometry.precision`：核对顶点数、平均段长、最粗要素与
     面积；最粗要素平均边长 > 5 km 时说明源可能被过度简化，制图前换源或做跨源对比。
5. **与 manifest 对齐**：`feature_count`、`bbox`、`sha256` 必须与 manifest 一致；不一致视为不可复现，先查文件是否被修改。
6. **导出前**：质量未通过时不要调用 `export_boundary`；用户坚持导出时，明确记录质量结论与未验证项。

## 硬规则

- `not_run` / `skipped` ≠ `pass`；`NOT_RUN ≠ PASS`。
- 几何有效 ≠ 地理正确；不要给单一未解释总分。
- 不自动修复；修复必须由用户明确要求，并保留原文件哈希、方法、前后面积/类型变化。
- 不把空几何、centroid 或 bbox 当作边界交付。
- 不虚构检查项、阈值或证据；只报告 `validate_boundary` 实际返回的内容。
- 粗几何（平均段长 > 5 km）的 warn 必须披露；`passed_with_warnings` 不等于可制图。
- 不把 `variant=full` 当作精度保证：需看 `processing.precision` 或跨源对比。
