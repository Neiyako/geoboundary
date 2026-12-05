# 数据源

数据源注册表随包分发在 `src/geoboundary/data/sources.json`，并原样通过 MCP resource `geoboundary://sources` 暴露。`fetch_boundary` 的 `source` 参数只接受注册表中的 active 来源；未知来源返回 `invalid_input`。

| `source` | 层级 | 变体/比例尺 | 可选 extra | 许可 | 时效 |
|---|---|---|---|---|---|
| `geoboundaries` | ADM0–ADM5 | `simplified`、`full` | 无 | 逐条记录；gbOpen 常见 CC BY 4.0 / ODbL | catalog version + `snapshotId` |
| `naturalearth` | ADM0、ADM1 | `10m`、`50m`、`110m` | 无 | Public Domain | Natural Earth v5.1.2，固定文件 SHA-256 |
| `wkls` | country / dependency / region / county / localadmin / locality | GeoJSON | `overture` | ODbL 1.0 + CC BY 4.0（义务并集，share-alike） | Overture release（自动检测或 `WKLS_OVERTURE_VERSION` 固定） |
| `osm` | `admin_level=2..12`（按查询实际返回） | GeoJSON | `osm` | ODbL 1.0（share-alike） | live OSM，每次查询当前数据 |
| `cgaz` | ADM0–ADM2 | zip（内部 GeoJSON/GPKG/SHP） | 无 | 复合数据，无 per-composite license；义务为组成记录许可并集 | main 分支未固定 release；下载哈希写入 lockfile |
| `tianditu` | ADM0–ADM3（按名称查询） | GeoJSON（WKT 边界） | 无（需 `TIANDITU_TOKEN`） | 天地图服务条款；导出前人工复核 | live 天地图 v2 API |

## 1. geoBoundaries

- 适配器：`src/geoboundary/sources/geoboundaries.py`。
- catalog：`https://www.geoboundaries.org/api/catalog/current/boundaries`。
- 逐条 metadata：`https://www.geoboundaries.org/api/current/gbOpen/{iso3}/{adm}/`。
- 层级：`normalize_adm()` 接受 `ADM0`–`ADM5`；实际可用层级以 catalog 为准，`resolve_region` 会写入候选的 `definition_note`。
- 变体：`simplified`（默认）与 `full`；每个变体对应 metadata 中的不同下载字段。
- 完整性：下载后比较 `feature_count` 与 `admUnitCount`，不一致直接抛 `feature_count_mismatch`，拒绝交付可能被截断的数据。
- 许可：逐条读取 `boundaryLicense / licenseSource / licenseDetail`，并用 `license_flags()` 做标准映射；非标准许可保持 `None`，导出默认阻断。catalog 实测存在 24 种许可字符串，不能假设统一许可。
- 限制：
  - 不支持 `bbox` 裁剪；传 `bbox` 会返回 `invalid_input`。
  - 默认下载上限 200 MiB（`GeoBoundariesSource.fetch(max_bytes=200 * 1024 * 1024)`）。
  - `metadata()` 直连使用 `httpx.Client.get`；429 落为 `http_error`，超时落为 `network_error`。`rate_limited` / `timeout` 只在 `security.download` 路径生效（见 [error-codes.md](architecture/error-codes.md) §9）。
- 真实获取证据见 [m1-verification.md](architecture/m1-verification.md)。

## 2. Natural Earth

- 适配器：`src/geoboundary/sources/naturalearth.py`。
- 版本：`NE_VERSION = "5.1.2"`；文件从 `https://naciscdn.org/naturalearth/5.1.2/` 下载。
- 文件哈希：`NATURAL_EARTH_FILES` 固定了 ADM0/ADM1 × 10m/50m/110m 的 SHA-256 与大小；哈希不匹配即抛 `checksum_mismatch`，不降级为“下载最新”。
- 层级：仅 `ADM0`、`ADM1`；更细层级返回 `invalid_input` 并建议改用 geoBoundaries。
- 比例尺：`10m`（默认）、`50m`、`110m`。ADM1 的 50m/110m 仅覆盖部分国家；无记录时返回 `not_found` 并提示优先用 10m。
- AOI：支持 `bbox=[minx, miny, maxx, maxy]`；裁剪会显式记录 `clip_dropped`，完全落在框外的要素被丢弃并写入 warning。bbox 与边界无交集时返回 `not_found`。
- 完整性：Natural Earth 不发布 `admUnitCount`；每次 fetch 都写入“无法据此断言国家内单元完整性”的 warning。
- 许可：`Public Domain`，`license_flags()` 映射为可商用、可再分发、无 share-alike；仍保留 attribution 与来源哈希。
- 限制：默认下载上限 200 MiB；`variant` 参数不使用，传非 `simplified` 会被拒绝并提示改用 `scale`。

## 3. wkls（Overture Maps Divisions）

- 适配器：`src/geoboundary/sources/wkls.py`。
- 可选依赖：`uv sync --dev --extra overture`（`pyproject.toml` 中 extra 名为 `overture`，依赖 `wkls>=1.4,<2`）。未安装时抛 `missing_optional_dependency`（`recoverable=True`），`resolve_region` 只跳过该来源并写 warning。
- 解析：读取本地元数据；支持 `country`、`dependency`、`region`、`county`、`localadmin`、`locality`。查询可带限定词（如 `Franklin, PA`），候选含 `source`、`level`、`parent`、`id`、`path`、`bbox`、`evidence`。
- 取数：`fetch_boundary(source="wkls", region_ref=<candidate.path>)`；`parse_wkls_id()` 从 path 中提取 UUID。产物为单要素 GeoJSON。
- 版本：`_overture_version()` 优先读 `module.overture_version()`，否则读环境变量 `WKLS_OVERTURE_VERSION`；均无则为 `None`。
- 许可：`Overture Maps Divisions (ODbL 1.0 + CC BY 4.0)`；`share_alike=True`、`must_indicate_changes=True`、`special_use=True`。义务是 OSM（ODbL）与 geoBoundaries/Esri/LINZ（CC BY 4.0）等来源的并集。
- 限制：
  - `wkls` 的 `resolve()` 只读本地元数据；按 id 取几何才访问 Overture。
  - M2 验收记录明确：实时 `by_id(...).geojson()`（Overture S3 / SedonaDB）尝试超过 10 分钟无返回，记为 `NOT_RUN`；按 id/path 取几何的代码路径仅由 fake `by_id` 测试覆盖。见 [m2-verification.md](architecture/m2-verification.md) §2.1 / §4。
  - 不得把 Overture 结果当作官方行政边界。

## 4. OSM（osmnx）

- 适配器：`src/geoboundary/sources/osm.py`。
- 可选依赖：`uv sync --dev --extra osm`（extra 名 `osm`，依赖 `osmnx>=2.2,<3`）。未安装时抛 `missing_optional_dependency`（`recoverable=True`）。
- 解析：`OsmSource.resolve()` 用 `osmnx.geocode_to_gdf(..., which_result=None)` 返回**多边形**候选；Point/centroid 被丢弃。候选 `path` 形如 `osm:R12982139`，`id` 形如 `R12982139`。
- 取数：`fetch_boundary(source="osm", region_ref=<place>, osm_ref=<candidate.id>, admin_level=<可选>)`。
  - `osm_ref` 接受 `R123` / `W123` / `N123`，也接受 `osm:` 前缀；无前缀默认按 `R` 处理（`parse_osm_ref`）。
  - `fetch()` 使用 `features_from_place(place, tags={"boundary": "administrative", ...})`；多候选且未给 `osm_ref` 时抛 `AmbiguousRegionError`（`ambiguous_region`，携带 candidates）。
  - 只接受 Polygon/MultiPolygon；Point/centroid 或无多边形返回 `not_found` / `invalid_input`，不会用点代替边界。
- 许可：`Open Database License (ODbL) 1.0`；`share_alike=True`、`must_indicate_changes=True`。必须保留 `© OpenStreetMap contributors`。
- 限制：
  - live Nominatim/Overpass；受网络、速率限制与社区数据完整度影响。M2 记录：宽查询超过 4 分钟未返回，窄查询成功；Overpass 延迟属于外部限制。见 [m2-verification.md](architecture/m2-verification.md) §2.3 / §4。
  - osmnx 缓存目录被改到 `~/.geoboundary/cache/osm`，避免污染工作目录。
  - `admin_level` 缺失时会给 warning；仍可能取到非目标层级，需人工核对。

## 5. CGAZ（geoBoundaries 复合数据）

- 适配器：`src/geoboundary/sources/cgaz.py`。
- 层级：`ADM0`、`ADM1`、`ADM2`（`CGAZ_LEVELS`）。
- 下载：`https://github.com/wmgeolab/geoBoundaries/raw/main/releaseData/CGAZ/geoBoundariesCGAZ_{ADM}.zip`。
- 触发：`fetch_boundary(source="cgaz")` **恒走异步 job**；`region_ref` 必须是 `global` / `all` / `world` / `*`，不能按国家/地区裁剪，也不能传 `bbox`。
- 大小：默认下载上限 800 MiB（`DEFAULT_MAX_BYTES`）；归档内数据支持 GeoJSON/GPKG/SHP，必须恰好一个数据文件，否则 `archive_schema_error` 或 `archive_ambiguous`。
- 许可（关键 caveat）：
  - CGAZ **没有 per-composite metadata/license**；不得宣称单一许可。
  - `cgaz_license_evidence()` 把所有权限标志保持 `None`，`name="CGAZ composite (per-record licenses; union)"`。
  - `export_boundary` 默认因 `license_blocked` 阻断；只有人工回溯组成记录许可、用户明确确认后，才可考虑 `confirm_unknown_license=True`，且交付必须披露未知项与复核人。
- 版本：`CGAZ_RELEASE = "CGAZ main (unpinned)"`；下载后把归档 SHA-256 写入 manifest/lockfile，用字节哈希固定本次输入。
- 真实下载证据：M4 验收 `GEOBOUNDARY_LIVE=1 ... tests/live/test_live_sources.py tests/unit/test_cgaz.py::test_live_fetch_cgaz_adm0 -m live` → `2 passed`；CGAZ ADM0 真实下载、解压、`feature_count>100`、manifest + lockfile 均验证。见 [m4-verification.md](architecture/m4-verification.md) §2.3。

## 6. 自然区域（不是数据源）

- 注册表：`src/geoboundary/data/natural_regions.json`；MCP resource `geoboundary://natural-regions`。
- 只提供策展定义、来源与版本；`RegionCandidate.fetchable=false`，`bbox=None`，没有 geometry/coordinates 字段。
- `resolve_region` 命中自然区域时固定返回 `ambiguous`，并提示用户确认定义；系统**不会生成多边形**。
- 若用户需要几何，必须另选一个明确数据集并记录定义差异。

## 7. 可选 extras

`pyproject.toml` 定义三个 extra：

| extra | 安装命令 | 作用 | 未安装时 |
|---|---|---|---|
| `quality` | `uv sync --dev --extra quality` | GeoQC 质量后端（固定 git commit） | `validate_boundary` 回退 `backend="builtin"`，不报错 |
| `overture` | `uv sync --dev --extra overture` | wkls / Overture Divisions | `missing_optional_dependency`；`resolve_region` 只跳过该来源并写 warning |
| `osm` | `uv sync --dev --extra osm` | osmnx / OSM 行政边界 | `missing_optional_dependency`；`resolve_region` 只跳过该来源并写 warning |

## 8. 许可映射与导出门禁

`licensing.license_flags()` 只对以下标准许可给出确定标志：

| 许可特征 | commercial_use | redistribution_allowed | share_alike | must_indicate_changes |
|---|---|---|---|---|
| ODbL / Open Database License | True | True | True | True |
| Public Domain / CC0 | True | True | False | False |
| CC BY-SA | True | True | True | True |
| CC BY | True | True | False | True |
| 其他 / `NA` / 空 | None | None | None | None |

`summarize_licenses()`：

- 没有许可证据 → `blocked=True`；
- 未知或未验证许可 → 默认阻断；`allow_unknown=True`（MCP 的 `confirm_unknown_license`）只放行并保留 warning；
- `redistribution_allowed=False` → 始终阻断；
- 多许可输出取义务并集，`attribution` 去重保留，`share_alike` / `must_indicate_changes` 任一为真即整体为真。

导出细节见 [api.md](api.md) 的 `export_boundary` 与 [troubleshooting.md](troubleshooting.md) 的许可阻断条目。

## 9. 天地图（官方）与几何精度

- 适配器：`src/geoboundary/sources/tianditu.py`；`source="tianditu"`，`region_ref` 传行政区名称（如 `江苏省`）。
- 需要 `TIANDITU_TOKEN`（在 <https://console.tianditu.gov.cn/api/key> 申请）。未配置时报
  `missing_config`，不回退到其他源，避免静默降低精度。
- 天地图 WAF 会拒绝 Python 的 TLS 指纹（HTTP 418）；默认使用系统 `curl` 传输，token 经
  stdin 配置传入，不写入 manifest。没有 curl 时报 `missing_tool`。
- 坐标系为 CGCS2000，与 WGS84 差异小于 1 m，按 EPSG:4326 记录并在 manifest 注明。
- 许可：天地图服务条款；许可证据保持 unknown，`export_boundary` 默认阻断，需人工复核后确认。
- 精度画像：fetch 与 validate 都会记录 `processing.precision` / `geometry.precision`：
  顶点数、平均段长、最长段、面积、最粗要素；最粗要素平均边长超过 5 km 时 WARN。
- 江苏实例（2026-12-05 实测）：

  | 来源 | 顶点 | 平均段长 | 面积 |
  |---|---|---|---|
  | geoBoundaries CHN ADM1（simplified / full） | 110 / 111 | 20.2 km | 97,815 km² |
  | Natural Earth 10m ADM1 | 1,441 | 1.97 km | 100,091 km² |
  | 天地图官方（江苏省） | 1,148 | 2.41 km | 102,737 km² |

- 中国制图优先顺序：本地官方 SHP（国家基础地理信息中心 1:100 万 BOUA）> 天地图官方 >
  Natural Earth 10m > geoBoundaries。国家基础地理信息中心的 SHP 需实名登录
  <https://www.webmap.cn/> 下载；仓库不自带该数据。
- 本地官方 SHP 可直接用 `validate_boundary` 读取；`export_boundary` 需要数据集 manifest，
  原始 SHP 不属于 fetch 产物，需先转成 GeoJSON/GeoPackage 并走 `fetch` 或手工 manifest。
  绘图脚本支持 `--jiangsu-shp` 与 `--jiangsu-city-shp`，优先于任何在线源。
- 国界注意：Natural Earth ADM0 按麦克马洪线绘制，藏南缺失约 9 万 km²，不能用于公开地图。
  多要素地图脚本对青藏高原的国界/省界使用「`maps/data/china_boundary/provinces.geojson`
  本地官方数据 > 阿里云 DataV 行政区划（源自高德开放平台，含藏南、台湾与南海诸岛，
  九段线为独立 `100000_JD` 要素）」，不再回退 Natural Earth；公开前须按
  《地图管理条例》送审，审图号通过样式文件 `review_number` 字段标注。
