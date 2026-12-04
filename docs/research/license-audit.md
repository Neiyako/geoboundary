# GeoBoundary 许可审计

> 研究阶段文档 · 2026-12-04
> 范围：参考项目的**软件许可**，以及 GeoBoundary 计划使用的**数据集许可**。
> 标签：证据 = `VERIFIED` / `PARTIALLY_VERIFIED` / `STRONGLY_SUPPORTED` / `HYPOTHESIS` / `INSUFFICIENT_EVIDENCE` / `NOT_RUN`；决定 = `PASS` / `CONDITIONAL_PASS` / `FAIL` / `DO_NOT_ADOPT`。本文不是法律意见。

## 0. 结论摘要

**总体判定：CONDITIONAL_PASS。**

- 证据概览：软件许可大多 `VERIFIED`；GADM 为 `INSUFFICIENT_EVIDENCE`；参考仓库测试均为 `NOT_RUN`。

- 软件侧：大多数参考项目使用 MIT / BSD / Apache-2.0，可安全复用；**geoBoundaryBot 没有任何许可证文件，默认保留全部权利，禁止复制其代码**。
- 数据侧：Natural Earth 为公有领域；geoBoundaries 必须**逐条边界**读取 `boundaryLicense` 与 `licenseSource`，不能假设统一许可；OSM 与 Overture 的 Divisions 主题均为 **ODbL 1.0**，派生数据库有 share-alike 义务；GADM 官方许可页在本环境不可达，**在核实前不得实现自动下载或再分发**。
- 对 GeoBoundary 的硬约束：许可元数据必须随每个图层返回；许可必须作为选源的硬约束；不得把数据打包进发行包；不得静默合并不同许可的边界。

## 1. 方法与证据等级

- 只采用数据提供方的官方网站、官方文档、官方仓库或许可证原文。
- 每条结论附 URL 与原文引用；访问日期均为 2026-12-04。
- 无法访问的官方页面明确标注，不用记忆补写。
- 软件许可与数据许可分开记录；仓库 LICENSE 不等于数据集许可。

已知访问限制：

| 来源 | 状态 | 说明 |
|---|---|---|
| `https://gadm.org/license.html` | INSUFFICIENT_EVIDENCE | 2026-12-04 连接超时（`115.126.100.160:443`），未取得官方文本 |
| `https://www.openstreetmap.org/copyright` | PARTIALLY_VERIFIED | 连接超时；已用 OSMF 官方署名指南与 ODbL 1.0 原文替代 |
| `https://www.naturalearthdata.com/about/terms-of-use/` | VERIFIED | 首次 406，调整请求头后 200 |
| `https://overturemaps.org/license/` | NOT_RUN | 该路径 404；改用官方 FAQ 与 `docs.overturemaps.org/attribution/` |

## 2. 参考项目软件许可

| 项目 | 软件许可 | 证据 | 复用判断 |
|---|---|---|---|
| GeoDataCatalog | MIT | `pyproject.toml` `license = "MIT"`；仓库 LICENSE | 可直接依赖或借鉴 |
| geoBoundaries（核心仓） | CC BY 4.0（仓库 LICENSE 针对代码与衍生作品） | `LICENSE` 第 1–3 行 | 代码可复用需署名；数据许可另算 |
| geoBoundaryBot | **无许可证文件** | GitHub API `license = null`；根目录无 LICENSE | **禁止复制代码**；只可阅读其检查思路并独立实现 |
| gisMcp | MIT | `pyproject.toml` classifier；README | 可借鉴 MCP 工具封装 |
| wkls | Apache-2.0 | `pyproject.toml`；LICENSE | 可依赖；注意其 Overture 数据许可 |
| GeoQC | MIT | `pyproject.toml`；LICENSE | 可作为质量后端候选 |
| geo-mcp-servers | MIT | GitHub API；LICENSE | 可借鉴目录与信任模型 |
| geodatasets | BSD-3-Clause | `pyproject.toml`；GitHub API | 可借鉴注册表模式 |
| pygeoboundaries | MIT（捆绑字典为 CC-BY-SA-4.0） | LICENSE；`countries_iso_dict.py` | 不采用为客户端；许可也需注意（见 3.6） |

### 2.1 基础依赖与可视化栈

| 依赖 | 许可 | 证据 |
|---|---|---|
| GeoPandas | BSD-3-Clause | GitHub license API |
| Shapely | BSD-3-Clause | GitHub license API |
| Pyogrio | MIT | GitHub license API |
| PyProj | MIT | GitHub license API |
| GDAL/OGR | MIT 风格（含第三方组件，见 LICENSE.TXT） | `LICENSE.TXT` 原文：“In general GDAL/OGR is licensed under an MIT style license” |
| DuckDB | MIT | GitHub license API |
| Pydantic | MIT | GitHub license API |
| MCP Python SDK | MIT | GitHub license API |
| Typer | MIT | GitHub license API |
| Cartopy | BSD-3-Clause | GitHub license API（注意：并非旧资料常说的 LGPL） |
| Matplotlib | Matplotlib 自有 BSD 风格协议 | `LICENSE/LICENSE` 原文 |
| PyGMT | BSD-3-Clause | GitHub license API |
| pyarrow | Apache-2.0 | GitHub license API（apache/arrow） |
| httpx | BSD-3-Clause | GitHub license API（encode/httpx） |
| requests | Apache-2.0 | GitHub license API（psf/requests；httpx 的替代） |
| pooch | BSD-3-Clause | `LICENSE.txt` 原文（3-clause BSD）；GitHub SPDX 返回 `NOASSERTION` |
| osmnx | MIT | GitHub license API（gboeing/osmnx） |
| antimeridian | Apache-2.0 | GitHub license API（gadomski/antimeridian） |
| pycountry | LGPL-2.1（动态导入） | PyPI classifier 标注 LGPLv2；以仓库 LICENSE 为准 |

注意：

- GDAL 的 `LICENSE.TXT` 明确包含多个第三方组件许可；打包/再分发时必须保留完整许可文本，不能只看 “MIT 风格” 这一句。
- GitHub 的 SPDX 自动识别对 GDAL 返回 `NOASSERTION`、对 Matplotlib 返回 `null`、对 pooch 返回 `NOASSERTION`；本文以许可证原文为准。
- Shapely 的 GEOS 运行时为 LGPL-2.1；PyProj/PROJ 为 MIT；打包时保留相应许可文本。
- 依赖许可扫描应进入 CI（如 `pip-licenses` / `reuse`），而不是一次性人工审计。

## 3. 数据源许可

### 3.1 Natural Earth — VERIFIED

官方页面：<https://www.naturalearthdata.com/about/terms-of-use/>

原文：

> “All versions of Natural Earth raster + vector map data found on this website are in the public domain. You may use the maps in any manner, including modifying the content and design, electronic dissemination, and offset printing. The primary authors, Tom Patterson and Nathaniel Vaughn Kelso, and all other contributors renounce all financial claim to the maps and invites you to use them for personal, educational, and commercial purposes.”

> “No permission is needed to use Natural Earth. Crediting the authors is unnecessary.”

判断：

- 可本地缓存、再分发、商用、修改；署名非强制（但建议保留 “Made with Natural Earth.” 作为学术礼节）。
- 页面同时列出了 Washington Post、EC JRC、XNR、International Mapping Associates、Wikidata（CC0）等来源对 Natural Earth 的授权说明。这些是上游对 Natural Earth 的授权，不应被误读为对下游的额外限制；但再分发时保留该页面链接是稳妥做法。
- 适合作为默认底图/海岸线/河流/湖泊来源。

### 3.2 geoBoundaries — VERIFIED（逐条许可）

官方首页：<https://www.geoboundaries.org/>

原文：

> “gbOpen is available under CC BY 4.0 / ODbL. Attribution to geoBoundaries is required. We aim for full CC BY compatibility in 2027.”

> “Each boundary includes its source and license evidence. Check those records when using or redistributing the data.”

官方 API 文档：<https://www.geoboundaries.org/api.html>

字段原文：

> `boundaryLicense` — “The original license that the dataset was released under by the primary source”

> `licenseDetail` — “Any notes regarding the license.”

> `licenseSource` — “The URL of the primary source.”

实际 API 采样（2026-12-04）：

- `https://www.geoboundaries.org/api/current/gbOpen/CHN/ADM1/`
  - `boundaryLicense`: `Public Domain`
  - `boundarySource`: `geoBoundaries, Wikimedia Commons`
  - `licenseSource`: `https://commons.wikimedia.org/wiki/File:China_blank_province_map.svg`
- `geoBoundaryBot/dta/exampleMeta.txt`（ALB ADM3）：
  - `License: Open Data Commons Open Database License 1.0`
  - `License Source: https://www.openstreetmap.org/copyright`

判断：

- **不存在可以 blanket 使用的单一数据许可。** 每个 boundary 记录可能不同；`gbOpen`、`gbAuthoritative`、`gbHumanitarian`、`CGAZ` 是不同发布类型，各有许可兼容规则。
- 必须逐条保存：`boundaryLicense`、`licenseSource`、`licenseDetail`、`boundarySource`、`boundarySourceURL`、`boundaryYear`、`buildDate`、下载 URL、SHA-256。
- 署名要求明确：使用 geoBoundaries 数据需署名并链接 `www.geoboundaries.org`。
- `geoBoundaryBot/dta/gbLicenses.csv` 给出了可复用的许可矩阵字段：`lMustAttribute`、`lMustShareAlike`、`lRedistributionAllowed`、`lMustIndicateChanges`、`lSpecialUseRestrictions`。
- 该 CSV 自身存在元数据缺陷：两条 CC BY 4.0 记录的 `licenseText` 指向 `CCBY-NC40.pdf`（非商业协议文本）。因此**不能仅凭 licenseText 文件判断**，应以许可名称、来源 URL 与官方记录交叉验证。
- 仓库 LICENSE 声明 “Computer code and derivative works generated by the geoBoundaries project are released under … CC BY 4.0”，这与数据逐条许可不同，不能混用。

**规模与分布（2026-12-04 live catalog，719 条记录）**：

24 种许可字符串，覆盖全部 719 条记录；下表按记录数排序。标志来自 `geoBoundaryBot/dta/gbLicenses.csv`（固定提交，36 行矩阵），是元数据，不是法律意见。

| 许可字符串 | 记录数 | gbOpen | 署名 | ShareAlike | 可再分发 | 需注明修改 | 特殊用途限制 |
|---|---:|---|---|---|---|---|---|
| Open Data Commons Open Database License 1.0 | 213 | Yes | Yes | Yes | Yes | Yes | Yes |
| Creative Commons Attribution 4.0 International (CC BY 4.0) | 111 | Yes | Yes | No | Yes | Yes | No |
| Public Domain | 102 | Yes | No | No | Yes | No | No |
| Creative Commons Attribution 3.0 Intergovernmental Organisations (CC BY 3.0 IGO) | 95 | Yes | Yes | No | Yes | Yes | No |
| Creative Commons Attribution 4.0 (CC BY 4.0) | 53 | Yes | Yes | No | Yes | Yes | No |
| Creative Commons Attribution-ShareAlike 2.0 | 33 | Yes | Yes | Yes | Yes | Yes | No |
| CC0 1.0 Universal (CC0 1.0) Public Domain Dedication | 25 | Yes | No | No | Yes | No | No |
| Creative Commons Attribution 3.0 License | 21 | Yes | Yes | No | Yes | Yes | No |
| Creative Commons Attribution 2.5 Generic | 17 | Yes | Yes | No | Yes | No | No |
| Creative Commons Attribution-ShareAlike 3.0 Unported | 10 | Yes | Yes | Yes | Yes | Yes | No |
| Etalab Open License 2.0 | 10 | Yes | Yes | No | Yes | Yes | No |
| Other - Direct Permission | 5 | Yes | Yes | Yes | Yes | Yes | Yes |
| Open Government Licence v3.0 | 4 | Yes | Yes | No | Yes | No | No |
| Federal Office of Topography swisstopo License | 4 | Yes | Yes | No | Yes | No | Yes |
| Data license Germany - Attribution - Version 2.0 | 4 | Yes | Yes | No | Yes | Yes | No |
| Open Government Canada 2.0 | 2 | Yes | Yes | No | Yes | No | No |
| Open Data Commons Public Domain Dedication and License (PDDL) v1.0 | 2 | Yes | No | No | Yes | No | No |
| Creative Commons Attribution 2.5 India (CC BY 2.5 IN) | 2 | Yes | Yes | No | Yes | Yes | No |
| National Institute of Statistics (INE) Data License | 1 | No | Yes | Yes | Yes | Yes | No |
| Open Data Commons Attribution License 1.0 | 1 | Yes | Yes | No | Yes | No | No |
| Korea Open Government License Type 1 (Source Indication) | 1 | Yes | Yes | No | Yes | Yes | No |
| Other - Humanitarian | 1 | Yes | Yes | Yes | Yes | Yes | Yes |
| Singapore Open Data License Version 1.0 | 1 | Yes | Yes | No | Yes | No | No |
| Pixabay License for Content | 1 | Yes | No | No | Yes | No | Yes |

- 合计 719/719；24 种字符串全部匹配 `gbLicenses.csv` 的 `license_name`，无未匹配项。
- 非标准/需人工复核（37 条）：Etalab 2.0（10）、OGL v3.0（4）、swisstopo（4）、DL-DE-BY 2.0（4）、Open Government Canada 2.0（2）、CC BY 2.5 IN（2）、INE（1）、ODC-By 1.0（1）、KOGL Type 1（1）、Other - Humanitarian（1）、Singapore ODL 1.0（1）、Pixabay（1）、Other - Direct Permission（5）。`gbLicenses.csv` 标志不能替代许可原文。
- 带 share-alike 的记录共 256 条：ODbL 213 + CC BY-SA 2.0 33 + CC BY-SA 3.0 10。合并/裁剪/简化后导出可能构成 Derivative Database，必须同许可 + 署名；仅署名不足。
- `lSpecialUseRestrictions=Yes` 的许可（ODbL、Other - Direct Permission、Other - Humanitarian、swisstopo、Pixabay）不能只靠 attribution 处理，必须逐条读限制。
- 当前只有 `gbOpen` 可用；`gbAuthoritative`/`gbHumanitarian` 端点 404，catalog 的 products 均为 `['gbOpen']`。README 的“可替换产品”说法已过时。
- CGAZ 的 9 个复合文件（ADM0–ADM2 × GeoJSON/GPKG/ZIP）没有 per-composite metadata/license；其义务是各组成记录许可的并集，不能作为单一许可数据集呈现。
- `releaseData/geoBoundariesOpen-meta.csv` 有 715 行，URL scheme 被剥离、`licenseDetail` 被清洗；live catalog 更好，但仍有 9 条 `licenseSource` 无 scheme、1 条 `https:https://...` 畸形。不要用 CSV 作为许可事实源。

### 3.3 OpenStreetMap — VERIFIED（ODbL；版权页不可达）

OSMF 官方署名指南：<https://osmfoundation.org/wiki/Licence/Attribution_Guidelines>

原文：

> “OpenStreetMap (OSM) data is distributed under the Open Database License (ODbL). If you want to use OpenStreetMap data in something you create and distribute, you must attribute OpenStreetMap.”

> “Attribution must be to ‘OpenStreetMap’.”

> “The historical forms of attribution ‘© OpenStreetMap contributors’ or ‘© OpenStreetMap’ are acceptable.”

> “Databases: You must include attribution to OpenStreetMap and either the text of the ODbL or a link to it as part of the database, derivative database, or database as part of a collective database.”

ODbL 1.0 原文：<https://opendatacommons.org/licenses/odbl/1-0/>

关键条款：

> 2.1 “These rights explicitly include commercial use, and do not exclude any field of endeavour.”

> 4.4 “Any Derivative Database that You Publicly Use must be only under the terms of: i. This License; …”

> 4.5 “Using this Database, a Derivative Database, or this Database as part of a Collective Database to create a Produced Work does not create a Derivative Database for purposes of Section 4.4.”

判断：

- 商用允许；但再分发 OSM 派生数据库必须继续使用 ODbL（或兼容许可），并提供 ODbL 文本/链接与署名。
- 仅把 OSM 数据用于“Produced Work”（如渲染地图）不等于创建 Derivative Database；但把边界抽取、裁剪、合并成新的可再分发数据库，通常属于 Derivative Database。
- 与 CC BY 4.0 数据混合时，ODbL 的 share-alike 可能“传染”整个派生数据库；GeoBoundary 不应静默合并，必须让用户明确选择许可策略。
- `openstreetmap.org/copyright` 在本环境不可达，但 OSMF 指南与 ODbL 原文均为官方来源，足以支持上述结论。

### 3.4 Overture Maps — VERIFIED（Divisions 为 ODbL）

官方 FAQ：<https://overturemaps.org/about/faq/>

原文：

> “Overture prefers permissive open licenses and will use the Community Database License Agreement – Permissive v2 (CDLA) whenever possible. However, we incorporate open data from many different sources, some of which carry different licenses and different requirements.”

> “Several Overture data themes carry the Open Database License v1.0 (ODbL). These themes use data from OpenStreetMap and constitute a ‘Derivative Database’ as defined under ODbL v1.0.”

官方 attribution 页面：<https://docs.overturemaps.org/attribution/>

Divisions 主题原文：

> “License for theme: ODbL”

> “© OpenStreetMap contributors. Available under the Open Database License.”

> “geoBoundaries. Available under CC BY 4.0.”

> “Esri Community Maps contributors. Available under CC BY 4.0.”

> “Land Information New Zealand (LINZ). Available under CC BY 4.0.”

判断：

- **wkls 使用 Overture Divisions**，因此通过 wkls 获取的行政边界属于 ODbL 数据，而不是“零许可负担”的数据。
- Overture Divisions 同时包含 geoBoundaries、Esri、LINZ 的 CC BY 4.0 内容；再分发时需同时满足 ODbL 与 CC BY 署名。
- 不能因为 Overture “偏好 CDLA-Permissive 2.0” 就推断 Divisions 也是 CDLA；必须以主题级 attribution 为准。
- Overture 只保留最近两个 release（该说法来自 wkls README，属实现层证据，非许可条款）；版本固定与长期可复现性需要 GeoBoundary 自己锁版本/缓存。

### 3.5 GADM — INSUFFICIENT_EVIDENCE

- 官方许可页 `https://gadm.org/license.html` 与首页 `https://gadm.org/` 在 2026-12-04 均连接超时（IPv4 `115.126.100.160:443`），未取得原文。
- 因此本文**不写入 GADM 的具体许可条款**（包括学术/商业/再分发限制），也不基于记忆作判断。
- 处置：在官方文本可核实前，GADM 只能作为“候选但未批准”的数据源；不得实现自动下载、缓存再分发或打包。若必须使用，需人工核实许可并记录证据。

### 3.6 参考项目的许可处理缺陷（跨项目观察）

| 项目 | 观察 | 对 GeoBoundary 的含义 |
|---|---|---|
| geoBoundaries | 719 条记录 24 种许可；只有 gbOpen；CGAZ 无元数据；CSV 有 URL 清洗/畸形 | 必须逐条记录许可；复合输出做义务并集；不宣称单一许可 |
| pygeoboundaries | MIT 包内 `countries_iso_dict.py` 来自 `stefangabos/world_countries`（CC-BY-SA-4.0），仅有一行版权注释 | 不复制该字典；用 pycountry 或从 catalog 派生 ISO 集合 |
| geoBoundaryBot | 无 LICENSE；GitHub license=null | 不复制代码/CSV/PDF；只把检查清单转写为 Skill 并链接官方来源 |
| gisMcp | MIT 代码；所有数据下载 wrapper 无 license/attribution | 不能把“代码 MIT”误当“数据可用”；每个输出必须带数据许可 |
| geo-mcp-servers | `access` 一个枚举混合 server license 与 data openness；drift 只看 GitHub SPDX | 拆成 software_license 与 dataset_license 两个轴 |
| geodatasets | 78 条中 61 条 license 为 `NA`；只有少量 Natural Earth/ABS/NYC | `NA` 不是授权；不能作为生产边界注册表 |
| GeoDataCatalog | 软件 MIT；Source/产品模型无 license 字段 | 获取层不承担许可合规；GeoBoundary 自己补 |

## 4. 组合与兼容性风险

| 组合 | 风险 | 处置 |
|---|---|---|
| Natural Earth + geoBoundaries | 条件性：PD/CC0/CC BY 记录可宽松导出；若选中 ODbL/CC BY-SA 记录，合并导出构成 Derivative Database | PD 可与任意输出兼容；ODbL/CC BY-SA 记录必须同许可 + 署名，仅署名不足；导出前按记录检查 |
| geoBoundaries(CC BY) + OSM(ODbL) | 高：ODbL share-alike 可能覆盖派生库 | 默认禁止自动合并；要求用户显式选择 ODbL 兼容策略 |
| wkls/Overture Divisions + geoBoundaries | 高：Overture Divisions 本身是 ODbL | 视为 ODbL 派生库；同时保留 CC BY 署名 |
| GADM + 任意 | 未知 | 在许可核实前禁用 |
| Natural Earth + OSM | 中：海岸线/边界叠加可能产生派生库 | 只做可视化叠加时按 Produced Work 处理；导出合并数据时提示 ODbL |

## 5. 对 Skills + MCP 架构的硬约束

GeoBoundary 定位为 Skills + MCP 组合层，许可能力应体现为“证据与策略”，而不是重新实现法律判断：

1. **每个图层返回许可对象**：`license_name`、`license_url`、`attribution_text`、`commercial_use`、`redistribution_allowed`、`share_alike`、`must_indicate_changes`、`special_use`、`source_url`、`verified_at`、`evidence`。未知值用 `null`，不得填默认“允许”。
2. **选源时许可是一等约束**：`plan_boundary` 应返回候选来源的许可差异与拒绝理由；用户可指定 `license_policy`（如 `commercial_ok`、`share_alike_ok`、`no_odbl`）。
3. **MCP 工具不打包数据**：运行时下载到本地缓存；发行包只含代码与 schema。原始文件不可变，派生文件保留来源与许可。
4. **Skill 负责解释与阻断**：当用户要求合并 ODbL 与 CC BY 数据、或要求去掉署名时，Skill 必须明确提示义务并停止，而不是让工具静默成功。
5. **FetchReceipt/DatasetLockfile 记录许可证据**：包括许可名称、来源 URL、获取时间、原文引用、归属文本、share-alike、must_indicate_changes、special_use；支持离线复核。
6. **CI 许可门禁**：依赖许可扫描 + 测试数据许可清单；禁止把 `license = "NA"` 当作可用。
7. **明确非法律意见**：Skill 的措辞应是“官方条款显示……”，并链接原文；复杂场景建议用户咨询法律顾问。

## 6. 未决问题

1. GADM 的确切许可与自动下载限制（官方页不可达）。
2. geoBoundaries 逐条许可记录的完整性与准确性（存在 licenseText 指向错误文件的记录）。
3. ODbL 对“边界裁剪/简化后导出”的 Derivative Database 判定，需要按具体使用方式评估。
4. Overture Divisions 的版本保留策略与长期可复现性（release 只保留两个）。
5. GeoBoundary 自身代码/文档采用何种开源许可（建议代码 Apache-2.0 或 MIT；需项目所有者决定）。
6. 依赖树中 GDAL 第三方组件的完整许可清单与再分发义务。
7. 运行时依赖（pyarrow/httpx/requests/pooch/osmnx/antimeridian/pycountry）尚未逐项读 LICENSE 原文；CI 门禁前需完成。M2 已核对包元数据：pycountry LGPL-2.1-only、antimeridian Apache-2.0、wkls Apache-2.0、osmnx MIT，详见 `docs/architecture/m2-verification.md` §3。
8. 测试 fixture 的数据许可/归属清单尚未建立；优先使用 PD/CC0 或合成数据，其他记录只存哈希 + 获取说明。

## 7. 来源索引

| 来源 | URL | 访问日期 | 用途 |
|---|---|---|---|
| Natural Earth Terms of Use | https://www.naturalearthdata.com/about/terms-of-use/ | 2026-12-04 | 公有领域、商用、署名 |
| geoBoundaries 首页 | https://www.geoboundaries.org/ | 2026-12-04 | CC BY 4.0 / ODbL、逐条证据 |
| geoBoundaries API 文档 | https://www.geoboundaries.org/api.html | 2026-12-04 | boundaryLicense/licenseSource 字段 |
| geoBoundaries API CHN ADM1 | https://www.geoboundaries.org/api/current/gbOpen/CHN/ADM1/ | 2026-12-04 | 逐条许可实例 |
| geoBoundaryBot gbLicenses.csv | https://github.com/wmgeolab/geoBoundaryBot/blob/main/dta/gbLicenses.csv | 2026-12-04 | 许可矩阵与元数据缺陷 |
| OSMF Attribution Guidelines | https://osmfoundation.org/wiki/Licence/Attribution_Guidelines | 2026-12-04 | ODbL、署名要求 |
| ODbL 1.0 | https://opendatacommons.org/licenses/odbl/1-0/ | 2026-12-04 | share-alike、商用、集体库 |
| Overture FAQ | https://overturemaps.org/about/faq/ | 2026-12-04 | CDLA 偏好、ODbL 主题 |
| Overture Attribution | https://docs.overturemaps.org/attribution/ | 2026-12-04 | Divisions = ODbL |
| GADM License | https://gadm.org/license.html | 2026-12-04 | 连接超时，未取得 |
| GDAL LICENSE.TXT | https://github.com/OSGeo/gdal/blob/master/LICENSE.TXT | 2026-12-04 | MIT 风格 + 第三方组件 |
| Matplotlib LICENSE | https://github.com/matplotlib/matplotlib/blob/main/LICENSE/LICENSE | 2026-12-04 | Matplotlib 自有协议 |
