# ADR-001：采用组合层（composition-first），不重建 GIS 平台

- 状态：Provisional（2026-12-04，按用户「继续工作」指示先按研究建议执行；所有者可随时推翻）
- 相关：`docs/research/geoboundary-architecture-review.md`、`docs/research/reusable-components.md`

## 背景

原 19 部分规格把 10 类能力、11 个模块、13 个 MCP 工具和 6 个 Milestone 当作建设清单。研究证据显示这些能力大多已被成熟项目覆盖：

- geoBoundaries 提供 catalog、availability、snapshot、`files.json`、逐条 metadata、SHA-256 与下载服务。
- wkls 提供链式区域解析与结构化歧义候选。
- GeoQC 提供拓扑规则、不可变质量报告与修复溯源。
- GeoPandas / Pyogrio / Shapely / PyProj 覆盖 GIS I/O、CRS 与几何算法。
- Cartopy / PyGMT / Matplotlib 覆盖科研绘图。

按原规格全量建设，GeoBoundary 会在每个方向都弱于现有项目，并承担数倍维护成本。

## 决策

GeoBoundary 定位为 **Skills + MCP 组合层**：

1. 只写薄胶水：结果契约、source adapter、许可账本、provenance、跨源对比、覆盖完整性、安全下载。
2. 不重建数据 catalog、GIS 引擎、QA 规则引擎、绘图库、数据镜像或 Web 应用。
3. 工具按“用户意图”暴露，而不是镜像库 API；策略与判断放进 Skills。
4. 数据和许可随每个结果返回；未知许可保持 `null`，不得默认允许。
5. 原始文件不可变，派生文件独立存放；支持离线重放。

## 后果

**正面**

- M0 可用约 1–2k 行薄胶水证明垂直切片，而不是先搭平台。
- 许可与 provenance 成为差异化能力，而不是附属字段。
- 上游数据/算法升级可直接受益。

**负面**

- 依赖上游 API、版本与质量；需要固定 snapshot、契约测试和 fallback。
- GeoQC 0.2.0 尚未发布 PyPI，需要固定 commit 的可选依赖；缺失时只能回退内置检查并显式披露后端。
- 上游许可异质（geoBoundaries 24 种许可字符串）；必须逐条记录，复合输出做义务并集。

## 开放项

1. ~~项目自身代码/文档许可尚未决定；建议 Apache-2.0 或 MIT，需所有者确认。在确认前不创建 `LICENSE`。~~
   已由 [ADR-003](adr-003-mit-license.md) 解决：2026-12-05 采用 MIT。
2. ODbL 数据（OSM/Overture Divisions）是否作为可选源，延后到 P2；默认不静默合并。
3. GADM 官方许可页不可达，在核实前不实现自动下载或再分发。
