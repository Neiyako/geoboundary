# AGENTS.md

本文件面向在本仓库工作的编码 agent。先读 `README.md`、`docs/requirements.md` 与
`docs/precision.md`，再改代码。

## 项目边界

GeoBoundary 是边界数据组合层：区域解析、边界获取、质量验证、许可门禁与导出。不要把它扩展成
GIS 引擎、数据 catalog、绘图平台或 Web 应用；不要引入 3D 渲染。

## 环境

- Python 3.12+；依赖用 `uv` 管理，禁止手改 `uv.lock`。
- 初始化：`uv sync --locked --dev --extra quality`
- 可选数据源：`--extra overture`（wkls）、`--extra osm`（osmnx）。
- 跨平台：Windows / macOS / Linux 都要能跑；路径用 `pathlib`，进程分离用
  `src/geoboundary/cli.py` 的 `_job_process_kwargs()`，不要写死 `/tmp`、`curl` 路径或 POSIX 信号。

## 必跑门禁

```bash
uv run ruff check .
uv run mypy src
uv run pytest -q -rs
uv run python scripts/check_schemas.py
uv run python scripts/check_skills.py
uv run python scripts/license_audit.py
uv build
uv run python scripts/check_artifacts.py dist
```

`NOT_RUN`、`CONDITIONAL_PASS` 不得写成 PASS；结论使用
`PASS / CONDITIONAL_PASS / FAIL / INSUFFICIENT_EVIDENCE / NOT_RUN`。

## 数据与许可

- 不把运行时数据集（`*.geojson`、`*.gpkg`、`*.parquet`）或 `maps/data/`、`maps/out/`
  提交进仓库；发行包也不得包含数据集或 `tests/`。
- 每个 dataset 必须保留 `manifest.json`、`lockfile.json`、`*.license.json` 与质量证据。
- 未知/`NA` 许可不默认允许；CGAZ 复合许可导出默认阻断；天地图需人工复核服务条款。
- 新增依赖必须同步 `scripts/license_audit.py` 白名单与 `THIRD_PARTY_NOTICES.md`。

## 地图合规

- 中国国界不得用 Natural Earth（按麦克马洪线绘制、缺失藏南）；用天地图、本地官方 SHP 或
  阿里云 DataV，并在公开前按《地图管理条例》送审、标注审图号。
- 制图脚本的中文字体按平台选择；新增平台字体时更新
  `scripts/render_multielement_maps.py` 的 `CJK_FONT_CANDIDATES` 与测试。
- 精度阈值 `MAX_MEAN_SEGMENT_KM = 5.0`；超过时报告 WARN，不得静默放行。

## 提交与发布

- 提交信息用 `type: summary`（如 `fix:`, `docs:`, `ci:`），一次提交只做一件事。
- 发布前更新 `CHANGELOG.md`、`pyproject.toml`、`src/geoboundary/__init__.py` 的版本号，
  跑完门禁再打 `v*` tag；release 工作流会构建 wheel/sdist 并发布。
- 不提交 `.DS_Store`、`.venv`、缓存目录、密钥或 token；`TIANDITU_TOKEN` 只从环境变量读取。
