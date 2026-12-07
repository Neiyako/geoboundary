# 多要素地图

`scripts/render_multielement_maps.py` 绘制江苏省、青藏高原、德国与山东省的制图样例，
数据只从 `maps/data/` 读取或下载到该目录，产物写入 `maps/out/`（两者均被 `.gitignore` 忽略）。

## 运行

```bash
uv run --with matplotlib python scripts/render_multielement_maps.py
uv run --with matplotlib python scripts/render_multielement_maps.py --region jiangsu
uv run --with matplotlib python scripts/render_multielement_maps.py --region germany
uv run --with matplotlib python scripts/render_multielement_maps.py --region shandong
uv run --with matplotlib python scripts/render_multielement_maps.py --palette muted
uv run --with matplotlib python scripts/render_multielement_maps.py \
  --style maps/style.example.json --region jiangsu
uv run --with matplotlib python scripts/render_multielement_maps.py --region jiangsu \
  --review-number "GS(2026)XXXX号"
uv run --with matplotlib python scripts/render_multielement_maps.py --list-palettes
# 使用本地官方边界（省界 + 地级市界），优先于在线源
uv run --with matplotlib python scripts/render_multielement_maps.py --region jiangsu \
  --jiangsu-shp /path/to/jiangsu.shp --jiangsu-city-shp /path/to/cities.shp
```

江苏边界按「`--jiangsu-shp` 本地官方数据 > 天地图（`TIANDITU_TOKEN` 或 `maps/data/tianditu`
缓存）> Natural Earth 10m > geoBoundaries」顺序选取，实际来源写入
`maps/out/map_metadata.json` 与图面注记。

德国：国界 `Natural Earth 10m ADM0`，16 州界 `Natural Earth 10m ADM1`（经 `geoboundary`
获取并校验 SHA-256），州名用 ADM1 的中文名称标注在官方 label point。
山东：省界 `Natural Earth 10m ADM1`；16 个地级市界取 OpenStreetMap（ODbL，Nominatim），
缓存于 `maps/data/osm/shandong_prefectures.geojson`，市名与市界一并标注。

## 制图要素

- 指北针、黑白分段比例尺、数字比例尺、经纬网与边缘经纬度标注；
- 缩略附图：国界/省界作底，主图区域高亮，虚线框标出主图范围；青藏高原插图另附
  "南海诸岛"附图，中国轮廓含藏南与台湾；
- 青藏高原图：1000 m 间隔等高线、8 座山峰峰顶高程、冰川、按行政级别分级的城镇符号，
  线型按"国界 > 省界 > 高原范围"分级；
- 版式紧凑：图框按地图真实宽高比排布，不留横向/纵向空白；右栏自上而下放缩略附图、
  图例、纵向高程色带；比例尺移出图框，放在图幅下方；标题、来源注记分栏放置；
- 配色：`classic`、`muted`、`contrast` 三套预设，可逐色覆盖；
- 图层开关：地形晕渲、国界、省界、县界、河流、湖泊、冰川、等高线、山峰、城镇、各类注记、
  图例、色带、经纬网、比例尺、指北针、缩略附图、南海诸岛附图、标题、来源注记；
- 自定义边界叠加（GeoJSON/GeoPackage）与任意经纬度标注。

## 样式文件

`--style` 指向一个 JSON，深合并到默认配置；`--palette` 优先级高于文件里的 `palette`。
完整可运行示例见 [`style.example.json`](style.example.json)。

| 键 | 作用 |
|---|---|
| `palette` | 配色预设：`classic` / `muted` / `contrast` |
| `colors` | 覆盖单个颜色：`terrain`（色带停靠点）、`sea`、`river`、`lake`、`lake_edge`、`coast`、`region`、`admin`、`country`、`province`、`city_fill`、`city_edge`、`mountain`、`text`、`subtitle`、`graticule` |
| `elements` | 布尔开关，见上方图层清单 |
| `graticule.jiangsu` / `graticule.tibetan` / `graticule.germany` / `graticule.shandong` | 经纬网间隔（度） |
| `layout.<region>` | `map_height_in`、`left_in`、`rail_in`、`top_in`、`bottom_in`、`inset_width_in`、`legend_height_in`、`inset_extent`、`title`、`subtitle`、`output` |
| `layers.<region>` | `bbox`、`river_widths`、`lake_min_area_m2`、`scale_km` |
| `layers.overlays` | 自定义边界叠加，见下 |
| `labels.<region>` | `cities`、`extra_cities`、`lake_labels`、`province_labels`、`mountain_labels`、`physical`、`water`、`context`、`admin2_label`、`extra` |
| `review_number` / `review_numbers.<region>` | 中国国界图件审图号；江苏/青藏高原/山东生效，德国不适用。优先级：CLI `--review-number` > `review_numbers.<region>` > `layout.<region>.review_number` > `review_number`；中国区域未提供时渲染失败（fail closed） |
| `credit` | 制图单位，写入来源注记（默认 `GeoBoundary`） |

区域键为 `jiangsu`、`tibetan`、`germany` 或 `shandong`。`cities` 形如 `[名称, 经度, 纬度]`，会整体替换默认城市
清单；`extra` 用于追加任意标注：

```json
{
  "layers": {
    "overlays": [
      {
        "path": "data/my_boundary.geojson",
        "color": "#c1121f",
        "linewidth": 1.6,
        "linestyle": "--",
        "facecolor": "none",
        "label": "自定义边界"
      }
    ]
  },
  "labels": {
    "jiangsu": {
      "extra": [
        {"text": "示例标注", "lon": 119.5, "lat": 33.4, "size": 9, "rotation": 15}
      ]
    }
  }
}
```

叠加路径相对样式文件所在目录解析；`labels.<region>.extra` 的 `lon/lat` 为 WGS84 经纬度。

## 审图号

中国国界图件向社会公开前须按《地图管理条例》送审并标注审图号。提供方式按优先级从高到低：

1. CLI `--review-number`
2. 样式文件 `review_numbers.<region>`
3. 样式文件 `layout.<region>.review_number`
4. 样式文件 `review_number`

```json
{
  "review_numbers": {
    "jiangsu": "GS(2026)XXXX号",
    "shandong": "GS(2026)XXXX号",
    "tibetan": "GS(2026)XXXX号"
  }
}
```

江苏、青藏高原、山东会读取该字段并画在右下角；德国图不适用中国审图号。中国区域未提供时
渲染失败（fail closed），不会伪造审图号；`elements.review_number=false` 可显式关闭该图层。多区域制图建议用
`review_numbers` 分别指定，避免把同一审图号套到不同图件。新增中国区域需在
`layout.<region>.review_number_required` 显式声明适用性。

## 数据与产物

- 边界：江苏按「本地官方 SHP > 天地图 > Natural Earth 10m > geoBoundaries CHN ADM1/ADM2」
  顺序选取；青藏高原的国界与省界按「本地官方 SHP > 阿里云 DataV 行政区划」选取——
  Natural Earth 按麦克马洪线绘制、缺失藏南，**不能用作中国国界**。把官方 SHP 转为
  `maps/data/china_boundary/provinces.geojson`（属性含 `name`）即可离线替换；
  未提供时自动下载 DataV 全国行政区划（源自高德开放平台，含藏南、台湾与南海诸岛，
  含 `100000_JD` 九段线要素）并缓存于 `maps/data/china_boundary/`；
- 德国国界/16 州界、山东与邻省省界用 Natural Earth 10m ADM0/ADM1（经 `geoboundary`
  获取并校验 SHA-256）；山东 16 个地级市界用 OpenStreetMap（ODbL，Nominatim，缓存于
  `maps/data/osm/shandong_prefectures.geojson`）；高原范围：Zenodo 6784501（CC BY 4.0）；
- 冰川：Natural Earth 10m glaciated areas（Public Domain）；水系：Natural Earth 10m；
  青藏高原城镇点位用显式权威坐标（不再取 NE places，其 Gar 偏北约 50 km），按
  「自治区首府/省会 > 地级市 > 州/地区驻地与县级城镇」三级符号；山东主要河流用
  OpenStreetMap（ODbL）补齐；
- 地形：AWS elevation-tiles-prod terrarium（SRTM/ETOPO/NED 衍生）；
- 地图合规：涉及中国国界的图件向社会公开前须按《地图管理条例》送审并标注审图号。
  审图号通过样式文件顶层 `review_number` 字段提供，中国区域未提供时渲染失败；仓库不自带
  标准画法图，正式出版应优先使用国家基础地理信息中心 1:100 万 BOUA 或自然资源部
  标准画法图。
- 输出 PNG 为 220 dpi，`maps/out/map_metadata.json` 记录来源、投影、配色与关闭的图层。
