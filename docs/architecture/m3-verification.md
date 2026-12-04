# M3 验收记录（质量、对比与可复现）

> 日期：2026-12-04 · 结论：**PASS**（真实跨源数据已执行；启发式匹配等限制见 §4）
> 依据：`docs/research/recommended-roadmap.md` §4 与 §8 Definition of Done。
> 判定文件：`docs/architecture/m3-verdict.json`（`verify_verdict.py` rc=0）。

## 1. 自动化检查

| 命令 | 结果 |
|---|---|
| `PYTHONPATH=src uv run pytest -q -rs` | `203 passed, 2 skipped`（含 M4；跳过项为默认关闭的 live 网络测试） |
| `uv run ruff check .` | `All checks passed!` |
| `uv run mypy src` | `Success: no issues found in 27 source files` |
| `uv run python scripts/generate_schemas.py` | 写出 20 个 schema，含 `comparison_report` / `coverage_report` / `replay_report` / `dataset_lock` / `quality_issue` / `repair_record` |
| `uv build --wheel` | `geoboundary-0.4.0-py3-none-any.whl`（77K） |

## 2. 验收项

### 2.1 GeoQC 全量适配

- 文件路径优先调用 `geoqc.audit_dataset`，内存回退 `geoqc.audit_geodataframe`。
- 保留 `schema_version`、issue `fingerprint`、`severity`、`repair_risk`、`quality_score` 与
  `category_scores`。
- 无效几何实测：

```text
backend=geoqc, verdict=failed, geoqc_schema_version=1.0, quality_score=96.5
issue: GEO-SELF_INTERSECTION severity=error repair_risk=review fingerprint=43fe8321c8b6ae14
checks: geometry=fail, crs=pass, attributes/topology/spatial=skipped
```

- GeoQC 未配置规则产生的 `skipped` 映射为 `CheckStatus.SKIPPED`，报告 verdict 为
  `insufficient_evidence`，不会被折算为 `passed`。

### 2.2 跨源逐单元对比

- 匹配顺序：`iso+name` → `name`（去重音、大小写、标点与常见行政后缀）→ 几何包含
  （`containment_threshold`）。
- 先重投影到 `target_crs`（默认 `EPSG:6933`），再计算逐单元 IoU、对称差面积、Hausdorff
  距离与质心距离。
- 实测（`tests/unit/test_compare_m3.py`）：

```text
left EPSG:4326 / right EPSG:3857 -> comparison_crs EPSG:6933
Alpha County ↔ Alpha  method=name  iou=1.0  status=match
Beta District ↔ Beta  method=name  iou=1.0  status=match
缺失 Gamma -> left_only_count=1, verdict=passed_with_warnings
```

- 名称不同但几何包含时 `method=containment`；位移后 `status=geometry_mismatch`，
  `iou<min_iou`、`symmetric_difference_m2>0`、`hausdorff_m>0`。
- 名称匹配顺序：ISO+名称 → 名称（一侧缺 ISO 时；两侧 ISO 冲突则拒绝）→ 几何包含；
  同名重复单元按 IoU 从高到低分配，不按行序抢占。
- 目标 CRS 必须是米制投影坐标系；地理坐标系（如 EPSG:4326）会被 `invalid_crs` 拒绝。
- 真实跨源验收（`tests/live/test_live_cross_source.py`，`GEOBOUNDARY_LIVE=1`）：
  CGAZ ADM1 全球 3,224 单元中筛出 SEN 14 单元，与 geoBoundaries SEN ADM1 14 单元对比：

```text
matched=14 left_only=0 right_only=0 geometry_mismatch=0
elapsed=89.5s（含 CGAZ 全球下载与两源获取）
```

- 合成规模基准（`benchmarks/bench_core.py`）：1,000 单元 compare 0.57s；5,000 单元
  compare 9.95s、coverage 0.18s、validate 0.42s（同一台机器，记录而非 SLA）。

### 2.3 覆盖完整性

- `check_coverage(actual, expected/reference)` 输出 `missing / extra / geometry_mismatches`。
- 人为删除一个县（参考 3 单元、实际 2 单元）实测：

```text
missing=['Gamma'], expected_count=3, actual_count=2, matched_count=2
verdict=failed
```

- 只有 `expected_count` 且数量相等时 verdict 为 `insufficient_evidence`，明确“无法定位具体
  缺失单元”；数量不等时 `failed`。

### 2.4 Manifest + lockfile 与离线重放

- 四类 adapter（geoBoundaries / Natural Earth / wkls / OSM）在写 manifest 后写
  `lockfile.json`，固定 manifest 哈希、逐文件 sha256/size、来源 release/snapshot/URL/
  license、参数与工具版本。
- 未篡改数据集：`replay_dataset(...).status=passed`，内容指纹与 lockfile 一致。
- 追加一个字节篡改 `boundary.geojson`：`failed`，差异包含期望/实际 sha256 与字节数。
- 追加空白篡改 `manifest.json`：`failed`，差异包含 manifest sha256。
- 删除 lockfile：`insufficient_evidence`，`lockfile.present=not_run`。
- 路径逃逸（`../secret.txt` 或绝对路径）：`failed`，拒绝读取数据集外文件，报告不含其内容或哈希。
- `lock.files` 为空或未覆盖 manifest 图层：`failed`（`lockfile.coverage`），不能空集通过。
- 伪造 `source_url` / `release` / 参数：`failed`（`sources.identity`）。
- 文件不可读：返回 `failed` 报告而不是抛出未捕获 `OSError`。
- 自定义 `manifest_path`：按 lockfile 声明解析，不再硬编码 `manifest.json`。
- `write_lockfile` 传入与磁盘不一致的 manifest：拒绝生成（`manifest_mismatch`）。

### 2.5 几何修复记录

- `normalize_geometry` 对自相交 Polygon 记录：

```text
method=shapely.make_valid
geometry_type_before=Polygon, geometry_type_after=MultiPolygon
original_sha256 != repaired_sha256
area_before_m2 / area_after_m2 / area_delta_m2 均有值
```

- 修复记录写入 manifest `processing.geometry.repairs`（上限 100 条，超出只计数并显式提示），
  `validate_dataset` 会回读到质量报告 `repairs`。

### 2.6 质量报告判定

- `passed / passed_with_warnings / failed / insufficient_evidence` 由全部 checks 推导；
  任一 `fail` → `failed`；任一 `not_run` / `skipped` → `insufficient_evidence`，
  优先级高于 warning（缺证据不能因另有 warning 就折算成通过）。
- 只有 `expected_count` 时：数量一致 → `coverage.count=pass` + `coverage.identity=not_run`，
  整体 `insufficient_evidence`；数量不一致 → `coverage.count=fail`，整体 `failed`。
- `validate_boundary(..., replay=true)` 缺 lockfile 时 `replay.overall=not_run`，整体
  verdict 为 `insufficient_evidence`。
- 同目录 lockfile 只在其覆盖被验收文件时才自动重放，避免误用他人 lockfile。

## 3. MCP 表面

- M3 时工具数量为 4；M4 新增 `get_job_status` / `cancel_job`（见 m4-verification.md）。
  `validate_boundary` 新增可选参数：
  `reference_path`、`expected_units`、`expected_count`、`replay`、`name_column`、
  `id_column`、`target_crs`、`min_iou`。
- 契约测试覆盖上述新参数、嵌套 coverage/comparison/replay 序列化，以及
  `expected_ambiguous` 错误载荷。
- 旧调用（仅 `dataset_path` / `profile`）的**签名**不变；但若目录中的 lockfile 覆盖该文件，
  会自动追加 `replay.*` 检查，篡改数据时整体 verdict 会变为 `failed`。这是有意的默认证据
  增强，不是行为兼容承诺。

## 4. 限制与未验证

| 项 | 状态 | 说明 |
|---|---|---|
| GeoQC 未配置 topology/attribute/spatial 规则 | `CONDITIONAL_PASS` | 这些检查为 `skipped`，整体 verdict 为 `insufficient_evidence`；这是有意的“不冒充通过” |
| 名称匹配 | `CONDITIONAL_PASS` | 去后缀/去重音是启发式；同名多单元按 IoU 分配，仍可能误配 |
| Hausdorff 距离 | `CONDITIONAL_PASS` | 在 EPSG:6933 等积投影下计算，单位米；不是保角投影，距离仅作差异指标 |
| 全国 ADM2 全量性能 | `NOT_RUN` | 已跑 CGAZ 全球 ADM1 与 5,000 单元合成基准；未对全国 ADM2 全量做专项基准 |
| CGAZ / 大文件异步 | `PASS`（M4） | 见 `docs/architecture/m4-verification.md`，真实 CGAZ ADM0 下载已通过 |

## 5. 依赖与许可

M3 未新增运行时依赖；GeoQC 仍是可选 extra `quality`。对比/覆盖使用已有
`geopandas / shapely / pyproj`。完整依赖许可扫描仍按 M5/CI 门禁执行。

## 6. 结论

M3 的交付项与验收项均已有自动化证据：跨源逐单元差异（含真实 CGAZ vs geoBoundaries）、
缺失单元检出、篡改/路径逃逸/空 lockfile 检测、离线重放、`not_run` 不冒充通过、几何修复
记录。结论为 **PASS**；§4 的启发式与未跑专项基准不阻塞 M3 验收。
