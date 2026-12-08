# 开发日志：公开发布

本文件记录 0.6.0（2026-12-05）与 0.7.0（2026-12-08）公开发布的实际操作、修复与验证证据，
便于复核；不替代 [requirements.md](requirements.md)、[precision.md](precision.md) 与
`docs/architecture/` 的里程碑验收。

## 起点

- 分支：`latest-remote`，基线提交 `ae84d22`（Tibetan Plateau 国界修复）
- 仓库：`Neiyako/geoboundary`，初始为 PRIVATE
- 版本：0.5.0；无 git tag；README 未使用真实渲染图；项目许可未定

## 目标

多端适配（Windows/macOS/Linux）、保存发布要求、确认精度、初始化与清晰开发痕迹、
MIT 许可与 CHANGELOG、真实图像 README、agent 部署提示词与协议、tag/release、推送并公开。

## 提交记录

| 提交 | 内容 |
|---|---|
| `3e6af70` | 跨平台：中文字体候选、Windows `DETACHED_PROCESS`、三平台 CI、产物门禁、matplotlib dev 依赖 |
| `b21074e` | MIT 许可、ADR-003、第三方依赖与数据许可分离 |
| `e2faaf8` | 发布要求、精度证据、`report_precision.py`、本地环境故障排查 |
| `fef4ea8` | `AGENTS.md`、agent 系统提示词、部署指南、运行时协议、贡献/安全/引用与模板 |
| `148666e` | 真实地图 README、四张样例图、0.6.0 CHANGELOG |
| `5a900fd` | Windows CI 修复：跳过依赖 `os.geteuid` 的 chmod 测试 |
| `a48c2cc` | Windows CI 修复：示例子进程 UTF-8、技能路径分隔符归一化 |
| `8ffd166` | Windows CI 修复：父进程按 UTF-8 解码子进程输出 |
| `be7b610` | 记录三平台 CI 结果（run `47501051044`，6/6） |
| `1c92448` | 记录 public release；release 资产收紧为 wheel/sdist |

## 初始化与修复

| 问题 | 证据 | 修复 |
|---|---|---|
| 基线测试没有真正运行 | `uv run pytest` 报 `ModuleNotFoundError: geoboundary`，退出码被 `tail` 掩盖 | 按 CI 方式 `uv sync --locked --dev --extra quality` 后重跑 |
| 本地 venv 迁移后 pytest shebang 指向旧目录 | `head -1 .venv/bin/pytest` 指向 `/Users/apple/Desktop/GeoBoundary/...` | 删除 `.venv` 并重建；文档记录 |
| `uv sync` 删除了未声明的 matplotlib | 渲染测试 `test_map_render_layers.py` 无法导入 | 将 `matplotlib>=3.9,<4` 加入 `dependency-groups.dev`，更新 `uv.lock` |
| macOS `UF_HIDDEN` 使 editable `.pth` 被 Python 3.13 跳过 | `ls -lO` 显示 `hidden`；`site.addpackage` 跳过隐藏文件 | `chflags nohidden` / 重命名 `.pth`；写入 `docs/troubleshooting.md` |
| 版本断言写死 0.5.0 | 升级 0.6.0 后 `test_version_exit_0` 失败 | 改为读取 `geoboundary.__version__` |
| CI/release 的 heredoc 在 Windows 不可用 | `python - <<'PY'` 依赖 POSIX shell | 抽出 `scripts/check_artifacts.py`，三平台调用 |

## 远端 CI 失败与修复

| 运行 | 失败 | 修复 |
|---|---|---|
| `47500659946` | Windows 收集阶段 `os.geteuid()` AttributeError | `5a900fd`：Windows 跳过 chmod 读保护测试 |
| `47500818635` | Windows 4 failed：3 个示例子进程 `UnicodeEncodeError`，1 个技能路径分隔符断言 | `a48c2cc`、`8ffd166`：子进程 UTF-8 编解码、路径归一化 |
| `47501051044` | 无；Ubuntu/macOS/Windows × 3.12/3.13 共 6/6 通过 | — |

## 精度实测

数据日期 2026-12-05；完整 JSON 见
[`architecture/evidence/precision-2026-12-05.json`](architecture/evidence/precision-2026-12-05.json)。

| 数据 | 顶点 | 平均段长 km | 最粗要素平均段长 km | 无效几何 | 结论 |
|---|---:|---:|---:|---:|---|
| geoBoundaries CHN ADM1 | 5,720 | 17.083 | 26.526 | 0 | FAIL（过粗） |
| 阿里云 DataV 中国省级 | 24,738 | 5.336 | 9.041 | 20 | CONDITIONAL_PASS |
| Natural Earth 10m CHN ADM1 | 53,266 | 2.192 | 4.028 | 0 | 精度 PASS，国界合规 FAIL |
| Natural Earth 10m DEU ADM1 | 14,445 | 1.088 | 1.633 | 0 | PASS |
| OSM 山东地级市 | 76,310 | 0.199 | 1.196 | 0 | PASS |

国界合规：DataV 在 94.6°E 最南纬度 27.626°N，包含藏南与台湾，含 `100000_JD` 九段线；
Natural Earth 为 29.317°N，不含藏南。结论与限制见 [precision.md](precision.md)。

## 本地门禁（2026-12-05，macOS）

| 检查 | 结果 |
|---|---|
| `uv run ruff check .` | PASS |
| `uv run mypy src` | PASS（31 files） |
| `uv run pytest -q -rs` | PASS（318 passed, 5 skipped；live 与 cartopy 跳过） |
| `scripts/check_schemas.py` | PASS（26 schemas） |
| `scripts/check_skills.py` | PASS（5 skills, 10 calls, 6 tools） |
| `scripts/license_audit.py` | PASS（14 packages） |
| `uv build` + `check_artifacts.py` | PASS（本地 wheel 127,276 B；sdist 1,422,139 B；不含数据集/测试） |
| `scripts/report_precision.py` | PASS（5 个数据集，见上表） |
| 公开 release 下载校验 | PASS（wheel 124K、sdist 1.4M；wheel 含 `dist-info/licenses/LICENSE`；sdist 含 docs；无 `default.gitignore`） |

## 远端发布

| 步骤 | 状态 |
|---|---|
| 推送 `main` | PASS（`latest-remote` → `origin/main`，最终 `1c92448`） |
| 三平台 CI（Ubuntu/macOS/Windows × 3.12/3.13） | PASS（run `47501051044` 与最终 `47501535142`，均 6/6） |
| `v0.6.0` annotated tag | PASS（tag `v0.6.0`，指向 `be7b610`） |
| GitHub Release（wheel/sdist） | PASS（run `47501250156`；<https://github.com/Neiyako/geoboundary/releases/tag/v0.6.0>） |
| 仓库转 public、默认分支 `main` | PASS（2026-12-05；visibility PUBLIC，default branch `main`，GitHub 识别 MIT） |

## 发布后修正

- 旧远端分支 `claude/cranky-nash-5d1c91`（`ae84d22`）已删除；该提交已包含在 `main`，
  远端现只保留 `main`。本地 worktrees 与 tag 未动。
- `uv build` 会在 `dist/` 写入内容为 `*` 的 `.gitignore`；release 工作流原用
  `files: dist/*`，把它作为 `default.gitignore` 资产上传。已从 v0.6.0 release 删除该资产，
  并把工作流改为只上传 `dist/*.whl` 与 `dist/*.tar.gz`。
- `tests/fixtures/geoboundaries/catalog.json` 中的 `osm-boundaries` `apiKey` 是上游公开
  catalog 字段，不是本项目凭据；测试不调用该 URL，已在 fixture README 注明。


## 0.7.0 发布（2026-12-08）

### 起点

- 分支：`latest-remote` → `origin/main`，基线 `7933194`；v0.6.0 之后 9 个未发布提交
- 内容：V3 拓扑验证、精度感知简化、精度基准、MCP 工具注解、导出/许可/作业加固

### 提交

| 提交 | 内容 |
|---|---|
| `eb64020` | `chore: release v0.7.0`：版本号、CHANGELOG 0.7.0、README 目录/适用场景、llms.txt/CITATION、仓库 description/topics |

### 本地门禁（2026-12-08，macOS，Python 3.13.13）

| 检查 | 结果 |
|---|---|
| `uv run ruff check .` | PASS |
| `uv run mypy src` | PASS（34 source files） |
| `uv run pytest -q -rs` | PASS（420 passed, 5 skipped；live 与 cartopy 跳过） |
| `scripts/check_schemas.py` | PASS（30 schemas） |
| `scripts/check_skills.py` | PASS（5 skills, 10 calls, 6 tools） |
| `scripts/check_secrets.py` | PASS（216 tracked text files） |
| `scripts/check_mcp_surface.py` | PASS（6 tools） |
| `scripts/license_audit.py` | PASS（12 packages）；wkls/osmnx 未安装，NOT_RUN |
| `uv build` + `check_artifacts.py` | PASS（wheel 157,149 B；sdist 1,478,755 B；不含数据集/测试） |

### 远端发布

| 步骤 | 状态 |
|---|---|
| 推送 `main` | PASS（`7933194..eb64020`） |
| `v0.7.0` annotated tag | PASS（指向 `eb64020`） |
| release 工作流 | PASS（run `48075748585`） |
| GitHub Release（wheel/sdist） | PASS（<https://github.com/Neiyako/geoboundary/releases/tag/v0.7.0>；资产 157,149 B / 1,478,755 B） |
| release 资产下载复验 | PASS（`check_artifacts.py` 通过，无数据集/测试） |
| 三平台 CI | PASS（run `48075739080`；首次 macOS 3.13 因 arm64 runner 容量排队 15 分钟被平台取消，`gh run rerun --failed` 后 6/6 matrix + audit 全部通过） |

### 已知限制

- V3 验收为 CONDITIONAL_PASS：真实参考数据的绝对精度基准、live 网络测试为 NOT_RUN，
  见 [architecture/v3-verification.md](architecture/v3-verification.md)。
- 项目仍未发布到 PyPI，发布包只随 GitHub Release 分发。

## 0.7.1 发布（2026-12-08）

### 起因

0.7.0 的 CI 在 Windows 3.12 上暴露并发缓存缺陷：同一 URL 的并发获取同时对内容寻址
目标执行 `os.replace`，Windows 上目标被杀毒软件或另一线程短暂占用时抛
`PermissionError(13, 'Access is denied')`。该测试在此前运行中已间歇失败两次。

### 提交

| 提交 | 内容 |
|---|---|
| `964c00b` | `fix: tolerate concurrent cache replace on Windows`：目标已存在且哈希一致时视为写入成功，新增回归测试 |
| `65a3af0` | `chore: release v0.7.1`：版本号、CHANGELOG、文档版本引用 |
| `94139d9` | `ci: pin macOS jobs to Intel runners`：`macos-latest`（arm64）连续两次排队 15 分钟被取消，改为 `macos-15-intel` |

### 本地门禁（2026-12-08，macOS，Python 3.13.13）

| 检查 | 结果 |
|---|---|
| `uv run ruff check .` | PASS |
| `uv run mypy src` | PASS（34 source files） |
| `uv run pytest -q -rs` | PASS（421 passed, 5 skipped；含新增缓存并发回归测试） |
| `scripts/check_schemas.py` | PASS（30 schemas） |
| `scripts/check_skills.py` | PASS（5 skills, 10 calls, 6 tools） |
| `scripts/check_secrets.py` | PASS（216 tracked text files） |
| `scripts/check_mcp_surface.py` | PASS（6 tools） |
| `scripts/license_audit.py` | PASS（12 packages）；wkls/osmnx 未安装，NOT_RUN |
| `uv build` + `check_artifacts.py` | PASS（wheel 157,411 B；sdist 1,479,712 B；不含数据集/测试） |

### 远端发布

| 步骤 | 状态 |
|---|---|
| 推送 `main` | PASS（`a9bb919..65a3af0`；代理端口 65532 不可用时用单次 `-c http.proxy=` 直连，未改全局配置） |
| `v0.7.1` annotated tag | PASS（指向 `65a3af0`） |
| release 工作流 | PASS（run `48083378850`） |
| GitHub Release（wheel/sdist） | PASS（<https://github.com/Neiyako/geoboundary/releases/tag/v0.7.1>；资产 157,411 B / 1,479,712 B） |
| release 资产下载复验 | PASS（`check_artifacts.py` 通过） |
| 三平台 CI | PASS（run `48090007202`；macOS Intel、Ubuntu、Windows × 3.12/3.13 共 6/6，audit 通过） |

### 已知限制

- run `48083367976` 中两个 macOS arm64 job 均未分配到 runner，排队 15 分钟后被
  GitHub 取消；已固定 `macos-15-intel` 规避，后续可评估恢复 arm64。
- V3 验收仍为 CONDITIONAL_PASS，未执行项见 0.7.0 节与
  [architecture/v3-verification.md](architecture/v3-verification.md)。

> 本文件的“NOT_RUN”在对应步骤完成后更新；不得预先写成通过。
