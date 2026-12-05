# 开发日志：2026-12-05 公开发布

本文件记录 0.6.0 公开发布的实际操作、修复与验证证据，便于复核；不替代
[requirements.md](requirements.md)、[precision.md](precision.md) 与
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

## 初始化与修复

| 问题 | 证据 | 修复 |
|---|---|---|
| 基线测试没有真正运行 | `uv run pytest` 报 `ModuleNotFoundError: geoboundary`，退出码被 `tail` 掩盖 | 按 CI 方式 `uv sync --locked --dev --extra quality` 后重跑 |
| 本地 venv 迁移后 pytest shebang 指向旧目录 | `head -1 .venv/bin/pytest` 指向 `/Users/apple/Desktop/GeoBoundary/...` | 删除 `.venv` 并重建；文档记录 |
| `uv sync` 删除了未声明的 matplotlib | 渲染测试 `test_map_render_layers.py` 无法导入 | 将 `matplotlib>=3.9,<4` 加入 `dependency-groups.dev`，更新 `uv.lock` |
| macOS `UF_HIDDEN` 使 editable `.pth` 被 Python 3.13 跳过 | `ls -lO` 显示 `hidden`；`site.addpackage` 跳过隐藏文件 | `chflags nohidden` / 重命名 `.pth`；写入 `docs/troubleshooting.md` |
| 版本断言写死 0.5.0 | 升级 0.6.0 后 `test_version_exit_0` 失败 | 改为读取 `geoboundary.__version__` |
| CI/release 的 heredoc 在 Windows 不可用 | `python - <<'PY'` 依赖 POSIX shell | 抽出 `scripts/check_artifacts.py`，三平台调用 |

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
| `uv build` + `check_artifacts.py` | PASS（wheel 127,276 B；sdist 1,422,139 B；不含数据集/测试） |
| `scripts/report_precision.py` | PASS（5 个数据集，见上表） |

## 远端发布

| 步骤 | 状态 |
|---|---|
| 推送 `main` | NOT_RUN |
| 三平台 CI（Ubuntu/macOS/Windows × 3.12/3.13） | NOT_RUN |
| `v0.6.0` annotated tag | NOT_RUN |
| GitHub Release（wheel/sdist） | NOT_RUN |
| 仓库转 public、默认分支 `main` | NOT_RUN |

> 本文件的“NOT_RUN”在对应步骤完成后更新；不得预先写成通过。
