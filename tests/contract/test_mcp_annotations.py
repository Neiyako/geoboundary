"""MCP trust surface：注解完整性、协议行为与安全回归。"""

from __future__ import annotations

import asyncio
import hashlib
import json
import shutil
import sys
import time
from pathlib import Path

import pytest
from mcp import Client
from mcp.client.stdio import StdioServerParameters

from geoboundary.jobs import JobRunner, JobStatus, JobStore
from geoboundary.mcp_server import build_server
from geoboundary.sources.geoboundaries import METADATA_URL

ROOT = Path(__file__).resolve().parents[2]
TERMINAL = {"succeeded", "failed", "cancelled"}

EXPECTED_ANNOTATIONS: dict[str, dict[str, bool]] = {
    "resolve_region": {
        "read_only_hint": False,
        "destructive_hint": False,
        "idempotent_hint": True,
        "open_world_hint": True,
    },
    "fetch_boundary": {
        "read_only_hint": False,
        "destructive_hint": False,
        "idempotent_hint": False,
        "open_world_hint": True,
    },
    "get_job_status": {
        "read_only_hint": True,
        "destructive_hint": False,
        "idempotent_hint": True,
        "open_world_hint": False,
    },
    "cancel_job": {
        "read_only_hint": False,
        "destructive_hint": True,
        "idempotent_hint": True,
        "open_world_hint": False,
    },
    "validate_boundary": {
        "read_only_hint": True,
        "destructive_hint": False,
        "idempotent_hint": True,
        "open_world_hint": False,
    },
    "export_boundary": {
        "read_only_hint": False,
        "destructive_hint": True,
        "idempotent_hint": False,
        "open_world_hint": False,
    },
}

WIRE_NAMES = {
    "read_only_hint": "readOnlyHint",
    "destructive_hint": "destructiveHint",
    "idempotent_hint": "idempotentHint",
    "open_world_hint": "openWorldHint",
}


@pytest.fixture
def sen_source(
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
    return source_factory(handler)


@pytest.fixture
def jobs_runtime(tmp_path):
    store = JobStore(tmp_path / "jobs.sqlite3")
    runner = JobRunner(store, max_workers=2)
    yield store, runner
    runner.shutdown()
    store.close()


@pytest.fixture
def server(sen_source, jobs_runtime):
    store, runner = jobs_runtime
    return build_server(source=sen_source, jobs=store, runner=runner)


async def _wait_job(client: Client, job_id: str, timeout: float = 5.0) -> dict:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        result = await client.call_tool("get_job_status", {"job_id": job_id})
        payload = json.loads(result.content[0].text)
        assert payload["status"] == "ok"
        job = payload["job"]
        if job["status"] in TERMINAL:
            return job
        await asyncio.sleep(0.02)
    raise AssertionError(f"job {job_id} did not finish within {timeout}s")


async def _fetch_sen(client: Client) -> dict:
    result = await client.call_tool(
        "fetch_boundary", {"region_ref": "SEN:ADM1", "variant": "simplified"}
    )
    payload = json.loads(result.content[0].text)
    assert payload["status"] == "ok", payload
    return payload


@pytest.mark.asyncio
async def test_tools_list_has_complete_boolean_annotations(server):
    async with Client(server) as client:
        listed = await client.list_tools()
    by_name = {tool.name: tool for tool in listed.tools}
    assert set(by_name) == set(EXPECTED_ANNOTATIONS)
    for name, expected in EXPECTED_ANNOTATIONS.items():
        tool = by_name[name]
        assert tool.description and tool.description.strip()
        assert tool.input_schema["type"] == "object"
        annotations = tool.annotations
        assert annotations is not None, f"{name} lacks annotations"
        wire = annotations.model_dump(mode="json", by_alias=True, exclude_none=True)
        for attribute, expected_value in expected.items():
            actual = getattr(annotations, attribute)
            assert type(actual) is bool, f"{name}.{attribute} must be a strict bool"
            assert actual is expected_value, f"{name}.{attribute} drifted"
            assert WIRE_NAMES[attribute] in wire, (
                f"{name}.{attribute} missing from protocol payload"
            )


@pytest.mark.asyncio
async def test_stdio_server_starts_and_publishes_annotations(tmp_path):
    bindir = Path(sys.executable).parent
    candidates = [
        shutil.which("geoboundary-mcp"),
        str(bindir / "geoboundary-mcp"),
        str(bindir / "geoboundary-mcp.exe"),
    ]
    entry = next(
        (item for item in candidates if item and Path(item).is_file()), None
    )
    params = StdioServerParameters(
        command=entry or sys.executable,
        args=[]
        if entry
        else ["-c", "from geoboundary.mcp_server import main; main()"],
        cwd=ROOT,
        env={
            "PYTHONPATH": str(ROOT / "src"),
            "GEOBOUNDARY_HOME": str(tmp_path),
        },
    )
    async with Client(params) as client:
        listed = await client.list_tools()
        names = {tool.name for tool in listed.tools}
        assert names == set(EXPECTED_ANNOTATIONS)
        for tool in listed.tools:
            assert tool.annotations is not None
            payload = tool.annotations.model_dump(
                mode="json", by_alias=True, exclude_none=True
            )
            assert set(WIRE_NAMES.values()) <= set(payload)


@pytest.mark.asyncio
async def test_get_job_status_is_read_only_and_creates_no_store(
    tmp_path, monkeypatch
):
    monkeypatch.setenv("GEOBOUNDARY_HOME", str(tmp_path))
    async with Client(build_server()) as client:
        result = await client.call_tool("get_job_status", {"job_id": "missing"})
        cancelled = await client.call_tool("cancel_job", {"job_id": "missing"})
    payload = json.loads(result.content[0].text)
    assert payload["status"] == "error"
    assert payload["error"]["code"] == "not_found"
    assert json.loads(cancelled.content[0].text)["error"]["code"] == "not_found"
    assert not (tmp_path / "jobs.sqlite3").exists()


@pytest.mark.asyncio
async def test_cancel_terminal_job_keeps_final_state(jobs_runtime):
    store, _ = jobs_runtime
    store.create({}, job_id="finished")
    store.update("finished", status=JobStatus.RUNNING)
    store.update(
        "finished",
        status=JobStatus.SUCCEEDED,
        progress=1.0,
        result={"boundary": {"feature_count": 14}},
    )
    server = build_server(jobs=store)
    async with Client(server) as client:
        first = await client.call_tool("cancel_job", {"job_id": "finished"})
        second = await client.call_tool("cancel_job", {"job_id": "finished"})
    for result in (first, second):
        payload = json.loads(result.content[0].text)
        assert payload["status"] == "ok"
        assert payload["job"]["status"] == "succeeded"
        assert payload["job"]["result"] == {"boundary": {"feature_count": 14}}
    assert store.get("finished").status is JobStatus.SUCCEEDED


@pytest.mark.asyncio
async def test_background_fetch_repeat_creates_distinct_jobs(server):
    async with Client(server) as client:
        accepted = []
        jobs = []
        for _ in range(2):
            result = await client.call_tool(
                "fetch_boundary",
                {"region_ref": "SEN:ADM1", "variant": "simplified", "background": True},
            )
            payload = json.loads(result.content[0].text)
            assert payload["status"] == "accepted"
            accepted.append(payload["job_id"])
            jobs.append(await _wait_job(client, payload["job_id"]))
        assert accepted[0] != accepted[1]
    assert all(job["status"] == "succeeded" for job in jobs), jobs
    dataset_ids = {job["result"]["dataset_id"] for job in jobs}
    assert len(dataset_ids) == 1


@pytest.mark.asyncio
async def test_validate_boundary_is_repeatable(server, fixtures_root):
    dataset = str(fixtures_root / "SEN_ADM1" / "boundary.geojson")
    async with Client(server) as client:
        first = await client.call_tool("validate_boundary", {"dataset_path": dataset})
        second = await client.call_tool("validate_boundary", {"dataset_path": dataset})
    reports = []
    for result in (first, second):
        payload = json.loads(result.content[0].text)
        assert payload["status"] == "ok"
        report = dict(payload["report"])
        report.pop("generated_at", None)
        reports.append(report)
    assert reports[0] == reports[1]


@pytest.mark.asyncio
async def test_export_is_not_idempotent_and_requires_overwrite(server, tmp_path):
    async with Client(server) as client:
        fetched = await _fetch_sen(client)
        output = tmp_path / "out.gpkg"
        first = await client.call_tool(
            "export_boundary",
            {"dataset_path": fetched["dataset_path"], "output_path": str(output)},
        )
        repeated = await client.call_tool(
            "export_boundary",
            {"dataset_path": fetched["dataset_path"], "output_path": str(output)},
        )
        overwritten = await client.call_tool(
            "export_boundary",
            {
                "dataset_path": fetched["dataset_path"],
                "output_path": str(output),
                "overwrite": True,
            },
        )
    assert json.loads(first.content[0].text)["status"] == "ok"
    repeated_payload = json.loads(repeated.content[0].text)
    assert repeated_payload["status"] == "error"
    assert repeated_payload["error"]["code"] == "output_exists"
    assert json.loads(overwritten.content[0].text)["status"] == "ok"
    assert output.is_file()
    assert Path(f"{output}.license.json").is_file()


@pytest.mark.asyncio
async def test_export_rejects_bad_paths_and_unlisted_manifest(server, tmp_path):
    async with Client(server) as client:
        fetched = await _fetch_sen(client)
        manifest_path = Path(fetched["manifest_path"])
        directory_output = await client.call_tool(
            "export_boundary",
            {
                "dataset_path": fetched["dataset_path"],
                "output_path": str(tmp_path),
            },
        )
        manifest_input = await client.call_tool(
            "export_boundary",
            {
                "dataset_path": str(manifest_path),
                "output_path": str(tmp_path / "bad.gpkg"),
            },
        )
    directory_payload = json.loads(directory_output.content[0].text)
    assert directory_payload["error"]["code"] == "invalid_output"
    manifest_payload = json.loads(manifest_input.content[0].text)
    assert manifest_payload["error"]["code"] == "dataset_not_in_manifest"


@pytest.mark.asyncio
async def test_export_blocks_unknown_license_until_confirmed(server, tmp_path):
    async with Client(server) as client:
        fetched = await _fetch_sen(client)
        manifest_path = Path(fetched["manifest_path"])
        manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
        manifest["licenses"][0]["name"] = "NA"
        manifest_path.write_text(
            json.dumps(manifest, ensure_ascii=False, indent=2), encoding="utf-8"
        )
        blocked = await client.call_tool(
            "export_boundary",
            {
                "dataset_path": fetched["dataset_path"],
                "output_path": str(tmp_path / "blocked.gpkg"),
            },
        )
        confirmed = await client.call_tool(
            "export_boundary",
            {
                "dataset_path": fetched["dataset_path"],
                "output_path": str(tmp_path / "confirmed.gpkg"),
                "confirm_unknown_license": True,
            },
        )
    blocked_payload = json.loads(blocked.content[0].text)
    assert blocked_payload["status"] == "error"
    assert blocked_payload["error"]["code"] == "license_blocked"
    confirmed_payload = json.loads(confirmed.content[0].text)
    assert confirmed_payload["status"] == "ok"
    assert any("确认" in warning for warning in confirmed_payload["warnings"])


@pytest.mark.asyncio
async def test_invalid_arguments_return_tool_errors_without_internal_crash(server):
    async with Client(server) as client:
        missing = await client.call_tool("resolve_region", {})
        wrong_type = await client.call_tool(
            "validate_boundary", {"dataset_path": 5}
        )
        out_of_range = await client.call_tool(
            "validate_boundary",
            {"dataset_path": "x.geojson", "expected_count": 0},
        )
    assert missing.is_error is True
    assert wrong_type.is_error is True
    assert out_of_range.is_error is True
    assert "validation error" in missing.content[0].text.lower()


@pytest.mark.asyncio
async def test_get_job_status_does_not_recover_interrupted_jobs(
    tmp_path, monkeypatch
):
    store = JobStore(tmp_path / "jobs.sqlite3")
    store.create({}, job_id="orphan")
    store.update("orphan", status=JobStatus.RUNNING)
    with store._conn:
        store._conn.execute(
            "UPDATE jobs SET executor_pid = ? WHERE job_id = ?",
            (999_999_999, "orphan"),
        )
    store.close()

    monkeypatch.setenv("GEOBOUNDARY_HOME", str(tmp_path))
    async with Client(build_server()) as client:
        result = await client.call_tool("get_job_status", {"job_id": "orphan"})
    payload = json.loads(result.content[0].text)
    assert payload["status"] == "ok"
    assert payload["job"]["status"] == "running"


@pytest.mark.asyncio
async def test_concurrent_background_fetches_serialize_dataset_writes(server):
    async with Client(server) as client:
        accepted = []
        for _ in range(2):
            result = await client.call_tool(
                "fetch_boundary",
                {"region_ref": "SEN:ADM1", "variant": "simplified", "background": True},
            )
            accepted.append(json.loads(result.content[0].text)["job_id"])
        jobs = await asyncio.gather(
            *(_wait_job(client, job_id) for job_id in accepted)
        )
    assert all(job["status"] == "succeeded" for job in jobs), jobs
    dataset_ids = {job["result"]["dataset_id"] for job in jobs}
    assert len(dataset_ids) == 1
    manifest_path = Path(jobs[0]["result"]["manifest_path"])
    manifest_bytes = manifest_path.read_bytes()
    manifest = json.loads(manifest_bytes)
    lockfile = json.loads(
        (manifest_path.parent / "lockfile.json").read_text(encoding="utf-8")
    )
    assert manifest["dataset_id"] == jobs[0]["result"]["dataset_id"]
    assert lockfile["dataset_id"] == manifest["dataset_id"]
    assert lockfile["manifest_sha256"] == hashlib.sha256(manifest_bytes).hexdigest()


@pytest.mark.asyncio
async def test_export_rejects_missing_dataset_and_bad_format(server, tmp_path):
    async with Client(server) as client:
        missing = await client.call_tool(
            "export_boundary", {"output_path": str(tmp_path / "empty.gpkg")}
        )
        bad_format = await client.call_tool(
            "export_boundary",
            {
                "output_path": str(tmp_path / "out.kml"),
                "dataset_path": "anything",
                "output_format": "kml",
            },
        )
    for result in (missing, bad_format):
        assert result.is_error is True
        payload = json.loads(result.content[0].text)
        assert payload["error"]["code"] == "invalid_input"


class _BrokenCatalog:
    def catalog(self):
        raise ValueError("corrupt cached catalog")


@pytest.mark.asyncio
async def test_resolve_region_survives_broken_catalog():
    server = build_server(source=_BrokenCatalog())
    async with Client(server) as client:
        result = await client.call_tool(
            "resolve_region", {"query": "SEN", "include_wkls": False}
        )
    payload = json.loads(result.content[0].text)
    assert payload["status"] in {"resolved", "ambiguous", "not_found"}
    assert any("catalog" in warning for warning in payload["warnings"])


def test_startup_recovery_marks_orphaned_running_jobs(tmp_path, monkeypatch):
    from geoboundary.jobs import read_job
    from geoboundary.mcp_server import _recover_default_jobs

    store = JobStore(tmp_path / "jobs.sqlite3")
    store.create({}, job_id="orphan")
    store.update("orphan", status=JobStatus.RUNNING)
    with store._conn:
        store._conn.execute(
            "UPDATE jobs SET executor_pid = ? WHERE job_id = ?",
            (999_999_999, "orphan"),
        )
    store.close()

    monkeypatch.setenv("GEOBOUNDARY_HOME", str(tmp_path))
    _recover_default_jobs()
    record = read_job(tmp_path / "jobs.sqlite3", "orphan")
    assert record.status is JobStatus.FAILED
    assert record.error is not None
    assert record.error["code"] == "interrupted"
