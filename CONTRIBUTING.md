# 贡献指南

感谢参与 GeoBoundary。项目采用 MIT 许可；提交贡献即表示你同意以 MIT 许可发布你的贡献。

## 开发环境

```bash
git clone https://github.com/Neiyako/geoboundary.git
cd geoboundary
uv sync --locked --dev --extra quality
```

可选后端：

```bash
uv sync --locked --dev --extra quality --extra overture --extra osm
```

支持 Windows / macOS / Linux 与 Python 3.12 / 3.13。路径使用 `pathlib`；不要写死 `/tmp`、
POSIX 信号或平台专属字体路径。Windows 后台作业用 `DETACHED_PROCESS`，POSIX 用
`start_new_session`，统一走 `src/geoboundary/cli.py::_job_process_kwargs()`。

## 提交前检查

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

live 网络测试默认跳过；需要时：

```bash
GEOBOUNDARY_LIVE=1 uv run pytest -q -rs tests/live -m live
```

## 证据规则

- 结论只用 `PASS / CONDITIONAL_PASS / FAIL / INSUFFICIENT_EVIDENCE / NOT_RUN`；
- `NOT_RUN`、`INSUFFICIENT_EVIDENCE` 不得写成通过；
- 质量、精度、许可、跨源差异的改动必须在 `CHANGELOG.md` 或验收文档中给出可复现证据；
- 修复回归时先写失败测试，再改实现。

## 数据与许可

- 不提交运行时数据集、`maps/data/`、`maps/out/`、`.venv/`、缓存或密钥；
- 新增依赖必须同步 `scripts/license_audit.py` 白名单与 `THIRD_PARTY_NOTICES.md`；
- 新增数据源必须说明许可、署名义务、版本与校验方式；
- 中国国界不得使用 Natural Earth；公开图件需按《地图管理条例》送审并标注审图号。

## 提交与 PR

- 提交信息用 `type: summary`，如 `fix:`, `feat:`, `docs:`, `ci:`, `test:`；
- 一个 PR 做一件事；说明改动动机、证据与未完成项；
- PR 模板中的检查项逐条确认，不能勾选未运行的检查；
- 不强制 DCO；不要在 PR 中粘贴 token、私钥或私有数据。

## 发布流程（维护者）

1. 更新 `pyproject.toml` 与 `src/geoboundary/__init__.py` 版本号；
2. 更新 `CHANGELOG.md`，把 `Unreleased` 移入新版本；
3. 跑完整门禁并构建 wheel/sdist；
4. 提交后创建 annotated tag：`git tag -a vX.Y.Z -m "vX.Y.Z"`；
5. 推送 tag，release 工作流构建并发布 GitHub Release；
6. 在 `docs/requirements.md` 记录发布结论与证据。
