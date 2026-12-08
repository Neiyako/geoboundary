# GeoBoundary V3 技术审计（2026-12-08）

结论：**CONDITIONAL_PASS**。现有组合层在来源追溯、许可门禁、跨源对比与反经线/无效几何修复上已有可用实现；
但“精度等级 + 客户端简化 + 拓扑验证 + 精度基准”四个 V3 核心能力存在实质缺口。本文只记录可由代码或
本地执行复现的事实；未执行的项目标 `NOT_RUN`，不写成通过。

## 1. 方法与基线

- 代码审计：`src/geoboundary/` 全部模块、`scripts/`、`tests/`、`.github/workflows/ci.yml`、
  `docs/precision.md`、`docs/sources.md`、ADR-001/002。
- 本地执行（macOS，Python 3.13.13，2026-12-08）：
  - `uv run ruff check .` → PASS
  - `uv run mypy src` → PASS（31 files）
  - `uv run pytest -q -rs` → PASS（372 passed, 5 skipped；live 与 cartopy 跳过）
  - `validate_dataset("tests/fixtures/geoboundaries/CHN_ADM1/boundary.geojson")` →
    `backend=geoqc, verdict=insufficient_evidence`，其中
    `topology: skipped (No topology rules were configured.)`、
    `spatial: skipped`、`attributes: skipped`。
- 证据格式：`路径:行号`；运行时结论注明命令与输出。

## 2. 已确认的现有能力

| 能力 | 证据 | 结论 |
|---|---|---|
| 默认交换 CRS 为 EPSG:4326，GeoJSON 导出强制 4326 | `export.py:309-344` | PASS |
| 跨源对比强制投影、米制，默认 EPSG:6933；逐单元 IoU/Hausdorff/对称差/质心距离 | `compare.py:24-26,144-255,765-799`；`_crs_text()` 拒绝地理/非米 CRS（`compare.py:429-451`） | PASS |
| 反经线拆分、`make_valid`、多部件/内环保留 | `geometry.py:50-124,204-262`；`tests/unit/test_geometry_natural.py:50-77` | PASS（仅限被调用的路径） |
| 精度画像：顶点、平均段长、最粗要素、面积；5 km 阈值 WARN | `precision.py:79-147`；`quality/geoqc_adapter.py:528-546` | PASS |
| 来源 metadata、版本固定、SHA-256、逐条许可 | `sources/naturalearth.py:66-110`、`sources/geoboundaries.py`、`docs/sources.md` | PASS |
| 未知许可阻断、复合许可义务并集 | `licensing.py`、`export.py:277-306`、`docs/sources.md` §5 | PASS |
| MCP 6 工具显式 annotations；ADR-002 限制工具预算 | `mcp_server.py:304-560`、`docs/architecture/adr-002-mcp-tool-budget.md` | PASS |

## 3. 确认缺口与缺陷

### A1（高）拓扑检查未配置，质量 verdict 恒为证据不足

- `quality/geoqc_adapter.py:170-205` 在未传 `profile` 时以 `profile=None, preset=None` 调用 GeoQC；
  GeoQC 默认不加载拓扑规则，运行时返回 `topology: skipped`、`spatial: skipped`、
  `attributes: skipped`。
- `models.py:368-377` 规定任一 `SKIPPED` 即 `INSUFFICIENT_EVIDENCE`。因此当前任何数据集
  （包括几何完全有效的 SEN/CHN fixture）都无法得到 `PASSED`，也无法用质量报告回答
  “相邻单元是否重叠/有缝隙”。
- 实测：CHN_ADM1 fixture 的 34 个要素几何有效、无重叠，但 verdict 仍为
  `insufficient_evidence`；配置 `NO_OVERLAP`/`NO_DUPLICATE` 后 `topology: passed`。
- 影响：V3 第三阶段的拓扑一致性验收缺失；agent 收到“证据不足”却无法知道缺什么。

### A2（高）反经线与无效几何修复只覆盖 OSM/wkls

- 只有 `sources/osm.py:30,154` 与 `sources/wkls.py:25,107` 调用
  `geometry.normalize_geometry()`。
- geoBoundaries 直接把上游缓存字节复制为 `boundary.geojson`（`sources/geoboundaries.py:389-391`），
  只统计无效几何并写 warning；Natural Earth、CGAZ 也未调用规范化；天地图仅做
  `make_valid`（`sources/tianditu.py:284`）。
- 影响：跨 180° 的国家/地区（俄罗斯、斐济、美国阿拉斯加等）可能以未拆分环进入
  对比、拓扑检查与绘图；无效几何被交付而不修复。README “反经线拆分”的表述
  只在 OSM/wkls 路径成立。

### A3（高）没有客户端精度感知简化

- 全仓库没有 `shapely.simplify` / `coverage_simplify` 调用；`variant=simplified`
  与 `scale=10m/50m/110m` 只是上游数据选择（`sdk.py:267-289`、`sources/geoboundaries.py:45`）。
- 已有证据表明上游 `simplified` 不等于足够精度：CHN ADM1 平均段长 17.083 km
  （`docs/precision.md` 表 1），江苏省界约 110 顶点、平均段长 20 km（`CHANGELOG.md` 0.6.0 Fixed）。
- 影响：无法按目标比例尺生成受控细节层级；用户只能在“上游简化”与“原始 full”之间二选一，
  且没有简化前后偏差证据。

### A4（中）精度基准只有性能基准，没有几何精度基准

- `benchmarks/bench_core.py` 只测 fingerprint/compare/coverage/validate 的耗时；
  无 Hausdorff/对称差/IoU/面积误差的已知真值用例，也没有 JSON+Markdown 精度报告。
- `docs/precision.md` 的测量是一次性脚本 `scripts/report_precision.py` 的产物，
  不在 CI 中回归。
- 影响：指标实现退化（例如把度当米、Hausdorff 方向写反）不会被现有测试捕获；
  V3 第六阶段的“可重复精度基准”缺失。

### A5（中）质量指标缺少面积误差、对称差比例与重投影后有效性

- `compare.py:765-787` 已有 IoU、对称差面积、Hausdorff、质心距离，但没有面积相对误差、
  对称差/并集比例，也没有“重投影后几何是否仍有效”的检查。
- `quality/geoqc_adapter.py` 的内置检查只有 null/empty/valid/polygonal/duplicates，
  没有环闭合、重复顶点、退化面、重叠/缝隙（GeoQC 未配置时同样缺失）。
- 影响：V3 第三阶段列出的指标不完整；重投影导致的几何损坏不可见。

### A6（中）CRS 选择分散，缺少可复用的选择理由记录

- 对比固定 EPSG:6933（`compare.py:24`），精度画像转 4326 计算测地线
  （`precision.py:86-91`），导出按格式/用户参数选择（`export.py:309-344`）。
  没有统一模块回答“这个范围该用什么米制 CRS，为什么”。
- EPSG:6933 是等积投影，适合面积/IoU；在高纬度用它计算 Hausdorff/质心距离会产生
  尺度失真，当前报告没有提示。
- 影响：V3 第四阶段“记录投影选择理由”缺失；新功能（简化）需要重复实现 CRS 判断。

### A7（中）MCP/CLI 没有精度等级与简化入口

- MCP 6 个工具（ADR-002 预算已满）没有 `precision`/`simplify` 参数或工具；
  CLI 只有 fetch/plan/validate/inspect/export/providers/sources/cache/job
  （`cli.py:149-1105`）。
- 影响：agent 无法请求“High/Native 精度”的派生结果，也无法获取简化偏差证据。
  受 ADR-002 约束，不应新增 MCP 工具；应通过现有 `fetch_boundary` 的参数语义
  或 CLI/SDK 提供，并在文档中说明。

## 4. V3 阶段对照

| 阶段 | 现状 | 审计结论 |
|---|---|---|
| 1 技术审计 | 本文 | PASS（本轮） |
| 2 数据源与精度体系 | 来源 metadata/许可/版本完整；精度等级未实现为处理策略 | CONDITIONAL_PASS |
| 3 几何精度引擎 | 反经线/make_valid 有实现但覆盖不全；无简化；拓扑检查未启用 | FAIL（待本轮修复） |
| 4 CRS 与投影 | 交换/对比 CRS 正确；无统一选择器；高纬距离失真无提示 | CONDITIONAL_PASS |
| 5 地图渲染 | 脚本级 Albers + 等比例 + 比例尺（`scripts/render_multielement_maps.py`）；非平台 | PASS（按项目边界） |
| 6 精度基准 | 只有性能基准 | NOT_RUN/FAIL |
| 7 MCP/Agent | 结果含来源/版本/bbox/许可；无精度等级入口；工具预算已满 | CONDITIONAL_PASS |
| 8 性能 | `benchmarks/bench_core.py` 可复现相对成本；无简化性能数据 | CONDITIONAL_PASS |
| 9 测试/CI | 372 项离线测试；无几何精度回归阈值 | CONDITIONAL_PASS |
| 10 成熟度 | 文档/许可/类型/跨平台 CI 完整 | PASS |

## 5. 本轮实施范围（按审计证据）

1. **拓扑验证**：为行政边界数据集配置默认 GeoQC 拓扑规则（`no_overlap` ERROR、
   `no_duplicate` WARN、`no_gap` WARN），过滤“未选择检查”的伪 skipped；
   增加内置结构检查（重复顶点、退化面、重投影后有效性；环闭合由读取器保证，
   不再单独检查），GeoQC 缺失时
   回退计算重叠/缝隙。
2. **精度等级与简化**：新增 `crs.py`（米制 CRS 选择与理由）、`simplify.py`
   （`native/low/medium/high`，显式容差、`coverage_simplify` 共享弧、前后偏差、
   岛屿/内环数量保护）、CLI `simplify` 与 JSON 报告。
3. **精度基准**：新增 `benchmarks/bench_accuracy.py`，解析真值用例 + 可选真实参考数据
   （缺参考时明确 `NOT_RUN`），输出 JSON/Markdown；CI 增加执行步骤。
4. **指标补充**：在简化报告中提供面积误差、对称差比例、Hausdorff、IoU；
   对比报告增加面积相对误差（additive）。
5. **文档**：README 精度等级与限制、`docs/precision.md` 更新、CHANGELOG、本审计与验收记录。

## 6. 明确不做（项目边界/证据不足）

- 不重建 GIS 引擎、catalog、绘图平台或 3D 渲染（ADR-001、AGENTS.md、需求非目标）。
- 不把渲染脚本升级为通用制图库；仅修复与本轮精度相关的可验证问题。
- 不新增 MCP 工具（ADR-002 工具预算）；精度能力经 CLI/SDK 与既有工具参数提供。
- 不提交运行时边界数据集；基准的“真实参考”只接受本地路径，缺数据时报告 `NOT_RUN`。
- 不虚构上游数据精度、不把顶点数等同于地理准确度、不静默降级数据源。

## 7. 已知限制

- GeoQC 的 `no_gap` 会把被行政单元包围的空洞视为 gap；水域、飞地等合法空洞也会被列出，
  因此默认按 WARN 报告面积与位置，由使用者判断，不自动修复。
- 简化容差按 0.2 mm × 目标比例尺分母换算，是制图参数，不是数据源测量精度承诺；
  `coverage_simplify` 的实际最大偏移可能超过参数（实测 FRA 50 m 参数下 366.6 m），
  报告以 Hausdorff 为准并写 warning。
- 高纬度距离指标仍默认 EPSG:6933；本轮提供 CRS 选择器与显式 `--metric-crs`，
  并在平均绝对纬度 > 50° 时写 warning；不改变既有对比默认值，以免破坏可复现性。
- 反经线规范化仍以库函数与 `simplify --level native` 的显式处理路径提供；
  未在各 fetch adapter 中静默改写上游字节（避免破坏 SHA-256 与 replay 语义）。

## 8. 实施结果

实施与验收证据见 [v3-verification.md](v3-verification.md)。A1/A3/A4/A5/A6 已处理；
A2 以显式处理路径与限制说明处理，未在 fetch 阶段静默改写；A7 遵守 ADR-002 不新增 MCP 工具。
