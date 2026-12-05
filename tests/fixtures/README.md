# 测试 fixture 说明

仅用于离线测试与契约验证，来源为 geoBoundaries 官方 API（snapshot `1c423398df24ddf6e730b116567d2181c9782778d0459c3f3b76ca2f9f12b6bc`，catalog version `gb80`），获取日期 2026-12-04。数据不随发行包分发；每个文件保留原始许可与归属。

| fixture | 要素数 | admUnitCount | 许可 | 上游来源 |
|---|---:|---:|---|---|
| `SEN_ADM1` | 14 | 14 | Creative Commons Attribution 3.0 IGO | Government of Senegal, OCHA ROWCA |
| `CHN_ADM1` | 34 | 34 | Public Domain | geoBoundaries, Wikimedia Commons |
| `FRA_ADM2` | 96 | 96 | Etalab Open License 2.0 | IGN (geoservices.ign.fr) |

## 文件

- `SEN_ADM1/metadata.json`、`SEN_ADM1/boundary.geojson`
- `CHN_ADM1/metadata.json`、`CHN_ADM1/boundary.geojson`
- `FRA_ADM2/metadata.json`、`FRA_ADM2/boundary.geojson`
- `catalog.json`：裁剪后的 catalog，包含 SEN/CHN/FRA 与歧义测试国家（GIN/GNB/GNQ/PNG）。
  其中 osm-boundaries 的 `apiKey` 是上游 catalog 的公开下载链接字段，不是本项目凭据；
  测试不调用该 URL。
- `fixtures.json`：每个 fixture 的源 URL、许可、要素数与 SHA-256。

## 归属

- geoBoundaries：<https://www.geoboundaries.org/>（CC BY 4.0 / 逐条许可）。
- 每个 fixture 的许可与 `licenseSource` 见对应 `metadata.json` 及 `fixtures.json`。
- 测试只读取这些文件，不再分发或修改原始数据。

# Natural Earth fixture

`naturalearth/` 为 Natural Earth v5.1.2 的 SEN 子集，用于离线测试哈希校验、ISO 过滤、AOI 裁剪与导出。数据为 Public Domain；fixture 只保留测试所需字段。

| fixture | 层级 | 比例尺 | 要素数 | 源文件 SHA-256 |
|---|---|---:|---:|---|
| `SEN_ADM0.zip` | ADM0 | 110m | 1 | `0f243aeac8ac6cf26f0417285b0bd33ac47f1b5bdb719fd3e0df37d03ea37110` |
| `SEN_ADM1.zip` | ADM1 | 10m | 14 | `efc59726337323058f9446210adc96673179cd344e053666ee3d28cb58ba2b05` |

- 源：`https://naciscdn.org/naturalearth/5.1.2/{scale}/cultural/`
- `fixtures.json` 记录源 URL、源文件哈希、派生 zip 哈希与要素数。
- 归属：Made with Natural Earth. Free vector and raster map data @ naturalearthdata.com.
- 派生 zip 仅含 `.shp/.shx/.dbf/.prj/.cpg`，不随发行包分发。

# Antimeridian fixture

`antimeridian/antimeridian.geojson` 为手工构造的合成几何，不含真实数据或第三方许可：
一个跨 180° 的多边形、一个带内环空洞的多部件、一个自相交多边形。用于验证
`antimeridian.fix_geojson` 与 `shapely.make_valid` 的处理策略与计数。
