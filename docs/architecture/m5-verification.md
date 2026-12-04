# M5 验收记录（SDK、CLI、示例与发布）

> 日期：2026-12-04 · 结论：**CONDITIONAL_PASS**（本地全部门禁通过；GitHub Actions 实跑与
> Cartopy/PyGMT 渲染未执行，见 §4）
> 依据：`docs/research/recommended-roadmap.md` §6 与里程碑表 M5
> （示例可运行；CI 全绿；无数据打包；许可审计通过）。
> 判定文件：`docs/architecture/m5-verdict.json`（`verify_verdict.py` rc=0）。

## 1. 自动化检查

证据文件：`docs/architecture/evidence/m5-gates.txt`。

| 命令 | 结果 |
|---|---|
| `PYTHONPATH=src uv run pytest -q -rs` | `280 passed, 5 skipped, 1 warning` |
| `uv run ruff check .` | `All checks passed!` |
| `uv run mypy src` | `Success: no issues found in 29 source files` |
| `uv run python scripts/check_schemas.py` | `schema check passed (26 schemas)` |
| `uv run python scripts/check_skills.py` | `OK: 5 skill file(s), 9 tool call(s), 6 registered tool(s)` |
| `uv run python scripts/license_audit.py` | `license audit passed (14 packages)` |

跳过项：3 个 live 网络测试（`GEOBOUNDARY_LIVE=1` 才运行）、2 个示例渲染测试
（未安装 `matplotlib`）。

## 2. 交付项

### 2.1 Python SDK（`src/geoboundary/sdk.py`）

- `GeoBoundary` 同步接口：`resolve` / `fetch` / `validate` / `export` / `close`；
  异步接口：`aresolve` / `afetch` / `avalidate` / `aexport`（`asyncio.to_thread`）。
- `BoundaryDataset` 包装 `FetchResult`，`Region` 包装解析候选。
- 只薄封装 core：验收与导出仍调用 `assess_dataset` / `export_boundary`，不复制判定。
- 可注入 adapter；`close()` 只关闭 SDK 自己创建的 adapter。
- `tests/unit/test_sdk.py` 18 项通过（离线注入 adapter / MockTransport）。

### 2.2 CLI（`src/geoboundary/cli.py`）

- 命令：`fetch`、`job`、`plan`、`validate`、`inspect`、`export`、`providers`、
  `sources`、`cache`；隐藏 `_run-job` 仅供后台子进程调用。
- 退出码：`0` 成功、`1` 结构化错误、`2` 用法错误、`3` 区域歧义。
- `fetch --background` / CGAZ 返回 `job_id`，用 `geoboundary job <id> [--wait N]`
  查询、`--cancel` 取消；作业由独立子进程执行，共用 `GEOBOUNDARY_HOME/jobs.sqlite3`。
- `tests/unit/test_cli.py` 37 项通过（含 job 查询、取消、未知 id、`--wait` 到终态）。

### 2.3 示例（`examples/`）

- `geopandas_plot.py`：GeoPandas + matplotlib 出图（依赖缺失时给出安装提示）。
- `cartopy_plot.py`：Cartopy 投影出图。
- `pygmt_handoff.py`：不导入 PyGMT，只写 handoff 文件与脚本。
- `tests/unit/test_examples.py`：6 通过、2 跳过；已验证三个脚本可导入、默认参数可解析、
  pygmt handoff 能写出 GeoJSON/GPKG 与脚本；实际 matplotlib/cartopy 渲染未执行。

### 2.4 发布产物

证据文件：`docs/architecture/evidence/m5-artifacts.txt`、`m5-wheel-install.txt`。

| 产物 | 大小 | 成员数 | 门禁 |
|---|---|---|---|
| `geoboundary-0.5.0-py3-none-any.whl` | 115,440 B | 35 | 无 tests/、无数据集 |
| `geoboundary-0.5.0.tar.gz` | 235,783 B | 113 | 无 tests/、无数据集 |

- `[tool.hatch.build.targets.sdist]` 显式 include 源码/文档/示例/脚本/schema/skills，
  exclude `/tests`、`/benchmarks` 与 `*.geojson|gpkg|parquet`。
- 隔离环境安装 wheel：`Installed 51 packages in 111ms`，`geoboundary --version` 输出
  `geoboundary 0.5.0`。
- `.github/workflows/ci.yml` 与 `release.yml` 均含同一产物门禁；`live.yml` 单独跑 live。

### 2.5 文档

- `docs/quickstart.md`、`cli.md`、`api.md`、`mcp.md`、`sources.md`、`skills.md`、
  `reproducibility.md`、`troubleshooting.md` 与当前代码表面交叉核对；
  `docs/cli.md` 列出 CLI 明确未暴露的选项，`docs/api.md` 记录 SDK 完整接口。
- 26 个 JSON Schema 由 `scripts/check_schemas.py` 与 Pydantic 模型对齐。
- 5 个 Skill 的工具与参数引用由 `scripts/check_skills.py` 从真实 MCP server 校验。

## 3. 验收项对照

| 里程碑门槛 | 证据 | 结论 |
|---|---|---|
| 示例可运行 | 导入/参数/handoff 测试通过；matplotlib 渲染测试跳过 | `CONDITIONAL_PASS` |
| CI 全绿 | 本地执行 CI 全部命令通过；GitHub Actions 未触发 | `NOT_RUN` |
| 无数据打包 | wheel/sdist 门禁脚本 rc=0 | `PASS` |
| 许可审计通过 | `license audit passed (14 packages)` | `PASS` |
| SDK/CLI 可用 | 18 + 37 项测试通过；隔离安装可启动 | `PASS` |

## 4. 限制与未验证

| 项 | 状态 | 说明 |
|---|---|---|
| GitHub Actions 实跑 | `NOT_RUN` | 未 push/未在 GitHub 触发；本地执行了 workflow 中的同一组命令 |
| Cartopy/PyGMT 渲染 | `NOT_RUN` | 运行环境未安装 `cartopy`/`pygmt`；仅验证 handoff 与导入 |
| CLI 高级选项 | `NOT_SUPPORTED` | `--target-crs`、`--min-iou`、`--name-column`、`--admin-level` 等未暴露，文档已注明走 MCP/SDK |
| sdist 含测试 | `NOT_SUPPORTED` | 按发布门禁主动排除 `tests/`；需要测试请用源码仓库 |

## 5. 结论

M5 的 SDK、CLI、示例骨架、文档与发布产物均有可复现证据；产物不含测试与数据，许可审计与
全部本地门禁通过。GitHub Actions 实跑与 Cartopy/PyGMT 渲染属于未执行项，按证据规则不能
计入通过，因此结论为 **CONDITIONAL_PASS**，不阻塞 M6 的真实数据与可靠性验收。
