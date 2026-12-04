# M1 验收记录（获取、注册表与许可）

> 日期：2026-12-04 · 结论：**PASS**（QGIS 图形界面为 `NOT_RUN`，见 §4）

## 1. 自动化检查

| 命令 | 结果 |
|---|---|
| `uv run pytest -q -rs` | `70 passed, 2 skipped`；跳过项为 GeoQC 可选依赖与默认跳过的 live 测试 |
| `GEOBOUNDARY_LIVE=1 uv run pytest tests/live -q` | `1 passed`（真实两源获取 + 混合 GPKG 导出） |
| `uv run ruff check .` | `All checks passed!` |
| `uv run mypy src` | `Success: no issues found in 15 source files` |
| `uv build --wheel` | `geoboundary-0.2.0-py3-none-any.whl` 含 `geoboundary/data/sources.json` |

## 2. 真实两源获取（2026-12-04）

同一区域 SEN ADM1：

| 数据源 | 要素数 | admUnitCount | 许可 | 版本/哈希 |
|---|---:|---:|---|---|
| geoBoundaries | 14 | 14 | CC BY 3.0 IGO | snapshot 记录于 manifest；源文件 SHA-256 `7e41bc5191c065dbeda871da3d3417fbb177e4e70621acbd4b33904fdee77e9a` |
| Natural Earth | 14 | `null`（源不发布） | Public Domain | v5.1.2；固定文件 SHA-256 `efc59726337323058f9446210adc96673179cd344e053666ee3d28cb58ba2b05` |

- Natural Earth 10m/50m/110m × ADM0/ADM1 六个文件哈希均已按官方 CDN v5.1.2 实测并固定（`sources/naturalearth.py`）。
- 两个来源均生成 `manifest.json`，含 `source_url / download_url / sha256 / license / retrieved_at / release`。

## 3. 导出与许可

真实混合导出（geoBoundaries CC BY + Natural Earth Public Domain）：

- 输出 `mixed.gpkg`：`verified=true`，28 个要素，2 个图层，CRS `EPSG:4326`。
- 图层与属性回读成功（GeoPandas）；`shapeName/shapeISO/shapeID` 等属性保留。
- SQLite 独立检查：`gpkg_contents` / `gpkg_geometry_columns` 显示 2 个 `features` 图层、`MULTIPOLYGON`、`srs_id=4326`，两图层各 14 行。
- `license_summary.obligations` 含 2 条 attribution，`share_alike=false`，警告“2 种不同许可，不得静默合并”。
- 每次导出写 `<output>.license.json` sidecar。

许可阻断与 share-alike（离线测试）：

- 未知/`NA`/非标准许可默认 `license_blocked`；`confirm_unknown_license=true` 放行并保留警告。
- 无许可证据的 manifest 阻断。
- CC BY + ODbL 混合：`share_alike=true`、2 条 attribution、ODbL 专项提示，不静默合并。
- 导出前校验 manifest 与文件 SHA-256；篡改文件触发 `ChecksumError`。

## 4. 未验证项

| 项 | 状态 | 原因 |
|---|---|---|
| QGIS 图形界面读取 GeoPackage | `NOT_RUN` | 当前环境无 QGIS；已用 GeoPandas/pyogrio 回读验证 CRS、图层与属性 |
| 50m/110m ADM1 的国家覆盖 | `CONDITIONAL_PASS` | 文件哈希固定；仅 10m 在 fixture/真实获取中逐要素验证；50m/110m 覆盖有限，adapter 会返回 `not_found` 并提示改用 10m |
| GeoQC 可选后端 | `NOT_RUN` | 未安装 `quality` extra；M1 未改动质量后端 |
