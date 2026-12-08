"""Provider-aware 跨源对比：先重投影，再按名称/ISO/包含匹配逐单元计算差异。"""

from __future__ import annotations

import json
import math
import unicodedata
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import geopandas as gpd
import shapely
from pyproj import CRS
from shapely import STRtree
from shapely.geometry.base import BaseGeometry
from shapely.ops import unary_union

from .errors import ComparisonError
from .models import ComparisonReport, UnitMatch, UnitRef, Verdict, utc_now
from .security import safe_child_path

DEFAULT_COMPARISON_CRS = "EPSG:6933"
DEFAULT_MIN_IOU = 0.9
DEFAULT_CONTAINMENT_THRESHOLD = 0.8
CONTAINMENT_MIN_AREA_RATIO = 0.5

_NAME_COLUMNS = (
    "name",
    "name_en",
    "name_primary",
    "admin",
    "admin_name",
    "shapename",
    "shape_name",
    "boundaryname",
    "boundary_name",
    "name_1",
    "name_2",
    "adm1_en",
    "adm2_en",
    "adm1_name",
    "adm2_name",
    "nom",
    "geounit",
    "geonunit",
)
_ID_COLUMNS = (
    "boundaryid",
    "boundary_id",
    "shapeid",
    "shape_id",
    "gid_1",
    "gid_2",
    "osm_ref",
    "osm_id",
    "id",
    "uuid",
)
_ISO_COLUMNS = (
    "iso3",
    "iso_a3",
    "adm0_a3",
    "sov_a3",
    "gu_a3",
    "su_a3",
    "iso2",
    "iso_a2",
    "shapegroup",
    "shape_group",
    "shapeiso",
    "shape_iso",
    "iso_3166_1",
    "iso3166_1",
)
_EMPTY_TOKENS = {"", "-99", "nan", "none", "n/a", "na", "<na>", "null"}
_ADMIN_SUFFIXES = frozenset(
    {
        "county",
        "parish",
        "district",
        "province",
        "state",
        "region",
        "prefecture",
        "governorate",
        "municipality",
        "city",
        "department",
        "arrondissement",
        "commune",
        "oblast",
        "raion",
        "voivodeship",
        "bundesland",
        "kanton",
        "canton",
        "fylke",
        "lan",
        "borough",
        "division",
        "subregion",
        "zone",
        "woreda",
        "kebele",
        "sector",
        "county borough",
    }
)


@dataclass
class _Unit:
    index: int
    name: str | None
    unit_id: str | None
    iso: str | None
    norm_name: str
    exact_name: str
    geometry: BaseGeometry
    bbox: tuple[float, float, float, float] | None


@dataclass
class _LoadedDataset:
    path: str
    name: str
    source: str | None
    iso: str | None
    crs: str | None
    feature_count: int
    frame: gpd.GeoDataFrame
    warnings: list[str] = field(default_factory=list)


@dataclass(frozen=True)
class _PairCandidate:
    score: float
    left_index: int
    right_index: int


def compare_boundaries(
    left: str | Path | gpd.GeoDataFrame,
    right: str | Path | gpd.GeoDataFrame,
    *,
    target_crs: str = DEFAULT_COMPARISON_CRS,
    name_column: str | None = None,
    id_column: str | None = None,
    min_iou: float = DEFAULT_MIN_IOU,
    containment_threshold: float = DEFAULT_CONTAINMENT_THRESHOLD,
    layer: str | None = None,
) -> ComparisonReport:
    """对比两份边界数据；同名/ISO/包含匹配后逐单元计算 IoU、Hausdorff 与对称差。"""
    _validate_thresholds(min_iou, containment_threshold)
    left_data = _load(left, "left", layer=layer)
    right_data = _load(right, "right", layer=layer)
    warnings = [*left_data.warnings, *right_data.warnings]
    if left_data.crs is None or right_data.crs is None:
        raise ComparisonError(
            "对比需要双方都有 CRS；缺少 CRS 的数据不能直接比较",
            code="crs_missing",
            suggestions=["用 validate_boundary 检查数据", "先设置或重投影 CRS"],
        )

    target = _crs_text(target_crs)
    crs_converted = not _crs_equal(left_data.crs, target) or not _crs_equal(
        right_data.crs, target
    )
    if not _crs_equal(left_data.crs, target):
        warnings.append(f"left 已从 {left_data.crs} 重投影到 {target}")
    if not _crs_equal(right_data.crs, target):
        warnings.append(f"right 已从 {right_data.crs} 重投影到 {target}")

    left_frame = _project(left_data, target)
    right_frame = _project(right_data, target)
    left_units = _units(
        left_frame,
        left_data.iso,
        left_data.name,
        name_column=name_column,
        id_column=id_column,
        warnings=warnings,
        label="left",
    )
    right_units = _units(
        right_frame,
        right_data.iso,
        right_data.name,
        name_column=name_column,
        id_column=id_column,
        warnings=warnings,
        label="right",
    )

    matches, left_only, right_only = _match_units(
        left_units,
        right_units,
        min_iou=min_iou,
        containment_threshold=containment_threshold,
    )
    geometry_mismatch_count = sum(
        1 for match in matches if match.status == "geometry_mismatch"
    )
    boundary_iou, boundary_symdiff, boundary_hausdorff, boundary_area_error = (
        _boundary_metrics(left_units, right_units)
    )
    verdict = _comparison_verdict(
        left_count=len(left_units),
        right_count=len(right_units),
        matched_count=len(matches),
        left_only_count=len(left_only),
        right_only_count=len(right_only),
        geometry_mismatch_count=geometry_mismatch_count,
    )
    if left_only or right_only:
        warnings.append(
            f"未匹配单元：left {len(left_only)} 个，right {len(right_only)} 个；"
            "不得把缺失单元当作几何差异忽略"
        )
    if geometry_mismatch_count:
        warnings.append(
            f"{geometry_mismatch_count} 个匹配单元的 IoU 低于阈值 {min_iou}"
        )
    if target == DEFAULT_COMPARISON_CRS:
        latitude = _mean_abs_latitude(left_data.frame)
        if latitude is not None and latitude > 50.0:
            warnings.append(
                f"数据平均绝对纬度约 {latitude:.1f}°；EPSG:6933 的 Hausdorff/"
                "质心距离在高纬可能失真，距离敏感场景请显式传 target_crs"
                "（如局部 UTM）"
            )

    return ComparisonReport(
        generated_at=utc_now(),
        left_path=left_data.path,
        right_path=right_data.path,
        left_name=left_data.name,
        right_name=right_data.name,
        left_source=left_data.source,
        right_source=right_data.source,
        left_crs=left_data.crs,
        right_crs=right_data.crs,
        comparison_crs=target,
        crs_converted=crs_converted,
        left_feature_count=left_data.feature_count,
        right_feature_count=right_data.feature_count,
        matched_count=len(matches),
        left_only_count=len(left_only),
        right_only_count=len(right_only),
        geometry_mismatch_count=geometry_mismatch_count,
        boundary_iou=boundary_iou,
        boundary_symmetric_difference_m2=boundary_symdiff,
        boundary_hausdorff_m=boundary_hausdorff,
        boundary_area_error_ratio=boundary_area_error,
        min_iou=min_iou,
        containment_threshold=containment_threshold,
        matches=matches,
        left_only=left_only,
        right_only=right_only,
        verdict=verdict,
        warnings=warnings,
    )


def load_unit_refs(
    source: str | Path | gpd.GeoDataFrame,
    *,
    name_column: str | None = None,
    id_column: str | None = None,
    layer: str | None = None,
) -> list[UnitRef]:
    """读取数据集的单元名称/ID 列表，用于覆盖检查；不计算几何指标。"""
    loaded = _load(source, "dataset", layer=layer)
    units = _units(
        loaded.frame,
        loaded.iso,
        loaded.name,
        name_column=name_column,
        id_column=id_column,
        warnings=[],
        label="dataset",
    )
    return [_unit_ref(unit) for unit in units]


def normalize_unit_name(value: Any, *, strip_admin_suffixes: bool = True) -> str:
    """去重音、大小写与标点；可选去掉常见行政后缀，用于跨源名称匹配。"""
    if value is None:
        return ""
    text = unicodedata.normalize("NFKD", str(value))
    text = "".join(char for char in text if not unicodedata.combining(char))
    # 保留 Unicode 字母/数字（中日韩、阿拉伯、西里尔等），只把标点折叠为空格。
    text = "".join(char if char.isalnum() else " " for char in text).casefold().strip()
    tokens = text.split()
    if strip_admin_suffixes:
        while len(tokens) > 1 and tokens[-1] in _ADMIN_SUFFIXES:
            tokens.pop()
    return " ".join(tokens)


def _validate_thresholds(min_iou: float, containment_threshold: float) -> None:
    for name, value in (
        ("min_iou", min_iou),
        ("containment_threshold", containment_threshold),
    ):
        if not 0.0 <= value <= 1.0:
            raise ComparisonError(
                f"{name} 必须在 [0,1] 内，收到 {value}",
                code="invalid_threshold",
            )


def _load(
    source: str | Path | gpd.GeoDataFrame,
    label: str,
    *,
    layer: str | None,
) -> _LoadedDataset:
    if isinstance(source, gpd.GeoDataFrame):
        frame = source.copy()
        path = f"<{label} GeoDataFrame>"
        name = label
        source_id = None
        iso = None
    else:
        path_obj = Path(source).expanduser()
        source_file, manifest_info = _resolve_dataset(path_obj, layer=layer)
        read_layer = (
            layer
            if source_file.suffix.casefold() in {".gpkg", ".gdb"}
            else None
        )
        try:
            if source_file.suffix.casefold() == ".parquet":
                frame = gpd.read_parquet(source_file)
            else:
                frame = gpd.read_file(source_file, layer=read_layer)
        except Exception as exc:
            raise ComparisonError(
                f"无法读取 {label} 数据：{source_file}：{exc}",
                code="dataset_invalid",
            ) from exc
        path = str(source_file)
        dataset_dir = source_file.parent
        name = (
            dataset_dir.name
            if (dataset_dir / "manifest.json").is_file()
            else source_file.stem
        )
        source_id, iso = manifest_info

    if frame.empty:
        raise ComparisonError(
            f"{label} 数据没有要素：{path}",
            code="dataset_empty",
        )
    crs_text = frame.crs.to_string() if frame.crs is not None else None
    return _LoadedDataset(
        path=path,
        name=name,
        source=source_id,
        iso=iso,
        crs=crs_text,
        feature_count=len(frame),
        frame=frame,
    )


def _resolve_dataset(
    path: Path,
    *,
    layer: str | None,
) -> tuple[Path, tuple[str | None, str | None]]:
    directory = path if path.is_dir() else path.parent
    manifest_path = directory / "manifest.json"
    manifest: dict[str, Any] | None = None
    if manifest_path.is_file():
        try:
            raw = json.loads(manifest_path.read_text(encoding="utf-8"))
        except Exception as exc:
            raise ComparisonError(
                f"manifest 无法解析：{manifest_path}：{exc}",
                code="manifest_invalid",
            ) from exc
        if isinstance(raw, dict):
            manifest = raw

    if path.is_dir():
        candidates: list[Path] = []
        if layer is not None:
            candidates.extend(
                [
                    path / f"{layer}.geojson",
                    path / f"{layer}.gpkg",
                    path / f"{layer}.parquet",
                ]
            )
        if manifest is not None:
            for item in manifest.get("layers", []):
                if not isinstance(item, dict) or not isinstance(item.get("path"), str):
                    continue
                if layer is not None and item.get("name") != layer:
                    continue
                child = safe_child_path(path, item["path"])
                if child is not None:
                    candidates.append(child)
        candidates.extend(sorted(path.glob("*.geojson")))
        candidates.extend(sorted(path.glob("*.gpkg")))
        candidates.extend(sorted(path.glob("*.parquet")))
        source_file = next((item for item in candidates if item.is_file()), None)
        if source_file is None:
            raise ComparisonError(
                f"dataset 目录中没有可读取的边界文件：{path}",
                code="dataset_missing",
            )
    else:
        source_file = path
        if not source_file.is_file():
            raise ComparisonError(
                f"数据文件不存在：{source_file}",
                code="dataset_missing",
            )

    source_id: str | None = None
    iso: str | None = None
    if manifest is not None:
        sources = manifest.get("sources")
        if isinstance(sources, list) and sources and isinstance(sources[0], dict):
            raw_source = sources[0].get("source_id")
            source_id = raw_source if isinstance(raw_source, str) else None
            raw_iso = sources[0].get("iso3")
            iso = raw_iso.upper() if isinstance(raw_iso, str) and raw_iso else None
    return source_file, (source_id, iso)


def _crs_text(value: str) -> str:
    try:
        crs = CRS.from_user_input(value)
    except Exception as exc:
        raise ComparisonError(
            f"无效的目标 CRS：{value!r}",
            code="invalid_crs",
        ) from exc
    if crs.is_geographic:
        raise ComparisonError(
            f"目标 CRS 必须是投影坐标系（面积/距离需要米制）：{crs.to_string()}",
            code="invalid_crs",
            suggestions=["使用默认 EPSG:6933（等积、米制）"],
        )
    axis = crs.axis_info[0] if crs.axis_info else None
    factor = getattr(axis, "unit_conversion_factor", None) if axis is not None else None
    if factor is not None and abs(float(factor) - 1.0) > 1e-9:
        raise ComparisonError(
            f"目标 CRS 的线性单位必须是米，{crs.to_string()} 的单位换乘系数为 {factor}",
            code="invalid_crs",
            suggestions=["使用默认 EPSG:6933（米制）"],
        )
    return crs.to_string()


def _crs_equal(left: str | None, right: str) -> bool:
    if left is None:
        return False
    try:
        return CRS.from_user_input(left).equals(CRS.from_user_input(right))
    except Exception:
        return left == right


def _project(data: _LoadedDataset, target: str) -> gpd.GeoDataFrame:
    frame = data.frame
    if frame.crs is None:
        raise ComparisonError(
            f"{data.name} 缺少 CRS，不能重投影后比较",
            code="crs_missing",
        )
    if not _crs_equal(frame.crs.to_string(), target):
        frame = frame.to_crs(target)
    return frame


def _units(
    frame: gpd.GeoDataFrame,
    dataset_iso: str | None,
    dataset_name: str,
    *,
    name_column: str | None,
    id_column: str | None,
    warnings: list[str],
    label: str,
) -> list[_Unit]:
    columns = {str(column).casefold(): str(column) for column in frame.columns}
    name_col = _pick_column(columns, name_column, _NAME_COLUMNS)
    id_col = _pick_column(columns, id_column, _ID_COLUMNS)
    iso_col = _pick_column(columns, None, _ISO_COLUMNS)
    if name_col is None:
        warnings.append(
            f"{label} 未找到名称列；将只依赖 ISO/几何包含匹配，结果可能不完整"
        )
    if iso_col is None and dataset_iso is None:
        warnings.append(f"{label} 未找到 ISO 列；跨国家同名单元可能误匹配")

    units: list[_Unit] = []
    invalid_count = 0
    empty_count = 0
    for position, (_, row) in enumerate(frame.iterrows()):
        geometry = row.get(frame.geometry.name)
        if geometry is None or not isinstance(geometry, BaseGeometry) or geometry.is_empty:
            empty_count += 1
            geometry = shapely.GeometryCollection()
        elif not geometry.is_valid:
            invalid_count += 1
            geometry = shapely.make_valid(geometry)
        name = _text(row.get(name_col)) if name_col is not None else None
        unit_id = _text(row.get(id_col)) if id_col is not None else None
        iso = _text(row.get(iso_col)) if iso_col is not None else dataset_iso
        if iso is not None:
            iso = iso.upper()
        units.append(
            _Unit(
                index=position,
                name=name,
                unit_id=unit_id,
                iso=iso,
                norm_name=normalize_unit_name(name),
                exact_name=normalize_unit_name(name, strip_admin_suffixes=False),
                geometry=geometry,
                bbox=_bounds(geometry),
            )
        )
    if invalid_count:
        warnings.append(f"{label}: {invalid_count} 个几何无效，已用 make_valid 修复后比较")
    if empty_count:
        warnings.append(f"{label}: {empty_count} 个几何为空，无法参与几何指标")
    if not units:
        warnings.append(f"{label} 没有可比较的单元")
    return units


def _pick_column(
    columns: dict[str, str],
    explicit: str | None,
    candidates: tuple[str, ...],
) -> str | None:
    if explicit is not None:
        return columns.get(explicit.casefold(), explicit)
    for candidate in candidates:
        found = columns.get(candidate.casefold())
        if found is not None:
            return found
    return None


def _match_units(
    left_units: list[_Unit],
    right_units: list[_Unit],
    *,
    min_iou: float,
    containment_threshold: float,
) -> tuple[list[UnitMatch], list[UnitRef], list[UnitRef]]:
    matches: list[UnitMatch] = []
    matched_left: set[int] = set()
    matched_right: set[int] = set()

    right_by_iso_exact: dict[tuple[str, str], list[int]] = {}
    right_by_iso_norm: dict[tuple[str, str], list[int]] = {}
    right_by_exact: dict[str, list[int]] = {}
    right_by_norm: dict[str, list[int]] = {}
    for right in right_units:
        if right.exact_name:
            right_by_iso_exact.setdefault(
                (right.iso or "", right.exact_name), []
            ).append(right.index)
            right_by_exact.setdefault(right.exact_name, []).append(right.index)
        if right.norm_name:
            right_by_iso_norm.setdefault(
                (right.iso or "", right.norm_name), []
            ).append(right.index)
            right_by_norm.setdefault(right.norm_name, []).append(right.index)
    right_lookup = {unit.index: unit for unit in right_units}
    left_lookup = {unit.index: unit for unit in left_units}

    def _assign(pairs: list[tuple[float, int, int, str]]) -> None:
        pairs.sort(key=lambda item: (-item[0], item[1], item[2]))
        for _score, left_index, right_index, method in pairs:
            if left_index in matched_left or right_index in matched_right:
                continue
            matched_left.add(left_index)
            matched_right.add(right_index)
            matches.append(
                _match_payload(
                    left_lookup[left_index],
                    right_lookup[right_index],
                    method=method,
                    min_iou=min_iou,
                )
            )

    def _collect(
        right_map: dict[Any, list[int]],
        key_fn: Callable[[_Unit], Any],
        *,
        guard_iso: bool,
    ) -> list[tuple[float, int, int, str]]:
        pairs: list[tuple[float, int, int, str]] = []
        for left in left_units:
            if left.index in matched_left:
                continue
            key = key_fn(left)
            if key is None:
                continue
            method = "iso+name" if left.iso else "name"
            for right_index in right_map.get(key, []):
                right_unit = right_lookup[right_index]
                if right_index in matched_right:
                    continue
                if (
                    guard_iso
                    and left.iso
                    and right_unit.iso
                    and left.iso != right_unit.iso
                ):
                    continue
                pairs.append(
                    (
                        _iou(left.geometry, right_unit.geometry),
                        left.index,
                        right_index,
                        method,
                    )
                )
        return pairs

    def _exact_key(unit: _Unit) -> tuple[str, str] | None:
        return (unit.iso or "", unit.exact_name) if unit.exact_name else None

    def _norm_key(unit: _Unit) -> tuple[str, str] | None:
        return (unit.iso or "", unit.norm_name) if unit.norm_name else None

    def _exact_name(unit: _Unit) -> str | None:
        return unit.exact_name or None

    def _norm_name(unit: _Unit) -> str | None:
        return unit.norm_name or None

    # 先精确名，再去后缀名；每轮先 ISO+名称，再名称（一侧缺 ISO 时）。
    # 同一 key 内按 IoU 从高到低贪心，避免行序抢占。
    _assign(_collect(right_by_iso_exact, _exact_key, guard_iso=False))
    _assign(_collect(right_by_iso_norm, _norm_key, guard_iso=False))
    _assign(_collect(right_by_exact, _exact_name, guard_iso=True))
    _assign(_collect(right_by_norm, _norm_name, guard_iso=True))

    overlaps = _containment_candidates(
        [unit for unit in left_units if unit.index not in matched_left],
        [unit for unit in right_units if unit.index not in matched_right],
        containment_threshold=containment_threshold,
    )
    for candidate in overlaps:
        if (
            candidate.left_index in matched_left
            or candidate.right_index in matched_right
        ):
            continue
        matched_left.add(candidate.left_index)
        matched_right.add(candidate.right_index)
        matches.append(
            _match_payload(
                left_lookup[candidate.left_index],
                right_lookup[candidate.right_index],
                method="containment",
                min_iou=min_iou,
                containment_score=candidate.score,
            )
        )

    matches.sort(key=lambda item: item.left_index)
    left_only = [
        _unit_ref(unit) for unit in left_units if unit.index not in matched_left
    ]
    right_only = [
        _unit_ref(unit) for unit in right_units if unit.index not in matched_right
    ]
    return matches, left_only, right_only


def _containment_candidates(
    left_units: list[_Unit],
    right_units: list[_Unit],
    *,
    containment_threshold: float,
) -> list[_PairCandidate]:
    if not left_units or not right_units:
        return []
    geometries = [
        unit.geometry if not unit.geometry.is_empty else None for unit in right_units
    ]
    valid_indices = [
        index for index, geometry in enumerate(geometries) if geometry is not None
    ]
    if not valid_indices:
        return []
    tree = STRtree([geometries[index] for index in valid_indices])
    candidates: list[_PairCandidate] = []
    for left in left_units:
        if left.geometry.is_empty:
            continue
        left_area = left.geometry.area
        if left_area <= 0:
            continue
        for position in tree.query(left.geometry):
            right = right_units[valid_indices[int(position)]]
            right_area = right.geometry.area
            if right_area <= 0:
                continue
            try:
                intersection = left.geometry.intersection(right.geometry).area
            except Exception:
                continue
            if not math.isfinite(intersection):
                continue
            if min(left_area, right_area) / max(left_area, right_area) < CONTAINMENT_MIN_AREA_RATIO:
                # 小单元完全套在大单元里时 min 口径会给出 1.0，面积比先挡掉“包含≠同一单元”。
                continue
            # 双向覆盖：交集必须同时占两边面积的 containment_threshold 以上。
            score = intersection / max(left_area, right_area)
            if score >= containment_threshold:
                candidates.append(
                    _PairCandidate(
                        score=float(score),
                        left_index=left.index,
                        right_index=right.index,
                    )
                )
    candidates.sort(key=lambda item: (-item.score, item.left_index, item.right_index))
    return candidates


def _match_payload(
    left: _Unit,
    right: _Unit,
    *,
    method: str,
    min_iou: float,
    containment_score: float | None = None,
) -> UnitMatch:
    iou, symdiff, hausdorff, centroid = _pair_metrics(left.geometry, right.geometry)
    area_error = _area_error_ratio(left.geometry, right.geometry)
    status = "match" if iou >= min_iou else "geometry_mismatch"
    evidence_parts = [f"method={method}", f"iou={iou:.6f}"]
    if containment_score is not None:
        evidence_parts.append(f"containment={containment_score:.6f}")
    if hausdorff is not None:
        evidence_parts.append(f"hausdorff_m={hausdorff:.3f}")
    if status != "match":
        evidence_parts.append(f"iou<{min_iou}")
    return UnitMatch(
        left_index=left.index,
        right_index=right.index,
        left_name=left.name,
        right_name=right.name,
        left_id=left.unit_id,
        right_id=right.unit_id,
        match_method=method,
        iou=iou,
        symmetric_difference_m2=symdiff,
        hausdorff_m=hausdorff,
        centroid_distance_m=centroid,
        area_error_ratio=area_error,
        status=status,
        evidence="; ".join(evidence_parts),
    )


def _pair_metrics(
    left: BaseGeometry,
    right: BaseGeometry,
) -> tuple[float, float | None, float | None, float | None]:
    if left.is_empty or right.is_empty:
        return 0.0, None, None, None
    try:
        intersection = left.intersection(right).area
        union = left.union(right).area
        symmetric_difference = left.symmetric_difference(right).area
        hausdorff = float(shapely.hausdorff_distance(left, right))
        centroid = float(left.centroid.distance(right.centroid))
    except Exception:
        return 0.0, None, None, None
    iou = float(intersection / union) if union > 0 else 0.0
    if not math.isfinite(iou):
        iou = 0.0
    return (
        iou,
        _finite(symmetric_difference),
        _finite(hausdorff),
        _finite(centroid),
    )


def _boundary_metrics(
    left_units: list[_Unit],
    right_units: list[_Unit],
) -> tuple[float | None, float | None, float | None, float | None]:
    left_union = _union(left_units)
    right_union = _union(right_units)
    if left_union is None or right_union is None:
        return None, None, None, None
    iou, symdiff, hausdorff, _ = _pair_metrics(left_union, right_union)
    return iou, symdiff, hausdorff, _area_error_ratio(left_union, right_union)


def _area_error_ratio(
    left: BaseGeometry | None,
    right: BaseGeometry | None,
) -> float | None:
    if left is None or right is None or left.is_empty or left.area == 0:
        return None
    delta = abs(float(right.area) - float(left.area)) / float(left.area)
    return delta if math.isfinite(delta) else None


def _mean_abs_latitude(frame: gpd.GeoDataFrame) -> float | None:
    if frame.crs is None or frame.empty:
        return None
    try:
        bounds = frame.to_crs("EPSG:4326").total_bounds
    except Exception:
        return None
    if len(bounds) != 4 or not all(math.isfinite(value) for value in bounds):
        return None
    return (abs(float(bounds[1])) + abs(float(bounds[3]))) / 2.0


def _union(units: list[_Unit]) -> BaseGeometry | None:
    geometries = [
        unit.geometry
        for unit in units
        if unit.geometry is not None and not unit.geometry.is_empty
    ]
    if not geometries:
        return None
    try:
        return unary_union(geometries)
    except Exception:
        return None


def _comparison_verdict(
    *,
    left_count: int,
    right_count: int,
    matched_count: int,
    left_only_count: int,
    right_only_count: int,
    geometry_mismatch_count: int,
) -> Verdict:
    if left_count == 0 or right_count == 0:
        return Verdict.INSUFFICIENT_EVIDENCE
    if matched_count == 0:
        return Verdict.FAILED
    if left_only_count or right_only_count or geometry_mismatch_count:
        return Verdict.PASSED_WITH_WARNINGS
    return Verdict.PASSED


def _unit_ref(unit: _Unit) -> UnitRef:
    return UnitRef(
        name=unit.name,
        unit_id=unit.unit_id,
        index=unit.index,
        bbox=unit.bbox,
    )


def _bounds(geometry: BaseGeometry) -> tuple[float, float, float, float] | None:
    if geometry.is_empty:
        return None
    bounds = geometry.bounds
    if len(bounds) != 4 or not all(math.isfinite(value) for value in bounds):
        return None
    return (float(bounds[0]), float(bounds[1]), float(bounds[2]), float(bounds[3]))


def _iou(left: BaseGeometry, right: BaseGeometry) -> float:
    if left.is_empty or right.is_empty:
        return 0.0
    try:
        intersection = left.intersection(right).area
        union = left.union(right).area
    except Exception:
        return 0.0
    return float(intersection / union) if union > 0 else 0.0


def _text(value: Any) -> str | None:
    if value is None:
        return None
    text = str(value).strip()
    if text.casefold() in _EMPTY_TOKENS:
        return None
    return text


def _finite(value: float) -> float | None:
    return float(value) if math.isfinite(value) else None


__all__ = [
    "DEFAULT_COMPARISON_CRS",
    "DEFAULT_CONTAINMENT_THRESHOLD",
    "DEFAULT_MIN_IOU",
    "compare_boundaries",
    "load_unit_refs",
    "normalize_unit_name",
]
