# M2 验收记录（区域解析与处理）

> 日期：2026-12-04 · 结论：**CONDITIONAL_PASS**
> （OSM 实时 fetch 已验证；wkls 实时几何 fetch 为 `NOT_RUN`，见 §2.1 / §4）

## 1. 自动化检查

| 命令 | 结果 |
|---|---|
| `uv run pytest -q -rs` | `99 passed, 2 skipped`；跳过项为 GeoQC 可选依赖与默认跳过的 live 测试 |
| `uv run ruff check .` | `All checks passed!` |
| `uv run mypy src` | `Success: no issues found in 20 source files` |
| `uv run python scripts/generate_schemas.py` | 写出 14 个 schema，含 `natural_region_registry` / `geometry_profile` |
| `uv build --wheel` | `geoboundary-0.3.0-py3-none-any.whl` 含 `data/sources.json`、`data/natural_regions.json` |

## 2. 验收项

### 2.1 “Franklin, PA” 返回多候选，不静默选择

真实 wkls 1.4.0（Overture 本地元数据，`uv sync --extra overture` 临时安装）：

```text
WklsSource.resolve("Franklin, PA") -> 25 candidates
East Franklin | locality | US | US-PA | 0e7be45b-...
Franklin      | locality | US | US-PA | 4d8fd60c-...
Franklin      | locality | US | US-PA | 7d7d7915-...
...
```

- 25 个候选全部位于 `US-PA`，状态为 `ambiguous`；没有自动选择第一个。
- 离线契约测试用 fake wkls 验证：`resolve_region("Franklin, PA")` → 2 个候选；把候选 `path`
  （`wkls.by_id('<uuid>')`）传给 `fetch_boundary(source="wkls")` 后得到 1 要素 dataset，
  `license.share_alike=true`，provenance 记录 Overture release。
- 缩小限定词逻辑：`", PA"` 只匹配 `US-PA` 的区域后缀；不再把 `search("PA")` 的子串结果
  （如 Franklin Parish / Franklin Park）当作限定词。
- 单独查询 `PA`/`US` 这类代码时走 `countries()/regions()` 精确匹配，不把 `search("PA")`
  的全部子串结果当候选；新增 `test_code_query_uses_exact_country_and_region_codes`。
- **未验证**：wkls 实时 `by_id(...).geojson()`（Overture S3 / SedonaDB）尝试超过 10 分钟无返回，
  已停止并记为 `NOT_RUN`；按 id/path 取几何的代码路径仅由 fake `by_id` 测试覆盖。
  因此本条为 `CONDITIONAL_PASS`，不是完整 PASS。

### 2.2 “Tibetan Plateau” 只返回策展定义，不返回多边形

```text
resolve_region("Tibetan Plateau") -> ambiguous
source=natural-regions, id=tibetan-plateau, level=natural_region,
fetchable=false, bbox=null, path=null
definition_note=自然区域（plateau）策展定义：... 来源：Wikipedia（accessed 2026-12-04）
evidence=[source URL, version, authority]
```

- 注册表 8 个条目，覆盖 plateau / mountain_range / desert / drainage_basin / sea。
- 每个条目含 `definition / source / source_url / source_version / authority / notes`；
  没有任何 geometry、bbox 或坐标字段。
- 契约测试 `geoboundary://natural-regions` 资源只返回定义与来源。

### 2.3 OSM 返回多边形而非 centroid，admin_level 可追溯

真实 Nominatim（`osmnx.geocode_to_gdf(..., which_result=None)`）：

```text
resolve("Dakar, Senegal") -> R12982139 | Dakar | city | (-17.549..., 14.646..., -17.396..., 14.796...)
resolve("Franklin, PA")   -> R417425   | Franklin County | county | ...
```

离线 adapter 测试：

- `fetch(place, osm_ref="R1")` 写出 `Polygon` GeoJSON；`BoundaryRecord.adm_level="admin_level=8"`；
  manifest `processing.admin_level="8"`；license 为 ODbL 1.0、`share_alike=true`。
- 仅含 Point 的查询 → `NotFoundError`，不会用点/centroid 代替边界。
- 同一查询多个多边形候选且没有 `osm_ref` → `AmbiguousRegionError`，错误 payload 带候选列表。
- 实时 Overpass fetch（2026-12-04）：

```text
fetch("Dakar, Senegal", osm_ref="R12982139")
-> source=osm, boundary_id=R12982139, adm_level=admin_level=5
-> geometry=MultiPolygon, admin_level=5
-> license=Open Database License (ODbL) 1.0, share_alike=true
-> manifest.processing.geometry.strategy=antimeridian.fix_geojson + shapely.make_valid
```

- 实测发现 osmnx `features_from_place` 返回 `(element, id)` MultiIndex 而不是 `osmid` 列；
  adapter 已兼容两种形态，并新增 `test_fetch_supports_osmnx_multiindex` 防止回归。
- 一次不带 `admin_level` 的宽查询超过 4 分钟未返回，已停止；窄查询成功。Overpass 延迟属于外部限制，
  不是交付成功/失败的判据。

### 2.4 反经线 fixture 不产生空几何或拓扑异常

`tests/fixtures/antimeridian/antimeridian.geojson` 包含：跨 180° 的多边形、带空洞的多部件、自相交多边形。

| 指标 | 结果 |
|---|---|
| `antimeridian_fixed` | 1 |
| `empty_after` | 0 |
| `invalid_after` | 0 |
| `make_valid_applied` | ≥1（仅自相交要素） |
| 多部件 | 保留（含 1 个内环空洞） |

策略：`antimeridian.fix_geojson` 拆分跨 180° 环；仅在无效时调用 `shapely.make_valid`；
多部件不合并，空洞不填充。计数写入 manifest `processing.geometry`（`GeometryProfile`）。

## 3. 新增依赖与许可（元数据核对）

| 依赖 | 版本 | 许可 | 引入方式 |
|---|---|---|---|
| pycountry | 26.2.16 | LGPL-2.1-only | 运行时（国家/ISO 记录） |
| antimeridian | 0.5.0 | Apache-2.0 | 运行时（反经线修复） |
| wkls | 1.4.0 | Apache-2.0 | 可选 extra `overture` |
| osmnx | 2.2.0 | MIT | 可选 extra `osm` |

- 数据许可：OSM ODbL 1.0；Overture Divisions 按 ODbL + CC BY 4.0 并集；导出仍走统一 license 门禁。
- 以上为包元数据核对，未逐字阅读完整 LICENSE 原文；完整依赖许可扫描仍是 M5/CI 门禁项。

## 4. 未验证 / 限制

| 项 | 状态 | 说明 |
|---|---|---|
| wkls 实时几何 fetch（S3） | `NOT_RUN` | `by_id(...).geojson()` 超过 10 分钟无返回，已停止；offline fake fetch 验证了数据集/manifest/许可路径 |
| 实时 OSM Overpass 延迟 | `CONDITIONAL_PASS` | 宽查询超时已停止；窄查询成功；Overpass 依赖网络与速率限制 |
| 自然区域来源内容 | `CONDITIONAL_PASS` | Wikipedia URL 可写但当前网络未完成内容抓取；定义为策展转述，不是权威边界 |
| OSM 国家代码 | `CONDITIONAL_PASS` | OSM 要素不一定带国家代码，`BoundaryRecord.iso3` 允许为 `null`，不推测 |
| OSM admin_level 完整性 | `CONDITIONAL_PASS` | 上游缺失时给 warning，不伪造层级 |
| wkls release 保留 | `CONDITIONAL_PASS` | Overture 只保留最近两个 release；长期复现需固定 `WKLS_OVERTURE_VERSION` |
