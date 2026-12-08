# 精度与合规确认（2026-12-05）

结论：**CONDITIONAL_PASS**。几何精度可复现，中国国界合规性有几何证据；但 DataV 省界平均
段长 5.336 km 略高于 5 km 告警阈值，正式出版仍应优先使用国家基础地理信息中心 1:100 万
BOUA 或自然资源部标准画法图，并按《地图管理条例》送审、标注审图号。

## 方法

- 使用 `src/geoboundary/precision.py` 的 WGS84 测地线（`pyproj.Geod`）统计顶点、段长与面积；
- 平均段长 `mean_segment_km = 总边长 / 段数`；`max_feature_mean_segment_km` 是最粗要素的
  平均段长；阈值 `MAX_MEAN_SEGMENT_KM = 5.0`；
- DataV 原始数据存在自相交，统计前用 `shapely.make_valid` 修复，并单独记录无效要素数；
- 中国国界合规检查：在 94.6°E 作南北向截线，比较最南纬度；并检查台湾与藏南采样点。

## 测量结果

数据日期：2026-12-05；完整 JSON 见
[evidence/precision-2026-12-05.json](architecture/evidence/precision-2026-12-05.json)。

| 数据 | 要素 | 顶点 | 平均段长 km | 最粗要素平均段长 km | 无效几何 | 结论 |
|---|---:|---:|---:|---:|---:|---|
| geoBoundaries CHN ADM1（fixture） | 34 | 5,720 | 17.083 | 26.526 | 0 | FAIL（明显过粗） |
| 阿里云 DataV 中国省级 | 35 | 24,738 | 5.336 | 9.041 | 20 | CONDITIONAL_PASS（优于 geoBoundaries，仍略超阈值） |
| Natural Earth 10m CHN ADM1 | 32 | 53,266 | 2.192 | 4.028 | 0 | 几何精度 PASS；作为中国国界合规性 FAIL |
| Natural Earth 10m DEU ADM1 | 16 | 14,445 | 1.088 | 1.633 | 0 | PASS |
| OSM 山东地级市 | 16 | 76,310 | 0.199 | 1.196 | 0 | PASS |

## 中国国界合规性

| 检查 | DataV | Natural Earth 10m |
|---|---|---|
| 94.6°E 最南纬度 | **27.626°N** | 29.317°N |
| 藏南采样点 (94.6, 27.8) | 包含 | 不包含 |
| 台湾采样点 (121.0, 23.7) | 包含 | 包含 |
| 九段线要素 `100000_JD` | 有 | 无 |

DataV 结果的 27.626°N 与 CHANGELOG 记录的 27.63°N 一致；Natural Earth 的 29.317°N 对应
麦克马洪线，缺失藏南约 9 万 km²，因此本项目的中国国界制图不使用 Natural Earth。
DataV 数据源自高德开放平台，公开图件仍需送审并标注审图号；仓库不声称 DataV 是官方标准
画法图。

## 处理精度等级与简化（2026-12-08）

精度有三个不同层次，不能混为一谈：

1. **数据源精度**：上游数据本身的测量/制图精度，只能由 source metadata 与原始数据说明；
2. **处理精度**：GeoBoundary 在派生结果中保留的几何细节（简化容差、CRS、修复记录）；
3. **渲染分辨率**：最终图片的 DPI 与画布尺寸，不改变几何数据。

`geoboundary simplify` 的实现是“处理精度”，默认预设如下（容差 = 0.2 mm × 比例尺分母）：

| 等级 | 目标比例尺 | 简化参数 | 用途 |
|---|---:|---:|---|
| `low` | 1:5,000,000 | 1000 m | 快速预览 |
| `medium` | 1:1,000,000 | 200 m | 一般地图展示 |
| `high` | 1:250,000 | 50 m | 科研分析与详细制图 |
| `native` | — | 不简化 | 保留原始几何 |

这些数值是简化参数，不是最大位移或数据源位置精度的承诺。`coverage_simplify` 为保持
共享弧可能放大实际偏移；报告中的 `deviation.hausdorff_m_max` 才是实际最大边界位移，
超过简化参数时会写入 warning。

- 输入/输出 SHA-256 与 CRS；
- 米制 CRS 的选择方法与理由（UTM / 局部 LAEA / 极区等积 / 全球等积）；- 简化方法（`coverage_simplify` / 逐要素拓扑保持）与 coverage 是否有效；
- 前后顶点、面、内环、面积、平均段长；
- Hausdorff、对称差、IoU、面积误差；
- 被拒绝简化的要素数（部件/内环减少时保留原几何）。

共享边界优先使用 `shapely.coverage_simplify`；coverage 无效时退回逐要素
`simplify(preserve_topology=True)` 并在报告中说明，不能声称共享弧一致。

## 限制

- DataV 35 个要素中 20 个原始几何无效（自相交），统计与合并前必须 `make_valid`；
  `scripts/render_multielement_maps.py` 的国界合并已做修复，单个省面仍可能保留原始几何；
- DataV 平均段长 5.336 km，略高于 5 km 阈值，质量报告会给出 WARN；
- Natural Earth 的几何精度高，但中国国界不合规，不能仅凭精度选择数据源；
- OSM/DataV 的坐标基准与官方 CGCS2000 存在差异，正式出版应使用官方 BOUA。

## 复现

```bash
uv run python scripts/report_precision.py \
  --dataset fixture=tests/fixtures/geoboundaries/CHN_ADM1/boundary.geojson \
  --dataset datav=maps/data/china_boundary/datav_100000_full.json \
  --output docs/architecture/evidence/precision-2026-12-05.json
```

`maps/data/` 为本地缓存（被 `.gitignore` 忽略）；没有缓存时只复现 fixture 一项。中国国界
截线检查可用同一脚本输出的边界配合 `shapely` 重跑，命令见 CHANGELOG 2026-12-05 条目。

几何指标与简化偏差的回归基准：

```bash
uv run python benchmarks/bench_accuracy.py \
  --json /tmp/accuracy.json --markdown /tmp/accuracy.md
```

解析真值用例只验证指标实现；真实参考数据用 `--reference/--actual` 指向本地文件，
缺失时报告 `NOT_RUN`。CI 的 `audit` job 会执行同一基准并上传报告。
