# 可复现与重放

GeoBoundary 的可复现性建立在三件产物上：`manifest.json` 记录“这份数据是什么、来自哪里、许可是什么”；`lockfile.json` 固定“输入文件、来源字段与内容指纹”；`replay_dataset()` 在离线状态下逐项比对，任何篡改都给出期望/实际差异。

## 1. Dataset 产物

每次 `fetch_boundary`（以及直接调用 adapter 的 `fetch()`）都会在 dataset 目录写入：

| 文件 | 内容 | 写入方 |
|---|---|---|
| `boundary.geojson` | 统一后的边界数据 | 所有 adapter |
| `metadata.json` | 来源 metadata | geoBoundaries / Natural Earth / CGAZ |
| `manifest.json` | `DatasetManifest` | 所有 adapter |
| `lockfile.json` | `DatasetLock` | 所有 adapter（`write_lockfile`） |

dataset 目录名由 `dataset_id` 决定，例如：

- `geoboundaries-SEN-ADM1-<sha前12位>`
- `naturalearth-SEN-ADM1-10m-<文件sha前12位>-<参数摘要>`
- `wkls-<id前12位>-<内容sha前12位>`
- `osm-R12982139-<内容sha前12位>`
- `cgaz-adm1-<归档sha前12位>`

默认根目录 `~/.geoboundary/datasets`，可用 `GEOBOUNDARY_HOME` 覆盖；`fetch_boundary(output_dir=...)` 可逐次指定。

## 2. Manifest

`DatasetManifest` 字段：

| 字段 | 含义 |
|---|---|
| `dataset_id` | 本次 dataset 标识（包含来源与哈希片段） |
| `created_at` | 生成时间（UTC） |
| `layers` | 图层列表：`name`、`path`、`format`、`feature_count`、`crs`、`bbox` |
| `sources` | `BoundaryRecord` 列表：来源、ISO/ADM、URL、`sha256`、许可、要素数 |
| `licenses` | 逐条 `LicenseEvidence` |
| `checksums` | 文件相对路径 → SHA-256 |
| `processing` | 处理参数与计数（variant/scale/bbox、CGAZ 归档信息、wkls/OSM 的 `geometry`） |
| `provenance` | `FetchProvenance`：release、snapshot、下载 URL、SHA-256、工具版本、参数 |
| `quality` | 预留字段，当前 fetch 写 `None` |
| `tool_versions` | 生成时的包与库版本 |

注意：

- `checksums` 覆盖 manifest 引用的数据文件与 metadata（存在时）。wkls/OSM 只写 `boundary.geojson`，因此只校验该文件。
- `provenance.parameters` 是来源参数（如 `iso3`/`adm`/`variant`/`scale`/`bbox`），CGAZ 还记录归档哈希与格式。
- `manifest.json` 本身不在 `checksums` 中；它的哈希由 lockfile 的 `manifest_sha256` 固定。

## 3. Lockfile

`DatasetLock` 字段：

| 字段 | 含义 |
|---|---|
| `schema_version` | `"1.0"` |
| `dataset_id` | 与 manifest 一致 |
| `created_at` | 生成时间 |
| `manifest_path` | 默认 `"manifest.json"`；重放时相对 dataset 目录解析 |
| `manifest_sha256` | manifest 文件的 SHA-256 |
| `dataset_fingerprint` | 数据集内容指纹（见 §4） |
| `files` | `LockedFile` 列表：`path`、`sha256`、`size_bytes` |
| `sources` | `LockedSource` 列表：来源 id、release、snapshot、URL、SHA-256、许可名/URL、参数 |
| `tool_versions` | 与 manifest 一致的工具版本 |
| `parameters` | 与 `manifest.provenance.parameters` 一致 |

`write_lockfile(dataset_path, manifest=None)`：

- 默认读取磁盘 `manifest.json`；
- 若传入的 `manifest` 与磁盘内容不一致，抛 `ReplayError(code="manifest_mismatch")`，拒绝生成自相矛盾的 lockfile；
- `files` 必须覆盖 manifest 引用的全部文件（`manifest.json`、`layers[].path`、`checksums` 的键）；任一文件缺失或路径逃逸抛 `lockfile_incomplete` / `unsafe_dataset_path`。

## 4. 指纹

### 4.1 文件指纹

`fingerprint.file_sha256(path)`：按 256 KiB 分块计算原始字节 SHA-256。用于：

- manifest `checksums`；
- lockfile `files[].sha256`；
- replay 的逐文件比对；
- 导出前对 manifest 记录文件的校验。

### 4.2 内容指纹

`fingerprint.frame_fingerprint(frame)`：与容器格式无关的数据指纹，包含：

1. CRS 字符串；
2. 要素数；
3. 排序后的属性列名；
4. 逐要素 WKB（固定 `output_dimension=3`、`byte_order=1`、ISO flavor、无 SRID）；
5. 空几何/None 的占位标记。

因此同一份数据写成 GeoJSON、GPKG 或 Parquet，容器时间戳/元数据不同，指纹仍可一致。

限制：`frame_fingerprint` **不包含属性值**，只包含列名。属性值变化不会改变该指纹；但会改变文件字节 SHA-256、manifest checksums、lockfile `files` 与 `dataset_fingerprint`。

### 4.3 数据集指纹

`lockfile._dataset_fingerprint()`（内部函数）对以下 payload 做 `json.dumps(sort_keys=True)` 后 SHA-256：

- `dataset_id`
- `layers`（模型 JSON）
- `checksums`（按键排序）
- `sources`（`source_id`、`sha256`、`download_url`、`source_url`、许可名）
- `provenance`（`release`、`snapshot_id`、`download_url`、`sha256`、`parameters`）
- `tool_versions`（按键排序）
- `files`（`path`、`sha256`）

它把“数据文件 + 来源身份 + 处理参数 + 工具版本”绑在一起，是 replay 的最终内容判据。

## 5. 离线重放

```python
from geoboundary.lockfile import replay_dataset

report = replay_dataset(dataset_path)
```

- 只做本地校验，不重新下载、不重新执行 fetch；
- 接受 dataset 目录或其中的文件；目录由 `_dataset_dir()` 解析；
- 返回 `ReplayReport`，`status` 为 `passed | passed_with_warnings | failed | insufficient_evidence`。

### 5.1 检查项

| `check_id` | 触发条件 | 失败/缺证据时的状态 |
|---|---|---|
| `lockfile.present` | 缺 `lockfile.json` | `not_run`，整体 `insufficient_evidence` |
| `lockfile.parse` | lockfile 无法解析 | `fail` |
| `lockfile.manifest_path` | `manifest_path` 绝对路径或含 `..`、解析后逃逸 dataset 目录 | `fail` |
| `manifest.present` | lockfile 存在但 manifest 缺失 | `fail` |
| `manifest.parse` | manifest 无法解析 | `fail` |
| `manifest.sha256` | manifest 文件哈希与 lockfile 不一致 | `fail` |
| `file.path:{path}` | lockfile 文件路径逃逸 dataset 目录 | `fail` |
| `file.present:{path}` | lockfile 记录的文件不存在 | `fail` |
| `file.readable:{path}` | 文件存在但读取失败 | `fail` |
| `file.sha256:{path}` | 文件 SHA-256 与 lockfile 不一致 | `fail` |
| `file.size:{path}` | 文件大小与 lockfile 不一致 | `fail` |
| `lockfile.coverage` | lockfile 未覆盖 manifest 引用的全部文件 | `fail` |
| `manifest.file:{name}` | manifest checksums 中的文件缺失/不可读/哈希不一致 | `fail` |
| `dataset.fingerprint` | 有文件缺失时无法重算 | `not_run`；可重算但不一致则 `fail` |
| `sources.identity` | 来源数量、id、哈希、URL、许可、release、snapshot、参数与 manifest 不一致 | `fail` |
| `replay.verified` | 上述全部通过且没有任何检查项 | `pass` |

状态推导：任一 `fail` → `failed`；存在 `not_run` / `skipped` → `insufficient_evidence`；存在 `warn` → `passed_with_warnings`；否则 `passed`。

### 5.2 与 `validate_boundary` 的集成

`assess_dataset(dataset_path, replay=...)`：

- `replay=None`：仅当同目录 `lockfile.json` 存在，且 `dataset_path` 是目录或 lockfile 的 `files[].path` 包含被验收文件名时，自动重放。这样避免误用同目录他人的 lockfile。
- `replay=True`：强制重放。缺 lockfile 时得到 `replay.status="insufficient_evidence"` 与 `lockfile.present=not_run`，整体 verdict 为 `insufficient_evidence`；不抛工具错误。
- `replay=False`：不重放。

重放结果会展开为 `QualityReport.checks` 中的 `replay.*` 检查（`replay.overall` 汇总状态），并保留在 `report.replay` 中。

## 6. 篡改检测场景

M3 验收记录已实测以下场景（见 [m3-verification.md](architecture/m3-verification.md) §2.4）：

| 场景 | 结果 |
|---|---|
| 未篡改数据集 | `passed`，内容指纹与 lockfile 一致 |
| 向 `boundary.geojson` 追加一个字节 | `failed`，差异含期望/实际 SHA-256 与字节数 |
| 向 `manifest.json` 追加空白 | `failed`，差异含 manifest SHA-256 |
| 删除 `lockfile.json` | `insufficient_evidence`，`lockfile.present=not_run` |
| 路径逃逸（`../secret.txt` 或绝对路径） | `failed`，拒绝读取 dataset 外文件，报告不含其内容或哈希 |
| `lock.files` 为空或未覆盖 manifest 图层 | `failed`（`lockfile.coverage`） |
| 伪造 `source_url` / `release` / 参数 | `failed`（`sources.identity`） |
| 文件不可读 | `failed` 报告，不抛未捕获 `OSError` |
| `write_lockfile` 传入与磁盘不一致的 manifest | 拒绝生成（`manifest_mismatch`） |

## 7. 限制

- **离线，不是远程重取**：replay 只验证本地字节与 lockfile 一致；不会重新下载上游，也不证明上游仍可访问或未变化。
- **无签名/可信时间戳**：lockfile 是本地文件；能同时改写数据、manifest 与 lockfile 的攻击者可构造自洽的伪造。它防的是无意的文件改动/错配，不是有签名的供应链证明。
- **lockfile 自身可被改写**：`manifest_sha256` 与 `dataset_fingerprint` 都以当前 lockfile 为准；没有外部可信锚点时，不能证明“首次获取”的字节。
- **内容指纹不含属性值**：`frame_fingerprint` 只含列名与几何；属性值变化由文件哈希捕获，但若只比较 `frame_fingerprint` 会漏掉属性变化。
- **CGAZ release 未固定**：`CGAZ_RELEASE="CGAZ main (unpinned)"`；lockfile 固定的是本次下载的归档 SHA-256，不保证上游以后仍提供相同字节。
- **wkls/Overture 版本**：release 由 `module.overture_version()` 或 `WKLS_OVERTURE_VERSION` 记录；未设置且模块无法报告时为 `None`，重放仍能校验本地字节，但不能证明对应的 Overture release。
- **OSM 是 live 数据**：没有 release/snapshot；`provenance.release` 与 `snapshot_id` 为 `None`，lockfile 只能固定本次本地输出。
- **同目录 lockfile 自动重放有条件**：`assess_dataset` 只在 lockfile 覆盖被验收文件时自动重放；显式 `replay=True` 才会无条件读取同目录 lockfile。
- **缺失 lockfile ≠ 通过**：`replay_dataset` 返回 `insufficient_evidence`，不能称为可复现。
- **不保存质量结论的重新计算**：replay 校验数据与来源，不重新运行 GeoQC 或对比；质量报告需要另行生成。
