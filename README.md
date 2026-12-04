# GeoBoundary

面向 agent 的边界数据组合层：解析区域、获取边界、验证质量，并让每个结果都带来源、许可与校验证据。不重建 GIS 引擎、数据 catalog 或绘图平台。

## 状态

M0（组合层地基）实现中，2026-12-04。设计依据见 `docs/research/` 与 `docs/architecture/`。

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
| `fetch_boundary` | 下载 geoBoundaries 边界，校验 SHA-256 与要素数，写入 dataset sidecar |
| `validate_boundary` | 读取本地边界文件，输出带证据的质量报告 |

资源：`geoboundary://sources` 返回数据源注册表（M0 仅 geoBoundaries）。

启动：

```bash
uv run geoboundary-mcp
```

## 开发

```bash
uv run pytest
uv run ruff check .
uv run mypy src
```

## 许可

项目自身代码许可待所有者决定（见 [ADR-001](docs/architecture/adr-001-composition-first.md)）。数据集许可逐条记录，不随包分发任何数据。
