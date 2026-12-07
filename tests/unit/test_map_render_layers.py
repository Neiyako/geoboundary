"""制图图层规则：水文裁剪、城市点位校正与标注避让。"""

from __future__ import annotations

import importlib.util
import json
from pathlib import Path

import geopandas as gpd
import pytest
from pyproj import CRS
from shapely.geometry import GeometryCollection, LineString, Point, Polygon, box

SCRIPT = Path(__file__).resolve().parents[2] / "scripts" / "render_multielement_maps.py"


@pytest.fixture(scope="module")
def render_module():
    spec = importlib.util.spec_from_file_location("render_multielement_maps", SCRIPT)
    module = importlib.util.module_from_spec(spec)
    assert spec.loader is not None
    spec.loader.exec_module(module)
    return module


def _region() -> Polygon:
    return Polygon([(0, 0), (10, 0), (10, 10), (0, 10)])


def _square(size: float = 10_000.0) -> Polygon:
    return Polygon(
        [(-size, -size), (size, -size), (size, size), (-size, size)]
    )


def test_clip_to_region_cuts_crossing_line(render_module):
    frame = gpd.GeoDataFrame(
        {"scalerank": [1]},
        geometry=[LineString([(-5, 5), (15, 5)])],
        crs=3857,
    )

    clipped = render_module.clip_to_region(frame, _region())

    assert len(clipped) == 1
    assert clipped.geometry.iloc[0].within(_region())
    assert clipped.crs == frame.crs


def test_clip_to_region_drops_features_outside(render_module):
    frame = gpd.GeoDataFrame(
        {"scalerank": [1, 2]},
        geometry=[LineString([(-5, 5), (15, 5)]), LineString([(20, 0), (30, 0)])],
        crs=3857,
    )

    clipped = render_module.clip_to_region(frame, _region())

    assert len(clipped) == 1
    assert clipped["scalerank"].tolist() == [1]


def test_clip_to_region_respects_buffer(render_module):
    frame = gpd.GeoDataFrame(
        geometry=[LineString([(-5_000, 5), (5_000, 5)])], crs=3857
    )

    tight = render_module.clip_to_region(frame, _region())
    buffered = render_module.clip_to_region(frame, _region(), buffer_m=2_000.0)

    assert tight.geometry.iloc[0].bounds[0] == pytest.approx(0.0)
    assert buffered.geometry.iloc[0].bounds[0] == pytest.approx(-2_000.0)


def test_clip_to_region_drops_tangent_points(render_module):
    frame = gpd.GeoDataFrame(
        geometry=[LineString([(-5, 5), (0, 5)])], crs=3857
    )

    clipped = render_module.clip_to_region(frame, _region())

    assert clipped.empty


def test_clip_to_region_handles_invalid_polygon(render_module):
    bowtie = Polygon([(0, 0), (10, 10), (10, 0), (0, 10)])
    frame = gpd.GeoDataFrame(geometry=[bowtie], crs=3857)

    clipped = render_module.clip_to_region(frame, _region())

    assert len(clipped) == 1
    assert not clipped.geometry.iloc[0].is_empty


def test_resolve_city_anchors_snaps_point_into_official_polygon(render_module):
    crs = CRS.from_epsg(3857)
    adm2 = gpd.GeoDataFrame({"name": ["南京市"]}, geometry=[_square()], crs=crs)

    anchors = render_module.resolve_city_anchors(adm2, [("南京", 0.2, 0.0)], crs)

    name, px, py = anchors[0]
    assert name == "南京"
    assert _square().contains(Point(px, py))


def test_resolve_city_anchors_keeps_inside_point(render_module):
    crs = CRS.from_epsg(3857)
    adm2 = gpd.GeoDataFrame({"name": ["南京市"]}, geometry=[_square()], crs=crs)

    anchors = render_module.resolve_city_anchors(adm2, [("南京", 0.0, 0.0)], crs)

    assert anchors[0][1:] == pytest.approx((0.0, 0.0))


def test_resolve_city_anchors_accepts_official_full_name(render_module):
    crs = CRS.from_epsg(3857)
    adm2 = gpd.GeoDataFrame({"name": ["南京市"]}, geometry=[_square()], crs=crs)

    anchors = render_module.resolve_city_anchors(adm2, [("南京市", 0.2, 0.0)], crs)

    assert _square().contains(Point(anchors[0][1], anchors[0][2]))


def test_resolve_city_anchors_supports_name_zh(render_module):
    crs = CRS.from_epsg(3857)
    adm2 = gpd.GeoDataFrame({"NAME_ZH": ["南京市"]}, geometry=[_square()], crs=crs)

    anchors = render_module.resolve_city_anchors(adm2, [("南京", 0.2, 0.0)], crs)

    assert _square().contains(Point(anchors[0][1], anchors[0][2]))


def test_resolve_city_anchors_handles_empty_geometry(render_module):
    crs = CRS.from_epsg(3857)
    adm2 = gpd.GeoDataFrame(
        {"name": ["南京市"]}, geometry=[GeometryCollection()], crs=crs
    )

    anchors = render_module.resolve_city_anchors(adm2, [("南京", 0.0, 0.0)], crs)

    assert anchors[0][1:] == pytest.approx((0.0, 0.0))


def test_load_local_jiangsu_reprojects_projected_cities(render_module, tmp_path):
    province = gpd.GeoDataFrame(
        {"name": ["江苏省", "江苏省"]},
        geometry=[box(110, 20, 111, 21), box(118, 30, 122, 35)],
        crs="EPSG:4326",
    )
    cities = gpd.GeoDataFrame(
        {"name": ["南京市", "苏州市"]},
        geometry=[box(118.5, 31.5, 119.5, 32.5), box(120.2, 30.8, 121.2, 31.8)],
        crs="EPSG:4326",
    ).to_crs(3857)
    province_path = tmp_path / "province.geojson"
    city_path = tmp_path / "cities.geojson"
    province.to_file(province_path, driver="GeoJSON")
    cities.to_file(city_path, driver="GeoJSON")

    _, loaded = render_module._load_local_jiangsu(province_path, city_path)

    assert loaded is not None
    assert len(loaded) == 2


def test_admin_note_records_fallback_city_source(render_module):
    note = render_module._admin_note("local", "gb", "province.geojson")

    assert "province.geojson" in note
    assert "geoBoundaries" in note


def test_admin_note_includes_tianditu_attribution(render_module):
    note = render_module._admin_note("tianditu", "tianditu")

    assert "自然资源部" in note
    assert "服务条款" in note


def test_draw_city_labels_avoids_overlap(render_module):
    import matplotlib

    matplotlib.use("Agg")
    import matplotlib.pyplot as plt

    fig, ax = plt.subplots(figsize=(4, 3))
    ax.set_xlim(0, 10)
    ax.set_ylim(0, 10)
    labels = [("南京", 5.00, 5.00), ("镇江", 5.06, 5.03), ("扬州", 4.97, 5.05)]

    render_module.draw_city_labels(
        ax, fig, labels, colors={"text": "black"}, fontsize=9
    )

    texts = [text for text in ax.texts if text.get_text() in {"南京", "镇江", "扬州"}]
    assert len(texts) == 3
    renderer = fig.canvas.get_renderer()
    boxes = [text.get_window_extent(renderer=renderer) for text in texts]
    for index, first in enumerate(boxes):
        for second in boxes[index + 1 :]:
            assert not first.overlaps(second)
    plt.close(fig)


def test_draw_city_labels_avoids_river_line(render_module):
    import matplotlib

    matplotlib.use("Agg")
    import matplotlib.pyplot as plt

    fig, ax = plt.subplots(figsize=(4, 3))
    ax.set_xlim(0, 10)
    ax.set_ylim(0, 10)
    line = LineString([(0, 5), (10, 5)])

    render_module.draw_city_labels(
        ax,
        fig,
        [("南京", 5.0, 5.0)],
        colors={"text": "black"},
        fontsize=9,
        line_obstacles=[line],
    )

    text = next(text for text in ax.texts if text.get_text() == "南京")
    renderer = fig.canvas.get_renderer()
    box = text.get_window_extent(renderer=renderer)
    _, line_y = ax.transData.transform((5, 5))
    assert line_y < box.y0 - 2 or line_y > box.y1 + 2
    plt.close(fig)


def test_draw_city_labels_fallback_keeps_every_label(render_module):
    import matplotlib

    matplotlib.use("Agg")
    import matplotlib.pyplot as plt

    fig, ax = plt.subplots(figsize=(1.2, 1.2))
    ax.set_xlim(0, 1)
    ax.set_ylim(0, 1)

    render_module.draw_city_labels(
        ax,
        fig,
        [("甲", 0.5, 0.5)] * 6,
        colors={"text": "black"},
        fontsize=9,
    )

    texts = [text for text in ax.texts if text.get_text() == "甲"]
    assert len(texts) == 6
    plt.close(fig)


def test_draw_water_labels_avoids_city_point(render_module):
    import matplotlib

    matplotlib.use("Agg")
    import matplotlib.pyplot as plt

    fig, ax = plt.subplots(figsize=(4, 3))
    ax.set_xlim(0, 10)
    ax.set_ylim(0, 10)

    render_module.draw_water_labels(
        ax,
        render_module.CRS.from_epsg(4326),
        [("River", 5.0, 5.0, 0)],
        {"river": "blue"},
        avoid_points=[(5.0, 5.0)],
    )

    text = next(text for text in ax.texts if text.get_text() == "River")
    renderer = fig.canvas.get_renderer()
    box = text.get_window_extent(renderer=renderer)
    x, y = ax.transData.transform((5.0, 5.0))
    assert not (box.x0 - 2 <= x <= box.x1 + 2 and box.y0 - 2 <= y <= box.y1 + 2)
    plt.close(fig)


def test_draw_water_labels_avoids_existing_text(render_module):
    import matplotlib

    matplotlib.use("Agg")
    import matplotlib.pyplot as plt

    fig, ax = plt.subplots(figsize=(4, 3))
    ax.set_xlim(0, 10)
    ax.set_ylim(0, 10)
    ax.text(5.0, 5.0, "City", fontsize=9, ha="center", va="center")

    render_module.draw_water_labels(
        ax,
        render_module.CRS.from_epsg(4326),
        [("River", 5.0, 5.0, 0)],
        {"river": "blue"},
    )

    renderer = fig.canvas.get_renderer()
    boxes = {
        text.get_text(): text.get_window_extent(renderer=renderer)
        for text in ax.texts
        if text.get_text() in {"City", "River"}
    }
    assert not boxes["City"].overlaps(boxes["River"])
    plt.close(fig)


def test_osm_ways_to_frame_parses_geometry(render_module):
    payload = {
        "elements": [
            {
                "geometry": [
                    {"lon": 118.0, "lat": 32.0},
                    {"lon": 118.1, "lat": 32.1},
                ],
                "tags": {"name": "长江"},
            },
            {"geometry": [], "tags": {}},
        ]
    }

    frame = render_module.osm_ways_to_frame(payload)

    assert len(frame) == 1
    assert frame.crs.to_epsg() == 4326
    assert frame["name"].iloc[0] == "长江"


def test_cached_tianditu_ignores_non_dict_metadata(render_module, tmp_path, monkeypatch):
    dataset = tmp_path / "tianditu" / "bad"
    dataset.mkdir(parents=True)
    (dataset / "metadata.json").write_text("null", encoding="utf-8")
    (dataset / "boundary.geojson").write_text("", encoding="utf-8")
    monkeypatch.setattr(render_module, "DATA", tmp_path)

    assert render_module._cached_tianditu("江苏省") is None


def test_cached_tianditu_ignores_empty_boundary(render_module, tmp_path, monkeypatch):
    dataset = tmp_path / "tianditu" / "empty"
    dataset.mkdir(parents=True)
    (dataset / "metadata.json").write_text(
        json.dumps({"name": "江苏省"}), encoding="utf-8"
    )
    (dataset / "boundary.geojson").write_text("", encoding="utf-8")
    monkeypatch.setattr(render_module, "DATA", tmp_path)

    assert render_module._cached_tianditu("江苏省") is None


def test_load_osm_huai_rejects_truncated_cache(
    render_module, tmp_path, monkeypatch
):
    cache = tmp_path / "huai.geojson"
    gpd.GeoDataFrame(
        geometry=[LineString([(114.8, 32.5), (115.2, 32.6)])], crs="EPSG:4326"
    ).to_file(cache, driver="GeoJSON")
    monkeypatch.setattr(render_module, "OSM_HUAI", cache)

    def _offline(*_args, **_kwargs):
        raise OSError("offline")

    monkeypatch.setattr(render_module.urllib.request, "urlopen", _offline)
    monkeypatch.setattr(render_module.shutil, "which", lambda _name: None)

    assert render_module.load_osm_huai() is None


def test_load_jiangsu_admin_note_includes_both_local_files(render_module, tmp_path):
    province_path = tmp_path / "province.geojson"
    city_path = tmp_path / "cities.geojson"
    gpd.GeoDataFrame(
        {"name": ["江苏省"]}, geometry=[box(118, 30, 122, 35)], crs="EPSG:4326"
    ).to_file(province_path, driver="GeoJSON")
    gpd.GeoDataFrame(
        {"name": ["南京市"]},
        geometry=[box(118.5, 31.5, 119.5, 32.5)],
        crs="EPSG:4326",
    ).to_file(city_path, driver="GeoJSON")

    class Args:
        jiangsu_shp = province_path
        jiangsu_city_shp = city_path

    adm1 = gpd.GeoDataFrame(
        {"shapeName": ["Jiangsu Province"]},
        geometry=[box(118, 30, 122, 35)],
        crs="EPSG:4326",
    )
    adm2 = gpd.GeoDataFrame(geometry=[], crs="EPSG:4326")

    _merged, cities, note = render_module.load_jiangsu_admin(adm1, adm2, Args())

    assert cities is not None and len(cities) == 1
    assert "province.geojson" in note
    assert "cities.geojson" in note


class _FakeFigure:
    def __init__(self):
        self.texts = []

    def text(self, x, y, text, **kwargs):
        self.texts.append((x, y, text, kwargs))


def test_review_number_priority_and_applicable_regions(render_module):
    config = {
        "elements": {"review_number": True},
        "review_number": "GLOBAL",
        "review_numbers": {"jiangsu": "JS-1"},
        "layout": {
            "jiangsu": {"review_number": "JS-LAYOUT"},
            "tibetan": {"review_number": "TIBET"},
        },
    }

    assert render_module.resolve_review_number(config, "jiangsu") == "JS-1"
    assert render_module.resolve_review_number(config, "tibetan") == "TIBET"
    assert render_module.resolve_review_number(config, "shandong") == "GLOBAL"
    assert render_module.resolve_review_number(config, "germany") is None
    assert render_module.resolve_review_number({"review_number": "  "}, "jiangsu") is None

    config["_review_number_override"] = "CLI-1"
    assert render_module.resolve_review_number(config, "jiangsu") == "CLI-1"
    assert render_module.resolve_review_number(config, "germany") is None


def test_draw_review_number_respects_region_and_toggle(render_module):
    config = {
        "elements": {"review_number": True},
        "review_number": "GS(2026)0001号",
    }
    fig = _FakeFigure()
    render_module.draw_review_number(fig, config, "jiangsu")
    assert fig.texts[0][2] == "审图号：GS(2026)0001号"

    foreign = _FakeFigure()
    render_module.draw_review_number(foreign, config, "germany")
    assert foreign.texts == []

    disabled = _FakeFigure()
    config["elements"]["review_number"] = False
    render_module.draw_review_number(disabled, config, "shandong")
    assert disabled.texts == []


def test_draw_review_number_fails_closed_without_number(render_module):
    config = {"elements": {"review_number": True}}
    with pytest.raises(ValueError):
        render_module.draw_review_number(_FakeFigure(), config, "jiangsu")


def test_review_number_override_works_for_declared_region(render_module):
    config = {
        "elements": {"review_number": True},
        "layout": {"new-china": {"review_number_required": True}},
        "_review_number_override": "GS(2026)9999号",
    }
    assert render_module.resolve_review_number(config, "new-china") == "GS(2026)9999号"
    assert render_module.resolve_review_number(config, "germany") is None
