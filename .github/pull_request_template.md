## 改动

说明做了什么与为什么。

## 证据

- [ ] `uv run ruff check .`
- [ ] `uv run mypy src`
- [ ] `uv run pytest -q -rs`
- [ ] `uv run python scripts/check_schemas.py`
- [ ] `uv run python scripts/check_skills.py`
- [ ] `uv run python scripts/license_audit.py`
- [ ] `uv build && uv run python scripts/check_artifacts.py dist`

未运行的检查请写明 `NOT_RUN` 与原因，不要勾选。

## 数据与许可

- [ ] 未提交运行时数据集、`maps/data/`、`maps/out/`、`.venv/` 或密钥
- [ ] 新增依赖已同步 `scripts/license_audit.py` 与 `THIRD_PARTY_NOTICES.md`
- [ ] 新增数据源已记录许可、署名义务与版本

## 合规

- [ ] 中国国界未使用 Natural Earth
- [ ] 涉及公开图件时已说明审图号状态（未送审不得标为官方）
