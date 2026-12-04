from __future__ import annotations

import json

import pytest
from mcp import Client

from geoboundary.mcp_server import build_server
from geoboundary.sources.geoboundaries import METADATA_URL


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
def ne_source(ne_source_factory):
    return ne_source_factory()


@pytest.fixture
def server(sen_source, ne_source):
    return build_server(source=sen_source, naturalearth=ne_source)


@pytest.mark.asyncio
async def test_resolve_region_contract(server):
    async with Client(server) as client:
        result = await client.call_tool("resolve_region", {"query": "SEN"})
    payload = json.loads(result.content[0].text)
    assert payload["status"] == "resolved"
    assert payload["candidates"][0]["iso3"] == "SEN"


@pytest.mark.asyncio
async def test_fetch_boundary_contract(server):
    async with Client(server) as client:
        result = await client.call_tool(
            "fetch_boundary",
            {"region_ref": "SEN:ADM1", "variant": "simplified"},
        )
    payload = json.loads(result.content[0].text)
    assert payload["status"] == "ok"
    assert payload["boundary"]["feature_count"] == 14
    assert payload["boundary"]["license"]["name"].startswith("Creative Commons Attribution")
    assert payload["provenance"]["sha256"] == payload["boundary"]["sha256"]


@pytest.mark.asyncio
async def test_fetch_naturalearth_contract(server):
    async with Client(server) as client:
        result = await client.call_tool(
            "fetch_boundary",
            {
                "region_ref": "SEN:ADM1",
                "source": "naturalearth",
                "scale": "10m",
            },
        )
    payload = json.loads(result.content[0].text)
    assert payload["status"] == "ok"
    assert payload["boundary"]["source_id"] == "naturalearth"
    assert payload["boundary"]["feature_count"] == 14
    assert payload["boundary"]["license"]["name"] == "Public Domain"
    assert payload["provenance"]["release"] == "Natural Earth v5.1.2"


@pytest.mark.asyncio
async def test_fetch_rejects_bbox_for_geoboundaries(server):
    async with Client(server) as client:
        result = await client.call_tool(
            "fetch_boundary",
            {"region_ref": "SEN:ADM1", "bbox": [-17.6, 14.6, -17.1, 14.9]},
        )
    payload = json.loads(result.content[0].text)
    assert payload["status"] == "error"
    assert payload["error"]["code"] == "invalid_input"


@pytest.mark.asyncio
async def test_fetch_unknown_source_rejected(server):
    async with Client(server) as client:
        result = await client.call_tool(
            "fetch_boundary",
            {"region_ref": "SEN:ADM1", "source": "gadm"},
        )
    payload = json.loads(result.content[0].text)
    assert payload["status"] == "error"
    assert payload["error"]["code"] == "invalid_input"
    assert "naturalearth" in " ".join(payload["error"]["suggestions"])


@pytest.mark.asyncio
async def test_validate_boundary_contract(server, fixtures_root):
    async with Client(server) as client:
        result = await client.call_tool(
            "validate_boundary",
            {"dataset_path": str(fixtures_root / "SEN_ADM1" / "boundary.geojson")},
        )
    payload = json.loads(result.content[0].text)
    assert payload["status"] == "ok"
    assert payload["report"]["checks"]
    assert payload["report"]["verdict"] in {
        "passed",
        "passed_with_warnings",
        "failed",
        "insufficient_evidence",
    }


@pytest.mark.asyncio
async def test_export_boundary_contract(server, tmp_path):
    async with Client(server) as client:
        fetched = await client.call_tool(
            "fetch_boundary",
            {"region_ref": "SEN:ADM1", "variant": "simplified"},
        )
        dataset_path = json.loads(fetched.content[0].text)["dataset_path"]
        output = tmp_path / "export.gpkg"
        result = await client.call_tool(
            "export_boundary",
            {"dataset_path": dataset_path, "output_path": str(output)},
        )
    payload = json.loads(result.content[0].text)
    assert payload["status"] == "ok"
    assert payload["verified"] is True
    assert payload["feature_count"] == 14
    assert output.is_file()


@pytest.mark.asyncio
async def test_sources_resource(server):
    async with Client(server) as client:
        result = await client.read_resource("geoboundary://sources")
    payload = json.loads(result.contents[0].text)
    ids = [item["id"] for item in payload["sources"]]
    assert ids == ["geoboundaries", "naturalearth"]
    assert payload["sources"][1]["license"] == "Public Domain"
    assert payload["sources"][1]["status"] == "active"
