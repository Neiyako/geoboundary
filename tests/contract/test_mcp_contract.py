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
        result = await client.call_tool(
            "resolve_region", {"query": "SEN", "include_wkls": False}
        )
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
async def test_validate_boundary_with_reference_contract(server):
    async with Client(server) as client:
        fetched = await client.call_tool(
            "fetch_boundary", {"region_ref": "SEN:ADM1", "variant": "simplified"}
        )
        dataset_path = json.loads(fetched.content[0].text)["dataset_path"]
        result = await client.call_tool(
            "validate_boundary",
            {"dataset_path": dataset_path, "reference_path": dataset_path},
        )
    payload = json.loads(result.content[0].text)
    assert payload["status"] == "ok"
    report = payload["report"]
    assert report["coverage"]["missing"] == []
    assert report["coverage"]["extra"] == []
    assert report["coverage"]["matched_count"] == 14
    assert report["comparison"]["matched_count"] == 14
    assert report["comparison"]["geometry_mismatch_count"] == 0
    check_ids = {item["check_id"] for item in report["checks"]}
    assert {"coverage.missing", "coverage.extra", "comparison.units"} <= check_ids
    assert "replay.overall" in check_ids


@pytest.mark.asyncio
async def test_validate_boundary_expected_count_contract(server, fixtures_root):
    async with Client(server) as client:
        result = await client.call_tool(
            "validate_boundary",
            {
                "dataset_path": str(fixtures_root / "SEN_ADM1" / "boundary.geojson"),
                "expected_count": 13,
            },
        )
    payload = json.loads(result.content[0].text)
    assert payload["status"] == "ok"
    report = payload["report"]
    assert report["verdict"] == "failed"
    assert report["coverage"]["expected_source"] == "count"
    assert report["coverage"]["actual_count"] == 14
    count_check = next(
        item for item in report["checks"] if item["check_id"] == "coverage.count"
    )
    assert count_check["status"] == "fail"
    identity = next(
        item for item in report["checks"] if item["check_id"] == "coverage.identity"
    )
    assert identity["status"] == "not_run"


@pytest.mark.asyncio
async def test_validate_boundary_rejects_ambiguous_expected_contract(
    server, fixtures_root
):
    async with Client(server) as client:
        result = await client.call_tool(
            "validate_boundary",
            {
                "dataset_path": str(fixtures_root / "SEN_ADM1" / "boundary.geojson"),
                "reference_path": str(fixtures_root / "SEN_ADM1" / "boundary.geojson"),
                "expected_count": 14,
            },
        )
    payload = json.loads(result.content[0].text)
    assert payload["status"] == "error"
    assert payload["error"]["code"] == "expected_ambiguous"


@pytest.mark.asyncio
async def test_validate_boundary_replay_without_lockfile_contract(
    server, fixtures_root
):
    async with Client(server) as client:
        result = await client.call_tool(
            "validate_boundary",
            {
                "dataset_path": str(fixtures_root / "SEN_ADM1" / "boundary.geojson"),
                "replay": True,
            },
        )
    payload = json.loads(result.content[0].text)
    assert payload["status"] == "ok"
    replay = payload["report"]["replay"]
    assert replay["status"] == "insufficient_evidence"
    assert any(
        item["check_id"] == "lockfile.present" and item["status"] == "not_run"
        for item in replay["checks"]
    )
    async with Client(server) as client:
        result = await client.read_resource("geoboundary://sources")
    payload = json.loads(result.contents[0].text)
    ids = [item["id"] for item in payload["sources"]]
    assert ids == ["geoboundaries", "naturalearth", "wkls", "osm", "cgaz", "tianditu"]
    assert payload["sources"][1]["license"] == "Public Domain"
    assert payload["sources"][1]["status"] == "active"
    assert payload["sources"][2]["status"] == "active"
    assert payload["sources"][3]["status"] == "active"
    assert payload["sources"][4]["status"] == "active"


@pytest.mark.asyncio
async def test_natural_regions_resource(server):
    async with Client(server) as client:
        result = await client.read_resource("geoboundary://natural-regions")
    payload = json.loads(result.contents[0].text)
    ids = [item["id"] for item in payload["regions"]]
    assert "tibetan-plateau" in ids
    for region in payload["regions"]:
        assert region["source_url"]
        assert region["source_version"]
        assert "geometry" not in region


@pytest.mark.asyncio
async def test_resolve_natural_region_contract(server):
    async with Client(server) as client:
        result = await client.call_tool(
            "resolve_region",
            {"query": "Tibetan Plateau", "include_wkls": False},
        )
    payload = json.loads(result.content[0].text)
    assert payload["status"] == "ambiguous"
    candidate = payload["candidates"][0]
    assert candidate["source"] == "natural-regions"
    assert candidate["fetchable"] is False
    assert candidate["bbox"] is None
    assert "策展定义" in candidate["definition_note"]
    assert candidate["evidence"]


@pytest.mark.asyncio
async def test_wkls_confirm_then_fetch_contract(
    sen_source, ne_source, fake_wkls_source
):
    server = build_server(
        source=sen_source,
        naturalearth=ne_source,
        wkls=fake_wkls_source,
    )
    async with Client(server) as client:
        resolved = await client.call_tool(
            "resolve_region",
            {"query": "Franklin, PA"},
        )
        payload = json.loads(resolved.content[0].text)
        assert payload["status"] == "ambiguous"
        assert len(payload["candidates"]) == 2
        path = payload["candidates"][0]["path"]
        fetched = await client.call_tool(
            "fetch_boundary",
            {"region_ref": path, "source": "wkls"},
        )
    result = json.loads(fetched.content[0].text)
    assert result["status"] == "ok"
    assert result["boundary"]["source_id"] == "wkls"
    assert result["boundary"]["feature_count"] == 1
    assert result["boundary"]["adm_level"] in {"locality", "county"}
    assert result["boundary"]["license"]["share_alike"] is True
    assert result["provenance"]["release"] == "test-overture"


@pytest.mark.asyncio
async def test_osm_confirm_then_fetch_contract(
    sen_source, ne_source, fake_osm_source
):
    server = build_server(
        source=sen_source,
        naturalearth=ne_source,
        osm=fake_osm_source,
    )
    async with Client(server) as client:
        resolved = await client.call_tool(
            "resolve_region",
            {"query": "Dakar, Senegal", "include_wkls": False, "include_osm": True},
        )
        payload = json.loads(resolved.content[0].text)
        assert payload["status"] == "resolved"
        candidate = payload["candidates"][0]
        assert candidate["source"] == "osm"
        assert candidate["id"] == "R1"
        fetched = await client.call_tool(
            "fetch_boundary",
            {
                "region_ref": "Dakar, Senegal",
                "source": "osm",
                "osm_ref": candidate["id"],
            },
        )
    result = json.loads(fetched.content[0].text)
    assert result["status"] == "ok"
    assert result["boundary"]["source_id"] == "osm"
    assert result["boundary"]["adm_level"] == "admin_level=8"
    assert result["boundary"]["bbox"] is not None
    assert result["boundary"]["license"]["share_alike"] is True
