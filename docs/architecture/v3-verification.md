# GeoBoundary V3 验收记录（2026-12-08）

结论：**CONDITIONAL_PASS**。拓扑验证、精度等级简化、CRS 选择器与精度基准已实现并通过本地门禁；
真实参考数据的绝对精度基准、三平台 CI、live 网络测试为 `NOT_RUN`。`CONDITIONAL_PASS` 不等于
“全部通过”，未执行项在 §6 明列。

## 1. 环境

| 项目 | 值 |
|---|---|
| 日期 | 2026-12-08 |
| 平台 | macOS（Darwin 27.0.0） |
| Python | 3.13.13（Anaconda 构建，uv venv） |
| 关键库 | shapely 2.2.0 / GEOS 3.14.1、geopandas 1.2.1、pyproj 3.8.0、pyogrio 0.13.0、geoqc 0.2.0 |

本地 venv 的 editable `.pth` 曾被 macOS `UF_HIDDEN` 标志跳过，导致 `import geoboundary` 失败；
已在 `pyproject.toml` 增加 pytest `pythonpath = ["src"]` 作为可复现兜底，测试不再依赖该标志。

## 2. 交付物

| 交付 | 证据 | 结论 |
|---|---|---|
| 技术审计 | [v3-audit.md](v3-audit.md) | PASS |
| 拓扑验证（默认启用） | `src/geoboundary/topology.py`、`quality/geoqc_adapter.py`、`tests/unit/test_topology.py`、`test_quality.py` | PASS |
| 精度等级与简化 | `src/geoboundary/precision.py`、`simplify.py`、`cli.py`、`tests/unit/test_simplify.py` | PASS |
| CRS 选择器 | `src/geoboundary/crs.py`、`tests/unit/test_crs.py` | PASS |
| 精度基准 | `benchmarks/bench_accuracy.py`、`tests/unit/test_bench_accuracy.py` | PASS（解析真值）；真实参考 `NOT_RUN` |
| 对比面积误差 | `models.py`、`compare.py`、`tests/unit/test_compare_m3.py` | PASS；高纬距离失真提示 |
| 文档/CHANGELOG/CI | `README.md`、`docs/precision.md`、`docs/cli.md`、`docs/api.md`、`CHANGELOG.md`、`.github/workflows/ci.yml` | PASS（CI 未实际运行） |

## 3. 质量验证行为变化（本地实测）

`validate_dataset` 在未传 profile 时使用行政边界默认配置：GeoQC `no_overlap`（ERROR）+
内置 `geometry.duplicate_vertices`、`geometry.degenerate`、
`geometry.duplicate_geometries`、`geometry.reprojected_valid`、`features.count`、
`topology.gaps`（WARN）。无效面不参与 union/intersection，数量写入
`observed.excluded_invalid_features`；GeoQC 的配置范围跳过记录在 `geoqc.scope`，
不再计入证据缺口；多图层数据集追加 `dataset.layers`（NOT_RUN）并返回
`insufficient_evidence`。环闭合由读取器保证，不作为独立检查。

| Fixture | 改动前 verdict | 改动后 verdict | 关键证据 |
|---|---|---|---|
| CHN ADM1（34 要素） | `insufficient_evidence` | `passed_with_warnings` | 精度 WARN：最粗要素平均段长 26.526 km > 5 km |
| FRA ADM2（96 要素） | `insufficient_evidence` | `passed_with_warnings` | 2 个被包围缝隙：12,848,623 m²、75,364 m² |
| SEN ADM1（14 要素） | `insufficient_evidence` | `passed` | 全部几何/拓扑/精度检查通过 |

说明：FRA 的 12.85 km² 缝隙位于法国南部边界附近，可能是真实数据缺口或合法空洞；报告给出面积
与位置，由使用者判断，不自动修复。

## 4. 简化实测

| 数据 | 等级 | 顶点 | 最大 Hausdorff | IoU | 拒绝要素 | 方法 |
|---|---:|---:|---:|---:|---:|---|
| SEN | high（50 m） | 5268 → 5266 | 8.4 m | 0.99999998 | 0 | coverage_simplify |
| SEN | low（1000 m） | 5268 → 1896 | 1492.0 m | 0.996814 | 0 | coverage_simplify |
| CHN | high（50 m） | 5720 → 5720 | 0.0 m | 1.0 | 0 | coverage_simplify |
| CHN | low（1000 m） | 5720 → 5652 | 529.0 m | 0.999996 | 0 | coverage_simplify |
| FRA | high（50 m） | 88,741 → 88,578 | **366.6 m** | 1.0 | 0 | coverage_simplify |
| FRA | low（1000 m） | 88,741 → 17,281 | 7060.5 m | 0.987425 | 0 | coverage_simplify |

关键发现：`coverage_simplify` 的 tolerance 不是最大位移保证；FRA 在 50 m 参数下实际最大
偏移 366.6 m（约 7.3×），报告已写入 warning。README/精度文档明确“简化参数 ≠ 精度保证”，
实际精度以报告 Hausdorff 为准。

性能（同一台机器，tracemalloc 峰值）：

| 数据 | 等级 | 耗时 | 峰值内存 |
|---|---:|---:|---:|
| CHN（5,720 顶点） | high | 0.28 s | 1.3 MB |
| CHN | low | 0.12 s | 0.8 MB |
| FRA（88,741 顶点） | high | 2.50 s | 6.9 MB |
| FRA | low | 1.02 s | 6.8 MB |

## 5. 精度基准结果

`uv run python benchmarks/bench_accuracy.py --json /tmp/gb-accuracy.json --markdown /tmp/gb-accuracy.md`：

- PASS 6：同一面、平移方形、缩放方形、岛屿/内环保留、反经线、极区 CRS；
- FAIL 0；
- NOT_RUN 1：本地真实参考数据（未提供 `--reference/--actual`，不虚构真值）。

解析真值（米制）：
- 平移 250 m：IoU 0.6、对称差 500,000 m²、Hausdorff 250 m、面积误差 0；
- 放大 1.1×：IoU 0.826446、面积误差 0.21、Hausdorff 100√2 m；
- 反经线 fixture：`empty_after=0`、`invalid_after=0`、`antimeridian_fixed=1`。

这些用例验证指标实现，不代表任何真实行政边界的空间准确度。

## 6. 门禁结果

| 检查 | 结果 |
|---|---|
| `uv run ruff check .` | PASS |
| `uv run mypy src` | PASS（34 source files） |
| `uv run pytest -q -rs` | PASS（420 passed, 5 skipped） |
| `uv run python scripts/check_schemas.py` | PASS（30 schemas） |
| `uv run python scripts/check_skills.py` | PASS（5 skills, 6 tools） |
| `uv run python scripts/license_audit.py` | PASS（12 packages；wkls/osmnx 未安装为 NOT_RUN） |
| `uv build` | PASS（wheel 156,792 B；sdist 1,478,363 B） |
| `uv run python scripts/check_artifacts.py dist` | PASS（2 archives，无数据集/测试） |

未运行（`NOT_RUN`）：

- GitHub Actions（工作流已增加精度基准步骤，但本次未推送/触发）；
- Windows / Linux 本地矩阵（仅 macOS 本地；CI 配置不变）；
- live 网络测试（`GEOBOUNDARY_LIVE=1` 未设置，5 skipped）；
- cartopy 示例（未安装 cartopy）；
- 真实参考数据精度对比（无本地参考数据集）。

## 7. 已知限制与后续

1. `coverage_simplify` 的实际偏移可能显著超过参数；已报告 warning，后续可评估
   “按最大位移自适应降容差”或提供 `--max-displacement-m` 上限。
2. 被包围缝隙检测会把合法水域/飞地列为 WARN；不做自动修复。
3. 多层 GPKG 仍按 “文件级审计失败 → 内存审计” 处理并标记证据不足；不静默选择某一层。
4. 反经线/无效几何的入库规范化只覆盖 OSM/wkls；其他来源可用 `simplify --level native`
   显式处理（会记录修复计数），未在 fetch 阶段静默改写上游字节以保护 SHA-256/replay。
5. EPSG:6933 仍是跨源对比默认值（等积，适合 IoU/面积）；高纬距离指标可用
   `target_crs` 显式改为局部 UTM；自动距离 CRS 选择未改变既有默认值，以保持可复现性。
6. MCP 未新增工具（ADR-002 工具预算）；精度能力经 CLI/模块 API 提供，`validate_boundary`
   自动获得拓扑检查、`fetch_boundary` 结果新增 `crs` 字段。
7. 真实参考精度基准需要本地权威数据（官方 SHP / geoBoundaries full / Natural Earth 10m），
   仓库不提交运行时数据集；`NOT_RUN` 不得写成通过。

## 8. 对抗性审查修复（2026-12-08）

首轮提交后运行独立对抗性审查（8 个 agent，18 项发现，5 项经独立复核 CONFIRMED）。
已修复并补回归测试：

- `validate_dataset` 遇到无效面不再抛裸 GEOS 异常：无效面从 union/intersection 排除
  并在 observed 中计数；拓扑计算异常转为 NOT_RUN 证据。
- 空数据集在 GeoQC 后端不再 `passed_with_warnings`：`features.count` 对所有后端生效，
  空数据 FAILED；点/线数据的面检查返回 NOT_RUN，不再假 PASS。
- 多图层 manifest / 多图层 GPKG 追加 `dataset.layers`（NOT_RUN，列出未审计图层），
  结论为 `insufficient_evidence`；`simplify` 对多图层 manifest 直接拒绝。
- `simplify` 报告路径不得等于输入/输出（`report_path_conflict`），输出不得等于输入
  （`output_path_conflict`），已有报告默认需 `--overwrite`；拒绝 NaN/inf 容差、
  负比例尺、空/非面几何。
- 偏差测量失败不再写成 0：`SimplifyDeviation.failed_features/measured_features`
  记录覆盖范围，失败时对称差/IoU 置空；新增 `SimplifyCoverage` 记录简化前后
  重叠/缝隙面积，共享弧破坏写 warning。
- CRS：自动选择校验 WGS84 范围；UTM 按 80°S–84°N 有效范围判断；反经线按真实顶点
  跳变检测；仅等积/局部米制投影可自动沿用（Web Mercator 不再复用）。
- Shapefile 输入/输出 SHA-256 合并 `.shp/.shx/.dbf/.prj/.cpg` 侧车。
- 精度基准直接读取 `UnitMatch.area_error_ratio`/`symmetric_difference_m2` 等被测字段，
  并回读岛屿/内环输出文件计数。

修复后门禁：`ruff` PASS、`mypy` PASS（34 files）、`pytest` 420 passed / 5 skipped、
`schema` 30 PASS、精度基准 6 PASS / 0 FAIL / 1 NOT_RUN。
