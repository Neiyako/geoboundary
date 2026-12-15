# 变更日志

本文件记录 GeoBoundary 的重要变更，格式参考
[Keep a Changelog](https://keepachangelog.com/zh-CN/1.1.0/)，版本号遵循语义化版本。
验收结论沿用 `docs/architecture/` 的定义：`NOT_RUN`、`CONDITIONAL_PASS` 不写成已完成。
自 0.6.0 起使用 `v*` annotated tag；历史日期取自里程碑记录，不虚构更早日期。

## [Unreleased]

### Changed

- CI：macOS job 固定到 `macos-15-intel`，避免 `macos-latest`（arm64）在容量紧张时
  排队 15 分钟被 GitHub 取消（runner 未分配，0 步骤）；覆盖平台不变。
- 文档：同步 `docs/cli.md`、`docs/api.md` 与 `docs/quickstart.md` 到当前实现，补充
  OSM `--osm-ref` / `--admin-level` 参数与 `simplify --report/--layer`，修正 CLI 无
  OSM 参数与无图层选项的旧说明，补齐 SDK `fetch` / `afetch` 的 `admin_level` 签名，
  安装命令统一为 `uv sync --locked --dev --extra quality`。
- SEO / 可发现性：扩充 `llms.txt`（语言入口、完整文档索引、快速开始与 FAQ 问答），
  给中英文 README 与 `docs/faq.md` 增加格式转换、跨源对比/拓扑、离线复现与引用问答，
  更新 `pyproject.toml` description/keywords/`LLM Index` 与 `CITATION.cff` keywords；
  新增 `tests/unit/test_docs_seo.py` 校验版本号与本地/llms 链接一致性。

### Fixed

- 精度画像：`profile_geometry()` 的环形坐标统计改为只读取 X/Y 分量，修复 3D
  （Polygon Z）边界抛 `ValueError: too many values to unpack` 的问题；补充 3D
  `profile_geometry` 与 `validate_dataset` 回归测试。
- 质量校验：`validate_dataset()` 新增可选 `layer`，对多图层 GeoPackage 读取并审计
  指定图层、把实际审计图层传给 GeoQC，未审计图层清单按所选图层计算；`assess_dataset()`
  将 `layer` 透传给质量校验，避免质量检查与覆盖/对比来自不同图层。补充两层 GPKG
  回归测试。
- SDK：`GeoBoundary.afetch()` 新增并转发 `admin_level`，与同步 `fetch()` 的 OSM
  参数保持一致；补充异步转发回归测试。

## [0.7.1] - 2026-12-08

### Fixed

- 缓存：Windows 上同一 URL 的并发获取写内容寻址文件时，目标可能被杀毒软件或另一
  线程短暂占用而抛 `PermissionError`；目标已存在且哈希一致时视为写入成功，并新增
  回归测试。

## [0.7.0] - 2026-12-08

### Added

- 拓扑验证：行政边界默认质量配置启用 `no_overlap`；新增内置检查
  `geometry.duplicate_vertices`、`geometry.degenerate`、
  `geometry.duplicate_geometries`、`geometry.reprojected_valid`、`features.count`、
  `topology.gaps`（缝隙按 WARN 报告面积与位置）。无效面不参与 union/intersection，
  数量写入 `observed.excluded_invalid_features`。`validate` 不再因未配置的 GeoQC
  检查恒为 `insufficient_evidence`；CHN fixture 由“证据不足”变为“通过但有精度警告”，
  FRA fixture 报出 2 处被包围缝隙（12.85 km² 与 0.075 km²）。
- 精度感知简化 `geoboundary simplify`：`low/medium/high/native` 四级，
  容差按 0.2 mm × 目标比例尺换算或显式指定；多要素优先 `coverage_simplify`
  保持共享弧；部件/内环减少时保留原几何并计数；报告含输入/输出 SHA-256
  （Shapefile 合并侧车）、米制 CRS 选择理由、前后统计、Hausdorff、对称差、IoU、
  面积误差与简化前后重叠/缝隙面积（`SimplifyCoverage`），共享弧被破坏时写 warning。
- `crs.py`：统一米制 CRS 选择（UTM / 局部 LAEA / 极区 EASE-Grid / EPSG:6933），
  选择理由写入简化报告；显式 CRS 必须是米制投影。自动选择校验 WGS84 经纬度范围
  （越界抛 `invalid_input`），UTM 按 80°S–84°N 有效范围判断，反经线按真实顶点
  跳变检测；自动复用的输入投影仅限等积/局部米制，Web Mercator 不再直接用于测量。
- 跨源对比新增面积相对误差：`UnitMatch.area_error_ratio` 与
  `ComparisonReport.boundary_area_error_ratio`；`FetchResult` 新增 `crs`（默认 EPSG:4326），
  agent 不必再从 manifest 推断交换投影。
- 精度基准 `benchmarks/bench_accuracy.py`：解析真值用例（同一面、平移、缩放、
  岛屿/内环、反经线、极区 CRS）+ 可选本地真实参考对比；缺参考时 `NOT_RUN`，
  输出 JSON/Markdown；CI `audit` job 执行。
- `pyproject.toml` 增加 pytest `pythonpath = ["src"]`，避免 editable `.pth`
  被 macOS `UF_HIDDEN` 标志跳过时测试无法导入包。

### Fixed

- V3 对抗性审查修复：`validate` 在无效几何上不再抛裸 GEOS 异常，改为排除无效面并
  返回完整质量报告；空数据集在 GeoQC 后端不再假通过（`features.count` FAIL）；
  多图层 manifest/GPKG 追加 `dataset.layers`（NOT_RUN）并给出 `insufficient_evidence`；
  GeoQC 配置范围跳过记录在 `geoqc.scope`，不再把预设 profile 压成证据不足。
- `simplify`：报告路径不得与输入/输出相同，输出不得覆盖输入，已存在报告默认需
  `--overwrite`；拒绝 NaN/inf 容差与负比例尺；拒绝空/非面几何；Shapefile 输入/
  输出 SHA-256 覆盖侧车文件；偏差测量失败时对称差/IoU 置空并记录失败要素数，
  不再把失败写成 0。
- 精度基准改为直接读取 `UnitMatch.area_error_ratio` 等被测字段，并回读岛屿/内环
  输出文件计数，避免用基准自身的辅助函数“自证”。
- MCP trust surface：六个工具全部显式声明 `readOnlyHint`、`destructiveHint`、
  `idempotentHint`、`openWorldHint`（严格布尔），并随 `tools/list` 以 camelCase 暴露；
  新增 `scripts/check_mcp_surface.py` 与 MCP 契约/stdio 启动/重复调用/取消终态测试。
- MCP 错误语义：结构化 `status="error"` 信封同时设置 `isError=true`，agent 不会把失败
  当成功结果。
- 后台作业：geoBoundaries / Natural Earth 下载接入协作式取消与进度；同一 dataset 的
  并发获取串行化，避免 manifest/lockfile 交叉写入。
- CI：新增凭据泄露扫描 `scripts/check_secrets.py`、`pip-audit` 依赖漏洞审计与
  全 extras 的严格许可审计（`audit` job）。
- 制图审图号：支持 `review_numbers.<region>`、`layout.<region>.review_number`、
  顶层 `review_number` 与 CLI `--review-number`；江苏、青藏高原、山东生效，德国不适用；
  未提供时不显示，`elements.review_number=false` 可关闭。
- 天地图：错误信息与 curl stderr 不再回显 `TIANDITU_TOKEN`；HTTP 查询显式设置超时；
  远端 `gb` 代码与 dataset 路径做格式/越界校验，拒绝路径逃逸。
- 作业：`get_job_status` 改用 SQLite `mode=ro` 只读连接，不创建数据库、不执行恢复；
  `cancel_job` 在作业库不存在时返回 `not_found`。
- 安全：下载重定向逐跳校验 HTTPS；缓存元数据校验 SHA-256 格式；manifest 图层/checksum
  路径限制在 dataset 目录内；导出拒绝符号链接输出与未授权 sidecar 覆盖；许可证据不完整
  或与名称映射冲突时按未知处理并阻断。
- 发布工作流：`uv build` 会在 `dist/` 写入 `.gitignore`，原 `files: dist/*` 会把它作为
  `default.gitignore` 资产上传；改为只上传 `*.whl` 与 `*.tar.gz`，并删除 v0.6.0 的误传资产。

## [0.6.0] - 2026-12-05

公开发布工程：MIT 许可、多端适配、精度证据、agent 部署文档与真实图像 README。

### Added

- 公开发布：MIT 许可证与 ADR-003；`THIRD_PARTY_NOTICES.md` 区分代码、依赖与数据许可。
- 多端适配：中文字体候选覆盖 macOS/Windows/Linux，支持 `--font` 与
  `GEOBOUNDARY_MAP_FONT`；Windows 后台作业改用 `DETACHED_PROCESS`；CI 矩阵覆盖
  Ubuntu/macOS/Windows × Python 3.12/3.13。
- 发布门禁：`scripts/check_artifacts.py` 跨平台校验 wheel/sdist 不含数据集与测试；
  `matplotlib` 加入 dev 依赖，修复干净环境无法运行渲染测试的问题。
- 文档与样例：`docs/requirements.md`、`docs/precision.md`、
  `docs/agent-deployment.md`、`docs/agent-protocol.md`、`AGENTS.md`、
  `agents/system-prompt.md`、`docs/images/` 真实地图图片。
- 天地图官方行政区划源 `tianditu`：CLI / MCP / SDK 接入，需 `TIANDITU_TOKEN`；用系统
  `curl` 传输绕过 WAF，token 不写入 manifest；CGCS2000 与 WGS84 差异 <1 m。
- 几何精度画像 `processing.precision` 与质量检查 `geometry.precision`：记录顶点数、
  平均段长、最长段、面积与最粗要素；最粗要素平均边长 > 5 km 触发 WARN。
- 绘图脚本新增 `--jiangsu-shp` / `--jiangsu-city-shp`；江苏边界优先本地官方 SHP、
  天地图官方，其次 Natural Earth 10m，最后 geoBoundaries。
- `tests/live/test_live_wkls.py`：真实 wkls/Overture 区域解析与多边形获取的 live 验证。
- `tests/unit/test_precision_tianditu.py` 覆盖自定义投影与字符串索引；`test_map_render_layers.py`
  增加坏缓存、截断 OSM 缓存与双文件名来源注记的回归断言。
- 青藏高原图整改：国界/省界改用阿里云 DataV 行政区划（源自高德开放平台，含藏南、
  台湾与南海诸岛；支持 `maps/data/china_boundary/provinces.geojson` 本地官方数据离线
  替换），位置示意图附"南海诸岛"附图；补 1000 m 间隔等高线、8 座山峰峰顶高程、
  Natural Earth 冰川、按行政级别分级的城镇符号、数字比例尺，以及审图号字段
  `review_number`（提供时标注，未提供不显示）。

### Fixed

- Windows CI：跳过依赖 `os.geteuid` 的 chmod 读保护测试；示例子进程统一 UTF-8 编解码；
  技能路径断言归一化。三平台 6 个 job 全部通过（run `47501051044`）。
- 干净环境初始化：`uv sync --locked` 会删除未声明的 matplotlib，导致渲染测试导入失败；
  已把 matplotlib 加入 dev 依赖并更新 `uv.lock`；版本断言改为读取 `geoboundary.__version__`。
- 青藏高原图国界不再使用 Natural Earth（按麦克马洪线绘制、缺失藏南约 9 万 km²）：
  94.6°E 处南界由 29.32°N 修正至 27.63°N，插图中国轮廓同步修复并补九段线、台湾；
  删除"不代表主权立场"免责声明；省界由 geoBoundaries 换为与国界同源的 DataV 数据；
  噶尔点位改用狮泉河镇坐标（80.10°E, 32.50°N）；线型层级改为国界 > 省界 > 高原范围；
  来源注记注明 308 万/254 万两种高原范围口径与 EGM96 高程基准。
- 江苏省界默认使用 geoBoundaries CHN ADM1（上游约 110 顶点、平均段长 20 km、面积
  97,815 km²，simplified 与 full 几乎相同）；现改用官方源并记录精度，不再把
  variant=full 当作精度修复。
- 地图渲染统一规则：河流/湖泊裁剪到区域边界（江苏按省界、青藏高原 15 km 缓冲），
  不再越界形成“第二套边界线”；行政区边界已含海岸线时不再叠加异源 Natural Earth
  海岸线；城市注记按点位自动避让，并同时避开河流与已有注记。江苏图取消省界外
  白底渐隐，补充黄淮/江淮/里下河/沿江/太湖平原、宁镇/茅山/宜溧/云台山地貌注记，
  以及黄海、邻省、长江/淮河注记与邻省界。Natural Earth 10m 长江要素止于镇江，
  下游改用 OpenStreetMap（ODbL）补齐并缓存；江苏城市点用官方地级市面校正。新增
  `tests/unit/test_map_render_layers.py` 覆盖裁剪、点位校正与标注避让。
- 几何精度：自定义投影（`to_epsg()` 为 None）按 `is_geographic` 重投影，避免 NaN 段长被
  质量门禁当作通过；GeoParquet 的字符串索引不再因 `int(index)` 崩溃。
- 天地图缓存：metadata 非字典或 boundary 为空时视为无效缓存并回退，不再中止整幅制图。
- OSM 水系：淮河缓存要求覆盖注记经度；裁剪后为空则隐藏注记与 OSM 署名；长江注记按
  实际绘制隐藏；OSM 署名写入 `map_metadata.json` 不再依赖 source_note 开关。
- 江苏图注记：云台山移至山体、宁镇山脉/宜溧山地避开地级市界；来源注记按实际来源
  写明（城镇坐标内置并经地级市面校正、邻省界 geoBoundaries）；邻省界掩膜注释改为
  50 km 及依据；删除未使用的 Natural Earth 海岸线配置。
- 文档一致性：CLI/MCP 的 `region_ref` 说明、source-selection 层级、本地 SHP 导出说明、
  maps README 图层清单与实现对齐。
- CI 触发条件：`.github/workflows/ci.yml` 改为监听所有分支，修复默认分支
  `claude/cranky-nash-5d1c91` 上 push 不触发 Actions 的问题。
- `live-sources` 工作流增加 30 分钟 job 超时，避免外部数据源挂起时无限等待。
- `release` 工作流增加 30 分钟 job 超时，并通过一次文件变更让 GitHub 重新索引，
  恢复 tag 发布链路（此前与 ci/live 一样未被注册）。

### Notes

- 2026-12-05 收尾 M6 两条 MINOR finding：GitHub Actions 真实运行两次成功
  （3.12/3.13 全步骤）；`live-sources` 三个 live 测试全过，含 wkls 实时几何。
  M6 判定仍为 PASS，证据见 `docs/architecture/evidence/m6-github-actions.txt`
  与 `m6-wkls-live.txt`。
- 0.6.0 发布准备：本地 `uv sync --locked --dev --extra quality` 后 318 项测试通过、
  mypy 与 ruff 通过、wheel/sdist 产物门禁通过；三平台 CI 与 release 结果以
  GitHub Actions 记录为准。精度实测与合规证据见 `docs/precision.md`。

## [0.5.0] - 2026-12-04

M5（生态与发布）：在不扩大核心的前提下提供人类与科研生态入口。

### Added

- 薄 Python SDK：围绕同一 core 暴露 `GeoBoundary`、`BoundaryDataset`、`Region`、
  `QualityReport`、`DatasetManifest`；同步调用为主，必要时提供异步入口。
- Typer CLI：`fetch / job / plan / validate / inspect / export / providers / sources / cache`
  子命令，支持 `--json` 输出与可供自动化使用的退出码；后台作业用 `job --wait/--cancel` 查询或取消。
- 科研可视化 handoff 示例：Cartopy `add_geometries`、GeoPandas `.plot()`、PyGMT 文件交接；
  绘图库只作为示例依赖，不进入运行时依赖。
- `scientific-export` Skill：科研交付与复现流程，要求同时保留 `manifest.json`、
  `lockfile.json`、`*.license.json` 与质量证据，逐条披露跨源差异、缺失单元和 `not_run`。
- 发布门禁：CI 在 lint、类型检查、测试、schema 一致性、Skill 引用检查与依赖许可审计之外，
  新增构建产物检查，拒绝包含 `*.geojson` / `*.gpkg` / `*.parquet` 数据集或 `tests/` 的
  wheel/sdist。
- 发布元数据：`CHANGELOG.md`、`THIRD_PARTY_NOTICES.md`（第三方组件许可与项目自身许可状态）。

### Changed

- 发布打包策略：发行包只包含代码、schema、Skills 与文档，不包含运行时边界数据集或
  `tests/`；数据在运行时获取，并在每个 dataset 中保留许可与 provenance。
- 依赖许可审计保持直接依赖白名单模式；新增运行时或可选依赖必须同步更新
  `scripts/license_audit.py` 与 `THIRD_PARTY_NOTICES.md`。

### Notes

- M5 的 SDK、CLI 与可视化示例都是同一 core 的薄封装；不新增自建 catalog、GIS 引擎、
  绘图库或 Web 应用。
- 真实数据下载仍不在默认 CI 路径中；live 测试保持单独的工作流。
- M6 生产加固验收 **PASS**：真实网络 3 项 226.12s、1k/5k 单元基准、101 项
  e2e/作业/安全回归、CLI/MCP 文档一致性 0 缺失，见
  `docs/architecture/m6-verification.md`。
- 打包问题已解决（2026-12-04）：hatchling 默认把 `tests/` 及其 fixture GeoJSON/ZIP 收入
  sdist，新增的产物门禁因此失败；已在 `[tool.hatch.build.targets.sdist]` 中显式排除
  `tests/` 与数据集文件，0.5.0 wheel/sdist 门禁通过（见 `m5-verification.md`）。

## [0.4.0] - 2026-12-04

M3（质量与可复现）与 M4（Agent 表面）。验收结论 **PASS**：真实 CGAZ 下载与真实跨源
对比已在同日补做；wkls 实时几何获取仍为 `NOT_RUN`。

### Added

- GeoQC 全量适配：优先文件级 `geoqc.audit_dataset`，回退内存级 `audit_geodataframe`；
  保留 `schema_version`、issue `fingerprint`、`severity`、`repair_risk`、`quality_score` 与
  `category_scores`。GeoQC 未配置规则的 `skipped` 检查映射为 `insufficient_evidence`，
  不折算为 `passed`。
- 跨源逐单元对比：`iso+name` → 去重音/行政后缀的 `name` → 几何包含三种匹配；先重投影到
  `EPSG:6933`，逐单元输出 IoU、对称差面积、Hausdorff 距离与质心距离，并标明左右来源。
- 覆盖完整性：`missing / extra / geometry_mismatches`；只有 `expected_count` 时明确
  “无法定位具体缺失单元”，数量一致也保持 `insufficient_evidence`。
- Manifest + lockfile 与离线重放：固定 manifest 哈希、逐文件 sha256/size、来源
  release/snapshot/URL、参数与工具版本；检测字节篡改、空白篡改、路径逃逸、空 lockfile、
  伪造来源字段与不可读文件；缺 lockfile 时为 `insufficient_evidence`。
- 几何修复记录：`processing.geometry.repairs` 保留原/修复后哈希、方法、面积差与几何类型
  变化，并回读到质量报告。
- 异步作业：SQLite WAL 作业库，状态 `queued / running / succeeded / failed / cancelled`，
  线程池执行、进度上报、协作式取消与进程重启恢复；遗留 `running` 标记
  `failed / interrupted`，不伪装成功。
- MCP 作业工具：`get_job_status`、`cancel_job`；`fetch_boundary(background=true)` 与 CGAZ
  恒走 job，返回 `job_id`，所有工具增加 `internal_error` 结构化兜底。
- CGAZ 适配器：ADM0–ADM2 单文件异步获取与统一 GeoJSON 输出；复合许可不宣称单一许可，
  权限标志为 `None`，导出默认阻断。
- 安全 I/O：HTTPS 强制、流式大小上限、显式超时、429/5xx/超时有界重试；解压前校验全部
  条目，拒绝绝对路径、盘符/UNC、`..`、重复、符号链接、加密、特殊文件、超限与异常压缩比，
  失败回滚已写文件。
- `docs/architecture/error-codes.md`：只把代码中真实存在的错误码标为已实现。
- `scripts/check_skills.py`：从真实 MCP server 读取工具与参数 schema，校验
  `skills/*/SKILL.md` 的引用，缺失项以 `file:line` 报错。
- 新增 schema：`comparison_report`、`coverage_report`、`replay_report`、`dataset_lock`、
  `quality_issue`、`repair_record`。

### Changed

- `validate_boundary` 新增 `reference_path`、`expected_units`、`expected_count`、`replay`、
  `name_column`、`id_column`、`target_crs`、`min_iou` 可选参数；旧调用行为不变。
- 同目录 lockfile 只在覆盖被验收文件时才自动重放，避免误用他人 lockfile。
- 混合许可导出生成义务并集（attribution、share-alike、修改说明），不静默合并来源。

### Notes

- 自动化证据：`203 passed, 2 skipped`（跳过项为默认关闭的 live 测试），`ruff` 与 `mypy`
  通过；`uv build --wheel` 产出 `geoboundary-0.4.0-py3-none-any.whl`（M3 验收记录为 77K）。
- 未验证：wkls 实时 `by_id(...).geojson()`。真实 CGAZ ADM0 下载（27.43s）与 CGAZ ADM1
  vs geoBoundaries SEN 的跨源对比（89.5s）已在 M3/M4 验收中执行，见
  `docs/architecture/m3-verification.md`、`m4-verification.md`。
- GeoQC 未配置 topology/attribute/spatial 规则时保持 `insufficient_evidence`，这是有意的
  “不冒充通过”。

## [0.3.0] - 2026-12-04

M2（区域解析与处理）。验收结论 **CONDITIONAL_PASS**：wkls 实时几何获取为 `NOT_RUN`。

### Added

- wkls 区域解析：国家/地区/县/地方多候选返回 `ambiguous`，不静默选择；支持用候选
  `path`（`wkls.by_id('<uuid>')`）继续获取几何；国家/地区代码使用精确匹配。
- 自然区域注册表：8 个 plateau / mountain_range / desert / drainage_basin / sea 条目，
  只返回策展定义、来源、版本与权威说明，不生成多边形或 bbox。
- OSM 适配器（可选 extra `osm`）：只接受多边形并记录 `admin_level`，拒绝 Point/centroid；
  同查询多候选且无 `osm_ref` 时返回 `ambiguous_region` 候选列表；兼容 osmnx MultiIndex。
- 反经线处理：`antimeridian.fix_geojson` 拆分跨 180° 环，仅在无效时调用
  `shapely.make_valid`；多部件不合并、空洞不填充，计数写入
  `processing.geometry`（`GeometryProfile`）。
- 新增 Skill：`boundary-quality`、`region-resolution`，并完善 `source-selection`。
- 新增 schema：`natural_region_registry`、`geometry_profile` 等，共 14 个。

### Changed

- `resolve_region` 合并 pycountry、geoBoundaries、wkls、OSM 与自然区域；限定词只匹配
  区域后缀，不把子串结果当作限定。
- source registry 增加 wkls、OSM 与自然区域条目。

### Notes

- 自动化证据：`99 passed, 2 skipped`，`ruff` 与 `mypy` 通过；`uv build --wheel` 产出
  `geoboundary-0.3.0-py3-none-any.whl`。
- 未验证：wkls 实时 `by_id(...).geojson()` 超过 10 分钟无返回，offline fake 测试覆盖了
  数据集、manifest 与许可路径。
- 新增依赖元数据：`pycountry` LGPL-2.1-only、`antimeridian` Apache-2.0（运行时）；
  `wkls` Apache-2.0（`overture` extra）、`osmnx` MIT（`osm` extra）。
- 实时 OSM Overpass 窄查询成功；宽查询超时属于外部限制。

## [0.2.0] - 2026-12-04

M1（获取与许可）。

### Added

- dataset 级 source registry（`sources.json` + schema + `geoboundary://sources` 资源）。
- Natural Earth v5.1.2 适配器：10m/50m/110m × ADM0/ADM1 固定 SHA-256，支持 `bbox` AOI
  裁剪；ADM1 10m 覆盖 251 个国家和地区。
- 许可账本与导出：逐条记录 `boundaryLicense / licenseSource / licenseDetail`；未知、`NA`
  或非标准许可默认阻断，`confirm_unknown_license=true` 才放行并保留警告；混合许可生成
  义务并集。
- 导出 GeoPackage、GeoParquet 与 GeoJSON，写 `<output>.license.json` sidecar；导出前校验
  manifest 与文件 SHA-256，篡改触发 `ChecksumError`。
- `source-selection` Skill 与 live 两源验收测试。
- 4 个 MCP 工具：`resolve_region`、`fetch_boundary`、`validate_boundary`、
  `export_boundary`。

### Changed

- `fetch_boundary` 增加 `source` 参数，分发到 geoBoundaries 或 Natural Earth；`variant`
  仅用于前者，`scale`/`bbox` 仅用于后者。

### Fixed

- 修正 pytest asyncio 配置与可选 GeoQC 的类型标注。

### Notes

- 自动化证据：`70 passed, 2 skipped`；`GEOBOUNDARY_LIVE=1` 真实两源获取与混合 GPKG
  导出 `1 passed`；`uv build --wheel` 产出 `geoboundary-0.2.0-py3-none-any.whl`。
- SEN ADM1 两源均为 14 要素；geoBoundaries CC BY 3.0 IGO，Natural Earth Public Domain。
- QGIS 图形界面读取未执行（`NOT_RUN`），已用 GeoPandas/pyogrio 回读验证 CRS、图层与属性。

## [0.1.0] - 2026-12-04

M0（组合层地基）：用最小垂直切片证明“Skills + MCP 组合层”可行。

### Added

- ADR-001（composition-first scope）与 ADR-002（MCP 工具预算）。
- Pydantic 结果契约：`BoundarySource`、`RegionCandidate`、`BoundaryRecord`、
  `LicenseEvidence`、`FetchProvenance`、`QualityReport`、`DatasetManifest`。
- geoBoundaries 适配器：catalog 缓存与过滤、逐条 metadata、`sha256` /
  `X-Content-SHA256` 校验、逐条许可捕获、`feature_count` 与 `admUnitCount` 断言。
- 3 个 MCP 工具：`resolve_region`、`fetch_boundary`、`validate_boundary`；大几何只返回
  路径、要素数、bbox 与摘要。
- `geoboundary-workflow` Skill（最小版）。
- 离线 fixture：SEN ADM1（14 要素）、CHN ADM1（34）、FRA ADM2（96）与契约测试。
- `scripts/generate_schemas.py` 与初始 JSON Schema。
