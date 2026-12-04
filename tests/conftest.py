from __future__ import annotations

import json
from collections.abc import Callable
from pathlib import Path

import httpx
import pytest

from geoboundary.cache import Cache
from geoboundary.sources.geoboundaries import CATALOG_URL, GeoBoundariesSource
from geoboundary.sources.naturalearth import NaturalEarthFile, NaturalEarthSource
from geoboundary.sources.osm import OsmSource
from geoboundary.sources.wkls import WklsSource

FIXTURES = Path(__file__).parent / "fixtures" / "geoboundaries"
NE_FIXTURES = Path(__file__).parent / "fixtures" / "naturalearth"

FRANKLIN_PA = "11111111-1111-4111-8111-111111111111"
FRANKLIN_PA_2 = "22222222-2222-4222-8222-222222222222"
FRANKLIN_OH = "33333333-3333-4333-8333-333333333333"
PENNSYLVANIA = "44444444-4444-4444-8444-444444444444"

FRANKLIN_ROWS = [
    {
        "id": FRANKLIN_PA,
        "country": "US",
        "region": "PA",
        "subtype": "locality",
        "name_primary": "Franklin",
        "name_en": "Franklin",
        "parent_id": None,
    },
    {
        "id": FRANKLIN_PA_2,
        "country": "US",
        "region": "PA",
        "subtype": "county",
        "name_primary": "Franklin County",
        "name_en": "Franklin County",
        "parent_id": None,
    },
    {
        "id": FRANKLIN_OH,
        "country": "US",
        "region": "OH",
        "subtype": "locality",
        "name_primary": "Franklin",
        "name_en": "Franklin",
        "parent_id": None,
    },
]
PENNSYLVANIA_ROW = {
    "id": PENNSYLVANIA,
    "country": "US",
    "region": "PA",
    "subtype": "region",
    "name_primary": "Pennsylvania",
    "name_en": "Pennsylvania",
    "parent_id": None,
}
SQUARE = {
    "type": "Polygon",
    "coordinates": [
        [[-80.1, 41.3], [-79.9, 41.3], [-79.9, 41.5], [-80.1, 41.5], [-80.1, 41.3]]
    ],
}


class _FakeResult:
    def __init__(self, rows: list[dict], geojson: dict | None = None) -> None:
        self._rows = rows
        self._geojson = geojson

    def to_dicts(self) -> list[dict]:
        return self._rows

    def geojson(self) -> dict:
        assert self._geojson is not None
        return self._geojson


class _FakeWklsModule:
    def search(self, query: str) -> _FakeResult:
        mapping = {
            "Franklin": FRANKLIN_ROWS,
            "PA": [PENNSYLVANIA_ROW],
            "Pennsylvania": [PENNSYLVANIA_ROW],
        }
        return _FakeResult(mapping.get(query, []))

    def by_id(self, row_id: str) -> _FakeResult:
        rows = [row for row in FRANKLIN_ROWS if row["id"] == row_id]
        return _FakeResult(
            rows,
            {"type": "Feature", "properties": rows[0] if rows else {}, "geometry": SQUARE},
        )

    def overture_version(self) -> str:
        return "test-overture"


class _FakeFrame:
    def __init__(self, rows: list[dict]) -> None:
        self._rows = rows

    def iterrows(self):
        return list(enumerate(self._rows))


class _FakeOsmnx:
    def geocode_to_gdf(self, query: str, which_result=None) -> _FakeFrame:
        from shapely.geometry import shape

        return _FakeFrame(
            [
                {
                    "osmid": 1,
                    "element_type": "relation",
                    "name": "Dakar",
                    "display_name": "Dakar, Senegal",
                    "addresstype": "city",
                    "geometry": shape(SQUARE),
                }
            ]
        )

    def features_from_place(self, place: str, tags: dict) -> _FakeFrame:
        from shapely.geometry import shape

        return _FakeFrame(
            [
                {
                    "osmid": 1,
                    "element_type": "relation",
                    "name": "Dakar",
                    "admin_level": "8",
                    "geometry": shape(SQUARE),
                }
            ]
        )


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


@pytest.fixture
def ne_records() -> list[dict]:
    return json.loads((NE_FIXTURES / "fixtures.json").read_text(encoding="utf-8"))


@pytest.fixture
def ne_source_factory(tmp_path, ne_records):
    def build(*, wrong_sha: bool = False) -> NaturalEarthSource:
        cache = Cache(tmp_path / "ne-cache")
        files: dict[tuple[str, str], NaturalEarthFile] = {}
        payloads: dict[str, bytes] = {}
        for record in ne_records:
            data = (NE_FIXTURES / f"{record['fixture']}.zip").read_bytes()
            url = f"https://example.test/{record['fixture']}.zip"
            payloads[url] = data
            sha256 = record["zip_sha256"]
            if wrong_sha and record["level"] == "ADM1":
                sha256 = "0" * 64
            files[(record["level"], record["scale"])] = NaturalEarthFile(
                level=record["level"],
                scale=record["scale"],
                url=url,
                sha256=sha256,
                size_bytes=len(data),
            )
            if not wrong_sha:
                cache.put_bytes(url, data)

        def handler(request: httpx.Request) -> httpx.Response:
            data = payloads.get(str(request.url))
            if data is None:
                return httpx.Response(404)
            return httpx.Response(200, content=data)

        client = httpx.Client(transport=httpx.MockTransport(handler))
        return NaturalEarthSource(
            client=client,
            cache=cache,
            dataset_root=tmp_path / "ne-datasets",
            files=files,
        )

    return build


@pytest.fixture
def fake_wkls_source(tmp_path):
    return WklsSource(
        wkls_module=_FakeWklsModule(),
        dataset_root=tmp_path / "wkls-datasets",
    )


@pytest.fixture
def fake_osm_source(tmp_path):
    return OsmSource(
        osmnx_module=_FakeOsmnx(),
        dataset_root=tmp_path / "osm-datasets",
    )
