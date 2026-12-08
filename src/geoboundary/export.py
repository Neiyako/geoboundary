"""边界导出：许可门禁、GeoPackage/GeoParquet/GeoJSON 与回读校验。"""

from __future__ import annotations

import hashlib
import json
import os
import re
import shutil
import tempfile
from collections.abc import Sequence
from pathlib import Path

import geopandas as gpd
import pandas as pd
from pyproj import CRS

from . import __version__
from .errors import ChecksumError, ExportError, ValidationInputError
from .licensing import ensure_exportable, summarize_licenses
from .models import (
    DatasetManifest,
    ExportLayer,
    ExportResult,
    LicenseEvidence,
    utc_now,
)
from .security import safe_child_path

FORMAT_ALIASES = {
    "gpkg": "gpkg",
    "geopackage": "gpkg",
    "parquet": "geoparquet",
    "geoparquet": "geoparquet",
    "geojson": "geojson",
    "json": "geojson",
}
EXTENSIONS = {"gpkg": ".gpkg", "geoparquet": ".parquet", "geojson": ".geojson"}


def export_boundary(
    dataset_paths: Sequence[str | Path],
    output_path: str | Path,
    *,
    output_format: str = "gpkg",
    layer: str | None = None,
    target_crs: str | None = None,
    confirm_unknown_license: bool = False,
    overwrite: bool = False,
) -> ExportResult:
    paths = [Path(item).expanduser() for item in dataset_paths]
    if not paths:
        raise ValidationInputError(
            "至少需要一个 dataset_path",
            suggestions=["先调用 fetch_boundary 获取数据"],
        )
    fmt = FORMAT_ALIASES.get(output_format.strip().casefold())
    if fmt is None:
        raise ValidationInputError(
            f"不支持的导出格式 {output_format!r}",
            suggestions=[f"可选：{', '.join(sorted(set(FORMAT_ALIASES)))}"],
        )
    if layer and len(paths) > 1:
        raise ValidationInputError(
            "layer 参数仅用于单个数据集；多数据集请让每个 dataset 生成独立图层",
            suggestions=[
                "去掉 layer，使用 dataset_id 作为 GeoPackage 图层名",
                "或改用 geojson/geoparquet 合并输出",
            ],
        )

    output = Path(output_path).expanduser()
    if output.is_symlink():
        raise ExportError(
            f"输出路径不能是符号链接：{output}",
            code="invalid_output",
        )
    if output.is_dir():
        raise ExportError(
            f"输出路径是目录，需要文件路径：{output}",
            code="invalid_output",
        )
    if output.exists() and not output.is_file():
        raise ExportError(
            f"输出路径不是普通文件：{output}",
            code="invalid_output",
        )
    if output.exists() and not overwrite:
        raise ExportError(
            f"输出文件已存在：{output}",
            code="output_exists",
            suggestions=["换一个输出路径，或显式设置 overwrite=True"],
        )
    summary_path = Path(f"{output}.license.json")
    if summary_path.is_symlink():
        raise ExportError(
            f"许可摘要路径不能是符号链接：{summary_path}",
            code="invalid_output",
        )
    if summary_path.exists() and not overwrite:
        raise ExportError(
            f"许可摘要已存在：{summary_path}",
            code="output_exists",
            suggestions=["换一个输出路径，或显式设置 overwrite=True"],
        )
    output.parent.mkdir(parents=True, exist_ok=True)

    frames: list[gpd.GeoDataFrame] = []
    manifests: list[DatasetManifest] = []
    source_files: list[Path] = []
    warnings: list[str] = []
    licenses: list[LicenseEvidence] = []
    for path in paths:
        frame, manifest, source_file = _load_dataset(path)
        frames.append(frame)
        manifests.append(manifest)
        source_files.append(source_file)
        licenses.extend(_manifest_licenses(manifest))
        warnings.extend(_verify_checksums(manifest, source_file.parent))

    summary = summarize_licenses(
        licenses,
        allow_unknown=confirm_unknown_license,
    )
    ensure_exportable(summary)
    if confirm_unknown_license and summary.unknown:
        warnings.append(
            "用户已显式确认未知许可；仍需在交付说明中披露许可原文与复核人"
        )
    warnings.extend(summary.warnings)

    resolved_crs = _resolve_crs(frames, target_crs=target_crs, fmt=fmt)
    prepared: list[gpd.GeoDataFrame] = []
    for frame, source_file in zip(frames, source_files, strict=True):
        prepared.append(
            _prepare_frame(frame, resolved_crs, source_file, warnings)
        )

    layer_names = _layer_names(manifests, layer=layer, fmt=fmt)
    tmp_dir = Path(tempfile.mkdtemp(prefix=".geoboundary-export-", dir=output.parent))
    tmp_output = tmp_dir / f"output{EXTENSIONS[fmt]}"
    try:
        if fmt == "gpkg":
            for frame, name in zip(prepared, layer_names, strict=True):
                frame.to_file(tmp_output, driver="GPKG", layer=name, index=False)
        else:
            combined = _combine(prepared, manifests, warnings)
            if fmt == "geoparquet":
                combined.to_parquet(tmp_output, index=False)
            else:
                combined.to_file(tmp_output, driver="GeoJSON", index=False)
        export_layers, total_features = _verify_output(
            tmp_output, fmt, layer_names, prepared, manifests
        )
        os.replace(tmp_output, output)
    finally:
        shutil.rmtree(tmp_dir, ignore_errors=True)

    summary_payload = {
        "generated_at": utc_now().isoformat(),
        "tool_version": __version__,
        "output_path": str(output),
        "format": fmt,
        "datasets": [
            {
                "dataset_id": manifest.dataset_id,
                "source_file": str(source_file),
                "sources": [item.source_id for item in manifest.sources],
            }
            for manifest, source_file in zip(manifests, source_files, strict=True)
        ],
        "license_summary": summary.model_dump(mode="json"),
    }
    _write_text_atomic(
        summary_path,
        json.dumps(summary_payload, ensure_ascii=False, indent=2),
    )

    return ExportResult(
        output_path=str(output),
        format=fmt,
        layers=export_layers,
        feature_count=total_features,
        crs=resolved_crs,
        license_summary=summary,
        license_summary_path=str(summary_path),
        warnings=warnings,
        verified=True,
    )


def _load_dataset(path: Path) -> tuple[gpd.GeoDataFrame, DatasetManifest, Path]:
    if path.is_dir():
        dataset_dir = path
        manifest_path = dataset_dir / "manifest.json"
    else:
        dataset_dir = path.parent
        manifest_path = dataset_dir / "manifest.json"
    if not manifest_path.is_file():
        raise ExportError(
            f"找不到 manifest：{manifest_path}；无法验证来源与许可",
            code="missing_manifest",
            suggestions=[
                "只导出由 fetch_boundary 生成的数据集目录",
                "先调用 fetch_boundary 获取带 manifest 的数据",
            ],
        )
    try:
        manifest = DatasetManifest.model_validate_json(
            manifest_path.read_text(encoding="utf-8")
        )
    except Exception as exc:
        raise ExportError(
            f"manifest 无法解析：{manifest_path}：{exc}",
            code="manifest_invalid",
        ) from exc

    if path.is_dir():
        candidates: list[Path] = []
        for layer in manifest.layers:
            child = safe_child_path(dataset_dir, layer.path)
            if child is None:
                raise ExportError(
                    f"manifest 图层路径不安全：{layer.path!r}",
                    code="manifest_invalid",
                )
            candidates.append(child)
        source_file = next((item for item in candidates if item.is_file()), None)
    else:
        source_file = path
        declared: set[str] = set()
        for layer in manifest.layers:
            child = safe_child_path(dataset_dir, layer.path)
            if child is None:
                raise ExportError(
                    f"manifest 图层路径不安全：{layer.path!r}",
                    code="manifest_invalid",
                )
            declared.add(os.path.normcase(str(child)))
        for name in manifest.checksums:
            child = safe_child_path(dataset_dir, name)
            if child is None:
                raise ExportError(
                    f"manifest checksum 路径不安全：{name!r}",
                    code="manifest_invalid",
                )
            declared.add(os.path.normcase(str(child)))
        if os.path.normcase(str(source_file.resolve())) not in declared:
            raise ExportError(
                f"文件不属于该 dataset 的 manifest：{path}",
                code="dataset_not_in_manifest",
                suggestions=[
                    "直接传入 fetch_boundary 生成的 dataset 目录",
                    "或传入 manifest.layers/checksums 中声明的文件",
                ],
            )
    if source_file is None or not source_file.is_file():
        raise ExportError(
            f"manifest 指向的数据文件不存在：{manifest_path}",
            code="dataset_missing",
        )
    try:
        frame = gpd.read_file(source_file)
    except Exception as exc:
        raise ExportError(
            f"无法读取数据文件：{source_file}：{exc}",
            code="dataset_invalid",
        ) from exc
    if frame.empty:
        raise ExportError(
            f"数据文件没有要素：{source_file}",
            code="dataset_empty",
        )
    return frame, manifest, source_file


def _manifest_licenses(manifest: DatasetManifest) -> list[LicenseEvidence]:
    if manifest.licenses:
        return list(manifest.licenses)
    return [record.license for record in manifest.sources]


def _verify_checksums(manifest: DatasetManifest, dataset_dir: Path) -> list[str]:
    warnings: list[str] = []
    if not manifest.checksums:
        warnings.append(
            f"manifest {manifest.dataset_id} 没有 checksums，无法复核文件完整性"
        )
    for name, expected in manifest.checksums.items():
        path = safe_child_path(dataset_dir, name)
        if path is None:
            raise ExportError(
                f"manifest checksum 路径不安全：{name!r}",
                code="manifest_invalid",
            )
        if not path.is_file():
            warnings.append(f"manifest 记录的文件不存在，跳过校验：{name}")
            continue
        actual = _sha256_file(path)
        if actual != expected:
            raise ChecksumError(
                f"文件 {path} 的 SHA-256 与 manifest 不一致："
                f"期望 {expected}，实际 {actual}",
                suggestions=["重新 fetch_boundary", "检查文件是否被修改"],
            )
    return warnings


def _resolve_crs(
    frames: Sequence[gpd.GeoDataFrame],
    *,
    target_crs: str | None,
    fmt: str,
) -> str:
    if fmt == "geojson":
        if target_crs is not None:
            try:
                parsed = CRS.from_user_input(target_crs)
            except Exception as exc:
                raise ValidationInputError(
                    f"无效的 target_crs：{target_crs!r}",
                    suggestions=["使用 EPSG:4326 或省略该参数"],
                ) from exc
            if not parsed.equals(CRS.from_epsg(4326)):
                raise ValidationInputError(
                    "GeoJSON 仅支持 EPSG:4326；请改用 GeoPackage 或 GeoParquet",
                )
        return "EPSG:4326"
    if target_crs is not None:
        try:
            return CRS.from_user_input(target_crs).to_string()
        except Exception as exc:
            raise ValidationInputError(
                f"无效的 target_crs：{target_crs!r}",
                suggestions=["例如 EPSG:4326、EPSG:3857 或 EPSG:6933"],
            ) from exc
    first = frames[0].crs
    if first is None:
        raise ExportError(
            "输入数据缺少 CRS，不能导出",
            code="crs_missing",
            suggestions=["用 validate_boundary 检查数据，或先重投影"],
        )
    return first.to_string()


def _prepare_frame(
    frame: gpd.GeoDataFrame,
    target_crs: str,
    source_file: Path,
    warnings: list[str],
) -> gpd.GeoDataFrame:
    if frame.crs is None:
        raise ExportError(
            f"输入数据缺少 CRS：{source_file}",
            code="crs_missing",
        )
    current = frame.crs.to_string()
    prepared = frame
    if current != target_crs:
        prepared = frame.to_crs(target_crs)
        warnings.append(
            f"{source_file.name} 已从 {current} 重投影到 {target_crs}"
        )
    return prepared


def _layer_names(
    manifests: Sequence[DatasetManifest],
    *,
    layer: str | None,
    fmt: str,
) -> list[str]:
    if fmt != "gpkg":
        return ["boundary"]
    if layer:
        return [_safe_layer_name(layer)]
    names: list[str] = []
    for manifest in manifests:
        name = _safe_layer_name(manifest.dataset_id)
        candidate = name
        suffix = 2
        while candidate in names:
            candidate = f"{name}_{suffix}"
            suffix += 1
        names.append(candidate)
    return names


def _safe_layer_name(name: str) -> str:
    cleaned = re.sub(r"[^A-Za-z0-9_]+", "_", name).strip("_")
    return (cleaned or "boundary")[:60]


def _combine(
    frames: Sequence[gpd.GeoDataFrame],
    manifests: Sequence[DatasetManifest],
    warnings: list[str],
) -> gpd.GeoDataFrame:
    if len(frames) == 1:
        return frames[0]
    parts: list[gpd.GeoDataFrame] = []
    for frame, manifest in zip(frames, manifests, strict=True):
        part = frame.copy()
        part["_source_dataset"] = manifest.dataset_id
        parts.append(part)
    combined = gpd.GeoDataFrame(
        pd.concat(parts, ignore_index=True),
        geometry="geometry",
        crs=frames[0].crs,
    )
    warnings.append(
        f"已将 {len(frames)} 个数据集合并为单图层；新增 _source_dataset 列保留来源"
    )
    return combined


def _verify_output(
    path: Path,
    fmt: str,
    layer_names: Sequence[str],
    prepared: Sequence[gpd.GeoDataFrame],
    manifests: Sequence[DatasetManifest],
) -> tuple[list[ExportLayer], int]:
    if fmt == "gpkg":
        layers: list[ExportLayer] = []
        total = 0
        for name, frame, manifest in zip(
            layer_names, prepared, manifests, strict=True
        ):
            written = gpd.read_file(path, layer=name)
            if len(written) != len(frame):
                raise ExportError(
                    f"回读校验失败：图层 {name} 写出 {len(written)} 个要素，"
                    f"期望 {len(frame)} 个",
                    code="verification_failed",
                )
            if not _same_crs(written.crs, frame.crs):
                raise ExportError(
                    f"回读校验失败：图层 {name} 的 CRS 为 {written.crs}，"
                    f"期望 {frame.crs}",
                    code="verification_failed",
                )
            layers.append(
                ExportLayer(
                    name=name,
                    source_dataset=manifest.dataset_id,
                    feature_count=len(written),
                    crs=written.crs.to_string() if written.crs is not None else None,
                )
            )
            total += len(written)
        return layers, total

    written = gpd.read_parquet(path) if fmt == "geoparquet" else gpd.read_file(path)
    expected = sum(len(frame) for frame in prepared)
    if len(written) != expected:
        raise ExportError(
            f"回读校验失败：写出 {len(written)} 个要素，期望 {expected} 个",
            code="verification_failed",
        )
    expected_crs = prepared[0].crs if prepared else None
    if not _same_crs(written.crs, expected_crs):
        raise ExportError(
            f"回读校验失败：输出 CRS 为 {written.crs}，期望 {expected_crs}",
            code="verification_failed",
        )
    return (
        [
            ExportLayer(
                name="boundary",
                source_dataset=",".join(
                    manifest.dataset_id for manifest in manifests
                ),
                feature_count=len(written),
                crs=written.crs.to_string() if written.crs is not None else None,
            )
        ],
        len(written),
    )


def _same_crs(left: object, right: object) -> bool:
    if left is None or right is None:
        return left is None and right is None
    try:
        return CRS.from_user_input(left).equals(CRS.from_user_input(right))
    except Exception:
        return str(left) == str(right)


def _sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 256), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _write_text_atomic(path: Path, text: str) -> None:
    fd, tmp_name = tempfile.mkstemp(prefix=f".{path.name}.", dir=path.parent)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as handle:
            handle.write(text)
        os.replace(tmp_name, path)
    finally:
        Path(tmp_name).unlink(missing_ok=True)


__all__ = ["FORMAT_ALIASES", "export_boundary"]
