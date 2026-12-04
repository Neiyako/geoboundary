"""Dataset lockfile：固定来源、哈希、参数与工具版本，支持离线重放与篡改检测。"""

from __future__ import annotations

import hashlib
import json
from collections.abc import Sequence
from pathlib import Path
from typing import Any

from .errors import ReplayError
from .fingerprint import file_sha256
from .models import (
    CheckStatus,
    DatasetLock,
    DatasetManifest,
    LockedFile,
    LockedSource,
    ReplayCheck,
    ReplayReport,
    Verdict,
    utc_now,
)

LOCKFILE_NAME = "lockfile.json"


def write_lockfile(
    dataset_path: str | Path,
    manifest: DatasetManifest | None = None,
) -> Path:
    """为 dataset 目录写入 lockfile.json；manifest 缺省时从磁盘读取。"""
    directory = _dataset_dir(dataset_path)
    manifest_path = directory / "manifest.json"
    disk_manifest = _load_manifest(manifest_path)
    if manifest is not None and disk_manifest != manifest:
        raise ReplayError(
            "传入的 manifest 与磁盘 manifest.json 不一致，拒绝生成自相矛盾的 lockfile",
            code="manifest_mismatch",
            suggestions=["先把 manifest 写入磁盘，再以磁盘内容生成 lockfile"],
        )
    manifest = disk_manifest
    files = _collect_files(directory, manifest)
    lock = DatasetLock(
        dataset_id=manifest.dataset_id,
        created_at=utc_now(),
        manifest_sha256=file_sha256(manifest_path),
        dataset_fingerprint=_dataset_fingerprint(manifest, files),
        files=files,
        sources=_locked_sources(manifest),
        tool_versions=dict(manifest.tool_versions),
        parameters=(
            dict(manifest.provenance.parameters)
            if manifest.provenance is not None
            else {}
        ),
    )
    path = directory / LOCKFILE_NAME
    path.write_text(lock.model_dump_json(indent=2), encoding="utf-8")
    return path


def load_lockfile(dataset_path: str | Path) -> DatasetLock:
    directory = _dataset_dir(dataset_path)
    path = directory / LOCKFILE_NAME
    if not path.is_file():
        raise ReplayError(
            f"找不到 lockfile：{path}；无法离线重放",
            code="lockfile_missing",
            suggestions=["重新 fetch 生成 lockfile", "不要把无 lockfile 的数据称为可复现"],
        )
    try:
        return DatasetLock.model_validate_json(path.read_text(encoding="utf-8"))
    except Exception as exc:
        raise ReplayError(
            f"lockfile 无法解析：{path}：{exc}",
            code="lockfile_invalid",
        ) from exc


def replay_dataset(dataset_path: str | Path) -> ReplayReport:
    """离线重放：用 lockfile 校验 manifest、数据文件、来源与内容指纹。"""
    directory = _dataset_dir(dataset_path)
    lock_path = directory / LOCKFILE_NAME
    manifest_path = directory / "manifest.json"
    checks: list[ReplayCheck] = []
    differences: list[str] = []
    warnings: list[str] = []

    if not lock_path.is_file():
        checks.append(
            ReplayCheck(
                check_id="lockfile.present",
                status=CheckStatus.NOT_RUN,
                message=f"缺少 {LOCKFILE_NAME}；无固定输入哈希，不能离线重放",
                expected=LOCKFILE_NAME,
                actual=None,
            )
        )
        return _report(
            directory=directory,
            lock_path=None,
            manifest_path=manifest_path if manifest_path.is_file() else None,
            status=Verdict.INSUFFICIENT_EVIDENCE,
            checks=checks,
            differences=differences,
            warnings=warnings,
        )

    try:
        lock = DatasetLock.model_validate_json(lock_path.read_text(encoding="utf-8"))
    except Exception as exc:
        checks.append(
            ReplayCheck(
                check_id="lockfile.parse",
                status=CheckStatus.FAIL,
                message=f"lockfile 无法解析：{exc}",
                evidence=str(lock_path),
            )
        )
        return _report(
            directory=directory,
            lock_path=lock_path,
            manifest_path=None,
            status=Verdict.FAILED,
            checks=checks,
            differences=differences,
            warnings=warnings,
        )

    resolved_manifest_path = _safe_child(directory, lock.manifest_path)
    if resolved_manifest_path is None:
        checks.append(
            ReplayCheck(
                check_id="lockfile.manifest_path",
                status=CheckStatus.FAIL,
                message=f"lockfile 的 manifest_path 逃逸数据集目录：{lock.manifest_path!r}",
                expected="数据集目录内的相对路径",
                actual=lock.manifest_path,
            )
        )
        differences.append(f"manifest_path 逃逸数据集目录：{lock.manifest_path}")
        return _report(
            directory=directory,
            lock_path=lock_path,
            manifest_path=None,
            status=Verdict.FAILED,
            checks=checks,
            differences=differences,
            warnings=warnings,
        )
    manifest_path = resolved_manifest_path

    if not manifest_path.is_file():
        checks.append(
            ReplayCheck(
                check_id="manifest.present",
                status=CheckStatus.FAIL,
                message="lockfile 存在但 manifest.json 缺失",
                expected="manifest.json",
                actual=None,
            )
        )
        return _report(
            directory=directory,
            lock_path=lock_path,
            manifest_path=None,
            status=Verdict.FAILED,
            checks=checks,
            differences=differences,
            warnings=warnings,
        )

    try:
        manifest = _load_manifest(manifest_path)
    except ReplayError as exc:
        checks.append(
            ReplayCheck(
                check_id="manifest.parse",
                status=CheckStatus.FAIL,
                message=exc.message,
                evidence=str(manifest_path),
            )
        )
        return _report(
            directory=directory,
            lock_path=lock_path,
            manifest_path=manifest_path,
            status=Verdict.FAILED,
            checks=checks,
            differences=differences,
            warnings=warnings,
        )

    manifest_actual = file_sha256(manifest_path)
    _check_manifest_sha(lock, manifest_actual, checks, differences)

    actual_files: list[LockedFile] = []
    for locked in lock.files:
        path = _safe_child(directory, locked.path)
        if path is None:
            checks.append(
                ReplayCheck(
                    check_id=f"file.path:{locked.path}",
                    status=CheckStatus.FAIL,
                    message="lockfile 中的文件路径逃逸数据集目录，拒绝读取",
                    expected="数据集目录内的相对路径",
                    actual=locked.path,
                )
            )
            differences.append(f"{locked.path}: 路径逃逸数据集目录，拒绝读取")
            continue
        if not path.is_file():
            checks.append(
                ReplayCheck(
                    check_id=f"file.present:{locked.path}",
                    status=CheckStatus.FAIL,
                    message=f"lockfile 记录的文件不存在：{locked.path}",
                    expected=locked.sha256,
                    actual=None,
                )
            )
            differences.append(f"{locked.path}: 文件缺失（lockfile 期望 {locked.sha256}）")
            continue
        try:
            actual_sha = file_sha256(path)
            actual_size = path.stat().st_size
        except OSError as exc:
            checks.append(
                ReplayCheck(
                    check_id=f"file.readable:{locked.path}",
                    status=CheckStatus.FAIL,
                    message=f"{locked.path} 无法读取：{exc}",
                    expected=locked.sha256,
                    actual=None,
                    evidence=str(path),
                )
            )
            differences.append(f"{locked.path}: 文件无法读取（{exc}）")
            continue
        actual_files.append(
            LockedFile(path=locked.path, sha256=actual_sha, size_bytes=actual_size)
        )
        if actual_sha != locked.sha256:
            checks.append(
                ReplayCheck(
                    check_id=f"file.sha256:{locked.path}",
                    status=CheckStatus.FAIL,
                    message=f"{locked.path} 的 SHA-256 与 lockfile 不一致",
                    expected=locked.sha256,
                    actual=actual_sha,
                    evidence=str(path),
                )
            )
            differences.append(
                f"{locked.path}: 期望 sha256 {locked.sha256}，实际 {actual_sha}"
            )
        if actual_size != locked.size_bytes:
            checks.append(
                ReplayCheck(
                    check_id=f"file.size:{locked.path}",
                    status=CheckStatus.FAIL,
                    message=f"{locked.path} 的大小与 lockfile 不一致",
                    expected=str(locked.size_bytes),
                    actual=str(actual_size),
                    evidence=str(path),
                )
            )
            differences.append(
                f"{locked.path}: 期望 {locked.size_bytes} 字节，实际 {actual_size} 字节"
            )

    _check_lock_coverage(lock, manifest, manifest_path.name, checks, differences)
    _check_manifest_files(manifest, directory, checks, differences)
    actual_fingerprint = _check_fingerprint(
        lock, manifest, actual_files, checks, differences
    )
    _check_sources(lock, manifest, checks, differences)
    if not checks:
        checks.append(
            ReplayCheck(
                check_id="replay.verified",
                status=CheckStatus.PASS,
                message="manifest、数据文件、来源与内容指纹均与 lockfile 一致",
                evidence=str(lock_path),
            )
        )

    status = _derive_replay_status(checks)
    return _report(
        directory=directory,
        lock_path=lock_path,
        manifest_path=manifest_path,
        status=status,
        checks=checks,
        differences=differences,
        warnings=warnings,
        lock=lock,
        manifest=manifest,
        dataset_fingerprint=actual_fingerprint,
    )


def _dataset_dir(path: str | Path) -> Path:
    resolved = Path(path).expanduser()
    if resolved.is_dir():
        return resolved
    if resolved.is_file():
        return resolved.parent
    raise ReplayError(
        f"dataset 路径不存在：{resolved}",
        code="dataset_missing",
    )


def _safe_child(directory: Path, name: str) -> Path | None:
    """把 lockfile/manifest 中的相对路径解析到数据集目录内；非法路径返回 None。"""
    pure = Path(name)
    if not name or pure.is_absolute() or any(part == ".." for part in pure.parts):
        return None
    try:
        root = directory.resolve()
        target = (directory / pure).resolve()
    except OSError:
        return None
    return target if target.is_relative_to(root) else None


def _load_manifest(path: Path) -> DatasetManifest:
    if not path.is_file():
        raise ReplayError(
            f"找不到 manifest：{path}",
            code="manifest_missing",
            suggestions=["只对 fetch_boundary 生成的 dataset 目录做重放"],
        )
    try:
        return DatasetManifest.model_validate_json(path.read_text(encoding="utf-8"))
    except Exception as exc:
        raise ReplayError(
            f"manifest 无法解析：{path}：{exc}",
            code="manifest_invalid",
        ) from exc


def _collect_files(directory: Path, manifest: DatasetManifest) -> list[LockedFile]:
    names = {"manifest.json"}
    names.update(layer.path for layer in manifest.layers)
    names.update(manifest.checksums)
    files: list[LockedFile] = []
    for name in sorted(names):
        path = _safe_child(directory, name)
        if path is None:
            raise ReplayError(
                f"manifest 引用的路径逃逸数据集目录，拒绝生成 lockfile：{name}",
                code="unsafe_dataset_path",
            )
        if not path.is_file():
            raise ReplayError(
                f"manifest 引用的文件不存在，无法生成 lockfile：{path}",
                code="lockfile_incomplete",
            )
        files.append(
            LockedFile(
                path=name,
                sha256=file_sha256(path),
                size_bytes=path.stat().st_size,
            )
        )
    return files


def _locked_sources(manifest: DatasetManifest) -> list[LockedSource]:
    provenance = manifest.provenance
    sources: list[LockedSource] = []
    for record in manifest.sources:
        sources.append(
            LockedSource(
                source_id=record.source_id,
                release=provenance.release if provenance is not None else None,
                snapshot_id=provenance.snapshot_id if provenance is not None else None,
                source_url=record.source_url,
                download_url=record.download_url,
                sha256=record.sha256,
                license_name=record.license.name,
                license_url=record.license.url,
                parameters=(
                    dict(provenance.parameters)
                    if provenance is not None
                    else {}
                ),
            )
        )
    return sources


def _dataset_fingerprint(
    manifest: DatasetManifest,
    files: Sequence[LockedFile],
) -> str:
    provenance = manifest.provenance
    payload: dict[str, Any] = {
        "dataset_id": manifest.dataset_id,
        "layers": [layer.model_dump(mode="json") for layer in manifest.layers],
        "checksums": dict(sorted(manifest.checksums.items())),
        "sources": [
            {
                "source_id": record.source_id,
                "sha256": record.sha256,
                "download_url": record.download_url,
                "source_url": record.source_url,
                "license": record.license.name,
            }
            for record in manifest.sources
        ],
        "provenance": (
            {
                "release": provenance.release,
                "snapshot_id": provenance.snapshot_id,
                "download_url": provenance.download_url,
                "sha256": provenance.sha256,
                "parameters": provenance.parameters,
            }
            if provenance is not None
            else None
        ),
        "tool_versions": dict(sorted(manifest.tool_versions.items())),
        "files": [{"path": item.path, "sha256": item.sha256} for item in files],
    }
    encoded = json.dumps(payload, ensure_ascii=False, sort_keys=True).encode("utf-8")
    return hashlib.sha256(encoded).hexdigest()


def _check_manifest_sha(
    lock: DatasetLock,
    actual: str,
    checks: list[ReplayCheck],
    differences: list[str],
) -> None:
    if actual == lock.manifest_sha256:
        checks.append(
            ReplayCheck(
                check_id="manifest.sha256",
                status=CheckStatus.PASS,
                message="manifest.json 的 SHA-256 与 lockfile 一致",
                expected=lock.manifest_sha256,
                actual=actual,
            )
        )
        return
    checks.append(
        ReplayCheck(
            check_id="manifest.sha256",
            status=CheckStatus.FAIL,
            message="manifest.json 已被修改，与 lockfile 不一致",
            expected=lock.manifest_sha256,
            actual=actual,
        )
    )
    differences.append(
        f"manifest.json: 期望 sha256 {lock.manifest_sha256}，实际 {actual}"
    )


def _check_lock_coverage(
    lock: DatasetLock,
    manifest: DatasetManifest,
    manifest_name: str,
    checks: list[ReplayCheck],
    differences: list[str],
) -> None:
    """lockfile 必须覆盖 manifest 引用的全部文件，防止空 files 制造虚假通过。"""
    expected = {manifest_name}
    expected.update(manifest.checksums)
    expected.update(layer.path for layer in manifest.layers)
    locked = {item.path for item in lock.files}
    missing = sorted(expected - locked)
    if missing:
        checks.append(
            ReplayCheck(
                check_id="lockfile.coverage",
                status=CheckStatus.FAIL,
                message="lockfile 未覆盖 manifest 引用的文件",
                expected=f"{len(expected)} 个文件",
                actual=f"{len(locked)} 个",
                evidence="; ".join(missing[:8]),
            )
        )
        differences.append(
            "lockfile 未覆盖：" + ", ".join(missing[:8])
        )
        return
    checks.append(
        ReplayCheck(
            check_id="lockfile.coverage",
            status=CheckStatus.PASS,
            message=f"lockfile 覆盖 manifest 引用的 {len(expected)} 个文件",
        )
    )


def _check_manifest_files(
    manifest: DatasetManifest,
    directory: Path,
    checks: list[ReplayCheck],
    differences: list[str],
) -> None:
    for name, expected in manifest.checksums.items():
        path = _safe_child(directory, name)
        if path is None:
            checks.append(
                ReplayCheck(
                    check_id=f"manifest.file:{name}",
                    status=CheckStatus.FAIL,
                    message=f"manifest 路径逃逸数据集目录，拒绝读取：{name}",
                    expected=expected,
                    actual=None,
                )
            )
            differences.append(f"{name}: manifest 路径逃逸数据集目录")
            continue
        if not path.is_file():
            checks.append(
                ReplayCheck(
                    check_id=f"manifest.file:{name}",
                    status=CheckStatus.FAIL,
                    message=f"manifest 记录的文件不存在：{name}",
                    expected=expected,
                    actual=None,
                )
            )
            differences.append(f"{name}: manifest 记录存在，但文件缺失")
            continue
        try:
            actual = file_sha256(path)
        except OSError as exc:
            checks.append(
                ReplayCheck(
                    check_id=f"manifest.file:{name}",
                    status=CheckStatus.FAIL,
                    message=f"{name} 无法读取：{exc}",
                    expected=expected,
                    actual=None,
                )
            )
            differences.append(f"{name}: 文件无法读取（{exc}）")
            continue
        if actual != expected:
            checks.append(
                ReplayCheck(
                    check_id=f"manifest.file:{name}",
                    status=CheckStatus.FAIL,
                    message=f"{name} 与 manifest checksums 不一致",
                    expected=expected,
                    actual=actual,
                )
            )
            differences.append(
                f"{name}: manifest 期望 {expected}，实际 {actual}"
            )


def _check_fingerprint(
    lock: DatasetLock,
    manifest: DatasetManifest,
    actual_files: Sequence[LockedFile],
    checks: list[ReplayCheck],
    differences: list[str],
) -> str | None:
    if len(actual_files) != len(lock.files):
        checks.append(
            ReplayCheck(
                check_id="dataset.fingerprint",
                status=CheckStatus.NOT_RUN,
                message="有文件缺失，无法重算完整数据集指纹",
                expected=lock.dataset_fingerprint,
                actual=None,
            )
        )
        return None
    actual = _dataset_fingerprint(manifest, actual_files)
    if actual == lock.dataset_fingerprint:
        checks.append(
            ReplayCheck(
                check_id="dataset.fingerprint",
                status=CheckStatus.PASS,
                message="数据集内容指纹与 lockfile 一致",
                expected=lock.dataset_fingerprint,
                actual=actual,
            )
        )
        return actual
    checks.append(
        ReplayCheck(
            check_id="dataset.fingerprint",
            status=CheckStatus.FAIL,
            message="数据集内容指纹与 lockfile 不一致",
            expected=lock.dataset_fingerprint,
            actual=actual,
        )
    )
    differences.append(
        "dataset fingerprint: "
        f"期望 {lock.dataset_fingerprint}，实际 {actual}"
    )
    return actual


def _check_sources(
    lock: DatasetLock,
    manifest: DatasetManifest,
    checks: list[ReplayCheck],
    differences: list[str],
) -> None:
    if len(lock.sources) != len(manifest.sources):
        checks.append(
            ReplayCheck(
                check_id="sources.identity",
                status=CheckStatus.FAIL,
                message="lockfile 与 manifest 的来源数量不一致",
                expected=str(len(lock.sources)),
                actual=str(len(manifest.sources)),
            )
        )
        differences.append(
            f"sources: lockfile 记录 {len(lock.sources)} 个，"
            f"manifest 记录 {len(manifest.sources)} 个"
        )
        return
    mismatches: list[str] = []
    if lock.dataset_id != manifest.dataset_id:
        mismatches.append(
            f"dataset_id: 期望 {lock.dataset_id!r}，实际 {manifest.dataset_id!r}"
        )
    if dict(lock.tool_versions) != dict(manifest.tool_versions):
        mismatches.append("tool_versions: lockfile 与 manifest 不一致")
    provenance = manifest.provenance
    expected_parameters = dict(provenance.parameters) if provenance is not None else {}
    if dict(lock.parameters) != expected_parameters:
        mismatches.append("parameters: lockfile 与 manifest.provenance 不一致")
    for locked, record in zip(lock.sources, manifest.sources, strict=True):
        fields = {
            "source_id": (locked.source_id, record.source_id),
            "sha256": (locked.sha256, record.sha256),
            "download_url": (locked.download_url, record.download_url),
            "source_url": (locked.source_url, record.source_url),
            "license_name": (locked.license_name, record.license.name),
            "license_url": (locked.license_url, record.license.url),
            "release": (
                locked.release,
                provenance.release if provenance is not None else None,
            ),
            "snapshot_id": (
                locked.snapshot_id,
                provenance.snapshot_id if provenance is not None else None,
            ),
            "parameters": (
                dict(locked.parameters),
                dict(provenance.parameters) if provenance is not None else {},
            ),
        }
        for field, (expected, actual) in fields.items():
            if expected != actual:
                mismatches.append(
                    f"{record.source_id}.{field}: 期望 {expected!r}，实际 {actual!r}"
                )
    if mismatches:
        checks.append(
            ReplayCheck(
                check_id="sources.identity",
                status=CheckStatus.FAIL,
                message="lockfile 与 manifest 的来源字段不一致",
                evidence="; ".join(mismatches),
            )
        )
        differences.extend(mismatches)
        return
    checks.append(
        ReplayCheck(
            check_id="sources.identity",
            status=CheckStatus.PASS,
            message="来源 id、哈希、URL、版本、许可与参数均与 lockfile 一致",
        )
    )


def _derive_replay_status(checks: Sequence[ReplayCheck]) -> Verdict:
    statuses = {check.status for check in checks}
    if CheckStatus.FAIL in statuses:
        return Verdict.FAILED
    if CheckStatus.NOT_RUN in statuses or CheckStatus.SKIPPED in statuses:
        return Verdict.INSUFFICIENT_EVIDENCE
    if CheckStatus.WARN in statuses:
        return Verdict.PASSED_WITH_WARNINGS
    return Verdict.PASSED


def _report(
    *,
    directory: Path,
    lock_path: Path | None,
    manifest_path: Path | None,
    status: Verdict,
    checks: list[ReplayCheck],
    differences: list[str],
    warnings: list[str],
    lock: DatasetLock | None = None,
    manifest: DatasetManifest | None = None,
    dataset_fingerprint: str | None = None,
) -> ReplayReport:
    manifest_sha: str | None = None
    if manifest_path is not None:
        try:
            manifest_sha = file_sha256(manifest_path)
        except OSError:
            manifest_sha = None
    return ReplayReport(
        generated_at=utc_now(),
        dataset_path=str(directory),
        lockfile_path=str(lock_path) if lock_path is not None else None,
        manifest_path=str(manifest_path) if manifest_path is not None else None,
        status=status,
        manifest_sha256=manifest_sha,
        expected_manifest_sha256=lock.manifest_sha256 if lock is not None else None,
        dataset_fingerprint=dataset_fingerprint,
        expected_dataset_fingerprint=(
            lock.dataset_fingerprint if lock is not None else None
        ),
        checks=checks,
        differences=differences,
        warnings=warnings,
    )


__all__ = [
    "LOCKFILE_NAME",
    "load_lockfile",
    "replay_dataset",
    "write_lockfile",
]
