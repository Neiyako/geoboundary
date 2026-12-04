from __future__ import annotations

import json
from collections.abc import Callable
from pathlib import Path

import httpx
import pytest

from geoboundary.cache import Cache
from geoboundary.sources.geoboundaries import CATALOG_URL, GeoBoundariesSource

FIXTURES = Path(__file__).parent / "fixtures" / "geoboundaries"


@pytest.fixture
def fixtures_root() -> Path:
    return FIXTURES


@pytest.fixture
def catalog_payload() -> dict:
    return json.loads((FIXTURES / "catalog.json").read_text(encoding="utf-8"))


@pytest.fixture
def catalog_bytes() -> bytes:
    return (FIXTURES / "catalog.json").read_bytes()


@pytest.fixture
def sen_metadata() -> dict:
    return json.loads((FIXTURES / "SEN_ADM1" / "metadata.json").read_text(encoding="utf-8"))


@pytest.fixture
def sen_boundary_bytes() -> bytes:
    return (FIXTURES / "SEN_ADM1" / "boundary.geojson").read_bytes()


@pytest.fixture
def sen_record() -> dict:
    records = json.loads((FIXTURES / "fixtures.json").read_text(encoding="utf-8"))
    return next(item for item in records if item["fixture"] == "SEN_ADM1")


@pytest.fixture
def handler_factory() -> Callable[..., Callable[[httpx.Request], httpx.Response]]:
    def make(
        metadata: dict,
        boundary: bytes,
        *,
        metadata_url: str,
        download_url: str,
        metadata_status: int = 200,
        sha_header: str | None = None,
    ) -> Callable[[httpx.Request], httpx.Response]:
        def handler(request: httpx.Request) -> httpx.Response:
            url = str(request.url)
            if url == metadata_url:
                if metadata_status != 200:
                    return httpx.Response(metadata_status)
                return httpx.Response(200, json=metadata)
            if url == download_url:
                headers = {"Content-Type": "application/geo+json"}
                if sha_header is not None:
                    headers["X-Content-SHA256"] = sha_header
                return httpx.Response(200, content=boundary, headers=headers)
            return httpx.Response(404)

        return handler

    return make


@pytest.fixture
def source_factory(tmp_path, catalog_bytes):
    def build(
        handler: Callable[[httpx.Request], httpx.Response],
    ) -> GeoBoundariesSource:
        cache = Cache(tmp_path / "cache")
        cache.put_bytes(CATALOG_URL, catalog_bytes)
        client = httpx.Client(transport=httpx.MockTransport(handler))
        return GeoBoundariesSource(
            client=client,
            cache=cache,
            dataset_root=tmp_path / "datasets",
        )

    return build
