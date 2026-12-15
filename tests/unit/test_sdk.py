"""SDK 单元测试：全部离线，通过注入的 fake adapter / MockTransport 完成。"""

from __future__ import annotations

from pathlib import Path

import geopandas as gpd
import pytest
from shapely.geometry import box

import geoboundary
from geoboundary import BoundaryDataset, GeoBoundary, Region
from geoboundary.errors import AmbiguousRegionError, ValidationInputError
from geoboundary.models import (
    FetchResult,
    QualityReport,
    RegionCandidate,
    Verdict,
)
from geoboundary.sources.geoboundaries import METADATA_URL, Catalog, parse_catalog


class FakeGeoBoundariesSource:
    """记录调用的 fake adapter；fetch 始终返回预构造的 FetchResult。"""

    def __init__(self, result: FetchResult, catalog: Catalog | None = None) -> None:
        self.result = result
        self._catalog = catalog
        self.fetch_calls: list[dict[str, object]] = []
        self.closed = False

    def catalog(self) -> Catalog:
        if self._catalog is None:
            raise AssertionError("测试未注入 catalog")
        return self._catalog

    def fetch(
        self,
        iso3: str,
        adm: str,
        *,
        variant: str = "simplified",
        output_dir: Path | None = None,
    ) -> FetchResult:
        self.fetch_calls.append(
            {
                "iso3": iso3,
                "adm": adm,
                "variant": variant,
                "output_dir": output_dir,
            }
        )
        return self.result

    def close(self) -> None:
        self.closed = True


@pytest.fixture
def catalog(catalog_payload: dict) -> Catalog:
    return parse_catalog(catalog_payload)


@pytest.fixture
def sen_result(
    source_factory,
    handler_factory,
    sen_metadata,
    sen_boundary_bytes,
    sen_record,
) -> FetchResult:
    """用真实 GeoBoundariesSource + MockTransport 离线 fetch 出 FetchResult。"""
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


@pytest.fixture
def fake_geoboundaries(
    sen_result: FetchResult, catalog: Catalog
) -> FakeGeoBoundariesSource:
    return FakeGeoBoundariesSource(sen_result, catalog)


def _region(name: str, iso3: str, **kwargs: object) -> Region:
    return Region.from_candidate(
        RegionCandidate(
            name=name,
            iso3=iso3,
            source=str(kwargs.pop("source", "geoboundaries")),
            level=str(kwargs.pop("level", "country")),
            **kwargs,  # type: ignore[arg-type]
        )
    )


def test_package_exports_sdk_and_version() -> None:
    assert isinstance(geoboundary.__version__, str)
    assert geoboundary.__version__
    assert set(geoboundary.__all__) == {
        "BoundaryDataset",
        "GeoBoundary",
        "Region",
        "__version__",
    }


def test_region_roundtrip() -> None:
    candidate = RegionCandidate(
        name="Senegal",
        iso3="SEN",
        iso2="SN",
        level="country",
        source="geoboundaries",
        id="SEN",
        path="geoboundaries/SEN",
        bbox=(-17.5, 12.3, -11.3, 16.7),
    )
    region = Region.from_candidate(candidate)
    assert region.name == "Senegal"
    assert region.iso3 == "SEN"
    assert region.level == "country"
    assert region.source == "geoboundaries"
    assert region.fetchable is True
    assert region.path == "geoboundaries/SEN"
    assert region.id == "SEN"
    assert region.bbox == (-17.5, 12.3, -11.3, 16.7)
    assert region.to_candidate() == candidate
    assert region == Region.from_candidate(candidate)


def test_resolve_returns_all_candidates(fake_geoboundaries) -> None:
    with GeoBoundary(geoboundaries=fake_geoboundaries) as gb:
        regions = gb.resolve("Guin")
    assert all(isinstance(region, Region) for region in regions)
    assert {region.iso3 for region in regions} >= {"GIN", "GNB", "GNQ", "PNG"}
    assert len(regions) >= 4


def test_resolve_single_candidate_with_level_hint(fake_geoboundaries) -> None:
    with GeoBoundary(geoboundaries=fake_geoboundaries) as gb:
        regions = gb.resolve("SEN", level_hint="ADM1")
    assert len(regions) == 1
    assert regions[0].iso3 == "SEN"
    assert regions[0].source == "geoboundaries"


def test_resolve_with_explicit_catalog_without_adapter(catalog: Catalog) -> None:
    """显式 catalog 可在不创建/不调用 geoboundaries adapter 的情况下解析。"""
    gb = GeoBoundary(catalog=catalog)
    regions = gb.resolve("Senegal")
    gb.close()
    assert [region.iso3 for region in regions] == ["SEN"]


def test_resolve_uses_injected_wkls(
    catalog: Catalog, fake_wkls_source
) -> None:
    gb = GeoBoundary(catalog=catalog, wkls=fake_wkls_source)
    regions = gb.resolve("Franklin, PA")
    gb.close()
    assert len(regions) == 2
    assert {region.source for region in regions} == {"wkls"}
    assert all(region.fetchable for region in regions)


def test_resolve_empty_returns_empty_list(catalog: Catalog) -> None:
    gb = GeoBoundary(catalog=catalog)
    assert gb.resolve("Atlantis") == []
    gb.close()


def test_fetch_wraps_fetch_result(fake_geoboundaries, sen_result, tmp_path) -> None:
    region = _region("Senegal", "SEN")
    output_dir = tmp_path / "out"
    gb = GeoBoundary(geoboundaries=fake_geoboundaries)
    dataset = gb.fetch(region, output_dir=output_dir)

    assert isinstance(dataset, BoundaryDataset)
    assert dataset.dataset_id == sen_result.dataset_id
    assert dataset.dataset_path == sen_result.dataset_path
    assert dataset.manifest_path == sen_result.manifest_path
    assert dataset.boundary.feature_count == 14
    assert dataset.provenance.sha256 == sen_result.provenance.sha256
    assert dataset.warnings == sen_result.warnings
    assert dataset.fetch_result is sen_result
    assert fake_geoboundaries.fetch_calls == [
        {
            "iso3": "SEN",
            "adm": "ADM1",
            "variant": "simplified",
            "output_dir": output_dir,
        }
    ]

    gb.close()
    # 注入的 adapter 不由 SDK 关闭
    assert fake_geoboundaries.closed is False


def test_fetch_accepts_single_item_list(fake_geoboundaries) -> None:
    region = _region("Senegal", "SEN")
    dataset = GeoBoundary(geoboundaries=fake_geoboundaries).fetch([region])
    assert isinstance(dataset, BoundaryDataset)


def test_fetch_rejects_multiple_candidates(fake_geoboundaries) -> None:
    gb = GeoBoundary(geoboundaries=fake_geoboundaries)
    regions = [_region("Guinea", "GIN"), _region("Guinea-Bissau", "GNB")]
    with pytest.raises(AmbiguousRegionError) as excinfo:
        gb.fetch(regions)
    assert len(excinfo.value.candidates) == 2
    assert {item["iso3"] for item in excinfo.value.candidates} == {"GIN", "GNB"}

    with pytest.raises(ValidationInputError):
        gb.fetch([])


def test_fetch_rejects_unknown_source_and_invalid_options(fake_geoboundaries) -> None:
    region = _region("Senegal", "SEN")
    gb = GeoBoundary(geoboundaries=fake_geoboundaries)
    with pytest.raises(ValidationInputError):
        gb.fetch(region, source="gadm")
    with pytest.raises(ValidationInputError):
        gb.fetch(region, bbox=[-17.6, 14.6, -17.1, 14.9])
    with pytest.raises(ValidationInputError):
        gb.fetch(region, source="naturalearth", variant="full")
    with pytest.raises(ValidationInputError):
        gb.fetch(region, source="cgaz", bbox=[-17.6, 14.6, -17.1, 14.9])


def test_fetch_accepts_region_candidate(fake_geoboundaries) -> None:
    candidate = RegionCandidate(name="Senegal", iso3="SEN", source="geoboundaries")
    dataset = GeoBoundary(geoboundaries=fake_geoboundaries).fetch(candidate)
    assert dataset.dataset_id


def test_validate_temp_dataset(tmp_path) -> None:
    path = tmp_path / "boundary.geojson"
    frame = gpd.GeoDataFrame(
        {"name": ["west", "east"]},
        geometry=[box(0, 0, 1, 1), box(1, 0, 2, 1)],
        crs="EPSG:4326",
    )
    frame.to_file(path, driver="GeoJSON")

    with GeoBoundary() as gb:
        report = gb.validate(path)

    assert isinstance(report, QualityReport)
    assert report.checks
    assert report.dataset_path == str(path)
    assert report.verdict in set(Verdict)


def test_boundary_dataset_validate_and_load_frame(sen_result) -> None:
    dataset = BoundaryDataset(sen_result)
    report = dataset.validate()
    assert isinstance(report, QualityReport)
    assert report.checks

    frame = dataset.load_frame()
    assert isinstance(frame, gpd.GeoDataFrame)
    assert len(frame) == 14


def test_export_roundtrip(sen_result, tmp_path) -> None:
    dataset = BoundaryDataset(sen_result)
    with GeoBoundary() as gb:
        result = gb.export(dataset, tmp_path / "out.gpkg")
    assert result.verified is True
    assert Path(result.output_path) == tmp_path / "out.gpkg"
    assert result.feature_count == 14

    written = gpd.read_file(result.output_path)
    assert len(written) == 14
    assert written.crs.to_epsg() == 4326

    # BoundaryDataset.export 同样走真实 export_boundary
    geojson_result = dataset.export(tmp_path / "out.geojson", output_format="geojson")
    assert geojson_result.verified is True
    assert len(gpd.read_file(geojson_result.output_path)) == 14


@pytest.mark.asyncio
async def test_afetch_forwards_admin_level(sen_result) -> None:
    class RecordingOsm:
        def __init__(self) -> None:
            self.calls: list[dict[str, object]] = []

        def fetch(
            self,
            place: str,
            *,
            osm_ref: str | None = None,
            admin_level: str | None = None,
            output_dir: Path | None = None,
            normalize: bool = True,
        ) -> FetchResult:
            self.calls.append(
                {
                    "place": place,
                    "osm_ref": osm_ref,
                    "admin_level": admin_level,
                    "output_dir": output_dir,
                }
            )
            return sen_result

    adapter = RecordingOsm()
    candidate = RegionCandidate(name="Dakar", source="osm", id="R1")
    gb = GeoBoundary(osm=adapter)
    try:
        dataset = await gb.afetch(
            Region.from_candidate(candidate),
            source="osm",
            osm_ref="R1",
            admin_level="8",
        )
    finally:
        gb.close()

    assert dataset.dataset_id == sen_result.dataset_id
    assert adapter.calls == [
        {"place": "Dakar", "osm_ref": "R1", "admin_level": "8", "output_dir": None}
    ]


@pytest.mark.asyncio
async def test_async_parity(fake_geoboundaries, sen_result, tmp_path) -> None:
    gb = GeoBoundary(geoboundaries=fake_geoboundaries)
    sync_regions = gb.resolve("SEN")
    async_regions = await gb.aresolve("SEN")
    assert [region.to_candidate() for region in async_regions] == [
        region.to_candidate() for region in sync_regions
    ]

    region = sync_regions[0]
    sync_dataset = gb.fetch(region)
    async_dataset = await gb.afetch(region)
    assert async_dataset.dataset_id == sync_dataset.dataset_id

    temp = tmp_path / "async.geojson"
    gpd.GeoDataFrame(
        {"name": ["one"]},
        geometry=[box(0, 0, 1, 1)],
        crs="EPSG:4326",
    ).to_file(temp, driver="GeoJSON")
    sync_report = gb.validate(temp)
    async_report = await gb.avalidate(temp)
    assert async_report.verdict == sync_report.verdict
    assert async_report.checks == sync_report.checks

    sync_export = gb.export(sync_dataset, tmp_path / "sync.gpkg")
    async_export = await gb.aexport(async_dataset, tmp_path / "async.gpkg")
    assert async_export.feature_count == sync_export.feature_count
    assert async_export.verified is True


def test_context_manager_closes_owned_adapters(
    monkeypatch, sen_result, catalog: Catalog, tmp_path
) -> None:
    class OwnedFake(FakeGeoBoundariesSource):
        def __init__(self, *, dataset_root: Path | None = None) -> None:
            super().__init__(sen_result, catalog)
            self.dataset_root = dataset_root
            created.append(self)

    created: list[OwnedFake] = []
    monkeypatch.setattr(
        "geoboundary.sources.geoboundaries.GeoBoundariesSource", OwnedFake
    )

    with GeoBoundary(dataset_root=tmp_path / "datasets") as gb:
        regions = gb.resolve("SEN")
        assert regions
        gb.fetch(regions[0])

    assert len(created) == 1
    assert created[0].dataset_root == tmp_path / "datasets"
    assert created[0].closed is True


def test_injected_adapter_not_closed(fake_geoboundaries) -> None:
    gb = GeoBoundary(geoboundaries=fake_geoboundaries)
    gb.close()
    assert fake_geoboundaries.closed is False


def test_sdk_accepts_tianditu_source() -> None:
    from geoboundary.sdk import _normalize_source_id

    assert _normalize_source_id("tianditu") == "tianditu"


def test_sdk_rejects_osm_bbox() -> None:
    candidate = RegionCandidate(name="Shandong", source="osm", id="123")
    with GeoBoundary() as gb, pytest.raises(ValidationInputError):
        gb.fetch(
            Region.from_candidate(candidate),
            source="osm",
            bbox=(0, 0, 1, 1),
        )
