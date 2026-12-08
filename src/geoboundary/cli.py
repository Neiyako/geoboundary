"""Typer CLI：fetch / job / plan / validate / inspect / simplify / export /
providers / sources / cache。

设计约束：
- 薄封装同一 core（resolve/fetch/assess/export），不复制业务判定逻辑；
- 区域歧义时只列候选、绝不自动选择（退出码 3）；
- 许可未知不默认允许，导出沿用许可门禁；
- ``--json`` 输出稳定结构，错误统一为 ``{"status": "error", "error": {...}}``；
- CGAZ 与 ``--background`` 提交持久化 job，由独立子进程执行，退出后可轮询。
"""

from __future__ import annotations

import json
import math
import os
import shutil
import subprocess
import sys
import time
from collections.abc import Callable, Iterator
from contextlib import contextmanager, suppress
from enum import StrEnum
from pathlib import Path
from typing import Any, NoReturn

import typer
from rich.console import Console
from rich.table import Table

from . import __version__
from .assess import assess_dataset
from .cache import default_home
from .errors import ExportError, GeoBoundaryError, ValidationInputError
from .export import export_boundary
from .jobs import (
    TERMINAL_STATUSES,
    JobRecord,
    JobStatus,
    JobStore,
    default_jobs_path,
)
from .lockfile import LOCKFILE_NAME, load_lockfile
from .models import (
    DatasetManifest,
    FetchResult,
    QualityReport,
    ResolveResult,
    ResolveStatus,
    SimplifyReport,
)
from .natural_regions import load_natural_regions
from .registry import find_source, load_registry
from .resolve import resolve_region
from .security import redact_secrets
from .simplify import simplify_dataset, write_report
from .sources.cgaz import CgazSource, normalize_cgaz_adm
from .sources.geoboundaries import GeoBoundariesSource, normalize_adm, normalize_iso3
from .sources.naturalearth import NaturalEarthSource
from .sources.osm import OsmSource
from .sources.tianditu import TiandituSource
from .sources.wkls import WklsSource

CGAZ_GLOBAL_REFS = frozenset({"global", "all", "world", "*"})
SOURCE_ALIASES = {"overture": "wkls", "overture-wkls": "wkls"}

app = typer.Typer(
    name="geoboundary",
    help="边界数据组合层 CLI：解析、获取、验收、检查、导出与缓存管理。",
    no_args_is_help=True,
    add_completion=False,
)


class ExportFormat(StrEnum):
    GPKG = "gpkg"
    GEOPARQUET = "geoparquet"
    GEOJSON = "geojson"


@app.callback(invoke_without_command=True)
def _root(
    version: bool = typer.Option(
        False, "--version", "-V", help="显示版本并退出", is_eager=True
    ),
) -> None:
    if version:
        typer.echo(f"geoboundary {__version__}")
        raise typer.Exit()


# ---------------------------------------------------------------------------
# 输出与错误处理
# ---------------------------------------------------------------------------


def _echo_json(payload: dict[str, Any]) -> None:
    typer.echo(json.dumps(payload, ensure_ascii=False, indent=2, default=str))


def _internal_error(exc: Exception) -> GeoBoundaryError:
    return GeoBoundaryError(
        code="internal_error",
        message=redact_secrets(f"{type(exc).__name__}: {exc}"),
        suggestions=[
            "这是未映射的内部错误，不代表数据或质量结论",
            "记录输入与错误信息后重试或报告问题",
        ],
    )


def _fail(exc: GeoBoundaryError, *, json_output: bool) -> NoReturn:
    message = redact_secrets(exc.message)
    suggestions = [redact_secrets(item) for item in exc.suggestions]
    if json_output:
        _echo_json(
            {
                "status": "error",
                "error": {
                    "code": exc.code,
                    "message": message,
                    "recoverable": exc.recoverable,
                    "suggestions": suggestions,
                },
            }
        )
    else:
        typer.echo(f"[{exc.code}] {message}", err=True)
        for suggestion in suggestions:
            typer.echo(f"  建议：{suggestion}", err=True)
    raise typer.Exit(1)


@contextmanager
def _errors(json_output: bool) -> Iterator[None]:
    """把结构化错误映射为退出码 1；Typer 的用法错误（退出码 2）原样透传。"""
    try:
        yield
    except typer.Exit:
        raise
    except GeoBoundaryError as exc:
        _fail(exc, json_output=json_output)
    except Exception as exc:  # 未映射异常也必须给出结构化错误
        _fail(_internal_error(exc), json_output=json_output)


# ---------------------------------------------------------------------------
# fetch
# ---------------------------------------------------------------------------


@app.command()
def fetch(
    region_ref: str = typer.Argument(
        ..., help="ISO3、ISO3:ADMx、global（CGAZ）、wkls Overture id 或中文行政区名（tianditu）"
    ),
    source: str = typer.Option(
        "geoboundaries", "--source", "-s", help="geoboundaries|naturalearth|wkls|osm|cgaz|tianditu"
    ),
    level: str = typer.Option("ADM1", "--level", help="ADM0–ADM5；CGAZ 仅 ADM0–ADM2"),
    variant: str = typer.Option(
        "simplified", "--variant", help="geoBoundaries 变体：simplified|full"
    ),
    scale: str = typer.Option("10m", "--scale", help="Natural Earth 比例尺：10m|50m|110m"),
    bbox: str | None = typer.Option(
        None, "--bbox", help="xmin,ymin,xmax,ymax（EPSG:4326，仅 Natural Earth）"
    ),
    osm_ref: str | None = typer.Option(
        None, "--osm-ref", help="OSM 要素引用（relation/way id）"
    ),
    admin_level: str | None = typer.Option(
        None, "--admin-level", help="OSM 行政级别（如 8）"
    ),
    output_dir: Path | None = typer.Option(  # noqa: B008
        None, "--output-dir", help="数据集输出根目录（默认 GEOBOUNDARY_HOME/datasets）"
    ),
    background: bool = typer.Option(
        False, "--background", help="提交后台作业并立即返回 job_id"
    ),
    json_output: bool = typer.Option(False, "--json", help="输出 JSON"),
) -> None:
    """按来源获取边界；CGAZ 或 --background 时返回 job_id 与轮询提示。"""
    with _errors(json_output):
        parameters = _fetch_parameters(
            region_ref,
            source=source,
            level=level,
            variant=variant,
            scale=scale,
            bbox=bbox,
            osm_ref=osm_ref,
            admin_level=admin_level,
            output_dir=output_dir,
        )
        if background or parameters["source_id"] == "cgaz":
            payload = _submit_job(parameters)
            if json_output:
                _echo_json(payload)
            else:
                typer.echo(f"状态: {payload['status']}")
                typer.echo(f"job_id: {payload['job_id']}")
                typer.echo(f"轮询: {_poll_hint(str(payload['job_id']))}")
            return
        result = _run_fetch(parameters)
        if json_output:
            _echo_json({"status": "ok", **result.model_dump(mode="json")})
            return
        _print_fetch_result(result)


def _poll_hint(job_id: str) -> str:
    return (
        f"geoboundary job {job_id}（加 --wait 可阻塞到终态），"
        f'或 MCP get_job_status(job_id="{job_id}")'
    )


def _print_fetch_result(result: FetchResult) -> None:
    license_name = result.boundary.license.name or "未知（不得默认视为允许）"
    typer.echo("状态: ok")
    typer.echo(f"dataset_id: {result.dataset_id}")
    typer.echo(f"dataset_path: {result.dataset_path}")
    typer.echo(f"manifest_path: {result.manifest_path}")
    typer.echo(f"要素数: {result.boundary.feature_count}")
    typer.echo(f"许可: {license_name}")
    for warning in result.warnings:
        typer.echo(f"警告: {warning}")


def _normalize_source_id(value: str) -> str:
    normalized = value.strip().lower()
    return SOURCE_ALIASES.get(normalized, normalized)


def _fetch_parameters(
    region_ref: str,
    *,
    source: str,
    level: str,
    variant: str,
    scale: str,
    bbox: str | None,
    osm_ref: str | None,
    admin_level: str | None,
    output_dir: Path | None,
) -> dict[str, Any]:
    source_id = _normalize_source_id(source)
    registry = load_registry()
    entry = find_source(registry, source_id)
    if entry is None:
        raise ValidationInputError(
            f"未知数据源 {source!r}",
            suggestions=["可选：" + ", ".join(item.id for item in registry.sources)],
        )
    if entry.status != "active":
        raise ValidationInputError(
            f"数据源 {source_id!r} 当前状态为 {entry.status!r}，不可用于获取",
        )
    parsed_bbox = _parse_bbox(bbox)
    parameters: dict[str, Any] = {
        "source_id": source_id,
        "region_ref": region_ref,
        "level": level,
        "variant": variant,
        "scale": scale,
        "bbox": list(parsed_bbox) if parsed_bbox is not None else None,
        "output_dir": str(output_dir.expanduser()) if output_dir is not None else None,
        "osm_ref": osm_ref,
        "admin_level": admin_level,
    }
    if source_id == "cgaz":
        if region_ref.strip().lower() not in CGAZ_GLOBAL_REFS:
            raise ValidationInputError(
                "CGAZ 是全球复合数据，不能按国家/地区裁剪",
                suggestions=[
                    "region_ref 使用 global，用 --level ADM0/ADM1/ADM2 选择层级",
                    "需要单个国家时改用 --source geoboundaries",
                ],
            )
        if parameters["bbox"] is not None:
            raise ValidationInputError(
                "CGAZ 不支持 bbox 裁剪；请改用 --source naturalearth",
            )
        parameters["adm"] = normalize_cgaz_adm(level)
    elif source_id == "naturalearth":
        if variant != "simplified":
            raise ValidationInputError(
                "Natural Earth 不使用 variant；请改用 --scale 10m/50m/110m",
            )
    elif source_id == "geoboundaries" and parameters["bbox"] is not None:
        raise ValidationInputError(
            "geoBoundaries 不支持 bbox 裁剪；请改用 --source naturalearth",
        )
    elif source_id == "tianditu" and parameters["bbox"] is not None:
        raise ValidationInputError(
            "天地图按行政区名称获取，不支持 bbox 裁剪",
        )
    elif source_id == "osm" and parameters["bbox"] is not None:
        raise ValidationInputError(
            "OSM 不支持 bbox 裁剪；请改用 --source naturalearth",
        )
    return parameters


def _parse_bbox(value: str | None) -> tuple[float, float, float, float] | None:
    if value is None:
        return None
    parts = [part.strip() for part in value.split(",")]
    if len(parts) != 4:
        raise ValidationInputError(
            f"bbox 必须是 4 个数字，收到 {value!r}",
            suggestions=["格式：xmin,ymin,xmax,ymax（EPSG:4326）"],
        )
    try:
        numbers = tuple(float(part) for part in parts)
    except ValueError as exc:
        raise ValidationInputError(
            f"bbox 包含非数字：{value!r}",
            suggestions=["格式：xmin,ymin,xmax,ymax（EPSG:4326）"],
        ) from exc
    minx, miny, maxx, maxy = numbers
    if not all(math.isfinite(number) for number in numbers):
        raise ValidationInputError(f"bbox 包含非有限数值：{value!r}")
    if not (minx < maxx and miny < maxy):
        raise ValidationInputError(
            f"bbox 范围无效：{list(numbers)}",
            suggestions=["要求 minx < maxx 且 miny < maxy"],
        )
    return (minx, miny, maxx, maxy)


def _parse_region_ref(region_ref: str, level: str) -> tuple[str, str]:
    text = region_ref.strip()
    if not text:
        raise ValidationInputError(
            "region_ref 不能为空",
            suggestions=["例如 SEN 或 SEN:ADM1"],
        )
    if ":" in text:
        iso_part, _, level_part = text.partition(":")
        return normalize_iso3(iso_part), normalize_adm(level_part)
    return normalize_iso3(text), normalize_adm(level)


def _adapter_for(source_id: str) -> Any:
    """按 source id 构造 adapter；测试通过 monkeypatch 本模块的类名注入假实现。"""
    if source_id == "geoboundaries":
        return GeoBoundariesSource()
    if source_id == "naturalearth":
        return NaturalEarthSource()
    if source_id == "wkls":
        return WklsSource()
    if source_id == "osm":
        return OsmSource()
    if source_id == "cgaz":
        return CgazSource()
    if source_id == "tianditu":
        return TiandituSource()
    raise ValidationInputError(f"未知数据源 {source_id!r}")


def _run_fetch(
    parameters: dict[str, Any],
    *,
    progress: Callable[[float, str], None] | None = None,
    is_cancelled: Callable[[], bool] | None = None,
) -> FetchResult:
    source_id = str(parameters["source_id"])
    adapter = _adapter_for(source_id)
    destination = (
        Path(str(parameters["output_dir"])).expanduser()
        if parameters.get("output_dir")
        else None
    )
    try:
        if source_id == "cgaz":
            return adapter.fetch(
                str(parameters["adm"]),
                output_dir=destination,
                progress=progress,
                is_cancelled=is_cancelled,
            )
        if source_id == "wkls":
            return adapter.fetch(str(parameters["region_ref"]), output_dir=destination)
        if source_id == "osm":
            return adapter.fetch(
                str(parameters["region_ref"]),
                osm_ref=parameters.get("osm_ref"),
                admin_level=parameters.get("admin_level"),
                output_dir=destination,
            )
        if source_id == "tianditu":
            return adapter.fetch(str(parameters["region_ref"]), output_dir=destination)
        iso3, adm = _parse_region_ref(
            str(parameters["region_ref"]), str(parameters["level"])
        )
        if source_id == "naturalearth":
            return adapter.fetch(
                iso3,
                adm,
                scale=str(parameters.get("scale") or "10m"),
                bbox=parameters.get("bbox"),
                output_dir=destination,
            )
        return adapter.fetch(
            iso3,
            adm,
            variant=str(parameters.get("variant") or "simplified"),
            output_dir=destination,
        )
    finally:
        close = getattr(adapter, "close", None)
        if callable(close):
            close()


# ---------------------------------------------------------------------------
# 后台 job：持久化 + 独立子进程执行（CLI 退出后作业不受影响）
# ---------------------------------------------------------------------------


def _submit_job(parameters: dict[str, Any]) -> dict[str, Any]:
    store = JobStore(default_jobs_path())
    try:
        # 不在这里调用 recover_interrupted：并发提交时会把其他进程正在运行的
        # 作业误标为失败；恢复逻辑属于查询端（MCP get_job_status）。
        record = store.create(parameters)
    finally:
        store.close()
    _spawn_job_process(record.job_id)
    return {
        "status": "accepted",
        "job_id": record.job_id,
        "poll_with": "geoboundary job <job_id> 或 MCP get_job_status",
        "message": "获取已提交为后台作业；用 geoboundary job <job_id> 查询进度与结果",
    }


def _job_process_kwargs() -> dict[str, Any]:
    """把后台作业与父进程分离；Windows 使用 DETACHED_PROCESS。"""
    if os.name == "nt":
        return {
            "creationflags": getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0)
            | getattr(subprocess, "DETACHED_PROCESS", 0)
        }
    return {"start_new_session": True}


def _spawn_job_process(job_id: str) -> None:
    environment = os.environ.copy()
    import_root = str(Path(__file__).resolve().parents[1])
    existing = environment.get("PYTHONPATH")
    environment["PYTHONPATH"] = (
        import_root if not existing else os.pathsep.join([import_root, existing])
    )
    subprocess.Popen(
        [sys.executable, "-m", "geoboundary.cli", "_run-job", job_id],
        stdin=subprocess.DEVNULL,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
        close_fds=True,
        env=environment,
        **_job_process_kwargs(),
    )


@app.command("_run-job", hidden=True)
def run_job_command(
    job_id: str = typer.Argument(..., help="待执行的持久化作业 id"),
) -> None:
    """内部命令：在独立进程中执行已持久化的 fetch 作业。"""
    with _errors(False):
        payload = _run_persisted_job(job_id)
        typer.echo(f"job {job_id}: {payload['status']}")
        if payload["status"] != "ok":
            raise typer.Exit(1)


def _run_persisted_job(job_id: str) -> dict[str, Any]:
    store = JobStore(default_jobs_path())
    try:
        record = store.get(job_id)
        if record.status in TERMINAL_STATUSES:
            return {"status": "ok", "job_status": record.status.value}
        store.update(job_id, status=JobStatus.RUNNING, message="running")

        def progress(fraction: float, message: str = "") -> None:
            try:
                store.update(job_id, progress=fraction, message=message or None)
            except GeoBoundaryError:
                return

        def is_cancelled() -> bool:
            current = _safe_job_record(store, job_id)
            return current is None or current.status is JobStatus.CANCELLED

        try:
            result = _run_fetch(
                record.parameters, progress=progress, is_cancelled=is_cancelled
            )
        except Exception as exc:
            current = _safe_job_record(store, job_id)
            if current is not None and current.status is JobStatus.CANCELLED:
                return {"status": "cancelled", "job_status": "cancelled"}
            error = (
                exc.to_dict()
                if isinstance(exc, GeoBoundaryError)
                else _internal_error(exc).to_dict()
            )
            with suppress(GeoBoundaryError):
                store.update(
                    job_id,
                    status=JobStatus.FAILED,
                    message=str(error.get("message") or "failed"),
                    error=error,
                )
            return {"status": "failed", "error": error}
        store.update(
            job_id,
            status=JobStatus.SUCCEEDED,
            progress=1.0,
            message="succeeded",
            result=result.model_dump(mode="json"),
        )
        return {"status": "ok", "job_status": "succeeded"}
    finally:
        store.close()


def _safe_job_record(store: JobStore, job_id: str) -> JobRecord | None:
    try:
        return store.get(job_id)
    except GeoBoundaryError:
        return None


@app.command()
def job(
    job_id: str = typer.Argument(..., help="作业 id（fetch --background 返回）"),
    cancel: bool = typer.Option(False, "--cancel", help="请求取消作业"),
    wait: float | None = typer.Option(
        None, "--wait", help="最多等待 N 秒直到终态（0 表示只查一次）"
    ),
    json_output: bool = typer.Option(False, "--json", help="输出 JSON"),
) -> None:
    """查询或取消后台作业；未到终态时可用 --wait 阻塞等待。"""
    with _errors(json_output):
        store = JobStore(default_jobs_path())
        try:
            record = store.cancel(job_id) if cancel else store.get(job_id)
            if wait is not None and not cancel:
                deadline = time.monotonic() + max(0.0, wait)
                while (
                    record.status not in TERMINAL_STATUSES
                    and time.monotonic() < deadline
                ):
                    time.sleep(min(0.5, deadline - time.monotonic()))
                    record = store.get(job_id)
        finally:
            store.close()
        if json_output:
            _echo_json({"status": "ok", "job": record.model_dump(mode="json")})
        else:
            _print_job_record(record)


def _print_job_record(record: JobRecord) -> None:
    typer.echo(f"job_id: {record.job_id}")
    typer.echo(f"状态: {record.status.value}")
    typer.echo(f"进度: {record.progress:.0%}")
    if record.message:
        typer.echo(f"说明: {record.message}")
    for label, value in (("result", record.result), ("error", record.error)):
        if value is not None:
            rendered = json.dumps(value, ensure_ascii=False, indent=2, default=str)
            typer.echo(f"{label}: {rendered}")


# ---------------------------------------------------------------------------
# plan
# ---------------------------------------------------------------------------


@app.command()
def plan(
    query: str = typer.Argument(..., help="区域名称、ISO 代码或自然区域名"),
    level: str | None = typer.Option(None, "--level", help="层级提示，例如 ADM1"),
    json_output: bool = typer.Option(False, "--json", help="输出 JSON"),
) -> None:
    """解析候选并列出名字/来源/层级/id/path；歧义时退出码 3，绝不自动选择。"""
    with _errors(json_output):
        catalog, catalog_warning = _load_catalog()
        result = resolve_region(
            query,
            catalog=catalog,
            level_hint=level,
            natural_regions=load_natural_regions(),
        )
        if catalog_warning:
            result = result.model_copy(
                update={"warnings": [catalog_warning, *result.warnings]}
            )
        if result.status is ResolveStatus.NOT_FOUND:
            raise GeoBoundaryError(
                code="not_found",
                message=result.message or f"未找到区域：{query}",
                suggestions=[
                    "尝试 ISO3、英文名或更具体的名称",
                    "去掉 --level 过滤后重试",
                ],
            )
        if json_output:
            _echo_json(result.model_dump(mode="json"))
        else:
            _print_resolve_result(result)
        if result.status is ResolveStatus.AMBIGUOUS:
            raise typer.Exit(3)


def _load_catalog() -> tuple[Any | None, str | None]:
    adapter = GeoBoundariesSource()
    try:
        return adapter.catalog(), None
    except GeoBoundaryError as exc:
        return None, f"geoBoundaries catalog 不可用，已跳过该来源：{exc.message}"
    finally:
        close = getattr(adapter, "close", None)
        if callable(close):
            close()


def _print_resolve_result(result: ResolveResult) -> None:
    typer.echo(f"查询: {result.query}")
    typer.echo(f"状态: {result.status.value}")
    if result.message:
        typer.echo(f"说明: {result.message}")
    for index, candidate in enumerate(result.candidates, start=1):
        typer.echo(
            f"{index}. name={candidate.name} source={candidate.source} "
            f"level={candidate.level or '-'} id={candidate.id or '-'} "
            f"path={candidate.path or '-'} "
            f"fetchable={'yes' if candidate.fetchable else 'no'}"
        )
    if result.sources_queried:
        typer.echo(f"已查询: {', '.join(result.sources_queried)}")
    for warning in result.warnings:
        typer.echo(f"警告: {warning}")


# ---------------------------------------------------------------------------
# validate
# ---------------------------------------------------------------------------


@app.command()
def validate(
    path: str = typer.Argument(..., help="数据集目录或数据文件路径"),
    reference: Path | None = typer.Option(  # noqa: B008
        None, "--reference", help="参考数据集路径（跨源逐单元对比）"
    ),
    expected_units: str | None = typer.Option(
        None, "--expected-units", help="逗号分隔的期望单元名"
    ),
    expected_count: int | None = typer.Option(
        None, "--expected-count", min=0, help="期望单元数量"
    ),
    replay: bool | None = typer.Option(
        None,
        "--replay/--no-replay",
        help="强制开启/关闭离线重放；默认按 lockfile 自动判断",
    ),
    profile: str | None = typer.Option(None, "--profile", help="质量检查 profile"),
    json_output: bool = typer.Option(False, "--json", help="输出 JSON"),
) -> None:
    """质量报告 + 覆盖完整性 + 跨源对比 + 离线重放。"""
    with _errors(json_output):
        report = assess_dataset(
            path,
            profile=profile,
            reference_path=reference,
            expected_units=_split_units(expected_units),
            expected_count=expected_count,
            replay=replay,
        )
        if json_output:
            _echo_json({"status": "ok", "report": report.model_dump(mode="json")})
            return
        _print_quality_report(report)


def _split_units(value: str | None) -> list[str] | None:
    if value is None:
        return None
    units = [part.strip() for part in value.split(",") if part.strip()]
    if not units:
        raise ValidationInputError(
            "--expected-units 至少需要一个单元名",
            suggestions=["例如 --expected-units Dakar,Thiès"],
        )
    return units


def _print_quality_report(report: QualityReport) -> None:
    typer.echo(f"verdict: {report.verdict.value}")
    summary = ", ".join(f"{key}={value}" for key, value in report.summary.items())
    if summary:
        typer.echo(f"checks: {summary}")
    if report.dataset_fingerprint:
        typer.echo(f"dataset_fingerprint: {report.dataset_fingerprint}")
    for check in report.checks:
        typer.echo(f"- [{check.status.value}] {check.check_id}: {check.message}")
    if report.coverage is not None:
        typer.echo(
            f"coverage: {report.coverage.verdict.value}"
            f"（期望来源 {report.coverage.expected_source}）"
        )
    if report.comparison is not None:
        typer.echo(
            f"comparison: {report.comparison.verdict.value}"
            f"（matched {report.comparison.matched_count}）"
        )
    if report.replay is not None:
        typer.echo(f"replay: {report.replay.status.value}")


# ---------------------------------------------------------------------------
# inspect
# ---------------------------------------------------------------------------


@app.command()
def inspect(
    path: str = typer.Argument(..., help="数据集目录或数据文件路径"),
    json_output: bool = typer.Option(False, "--json", help="输出 JSON"),
) -> None:
    """查看 manifest 与 lockfile 摘要（图层、来源、许可、校验和、lockfile 是否存在）。"""
    with _errors(json_output):
        payload = _inspect_dataset(Path(path).expanduser())
        if json_output:
            _echo_json(payload)
            return
        _print_inspect(payload)


def _dataset_directory(path: Path) -> Path:
    if path.is_dir():
        return path
    if path.is_file():
        return path.parent
    raise ValidationInputError(
        f"路径不存在：{path}",
        suggestions=[
            "先运行 geoboundary fetch 生成数据集目录",
            "传入 dataset 目录或 boundary.geojson 文件",
        ],
    )


def _inspect_dataset(path: Path) -> dict[str, Any]:
    directory = _dataset_directory(path)
    manifest_path = directory / "manifest.json"
    if not manifest_path.is_file():
        raise ExportError(
            f"找不到 manifest：{manifest_path}",
            code="manifest_missing",
            suggestions=["只检查由 geoboundary fetch 生成的数据集目录"],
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

    lock_path = directory / LOCKFILE_NAME
    lockfile: dict[str, Any]
    if lock_path.is_file():
        lockfile = {"present": True, "path": str(lock_path)}
        try:
            lock = load_lockfile(path)
        except GeoBoundaryError as exc:
            lockfile["error"] = exc.to_dict()
        else:
            lockfile.update(
                {
                    "dataset_id": lock.dataset_id,
                    "created_at": lock.created_at.isoformat(),
                    "dataset_fingerprint": lock.dataset_fingerprint,
                    "manifest_sha256": lock.manifest_sha256,
                    "files": [item.model_dump(mode="json") for item in lock.files],
                    "sources": [
                        {
                            "source_id": item.source_id,
                            "release": item.release,
                            "sha256": item.sha256,
                            "license_name": item.license_name,
                        }
                        for item in lock.sources
                    ],
                }
            )
    else:
        lockfile = {"present": False, "path": str(lock_path)}

    return {
        "status": "ok",
        "dataset_path": str(directory),
        "manifest_path": str(manifest_path),
        "dataset_id": manifest.dataset_id,
        "created_at": manifest.created_at.isoformat(),
        "layers": [layer.model_dump(mode="json") for layer in manifest.layers],
        "sources": [
            {
                "source_id": record.source_id,
                "name": record.name,
                "adm_level": record.adm_level,
                "iso3": record.iso3,
                "license": record.license.name,
                "download_url": record.download_url,
                "sha256": record.sha256,
            }
            for record in manifest.sources
        ],
        "licenses": [evidence.model_dump(mode="json") for evidence in manifest.licenses],
        "checksums": dict(manifest.checksums),
        "lockfile": lockfile,
    }


def _print_inspect(payload: dict[str, Any]) -> None:
    typer.echo(f"dataset_id: {payload['dataset_id']}")
    typer.echo(f"dataset_path: {payload['dataset_path']}")
    typer.echo(f"manifest: {payload['manifest_path']}")
    typer.echo(f"layers: {len(payload['layers'])}")
    for layer in payload["layers"]:
        typer.echo(
            f"  - {layer['name']} ({layer['format']}, {layer['feature_count']} features,"
            f" {layer.get('crs') or '-'})"
        )
    typer.echo(f"sources: {len(payload['sources'])}")
    for record in payload["sources"]:
        typer.echo(
            f"  - {record['source_id']} {record.get('iso3') or ''}"
            f" {record['adm_level']} license={record.get('license') or '未知'}"
        )
    typer.echo(f"licenses: {len(payload['licenses'])}")
    for evidence in payload["licenses"]:
        typer.echo(
            f"  - {evidence.get('name') or '未知'} {evidence.get('url') or ''}".rstrip()
        )
    typer.echo(f"checksums: {len(payload['checksums'])} 个文件")
    lockfile = payload["lockfile"]
    if lockfile.get("present") and "dataset_fingerprint" in lockfile:
        typer.echo(
            f"lockfile: 存在（{lockfile['path']}，{len(lockfile['files'])} 个文件，"
            f"fingerprint {lockfile['dataset_fingerprint'][:16]}…）"
        )
    elif lockfile.get("present"):
        typer.echo(f"lockfile: 存在但不可解析（{lockfile['path']}）")
    else:
        typer.echo(f"lockfile: 不存在（{lockfile['path']}）")


# ---------------------------------------------------------------------------
# export
# ---------------------------------------------------------------------------


@app.command()
def simplify(
    path: str = typer.Argument(..., help="数据集目录或边界文件路径"),
    level: str = typer.Option(
        "high", "--level", "-l", help="精度等级：low|medium|high|native"
    ),
    tolerance_m: float | None = typer.Option(
        None, "--tolerance-m", help="显式简化容差（米），覆盖等级预设"
    ),
    target_scale: int | None = typer.Option(
        None, "--target-scale", help="目标比例尺分母，如 250000"
    ),
    metric_crs: str | None = typer.Option(
        None, "--metric-crs", help="显式米制投影 CRS，如 EPSG:32631"
    ),
    output: str | None = typer.Option(
        None, "--output", "-o", help="输出文件；默认 <输入名>.<level>.<后缀>"
    ),
    report: str | None = typer.Option(
        None, "--report", help="JSON 报告路径；默认 <输出>.simplify.json"
    ),
    layer: str | None = typer.Option(None, "--layer", help="GPKG 输入/输出图层名"),
    overwrite: bool = typer.Option(False, "--overwrite", help="允许覆盖已存在输出"),
    json_output: bool = typer.Option(False, "--json", help="输出 JSON 报告"),
) -> None:
    """按精度等级简化边界，并写出前后偏差报告（顶点、Hausdorff、IoU、面积差）。"""
    with _errors(json_output):
        result = simplify_dataset(
            path,
            level=level,
            tolerance_m=tolerance_m,
            target_scale_denominator=target_scale,
            metric_crs=metric_crs,
            output_path=output,
            layer=layer,
            overwrite=overwrite,
        )
        sidecar = (
            Path(report).expanduser()
            if report
            else Path(result.output_path).with_suffix(".simplify.json")
        )
        sidecar = write_report(result, sidecar, overwrite=overwrite)
        if json_output:
            payload = result.model_dump(mode="json")
            payload["report_path"] = str(sidecar)
            _echo_json(payload)
            return
        _print_simplify(result, sidecar)


def _print_simplify(report: SimplifyReport, report_path: Path) -> None:
    console = Console()
    console.print(
        f"[bold]简化完成[/bold] {report.input_path} -> {report.output_path}"
    )
    console.print(
        f"等级 {report.level}；容差 {report.tolerance_m} m；"
        f"米制 CRS {report.metric_crs}（{report.metric_crs_method}）"
    )
    console.print(
        f"顶点 {report.before.vertices} -> {report.after.vertices}；"
        f"Hausdorff 最大 {report.deviation.hausdorff_m_max} m；"
        f"IoU {report.deviation.iou}"
    )
    if report.rejected_features:
        console.print(f"保留原几何的要素：{report.rejected_features} 个")
    console.print(f"报告：{report_path}")


@app.command()
def export(
    path: str = typer.Argument(..., help="数据集目录或数据文件路径"),
    output: Path = typer.Argument(..., help="输出文件路径"),  # noqa: B008
    format: ExportFormat = typer.Option(  # noqa: B008
        ExportFormat.GPKG, "--format", help="gpkg|geoparquet|geojson"
    ),
    confirm_unknown_license: bool = typer.Option(
        False,
        "--confirm-unknown-license",
        help="显式确认未知许可（仍需人工复核许可原文）",
    ),
    overwrite: bool = typer.Option(
        False, "--overwrite", help="覆盖已存在的输出文件"
    ),
    json_output: bool = typer.Option(False, "--json", help="输出 JSON"),
) -> None:
    """导出 GPKG/GeoParquet/GeoJSON；许可未知或被禁止时阻断。"""
    with _errors(json_output):
        result = export_boundary(
            [path],
            output,
            output_format=format.value,
            confirm_unknown_license=confirm_unknown_license,
            overwrite=overwrite,
        )
        if json_output:
            _echo_json({"status": "ok", **result.model_dump(mode="json")})
            return
        typer.echo(f"output_path: {result.output_path}")
        typer.echo(f"format: {result.format}")
        typer.echo(f"features: {result.feature_count}")
        typer.echo(f"crs: {result.crs or '-'}")
        for layer in result.layers:
            typer.echo(f"  - layer {layer.name}: {layer.feature_count} features")
        typer.echo(f"license_summary: {result.license_summary_path}")
        typer.echo(f"verified: {result.verified}")
        for warning in result.warnings:
            typer.echo(f"警告: {warning}")


# ---------------------------------------------------------------------------
# providers / sources
# ---------------------------------------------------------------------------


@app.command()
def providers(
    json_output: bool = typer.Option(False, "--json", help="输出 JSON"),
) -> None:
    """数据源注册表摘要表（id/name/levels/status/license）；完整 registry 见 sources。"""
    with _errors(json_output):
        registry = load_registry()
        rows: list[dict[str, Any]] = [
            {
                "id": entry.id,
                "name": entry.name,
                "levels": entry.levels,
                "status": entry.status,
                "license": entry.license,
            }
            for entry in registry.sources
        ]
        if json_output:
            _echo_json({"status": "ok", "providers": rows})
            return
        table = Table(title="GeoBoundary source providers")
        for column in ("id", "name", "levels", "status"):
            table.add_column(column)
        table.add_column("license", overflow="fold")
        for row in rows:
            table.add_row(
                str(row["id"]),
                str(row["name"]),
                ", ".join(row["levels"]),
                str(row["status"]),
                str(row["license"] or "未知"),
            )
        Console().print(table)


@app.command()
def sources() -> None:
    """完整 source registry JSON（等价 MCP geoboundary://sources 资源；providers 是其摘要表）。"""
    with _errors(False):
        registry = load_registry()
        typer.echo(
            json.dumps(
                registry.model_dump(mode="json"),
                ensure_ascii=False,
                indent=2,
                default=str,
            )
        )


# ---------------------------------------------------------------------------
# cache
# ---------------------------------------------------------------------------


@app.command()
def cache(
    clear: bool = typer.Option(False, "--clear", help="清空缓存目录内容（必须同时传 --yes）"),
    yes: bool = typer.Option(False, "--yes", help="确认执行删除"),
    json_output: bool = typer.Option(False, "--json", help="输出 JSON"),
) -> None:
    """显示缓存目录、大小与条目；--clear 只删除 GEOBOUNDARY_HOME/cache 内的内容。"""
    with _errors(json_output):
        root = default_home() / "cache"
        if clear:
            if not yes:
                raise GeoBoundaryError(
                    code="confirmation_required",
                    message="--clear 需要同时传入 --yes 才会删除缓存",
                    suggestions=[
                        "确认后运行：geoboundary cache --clear --yes",
                        "该操作只清空 GEOBOUNDARY_HOME/cache 内的内容",
                    ],
                )
            removed = _clear_cache(root)
            payload = {
                "status": "ok",
                "cache": {
                    "dir": str(root),
                    "cleared": True,
                    "removed_entries": removed,
                    "size_bytes": _directory_size(root),
                },
            }
            if json_output:
                _echo_json(payload)
            else:
                typer.echo(f"已清空缓存：{root}（移除 {removed} 项）")
            return
        entries = _cache_entries(root)
        payload = {
            "status": "ok",
            "cache": {
                "dir": str(root),
                "exists": root.is_dir(),
                "size_bytes": _directory_size(root),
                "entries": entries,
            },
        }
        if json_output:
            _echo_json(payload)
            return
        typer.echo(f"cache 目录: {root}")
        typer.echo(f"存在: {'是' if root.is_dir() else '否'}")
        typer.echo(f"大小: {_human_size(_directory_size(root))}")
        typer.echo(f"条目: {len(entries)}")
        for entry in entries:
            size_bytes = entry.get("size_bytes")
            size_label = _human_size(size_bytes) if isinstance(size_bytes, int) else "-"
            typer.echo(f"  - {entry.get('url') or '<unknown>'} ({size_label})")


def _clear_cache(root: Path) -> int:
    """只清空 GEOBOUNDARY_HOME/cache 的内容；符号链接只删链接、不跟随。"""
    if root.is_symlink():
        raise GeoBoundaryError(
            code="unsafe_cache_path",
            message=f"缓存目录是符号链接，拒绝跟随清空：{root}",
            suggestions=[f"删除链接后重建真实目录，或手动清理 {root.resolve()}"],
        )
    allowed = (default_home() / "cache").resolve()
    target = root.resolve()
    if target != allowed:
        raise GeoBoundaryError(
            code="unsafe_cache_path",
            message=f"拒绝清空 GEOBOUNDARY_HOME/cache 之外的目录：{target}",
            suggestions=[f"允许清空的目录：{allowed}"],
        )
    if not target.is_dir():
        return 0
    removed = 0
    for child in sorted(target.iterdir()):
        if child.is_symlink():
            child.unlink()
            removed += 1
            continue
        resolved = child.resolve()
        if not resolved.is_relative_to(target):
            continue
        if resolved.is_dir():
            shutil.rmtree(resolved)
        else:
            resolved.unlink()
        removed += 1
    return removed


def _directory_size(root: Path) -> int:
    if not root.is_dir():
        return 0
    total = 0
    for path in root.rglob("*"):
        try:
            if path.is_symlink() or not path.is_file():
                continue
            total += path.stat().st_size
        except OSError:
            continue
    return total


def _cache_entries(root: Path) -> list[dict[str, Any]]:
    if not root.is_dir():
        return []
    entries: list[dict[str, Any]] = []
    for meta_path in sorted(root.glob("*/meta.json")):
        try:
            meta = json.loads(meta_path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue
        if not isinstance(meta, dict):
            continue
        entries.append(
            {
                "url": meta.get("url"),
                "sha256": meta.get("sha256"),
                "size_bytes": meta.get("size_bytes"),
                "fetched_at": meta.get("fetched_at"),
            }
        )
    return entries


def _human_size(size: int) -> str:
    value = float(size)
    for unit in ("B", "KB", "MB", "GB", "TB"):
        if value < 1024 or unit == "TB":
            return f"{value:.1f} {unit}"
        value /= 1024
    return f"{size} B"


def main() -> None:
    app(prog_name="geoboundary")


if __name__ == "__main__":
    main()
