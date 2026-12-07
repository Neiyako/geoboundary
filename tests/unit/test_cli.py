"""CLI 合同测试：JSON 输出、退出码 0/1/2/3、缓存清理门禁与 providers 输出。

全部测试使用 GEOBOUNDARY_HOME=tmp_path 并 monkeypatch adapter/assess/export，
不访问网络、不写入用户真实 home。
"""

from __future__ import annotations

import json
import threading
from pathlib import Path

import pytest
from typer.testing import CliRunner

from geoboundary import __version__, cli
from geoboundary.errors import LicenseBlockedError, ValidationInputError
from geoboundary.fingerprint import file_sha256
from geoboundary.jobs import JobStatus, JobStore, default_jobs_path
from geoboundary.lockfile import write_lockfile
from geoboundary.models import (
    BoundaryRecord,
    CheckStatus,
    DatasetLayer,
    DatasetManifest,
    ExportLayer,
    ExportResult,
    FetchProvenance,
    FetchResult,
    LicenseEvidence,
    LicenseObligations,
    LicenseSummary,
    QualityCheck,
    QualityReport,
    RegionCandidate,
    ResolveResult,
    ResolveStatus,
    Verdict,
    utc_now,
)

runner = CliRunner()


@pytest.fixture
def cli_home(tmp_path, monkeypatch):
    home = tmp_path / "home"
    home.mkdir()
    monkeypatch.setenv("GEOBOUNDARY_HOME", str(home))
    return home


def _candidate(
    name: str = "Senegal",
    *,
    source: str = "geoboundaries",
    level: str = "country",
    candidate_id: str = "SEN",
    path: str = "geoboundaries/SEN",
    fetchable: bool = True,
) -> RegionCandidate:
    return RegionCandidate(
        name=name,
        source=source,
        level=level,
        id=candidate_id,
        path=path,
        fetchable=fetchable,
    )


def _resolve_result(status: ResolveStatus, candidates: list[RegionCandidate]) -> ResolveResult:
    return ResolveResult(
        status=status,
        query="query",
        candidates=candidates,
        sources_queried=["pycountry"],
        message=None if status is ResolveStatus.RESOLVED else "需要用户确认候选",
    )


def _quality_report() -> QualityReport:
    return QualityReport(
        dataset_path="/data/boundary.geojson",
        backend="builtin",
        generated_at=utc_now(),
        checks=[
            QualityCheck(
                check_id="geometry.valid",
                category="geometry",
                status=CheckStatus.PASS,
                message="几何有效",
            )
        ],
        verdict=Verdict.PASSED,
        summary={"pass": 1},
        dataset_fingerprint="f" * 64,
    )


def _fetch_result() -> FetchResult:
    return FetchResult(
        dataset_path="/tmp/geoboundary/datasets/geoboundaries-SEN-ADM1-abc/boundary.geojson",
        manifest_path="/tmp/geoboundary/datasets/geoboundaries-SEN-ADM1-abc/manifest.json",
        dataset_id="geoboundaries-SEN-ADM1-abc",
        boundary=BoundaryRecord(
            source_id="geoboundaries",
            iso3="SEN",
            adm_level="ADM1",
            name="Senegal",
            license=LicenseEvidence(name="CC BY 4.0"),
            download_url="https://example.test/SEN.geojson",
            feature_count=14,
        ),
        provenance=FetchProvenance(
            retrieved_at=utc_now(),
            source_url="https://example.test/SEN",
            download_url="https://example.test/SEN.geojson",
            sha256="a" * 64,
            tool_version="0.5.0",
            parameters={"iso3": "SEN", "adm": "ADM1"},
        ),
        warnings=["示例警告"],
    )


class _FakeGeoBoundaries:
    """假 geoBoundaries adapter：记录调用并返回固定 FetchResult。"""

    closed = False

    def fetch(self, iso3: str, adm: str, *, variant: str = "simplified", output_dir=None):
        assert iso3 == "SEN"
        assert adm == "ADM1"
        return _fetch_result()

    def close(self) -> None:
        _FakeGeoBoundaries.closed = True


class _StaticResolve:
    def __init__(self, result: ResolveResult) -> None:
        self.result = result

    def __call__(self, *args, **kwargs) -> ResolveResult:
        return self.result


def _export_result(tmp_path: Path) -> ExportResult:
    summary = LicenseSummary(
        licenses=[LicenseEvidence(name="Public Domain")],
        obligations=LicenseObligations(),
        unknown=[],
        blocked=False,
    )
    return ExportResult(
        output_path=str(tmp_path / "out.gpkg"),
        format="gpkg",
        layers=[
            ExportLayer(name="demo", source_dataset="demo-1", feature_count=1, crs="EPSG:4326")
        ],
        feature_count=1,
        crs="EPSG:4326",
        license_summary=summary,
        license_summary_path=str(tmp_path / "out.gpkg.license.json"),
        verified=True,
    )


# ---------------------------------------------------------------------------
# 全局：version 与用法错误
# ---------------------------------------------------------------------------


def test_version_exit_0(cli_home):
    result = runner.invoke(cli.app, ["--version"])
    assert result.exit_code == 0
    assert f"geoboundary {__version__}" in result.stdout


def test_missing_argument_is_usage_error(cli_home):
    result = runner.invoke(cli.app, ["fetch"])
    assert result.exit_code == 2


def test_export_invalid_format_is_usage_error(cli_home):
    result = runner.invoke(cli.app, ["export", "data", "out.kml", "--format", "kml"])
    assert result.exit_code == 2


# ---------------------------------------------------------------------------
# providers / sources
# ---------------------------------------------------------------------------


def test_providers_table_output(cli_home):
    result = runner.invoke(cli.app, ["providers"])
    assert result.exit_code == 0, result.stderr
    for expected in ("geoboundaries", "naturalearth", "wkls", "osm", "cgaz", "active"):
        assert expected in result.stdout


def test_providers_json(cli_home):
    result = runner.invoke(cli.app, ["providers", "--json"])
    assert result.exit_code == 0
    payload = json.loads(result.stdout)
    assert payload["status"] == "ok"
    ids = [row["id"] for row in payload["providers"]]
    assert ids == ["geoboundaries", "naturalearth", "wkls", "osm", "cgaz", "tianditu"]
    assert all(row["status"] == "active" for row in payload["providers"])
    assert all(row["license"] for row in payload["providers"])


def test_sources_full_registry_json(cli_home):
    result = runner.invoke(cli.app, ["sources"])
    assert result.exit_code == 0
    payload = json.loads(result.stdout)
    assert payload["schema_version"] == "1.0"
    assert [item["id"] for item in payload["sources"]] == [
        "geoboundaries",
        "naturalearth",
        "wkls",
        "osm",
        "cgaz",
        "tianditu",
    ]
    assert payload["sources"][0]["provider"]


# ---------------------------------------------------------------------------
# plan：解析候选，歧义退出码 3
# ---------------------------------------------------------------------------


def test_plan_resolved_json_exit_0(monkeypatch, cli_home):
    monkeypatch.setattr(cli, "_load_catalog", lambda: (None, None))
    monkeypatch.setattr(
        cli,
        "resolve_region",
        _StaticResolve(_resolve_result(ResolveStatus.RESOLVED, [_candidate()])),
    )
    result = runner.invoke(cli.app, ["plan", "Senegal", "--json"])
    assert result.exit_code == 0, result.stderr
    payload = json.loads(result.stdout)
    assert payload["status"] == "resolved"
    assert payload["candidates"][0]["id"] == "SEN"
    assert payload["candidates"][0]["source"] == "geoboundaries"


def test_plan_ambiguous_json_exit_3(monkeypatch, cli_home):
    first_id = "11111111-1111-4111-8111-111111111111"
    second_id = "22222222-2222-4222-8222-222222222222"
    monkeypatch.setattr(cli, "_load_catalog", lambda: (None, None))
    monkeypatch.setattr(
        cli,
        "resolve_region",
        _StaticResolve(
            _resolve_result(
                ResolveStatus.AMBIGUOUS,
                [
                    _candidate(
                        "Franklin",
                        source="wkls",
                        candidate_id=first_id,
                        path=f"wkls.by_id('{first_id}')",
                    ),
                    _candidate(
                        "Franklin County",
                        source="wkls",
                        candidate_id=second_id,
                        path=f"wkls.by_id('{second_id}')",
                    ),
                ],
            )
        ),
    )
    result = runner.invoke(cli.app, ["plan", "Franklin", "--json"])
    assert result.exit_code == 3
    payload = json.loads(result.stdout)
    assert payload["status"] == "ambiguous"
    assert len(payload["candidates"]) == 2
    assert all(candidate["fetchable"] for candidate in payload["candidates"])


def test_plan_ambiguous_plain_lists_candidates(monkeypatch, cli_home):
    monkeypatch.setattr(cli, "_load_catalog", lambda: (None, None))
    monkeypatch.setattr(
        cli,
        "resolve_region",
        _StaticResolve(
            _resolve_result(
                ResolveStatus.AMBIGUOUS,
                [
                    _candidate("Franklin", source="wkls", candidate_id="one"),
                    _candidate("Franklin", source="wkls", candidate_id="two"),
                ],
            )
        ),
    )
    result = runner.invoke(cli.app, ["plan", "Franklin"])
    assert result.exit_code == 3
    assert "source=wkls" in result.stdout
    assert "id=one" in result.stdout and "id=two" in result.stdout
    assert "fetchable=yes" in result.stdout


def test_plan_not_found_json_exit_1(monkeypatch, cli_home):
    monkeypatch.setattr(cli, "_load_catalog", lambda: (None, None))
    not_found = ResolveResult(
        status=ResolveStatus.NOT_FOUND,
        query="Atlantis",
        message="已查询 pycountry，未匹配到区域",
    )
    monkeypatch.setattr(cli, "resolve_region", _StaticResolve(not_found))
    result = runner.invoke(cli.app, ["plan", "Atlantis", "--json"])
    assert result.exit_code == 1
    payload = json.loads(result.stdout)
    assert payload["status"] == "error"
    assert payload["error"]["code"] == "not_found"
    assert payload["error"]["suggestions"]


def test_plan_catalog_failure_falls_back(monkeypatch, cli_home):
    monkeypatch.setattr(
        cli, "_load_catalog", lambda: (None, "catalog 不可用，已跳过该来源")
    )
    monkeypatch.setattr(
        cli,
        "resolve_region",
        _StaticResolve(_resolve_result(ResolveStatus.RESOLVED, [_candidate()])),
    )
    result = runner.invoke(cli.app, ["plan", "Senegal", "--json"])
    assert result.exit_code == 0
    payload = json.loads(result.stdout)
    assert "catalog 不可用" in payload["warnings"][0]


# ---------------------------------------------------------------------------
# validate
# ---------------------------------------------------------------------------


def test_validate_json_ok(monkeypatch, cli_home):
    monkeypatch.setattr(cli, "assess_dataset", lambda *a, **k: _quality_report())
    result = runner.invoke(cli.app, ["validate", "data/boundary.geojson", "--json"])
    assert result.exit_code == 0, result.stderr
    payload = json.loads(result.stdout)
    assert payload["status"] == "ok"
    assert payload["report"]["verdict"] == "passed"
    assert payload["report"]["checks"][0]["check_id"] == "geometry.valid"


def test_validate_parses_expected_units_and_replay(monkeypatch, cli_home):
    captured: dict = {}

    def fake_assess(path, **kwargs):
        captured["path"] = path
        captured.update(kwargs)
        return _quality_report()

    monkeypatch.setattr(cli, "assess_dataset", fake_assess)
    result = runner.invoke(
        cli.app,
        [
            "validate",
            "data",
            "--expected-units",
            "Dakar,Thiès",
            "--replay",
            "--profile",
            "strict",
        ],
    )
    assert result.exit_code == 0, result.stderr
    assert captured["expected_units"] == ["Dakar", "Thiès"]
    assert captured["replay"] is True
    assert captured["profile"] == "strict"


def test_validate_empty_expected_units_exit_1(cli_home):
    result = runner.invoke(cli.app, ["validate", "data", "--expected-units", " , ", "--json"])
    assert result.exit_code == 1
    payload = json.loads(result.stdout)
    assert payload["error"]["code"] == "invalid_input"


def test_validate_missing_dataset_exit_1(tmp_path, cli_home):
    result = runner.invoke(cli.app, ["validate", str(tmp_path / "missing"), "--json"])
    assert result.exit_code == 1
    payload = json.loads(result.stdout)
    assert payload["status"] == "error"
    assert payload["error"]["code"] == "invalid_input"


# ---------------------------------------------------------------------------
# inspect
# ---------------------------------------------------------------------------


def _write_manifest(dataset_dir: Path) -> DatasetManifest:
    dataset_dir.mkdir(parents=True, exist_ok=True)
    boundary_path = dataset_dir / "boundary.geojson"
    boundary_path.write_text('{"type":"FeatureCollection","features":[]}', encoding="utf-8")
    manifest = DatasetManifest(
        dataset_id="demo-1",
        created_at=utc_now(),
        layers=[
            DatasetLayer(
                name="boundary",
                path="boundary.geojson",
                format="geojson",
                feature_count=0,
                crs="EPSG:4326",
            )
        ],
        sources=[
            BoundaryRecord(
                source_id="naturalearth",
                adm_level="ADM0",
                name="Demo",
                license=LicenseEvidence(name="Public Domain"),
                download_url="https://example.test/demo.zip",
                feature_count=0,
            )
        ],
        licenses=[LicenseEvidence(name="Public Domain")],
        checksums={"boundary.geojson": file_sha256(boundary_path)},
        tool_versions={"geoboundary": "0.5.0"},
    )
    (dataset_dir / "manifest.json").write_text(
        manifest.model_dump_json(indent=2), encoding="utf-8"
    )
    return manifest


def test_inspect_json_with_lockfile(tmp_path, cli_home):
    dataset_dir = tmp_path / "dataset"
    _write_manifest(dataset_dir)
    assert write_lockfile(dataset_dir).is_file()

    result = runner.invoke(cli.app, ["inspect", str(dataset_dir), "--json"])
    assert result.exit_code == 0, result.stderr
    payload = json.loads(result.stdout)
    assert payload["status"] == "ok"
    assert payload["dataset_id"] == "demo-1"
    assert payload["layers"][0]["name"] == "boundary"
    assert payload["sources"][0]["source_id"] == "naturalearth"
    assert payload["licenses"][0]["name"] == "Public Domain"
    assert "boundary.geojson" in payload["checksums"]
    assert payload["lockfile"]["present"] is True
    assert payload["lockfile"]["dataset_id"] == "demo-1"
    assert len(payload["lockfile"]["files"]) == 2
    assert payload["lockfile"]["dataset_fingerprint"]


def test_inspect_without_lockfile(tmp_path, cli_home):
    dataset_dir = tmp_path / "dataset"
    _write_manifest(dataset_dir)
    result = runner.invoke(cli.app, ["inspect", str(dataset_dir), "--json"])
    assert result.exit_code == 0
    payload = json.loads(result.stdout)
    assert payload["lockfile"]["present"] is False


def test_inspect_missing_manifest_exit_1(tmp_path, cli_home):
    empty = tmp_path / "empty"
    empty.mkdir()
    result = runner.invoke(cli.app, ["inspect", str(empty), "--json"])
    assert result.exit_code == 1
    payload = json.loads(result.stdout)
    assert payload["status"] == "error"
    assert payload["error"]["code"] == "manifest_missing"


def test_inspect_plain_output_mentions_lockfile(tmp_path, cli_home):
    dataset_dir = tmp_path / "dataset"
    _write_manifest(dataset_dir)
    result = runner.invoke(cli.app, ["inspect", str(dataset_dir)])
    assert result.exit_code == 0
    assert "layers: 1" in result.stdout
    assert "lockfile: 不存在" in result.stdout


# ---------------------------------------------------------------------------
# export
# ---------------------------------------------------------------------------


def test_export_json_ok(monkeypatch, tmp_path, cli_home):
    expected = _export_result(tmp_path)
    captured: dict = {}

    def fake_export(paths, output, **kwargs):
        captured["paths"] = paths
        captured["output"] = str(output)
        captured.update(kwargs)
        return expected

    monkeypatch.setattr(cli, "export_boundary", fake_export)
    result = runner.invoke(
        cli.app,
        [
            "export",
            "data",
            str(tmp_path / "out.gpkg"),
            "--format",
            "geoparquet",
            "--confirm-unknown-license",
            "--overwrite",
            "--json",
        ],
    )
    assert result.exit_code == 0, result.stderr
    payload = json.loads(result.stdout)
    assert payload["status"] == "ok"
    assert payload["feature_count"] == 1
    assert payload["verified"] is True
    assert captured["paths"] == ["data"]
    assert captured["output_format"] == "geoparquet"
    assert captured["confirm_unknown_license"] is True
    assert captured["overwrite"] is True


def test_export_license_blocked_exit_1(monkeypatch, tmp_path, cli_home):
    def fake_export(*args, **kwargs):
        raise LicenseBlockedError("许可未知，导出已阻断", suggestions=["人工复核许可原文"])

    monkeypatch.setattr(cli, "export_boundary", fake_export)
    result = runner.invoke(
        cli.app, ["export", "data", str(tmp_path / "out.gpkg"), "--json"]
    )
    assert result.exit_code == 1
    payload = json.loads(result.stdout)
    assert payload["status"] == "error"
    assert payload["error"]["code"] == "license_blocked"
    assert payload["error"]["suggestions"] == ["人工复核许可原文"]


# ---------------------------------------------------------------------------
# fetch：同步、CGAZ/后台 job、参数校验
# ---------------------------------------------------------------------------


def test_fetch_sync_json_exit_0(monkeypatch, cli_home):
    monkeypatch.setattr(cli, "GeoBoundariesSource", _FakeGeoBoundaries)
    result = runner.invoke(
        cli.app,
        ["fetch", "SEN", "--source", "geoboundaries", "--level", "ADM1", "--json"],
    )
    assert result.exit_code == 0, result.stderr
    payload = json.loads(result.stdout)
    assert payload["status"] == "ok"
    assert payload["dataset_id"] == "geoboundaries-SEN-ADM1-abc"
    assert payload["boundary"]["feature_count"] == 14
    assert payload["warnings"] == ["示例警告"]


def test_fetch_unknown_source_exit_1(cli_home):
    result = runner.invoke(cli.app, ["fetch", "SEN", "--source", "nope", "--json"])
    assert result.exit_code == 1
    payload = json.loads(result.stdout)
    assert payload["error"]["code"] == "invalid_input"
    assert "geoboundaries" in payload["error"]["suggestions"][0]


def test_fetch_cgaz_rejects_bbox_exit_1(cli_home):
    result = runner.invoke(
        cli.app,
        ["fetch", "global", "--source", "cgaz", "--bbox", "0,0,1,1", "--json"],
    )
    assert result.exit_code == 1
    payload = json.loads(result.stdout)
    assert payload["error"]["code"] == "invalid_input"
    assert "CGAZ" in payload["error"]["message"]


def test_fetch_cgaz_submits_job(monkeypatch, cli_home):
    spawned: list[str] = []
    monkeypatch.setattr(cli, "_spawn_job_process", spawned.append)
    result = runner.invoke(
        cli.app, ["fetch", "global", "--source", "cgaz", "--level", "ADM1", "--json"]
    )
    assert result.exit_code == 0, result.stderr
    payload = json.loads(result.stdout)
    assert payload["status"] == "accepted"
    assert payload["poll_with"].startswith("geoboundary job")
    assert spawned == [payload["job_id"]]

    store = JobStore(default_jobs_path())
    try:
        record = store.get(payload["job_id"])
        assert record.status is JobStatus.QUEUED
        assert record.parameters["source_id"] == "cgaz"
        assert record.parameters["adm"] == "ADM1"
    finally:
        store.close()


def test_fetch_background_submits_job(monkeypatch, cli_home):
    spawned: list[str] = []
    monkeypatch.setattr(cli, "_spawn_job_process", spawned.append)
    result = runner.invoke(cli.app, ["fetch", "SEN", "--background", "--json"])
    assert result.exit_code == 0, result.stderr
    payload = json.loads(result.stdout)
    assert payload["status"] == "accepted"
    assert payload["job_id"]
    assert spawned == [payload["job_id"]]


def test_run_job_command_executes_persisted_fetch(monkeypatch, cli_home):
    monkeypatch.setattr(cli, "GeoBoundariesSource", _FakeGeoBoundaries)
    store = JobStore(default_jobs_path())
    try:
        record = store.create(
            {
                "source_id": "geoboundaries",
                "region_ref": "SEN",
                "level": "ADM1",
                "variant": "simplified",
                "scale": "10m",
                "bbox": None,
                "output_dir": None,
            }
        )
    finally:
        store.close()

    result = runner.invoke(cli.app, ["_run-job", record.job_id])
    assert result.exit_code == 0, result.stdout + result.stderr

    store = JobStore(default_jobs_path())
    try:
        finished = store.get(record.job_id)
        assert finished.status is JobStatus.SUCCEEDED
        assert finished.result["dataset_id"] == "geoboundaries-SEN-ADM1-abc"
    finally:
        store.close()


def test_run_job_command_unknown_job_exit_1(cli_home):
    result = runner.invoke(cli.app, ["_run-job", "does-not-exist"])
    assert result.exit_code == 1


# ---------------------------------------------------------------------------
# cache：摘要、清理门禁与越界保护
# ---------------------------------------------------------------------------


def _seed_cache(home: Path) -> tuple[Path, Path]:
    cache_root = home / "cache"
    entry_dir = cache_root / "abc123"
    entry_dir.mkdir(parents=True)
    (entry_dir / "meta.json").write_text(
        json.dumps(
            {
                "url": "https://example.test/a",
                "sha256": "a" * 64,
                "size_bytes": 5,
                "fetched_at": "2026-01-01T00:00:00+00:00",
            }
        ),
        encoding="utf-8",
    )
    (cache_root / ("a" * 64)).write_bytes(b"hello")
    return cache_root, entry_dir


def test_cache_summary_json(cli_home):
    cache_root, _ = _seed_cache(cli_home)
    result = runner.invoke(cli.app, ["cache", "--json"])
    assert result.exit_code == 0, result.stderr
    payload = json.loads(result.stdout)
    assert payload["status"] == "ok"
    assert payload["cache"]["dir"] == str(cache_root)
    assert payload["cache"]["entries"][0]["url"] == "https://example.test/a"
    assert payload["cache"]["size_bytes"] >= 5


def test_cache_clear_requires_yes(cli_home):
    cache_root, entry_dir = _seed_cache(cli_home)
    keep = cli_home / "keep.txt"
    keep.write_text("keep", encoding="utf-8")

    result = runner.invoke(cli.app, ["cache", "--clear", "--json"])
    assert result.exit_code == 1
    payload = json.loads(result.stdout)
    assert payload["status"] == "error"
    assert payload["error"]["code"] == "confirmation_required"
    assert (entry_dir / "meta.json").exists()
    assert (cache_root / ("a" * 64)).exists()
    assert keep.exists()


def test_cache_clear_with_yes_only_clears_cache(cli_home):
    cache_root, _ = _seed_cache(cli_home)
    keep = cli_home / "keep.txt"
    keep.write_text("keep", encoding="utf-8")

    result = runner.invoke(cli.app, ["cache", "--clear", "--yes", "--json"])
    assert result.exit_code == 0, result.stderr
    payload = json.loads(result.stdout)
    assert payload["cache"]["cleared"] is True
    assert payload["cache"]["removed_entries"] == 2
    assert list(cache_root.iterdir()) == []
    assert keep.read_text(encoding="utf-8") == "keep"


def test_cache_clear_does_not_follow_symlinks_outside(tmp_path, cli_home):
    cache_root = cli_home / "cache"
    cache_root.mkdir()
    outside = tmp_path / "outside"
    outside.mkdir()
    precious = outside / "precious.txt"
    precious.write_text("do not delete", encoding="utf-8")
    (cache_root / "escape").symlink_to(outside, target_is_directory=True)

    result = runner.invoke(cli.app, ["cache", "--clear", "--yes"])
    assert result.exit_code == 0, result.stderr
    assert precious.read_text(encoding="utf-8") == "do not delete"
    assert not (cache_root / "escape").exists()


def test_cache_clear_refuses_symlinked_cache_root(tmp_path, cli_home):
    outside = tmp_path / "outside"
    outside.mkdir()
    precious = outside / "precious.txt"
    precious.write_text("do not delete", encoding="utf-8")
    (cli_home / "cache").symlink_to(outside, target_is_directory=True)

    result = runner.invoke(cli.app, ["cache", "--clear", "--yes", "--json"])
    assert result.exit_code == 1
    payload = json.loads(result.stdout)
    assert payload["error"]["code"] == "unsafe_cache_path"
    assert precious.read_text(encoding="utf-8") == "do not delete"


def test_job_status_reports_snapshot(cli_home):
    store = JobStore(default_jobs_path())
    try:
        record = store.create({"region_ref": "SEN"})
        store.update(record.job_id, progress=0.4, message="downloading")
    finally:
        store.close()

    result = runner.invoke(cli.app, ["job", record.job_id, "--json"])
    assert result.exit_code == 0, result.stderr
    payload = json.loads(result.stdout)
    assert payload["status"] == "ok"
    assert payload["job"]["job_id"] == record.job_id
    assert payload["job"]["status"] == "queued"
    assert payload["job"]["progress"] == 0.4
    assert payload["job"]["parameters"] == {"region_ref": "SEN"}


def test_job_cancel_marks_cancelled(cli_home):
    store = JobStore(default_jobs_path())
    try:
        record = store.create()
    finally:
        store.close()

    result = runner.invoke(cli.app, ["job", record.job_id, "--cancel", "--json"])
    assert result.exit_code == 0, result.stderr
    payload = json.loads(result.stdout)
    assert payload["job"]["status"] == "cancelled"

    store = JobStore(default_jobs_path())
    try:
        assert store.get(record.job_id).status is JobStatus.CANCELLED
    finally:
        store.close()


def test_job_unknown_returns_not_found(cli_home):
    result = runner.invoke(cli.app, ["job", "missing", "--json"])
    assert result.exit_code == 1
    payload = json.loads(result.stdout)
    assert payload["status"] == "error"
    assert payload["error"]["code"] == "not_found"


def test_job_wait_blocks_until_terminal(cli_home):
    store = JobStore(default_jobs_path())
    try:
        record = store.create()
    finally:
        store.close()

    def finish() -> None:
        other = JobStore(default_jobs_path())
        try:
            other.update(record.job_id, status=JobStatus.RUNNING, message="running")
            other.update(
                record.job_id,
                status=JobStatus.SUCCEEDED,
                progress=1.0,
                message="succeeded",
                result={"dataset_id": "x"},
            )
        finally:
            other.close()

    timer = threading.Timer(0.15, finish)
    timer.start()
    try:
        result = runner.invoke(cli.app, ["job", record.job_id, "--wait", "5", "--json"])
    finally:
        timer.join(timeout=5)
    assert result.exit_code == 0, result.stderr
    payload = json.loads(result.stdout)
    assert payload["job"]["status"] == "succeeded"
    assert payload["job"]["result"] == {"dataset_id": "x"}


def test_fetch_parameters_forward_osm_options(tmp_path):
    parameters = cli._fetch_parameters(
        "Shandong",
        source="osm",
        level="ADM1",
        variant="simplified",
        scale="10m",
        bbox=None,
        osm_ref="12345",
        admin_level="8",
        output_dir=tmp_path,
    )
    assert parameters["osm_ref"] == "12345"
    assert parameters["admin_level"] == "8"


def test_fetch_parameters_rejects_osm_bbox():
    with pytest.raises(ValidationInputError):
        cli._fetch_parameters(
            "Shandong",
            source="osm",
            level="ADM1",
            variant="simplified",
            scale="10m",
            bbox="0,0,1,1",
            osm_ref=None,
            admin_level=None,
            output_dir=None,
        )
