---
name: region-resolution
description: 当查询涉及同名地区、省/市/县、自然区域（高原/山脉/流域/海域），或需要在 geoBoundaries、Overture（wkls）、OSM、pycountry 之间合并候选时使用；歧义必须返回候选并让用户确认，自然区域只返回策展定义，绝不生成多边形。
---

# 区域解析与歧义协议

## 适用

- 用户给出模糊地名：`Franklin, PA`、`Springfield`、`Georgia`、`PA`。
- 需要判断一个名称是国家、行政区、城市还是自然区域。
- 需要合并多个来源的候选：pycountry（ISO 记录）、geoBoundaries（行政边界）、wkls/Overture（行政单元）、OSM（Nominatim/Overpass）、自然区域注册表。
- 用户要求自然区域（青藏高原、喜马拉雅、亚马孙流域、里海）的“边界”。

## 不适用

- 已有明确 ISO3 + ADM 级别：直接 `fetch_boundary`，不必反复解析。
- 需要质量验收：用 `validate_boundary`（见 `boundary-quality` Skill）。

## 协议

`resolve_region` 只返回三种状态：

| 状态 | 含义 | 下一步 |
|---|---|---|
| `resolved` | 恰好一个候选 | 检查 `fetchable`；为 true 才可取几何 |
| `ambiguous` | 多个候选或自然区域 | 把候选列给用户，等待确认；不得选第一个 |
| `not_found` | 没有候选 | 报告已查询来源与 warnings，建议 ISO3/英文名/更具体名称 |

每个候选至少检查：`name / source / level / parent / id / path / bbox / definition_note / fetchable / evidence`。

## 工作流

1. **判断区域类型**：行政区域还是自然区域。自然区域不要走行政边界取数流程。
2. **调用解析**：
   ```text
   resolve_region(query, level_hint=None, country_hint=None,
                  include_wkls=True, include_osm=False)
   ```
   - `include_wkls=true` 时，若未安装 `overture` extra，结果会带 warning，不会中断其他来源。
   - `include_osm=true` 只在用户接受 OSM/ODbL 与实时查询成本时开启。
3. **处理歧义**：把候选按 `source` 分组展示，保留 `level`、`parent`、`id/path`、`definition_note`。明确问用户选哪一个；不要按名称相似度或顺序自行选择。
4. **自然区域**：
   - 候选 `fetchable=false`，只有策展定义、来源与版本；
   - 不得生成、推断或“画一个大概”的多边形；
   - 若用户需要几何，说明必须另选一个明确数据集（如某个行政边界或科研数据集），并记录定义差异。
5. **确认后取几何**：
   | 候选来源 | `fetch_boundary` 用法 |
   |---|---|
   | geoBoundaries | `region_ref="SEN:ADM1"`, `source="geoboundaries"` |
   | Natural Earth | `region_ref="SEN:ADM1"`, `source="naturalearth"`, `scale="10m"` |
   | wkls / Overture | `region_ref=<candidate.path>`（含 UUID）, `source="wkls"` |
   | OSM | `region_ref=<place>`, `source="osm"`, `osm_ref=<candidate.id>`, 可选 `admin_level` |
6. **检查几何形态**：OSM 必须返回 Polygon/MultiPolygon；若只有 Point/centroid，停止并说明不可用。wkls 按 id 取几何，不猜测 bbox。
7. **许可提示**：OSM 与 Overture/wkls 都含 ODbL，存在 share-alike 与署名义务；导出前仍要走 `export_boundary` 的许可门禁。

## 硬规则

- 多候选不得静默选择；`ambiguous` 必须让用户确认。
- 自然区域不生成多边形；没有权威几何就说没有。
- 不把 `bbox` 当边界；不把 centroid 当边界。
- 不把 pycountry 的国家记录说成“已取得边界”；检查 `fetchable`。
- 不隐藏来源查询失败：保留 `warnings` 与 `sources_queried`。
- 不因解析成功就宣称数据质量合格；质量结论只来自 `validate_boundary`。
