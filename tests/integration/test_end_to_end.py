"""离线端到端：获取两种来源 -> 跨源验收（含重放）-> 导出。"""

from __future__ import annotations

import json

import geopandas as gpd
import pytest
from mcp import Client

from geoboundary.mcp_server import build_server
from geoboundary.models import Verdict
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


@pytest.mark.asyncio
async def test_offline_end_to_end_two_sources(sen_source, ne_source, tmp_path):
    server = build_server(source=sen_source, naturalearth=ne_source)
    async with Client(server) as client:
        gb = json.loads(
            (
                await client.call_tool(
                    "fetch_boundary",
                    {"region_ref": "SEN:ADM1", "variant": "simplified"},
                )
            ).content[0].text
        )
        ne = json.loads(
            (
                await client.call_tool(
                    "fetch_boundary",
                    {
                        "region_ref": "SEN:ADM1",
                        "source": "naturalearth",
                        "scale": "10m",
                    },
                )
            ).content[0].text
        )
        assert gb["status"] == "ok"
        assert ne["status"] == "ok"
        assert gb["boundary"]["feature_count"] == 14
        assert ne["boundary"]["feature_count"] == 14

        validated = json.loads(
            (
                await client.call_tool(
                    "validate_boundary",
                    {
                        "dataset_path": gb["dataset_path"],
                        "reference_path": ne["dataset_path"],
                    },
                )
            ).content[0].text
        )
        assert validated["status"] == "ok"
        report = validated["report"]
        assert report["coverage"]["expected_source"] == "dataset"
        assert report["coverage"]["matched_count"] >= 1
        assert report["comparison"] is not None
        assert report["comparison"]["matched_count"] >= 1
        assert report["replay"] is not None
        assert report["replay"]["status"] == Verdict.PASSED.value
        assert report["verdict"] in {
            Verdict.PASSED.value,
            Verdict.PASSED_WITH_WARNINGS.value,
            Verdict.INSUFFICIENT_EVIDENCE.value,
        }

        output = tmp_path / "mixed.gpkg"
        exported = json.loads(
            (
                await client.call_tool(
                    "export_boundary",
                    {
                        "dataset_path": gb["dataset_path"],
                        "output_path": str(output),
                    },
                )
            ).content[0].text
        )
        assert exported["status"] == "ok"
        assert exported["verified"] is True
        assert output.is_file()

    cached = gpd.read_file(output)
    assert len(cached) == 14
