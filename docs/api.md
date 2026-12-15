# Python API

包版本：`geoboundary.__version__ == "0.7.1"`。模型均为 Pydantic v2：`extra="forbid"`、`frozen=True`；跨模块传递时用 `model_dump(mode="json")`。

包级导出（`src/geoboundary/__init__.py`）：

```python
from geoboundary import BoundaryDataset, GeoBoundary, Region, __version__
```

`__all__ = ["BoundaryDataset", "GeoBoundary", "Region", "__version__"]`。

SDK 已实现于 `src/geoboundary/sdk.py`；本节末尾记录其完整接口。除此之外，以下是可直接导入的模块级 API。

## 1. 模型（`geoboundary.models`）

所有模型继承 `GeoModel`（`ConfigDict(extra="forbid", frozen=True)`）。

### 1.1 来源与解析

| 模型 | 用途 | 关键字段 |
|---|---|---|
| `BoundarySource` | registry 中的单个来源 | `id`、`name`、`provider`、`coverage`、`levels`、`variants`、`endpoint`、`license`、`attribution`、`authority`、`freshness`、`status`、`notes` |
| `SourceRegistry` | 数据集级来源注册表 | `schema_version`（`"1.0"`）、`sources` |
| `RegionCandidate` | 解析候选 | `name`、`level`、`parent`、`iso3`、`iso2`、`source`、`id`、`path`、`bbox`、`definition_note`、`fetchable`、`evidence` |
| `ResolveResult` | 解析结果 | `status`（`ResolveStatus`）、`query`、`candidates`、`sources_queried`、`warnings`、`message` |
| `NaturalRegionDefinition` | 自然区域策展定义 | `id`、`name`、`aliases`、`kind`、`definition`、`source`、`source_url`、`source_version`、`authority`、`notes` |
| `NaturalRegionRegistry` | 自然区域注册表 | `schema_version`、`regions` |

`ResolveStatus`：`RESOLVED="resolved"`、`AMBIGUOUS="ambiguous"`、`NOT_FOUND="not_found"`。

### 1.2 获取、几何与许可证据

| 模型 | 用途 | 关键字段 |
|---|---|---|
| `LicenseEvidence` | 逐条许可证据；未知值保持 `None` | `name`、`url`、`attribution`、`commercial_use`、`redistribution_allowed`、`share_alike`、`must_indicate_changes`、`special_use`、`source_url`、`verified_at`、`evidence` |
| `BoundaryRecord` | 单条边界记录 | `source_id`、`iso3`、`iso2`、`adm_level`、`boundary_id`、`name`、`parent`、`year`、`license`、`source_url`、`download_url`、`sha256`、`bbox`、`feature_count`、`adm_unit_count`、`warnings` |
| `FetchProvenance` | 获取溯源 | `retrieved_at`、`release`、`snapshot_id`、`source_url`、`download_url`、`sha256`、`tool_version`、`parameters` |
| `RepairRecord` | 单条几何修复证据 | `feature_index`、`method`、`original_sha256`、`repaired_sha256`、`geometry_type_before/after`、`area_before_m2`、`area_after_m2`、`area_delta_m2`、`area_delta_ratio`、`changed` |
| `GeometryProfile` | 几何处理计数 | `strategy`、`features`、`parts`、`holes`、`invalid_before/after`、`empty_before/after`、`antimeridian_fixed`、`make_valid_applied`、`repair_count`、`repairs`、`notes` |
| `FetchResult` | 获取结果 | `dataset_path`、`manifest_path`、`dataset_id`、`boundary`、`provenance`、`warnings`、`crs`（默认 `EPSG:4326`） |

### 1.3 质量、对比与覆盖

| 模型 | 用途 | 关键字段 |
|---|---|---|
| `QualityCheck` | 单项检查 | `check_id`、`category`、`status`、`message`、`threshold`、`observed`、`evidence` |
| `QualityIssue` | 单条质量发现 | `code`、`message`、`category`、`severity`、`fingerprint`、`repair_risk`、`recommendation`、`feature_index`、`evidence` |
| `QualityCategoryScore` | 分类得分 | `category`、`score`、`issue_count` |
| `QualityReport` | 质量报告 | `schema_version`、`dataset_path`、`backend`、`generated_at`、`checks`、`verdict`、`summary`、`dataset_fingerprint`、`geoqc_schema_version`、`quality_score`、`category_scores`、`issues`、`repairs`、`coverage`、`comparison`、`replay` |
| `UnitRef` | 单元引用 | `name`、`unit_id`、`index`、`bbox` |
| `UnitMatch` | 逐单元匹配 | `left_index`、`right_index`、`left_name`、`right_name`、`left_id`、`right_id`、`match_method`、`iou`、`symmetric_difference_m2`、`hausdorff_m`、`centroid_distance_m`、`area_error_ratio`、`status`、`evidence` |
| `ComparisonReport` | 跨源对比 | 路径/名称/来源/CRS、要素数、`matched_count`、`left_only_count`、`right_only_count`、`geometry_mismatch_count`、整体 `boundary_iou`、对称差、Hausdorff、面积误差比、`matches`、`left_only`、`right_only`、`verdict`、`warnings` |
| `CoverageReport` | 覆盖完整性 | `actual_path`、`expected_path`、`expected_source`、`actual_count`、`expected_count`、`matched_count`、`missing`、`extra`、`geometry_mismatches`、`verdict`、`warnings`、`evidence` |
| `ReplayCheck` | 单项重放检查 | `check_id`、`status`、`message`、`expected`、`actual`、`evidence` |
| `ReplayReport` | 离线重放 | `dataset_path`、`lockfile_path`、`manifest_path`、`status`、`manifest_sha256`、`expected_manifest_sha256`、`dataset_fingerprint`、`expected_dataset_fingerprint`、`checks`、`differences`、`warnings` |

`CheckStatus`：`PASS="pass"`、`WARN="warn"`、`FAIL="fail"`、`SKIPPED="skipped"`、`NOT_RUN="not_run"`。

`Verdict`：`PASSED="passed"`、`PASSED_WITH_WARNINGS="passed_with_warnings"`、`FAILED="failed"`、`INSUFFICIENT_EVIDENCE="insufficient_evidence"`。

### 1.4 Manifest、lockfile 与导出

| 模型 | 用途 | 关键字段 |
|---|---|---|
| `DatasetLayer` | manifest 中的图层 | `name`、`path`、`format`、`feature_count`、`crs`、`bbox` |
| `DatasetManifest` | dataset 清单 | `dataset_id`、`created_at`、`layers`、`sources`、`licenses`、`checksums`、`processing`、`provenance`、`quality`、`tool_versions` |
| `LockedFile` | lockfile 中的文件 | `path`、`sha256`、`size_bytes` |
| `LockedSource` | lockfile 中的来源 | `source_id`、`release`、`snapshot_id`、`source_url`、`download_url`、`sha256`、`license_name`、`license_url`、`parameters` |
| `DatasetLock` | lockfile | `schema_version`、`dataset_id`、`created_at`、`manifest_path`、`manifest_sha256`、`dataset_fingerprint`、`files`、`sources`、`tool_versions`、`parameters` |
| `LicenseObligations` | 义务并集 | `attribution`、`share_alike`、`must_indicate_changes`、`commercial_use`、`redistribution_allowed` |
| `LicenseSummary` | 许可摘要 | `licenses`、`obligations`、`unknown`、`blocked`、`block_reasons`、`warnings` |
| `ExportLayer` | 导出图层 | `name`、`source_dataset`、`feature_count`、`crs` |
| `ExportResult` | 导出结果 | `output_path`、`format`、`layers`、`feature_count`、`crs`、`license_summary`、`license_summary_path`、`warnings`、`verified` |
| `SimplifyStats` | 简化前后几何统计 | `vertices`、`polygons`、`holes`、`area_m2`、`mean_segment_m` |
| `SimplifyDeviation` | 简化偏差 | `hausdorff_m_max`、`hausdorff_m_mean`、`symmetric_difference_m2`、`symmetric_difference_ratio`、`iou`、`area_delta_m2`、`area_delta_ratio`、`measured_features`、`failed_features` |
| `SimplifyCoverage` | 简化前后拓扑 | `overlap_area_m2_before/after`、`gap_area_m2_before/after`、`overlap_pairs_before/after` |
| `SimplifyReport` | 简化证据 | 输入/输出路径与 SHA-256、CRS、等级/容差、`metric_crs` 选择理由、方法、前后统计、偏差、拓扑、warnings |

辅助函数：

```python
def summarize_checks(checks: Sequence[QualityCheck]) -> dict[str, int]
def derive_verdict(checks: Sequence[QualityCheck]) -> Verdict
def utc_now() -> datetime
```

`derive_verdict`：任一 `fail` → `failed`；无检查或存在 `skipped`/`not_run` → `insufficient_evidence`；存在 `warn` → `passed_with_warnings`；否则 `passed`。

## 2. 区域解析与注册表

```python
from geoboundary.resolve import resolve_region

def resolve_region(
    query: str,
    *,
    catalog: Catalog | None = None,
    level_hint: str | None = None,
    country_hint: str | None = None,
    natural_regions: NaturalRegionRegistry | None = None,
    wkls: object | None = None,
    osm: object | None = None,
    include_wkls: bool = True,
    include_osm: bool = False,
    include_natural_regions: bool = True,
) -> ResolveResult
```

- `catalog` 为 `None` 时不查询 geoBoundaries catalog；MCP 层会先调用 `GeoBoundariesSource.catalog()`，并把 catalog 失败转成 warning。
- `wkls` / `osm` 传 `None` 且 `include_*=True` 时，函数会惰性创建对应 source；未安装可选依赖只产生 warning。
- 自然区域命中时状态固定为 `ambiguous`。

```python
from geoboundary.registry import load_registry, find_source, active_source_ids

def load_registry(path: str | Path | None = None) -> SourceRegistry
def find_source(registry: SourceRegistry, source_id: str) -> BoundarySource | None
def active_source_ids(registry: SourceRegistry) -> list[str]
```

```python
from geoboundary.natural_regions import load_natural_regions, match_natural_regions

def load_natural_regions(path: str | Path | None = None) -> NaturalRegionRegistry
def match_natural_regions(
    query: str, *, registry: NaturalRegionRegistry | None = None
) -> list[RegionCandidate]
```

## 3. 数据源适配器

所有 adapter 的 `fetch()` 都写 `boundary.geojson`、`manifest.json`、`lockfile.json`；geoBoundaries / Natural Earth / CGAZ 另写 `metadata.json`，wkls / OSM 不写。均返回 `FetchResult`。

```python
from pathlib import Path
from geoboundary.sources.geoboundaries import GeoBoundariesSource

class GeoBoundariesSource:
    def __init__(
        self, *, client: httpx.Client | None = None,
        cache: Cache | None = None, dataset_root: Path | None = None,
    ) -> None
    def catalog(self, *, refresh: bool = False) -> Catalog
    def metadata(self, iso3: str, adm: str) -> tuple[dict[str, Any], str]
    def fetch(
        self, iso3: str, adm: str, *,
        variant: str = "simplified",
        output_dir: Path | None = None,
        refresh_catalog: bool = False,
        max_bytes: int = 200 * 1024 * 1024,
    ) -> FetchResult
```

```python
from geoboundary.sources.naturalearth import NaturalEarthSource

class NaturalEarthSource:
    def __init__(
        self, *, client: httpx.Client | None = None,
        cache: Cache | None = None, dataset_root: Path | None = None,
        files: Mapping[tuple[str, str], NaturalEarthFile] | None = None,
    ) -> None
    def fetch(
        self, iso3: str, adm: str, *,
        scale: str = "10m",
        bbox: Sequence[float] | None = None,
        output_dir: Path | None = None,
        max_bytes: int = 200 * 1024 * 1024,
    ) -> FetchResult
```

```python
from geoboundary.sources.wkls import WklsSource

class WklsSource:
    def __init__(
        self, *, wkls_module: Any | None = None,
        dataset_root: Path | None = None,
    ) -> None
    def resolve(self, query: str) -> list[RegionCandidate]
    def fetch(
        self, region_ref: str, *,
        output_dir: Path | None = None, normalize: bool = True,
    ) -> FetchResult
```

```python
from geoboundary.sources.osm import OsmSource

class OsmSource:
    def __init__(
        self, *, osmnx_module: Any | None = None,
        dataset_root: Path | None = None, cache_root: Path | None = None,
    ) -> None
    def resolve(self, query: str) -> list[RegionCandidate]
    def fetch(
        self, place: str, *,
        osm_ref: str | None = None,
        admin_level: str | int | None = None,
        output_dir: Path | None = None,
        normalize: bool = True,
    ) -> FetchResult
```

```python
from geoboundary.sources.cgaz import CgazSource, DEFAULT_MAX_BYTES

class CgazSource:
    def __init__(
        self, *, client: httpx.Client | None = None,
        cache: Cache | None = None, dataset_root: Path | None = None,
        urls: Mapping[str, str] | None = None,
        archives: Mapping[str, Path] | None = None,
    ) -> None
    def url_for(self, adm: str) -> str
    def fetch(
        self, adm: str, *,
        output_dir: Path | None = None,
        max_bytes: int = DEFAULT_MAX_BYTES,
        refresh: bool = False,
        progress: ProgressCallback | None = None,
        is_cancelled: CancelCheck | None = None,
    ) -> FetchResult
```

`CgazSource` 的 `archives` 可注入本地 zip（离线测试），仍走安全解压与哈希。

## 4. 几何处理

```python
from geoboundary.geometry import (
    STRATEGY,
    normalize_feature_collection,
    normalize_geometry,
)

def normalize_feature_collection(
    payload: dict[str, Any],
) -> tuple[dict[str, Any], GeometryProfile, list[str]]

def normalize_geometry(
    geometry_json: dict[str, Any],
) -> tuple[dict[str, Any], GeometryProfile, list[str]]
```

策略固定为 `antimeridian.fix_geojson`（仅拆分跨 180° 的环）+ `shapely.make_valid`（仅在无效时）；多部件不合并、内环不填充。修复记录上限 `MAX_REPAIR_RECORDS = 100`，超出只计数并显式提示。

### 4.1 精度等级与简化

```python
from geoboundary.precision import PrecisionLevel, precision_policy
from geoboundary.simplify import simplify_dataset

policy = precision_policy("high")           # tolerance_m=50
policy = precision_policy("high", tolerance_m=12.5)
policy = precision_policy("high", target_scale_denominator=100_000)

report = simplify_dataset(
    "path/to/boundary.geojson",
    level="high",
    output_path="simplified.geojson",
    report_path="simplified.simplify.json",
)
```

`simplify_dataset` 返回 `SimplifyReport`（`geoboundary.models`）：输入/输出 SHA-256
（Shapefile 合并 `.shp/.shx/.dbf/.prj/.cpg` 侧车）、`metric_crs` 选择方法与理由、
简化方法、coverage 是否有效、修复/拒绝要素数、前后 `SimplifyStats`、
`SimplifyDeviation`（Hausdorff/对称差/IoU/面积差，含成功/失败要素数）、
`SimplifyCoverage`（简化前后重叠/缝隙面积，用于发现共享弧破坏）与 warnings。
`level="native"` 不简化也不修复；其他等级在米制 CRS 下简化，GeoJSON 输出固定 4326。
输出/报告路径不得与输入相同；报告默认不覆盖已有文件。输入只接受
Polygon/MultiPolygon，混合几何或空几何抛 `invalid_input`。
新增模型：`SimplifyStats`、`SimplifyDeviation`、`SimplifyCoverage`、`SimplifyReport`。

## 5. 质量、验收、对比与覆盖

```python
from geoboundary.quality import validate_dataset

def validate_dataset(
    dataset_path: str | Path, *, profile: str | None = None
) -> QualityReport
```

`dataset_path` 可为文件或目录。目录会优先读取 `manifest.layers[].path`；否则在目录中找唯一的 `*.geojson` / `*.gpkg` / `*.parquet`，多个候选时抛 `invalid_input`。GeoQC 缺失或失败时回退内置检查；`backend` 为 `geoqc` / `builtin` / `builtin+fallback`。

未显式传 `profile` 时使用行政边界默认配置：GeoQC 启用 `no_overlap`（ERROR）；无论 GeoQC 是否可用，都会追加
`geometry.duplicate_vertices`、`geometry.degenerate`、
`geometry.duplicate_geometries`、`geometry.reprojected_valid`、`features.count`，并在米制 CRS 下报告
`topology.gaps`（WARN，面积与位置）。无效面不参与 union/intersection，数量写入检查的
`observed.excluded_invalid_features`；GeoQC 的配置范围跳过（未选择、未配置属性/空间规则）
不计为证据缺口，但会记录在 `geoqc.scope`。数据集含多个声明图层时，追加
`dataset.layers`（NOT_RUN）列出未审计图层，结论为 `insufficient_evidence`。

```python
from geoboundary.assess import assess_dataset

def assess_dataset(
    dataset_path: str | Path,
    *,
    profile: str | None = None,
    reference_path: str | Path | None = None,
    expected_units: Sequence[str] | None = None,
    expected_count: int | None = None,
    replay: bool | None = None,
    compare: bool = True,
    name_column: str | None = None,
    id_column: str | None = None,
    target_crs: str = "EPSG:6933",
    min_iou: float = 0.9,
    containment_threshold: float = 0.8,
    layer: str | None = None,
) -> QualityReport
```

- `reference_path` / `expected_units` / `expected_count` 最多一个；多个抛 `expected_ambiguous`。
- `reference_path` 触发对比与覆盖；`compare=False` 时不把 `ComparisonReport` 放进报告，但仍计算 coverage。
- `replay=None` 自动：仅当同目录 `lockfile.json` 存在且覆盖被验收文件/目录时重放。
- `replay=True` 强制重放；缺 lockfile 得到 `insufficient_evidence` 报告，不抛错。

```python
from geoboundary.compare import compare_boundaries

def compare_boundaries(
    left: str | Path | gpd.GeoDataFrame,
    right: str | Path | gpd.GeoDataFrame,
    *,
    target_crs: str = "EPSG:6933",
    name_column: str | None = None,
    id_column: str | None = None,
    min_iou: float = 0.9,
    containment_threshold: float = 0.8,
    layer: str | None = None,
) -> ComparisonReport
```

匹配顺序：`iso+name` → `name`（去重音/大小写/标点/常见行政后缀）→ 几何包含（`containment_threshold`）。v1 `ComparisonReport` 的 `verdict` 规则：任一输入为空 → `insufficient_evidence`；无匹配 → `failed`；有 `left_only` / `right_only` / `geometry_mismatch` → `passed_with_warnings`；否则 `passed`。

```python
from geoboundary.coverage import check_coverage, coverage_from_comparison

def check_coverage(
    actual: str | Path | gpd.GeoDataFrame,
    expected: str | Path | gpd.GeoDataFrame | None = None,
    *,
    expected_units: Sequence[str] | None = None,
    expected_count: int | None = None,
    name_column: str | None = None,
    id_column: str | None = None,
    target_crs: str = "EPSG:6933",
    min_iou: float = 0.9,
    containment_threshold: float = 0.8,
    layer: str | None = None,
) -> CoverageReport

def coverage_from_comparison(comparison: ComparisonReport) -> CoverageReport
```

`expected` / `expected_units` / `expected_count` 至少一个且最多一个；只给数量时 `expected_source="count"`，数量一致为 `insufficient_evidence`（无法定位单元），不一致为 `failed`。

## 6. Lockfile、指纹与重放

```python
from geoboundary.lockfile import (
    LOCKFILE_NAME, write_lockfile, load_lockfile, replay_dataset,
)

LOCKFILE_NAME = "lockfile.json"

def write_lockfile(
    dataset_path: str | Path, manifest: DatasetManifest | None = None
) -> Path
def load_lockfile(dataset_path: str | Path) -> DatasetLock
def replay_dataset(dataset_path: str | Path) -> ReplayReport
```

- `write_lockfile` 会读取磁盘 `manifest.json`；传入的 `manifest` 与磁盘不一致时抛 `ReplayError(code="manifest_mismatch")`。
- `load_lockfile` 缺文件抛 `lockfile_missing`，解析失败抛 `lockfile_invalid`。
- `replay_dataset` 只做本地校验，不重新下载；缺 lockfile 返回 `insufficient_evidence` 报告，不抛错。

```python
from geoboundary.fingerprint import file_sha256, frame_fingerprint

def file_sha256(path: Path) -> str
def frame_fingerprint(frame: gpd.GeoDataFrame) -> str
```

`frame_fingerprint` 包含 CRS、要素数、排序后的属性列名、逐要素 WKB；不包含文件容器元数据，因此同一数据在 GeoJSON/GPKG/Parquet 之间可得到相同指纹。它**不包含属性值**；属性值变化由文件 SHA-256 与 manifest checksums 捕获。

## 7. 作业

```python
from geoboundary.jobs import (
    JobStatus, TERMINAL_STATUSES, JobError, JobRecord, JobResult,
    JobStore, JobRunner, default_jobs_path,
)

class JobStatus(StrEnum):
    QUEUED = "queued"
    RUNNING = "running"
    SUCCEEDED = "succeeded"
    FAILED = "failed"
    CANCELLED = "cancelled"

TERMINAL_STATUSES: frozenset[JobStatus]

class JobStore:
    def __init__(self, path: str | Path | None = None) -> None
    def create(self, parameters: dict[str, Any] | None = None, *,
               job_id: str | None = None) -> JobRecord
    def get(self, job_id: str) -> JobRecord
    def list(self, *, status: JobStatus | None = None,
             limit: int | None = None) -> list[JobRecord]
    def update(self, job_id: str, *, status: JobStatus | None = None,
               progress: float | None = None, message: str | None = None,
               result: Any = ..., error: Any = ...) -> JobRecord  # 省略 = 不修改
    def cancel(self, job_id: str, *, message: str = "cancelled") -> JobRecord
    def recover_interrupted(self) -> list[JobRecord]
    def close(self) -> None

class JobRunner:
    def __init__(self, store: JobStore, *, max_workers: int = 4) -> None
    def submit(self, fn: JobFunction, parameters: dict[str, Any] | None = None,
               *, job_id: str | None = None) -> JobRecord
    def wait(self, job_id: str, timeout: float | None = None) -> JobResult
    def cancel(self, job_id: str) -> JobRecord
    def shutdown(self, *, wait: bool = True) -> None

def default_jobs_path() -> Path  # $GEOBOUNDARY_HOME/jobs.sqlite3 或 ~/.geoboundary/jobs.sqlite3
```

`JobFunction = Callable[[dict[str, Any], ProgressCallback, CancelCheck], Any]`；`ProgressCallback = Callable[[float, str], None]`；`CancelCheck = Callable[[], bool]`。`JobRecord` 字段：`job_id`、`status`、`progress`、`message`、`created_at`、`updated_at`、`parameters`、`result`、`error`；`JobResult` 去掉 `parameters`，字段为 `job_id`、`status`、`progress`、`message`、`created_at`、`updated_at`、`result`、`error`。`JobRunner` 的取消是协作式的：worker 通过 `is_cancelled()` 检查，自己不保证立即停止。

## 8. 安全下载与缓存

```python
from geoboundary.security import (
    DEFAULT_MAX_DOWNLOAD_BYTES, DEFAULT_MAX_ARCHIVE_BYTES,
    DEFAULT_MAX_ARCHIVE_ENTRIES, DEFAULT_MAX_ARCHIVE_ENTRY_BYTES,
    DEFAULT_MAX_COMPRESSION_RATIO, DEFAULT_MAX_RETRIES,
    DEFAULT_RETRY_BACKOFF, DEFAULT_HTTP_TIMEOUT,
    download, verify_sha256, safe_extract_zip, DownloadResult,
)

def download(
    url: str,
    destination: Path,
    *,
    client: httpx.Client,
    max_bytes: int = DEFAULT_MAX_DOWNLOAD_BYTES,
    expected_sha256: str | None = None,
    max_retries: int = DEFAULT_MAX_RETRIES,
    sleep: Callable[[float], None] | None = None,
    backoff: float = DEFAULT_RETRY_BACKOFF,
    timeout: float = DEFAULT_HTTP_TIMEOUT,
    on_bytes: Callable[[int, int | None], None] | None = None,
) -> DownloadResult

def verify_sha256(path: Path, expected: str) -> str

def safe_extract_zip(
    archive: Path,
    destination: Path,
    *,
    max_entries: int = DEFAULT_MAX_ARCHIVE_ENTRIES,
    max_total_bytes: int = DEFAULT_MAX_ARCHIVE_BYTES,
    max_entry_bytes: int = DEFAULT_MAX_ARCHIVE_ENTRY_BYTES,
    max_compression_ratio: float = DEFAULT_MAX_COMPRESSION_RATIO,
) -> list[Path]
```

默认值：下载 200 MiB、归档总大小 500 MiB、条目数 1000、单条目 200 MiB、压缩比 100、重试 2 次、退避 0.5 秒（封顶 30 秒）、HTTP 超时 60 秒。`download` 强制 HTTPS（含重定向后），校验 `expected_sha256` 或 `X-Content-SHA256`；429/5xx/超时有界重试。`DownloadResult` 字段：`path`、`sha256`、`size_bytes`、`content_type`、`sha256_header`。

```python
from geoboundary.cache import Cache, CacheEntry, default_home

class Cache:
    def __init__(self, root: Path | None = None) -> None
    def get(self, url: str, *, client: httpx.Client,
            max_bytes: int = DEFAULT_MAX_DOWNLOAD_BYTES,
            refresh: bool = False,
            expected_sha256: str | None = None,
            on_bytes: Callable[[int, int | None], None] | None = None
            ) -> CacheEntry
    def put_bytes(self, url: str, data: bytes) -> CacheEntry

def default_home() -> Path  # $GEOBOUNDARY_HOME 或 ~/.geoboundary
```

`CacheEntry`：`path`、`sha256`、`url`、`from_cache`。缓存按 URL 的 SHA-256 前 32 位分目录，内容文件以内容 SHA-256 命名；命中时重新计算文件 SHA-256，不一致则丢弃元数据并重新下载。

## 9. 许可与导出

```python
from geoboundary.licensing import (
    UNKNOWN_LICENSE_TOKENS, UNKNOWN_LICENSE_REASON,
    license_flags, license_is_unknown, summarize_licenses, ensure_exportable,
)

def license_flags(name: str | None) -> dict[str, bool | None]
def license_is_unknown(evidence: LicenseEvidence) -> str | None
def summarize_licenses(
    licenses: Sequence[LicenseEvidence], *, allow_unknown: bool = False
) -> LicenseSummary
def ensure_exportable(summary: LicenseSummary) -> None
```

`ensure_exportable` 在 `summary.blocked=True` 时抛 `LicenseBlockedError`（`license_blocked`）。

```python
from geoboundary.export import export_boundary, FORMAT_ALIASES, EXTENSIONS

def export_boundary(
    dataset_paths: Sequence[str | Path],
    output_path: str | Path,
    *,
    output_format: str = "gpkg",
    layer: str | None = None,
    target_crs: str | None = None,
    confirm_unknown_license: bool = False,
    overwrite: bool = False,
) -> ExportResult
```

`FORMAT_ALIASES`：`gpkg`/`geopackage`、`parquet`/`geoparquet`、`geojson`/`json`；`EXTENSIONS`：`.gpkg`、`.parquet`、`.geojson`。

行为摘要：

- 输入顺序即 `dataset_paths` 顺序；每个输入必须有 `manifest.json`。
- 导出前校验 manifest `checksums`，不一致抛 `checksum_mismatch`。
- 许可门禁先于写文件；`allow_unknown=confirm_unknown_license`。
- 写临时文件 → 回读校验要素数与 CRS → 原子替换；GeoJSON 强制 `EPSG:4326`。
- GPKG 多数据集保留独立图层；GeoParquet/GeoJSON 合并为 `boundary` 图层并加 `_source_dataset` 列。
- 写 `<output_path>.license.json`；`ExportResult.verified=True`。

## 10. 错误类型

全部继承 `GeoBoundaryError`（dataclass：`code`、`message`、`recoverable=False`、`suggestions=[]`，`to_dict()` 输出统一信封）：

`SourceError`（`source_error`）、`NotFoundError`（`not_found`）、`ChecksumError`（`checksum_mismatch`）、`DownloadTooLargeError`（`download_too_large`）、`UnsafeArchiveError`（`unsafe_archive`）、`FeatureCountMismatchError`（`feature_count_mismatch`）、`ValidationInputError`（`invalid_input`）、`AmbiguousRegionError`（`ambiguous_region`，附 `candidates`）、`OptionalDependencyError`（`missing_optional_dependency`）、`LicenseBlockedError`（`license_blocked`）、`ExportError`（`export_error`）、`ComparisonError`（`comparison_error`）、`CoverageError`（`coverage_error`）、`ReplayError`（`replay_error`）、`RateLimitedError`（`rate_limited`，`recoverable=True`）、`NetworkTimeoutError`（`timeout`，`recoverable=True`）、`JobError`（`job_error`，在 `jobs.py`）。

完整错误码与建议动作见 [architecture/error-codes.md](architecture/error-codes.md)。

## 11. MCP 构造

```python
from geoboundary.mcp_server import build_server, main

def build_server(
    *,
    source: GeoBoundariesSource | None = None,
    naturalearth: NaturalEarthSource | None = None,
    wkls: WklsSource | None = None,
    osm: OsmSource | None = None,
    cgaz: CgazSource | None = None,
    registry: SourceRegistry | None = None,
    natural_regions: NaturalRegionRegistry | None = None,
    jobs: JobStore | None = None,
    runner: JobRunner | None = None,
    job_workers: int = 4,
) -> MCPServer

def main() -> None  # 等价于 build_server().run(transport="stdio")
```

测试或嵌入时可注入 adapter / registry / job store / runner；未注入时按需惰性创建默认对象。`build_server()` 注册 6 个工具与 2 个资源，见 [mcp.md](mcp.md)。

## 12. SDK（`geoboundary.sdk`）

SDK 是同步/异步的薄封装；不复制业务判定，验收与导出仍调用 `assess_dataset` / `export_boundary`。

```python
from geoboundary import BoundaryDataset, GeoBoundary, Region

class Region:
    def __init__(self, candidate: RegionCandidate) -> None
    @classmethod
    def from_candidate(cls, candidate: RegionCandidate) -> Region
    def to_candidate(self) -> RegionCandidate
    # 属性：name, iso3, level, source, fetchable, path, id, bbox
```

`Region` 是不可变的候选视图，保留原始 `RegionCandidate`；支持相等与哈希（按 source/id/path/name/iso3/level）。

```python
class BoundaryDataset:
    def __init__(self, result: FetchResult) -> None
    # 属性：fetch_result, dataset_path, manifest_path, dataset_id,
    #       boundary, provenance, warnings（返回副本）
    def validate(self, **kwargs) -> QualityReport      # 透传 assess_dataset
    def export(self, output_path, **kwargs) -> ExportResult  # 透传 export_boundary
    def load_frame(self) -> gpd.GeoDataFrame           # gpd.read_file(dataset_path)
```

```python
class GeoBoundary:
    def __init__(
        self,
        *,
        geoboundaries: GeoBoundariesSource | None = None,
        naturalearth: NaturalEarthSource | None = None,
        wkls: WklsSource | None = None,
        osm: OsmSource | None = None,
        cgaz: CgazSource | None = None,
        dataset_root: str | Path | None = None,
        catalog: Catalog | None = None,
        natural_regions: NaturalRegionRegistry | None = None,
    ) -> None

    def __enter__(self) -> GeoBoundary
    def __exit__(self, *_: object) -> None
    def close(self) -> None

    def resolve(self, query: str, level_hint: str | None = None,
                country_hint: str | None = None) -> list[Region]

    def fetch(
        self,
        region: Region | RegionCandidate | Sequence[Region | RegionCandidate],
        source: str = "geoboundaries",
        level: str = "ADM1",
        variant: str = "simplified",
        scale: str = "10m",
        bbox: Sequence[float] | None = None,
        output_dir: str | Path | None = None,
        osm_ref: str | None = None,
        admin_level: str | None = None,
    ) -> BoundaryDataset

    def validate(self, path_or_dataset: str | Path | BoundaryDataset,
                 **kwargs) -> QualityReport
    def export(self, dataset: BoundaryDataset | str | Path
               | Sequence[BoundaryDataset | str | Path],
               output_path: str | Path, **kwargs) -> ExportResult

    async def aresolve(self, query, level_hint=None, country_hint=None) -> list[Region]
    async def afetch(self, region, source="geoboundaries", level="ADM1",
                     variant="simplified", scale="10m", bbox=None,
                     output_dir=None, osm_ref=None,
                     admin_level=None) -> BoundaryDataset
    async def avalidate(self, path_or_dataset, **kwargs) -> QualityReport
    async def aexport(self, dataset, output_path, **kwargs) -> ExportResult
```

SDK 语义：

- `resolve()` 返回全部候选，空结果返回 `[]`；不静默选择。只有在显式注入 `wkls` / `osm` adapter 时，对应来源才参与解析（避免可选依赖产生隐式网络访问）。geoBoundaries catalog 不可用时退化为 pycountry + 自然区域候选。
- `fetch()` 只接受一个 `Region` / `RegionCandidate`，或单元素序列；多候选抛 `AmbiguousRegionError`（带 candidates），空列表抛 `ValidationInputError`。
- 来源参数校验与 MCP 一致：geoBoundaries/CGAZ 拒绝 `bbox`；Natural Earth 拒绝 `variant != "simplified"`；未知 source 抛 `ValidationInputError`；`overture` / `overture-wkls` 会归一化为 `wkls`。
- wkls 使用 `candidate.path or candidate.id`；OSM 使用 `candidate.name` + `osm_ref or candidate.id`，并原样透传 `admin_level`；CGAZ 只用 `level`（`region` 仅为统一签名）。
- `validate(..., layer=...)` 会同时用于质量检查、覆盖与跨源对比（多图层 GeoPackage）；`export(..., layer=...)` 仅支持单数据集 GeoPackage。
- 注入的 adapter 由调用方管理，`close()` 只关闭 SDK 自己创建的 adapter；`dataset_root` 传给新建 adapter。
- `validate()` / `export()` 原样透传 kwargs；没有 MCP 的 job 接口，`fetch()` 同步执行。
- 异步方法用 `asyncio.to_thread` 包装同步实现，不阻塞事件循环。
- `BoundaryDataset.load_frame()` 直接 `gpd.read_file(dataset_path)`，只适用于 GeoJSON/GPKG 等可读格式（当前 adapter 统一写 GeoJSON）。

SDK 单元测试见 `tests/unit/test_sdk.py`（离线注入 adapter / MockTransport）。
