from __future__ import annotations

import hashlib
import json
import os
from pathlib import Path

import pytest

from geoboundary.errors import ReplayError
from geoboundary.lockfile import (
    LOCKFILE_NAME,
    _dataset_fingerprint,
    load_lockfile,
    replay_dataset,
    write_lockfile,
)
from geoboundary.models import DatasetLock, DatasetManifest, LockedFile, Verdict
from geoboundary.sources.geoboundaries import METADATA_URL


def _fetch(
    source_factory,
    handler_factory,
    sen_metadata,
    sen_boundary_bytes,
    sen_record,
):
    metadata = dict(sen_metadata)
    download_url = "https://example.test/geoBoundaries-SEN-ADM1_simplified.geojson"
    metadata["simplifiedGeometryGeoJSON"] = download_url
    handler = handler_factory(
        metadata,
        sen_boundary_bytes,
        metadata_url=METADATA_URL.format(iso3="SEN", adm="ADM1"),
        download_url=download_url,
        sha_header=sen_record["boundary_sha256"],
    )
    return source_factory(handler).fetch("SEN", "ADM1")


def test_fetch_writes_lockfile_with_sources_and_hashes(
    source_factory,
    handler_factory,
    sen_metadata,
    sen_boundary_bytes,
    sen_record,
):
    result = _fetch(
        source_factory,
        handler_factory,
        sen_metadata,
        sen_boundary_bytes,
        sen_record,
    )
    dataset_dir = Path(result.dataset_path).parent
    lock_path = dataset_dir / LOCKFILE_NAME

    assert lock_path.is_file()
    lock = load_lockfile(dataset_dir)
    assert isinstance(lock, DatasetLock)
    assert lock.manifest_sha256
    assert lock.dataset_fingerprint
    assert {item.path for item in lock.files} >= {
        "manifest.json",
        "boundary.geojson",
        "metadata.json",
    }
    assert lock.sources[0].source_id == "geoboundaries"
    assert lock.sources[0].license_name
    assert lock.sources[0].sha256 == result.provenance.sha256


def test_replay_verifies_intact_dataset(
    source_factory,
    handler_factory,
    sen_metadata,
    sen_boundary_bytes,
    sen_record,
):
    result = _fetch(
        source_factory,
        handler_factory,
        sen_metadata,
        sen_boundary_bytes,
        sen_record,
    )

    report = replay_dataset(result.dataset_path)

    assert report.status is Verdict.PASSED
    assert report.manifest_sha256 == report.expected_manifest_sha256
    assert report.dataset_fingerprint == report.expected_dataset_fingerprint
    assert report.differences == []


def test_replay_detects_tampered_data_file(
    source_factory,
    handler_factory,
    sen_metadata,
    sen_boundary_bytes,
    sen_record,
):
    result = _fetch(
        source_factory,
        handler_factory,
        sen_metadata,
        sen_boundary_bytes,
        sen_record,
    )
    boundary_path = Path(result.dataset_path)
    boundary_path.write_bytes(boundary_path.read_bytes() + b" ")

    report = replay_dataset(result.dataset_path)

    assert report.status is Verdict.FAILED
    assert any("boundary.geojson" in item for item in report.differences)
    assert any("sha256" in item for item in report.differences)


def test_replay_detects_tampered_manifest(
    source_factory,
    handler_factory,
    sen_metadata,
    sen_boundary_bytes,
    sen_record,
):
    result = _fetch(
        source_factory,
        handler_factory,
        sen_metadata,
        sen_boundary_bytes,
        sen_record,
    )
    manifest_path = Path(result.manifest_path)
    manifest_path.write_text(
        manifest_path.read_text(encoding="utf-8") + " ",
        encoding="utf-8",
    )

    report = replay_dataset(result.dataset_path)

    assert report.status is Verdict.FAILED
    assert any("manifest.json" in item for item in report.differences)
    assert report.manifest_sha256 != report.expected_manifest_sha256


def test_replay_without_lockfile_is_insufficient(
    source_factory,
    handler_factory,
    sen_metadata,
    sen_boundary_bytes,
    sen_record,
):
    result = _fetch(
        source_factory,
        handler_factory,
        sen_metadata,
        sen_boundary_bytes,
        sen_record,
    )
    lock_path = Path(result.dataset_path).parent / LOCKFILE_NAME
    lock_path.unlink()

    report = replay_dataset(result.dataset_path)

    assert report.status is Verdict.INSUFFICIENT_EVIDENCE
    assert report.checks[0].check_id == "lockfile.present"
    assert report.checks[0].status.value == "not_run"


def _write_lock(dataset_dir: Path, lock: DatasetLock) -> None:
    (dataset_dir / LOCKFILE_NAME).write_text(
        lock.model_dump_json(indent=2), encoding="utf-8"
    )


def test_replay_rejects_lockfile_path_escape(
    source_factory,
    handler_factory,
    sen_metadata,
    sen_boundary_bytes,
    sen_record,
):
    result = _fetch(
        source_factory,
        handler_factory,
        sen_metadata,
        sen_boundary_bytes,
        sen_record,
    )
    dataset_dir = Path(result.dataset_path).parent
    secret = dataset_dir.parent / "secret.txt"
    secret.write_text("do-not-read", encoding="utf-8")
    lock = load_lockfile(dataset_dir)
    lock.files.append(
        LockedFile(path="../secret.txt", sha256="0" * 64, size_bytes=11)
    )
    _write_lock(dataset_dir, lock)

    report = replay_dataset(result.dataset_path)

    assert report.status is Verdict.FAILED
    assert any(check.check_id == "file.path:../secret.txt" for check in report.checks)
    dumped = json.dumps(report.model_dump(mode="json"), ensure_ascii=False)
    assert "do-not-read" not in dumped
    assert hashlib.sha256(b"do-not-read").hexdigest() not in dumped


def test_replay_empty_files_fails_coverage(
    source_factory,
    handler_factory,
    sen_metadata,
    sen_boundary_bytes,
    sen_record,
):
    result = _fetch(
        source_factory,
        handler_factory,
        sen_metadata,
        sen_boundary_bytes,
        sen_record,
    )
    dataset_dir = Path(result.dataset_path).parent
    lock = load_lockfile(dataset_dir)
    lock = lock.model_copy(update={"files": []})
    _write_lock(dataset_dir, lock)

    report = replay_dataset(result.dataset_path)

    assert report.status is Verdict.FAILED
    coverage = [c for c in report.checks if c.check_id == "lockfile.coverage"]
    assert coverage and coverage[0].status.value == "fail"


def test_replay_detects_forged_source_metadata(
    source_factory,
    handler_factory,
    sen_metadata,
    sen_boundary_bytes,
    sen_record,
):
    result = _fetch(
        source_factory,
        handler_factory,
        sen_metadata,
        sen_boundary_bytes,
        sen_record,
    )
    dataset_dir = Path(result.dataset_path).parent
    lock = load_lockfile(dataset_dir)
    forged_sources = [
        lock.sources[0].model_copy(
            update={
                "source_url": "https://evil.example/meta.json",
                "release": "forged-release",
            }
        ),
        *lock.sources[1:],
    ]
    lock = lock.model_copy(update={"sources": forged_sources})
    _write_lock(dataset_dir, lock)

    report = replay_dataset(result.dataset_path)

    assert report.status is Verdict.FAILED
    assert any("source_url" in item for item in report.differences)
    assert any("release" in item for item in report.differences)


@pytest.mark.skipif(
    os.name == "nt" or getattr(os, "geteuid", lambda: -1)() == 0,
    reason="Windows 不支持 chmod 000 读保护；root 可读 chmod 000 文件",
)
def test_replay_unreadable_file_reports_failure(
    source_factory,
    handler_factory,
    sen_metadata,
    sen_boundary_bytes,
    sen_record,
):
    result = _fetch(
        source_factory,
        handler_factory,
        sen_metadata,
        sen_boundary_bytes,
        sen_record,
    )
    metadata_path = Path(result.dataset_path).parent / "metadata.json"
    metadata_path.chmod(0o000)
    try:
        report = replay_dataset(result.dataset_path)
    finally:
        metadata_path.chmod(0o644)

    assert report.status is Verdict.FAILED
    assert any("无法读取" in item for item in report.differences)


def test_write_lockfile_rejects_mismatched_manifest(
    source_factory,
    handler_factory,
    sen_metadata,
    sen_boundary_bytes,
    sen_record,
):
    result = _fetch(
        source_factory,
        handler_factory,
        sen_metadata,
        sen_boundary_bytes,
        sen_record,
    )
    dataset_dir = Path(result.dataset_path).parent
    manifest = DatasetManifest.model_validate_json(
        Path(result.manifest_path).read_text(encoding="utf-8")
    )
    forged = manifest.model_copy(update={"dataset_id": "forged"})

    with pytest.raises(ReplayError):
        write_lockfile(dataset_dir, forged)


def test_replay_honors_custom_manifest_path(
    source_factory,
    handler_factory,
    sen_metadata,
    sen_boundary_bytes,
    sen_record,
):
    result = _fetch(
        source_factory,
        handler_factory,
        sen_metadata,
        sen_boundary_bytes,
        sen_record,
    )
    dataset_dir = Path(result.dataset_path).parent
    manifest = DatasetManifest.model_validate_json(
        Path(result.manifest_path).read_text(encoding="utf-8")
    )
    (dataset_dir / "manifest.json").rename(dataset_dir / "manifest_v2.json")
    lock = load_lockfile(dataset_dir)
    files = [
        item.model_copy(update={"path": "manifest_v2.json"})
        if item.path == "manifest.json"
        else item
        for item in lock.files
    ]
    lock = lock.model_copy(
        update={
            "manifest_path": "manifest_v2.json",
            "files": files,
            "dataset_fingerprint": _dataset_fingerprint(manifest, files),
        }
    )
    _write_lock(dataset_dir, lock)

    report = replay_dataset(result.dataset_path)

    assert report.status is Verdict.PASSED, report.differences
    assert report.manifest_path and report.manifest_path.endswith("manifest_v2.json")
