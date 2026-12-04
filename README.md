# GeoBoundary

面向 agent 的边界数据组合层：解析区域、获取边界、验证质量，并让每个结果都带来源、许可与校验证据。不重建 GIS 引擎、数据 catalog 或绘图平台。

## 状态

M1（获取、注册表与许可）已完成，2026-12-04；验收记录见
[docs/architecture/m1-verification.md](docs/architecture/m1-verification.md)。
设计依据见 `docs/research/` 与 `docs/architecture/`。

## 安装

```bash
uv sync --dev
# 可选：GeoQC 0.2.0（未发布到 PyPI，固定 commit）
uv sync --dev --extra quality
```

## MCP 工具

| 工具 | 作用 |
|---|---|
| `resolve_region` | 用 ISO3 或国家名解析区域；歧义时返回候选，不静默选择 |
| `fetch_boundary` | 按 `source` 从 geoBoundaries 或 Natural Earth 获取；校验哈希，写入 dataset manifest |
| `validate_boundary` | 读取本地边界文件，输出带证据的质量报告 |
| `export_boundary` | 许可门禁通过后导出 GeoPackage/GeoParquet/GeoJSON，并写 `*.license.json` |

资源：`geoboundary://sources` 返回数据集级 source registry（geoBoundaries、Natural Earth v5.1.2）。

启动：

```bash
uv run geoboundary-mcp
```

## 数据源与许可

- **geoBoundaries**：逐条读取 `boundaryLicense / licenseSource / licenseDetail`；gbOpen 为 CC BY 4.0 / ODbL，实际许可逐条不同。
- **Natural Earth v5.1.2**：Public Domain；10m/50m/110m 文件使用固定 SHA-256，ADM1 10m 覆盖 251 个国家和地区，支持 `bbox` AOI 裁剪。
- 未知、`NA` 或非标准许可不会默认允许：`export_boundary` 会阻断，除非调用方显式确认。
- 混合许可导出生成义务并集（attribution、share-alike、修改说明），不静默合并来源。

```bash
# Natural Earth 示例：Senegal ADM1，AOI 仅取 Dakar 附近
fetch_boundary(region_ref="SEN:ADM1", source="naturalearth", scale="10m",
               bbox=[-17.55, 14.62, -17.4, 14.88])
export_boundary(dataset_path="<dataset_path>", output_path="sen.gpkg")
```

## 开发

```bash
uv run pytest
uv run ruff check .
uv run mypy src
```

## 许可

项目自身代码许可待所有者决定（见 [ADR-001](docs/architecture/adr-001-composition-first.md)）。数据集许可逐条记录，不随包分发任何数据。
