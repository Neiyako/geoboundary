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


@pytest.mark.asyncio
async def test_resolve_region_contract(sen_source):
    async with Client(build_server(source=sen_source)) as client:
        result = await client.call_tool("resolve_region", {"query": "SEN"})
    payload = json.loads(result.content[0].text)
    assert payload["status"] == "resolved"
    assert payload["candidates"][0]["iso3"] == "SEN"


@pytest.mark.asyncio
async def test_fetch_boundary_contract(sen_source):
    async with Client(build_server(source=sen_source)) as client:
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
async def test_validate_boundary_contract(sen_source, fixtures_root):
    async with Client(build_server(source=sen_source)) as client:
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
async def test_sources_resource(sen_source):
    async with Client(build_server(source=sen_source)) as client:
        result = await client.read_resource("geoboundary://sources")
    payload = json.loads(result.contents[0].text)
    assert payload[0]["id"] == "geoboundaries"
    assert payload[0]["status"] == "active"
