# GeoBoundary

[English](README.md) | **简体中文**

**面向 AI agent 的行政边界数据组合层**：解析区域、获取边界、验证精度与质量、执行许可门禁，
并让每个结果都带来源、许可与校验证据。提供 Python SDK、CLI 与 MCP server，输出 GeoJSON、
GeoPackage 或 GeoParquet；不重建 GIS 引擎、数据 catalog 或绘图平台。

[![CI](https://github.com/Neiyako/geoboundary/actions/workflows/ci.yml/badge.svg?branch=main)](https://github.com/Neiyako/geoboundary/actions/workflows/ci.yml)
[![License: MIT](https://img.shields.io/badge/License-MIT-yellow.svg)](LICENSE)
[![Python](https://img.shields.io/badge/python-3.12%20%7C%203.13-blue)](pyproject.toml)
[![Release](https://img.shields.io/github/v/release/Neiyako/geoboundary)](https://github.com/Neiyako/geoboundary/releases)
[![M8ven Verified Publisher](https://m8ven.ai/badge/mcp/neiyako/geoboundary?variant=verified)](https://m8ven.ai/mcp/neiyako/geoboundary)

**目录**：[为什么](#为什么) · [适用场景](#适用场景) · [能力](#能力) · [定位与相邻项目](#定位与相邻项目) · [安装](#安装) · [快速开始](#快速开始) · [常见问题](#常见问题) · [数据源与许可](#数据源与许可) · [精度与合规](#精度与合规) · [制图样例](#制图样例) · [项目结构](#项目结构) · [文档索引](#文档索引) · [开发](#开发) · [里程碑与发布](#里程碑与发布) · [许可](#许可)

<p align="center">
  <a href="docs/images/tibetan-plateau.jpg">
    <img src="docs/images/tibetan-plateau.jpg" alt="青藏高原多要素地图" width="100%">
  </a>
</p>

上图由本仓库的 `scripts/render_multielement_maps.py` 实际渲染：地形晕渲、国界/省界、
水系、冰川、山峰、分级城镇、等高线、比例尺与南海诸岛附图。

## 为什么

边界数据的问题通常不是“拿不到”，而是拿到之后无法回答：它来自哪里？精度够不够？许可允许
导出吗？跨源差多少？GeoBoundary 把这些问题的答案写成结构化证据：

- **来源可追溯**：每个 dataset 写 `manifest.json`、`lockfile.json` 与文件 SHA-256；
- **许可逐条记录**：不假设 geoBoundaries 统一许可，未知许可默认阻断导出；
- **精度可度量**：顶点数、平均段长、最粗要素，超过 5 km 阈值给出 WARN；
- **质量不粉饰**：`NOT_RUN`、`INSUFFICIENT_EVIDENCE` 不会被写成通过；
- **agent 原生**：MCP 工具 + Skills + 运行时协议，适配 Claude、Codex、Cursor 等客户端。

## 适用场景

- **数据工程**：为分析管线准备可审计的行政边界，保留来源、许可与校验证据；
- **AI agent**：通过 MCP 让 Claude、Cursor 等客户端按需获取并校验边界，而不是让模型猜数据；
- **科研与制图**：比较多个来源的精度与拓扑差异，在导出前完成许可门禁与合规检查；
- **中国地图合规**：避开 Natural Earth 国界问题，使用合规来源并在发布前完成送审流程。

## 能力

| 能力 | 说明 |
|---|---|
| 区域解析 | pycountry、geoBoundaries、wkls、OSM 与自然区域；歧义返回候选，不静默选择 |
| 多源获取 | geoBoundaries、Natural Earth、wkls、OSM、CGAZ、天地图 |
| 几何处理 | 反经线拆分与 `make_valid`（OSM/wkls 入库路径）；其他来源可用 `simplify --level native` 显式处理；多部件与内环保留、精度画像 |
| 质量报告 | GeoQC 全量适配、内置检查回退、拓扑一致性（重叠/缝隙/环/重复顶点）、覆盖完整性、跨源逐单元对比、离线重放 |
| 许可门禁 | 逐条许可、义务并集、未知许可阻断、导出写 `*.license.json` |
| 异步作业 | SQLite 持久化、进度、取消、重启恢复；终态不可降级 |
| Agent 表面 | 6 个 MCP 工具、2 个资源、5 个 Skills、部署提示词与协议 |

## 定位与相邻项目

GeoBoundary 不是新的边界数据源，而是把多个来源组合成可审计结果的中间层。

| 项目 | 它解决的问题 | 与 GeoBoundary 的关系 |
|---|---|---|
| geopandas / shapely | 几何读写与空间运算 | 本项目依赖它们做几何处理，不替代 |
| geoBoundaries | 提供全球行政边界数据 | 作为数据源之一，逐条读取许可 |
| Natural Earth | 提供全球底图与国界数据 | 作为数据源之一；中国国界不采用 |
| OSM / Overture | 提供社区与商业边界数据 | 作为可选数据源（osmnx / wkls） |
| QGIS | 桌面 GIS 编辑与分析 | 不做 GUI；导出结果可在 QGIS 中打开 |
| 地理编码服务 | 地名转换为坐标 | 本项目解析行政区域，不做地址地理编码 |

## 安装

要求 Python 3.12+ 与 [uv](https://docs.astral.sh/uv/)：

```bash
git clone https://github.com/Neiyako/geoboundary.git
cd geoboundary
uv sync --locked --dev --extra quality
uv run geoboundary --help   # 确认安装成功
```

可选后端：

```bash
uv sync --locked --dev --extra quality --extra overture   # Overture/wkls
uv sync --locked --dev --extra quality --extra osm        # OSM/osmnx
```

> 项目尚未发布到 PyPI；请从源码安装。发布包不包含任何运行时边界数据集。

### 多端支持

| 平台 | 状态 | 说明 |
|---|---|---|
| macOS | 已验证 | 中文字体使用苹方/冬青黑；`start_new_session` 分离后台作业 |
| Linux | CI 验证 | 建议安装 `fonts-noto-cjk`；系统 curl 用于天地图 |
| Windows | CI 验证 | 中文字体使用微软雅黑/黑体；后台作业使用 `DETACHED_PROCESS`；Windows 10+ 自带 `curl.exe` |

CI 矩阵覆盖 Ubuntu / macOS / Windows × Python 3.12 / 3.13。

## 快速开始

### CLI

```bash
# 解析区域；歧义时列出候选并以退出码 3 结束
uv run geoboundary plan SEN --json

# 获取边界
uv run geoboundary fetch "SEN:ADM1" --source naturalearth --scale 10m --json

# CGAZ 或 --background 返回 job_id，用 job 轮询
uv run geoboundary fetch global --source cgaz --level ADM1 --json
uv run geoboundary job <job_id> --wait 60 --json

# 质量报告（fixture 可直接运行；加 --reference 做跨源对比）
uv run geoboundary validate tests/fixtures/geoboundaries/CHN_ADM1 --json

# 按精度等级简化，并写出前后偏差报告
uv run geoboundary simplify <dataset_path> --level high --output simplified.geojson

# 许可门禁通过后导出
uv run geoboundary export <dataset_path> sen.gpkg --format gpkg --json
```

### 精度等级与简化

`simplify` 提供四个**处理**精度等级（不是数据源精度承诺）：

| 等级 | 目标比例尺 | 简化参数 | 用途 |
|---|---:|---:|---|
| `low` | 1:500 万 | 1000 m | 快速预览 |
| `medium` | 1:100 万 | 200 m | 一般地图展示 |
| `high` | 1:25 万 | 50 m | 科研分析与详细制图 |
| `native` | — | 不简化 | 保留原始几何 |

简化参数按 0.2 mm × 比例尺分母换算，也可用 `--tolerance-m` 显式指定。它是简化参数，
不是最大位移保证；报告中的 Hausdorff 才是实际最大偏移。多要素优先用
`coverage_simplify` 保持共享边界；简化后若部件/内环减少则保留原几何并计数。
报告给出米制 CRS 选择理由、前后统计、Hausdorff、对称差、IoU 与面积误差。
详见 [docs/precision.md](docs/precision.md)。

### Python SDK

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

### MCP

```bash
uv run geoboundary-mcp
```

客户端配置（Claude Desktop / Cursor）：

```json
{
  "mcpServers": {
    "geoboundary": {
      "command": "uv",
      "args": ["run", "--directory", "/absolute/path/to/geoboundary", "geoboundary-mcp"]
    }
  }
}
```

| 工具 | 作用 |
|---|---|
| `resolve_region` | 解析区域；歧义返回候选 |
| `fetch_boundary` | 按来源获取并写 manifest；CGAZ/后台返回 `job_id` |
| `get_job_status` | 查询作业状态、进度、结果或结构化错误 |
| `cancel_job` | 协作式取消作业 |
| `validate_boundary` | 质量、覆盖、跨源对比、离线重放 |
| `export_boundary` | 许可门禁后导出 GeoPackage/GeoParquet/GeoJSON |

六个工具都在 `tools/list` 中显式声明 MCP Tool Annotations（严格布尔，随协议以
`readOnlyHint` / `destructiveHint` / `idempotentHint` / `openWorldHint` 暴露）：

| 工具 | readOnly | destructive | idempotent | openWorld |
|---|:---:|:---:|:---:|:---:|
| `resolve_region` | false | false | true | true |
| `fetch_boundary` | false | false | false | true |
| `get_job_status` | true | false | true | false |
| `cancel_job` | false | true | true | false |
| `validate_boundary` | true | false | true | false |
| `export_boundary` | false | true | false | false |

`resolve_region` / `fetch_boundary` 会访问外部数据源并可能写入内容寻址缓存或 dataset
目录；`export_boundary` 会写输出文件并可在 `overwrite=true` 时替换已有文件；
`cancel_job` 会中止进行中的作业。判断依据与文件访问边界见
[docs/mcp.md](docs/mcp.md#11-tool-annotations-与安全边界)。

完整部署、系统提示词与运行时协议见
[agent-deployment.md](docs/agent-deployment.md)、[system-prompt.md](agents/system-prompt.md)、
[agent-protocol.md](docs/agent-protocol.md)。

## 常见问题

### GeoBoundary 是什么？和直接下载 geoBoundaries 有什么区别？

geoBoundaries 等上游提供数据文件；GeoBoundary 负责“选源 → 获取 → 校验 → 许可门禁 →
导出”的完整链路，并把来源、SHA-256、许可义务、精度画像和质量结论写进结构化证据。它不生产
新的边界数据，也不承诺上游数据正确。

### 支持哪些数据源和行政级别？

geoBoundaries、Natural Earth、Overture Maps（wkls）、OpenStreetMap（osmnx）、CGAZ 与
天地图；行政级别覆盖 ADM0–ADM5，CGAZ 支持 ADM0–ADM2。区域解析还支持国家代码、名称与
自然区域，歧义时返回候选而不是静默选择。

### 能获取中国国界和省级边界吗？

可以，但中国国界不使用 Natural Earth（其画法按麦克马洪线、缺失藏南）。应使用天地图、本地
官方 SHP 或阿里云 DataV，并在公开前按《地图管理条例》送审、标注审图号。几何证据与实测数据
见 [precision.md](docs/precision.md)。

### 导出哪些格式？

GeoPackage（`.gpkg`）、GeoParquet（`.parquet`）与 GeoJSON（`.geojson`）。GeoJSON 仅支持
EPSG:4326；导出前必须通过许可门禁，并生成对应的 `*.license.json`。

### 如何在 Claude Desktop、Cursor 等 MCP 客户端中使用？

运行 `uv run geoboundary-mcp`，按上面的 JSON 配置注册即可。服务提供 6 个工具（解析、获取、
作业状态、取消、校验、导出）和 2 个资源（数据源、自然区域）。

### 许可如何处理？

每个 dataset 逐条读取许可字段；未知或 `NA` 许可默认阻断导出，CGAZ 复合许可导出默认阻断，
天地图导出前需人工复核服务条款。项目代码为 MIT，但 MIT 不改变上游数据的许可义务。

### 数据会随 Python 包分发吗？需要联网吗？

不会。wheel 与 sdist 不包含任何边界数据集；获取数据需要网络，已下载数据可用 lockfile 与
指纹做离线校验和重放。

### 项目发布到 PyPI 了吗？

尚未发布；请从源码安装（`uv sync --locked --dev --extra quality`）。发布计划与变更见
[CHANGELOG.md](CHANGELOG.md)。

### 如何在 GeoJSON、GeoPackage 与 GeoParquet 之间转换？

先获取一个数据集（这样会带 `manifest.json` 与许可证据），再运行
`uv run geoboundary export <dataset_path> <output> --format gpkg|geoparquet|geojson`
（或 SDK `dataset.export(...)`）。导出必须通过许可门禁并写出 `<output>.license.json`；
GeoJSON 固定 EPSG:4326，GeoPackage 与 GeoParquet 默认沿用输入 CRS，SDK/MCP 导出可显式
指定目标 CRS。

### 如何比较两个边界数据集，或检查拓扑与精度？

运行 `uv run geoboundary validate <dataset_path> --reference <reference_path> --json`
（或 `assess_dataset`、`GeoBoundary.validate`、MCP `validate_boundary`）。报告覆盖无效/空/
重复几何、单元重叠、被包围缝隙、连续重复顶点、重投影后有效性、WGS84 测地线精度画像
（平均段长超过 5 km 给 WARN）、覆盖缺失/多余单元，以及逐单元 IoU、Hausdorff、对称差与
面积误差。`geoboundary simplify` 另行给出简化前后的偏差证据。

### 能否离线使用或接入可复现流水线？

获取数据需要网络，但每个 dataset 都会记录 `manifest.json`、`lockfile.json`、来源 URL 与
SHA-256；已缓存内容可用 lockfile 与数据集指纹离线校验和重放。wheel 与 sdist 不包含任何
边界数据集。

### 如何引用 GeoBoundary？

软件引用信息见 [CITATION.cff](CITATION.cff)；同时请遵守所获取上游数据的许可与署名条款
（见 `*.license.json` 与 [THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md)）。制图样例还标注
Natural Earth、OpenStreetMap、阿里云 DataV 与天地图等来源。

更多问题见 [docs/faq.md](docs/faq.md)。

## 数据源与许可

| 来源 | 许可要点 | 义务 |
|---|---|---|
| geoBoundaries | 逐条读取 `boundaryLicense / licenseSource / licenseDetail` | 按每条记录署名；share-alike 时派生数据库义务 |
| Natural Earth 5.1.2 | Public Domain | 建议署名 “Made with Natural Earth” |
| Overture（wkls） | ODbL 1.0 + CC BY 4.0 | 署名与 share-alike |
| OSM（osmnx） | ODbL 1.0 | 署名与 share-alike |
| 天地图 | 官方服务，需 `TIANDITU_TOKEN` | 遵守服务条款；导出前人工复核 |
| CGAZ | 复合文件无 per-composite 许可 | 义务并集；导出默认阻断 |
| 阿里云 DataV | 源自高德开放平台 | 公开图件需送审；仅作制图样例源 |

项目代码与文档为 **MIT**；数据不随包分发，逐 dataset 记录许可。第三方依赖见
[THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md)。

## 精度与合规

精度用 WGS84 测地线计算，阈值 `MAX_MEAN_SEGMENT_KM = 5.0`。2026-12-05 实测：

| 数据 | 要素 | 顶点 | 平均段长 km | 最粗要素平均段长 km | 结论 |
|---|---:|---:|---:|---:|---|
| geoBoundaries CHN ADM1 | 34 | 5,720 | 17.083 | 26.526 | FAIL（过粗） |
| 阿里云 DataV 中国省级 | 35 | 24,738 | 5.336 | 9.041 | CONDITIONAL_PASS |
| Natural Earth 10m CHN ADM1 | 32 | 53,266 | 2.192 | 4.028 | 精度 PASS，国界合规 FAIL |
| Natural Earth 10m DEU ADM1 | 16 | 14,445 | 1.088 | 1.633 | PASS |
| OSM 山东地级市 | 16 | 76,310 | 0.199 | 1.196 | PASS |

中国国界合规检查：DataV 在 94.6°E 的最南纬度为 **27.626°N**，包含藏南与台湾，并有九段线
要素；Natural Earth 为 29.317°N，缺失藏南。因此本项目中国国界不使用 Natural Earth。
DataV 平均段长仍略高于 5 km 阈值，正式出版应优先使用国家基础地理信息中心 1:100 万 BOUA
或自然资源部标准画法图，并按《地图管理条例》送审、标注审图号。

复现：

```bash
uv run python scripts/report_precision.py \
  --dataset fixture=tests/fixtures/geoboundaries/CHN_ADM1/boundary.geojson \
  --dataset datav=maps/data/china_boundary/datav_100000_full.json \
  --output docs/architecture/evidence/precision-2026-12-05.json
```

详见 [docs/precision.md](docs/precision.md)。

## 制图样例

四幅样例均由本仓库脚本渲染，原始 PNG 在 `maps/out/`（不提交），README 使用压缩后的图片。

| 江苏省 | 德国 |
|---|---|
| [![江苏省多要素地图](docs/images/jiangsu.jpg)](docs/images/jiangsu.jpg) | [![德国多要素地图](docs/images/germany.jpg)](docs/images/germany.jpg) |

| 山东省 | 青藏高原 |
|---|---|
| [![山东省多要素地图](docs/images/shandong.jpg)](docs/images/shandong.jpg) | [![青藏高原多要素地图](docs/images/tibetan-plateau.jpg)](docs/images/tibetan-plateau.jpg) |

运行：

```bash
uv run --with matplotlib python scripts/render_multielement_maps.py
uv run --with matplotlib python scripts/render_multielement_maps.py --region jiangsu
```

中文字体按平台自动选择；也可用 `--font` 或 `GEOBOUNDARY_MAP_FONT` 指定。图层、配色与
版式配置见 [maps/README.md](maps/README.md)。审图号可用 `--review-number` 或样式文件
`review_numbers.<region>` 注入；中国国界图件未提供时渲染失败（fail closed），德国图不适用中国审图号。

## 项目结构

```text
src/geoboundary/      # 解析、获取、校验、导出、作业、许可、MCP、CLI、SDK
schemas/              # manifest / quality / license 等 JSON Schema
skills/               # 5 个 agent skills
agents/               # 系统提示词与 MCP 配置示例
scripts/              # 校验、精度报告、许可审计、地图渲染
maps/                 # 制图脚本说明、样式示例与本地产物（数据/输出不入库）
docs/                 # 架构、验收、精度、部署、协议、研究记录
tests/                # 单元、契约、离线集成、live 测试
```

## 文档索引

完整清单见 [docs/README.md](docs/README.md)；面向 AI 检索的机器可读摘要见
[llms.txt](llms.txt)。

| 文档 | 内容 |
|---|---|
| [快速开始](docs/quickstart.md) | 环境、MCP server、SDK 最小示例 |
| [CLI](docs/cli.md) | 命令、参数与退出码 |
| [Python API](docs/api.md) | 模型、SDK、数据源适配器 |
| [MCP 接口](docs/mcp.md) | 6 个工具、2 个资源、错误信封 |
| [数据源](docs/sources.md) | 各来源行为与许可映射 |
| [精度与合规](docs/precision.md) | 5 km 阈值、中国国界实测证据 |
| [常见问题](docs/faq.md) | 安装、许可、格式、离线与部署 |
| [故障排查](docs/troubleshooting.md) | 常见错误与修复 |

## 开发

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

live 网络测试默认跳过：

```bash
GEOBOUNDARY_LIVE=1 uv run pytest -q -rs tests/live -m live
```

贡献流程见 [CONTRIBUTING.md](CONTRIBUTING.md)，安全报告见 [SECURITY.md](SECURITY.md)，
发布要求与验收记录见 [docs/requirements.md](docs/requirements.md)。

## 里程碑与发布

M6（生产加固）结论 **PASS**，M5 **CONDITIONAL_PASS**，M4/M3 **PASS**，M2
**CONDITIONAL_PASS**；V3（拓扑验证、精度简化、精度基准）为 **CONDITIONAL_PASS**，
未执行项见 [v3-verification.md](docs/architecture/v3-verification.md)。验收证据在
`docs/architecture/`，变更记录在 [CHANGELOG.md](CHANGELOG.md)，发布操作记录在
[worklog.md](docs/worklog.md)。当前版本
[v0.7.1](https://github.com/Neiyako/geoboundary/releases/tag/v0.7.1)；版本号遵循语义化版本，
tag 为 `v*`，release 工作流构建 wheel/sdist 并发布 GitHub Release。

## 许可

项目代码与文档采用 [MIT License](LICENSE)。第三方依赖与数据许可分别见
[THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md) 与各 dataset 的 `*.license.json`。
MIT 不改变上游数据的许可义务，也不替代中国国界图件的送审要求。

## 引用

如果本项目的代码或证据模型对你的研究有帮助，可使用 [CITATION.cff](CITATION.cff) 引用。
地图样例中的上游数据请按其来源分别署名（Natural Earth、OpenStreetMap、阿里云 DataV、
天地图、Zenodo 等）。
