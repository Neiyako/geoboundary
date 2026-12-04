---
name: source-selection
description: 当需要在 geoBoundaries 与 Natural Earth 之间选择边界数据源、判断许可能否导出或再分发、或处理未知/混合许可时使用；先核对覆盖与许可再取数，未知许可不得默认允许，混合许可必须显式给出义务并集。
---

# 数据源选择与许可门禁

## 适用

- 同一区域可用多个来源，需要按层级、比例尺、许可、时效或权威性做选择。
- 用户要商用、再分发或公开发布，需要判断许可义务。
- 输出混合了不同来源/许可，需要生成 attribution 与 share-alike 摘要。

## 不适用

- 只需要解析国家/层级：先用 `resolve_region`，本 Skill 不替代它。
- 需要质量验收：交给 `validate_boundary`，不要把“取到数据”说成“数据合格”。
- 自然区域（高原/山脉/流域）：没有策展定义时不得生成多边形。

## 先读注册表

调用 `geoboundary://sources`，逐项核对 `id / levels / variants / license / freshness / status`。
`status != "active"` 的来源不得用于取数。

## 选择顺序

1. **层级**：ADM2–ADM5 只有 geoBoundaries；ADM0/ADM1 两源都可。需要城市/县/乡镇级 Overture 单元时用 wkls；需要 OSM `admin_level` 与实时众包边界时用 OSM。
2. **覆盖**：Natural Earth 的 ADM1 在 10m 覆盖 251 个国家和地区，50m/110m 仅部分国家；先确认目标国家在所选比例尺内。Overture（wkls）覆盖 country/region/county/locality，OSM 覆盖取决于社区数据完整度。
3. **许可**：
   - Natural Earth：Public Domain，可商用、再分发、修改；署名非强制但保留。
   - geoBoundaries：逐条读取 `boundaryLicense / licenseSource / licenseDetail`，不得假设统一许可。
   - OSM：ODbL 1.0，share-alike；Overture（wkls）：ODbL + CC BY 4.0 并集；两者都必须保留 attribution，派生数据库需同许可发布。
   - 未知、`NA`、非标准许可：默认阻断，不得推断为允许。
4. **时效与权威**：Natural Earth 是编辑汇编、非官方行政边界；geoBoundaries 保留逐条上游来源。需要官方边界时说明来源限制。
5. **AOI**：只有 Natural Earth 支持 `bbox` 裁剪；裁剪会丢弃完全落在框外的要素，结果会显式记录丢弃数。
6. **文件大小**：Natural Earth 10m ADM1 约 15MB；先确认用户接受下载与缓存成本。

## 取数与导出

```text
fetch_boundary(region_ref, level, source="geoboundaries"|"naturalearth",
               variant="simplified", scale="10m", bbox=[minx,miny,maxx,maxy])
export_boundary(dataset_path | dataset_paths, output_path,
                output_format="gpkg"|"geoparquet"|"geojson",
                target_crs, confirm_unknown_license=False)
```

- `variant` 只用于 geoBoundaries；`scale`/`bbox` 只用于 Natural Earth。
- wkls 用 `region_ref=<候选 path>`；OSM 用 `region_ref=<place>` + `osm_ref=<候选 id>` + 可选 `admin_level`。
- OSM 必须返回多边形；只有 point/centroid 时停止，不得用点代替边界。
- 导出前必须已有 `manifest.json`；没有 manifest 的文件不能证明许可与来源，拒绝导出。
- 默认 GeoPackage；GeoJSON 强制 EPSG:4326；多数据集导出 GPKG 时为每个数据集保留独立图层。

## 许可门禁

- `license_summary.blocked = true` 时停止导出，把 `block_reasons` 原文给用户。
- 只有在用户明确阅读并接受许可原文后，才可设置 `confirm_unknown_license=true`；交付中必须披露未知项与复核人。
- `share_alike=true` 时提示：派生数据库需以相同许可发布，并说明修改。
- `attribution` 列表必须原样保留到最终交付；不得删除或改写来源。
- 不同许可的图层不得静默合并；摘要必须显示全部许可与义务并集。

## 硬规则

- 不把 Public Domain 当作“无需溯源”：仍保留来源、版本、哈希。
- 不把 Natural Earth 的非官方边界说成官方边界。
- 不因导出成功就宣称数据质量合格；质量结论只来自 `validate_boundary`。
- 不把 `not_run` / `skipped` 检查计为通过。
