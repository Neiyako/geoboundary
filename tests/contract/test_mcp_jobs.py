"""M4 MCP 合同：CGAZ 异步作业、进度、取消、失败与重启恢复接口。"""

from __future__ import annotations

import asyncio
import json
import time
import zipfile
from pathlib import Path

import httpx
import pytest
from mcp import Client

from geoboundary.cache import Cache
from geoboundary.errors import SourceError
from geoboundary.jobs import JobRunner, JobStore
from geoboundary.mcp_server import build_server
from geoboundary.sources.cgaz import CgazSource
from geoboundary.sources.geoboundaries import METADATA_URL

TERMINAL = {"succeeded", "failed", "cancelled"}


def _feature_collection() -> dict:
    return {
        "type": "FeatureCollection",
        "features": [
            {
                "type": "Feature",
                "properties": {"shapeName": "Alpha", "shapeID": "A"},
                "geometry": {
                    "type": "Polygon",
                    "coordinates": [
                        [[-10.0, 0.0], [-9.0, 0.0], [-9.0, 1.0], [-10.0, 1.0], [-10.0, 0.0]]
                    ],
                },
            },
            {
                "type": "Feature",
                "properties": {"shapeName": "Beta", "shapeID": "B"},
                "geometry": {
                    "type": "Polygon",
                    "coordinates": [
                        [[-8.0, 0.0], [-7.0, 0.0], [-7.0, 1.0], [-8.0, 1.0], [-8.0, 0.0]]
                    ],
                },
            },
        ],
    }


def _cgaz_zip(path: Path) -> Path:
    payload = json.dumps(_feature_collection()).encode("utf-8")
    with zipfile.ZipFile(path, "w") as bundle:
        bundle.writestr("CGAZ_ADM1.geojson", payload)
    return path


@pytest.fixture
def jobs_runtime(tmp_path):
    store = JobStore(tmp_path / "jobs.sqlite3")
    runner = JobRunner(store, max_workers=2)
    yield store, runner
    runner.shutdown()


@pytest.fixture
def geob_sen_source(
    source_factory, handler_factory, sen_metadata, sen_boundary_bytes, sen_record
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
def ne10m_source(ne_source_factory):
    return ne_source_factory()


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


class _FailingCgaz:
    def fetch(self, adm, *, output_dir=None, progress=None, is_cancelled=None):
        raise SourceError("上游不可用", code="upstream_down", recoverable=True)


class _BlockingCgaz:
    def fetch(self, adm, *, output_dir=None, progress=None, is_cancelled=None):
        if progress is not None:
            progress(0.1, "started")
        for _ in range(1000):
            if is_cancelled is not None and is_cancelled():
                raise SourceError("cancelled by test", code="cancelled")
            time.sleep(0.005)
        raise SourceError("cancel never arrived", code="test_timeout")


@pytest.mark.asyncio
async def test_cgaz_fetch_runs_as_job(tmp_path, jobs_runtime, geob_sen_source, ne10m_source):
    store, runner = jobs_runtime
    archive = _cgaz_zip(tmp_path / "cgaz.zip")
    cgaz = CgazSource(
        client=httpx.Client(transport=httpx.MockTransport(lambda request: httpx.Response(404))),
        cache=Cache(tmp_path / "cgaz-cache"),
        dataset_root=tmp_path / "cgaz-datasets",
        archives={"ADM1": archive},
    )
    server = build_server(
        source=geob_sen_source,
        naturalearth=ne10m_source,
        cgaz=cgaz,
        runner=runner,
    )
    async with Client(server) as client:
        accepted = await client.call_tool(
            "fetch_boundary",
            {"region_ref": "global", "level": "ADM1", "source": "cgaz"},
        )
        payload = json.loads(accepted.content[0].text)
        assert payload["status"] == "accepted"
        assert payload["poll_with"] == "get_job_status"
        job = await _wait_job(client, payload["job_id"])
    assert job["status"] == "succeeded", job
    assert job["progress"] == 1.0
    result = job["result"]
    assert result["boundary"]["source_id"] == "cgaz"
    assert result["boundary"]["feature_count"] == 2
    assert result["boundary"]["license"]["commercial_use"] is None
    assert Path(result["dataset_path"]).is_file()
    assert Path(result["manifest_path"]).is_file()
    assert (Path(result["manifest_path"]).parent / "lockfile.json").is_file()
    assert store.get(payload["job_id"]).status.value == "succeeded"


@pytest.mark.asyncio
async def test_cgaz_rejects_country_region_ref(jobs_runtime):
    store, runner = jobs_runtime
    server = build_server(runner=runner)
    async with Client(server) as client:
        result = await client.call_tool(
            "fetch_boundary", {"region_ref": "SEN", "source": "cgaz"}
        )
    payload = json.loads(result.content[0].text)
    assert payload["status"] == "error"
    assert payload["error"]["code"] == "invalid_input"
    assert any("global" in item for item in payload["error"]["suggestions"])


@pytest.mark.asyncio
async def test_cgaz_job_failure_is_persisted(jobs_runtime):
    store, runner = jobs_runtime
    server = build_server(cgaz=_FailingCgaz(), runner=runner)
    async with Client(server) as client:
        accepted = await client.call_tool(
            "fetch_boundary", {"region_ref": "global", "source": "cgaz", "level": "ADM0"}
        )
        job_id = json.loads(accepted.content[0].text)["job_id"]
        job = await _wait_job(client, job_id)
    assert job["status"] == "failed"
    assert job["error"]["code"] == "upstream_down"
    assert store.get(job_id).status.value == "failed"


@pytest.mark.asyncio
async def test_cancel_running_job(jobs_runtime):
    store, runner = jobs_runtime
    server = build_server(cgaz=_BlockingCgaz(), runner=runner)
    async with Client(server) as client:
        accepted = await client.call_tool(
            "fetch_boundary", {"region_ref": "global", "source": "cgaz", "level": "ADM2"}
        )
        job_id = json.loads(accepted.content[0].text)["job_id"]
        cancelled = await client.call_tool("cancel_job", {"job_id": job_id})
        payload = json.loads(cancelled.content[0].text)
        assert payload["status"] == "ok"
        job = await _wait_job(client, job_id)
    assert job["status"] == "cancelled"
    assert store.get(job_id).status.value == "cancelled"


@pytest.mark.asyncio
async def test_unknown_job_returns_not_found(jobs_runtime):
    store, runner = jobs_runtime
    server = build_server(runner=runner)
    async with Client(server) as client:
        result = await client.call_tool("get_job_status", {"job_id": "missing"})
    payload = json.loads(result.content[0].text)
    assert payload["status"] == "error"
    assert payload["error"]["code"] == "not_found"


@pytest.mark.asyncio
async def test_background_fetch_for_regular_source(jobs_runtime, geob_sen_source, ne10m_source):
    store, runner = jobs_runtime
    server = build_server(
        source=geob_sen_source, naturalearth=ne10m_source, runner=runner
    )
    async with Client(server) as client:
        accepted = await client.call_tool(
            "fetch_boundary",
            {
                "region_ref": "SEN:ADM1",
                "source": "naturalearth",
                "scale": "10m",
                "background": True,
            },
        )
        payload = json.loads(accepted.content[0].text)
        assert payload["status"] == "accepted"
        job = await _wait_job(client, payload["job_id"])
    assert job["status"] == "succeeded", job
    assert job["result"]["boundary"]["source_id"] == "naturalearth"
    assert job["result"]["boundary"]["feature_count"] == 14


class _BlockingGeoSource:
    def fetch(
        self,
        iso3,
        adm,
        *,
        variant="simplified",
        output_dir=None,
        progress=None,
        is_cancelled=None,
        **kwargs,
    ):
        if progress is not None:
            progress(0.25, "half")
        for _ in range(1000):
            if is_cancelled is not None and is_cancelled():
                raise SourceError("cancelled by test", code="cancelled")
            time.sleep(0.005)
        raise SourceError("cancel never arrived", code="test_timeout")


@pytest.mark.asyncio
async def test_cancel_non_cgaz_background_fetch(jobs_runtime):
    store, runner = jobs_runtime
    server = build_server(source=_BlockingGeoSource(), runner=runner)
    async with Client(server) as client:
        accepted = await client.call_tool(
            "fetch_boundary",
            {"region_ref": "SEN:ADM1", "background": True},
        )
        job_id = json.loads(accepted.content[0].text)["job_id"]
        deadline = time.monotonic() + 2.0
        progress = 0.0
        while time.monotonic() < deadline and progress == 0.0:
            status = await client.call_tool("get_job_status", {"job_id": job_id})
            progress = json.loads(status.content[0].text)["job"]["progress"]
            await asyncio.sleep(0.01)
        assert progress >= 0.25
        cancelled = await client.call_tool("cancel_job", {"job_id": job_id})
        assert json.loads(cancelled.content[0].text)["job"]["status"] in {
            "running",
            "cancelled",
        }
        job = await _wait_job(client, job_id)
    assert job["status"] == "cancelled"
    assert store.get(job_id).status.value == "cancelled"
