# 快速开始

本文只写代码中真实存在的入口与参数；未实现或未验证的能力明确标注 `NOT_IMPLEMENTED` / `NOT_RUN`，不伪造命令。

## 1. 环境与安装

要求 Python 3.12+ 与 [uv](https://docs.astral.sh/uv/)。仓库根目录执行：

```bash
uv sync --locked --dev --extra quality
```

按需安装可选后端（`pyproject.toml` 中的 extras）：

```bash
# GeoQC 质量后端（固定 git commit，未发布 PyPI）
uv sync --locked --dev --extra quality

# Overture Maps Divisions 区域解析与取数（wkls）
uv sync --locked --dev --extra quality --extra overture

# OpenStreetMap 行政边界（osmnx）
uv sync --locked --dev --extra quality --extra osm
```

- `quality` 未安装时，`validate_boundary` 回退到内置 Shapely 检查，报告 `backend="builtin"`；不会报错。
- `overture` / `osm` 未安装时，`resolve_region` 会跳过对应来源并写入 `warnings`；显式 `fetch_boundary(source="wkls"|"osm")` 会返回 `missing_optional_dependency`。

## 2. 启动 MCP server

项目注册了两个 console script：

```toml
[project.scripts]
geoboundary = "geoboundary.cli:main"
geoboundary-mcp = "geoboundary.mcp_server:main"
```

MCP server：

```bash
uv run geoboundary-mcp
```

它在 stdio 上运行 MCP server（`src/geoboundary/mcp_server.py::main`），不接受 CLI 子命令参数。客户端配置示例（具体字段随客户端而异）：

```json
{
  "mcpServers": {
    "geoboundary": {
      "command": "uv",
      "args": ["run", "geoboundary-mcp"]
    }
  }
}
```

工具与资源清单见 [mcp.md](mcp.md)。

## 3. SDK 示例

SDK 已实现于 `src/geoboundary/sdk.py`，包级导出 `GeoBoundary`、`BoundaryDataset`、`Region`：

```python
from pathlib import Path

from geoboundary import GeoBoundary

with GeoBoundary() as gb:
    regions = gb.resolve("SEN")
    if len(regions) != 1:
        raise SystemExit(f"需要用户确认候选，收到 {len(regions)} 个")

    dataset = gb.fetch(regions[0], source="geoboundaries", level="ADM1")
    report = dataset.validate()
    print(report.verdict, report.summary)

    exported = dataset.export(Path("sen.gpkg"))
    print(exported.output_path, exported.license_summary_path)
```

注意：

- `resolve()` 返回全部候选（`list[Region]`）；空列表表示没匹配到，多个候选必须让用户确认，`fetch()` 对多候选会抛 `AmbiguousRegionError`。
- `fetch()` 返回 `BoundaryDataset`；`dataset.dataset_path` 指向 `boundary.geojson` 文件，不是目录。
- `dataset.validate()` 调用 `assess_dataset`；可能自动执行离线重放（仅当同目录 `lockfile.json` 存在且覆盖被验收文件时）。
- 许可未知或被禁止时 `dataset.export()` / `export_boundary` 抛 `LicenseBlockedError`（`license_blocked`）。只有用户明确确认许可原文后，才可传 `confirm_unknown_license=True`。
- 异步版本：`aresolve` / `afetch` / `avalidate` / `aexport`，内部用 `asyncio.to_thread`。
- 完整接口见 [api.md](api.md) §12。

## 4. CLI 示例

CLI 已实现（`geoboundary.cli`，Typer）：

```bash
# 解析区域；歧义时列出候选并以退出码 3 结束
uv run geoboundary plan SEN --json

# 获取边界（同步）
uv run geoboundary fetch "SEN:ADM1" --source geoboundaries --level ADM1 --json

# CGAZ 或 --background 返回 job_id（独立子进程执行）
uv run geoboundary fetch global --source cgaz --level ADM1 --json
uv run geoboundary job <job_id> --wait 60 --json
uv run geoboundary job <job_id> --cancel --json

# 验收
uv run geoboundary validate <dataset_path> --json

# 查看 manifest/lockfile 摘要
uv run geoboundary inspect <dataset_path> --json

# 导出（许可未知会被阻断）
uv run geoboundary export <dataset_path> sen.gpkg --format gpkg --json

# 来源与缓存
uv run geoboundary providers --json
uv run geoboundary sources
uv run geoboundary cache --json
```

退出码：`0` 成功、`1` 结构化错误、`2` 用法错误、`3` `plan` 歧义。除 `sources`（始终输出完整 registry JSON）外，`--json` 输出统一为 `{"status":"ok",...}` 或 `{"status":"error","error":{...}}`。命令、flag 与 JSON 字段见 [cli.md](cli.md)。

## 5. 第一次 fetch → validate → export

以下调用使用 MCP 工具名与真实参数（默认值来自 `build_server()` 的 tool schema）。

1. **解析区域**

   ```text
   resolve_region(query="SEN")
   ```

   返回 `ResolveResult`。`status` 为 `resolved | ambiguous | not_found`；`ambiguous` 时必须让用户确认候选，不能静默取第一个。

2. **获取边界**

   ```text
   fetch_boundary(region_ref="SEN:ADM1", source="geoboundaries")
   ```

   同步返回 `status="ok"`，并附带 `dataset_path`、`manifest_path`、`dataset_id`、`boundary`、`provenance`、`warnings`。`boundary` 内含 `feature_count`、`sha256`、`license`、`bbox` 等字段。

   大文件或显式后台获取：

   ```text
   fetch_boundary(region_ref="global", level="ADM1", source="cgaz")
   ```

   返回 `status="accepted"` 与 `job_id`。`accepted` 不是完成；用 `get_job_status(job_id="...")` 轮询到 `succeeded | failed | cancelled`，必要时 `cancel_job(job_id="...")`。

3. **验收**

   ```text
   validate_boundary(dataset_path="<上一步返回的 dataset_path>")
   ```

   返回 `status="ok"` 与 `report`（`QualityReport`）。看 `verdict`、`summary`、逐项 `checks`；`not_run` / `skipped` 不得当成通过。可选参数：`profile`、`reference_path`、`expected_units`、`expected_count`、`replay`、`name_column`、`id_column`、`target_crs`（默认 `EPSG:6933`）、`min_iou`（默认 `0.9`）。

4. **导出**

   ```text
   export_boundary(dataset_path="<dataset_path>", output_path="sen.gpkg")
   ```

   默认 `output_format="gpkg"`。许可门禁通过后写数据文件与 `<output_path>.license.json`；返回 `status="ok"`、`verified=true`、`feature_count`、`layers`、`license_summary`。输出已存在时需显式 `overwrite=true`。

## 6. 文件落点

默认根目录为 `~/.geoboundary`，可用环境变量 `GEOBOUNDARY_HOME` 覆盖（`cache.py`、`jobs.py`）。

| 路径 | 内容 |
|---|---|
| `~/.geoboundary/datasets/<dataset_id>/boundary.geojson` | 获取到的边界数据（所有 adapter 统一写 GeoJSON） |
| `~/.geoboundary/datasets/<dataset_id>/metadata.json` | 来源 metadata（geoBoundaries/Natural Earth/CGAZ 写；wkls/OSM 不写） |
| `~/.geoboundary/datasets/<dataset_id>/manifest.json` | `DatasetManifest`：来源、许可、哈希、处理参数、工具版本 |
| `~/.geoboundary/datasets/<dataset_id>/lockfile.json` | `DatasetLock`：离线重放与篡改检测 |
| `~/.geoboundary/cache/<url-key>/meta.json` 与 `~/.geoboundary/cache/<sha256>` | 按 URL 缓存的下载内容，读取时复核 SHA-256 |
| `~/.geoboundary/cache/osm` | osmnx 缓存目录（OSM adapter 显式改道，避免污染工作目录） |
| `~/.geoboundary/jobs.sqlite3` | 异步作业库（SQLite WAL） |
| `<output_path>` 与 `<output_path>.license.json` | 导出数据与许可义务 sidecar |

`output_dir` 参数可把 dataset 写到自定义目录；`CGAZ` 与 `background=true` 的作业结果里的 `dataset_path` 才是最终交付路径。

## 7. 下一步

- 工具细节与默认值：[mcp.md](mcp.md)
- 数据源、许可与限制：[sources.md](sources.md)
- 可复现与重放：[reproducibility.md](reproducibility.md)
- 常见错误：[troubleshooting.md](troubleshooting.md)
- 验收证据：[architecture/m4-verification.md](architecture/m4-verification.md)、[architecture/m3-verification.md](architecture/m3-verification.md)、[architecture/m2-verification.md](architecture/m2-verification.md)、[architecture/m1-verification.md](architecture/m1-verification.md)
