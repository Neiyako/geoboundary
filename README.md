# GeoBoundary

面向 agent 的边界数据组合层：解析区域、获取边界、验证质量，并让每个结果都带来源、许可与校验证据。不重建 GIS 引擎、数据 catalog 或绘图平台。

## 状态

M2（区域解析与处理）已实现，2026-12-04，验收结论 **CONDITIONAL_PASS**
（wkls 实时几何 fetch 未验证）；验收记录见
[docs/architecture/m2-verification.md](docs/architecture/m2-verification.md)。
M1 验收见 [docs/architecture/m1-verification.md](docs/architecture/m1-verification.md)。
设计依据见 `docs/research/` 与 `docs/architecture/`。

## 安装

```bash
uv sync --dev
# 可选：GeoQC 0.2.0（未发布到 PyPI，固定 commit）
uv sync --dev --extra quality
# 可选：Overture 区域解析（wkls）
uv sync --dev --extra overture
# 可选：OSM 行政边界（osmnx）
uv sync --dev --extra osm
```

## MCP 工具

| 工具 | 作用 |
|---|---|
| `resolve_region` | 合并 pycountry、geoBoundaries、wkls、OSM 与自然区域；歧义时返回候选，不静默选择 |
| `fetch_boundary` | 按 `source`（geoBoundaries / Natural Earth / wkls / OSM）获取；校验哈希，写入 dataset manifest |
| `validate_boundary` | 读取本地边界文件，输出带证据的质量报告 |
| `export_boundary` | 许可门禁通过后导出 GeoPackage/GeoParquet/GeoJSON，并写 `*.license.json` |

资源：`geoboundary://sources` 返回数据集级 source registry；`geoboundary://natural-regions`
返回自然区域策展定义与来源（无多边形）。

启动：

```bash
uv run geoboundary-mcp
```

## 数据源与许可

- **geoBoundaries**：逐条读取 `boundaryLicense / licenseSource / licenseDetail`；gbOpen 为 CC BY 4.0 / ODbL，实际许可逐条不同。
- **Natural Earth v5.1.2**：Public Domain；10m/50m/110m 文件使用固定 SHA-256，ADM1 10m 覆盖 251 个国家和地区，支持 `bbox` AOI 裁剪。
- **Overture（wkls，可选）**：本地元数据解析 country/region/county/locality，按 id 取几何；ODbL + CC BY 4.0 义务并集。
- **OSM（osmnx，可选）**：Nominatim/Overpass 行政边界；只返回多边形并记录 `admin_level`，拒绝 centroid；ODbL 1.0 share-alike。
- **自然区域**：高原/山脉/流域/海域只提供策展定义、来源与版本，不生成多边形。
- 未知、`NA` 或非标准许可不会默认允许：`export_boundary` 会阻断，除非调用方显式确认。
- 混合许可导出生成义务并集（attribution、share-alike、修改说明），不静默合并来源。

```bash
# Natural Earth 示例：Senegal ADM1，AOI 仅取 Dakar 附近
fetch_boundary(region_ref="SEN:ADM1", source="naturalearth", scale="10m",
               bbox=[-17.55, 14.62, -17.4, 14.88])
export_boundary(dataset_path="<dataset_path>", output_path="sen.gpkg")

# Overture 示例：先解析，再把候选 path 传给 fetch_boundary
resolve_region(query="Franklin, PA")
fetch_boundary(region_ref="wkls.by_id('<uuid>')", source="wkls")

# OSM 示例：确认候选 id 后按 osm_ref 取多边形
fetch_boundary(region_ref="Franklin, PA", source="osm", osm_ref="R123456")
```

## 几何策略

跨 180° 的反经线几何用 `antimeridian` 拆分；无效几何用 `shapely.make_valid` 修复；
多部件与内环（空洞）保留，不合并、不填充。处理计数写入 manifest 的
`processing.geometry`（`GeometryProfile`），证据见
[docs/architecture/m2-verification.md](docs/architecture/m2-verification.md)。

## Skills

`geoboundary-workflow`、`source-selection`、`region-resolution`、`boundary-quality`。

## 开发

```bash
uv run pytest
uv run ruff check .
uv run mypy src
```

## 许可

项目自身代码许可待所有者决定（见 [ADR-001](docs/architecture/adr-001-composition-first.md)）。数据集许可逐条记录，不随包分发任何数据。
