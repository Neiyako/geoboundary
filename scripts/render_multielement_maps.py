#!/usr/bin/env python3
"""绘制江苏省、青藏高原、德国与山东省的多要素地图。

要素：地形晕渲与高程分层、行政边界（国界/州界/省界/地级市界）、
水系（河流/湖泊）、城镇体系、青藏高原范围界线。

数据：
- 行政边界：江苏优先天地图官方/本地官方 SHP，回退 Natural Earth 10m，
  最后回退 geoBoundaries（江苏 CHN ADM1 上游仅约 110 顶点，误差大）；
  青藏高原国界/省界用阿里云 DataV 行政区划（含藏南、台湾、南海诸岛）或本地官方
  SHP，不用 Natural Earth（其按麦克马洪线绘制、缺失藏南）
- 水系/冰川/城镇位置：Natural Earth 10m（Public Domain）；长江下游用 OpenStreetMap
  （ODbL）补齐（NE 10m 的长江要素止于镇江）
- 青藏高原范围：Zenodo 6784501（CC BY 4.0），流域合并边界
- 地形：AWS elevation-tiles-prod terrarium（SRTM/ETOPO 派生）

制图要素（可通过样式文件按需开关）：
- 指北针、比例尺、经纬网与边缘标注、缩略附图（位置示意）；
- 地形配色预设（classic / muted / contrast，可用 JSON 覆盖单色）；
- 图层开关（国界/省界/县界/水系/湖泊/城镇/注记/图例/色带）；
- 自定义边界叠加与任意经纬度标注（JSON 配置）。

用法：
    uv run --with matplotlib python scripts/render_multielement_maps.py
    uv run --with matplotlib python scripts/render_multielement_maps.py --region jiangsu
    uv run --with matplotlib python scripts/render_multielement_maps.py --region germany
    uv run --with matplotlib python scripts/render_multielement_maps.py --region shandong
    uv run --with matplotlib python scripts/render_multielement_maps.py --palette muted
    uv run --with matplotlib python scripts/render_multielement_maps.py \
        --style maps/style.example.json --region jiangsu
    uv run --with matplotlib python scripts/render_multielement_maps.py --list-palettes
"""

from __future__ import annotations

import argparse
import json
import math
import os
import shutil
import subprocess
import sys
import time
import urllib.parse
import urllib.request
import zipfile
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime
from pathlib import Path

import geopandas as gpd
import numpy as np
import pandas as pd
from matplotlib import font_manager
from matplotlib import patheffects as pe
from matplotlib import pyplot as plt
from matplotlib.colors import LightSource, LinearSegmentedColormap, Normalize, to_rgba
from matplotlib.lines import Line2D
from matplotlib.patches import Patch, Rectangle
from matplotlib.transforms import Bbox
from pyproj import CRS, Transformer
from shapely import contains_xy, make_valid
from shapely.geometry import LineString, Point, box, shape
from shapely.ops import nearest_points, unary_union

ROOT = Path(__file__).resolve().parents[1]
SRC = ROOT / "src"
if SRC.is_dir() and str(SRC) not in sys.path:
    sys.path.insert(0, str(SRC))
DATA = ROOT / "maps" / "data"
OUT = ROOT / "maps" / "out"
NE = DATA / "ne"
NE_ADM1 = DATA / "ne_adm1"
OSM_SD_PREFECTURES = DATA / "osm" / "shandong_prefectures.geojson"
OSM_SD_RIVERS = DATA / "osm" / "shandong_rivers.geojson"
TILE_CACHE = DATA / "dem_tiles"

NE_BASE = "https://naciscdn.org/naturalearth/10m"
NE_LAYERS = {
    "rivers": ("physical", "ne_10m_rivers_lake_centerlines"),
    "lakes": ("physical", "ne_10m_lakes"),
    "glaciers": ("physical", "ne_10m_glaciated_areas"),
    "places": ("cultural", "ne_10m_populated_places"),
    "countries": ("cultural", "ne_10m_admin_0_countries"),
}

# 中国国界与省级界线：Natural Earth 按麦克马洪线绘制（缺失藏南约 9 万 km²），
# 不能用于公开地图。默认取阿里云 DataV 行政区划（源自高德开放平台，含藏南、
# 台湾与南海诸岛）；把官方 SHP 转成 maps/data/china_boundary/provinces.geojson
# （属性含 name）即可离线替换。
CHINA_DIR = DATA / "china_boundary"
DATAV_URL = "https://geo.datav.aliyun.com/areas_v3/bound/100000_full.json"
DATAV_CACHE = CHINA_DIR / "datav_100000_full.json"

CJK_FONT_CANDIDATES = (
    # macOS
    "PingFang SC",
    "Hiragino Sans GB",
    "Heiti SC",
    "Songti SC",
    "Arial Unicode MS",
    # Windows
    "Microsoft YaHei",
    "SimHei",
    "SimSun",
    "DengXian",
    # Linux
    "Noto Sans CJK SC",
    "Noto Sans SC",
    "Source Han Sans SC",
    "Source Han Sans CN",
    "WenQuanYi Zen Hei",
    "WenQuanYi Micro Hei",
    "Droid Sans Fallback",
)


def select_cjk_font(
    available: set[str] | None = None, override: str | None = None
) -> str:
    """按 macOS / Windows / Linux 优先级选择中文字体。"""
    if available is None:
        available = {font.name for font in font_manager.fontManager.ttflist}
    if override:
        if override not in available:
            raise SystemExit(
                f"指定的中文字体不可用：{override}；"
                "请安装该字体或用 GEOBOUNDARY_MAP_FONT 指定其他字体"
            )
        return override
    return next(
        (name for name in CJK_FONT_CANDIDATES if name in available),
        "DejaVu Sans",
    )


PALETTES = {
    "classic": {
        "terrain": [
            (0.00, "#d6e8b5"),
            (0.03, "#c9df9a"),
            (0.10, "#bcd486"),
            (0.22, "#d5c489"),
            (0.38, "#c7a46c"),
            (0.52, "#a87a4f"),
            (0.66, "#8a6349"),
            (0.80, "#a89a8c"),
            (0.90, "#cfc9c2"),
            (1.00, "#ffffff"),
        ],
        "sea": "#c7e0f2",
        "river": "#2d6fa8",
        "lake": "#a9cee8",
        "lake_edge": "#3d6f9e",
        "coast": "#2f6f9f",
        "region": "#b2182b",
        "admin": "#7a7a7a",
        "country": "#9a9a9a",
        "border": "#333333",
        "province": "#6f6f6f",
        "city_fill": "#fff7f0",
        "city_edge": "#7f1d1d",
        "mountain": "#5c4a3d",
        "text": "#000000",
        "subtitle": "#595959",
        "graticule": "#595959",
    },
    "muted": {
        "terrain": [
            (0.00, "#e9efe2"),
            (0.10, "#d9e4ca"),
            (0.25, "#e3dcc4"),
            (0.45, "#cbb99b"),
            (0.65, "#ab927a"),
            (0.82, "#a9a49e"),
            (1.00, "#f5f3f0"),
        ],
        "sea": "#dfe9ee",
        "river": "#5b86a3",
        "lake": "#c3dbe6",
        "lake_edge": "#6b8fa4",
        "coast": "#5d7f92",
        "region": "#8c3a3a",
        "admin": "#9a9a9a",
        "country": "#b3b3b3",
        "border": "#4a4a4a",
        "province": "#8a8a8a",
        "city_fill": "#ffffff",
        "city_edge": "#7a3b3b",
        "mountain": "#6b5c50",
        "text": "#1a1a1a",
        "subtitle": "#666666",
        "graticule": "#777777",
    },
    "contrast": {
        "terrain": [
            (0.00, "#f7f7f2"),
            (0.05, "#e8e6cf"),
            (0.20, "#d9cc9e"),
            (0.40, "#c19a63"),
            (0.60, "#8f5f3a"),
            (0.80, "#8c8078"),
            (1.00, "#ffffff"),
        ],
        "sea": "#a9cfe8",
        "river": "#1c5d99",
        "lake": "#8fc3e0",
        "lake_edge": "#14506e",
        "coast": "#0f4c75",
        "region": "#c1121f",
        "admin": "#666666",
        "country": "#8a8a8a",
        "border": "#1f1f1f",
        "province": "#555555",
        "city_fill": "#fffdf8",
        "city_edge": "#7a1010",
        "mountain": "#4a3b30",
        "text": "#111111",
        "subtitle": "#4d4d4d",
        "graticule": "#4d4d4d",
    },
}

DEFAULT_CONFIG = {
    "palette": "classic",
    "colors": {},
    "elements": {
        "relief": True,
        "admin1": True,
        "admin2": True,
        "countries": True,
        "rivers": True,
        "lakes": True,
        "cities": True,
        "city_labels": True,
        "lake_labels": True,
        "physical_labels": True,
        "water_labels": True,
        "context_labels": True,
        "province_labels": True,
        "admin_labels": True,
        "mountain_labels": True,
        "region_boundary": True,
        "outside_fade": True,
        "contours": True,
        "glaciers": True,
        "peaks": True,
        "south_sea_inset": True,
        "numeric_scale": True,
        "graticule": True,
        "scale_bar": True,
        "north_arrow": True,
        "legend": True,
        "colorbar": True,
        "inset": True,
        "title": True,
        "source_note": True,
        "review_number": True,
    },
    "graticule": {"jiangsu": 1.0, "tibetan": 5.0, "germany": 2.0, "shandong": 1.0},
    "layout": {
        "jiangsu": {
            "map_height_in": 9.0,
            "left_in": 0.55,
            "rail_in": 2.05,
            "top_in": 1.05,
            "bottom_in": 0.95,
            "inset_width_in": 1.8,
            "legend_height_in": 1.75,
            "inset_extent": [73.0, 17.0, 136.0, 54.0],
        },
        "tibetan": {
            "map_height_in": 7.2,
            "left_in": 0.55,
            "rail_in": 2.05,
            "top_in": 1.05,
            "bottom_in": 0.95,
            "inset_width_in": 1.8,
            "legend_height_in": 2.15,
            "inset_extent": [64.0, 12.0, 141.0, 56.0],
        },
        "germany": {
            "map_height_in": 8.6,
            "left_in": 0.55,
            "rail_in": 2.05,
            "top_in": 1.05,
            "bottom_in": 0.95,
            "inset_width_in": 1.9,
            "legend_height_in": 1.55,
            "inset_extent": [-12.0, 34.0, 32.0, 61.0],
            "title": "德国多要素地图",
            "subtitle": "地形 · 水系 · 行政区划 · 城镇体系   |   "
                        "Germany, Multi-element Map",
            "output": "germany_multielement.png",
        },
        "shandong": {
            "map_height_in": 7.8,
            "left_in": 0.55,
            "rail_in": 2.05,
            "top_in": 1.05,
            "bottom_in": 0.95,
            "inset_width_in": 1.8,
            "legend_height_in": 1.6,
            "inset_extent": [73.0, 17.0, 136.0, 54.0],
            "title": "山东省多要素地图",
            "subtitle": "地形 · 水系 · 行政区划 · 城镇体系   |   "
                        "Shandong Province, Multi-element Map",
            "output": "shandong_multielement.png",
        },
    },
    "layers": {},
    "labels": {},
}

TEXT_STROKE = [pe.withStroke(linewidth=2.6, foreground="white")]


def deep_merge(base: dict, override: dict) -> dict:
    merged = dict(base)
    for key, value in override.items():
        if isinstance(value, dict) and isinstance(merged.get(key), dict):
            merged[key] = deep_merge(merged[key], value)
        else:
            merged[key] = value
    return merged


def load_config(path: Path | None, palette: str | None = None) -> dict:
    config = deep_merge(DEFAULT_CONFIG, {})
    style_dir = ROOT
    if path is not None:
        raw = json.loads(path.read_text(encoding="utf-8"))
        style_dir = path.resolve().parent
        config = deep_merge(config, raw)
    if palette is not None:
        config["palette"] = palette
    if config["palette"] not in PALETTES:
        raise SystemExit(
            f"未知配色 {config['palette']!r}；可选：{', '.join(sorted(PALETTES))}"
        )
    for overlay in config["layers"].get("overlays", []):
        overlay_path = Path(overlay["path"])
        if not overlay_path.is_absolute():
            overlay["path"] = str((style_dir / overlay_path).resolve())
    config["_style_path"] = str(path) if path else None
    config["_colors"] = {**PALETTES[config["palette"]], **config["colors"]}
    config["_cmap"] = LinearSegmentedColormap.from_list(
        f"terrain-{config['palette']}", config["_colors"]["terrain"]
    )
    return config

JS_CITIES = [
    ("南京", 118.7969, 32.0603),
    ("无锡", 120.3119, 31.4912),
    ("徐州", 117.1848, 34.2618),
    ("常州", 119.9741, 31.8112),
    ("苏州", 120.5853, 31.2989),
    ("南通", 120.8943, 31.9802),
    ("连云港", 119.2216, 34.5967),
    ("淮安", 119.1132, 33.6104),
    ("盐城", 120.1397, 33.3776),
    ("扬州", 119.4215, 32.3932),
    ("镇江", 119.4250, 32.1878),
    ("泰州", 119.9152, 32.4849),
    ("宿迁", 118.2752, 33.9631),
]

JS_LAKE_LABELS = {
    "洪泽湖": (0, -14),
    "太湖": (0, -16),
    "高邮湖": (8, -10),
    "微山湖": (0, 10),
    "石臼湖": (8, -10),
    "滆湖": (6, 8),
}

JS_PHYSICAL_LABELS = [
    ("黄淮平原", 118.45, 34.35, 0, "plain"),
    ("江淮平原", 119.15, 33.00, 0, "plain"),
    ("里下河平原", 119.95, 33.02, 0, "plain"),
    ("沿江平原", 120.70, 32.18, 0, "plain"),
    ("太湖平原", 121.00, 31.20, 0, "plain"),
    ("宁镇山脉", 119.25, 32.05, -15, "mountain"),
    ("茅山", 119.36, 31.60, 65, "mountain"),
    ("宜溧山地", 119.73, 31.34, 0, "mountain"),
    ("云台山", 119.32, 34.66, 0, "mountain"),
]

JS_WATER_LABELS = [
    ("长江", 120.28, 32.12, 0),
    ("淮河", 118.25, 33.26, 3),
]

JS_CONTEXT_LABELS = [
    ("山东", 118.00, 34.98, "province"),
    ("安徽", 117.25, 32.40, "province"),
    ("浙江", 119.70, 30.72, "province"),
    ("上海", 121.55, 31.08, "province"),
    ("黄海", 121.55, 34.10, "sea"),
]

# 城镇按行政级别分级（GB/T 20257 居民地符号精神）：
# 1=自治区首府/省会，2=地级市，3=州/地区驻地与县级城镇。
# 点位用显式权威坐标，不再取 Natural Earth places（其 Gar 偏北约 50 km）。
TP_CITIES = [
    ("西宁", 101.78, 36.62, 1),
    ("拉萨", 91.14, 29.65, 1),
    ("日喀则", 88.88, 29.27, 2),
    ("昌都", 97.17, 31.14, 2),
    ("那曲", 92.05, 31.48, 2),
    ("林芝", 94.36, 29.65, 2),
    ("格尔木", 94.90, 36.40, 3),
    ("玉树", 97.01, 33.00, 3),
    ("香格里拉", 99.71, 27.83, 3),
    ("噶尔", 80.10, 32.50, 3),
    ("贵德", 101.43, 36.04, 3),
    ("都兰", 98.09, 36.30, 3),
    ("江孜", 89.60, 28.91, 3),
]

TP_CITY_STYLE = {
    1: {"ms": 6.4, "fontsize": 9.6, "label": "自治区首府 / 省会"},
    2: {"ms": 4.8, "fontsize": 8.6, "label": "地级市"},
    3: {"ms": 3.6, "fontsize": 7.8, "label": "县级城镇"},
}

# 峰顶高程与坐标；dx/dy 为标注偏移（点）。
TP_PEAKS = [
    ("珠穆朗玛峰", 8848.86, 86.925, 27.988, 10, 8),
    ("乔戈里峰", 8611, 76.513, 35.882, 12, 6),
    ("希夏邦马峰", 8027, 85.779, 28.353, -24, -8),
    ("念青唐古拉峰", 7162, 90.60, 30.39, 8, 8),
    ("木孜塔格峰", 6973, 87.62, 36.42, 10, 6),
    ("布喀达坂峰", 6860, 90.89, 35.75, 8, 6),
    ("冈仁波齐", 6656, 81.31, 31.07, 8, 6),
    ("各拉丹冬", 6621, 91.10, 33.50, 10, 6),
]

TP_LAKE_LABELS = {
    "青海湖": (0, 7),
    "纳木错": (-8, 8),
    "色林错": (8, 6),
    "鄂陵湖": (-8, 8),
    "扎陵湖": (7, -10),
    "玛旁雍错": (0, 7),
    "阿雅克库木湖": (0, 7),
}

MOUNTAIN_LABELS = [
    ("喜马拉雅山脉", 85.0, 28.8, 0),
    ("冈底斯山脉", 83.5, 30.6, -12),
    ("念青唐古拉山脉", 89.4, 31.05, -10),
    ("喀喇昆仑山脉", 77.5, 35.6, 0),
    ("昆仑山脉", 88.0, 35.9, 0),
    ("唐古拉山脉", 91.5, 33.3, -8),
    ("巴颜喀拉山脉", 97.0, 34.3, -8),
    ("祁连山脉", 99.2, 38.4, -8),
]

TP_PROVINCES = {
    "青海省": ("青海", 95.5, 34.2),
    "西藏自治区": ("西藏", 87.5, 30.8),
    "四川省": ("四川", 103.0, 30.0),
    "云南省": ("云南", 100.5, 26.0),
    "甘肃省": ("甘肃", 102.5, 38.0),
    "新疆维吾尔自治区": ("新疆", 80.5, 38.5),
}

# ---------------------------------------------------------------- 德国 / 山东

DE_CITIES = [
    ("慕尼黑", 11.5820, 48.1351),
    ("科隆", 6.9603, 50.9375),
    ("法兰克福", 8.6821, 50.1109),
    ("斯图加特", 9.1829, 48.7758),
    ("杜塞尔多夫", 6.7735, 51.2277),
    ("莱比锡", 12.3731, 51.3397),
    ("德累斯顿", 13.7373, 51.0504),
    ("汉诺威", 9.7320, 52.3759),
    ("纽伦堡", 11.0770, 49.4521),
]

DE_PHYSICAL_LABELS = [
    ("北德平原", 9.60, 53.10, 0, "plain"),
    ("中德山地", 10.30, 51.10, 0, "mountain"),
    ("阿尔卑斯山前丘陵", 11.20, 47.90, 0, "plain"),
    ("巴伐利亚阿尔卑斯", 11.60, 47.52, 0, "mountain"),
    ("哈茨山", 10.60, 51.75, 0, "mountain"),
    ("黑森林", 8.15, 48.05, -30, "mountain"),
    ("厄尔士山脉", 13.00, 50.50, -10, "mountain"),
    ("莱茵片岩山地", 7.50, 50.30, -20, "mountain"),
    ("巴伐利亚森林", 13.00, 48.95, -15, "mountain"),
]

DE_WATER_LABELS = [
    ("莱茵河", 7.45, 49.60, -70),
    ("易北河", 11.60, 53.05, 0),
    ("多瑙河", 12.40, 48.85, -5),
    ("威悉河", 9.00, 52.65, -20),
    ("奥得河", 14.60, 52.55, 0),
    ("美因河", 9.55, 49.95, 0),
    ("摩泽尔河", 6.90, 49.85, -25),
]

DE_LAKE_LABELS = {
    "博登湖": (0, -7),
    "米里茨湖": (0, 6),
}

DE_CONTEXT_LABELS = [
    ("丹麦", 9.25, 55.05, "country"),
    ("波兰", 14.90, 52.10, "country"),
    ("捷克", 14.40, 49.70, "country"),
    ("奥地利", 13.20, 47.55, "country"),
    ("瑞士", 8.20, 47.15, "country"),
    ("法国", 6.30, 48.50, "country"),
    ("卢森堡", 6.10, 49.78, "country"),
    ("比利时", 5.80, 50.50, "country"),
    ("荷兰", 5.90, 52.20, "country"),
    ("北海", 6.20, 54.55, "sea"),
    ("波罗的海", 12.20, 54.80, "sea"),
]

SD_CITIES = [
    ("济南", 117.1205, 36.6512),
    ("青岛", 120.3826, 36.0671),
    ("淄博", 118.0548, 36.8131),
    ("枣庄", 117.3237, 34.8107),
    ("东营", 118.6747, 37.4340),
    ("烟台", 121.4479, 37.4638),
    ("潍坊", 119.1618, 36.7069),
    ("济宁", 116.5871, 35.4149),
    ("泰安", 117.0870, 36.2003),
    ("威海", 122.1204, 37.5131),
    ("日照", 119.5269, 35.4164),
    ("临沂", 118.3564, 35.1047),
    ("德州", 116.3593, 37.4366),
    ("聊城", 115.9851, 36.4568),
    ("滨州", 117.9707, 37.3820),
    ("菏泽", 115.4807, 35.2333),
]

SD_PHYSICAL_LABELS = [
    ("鲁西北平原", 116.30, 37.20, 0, "plain"),
    ("鲁西南平原", 116.00, 35.25, 0, "plain"),
    ("胶莱平原", 119.75, 36.60, 0, "plain"),
    ("黄河三角洲", 118.85, 37.75, 0, "plain"),
    ("鲁中南山地", 117.55, 36.35, 0, "mountain"),
    ("胶东丘陵", 120.90, 37.15, 0, "mountain"),
    ("泰山", 117.10, 36.25, 0, "mountain"),
    ("蒙山", 117.85, 35.55, 0, "mountain"),
    ("沂山", 118.60, 36.20, 0, "mountain"),
    ("崂山", 120.62, 36.20, 0, "mountain"),
    ("昆嵛山", 121.75, 37.30, 0, "mountain"),
]

SD_WATER_LABELS = [
    ("黄河", 117.50, 37.15, -10),
]

SD_LAKE_LABELS = {
    "微山湖": (0, -7),
    "东平湖": (8, 4),
}

SD_CONTEXT_LABELS = [
    ("河北", 115.90, 37.80, "province"),
    ("河南", 115.00, 35.30, "province"),
    ("安徽", 116.60, 34.55, "province"),
    ("江苏", 118.90, 34.55, "province"),
    ("渤海", 119.30, 38.30, "sea"),
    ("黄海", 121.80, 36.00, "sea"),
]

SD_RIVER_WIDTHS = {
    "黄河": 1.6,
    "沂河": 1.0,
    "沭河": 0.9,
    "小清河": 0.8,
    "大汶河": 0.8,
    "徒骇河": 0.7,
    "马颊河": 0.7,
    "潍河": 0.8,
    "胶莱河": 0.8,
}

SHANDONG_QUERY = (
    '[out:json][timeout:120];'
    'way["waterway"="river"]["name"~"^(黄河|沂河|沭河|小清河|大汶河|'
    '徒骇河|马颊河|潍河|胶莱河)$"](34.2,114.7,38.6,123.0);'
    "out geom;"
)

SHANDONG_CITY_NAMES = [name for name, _lon, _lat in SD_CITIES]


# ---------------------------------------------------------------- data helpers


def ensure_ne() -> None:
    NE.mkdir(parents=True, exist_ok=True)
    for sub, stem in NE_LAYERS.values():
        target = NE / stem.split("ne_10m_")[1]
        if (target / f"{stem}.shp").is_file():
            continue
        url = f"{NE_BASE}/{sub}/{stem}.zip"
        print(f"下载 {url}")
        zip_path = NE / f"{stem}.zip"
        urllib.request.urlretrieve(url, zip_path)
        with zipfile.ZipFile(zip_path) as zf:
            zf.extractall(target)


def ne_layer(key: str) -> gpd.GeoDataFrame:
    sub, stem = NE_LAYERS[key]
    target = NE / stem.split("ne_10m_")[1]
    return gpd.read_file(target / f"{stem}.shp")


def ensure_geoboundaries() -> tuple[gpd.GeoDataFrame, gpd.GeoDataFrame]:
    paths = {
        "ADM1": sorted((DATA / "gb").glob("geoboundaries-CHN-ADM1-*/boundary.geojson")),
        "ADM2": sorted((DATA / "gb").glob("geoboundaries-CHN-ADM2-*/boundary.geojson")),
    }
    for adm, found in paths.items():
        if found:
            continue
        from geoboundary.sources.geoboundaries import GeoBoundariesSource

        with GeoBoundariesSource() as source:
            source.fetch("CHN", adm, output_dir=DATA / "gb")
        paths[adm] = sorted((DATA / "gb").glob(f"geoboundaries-CHN-{adm}-*/boundary.geojson"))
    if not paths["ADM1"] or not paths["ADM2"]:
        raise SystemExit("缺少 geoBoundaries 数据，请先运行 geoboundary fetch CHN:ADM1 / CHN:ADM2")
    return gpd.read_file(paths["ADM1"][-1]), gpd.read_file(paths["ADM2"][-1])


def ensure_tibetan_plateau() -> gpd.GeoDataFrame:
    path = DATA / "tibetan_plateau" / "The_Tibetan_Plateau.shp"
    if not path.is_file():
        raise SystemExit(
            "缺少青藏高原边界：请从 Zenodo 6784501 下载 The_Tibetan_Plateau.shp 及配套文件"
        )
    frame = gpd.read_file(path)
    return frame[frame["Name"] == "The Tibetan Plateau"]


def ensure_china_admin() -> dict:
    """中国国界与省级界线，供涉及中国国界的图件使用。

    优先读取本地 ``maps/data/china_boundary/provinces.geojson``（官方 SHP
    转出的省级面，属性含 name）；否则用阿里云 DataV 行政区划并缓存。
    Natural Earth 的 ADM0 国界按麦克马洪线绘制，不能作为公开地图的国界。
    """
    local = CHINA_DIR / "provinces.geojson"
    if local.is_file():
        raw = gpd.read_file(local)
        source = f"本地官方行政区划（{local.name}）"
    else:
        if not DATAV_CACHE.is_file():
            CHINA_DIR.mkdir(parents=True, exist_ok=True)
            print(f"下载中国行政区划 {DATAV_URL}")
            urllib.request.urlretrieve(DATAV_URL, DATAV_CACHE)
        raw = gpd.read_file(DATAV_CACHE)
        source = (
            "阿里云 DataV 行政区划（源自高德开放平台，含藏南、台湾与南海诸岛；"
            "公开前须按《地图管理条例》送审并标注审图号）"
        )
    raw = _to_4326(raw)
    name_col = next(
        (column for column in ("name", "NAME", "name_zh") if column in raw.columns),
        None,
    )
    if name_col is None:
        raise SystemExit("中国行政区划数据缺少 name 字段；请提供含 name 的省级面")
    code = raw.get("adcode")
    is_nine = (
        pd.Series(code).astype(str).str.contains("JD", na=False)
        if code is not None
        else pd.Series(False, index=raw.index)
    )
    provinces = raw[~is_nine].copy()
    provinces["name"] = provinces[name_col].astype(str)
    geoms = [make_valid(geom) for geom in provinces.geometry if not geom.is_empty]
    if not geoms:
        raise SystemExit("中国行政区划数据为空")
    country_geom = unary_union(geoms)
    nine_dash = None
    if is_nine.any():
        nine_geoms = [make_valid(geom) for geom in raw[is_nine].geometry]
        nine_dash = gpd.GeoDataFrame(geometry=nine_geoms, crs="EPSG:4326")
    return {
        "country_geom": country_geom,
        "country": gpd.GeoDataFrame(geometry=[country_geom], crs="EPSG:4326"),
        "provinces": provinces[["name", "geometry"]],
        "nine_dash": nine_dash,
        "source": source,
    }


def ensure_adm1(iso3: str) -> gpd.GeoDataFrame:
    hits = sorted(NE_ADM1.glob(f"naturalearth-{iso3}-ADM1-*/boundary.geojson"))
    if hits:
        return gpd.read_file(hits[-1])
    from geoboundary.sources.naturalearth import NaturalEarthSource

    with NaturalEarthSource() as source:
        result = source.fetch(iso3, "ADM1", scale="10m", output_dir=NE_ADM1)
    return gpd.read_file(result.dataset_path)


NOMINATIM_URL = "https://nominatim.openstreetmap.org/search"
NOMINATIM_UA = "geoboundary-map/0.0 (admin boundary cache)"


def _nominatim_polygon(name: str) -> dict | None:
    params = {
        "q": f"{name}, 山东省, 中国",
        "format": "jsonv2",
        "polygon_geojson": 1,
        "limit": 3,
        "accept-language": "zh-CN",
        "countrycodes": "cn",
    }
    request = urllib.request.Request(
        f"{NOMINATIM_URL}?{urllib.parse.urlencode(params)}",
        headers={"User-Agent": NOMINATIM_UA},
    )
    with urllib.request.urlopen(request, timeout=60) as response:
        payload = json.loads(response.read().decode("utf-8"))
    for item in payload:
        geojson = item.get("geojson") or {}
        if (
            item.get("osm_type") == "relation"
            and item.get("type") == "administrative"
            and geojson.get("type") in {"Polygon", "MultiPolygon"}
            and name in (item.get("display_name") or "")
        ):
            return item
    return None


def load_osm_prefectures() -> gpd.GeoDataFrame | None:
    """山东地级市界：优先本地 Nominatim 缓存，缺失时逐个获取。

    OSM 行政边界为 ODbL；Nominatim 公共实例限速约 1 次/秒。
    """
    if OSM_SD_PREFECTURES.is_file():
        try:
            frame = gpd.read_file(OSM_SD_PREFECTURES)
        except Exception:
            frame = None
        if frame is not None and set(SHANDONG_CITY_NAMES) <= set(frame["name"]):
            return frame
    rows = []
    for name in SHANDONG_CITY_NAMES:
        item = None
        for _attempt in range(3):
            try:
                item = _nominatim_polygon(name)
            except Exception as exc:
                print(f"提示：Nominatim 获取{name}失败（{exc}），重试。")
                time.sleep(2.0)
                continue
            if item is not None:
                break
            time.sleep(2.0)
        if item is None:
            print(f"提示：未找到{name}的 OSM 行政关系，跳过地级市界。")
            continue
        rows.append(
            {
                "name": name,
                "osm_id": item.get("osm_id"),
                "geometry": shape(item["geojson"]),
            }
        )
        time.sleep(1.3)
    if not rows:
        print("提示：无法获取山东地级市界，图中只保留省界与城市点位。")
        return None
    frame = gpd.GeoDataFrame(rows, geometry="geometry", crs="EPSG:4326")
    OSM_SD_PREFECTURES.parent.mkdir(parents=True, exist_ok=True)
    frame.to_file(OSM_SD_PREFECTURES, driver="GeoJSON")
    return frame


def load_osm_shandong_rivers() -> gpd.GeoDataFrame | None:
    return load_osm_water(
        SHANDONG_QUERY, OSM_SD_RIVERS, label="山东主要河流"
    )


JS_TIANDITU_CITIES = [
    "南京市", "无锡市", "徐州市", "常州市", "苏州市", "南通市", "连云港市",
    "淮安市", "盐城市", "扬州市", "镇江市", "泰州市", "宿迁市",
]

OSM_YANGTZE = DATA / "osm" / "yangtze.geojson"
OVERPASS_URL = "https://overpass-api.de/api/interpreter"
OSM_ATTRIBUTION = "© OpenStreetMap contributors (ODbL)"
YANGTZE_QUERY = (
    '[out:json][timeout:60];'
    'way["waterway"="river"]["name"~"长江"](30.3,117.5,32.6,122.2);'
    "out geom;"
)
OSM_HUAI = DATA / "osm" / "huai.geojson"
HUAI_QUERY = (
    '[out:json][timeout:60];'
    'way["waterway"="river"]["name"="淮河"](31.5,115.0,34.5,120.5);'
    "out geom;"
)


def osm_ways_to_frame(payload: dict) -> gpd.GeoDataFrame:
    rows = []
    for element in payload.get("elements", []):
        coords = [(point["lon"], point["lat"]) for point in element.get("geometry", [])]
        if len(coords) < 2:
            continue
        rows.append(
            {
                "name": (element.get("tags") or {}).get("name"),
                "geometry": LineString(coords),
            }
        )
    if not rows:
        return gpd.GeoDataFrame(geometry=[], crs="EPSG:4326")
    return gpd.GeoDataFrame(rows, geometry="geometry", crs="EPSG:4326")


def load_osm_water(
    query: str,
    cache_path: Path,
    *,
    label: str,
    min_east: float | None = None,
) -> gpd.GeoDataFrame | None:
    """按需从 OSM 补齐河流并缓存；NE 10m 的长江止于镇江、淮河下游不完整。"""
    if cache_path.is_file():
        try:
            frame = gpd.read_file(cache_path)
        except Exception:
            frame = None
        if (
            frame is not None
            and not frame.empty
            and (min_east is None or frame.total_bounds[2] >= min_east)
        ):
            return frame
    request = urllib.request.Request(
        OVERPASS_URL,
        data=urllib.parse.urlencode({"data": query}).encode("utf-8"),
        headers={
            "User-Agent": "geoboundary-map/0.0",
            "Content-Type": "application/x-www-form-urlencoded",
        },
    )
    payload = None
    try:
        with urllib.request.urlopen(request, timeout=90) as response:
            payload = json.loads(response.read().decode("utf-8"))
    except Exception as exc:
        print(f"提示：urllib 获取{label} OSM 失败（{exc}），改用 curl。")
    if payload is not None and (
        payload.get("remark") or not payload.get("elements")
    ):
        print(f"提示：urllib 获取的{label} OSM 响应不完整，改用 curl。")
        payload = None
    if payload is None:
        curl = shutil.which("curl")
        if curl is None:
            print(f"提示：未找到 curl，{label}回退 Natural Earth。")
            return None
        try:
            completed = subprocess.run(
                [
                    curl, "-sS", "--max-time", "90", "-A", "geoboundary-map/0.0",
                    "--data-urlencode", f"data={query}", OVERPASS_URL,
                ],
                text=True,
                capture_output=True,
                timeout=120,
                check=False,
            )
        except subprocess.TimeoutExpired:
            print(f"提示：curl 获取{label} OSM 超时，回退 Natural Earth。")
            return None
        if completed.returncode != 0:
            print(
                f"提示：curl 获取{label} OSM 失败"
                f"（{completed.stderr.strip()[:120]}），回退 Natural Earth。"
            )
            return None
        try:
            payload = json.loads(completed.stdout)
        except ValueError:
            print(f"提示：{label} OSM 响应不是 JSON，回退 Natural Earth。")
            return None
    if payload.get("remark") or not payload.get("elements"):
        print(f"提示：{label} OSM 响应不完整，回退 Natural Earth。")
        return None
    frame = osm_ways_to_frame(payload)
    if frame.empty:
        return None
    if min_east is not None and frame.total_bounds[2] < min_east:
        print(f"提示：{label} OSM 数据未覆盖要求的东端，回退 Natural Earth。")
        return None
    cache_path.parent.mkdir(parents=True, exist_ok=True)
    frame.to_file(cache_path, driver="GeoJSON")
    return frame


def load_osm_yangtze() -> gpd.GeoDataFrame | None:
    return load_osm_water(
        YANGTZE_QUERY, OSM_YANGTZE, label="长江", min_east=121.5
    )


def load_osm_huai() -> gpd.GeoDataFrame | None:
    # 注记位于 118.25°E；缓存须覆盖到更东侧，避免截断缓存被误用。
    return load_osm_water(HUAI_QUERY, OSM_HUAI, label="淮河", min_east=118.4)


def _cached_tianditu(name: str) -> gpd.GeoDataFrame | None:
    for meta_path in (DATA / "tianditu").glob("*/metadata.json"):
        try:
            meta = json.loads(meta_path.read_text(encoding="utf-8"))
        except Exception:
            continue
        if not isinstance(meta, dict) or meta.get("name") != name:
            continue
        boundary = meta_path.parent / "boundary.geojson"
        if not boundary.is_file():
            continue
        try:
            frame = gpd.read_file(boundary)
        except Exception:
            continue
        if frame.empty:
            continue
        return frame
    return None


TDT_NOTE = (
    "天地图·国家地理信息公共服务平台"
    "（自然资源部；CGCS2000；服务条款以官网为准）"
)


def _fetch_tianditu(name: str) -> gpd.GeoDataFrame | None:
    cached = _cached_tianditu(name)
    if cached is not None:
        return cached
    if not os.environ.get("TIANDITU_TOKEN"):
        return None
    try:
        from geoboundary.sources.tianditu import TiandituSource

        with TiandituSource() as source:
            result = source.fetch(name, output_dir=DATA / "tianditu")
        return gpd.read_file(result.dataset_path)
    except Exception as exc:
        print(f"提示：天地图 {name} 获取失败（{exc}）。")
        return None


def _admin_note(
    province_source: str, city_source: str, local_label: str = "本地官方 SHP"
) -> str:
    sources = {
        "local": f"{local_label}（用户提供）",
        "tianditu": TDT_NOTE,
        "ne": "Natural Earth 10m（Public Domain，非官方）",
        "gb": "geoBoundaries（PDDL / Public Domain，仅示意）",
    }
    province = sources.get(province_source, sources["gb"])
    city = sources.get(city_source, sources["gb"])
    if province_source == city_source:
        return f"省界、地级市界：{province}"
    return f"省界：{province}；地级市界：{city}"


def _pick_local_region(frame: gpd.GeoDataFrame, needle: str) -> gpd.GeoDataFrame:
    for column in ("name", "NAME", "shapeName", "NAME_ZH", "NAME_EN", "省"):
        if column in frame.columns:
            hit = frame[frame[column].astype(str).str.contains(needle, na=False)]
            if not hit.empty:
                return hit
    if len(frame) == 1:
        return frame
    raise SystemExit(f"无法从本地边界中找出 {needle}；请确认字段名或传入单要素文件")


def _load_local_jiangsu(
    province_path: Path, city_path: Path | None
) -> tuple[gpd.GeoDataFrame, gpd.GeoDataFrame | None]:
    province = _pick_local_region(gpd.read_file(province_path), "江苏")
    cities = None
    if city_path is not None:
        raw = gpd.read_file(city_path)
        target_crs = province.crs or "EPSG:4326"
        if raw.crs is not None:
            raw = raw.to_crs(target_crs)
        else:
            raw = raw.set_crs(target_crs, allow_override=True)
        geometry = unary_union(province.geometry.tolist())
        cities = raw[raw.representative_point().within(geometry)]
        if cities.empty:
            print("提示：本地城市文件中没有落在江苏省界内的要素，回退其他来源。")
            cities = None
    return province, cities


def load_jiangsu_admin(
    adm1: gpd.GeoDataFrame, adm2: gpd.GeoDataFrame, args
) -> tuple[gpd.GeoDataFrame, gpd.GeoDataFrame, str]:
    """按“本地官方 SHP > 天地图官方 > Natural Earth 10m > geoBoundaries”取江苏边界。"""
    province: gpd.GeoDataFrame | None = None
    cities: gpd.GeoDataFrame | None = None
    province_source = city_source = "gb"
    local_label = "本地官方 SHP"

    if getattr(args, "jiangsu_shp", None) is not None:
        province, cities = _load_local_jiangsu(args.jiangsu_shp, args.jiangsu_city_shp)
        province_source = "local"
        local_label = Path(args.jiangsu_shp).name
        if cities is not None:
            city_source = "local"
            if getattr(args, "jiangsu_city_shp", None) is not None:
                local_label += f" + {Path(args.jiangsu_city_shp).name}"

    if province is None or cities is None:
        tdt_province = province if province is not None else _fetch_tianditu("江苏省")
        tdt_cities = cities
        if tdt_cities is None:
            pieces = [_fetch_tianditu(name) for name in JS_TIANDITU_CITIES]
            if all(piece is not None for piece in pieces):
                tdt_cities = gpd.GeoDataFrame(
                    pd.concat(pieces, ignore_index=True), crs="EPSG:4326"
                )
        if tdt_province is None and tdt_cities is not None:
            tdt_province = gpd.GeoDataFrame(
                geometry=[unary_union(tdt_cities.to_crs(4326).geometry.tolist())],
                crs="EPSG:4326",
            )
        if province is None and tdt_province is not None:
            province = tdt_province
            province_source = "tianditu"
        if cities is None and tdt_cities is not None:
            cities = tdt_cities
            city_source = "tianditu"

    if province is None:
        hits = sorted((DATA / "ne_adm1").glob("naturalearth-CHN-ADM1-*/boundary.geojson"))
        frame = gpd.read_file(hits[-1]) if hits else None
        if frame is None:
            from geoboundary.sources.naturalearth import NaturalEarthSource

            with NaturalEarthSource() as source:
                result = source.fetch(
                    "CHN", "ADM1", scale="10m", output_dir=DATA / "ne_adm1"
                )
            frame = gpd.read_file(result.dataset_path)
        province = (
            frame[frame["name"] == "Jiangsu"] if "name" in frame.columns else frame.head(1)
        )
        province_source = "ne"

    if cities is None:
        cities = adm2
        city_source = "gb"

    if province is None or province.empty:
        candidates = adm1[adm1["shapeName"] == "Jiangsu Province"]
        province = candidates if not candidates.empty else adm1.head(1)
        province_source = "gb"

    note = _admin_note(province_source, city_source, local_label)
    province = province.to_crs("EPSG:4326").copy()
    province["shapeName"] = "Jiangsu Province"
    others = adm1[adm1["shapeName"] != "Jiangsu Province"]
    merged = gpd.GeoDataFrame(
        pd.concat([others, province], ignore_index=True), crs=adm1.crs
    )
    return merged, cities, note


# --------------------------------------------------------------- terrain tiles


def lonlat_to_pixel(lon: float, lat: float, zoom: int) -> tuple[float, float]:
    n = 256 * (2**zoom)
    x = (lon + 180.0) / 360.0 * n
    y = (1.0 - math.log(math.tan(math.radians(lat)) + 1 / math.cos(math.radians(lat)))
         / math.pi) / 2.0 * n
    return x, y


def fetch_tile(job: tuple[int, int, int]) -> None:
    z, x, y = job
    path = TILE_CACHE / str(z) / str(x) / f"{y}.png"
    if path.is_file() and path.stat().st_size > 0:
        return
    path.parent.mkdir(parents=True, exist_ok=True)
    url = f"https://s3.amazonaws.com/elevation-tiles-prod/terrarium/{z}/{x}/{y}.png"
    urllib.request.urlretrieve(url, path)


def load_dem(bbox: tuple[float, float, float, float], zoom: int) -> tuple[np.ndarray, int, int]:
    west, south, east, north = bbox
    x0, y0 = lonlat_to_pixel(west, north, zoom)
    x1, y1 = lonlat_to_pixel(east, south, zoom)
    tx0, tx1 = int(x0 // 256), int(x1 // 256)
    ty0, ty1 = int(y0 // 256), int(y1 // 256)
    jobs = [(zoom, tx, ty) for tx in range(tx0, tx1 + 1) for ty in range(ty0, ty1 + 1)]
    print(f"地形瓦片 z={zoom}: {len(jobs)} 块")
    with ThreadPoolExecutor(max_workers=8) as pool:
        list(pool.map(fetch_tile, jobs))

    from PIL import Image

    width = (tx1 - tx0 + 1) * 256
    height = (ty1 - ty0 + 1) * 256
    mosaic = np.full((height, width), -32768.0, dtype=np.float32)
    for tx in range(tx0, tx1 + 1):
        for ty in range(ty0, ty1 + 1):
            path = TILE_CACHE / str(zoom) / str(tx) / f"{ty}.png"
            with Image.open(path) as img:
                rgb = np.asarray(img.convert("RGB"), dtype=np.float32)
            elev = rgb[:, :, 0] * 256.0 + rgb[:, :, 1] + rgb[:, :, 2] / 256.0 - 32768.0
            dx, dy = (tx - tx0) * 256, (ty - ty0) * 256
            mosaic[dy:dy + 256, dx:dx + 256] = elev
    return mosaic, tx0 * 256, ty0 * 256


def sample_dem(
    bbox: tuple[float, float, float, float],
    crs: CRS,
    nx: int,
    ny: int,
    zoom: int,
) -> tuple[np.ndarray, tuple[float, float, float, float]]:
    mosaic, origin_x, origin_y = load_dem(bbox, zoom)
    transformer = Transformer.from_crs("EPSG:4326", crs, always_xy=True)
    inverse = Transformer.from_crs(crs, "EPSG:4326", always_xy=True)

    # 用地理窗口四角与边中点的投影范围，避免 Albers 下窗口被裁掉
    samples = []
    west, south, east, north = bbox
    for lon in (west, (west + east) / 2, east):
        for lat in (south, (south + north) / 2, north):
            samples.append(transformer.transform(lon, lat))
    xs = [p[0] for p in samples]
    ys = [p[1] for p in samples]
    extent = (min(xs), max(xs), min(ys), max(ys))

    gx = np.linspace(extent[0], extent[1], nx)
    gy = np.linspace(extent[2], extent[3], ny)
    grid_x, grid_y = np.meshgrid(gx, gy)
    lon, lat = inverse.transform(grid_x, grid_y)

    n = 256 * (2**zoom)
    px = (lon + 180.0) / 360.0 * n - origin_x
    py = (1.0 - np.log(np.tan(np.radians(lat)) + 1 / np.cos(np.radians(lat)))
          / np.pi) / 2.0 * n - origin_y

    x0 = np.floor(px).astype(np.int32)
    y0 = np.floor(py).astype(np.int32)
    x1 = np.clip(x0 + 1, 0, mosaic.shape[1] - 1)
    y1 = np.clip(y0 + 1, 0, mosaic.shape[0] - 1)
    x0 = np.clip(x0, 0, mosaic.shape[1] - 1)
    y0 = np.clip(y0, 0, mosaic.shape[0] - 1)

    wx = np.clip(px - x0, 0, 1)
    wy = np.clip(py - y0, 0, 1)
    top = mosaic[y0, x0] * (1 - wx) + mosaic[y0, x1] * wx
    bottom = mosaic[y1, x0] * (1 - wx) + mosaic[y1, x1] * wx
    dem = top * (1 - wy) + bottom * wy
    return dem.astype(np.float32), extent


def render_relief(
    ax,
    dem: np.ndarray,
    extent: tuple[float, float, float, float],
    *,
    vmax: float,
    vert_exag: float,
    cmap: LinearSegmentedColormap,
    sea_color: str,
    land_geom=None,
) -> None:
    ny, nx = dem.shape
    if land_geom is None:
        sea = dem <= 0
    else:
        gx = np.linspace(extent[0], extent[1], nx)
        gy = np.linspace(extent[2], extent[3], ny)
        grid_x, grid_y = np.meshgrid(gx, gy)
        sea = ~contains_xy(land_geom, grid_x, grid_y)
    land = np.where(sea, 0, np.maximum(dem, 0))
    dx = (extent[1] - extent[0]) / max(nx - 1, 1)
    dy = (extent[3] - extent[2]) / max(ny - 1, 1)
    light = LightSource(azdeg=315, altdeg=40)
    rgb = light.shade(
        land,
        cmap=cmap,
        blend_mode="soft",
        vert_exag=vert_exag,
        dx=max(dx, 1.0),
        dy=max(dy, 1.0),
        vmin=0,
        vmax=vmax,
    )
    rgb[sea] = to_rgba(sea_color)
    ax.imshow(rgb, extent=extent, origin="lower", interpolation="bilinear", zorder=0)
    ax.set_xlim(extent[0], extent[1])
    ax.set_ylim(extent[2], extent[3])


# ------------------------------------------------------------------ map styling


def draw_graticule(
    ax, crs: CRS, bbox, step: float, *, color: str = "0.4", size: float = 7.0
) -> None:
    west, south, east, north = bbox
    fwd = Transformer.from_crs("EPSG:4326", crs, always_xy=True)
    lat_samples = np.linspace(south, north, 200)
    lon_samples = np.linspace(west, east, 200)
    decimals = 1 if step < 1 else 0
    halo = [pe.withStroke(linewidth=2.2, foreground="white")]
    for lon in np.arange(math.ceil(west / step) * step, east + 1e-9, step):
        x, y = fwd.transform(np.full_like(lat_samples, lon), lat_samples)
        ax.plot(x, y, color=color, lw=0.35, ls=(0, (4, 4)), alpha=0.55, zorder=8)
        ax.annotate(
            f"{lon:.{decimals}f}°E", (x[0], y[0]), xytext=(0, -4),
            textcoords="offset points", ha="center", va="top", fontsize=size,
            color=color, zorder=9, path_effects=halo,
        )
    for lat in np.arange(math.ceil(south / step) * step, north + 1e-9, step):
        x, y = fwd.transform(lon_samples, np.full_like(lon_samples, lat))
        ax.plot(x, y, color=color, lw=0.35, ls=(0, (4, 4)), alpha=0.55, zorder=8)
        ax.annotate(
            f"{lat:.{decimals}f}°N", (x[0], y[0]), xytext=(-4, 0),
            textcoords="offset points", ha="right", va="center", fontsize=size,
            color=color, zorder=9, path_effects=halo,
        )


def compute_layout(layout: dict, extent, scale_km: float) -> dict:
    """按地图真实宽高比排布：图框不留白，右栏依次放附图/图例/色带，比例尺移出图框。"""
    map_aspect = (extent[1] - extent[0]) / max(extent[3] - extent[2], 1.0)
    map_h = float(layout.get("map_height_in", 9.0))
    map_w = map_h * map_aspect
    left = float(layout.get("left_in", 0.55))
    rail = float(layout.get("rail_in", 2.05))
    top = float(layout.get("top_in", 1.05))
    bottom = float(layout.get("bottom_in", 0.95))
    fig_w = left + map_w + rail
    fig_h = bottom + map_h + top

    def rect(x_in: float, y_in: float, w_in: float, h_in: float) -> list[float]:
        return [x_in / fig_w, y_in / fig_h, w_in / fig_w, h_in / fig_h]

    rail_x = left + map_w + 0.15
    inset_w = float(layout.get("inset_width_in", 1.8))
    ex0, ey0, ex1, ey1 = layout.get("inset_extent", (73.0, 17.0, 136.0, 54.0))
    inset_h = inset_w / ((ex1 - ex0) / (ey1 - ey0))
    inset = rect(rail_x, bottom + map_h - inset_h, inset_w, inset_h)

    legend_h = float(layout.get("legend_height_in", 1.3))
    legend_y = bottom + map_h - inset_h - 0.25 - legend_h
    legend = rect(rail_x, legend_y, inset_w, legend_h)

    cb_w = 0.22
    cb_bottom = bottom + 0.15
    cb_top = legend_y - 0.2
    colorbar = rect(
        rail_x + (inset_w - cb_w) / 2, cb_bottom, cb_w, max(2.0, cb_top - cb_bottom)
    )

    bar_w = scale_km * 1000.0 / (extent[1] - extent[0]) * map_w
    scale = rect(left, bottom - 0.52, bar_w, 0.30)

    return {
        "figsize": (fig_w, fig_h),
        "axes": rect(left, bottom, map_w, map_h),
        "inset": inset,
        "legend": legend,
        "colorbar": colorbar,
        "scale": scale,
        "scale_km": scale_km,
        "title_y": 1 - 0.22 / fig_h,
        "subtitle_y": 1 - 0.55 / fig_h,
    }


def draw_scalebar_fig(fig, rect: list[float], length_km: float) -> None:
    sax = fig.add_axes(rect)
    sax.set_xlim(0, length_km)
    sax.set_ylim(0, 1)
    sax.axis("off")
    half = length_km / 2
    sax.add_patch(Rectangle((0, 0.25), half, 0.32, facecolor="black", edgecolor="black"))
    sax.add_patch(Rectangle((half, 0.25), half, 0.32, facecolor="white",
                            edgecolor="black"))
    sax.text(0, 0.66, "0", fontsize=7, ha="left", va="bottom")
    sax.text(half, 0.66, f"{half:g}", fontsize=7, ha="center", va="bottom")
    sax.text(length_km, 0.66, f"{length_km:g} km", fontsize=7, ha="right", va="bottom")


def draw_numeric_scale(fig, rect: list[float], denominator: float) -> None:
    """数字比例尺：按图幅中心的比例写 1:xxx。"""
    fig.text(
        rect[0], rect[1] - 0.30 / fig.get_figheight(),
        f"比例尺 1:{int(denominator):,}",
        fontsize=6.6, color="0.25", ha="left", va="top",
    )


def draw_rail_legend(fig, rect: list[float], handles: list) -> None:
    lax = fig.add_axes(rect)
    lax.axis("off")
    lax.legend(handles=handles, loc="upper left", fontsize=7.2, frameon=True,
               framealpha=0.95, borderpad=0.6, labelspacing=0.45,
               title="图例", title_fontsize=7.8)


def draw_north_arrow(ax) -> None:
    x0, x1 = ax.get_xlim()
    y0, y1 = ax.get_ylim()
    x, y = x0 + (x1 - x0) * 0.955, y0 + (y1 - y0) * 0.90
    dy = (y1 - y0) * 0.055
    ax.annotate("N", xy=(x, y + dy), xytext=(x, y), ha="center", va="center",
                fontsize=11, fontweight="bold", zorder=21,
                arrowprops=dict(arrowstyle="-|>", color="black", lw=1.2))


def add_colorbar(
    fig,
    rect: list[float],
    vmax: float,
    ticks: list[float],
    label: str,
    cmap: LinearSegmentedColormap,
    *,
    orientation: str = "vertical",
) -> None:
    cax = fig.add_axes(rect)
    sm = plt.cm.ScalarMappable(norm=Normalize(0, vmax), cmap=cmap)
    cb = fig.colorbar(sm, cax=cax, orientation=orientation, ticks=ticks)
    cb.ax.tick_params(labelsize=7, pad=2, length=2)
    cb.set_label(label, fontsize=7.5, labelpad=5)
    cb.outline.set_linewidth(0.4)


def add_source_note(fig, text: str) -> None:
    fig.text(0.04, 0.012, text, fontsize=6.4, color="0.35", ha="left", va="bottom",
             wrap=True)


REVIEW_NUMBER_REGIONS = frozenset({"jiangsu", "tibetan", "shandong"})


def _review_number_required(config: dict, region: str) -> bool:
    """中国国界图件必须标注审图号；新增区域用 layout.<region>.review_number_required 声明。"""
    if region in REVIEW_NUMBER_REGIONS:
        return True
    layout = config.get("layout", {}).get(region, {})
    return isinstance(layout, dict) and layout.get("review_number_required") is True


def resolve_review_number(config: dict, region: str) -> str | None:
    """按 CLI > 区域映射 > 版式 > 全局的顺序取审图号；非中国图件不适用。"""
    if not _review_number_required(config, region):
        return None
    override = config.get("_review_number_override")
    if override is not None:
        text = str(override).strip()
        return text or None
    value = None
    per_region = config.get("review_numbers")
    if isinstance(per_region, dict):
        value = per_region.get(region)
    if value is None:
        layout = config.get("layout", {}).get(region, {})
        if isinstance(layout, dict):
            value = layout.get("review_number")
    if value is None:
        value = config.get("review_number")
    if value is None:
        return None
    text = str(value).strip()
    return text or None


def draw_review_number(fig, config: dict, region: str) -> None:
    """中国国界图件缺少审图号时失败关闭；显式关闭图层时不绘制。"""
    if not config.get("elements", {}).get("review_number", True):
        return
    value = resolve_review_number(config, region)
    if value:
        fig.text(0.985, 0.012, f"审图号：{value}", fontsize=7.2,
                 color="0.2", ha="right", va="bottom")
        return
    if _review_number_required(config, region):
        raise ValueError(
            f"区域 {region!r} 使用中国国界，公开前必须提供审图号："
            "使用 --review-number 或样式文件 review_numbers.<region>"
        )


def style_axes(ax) -> None:
    ax.set_xticks([])
    ax.set_yticks([])
    ax.set_xlabel("")
    ax.set_ylabel("")
    for spine in ax.spines.values():
        spine.set_linewidth(0.6)
        spine.set_color("0.4")


def label_text(ax, x, y, text, *, size=8, color="black", weight="normal",
               style="normal", ha="center", va="center", rotation=0,
               alpha=1.0, zorder=15):
    return ax.text(x, y, text, fontsize=size, color=color, fontweight=weight,
                   fontstyle=style, ha=ha, va=va, rotation=rotation, alpha=alpha,
                   path_effects=TEXT_STROKE, zorder=zorder)


def bbox_extent(bbox: tuple[float, float, float, float], crs: CRS):
    west, south, east, north = bbox
    fwd = Transformer.from_crs("EPSG:4326", crs, always_xy=True)
    xs, ys = [], []
    for lon in (west, (west + east) / 2, east):
        for lat in (south, (south + north) / 2, north):
            x, y = fwd.transform(lon, lat)
            xs.append(x)
            ys.append(y)
    return (min(xs), max(xs), min(ys), max(ys))


def _to_4326(frame: gpd.GeoDataFrame) -> gpd.GeoDataFrame:
    if frame.crs is not None and frame.crs.to_epsg() != 4326:
        return frame.to_crs("EPSG:4326")
    return frame


def draw_inset_overview(
    fig,
    rect: list[float],
    *,
    bbox: tuple[float, float, float, float],
    highlight: gpd.GeoDataFrame,
    context: gpd.GeoDataFrame,
    countries: gpd.GeoDataFrame,
    colors: dict,
    extent: tuple[float, float, float, float] | None = None,
    label: str = "位置示意图",
    china: dict | None = None,
    south_sea: bool = False,
) -> None:
    """缩略附图：国界/省界作底，突出主图区域，并用虚线框标出主图范围。

    ``china`` 为中国国界数据（ensure_china_admin 返回值）时，中国轮廓用它
    绘制（完整含藏南），Natural Earth 只画邻国并裁掉与中国重叠的部分；
    ``south_sea`` 另在右下角加"南海诸岛"附图。
    """
    extent = tuple(extent or (73.0, 17.0, 136.0, 54.0))
    iax = fig.add_axes(rect, zorder=30)
    iax.set_facecolor("white")
    window = box(*extent)

    if china is not None:
        china_geom = china["country_geom"]
        others = countries
        if "ADMIN" in others.columns:
            others = others[others["ADMIN"] != "China"]
        others = others[others.intersects(window)]
        if not others.empty:
            neighbour = others.to_crs("EPSG:4326").union_all().difference(china_geom)
            gpd.GeoSeries([neighbour], crs="EPSG:4326").clip(window).plot(
                ax=iax, facecolor="#f3f3f1", edgecolor="#c9c9c9", linewidth=0.3,
                zorder=1,
            )
        gpd.GeoSeries([china_geom], crs="EPSG:4326").clip(window).plot(
            ax=iax, facecolor="#f3f3f1", edgecolor=colors["border"], linewidth=0.9,
            zorder=1.5,
        )
        if context is not None and not context.empty:
            context[context.intersects(window)].boundary.plot(
                ax=iax, color="#a0a0a0", linewidth=0.3, zorder=2
            )
    else:
        nearby = countries[countries.intersects(window)]
        if not nearby.empty:
            nearby.clip(window).plot(
                ax=iax, facecolor="#f3f3f1", edgecolor="#c9c9c9", linewidth=0.3, zorder=1
            )
        provinces = context[context.intersects(window)]
        if not provinces.empty:
            provinces.boundary.plot(ax=iax, color="#a0a0a0", linewidth=0.35, zorder=2)
    _to_4326(highlight).plot(
        ax=iax, facecolor=colors["region"], edgecolor=colors["region"],
        alpha=0.45, linewidth=1.6, zorder=3,
    )
    iax.add_patch(
        Rectangle(
            (bbox[0], bbox[1]), bbox[2] - bbox[0], bbox[3] - bbox[1],
            fill=False, edgecolor="#1f1f1f", linewidth=1.0,
            linestyle=(0, (3, 2)), zorder=4,
        )
    )
    if south_sea and china is not None and china.get("nine_dash") is not None:
        sax = iax.inset_axes([0.60, 0.01, 0.38, 0.56], zorder=6)
        sax.set_facecolor("white")
        s_window = box(106.0, 2.0, 125.0, 24.0)
        gpd.GeoSeries([china["country_geom"]], crs="EPSG:4326").clip(s_window).plot(
            ax=sax, facecolor="#f3f3f1", edgecolor=colors["border"], linewidth=0.6,
            zorder=1,
        )
        china["nine_dash"].clip(s_window).boundary.plot(
            ax=sax, color=colors["border"], linewidth=0.8, zorder=2
        )
        sax.set_xlim(106.0, 125.0)
        sax.set_ylim(2.0, 24.0)
        sax.set_aspect("equal", adjustable="box")
        sax.set_xticks([])
        sax.set_yticks([])
        sax.set_xlabel("")
        sax.set_ylabel("")
        for spine in sax.spines.values():
            spine.set_linewidth(0.5)
            spine.set_color("0.35")
        sax.text(
            0.5, 0.04, "南海诸岛", transform=sax.transAxes, fontsize=5.6,
            ha="center", va="bottom", color="#333333", zorder=5,
        )
    iax.set_xlim(extent[0], extent[2])
    iax.set_ylim(extent[1], extent[3])
    iax.set_aspect("equal", adjustable="box")
    iax.set_xticks([])
    iax.set_yticks([])
    iax.set_xlabel("")
    iax.set_ylabel("")
    for spine in iax.spines.values():
        spine.set_linewidth(0.6)
        spine.set_color("0.35")
    iax.text(
        0.035, 0.965, label, transform=iax.transAxes, fontsize=7, color="#333333",
        ha="left", va="top", zorder=5,
        bbox={"boxstyle": "round,pad=0.18", "facecolor": "white",
              "edgecolor": "none", "alpha": 0.75},
    )


def draw_overlays(ax, crs: CRS, overlays: list[dict], colors: dict) -> list:
    """按样式文件叠加自定义边界；返回图例句柄。"""
    handles = []
    for spec in overlays:
        path = Path(spec["path"])
        if not path.is_file():
            raise SystemExit(f"叠加边界文件不存在：{path}")
        frame = gpd.read_file(path)
        if frame.crs is not None and crs is not None:
            frame = frame.to_crs(crs)
        color = spec.get("color", colors["region"])
        linewidth = float(spec.get("linewidth", 1.4))
        linestyle = spec.get("linestyle", "-")
        frame.plot(
            ax=ax,
            facecolor=spec.get("facecolor", "none"),
            edgecolor=color,
            linewidth=linewidth,
            linestyle=linestyle,
            zorder=float(spec.get("zorder", 10)),
        )
        if spec.get("label"):
            handles.append(
                Line2D([0], [0], color=color, lw=linewidth, ls=linestyle,
                       label=spec["label"])
            )
    return handles


def draw_extra_labels(ax, crs: CRS, labels: list[dict], colors: dict) -> None:
    fwd = Transformer.from_crs("EPSG:4326", crs, always_xy=True)
    for spec in labels:
        px, py = fwd.transform(float(spec["lon"]), float(spec["lat"]))
        label_text(
            ax, px, py, spec["text"],
            size=float(spec.get("size", 8.5)),
            color=spec.get("color", colors["text"]),
            weight=spec.get("weight", "normal"),
            style=spec.get("style", "normal"),
            rotation=float(spec.get("rotation", 0)),
        )


def draw_physical_labels(ax, crs: CRS, labels, colors: dict) -> None:
    fwd = Transformer.from_crs("EPSG:4326", crs, always_xy=True)
    for name, lon, lat, rotation, kind in labels:
        px, py = fwd.transform(float(lon), float(lat))
        if kind == "mountain":
            color, size = colors["mountain"], 8.2
        else:
            color, size = "#6f6a52", 9.0
        label_text(ax, px, py, name, size=size, color=color, style="italic",
                   rotation=rotation, alpha=0.9, zorder=11)


def draw_water_labels(
    ax, crs: CRS, labels, colors: dict, *, avoid_points=()
) -> None:
    """河流注记：在锚点附近试放，避开已有文字与城市点位。"""
    fwd = Transformer.from_crs("EPSG:4326", crs, always_xy=True)
    fig = ax.figure
    renderer = None
    ax_bbox = None
    obstacles: list[Bbox] = []
    if hasattr(fig.canvas, "get_renderer"):
        fig.canvas.draw()
        renderer = fig.canvas.get_renderer()
        ax_bbox = ax.get_window_extent(renderer=renderer)
        obstacles = [
            artist.get_window_extent(renderer=renderer).expanded(1.08, 1.20)
            for artist in ax.texts
            if artist.get_text()
        ]
        for px, py in avoid_points:
            dx, dy = ax.transData.transform((px, py))
            obstacles.append(
                Bbox.from_extents(dx - 6, dy - 6, dx + 6, dy + 6)
            )
    offsets = [(0, 0)]
    for gap in (9, 16):
        offsets.extend(
            [
                (0, gap), (0, -gap), (gap, 0), (-gap, 0),
                (gap, gap), (-gap, gap), (gap, -gap), (-gap, -gap),
            ]
        )
    for name, lon, lat, rotation in labels:
        px, py = fwd.transform(float(lon), float(lat))
        if renderer is None:
            label_text(ax, px, py, name, size=8.4, color=colors["river"],
                       style="italic", rotation=rotation, alpha=0.95, zorder=12)
            continue
        best: tuple[float, object, Bbox] | None = None
        for dx, dy in offsets:
            artist = ax.annotate(
                name, (px, py), xytext=(dx, dy), textcoords="offset points",
                fontsize=8.4, color=colors["river"], fontstyle="italic",
                rotation=rotation, ha="center", va="center", alpha=0.95,
                path_effects=TEXT_STROKE, zorder=12,
            )
            box = artist.get_window_extent(renderer=renderer).expanded(1.08, 1.20)
            inside = (
                ax_bbox.x0 <= box.x0 and box.x1 <= ax_bbox.x1
                and ax_bbox.y0 <= box.y0 and box.y1 <= ax_bbox.y1
            )
            overlap = sum(_overlap_area(box, other) for other in obstacles)
            score = overlap + (0.0 if inside else 1e9)
            if not obstacles or score == 0.0:
                if best is not None:
                    best[1].remove()
                best = (score, artist, box)
                break
            if best is None or score < best[0]:
                if best is not None:
                    best[1].remove()
                best = (score, artist, box)
            else:
                artist.remove()
        if best is not None:
            obstacles.append(best[2])


def draw_context_labels(ax, crs: CRS, labels, colors: dict) -> None:
    fwd = Transformer.from_crs("EPSG:4326", crs, always_xy=True)
    for name, lon, lat, kind in labels:
        px, py = fwd.transform(float(lon), float(lat))
        if kind == "sea":
            label_text(ax, px, py, name, size=12, color=colors["coast"],
                       style="italic", alpha=0.75, zorder=9)
        else:
            label_text(ax, px, py, name, size=9.2, color=colors["admin"],
                       alpha=0.8, zorder=9)


def draw_admin_labels(ax, crs: CRS, labels, colors: dict, *, size: float = 7.0) -> None:
    """行政区名称标注：州名/省名，画在官方 label point 上。"""
    fwd = Transformer.from_crs("EPSG:4326", crs, always_xy=True)
    for name, lon, lat in labels:
        px, py = fwd.transform(float(lon), float(lat))
        label_text(ax, px, py, name, size=size, color=colors["subtitle"],
                   weight="bold", alpha=0.9, zorder=10)


def normalize_label(value: object) -> str:
    text = str(value or "").strip()
    for suffix in ("特别行政区", "自治区", "自治州", "自治县", "市", "省", "县", "区"):
        if text.endswith(suffix) and len(text) > len(suffix):
            return text[: -len(suffix)]
    return text


def clip_to_region(
    frame: gpd.GeoDataFrame,
    region_geom,
    *,
    buffer_m: float = 0.0,
) -> gpd.GeoDataFrame:
    """把线/面图层裁到区域范围内。

    水文图层若只按相交筛选而不裁剪，河流会一直画到图幅边缘，在省界处
    形成与行政边界平行、竞争的“第二套边界线”。统一在这里裁剪，保证
    江苏图与青藏高原图遵循同一规则。
    """
    if frame.empty:
        return frame
    clip_geom = region_geom.buffer(buffer_m) if buffer_m else region_geom
    geoms = frame.geometry
    if not geoms.is_valid.all():
        geoms = geoms.apply(make_valid)
    clipped = geoms.intersection(clip_geom)
    if frame.geometry.geom_type.str.contains("Polygon").any():
        allowed = {"Polygon", "MultiPolygon"}
    else:
        allowed = {"LineString", "MultiLineString"}
    keep = (~clipped.is_empty) & clipped.geom_type.isin(allowed)
    result = frame.loc[keep].copy()
    result["geometry"] = clipped.loc[keep].values
    return gpd.GeoDataFrame(result, geometry="geometry", crs=frame.crs)


def resolve_city_anchors(
    adm2: gpd.GeoDataFrame,
    cities: list[tuple[str, float, float]],
    crs: CRS,
) -> list[tuple[str, float, float]]:
    """用官方地级市面校正城市点位；无匹配时回退到配置坐标。"""
    fwd = Transformer.from_crs("EPSG:4326", crs, always_xy=True)
    frame = adm2.to_crs(crs) if adm2 is not None and not adm2.empty else None
    name_col = next(
        (
            column
            for column in ("name", "NAME", "NAME_ZH", "shapeName")
            if frame is not None and column in frame.columns
        ),
        None,
    )
    anchors: list[tuple[str, float, float]] = []
    for name, lon, lat in cities:
        px, py = (float(value) for value in fwd.transform(float(lon), float(lat)))
        if name_col is not None:
            target = normalize_label(name)
            matched = frame[
                frame[name_col].astype(str).map(normalize_label) == target
            ]
            if not matched.empty:
                poly = unary_union(matched.geometry.tolist())
                if poly.is_empty:
                    anchors.append((name, px, py))
                    continue
                if not poly.is_valid:
                    poly = make_valid(poly)
                point = Point(px, py)
                if not poly.contains(point):
                    inner = poly.buffer(-500.0)
                    if inner.is_empty:
                        inner = poly
                    snapped = nearest_points(inner, point)[0]
                    px, py = snapped.x, snapped.y
        anchors.append((name, px, py))
    return anchors


def _overlap_area(a: Bbox, b: Bbox) -> float:
    width = min(a.x1, b.x1) - max(a.x0, b.x0)
    height = min(a.y1, b.y1) - max(a.y0, b.y0)
    return max(width, 0.0) * max(height, 0.0)


def _iter_lines(geometry):
    if geometry is None or geometry.is_empty:
        return
    if geometry.geom_type == "LineString":
        yield geometry
    elif hasattr(geometry, "geoms"):
        for part in geometry.geoms:
            yield from _iter_lines(part)


def _line_obstacle_boxes(ax, geometries) -> list[Bbox]:
    boxes: list[Bbox] = []
    for geometry in geometries or []:
        for line in _iter_lines(geometry):
            coords = list(line.coords)
            for (x1, y1), (x2, y2) in zip(coords, coords[1:], strict=False):
                px1, py1 = ax.transData.transform((x1, y1))
                px2, py2 = ax.transData.transform((x2, y2))
                boxes.append(
                    Bbox.from_extents(
                        min(px1, px2) - 2,
                        min(py1, py2) - 2,
                        max(px1, px2) + 2,
                        max(py1, py2) + 2,
                    )
                )
    return boxes


def draw_city_labels(
    ax,
    fig,
    city_xy: list[tuple[str, float, float]],
    *,
    colors: dict,
    fontsize: float | list[float],
    gap_pt: float = 4.0,
    line_obstacles=None,
) -> None:
    """在点旁自动选位：先保证不与已放置标注、城市点重叠，再贴边。

    手工 dx/dy 偏移在密集区会彼此压盖，也会把标注推离点位；这里按
    八方向、两级距离逐个试放，取第一个可放位置，放不下时取重叠最小者。
    ``fontsize`` 可传入与 ``city_xy`` 等长的列表，用于城镇分级。
    """
    if not city_xy:
        return

    def _size(index: int) -> float:
        if isinstance(fontsize, (list, tuple)):
            return float(fontsize[index])
        return float(fontsize)

    fig.canvas.draw()
    if not hasattr(fig.canvas, "get_renderer"):
        for index, (name, px, py) in enumerate(city_xy):
            ax.annotate(
                name, (px, py), xytext=(gap_pt, gap_pt),
                textcoords="offset points", fontsize=_size(index),
                fontweight="bold", ha="left", va="center",
                color=colors["text"], path_effects=TEXT_STROKE, zorder=15,
            )
        return
    renderer = fig.canvas.get_renderer()
    ax_bbox = ax.get_window_extent(renderer=renderer)
    marker_px = 0.6 * 4.6 * fig.dpi / 72.0
    occupied: list[Bbox] = []
    for _, px, py in city_xy:
        dx, dy = ax.transData.transform((px, py))
        occupied.append(
            Bbox.from_extents(dx - marker_px, dy - marker_px,
                              dx + marker_px, dy + marker_px)
        )
    obstacles = occupied + _line_obstacle_boxes(ax, line_obstacles)
    # 已绘制的地貌/水系/湖泊注记也算障碍，避免城市名压上去。
    obstacles += [
        artist.get_window_extent(renderer=renderer)
        for artist in ax.texts
        if artist.get_text()
    ]
    candidates: list[tuple[float, float, str, str]] = []
    for gap in (gap_pt, gap_pt * 2.4, gap_pt * 4.0, gap_pt * 6.0):
        candidates.extend(
            [
                (0, gap, "center", "bottom"),
                (gap, 0, "left", "center"),
                (-gap, 0, "right", "center"),
                (0, -gap, "center", "top"),
                (gap, gap, "left", "bottom"),
                (-gap, gap, "right", "bottom"),
                (gap, -gap, "left", "top"),
                (-gap, -gap, "right", "top"),
            ]
        )
    for index, (name, px, py) in enumerate(city_xy):
        chosen: Bbox | None = None
        for dx, dy, ha, va in candidates:
            text = ax.annotate(
                name, (px, py), xytext=(dx, dy), textcoords="offset points",
                fontsize=_size(index), fontweight="bold", ha=ha, va=va,
                color=colors["text"], path_effects=TEXT_STROKE, zorder=15,
            )
            box = text.get_window_extent(renderer=renderer).expanded(1.10, 1.22)
            inside = (
                ax_bbox.x0 <= box.x0 and box.x1 <= ax_bbox.x1
                and ax_bbox.y0 <= box.y0 and box.y1 <= ax_bbox.y1
            )
            if inside and not any(box.overlaps(other) for other in obstacles):
                chosen = box
                obstacles.append(box)
                break
            text.remove()
        if chosen is None:
            best: tuple[float, object, Bbox] | None = None
            for dx, dy, ha, va in candidates:
                text = ax.annotate(
                    name, (px, py), xytext=(dx, dy), textcoords="offset points",
                    fontsize=_size(index), fontweight="bold", ha=ha, va=va,
                    color=colors["text"], path_effects=TEXT_STROKE, zorder=15,
                )
                box = text.get_window_extent(renderer=renderer).expanded(1.10, 1.22)
                overlap = sum(_overlap_area(box, other) for other in obstacles)
                if not (
                    ax_bbox.x0 <= box.x0 and box.x1 <= ax_bbox.x1
                    and ax_bbox.y0 <= box.y0 and box.y1 <= ax_bbox.y1
                ):
                    overlap += 1e9
                if best is None or overlap < best[0]:
                    if best is not None:
                        best[1].remove()
                    best = (overlap, text, box)
                else:
                    text.remove()
            if best is not None:
                obstacles.append(best[2])


# -------------------------------------------------------------------- 江苏图


def render_jiangsu(
    adm1: gpd.GeoDataFrame,
    adm2: gpd.GeoDataFrame,
    countries: gpd.GeoDataFrame,
    *,
    zoom: int,
    config: dict,
) -> Path:
    colors = config["_colors"]
    cmap = config["_cmap"]
    # 江苏最高约 625 m；色带上端改为浅灰，避免邻省 >800 m 山地成纯白块。
    js_cmap = LinearSegmentedColormap.from_list(
        "terrain-jiangsu",
        [*cmap(np.linspace(0.0, 1.0, 13))[:-1], to_rgba("#e9e6e1")],
    )
    on = config["elements"]
    layout = config["layout"]["jiangsu"]
    labels_cfg = config["labels"].get("jiangsu", {})
    layers_cfg = config["layers"].get("jiangsu", {})

    crs = CRS.from_proj4(
        "+proj=aea +lat_1=31 +lat_2=34.5 +lat_0=32.8 +lon_0=119 +datum=WGS84 +units=m +no_defs"
    )
    js_src = adm1[adm1["shapeName"] == "Jiangsu Province"]
    js = js_src.to_crs(crs)
    js_geom = unary_union(js.geometry.tolist())
    bbox = tuple(float(v) for v in layers_cfg.get("bbox", (116.15, 30.48, 122.15, 35.55)))
    extent = bbox_extent(bbox, crs)
    dem = None
    land_union = None
    if on.get("relief", True):
        dem, extent = sample_dem(bbox, crs, nx=2600, ny=2050, zoom=zoom)
        # 陆地掩膜并入官方省界：Natural Earth 海岸线略向内陆，若只用它，
        # 官方面与 NE 海岸之间会出现一条被误判为海面的浅蓝窄带。
        land_union = countries.to_crs(crs).clip(
            box(extent[0], extent[2], extent[1], extent[3])
        ).union_all().union(js_geom)

    framed = compute_layout(layout, extent, float(layers_cfg.get("scale_km", 100)))
    fig = plt.figure(figsize=framed["figsize"], dpi=220)
    ax = fig.add_axes(framed["axes"])
    ax.set_facecolor(colors["sea"] if dem is not None else "white")
    if dem is not None:
        render_relief(
            ax, dem, extent, vmax=800, vert_exag=3.0,
            cmap=js_cmap, sea_color=colors["sea"], land_geom=land_union,
        )
    else:
        ax.set_xlim(extent[0], extent[1])
        ax.set_ylim(extent[2], extent[3])

    handles = []
    yangtze = None
    huai = None
    if layers_cfg.get("outside_fade", False):
        # 遮罩边界必须与被强调的官方省界同源；混用其他来源的陆地边界，
        # 会在海岸和省界处留下一条错位的浅色渐隐带。
        outside = box(extent[0], extent[2], extent[1], extent[3]).difference(js_geom)
        gpd.GeoSeries([outside], crs=crs).plot(
            ax=ax, facecolor="white", alpha=0.40, edgecolor="none", zorder=2
        )

    if on.get("admin1", True):
        # geoBoundaries 粗版省界与天地图官方省界偏移中位约 8 km、最大约 80 km；
        # 用 50 km 缓冲清除近界残线，避免出现与红色官方省界平行的“第二条省界”。
        # 代价是部分合法邻省界也被裁掉；邻省界仅作背景，优先保证主线正确。
        others = adm1[adm1["shapeName"] != "Jiangsu Province"].to_crs(crs)
        land_mask = countries.to_crs(crs).clip(
            box(extent[0], extent[2], extent[1], extent[3])
        ).union_all()
        context_mask = (
            box(extent[0], extent[2], extent[1], extent[3])
            .intersection(land_mask)
            .difference(js_geom.buffer(50000.0))
        )
        others.boundary.intersection(context_mask).plot(
            ax=ax, color=colors["country"], linewidth=0.5, alpha=0.55, zorder=2.1
        )
        handles.append(
            Line2D([0], [0], color=colors["country"], lw=0.5, label="邻省界")
        )

    if on.get("admin2", True):
        counties = adm2.to_crs(crs)
        counties = counties[counties.representative_point().within(js_geom)]
        # 市界只保留省内段，避免与省界（含海岸线）重叠成双线。
        counties.boundary.intersection(js_geom.buffer(-400.0)).plot(
            ax=ax, color=colors["admin"], linewidth=0.32, alpha=0.7, zorder=3
        )
        handles.append(
            Line2D(
                [0], [0], color=colors["admin"], lw=0.4,
                label=labels_cfg.get("admin2_label", "地级市界"),
            )
        )

    if on.get("rivers", True):
        width_spec = layers_cfg.get(
            "river_widths", {"1": 1.45, "7": 0.65, "8": 0.5, "9": 0.4}
        )
        rivers = ne_layer("rivers").to_crs(crs)
        rivers = rivers[rivers["scalerank"].isin([int(k) for k in width_spec])]
        yangtze = load_osm_yangtze()
        if yangtze is not None:
            yangtze = clip_to_region(yangtze.to_crs(crs), js_geom)
            if yangtze.empty:
                yangtze = None
        # 裁到省界，河流不再伸入海面/邻省形成“第二条边界线”。
        rivers = clip_to_region(rivers, js_geom)
        if yangtze is not None:
            # NE 的长江要素止于镇江，下游由 OSM 补齐；避免同一条河画两遍。
            rivers = rivers[rivers["name"] != "Yangtze"]
        for rank, lw in sorted((int(k), float(v)) for k, v in width_spec.items()):
            subset = rivers[rivers["scalerank"] == rank]
            if not subset.empty:
                subset.plot(ax=ax, color=colors["river"], linewidth=lw, zorder=5)
        if yangtze is not None:
            yangtze.plot(ax=ax, color=colors["river"], linewidth=1.45, zorder=5)
        huai = load_osm_huai()
        if huai is not None:
            huai = clip_to_region(huai.to_crs(crs), js_geom)
            if huai.empty:
                huai = None
            else:
                huai.plot(ax=ax, color=colors["river"], linewidth=1.2, zorder=5)
        handles.append(Line2D([0], [0], color=colors["river"], lw=1.4, label="主要河流"))

    lakes = None
    if on.get("lakes", True):
        min_area = float(layers_cfg.get("lake_min_area_m2", 3e6))
        lakes = ne_layer("lakes").to_crs(crs)
        lakes = lakes[lakes.geometry.area > min_area].sort_values("scalerank")
        lakes = clip_to_region(lakes, js_geom)
        lakes.plot(ax=ax, facecolor=colors["lake"], edgecolor=colors["lake_edge"],
                   linewidth=0.5, zorder=4)
        handles.append(
            Patch(facecolor=colors["lake"], edgecolor=colors["lake_edge"], label="湖泊")
        )

    if on.get("region_boundary", True):
        js.boundary.plot(ax=ax, color=colors["region"], linewidth=2.0, zorder=6)
        handles.insert(0, Line2D([0], [0], color=colors["region"], lw=2.0, label="省界"))

    if on.get("physical_labels", True):
        draw_physical_labels(
            ax, crs, labels_cfg.get("physical", JS_PHYSICAL_LABELS), colors
        )
        handles.append(
            Line2D(
                [0], [0], marker="^", linestyle="none",
                markerfacecolor=colors["mountain"],
                markeredgecolor=colors["mountain"], markersize=6,
                label="平原 / 山脉",
            )
        )
    if on.get("water_labels", True):
        water_labels = list(labels_cfg.get("water", JS_WATER_LABELS))
        hidden = {
            name for name, frame in (("长江", yangtze), ("淮河", huai)) if frame is None
        }
        if hidden:
            water_labels = [item for item in water_labels if item[0] not in hidden]
        draw_water_labels(ax, crs, water_labels, colors)
    if on.get("context_labels", True):
        draw_context_labels(
            ax, crs, labels_cfg.get("context", JS_CONTEXT_LABELS), colors
        )
        handles.append(Patch(facecolor=colors["sea"], edgecolor="none", label="海域"))

    city_labels: list[tuple[str, float, float]] = []
    cities = labels_cfg.get("cities", JS_CITIES)
    if on.get("cities", True):
        city_labels = resolve_city_anchors(adm2, cities, crs)
        for _name, px, py in city_labels:
            ax.plot(px, py, marker="o", ms=4.6, mfc=colors["city_fill"],
                    mec=colors["city_edge"], mew=1.1, zorder=7)
        handles.append(Line2D([0], [0], marker="o", color="none",
                              mfc=colors["city_fill"], mec=colors["city_edge"],
                              ms=5, label="地级市"))

    if on.get("lake_labels", True) and lakes is not None:
        lake_labels = labels_cfg.get("lake_labels", JS_LAKE_LABELS)
        for _, row in lakes.iterrows():
            zh = row.get("name_zh")
            if row.geometry.area < 2e7:
                # 省界内只剩很窄的湖汊时不标注，避免文字悬空在省界外。
                continue
            if isinstance(zh, str) and zh in lake_labels:
                point = row.geometry.representative_point()
                dx, dy = lake_labels[zh]
                ax.annotate(zh, (point.x, point.y), xytext=(dx, dy),
                            textcoords="offset points", fontsize=7.2,
                            color=colors["lake_edge"], fontstyle="italic",
                            ha="center", va="center", path_effects=TEXT_STROKE,
                            zorder=15)

    if on.get("relief", True):
        handles.append(Patch(facecolor=js_cmap(0.35), label="地形晕渲（0–800 m）"))

    handles.extend(draw_overlays(ax, crs, config["layers"].get("overlays", []), colors))
    draw_extra_labels(ax, crs, labels_cfg.get("extra", []), colors)

    ax.set_aspect("equal", adjustable="box")
    ax.set_xlim(extent[0], extent[1])
    ax.set_ylim(extent[2], extent[3])
    style_axes(ax)
    if on.get("city_labels", True):
        draw_city_labels(
            ax, fig, city_labels, colors=colors, fontsize=9,
            line_obstacles=list(yangtze.geometry) if yangtze is not None else None,
        )
    if on.get("graticule", True):
        draw_graticule(ax, crs, bbox, float(config["graticule"]["jiangsu"]),
                       color=colors["graticule"])
    if on.get("scale_bar", True):
        draw_scalebar_fig(fig, framed["scale"], framed["scale_km"])
    if on.get("north_arrow", True):
        draw_north_arrow(ax)

    if on.get("legend", True) and handles:
        draw_rail_legend(fig, framed["legend"], handles)

    if on.get("title", True):
        fig.text(framed["axes"][0], framed["title_y"],
                 layout.get("title", "江苏省多要素地图"),
                 fontsize=19, fontweight="bold", color=colors["text"],
                 ha="left", va="top")
        fig.text(framed["axes"][0], framed["subtitle_y"], layout.get(
                     "subtitle",
                     "地形 · 水系 · 行政边界 · 城镇体系   |   "
                     "Jiangsu Province, Multi-element Map"),
                 fontsize=9.5, color=colors["subtitle"], ha="left", va="top")

    if on.get("colorbar", True) and on.get("relief", True):
        add_colorbar(fig, framed["colorbar"], 800,
                     [0, 100, 200, 400, 600, 800], "高程 / m", js_cmap)

    if on.get("inset", True):
        draw_inset_overview(
            fig, framed["inset"], bbox=bbox, highlight=js_src, context=adm1,
            countries=countries, colors=colors,
            extent=layout.get("inset_extent"),
        )

    osm_names = [
        name
        for name, frame in (("长江", yangtze), ("淮河", huai))
        if frame is not None
    ]
    config["_used_osm_water"] = bool(osm_names)

    if on.get("source_note", True):
        admin_note = config.get("_admin_source_note") or (
            "边界：geoBoundaries CHN ADM1/ADM2（PDDL / Public Domain，经 geoboundary 获取）"
        )
        osm_note = (
            f"{'、'.join(osm_names)}：{OSM_ATTRIBUTION}；" if osm_names else ""
        )
        add_source_note(
            fig,
            f"{admin_note}；"
            "水系：Natural Earth 10m（Public Domain）；"
            "城镇坐标：内置并经地级市面校正；"
            "邻省界：geoBoundaries CHN ADM1（PDDL / Public Domain）；"
            f"{osm_note}\n"
            "地形：AWS elevation-tiles-prod terrarium（SRTM/ETOPO/NED 衍生）。"
            f" 制图：{datetime.now(UTC):%Y-%m-%d}，Albers 等积投影；"
            f"配色：{config['palette']}。"
        )

    draw_review_number(fig, config, "jiangsu")

    OUT.mkdir(parents=True, exist_ok=True)
    path = OUT / layout.get("output", "jiangsu_multielement.png")
    fig.savefig(path, dpi=220, facecolor="white")
    plt.close(fig)
    return path


# ---------------------------------------------------------------- 青藏高原图


def render_tibetan(
    china: dict,
    countries: gpd.GeoDataFrame,
    plateau: gpd.GeoDataFrame,
    *,
    zoom: int,
    config: dict,
) -> Path:
    colors = config["_colors"]
    cmap = config["_cmap"]
    on = config["elements"]
    layout = config["layout"]["tibetan"]
    labels_cfg = config["labels"].get("tibetan", {})
    layers_cfg = config["layers"].get("tibetan", {})

    crs = CRS.from_proj4(
        "+proj=aea +lat_1=27 +lat_2=38 +lat_0=32.5 +lon_0=87 "
        "+ellps=GRS80 +towgs84=0,0,0,0,0,0,0 +units=m +no_defs"
    )
    plateau_src = plateau
    plateau_proj = plateau.to_crs(crs)
    plateau_geom = unary_union(plateau_proj.geometry)
    china_geom = china["country_geom"]
    china_geom_proj = gpd.GeoSeries([china_geom], crs="EPSG:4326").to_crs(crs).iloc[0]
    provinces = china["provinces"]
    bbox = tuple(float(v) for v in layers_cfg.get("bbox", (67.0, 24.8, 105.6, 40.7)))
    extent = bbox_extent(bbox, crs)
    dem = None
    land_union = None
    if on.get("relief", True):
        dem, extent = sample_dem(bbox, crs, nx=2600, ny=1900, zoom=zoom)
        land_union = countries.to_crs(crs).clip(
            box(extent[0], extent[2], extent[1], extent[3])
        ).union_all().union(china_geom_proj)

    framed = compute_layout(layout, extent, float(layers_cfg.get("scale_km", 500)))
    fig = plt.figure(figsize=framed["figsize"], dpi=220)
    ax = fig.add_axes(framed["axes"])
    ax.set_facecolor(colors["sea"] if dem is not None else "white")
    if dem is not None:
        render_relief(
            ax, dem, extent, vmax=6500, vert_exag=1.4,
            cmap=cmap, sea_color=colors["sea"], land_geom=land_union,
        )
    else:
        ax.set_xlim(extent[0], extent[1])
        ax.set_ylim(extent[2], extent[3])

    handles = []
    if on.get("contours", True) and dem is not None:
        gx = np.linspace(extent[0], extent[1], dem.shape[1])
        gy = np.linspace(extent[2], extent[3], dem.shape[0])
        levels = np.arange(1000.0, 6501.0, 1000.0)
        cs = ax.contour(
            gx, gy, np.where(dem > 0, dem, np.nan), levels=levels,
            colors="#5c4a3d", linewidths=0.28, alpha=0.42, zorder=0.7,
        )
        ax.clabel(
            cs,
            levels=[level for level in (3000.0, 4500.0, 6000.0) if level in levels],
            inline=True, fontsize=5.0, fmt=lambda value: f"{value:.0f}",
        )
        handles.append(
            Line2D([0], [0], color="#5c4a3d", lw=0.5, alpha=0.6,
                   label="等高线（间隔 1000 m）")
        )
    window_geom = box(extent[0], extent[2], extent[1], extent[3])
    if on.get("countries", True):
        # 邻国用 NE 基准线，裁掉中国主张范围，避免 NE 的藏南划分线穿入国界内
        neighbours = countries
        if "ADMIN" in neighbours.columns:
            neighbours = neighbours[neighbours["ADMIN"] != "China"]
        neighbour_geom = (
            neighbours.to_crs(crs).clip(window_geom).union_all()
            .difference(china_geom_proj)
        )
        gpd.GeoSeries([neighbour_geom], crs=crs).boundary.plot(
            ax=ax, color=colors["country"], linewidth=0.45, alpha=0.7, zorder=2
        )
        handles.append(
            Line2D([0], [0], color=colors["border"], lw=1.5,
                   label="国界（含藏南）")
        )

    if on.get("admin1", True):
        provinces.to_crs(crs).boundary.intersection(window_geom).plot(
            ax=ax, color=colors["province"], linewidth=0.55, alpha=0.8, zorder=4
        )
        handles.append(
            Line2D([0], [0], color=colors["province"], lw=0.65, label="省级行政界")
        )

    if on.get("outside_fade", True) and on.get("relief", True):
        outside = gpd.GeoSeries(
            [box(extent[0], extent[2], extent[1], extent[3]).difference(plateau_geom)],
            crs=crs,
        )
        outside.plot(ax=ax, facecolor="white", alpha=0.42, edgecolor="none", zorder=1)

    if on.get("glaciers", True):
        glaciers = ne_layer("glaciers").to_crs(crs)
        glaciers = clip_to_region(glaciers, plateau_geom, buffer_m=15000.0)
        if not glaciers.empty:
            glaciers.plot(
                ax=ax, facecolor="#eef6fb", edgecolor="#9fc4dd",
                linewidth=0.3, zorder=3,
            )
            handles.append(
                Patch(facecolor="#eef6fb", edgecolor="#9fc4dd", label="冰川")
            )

    if on.get("lakes", True):
        min_area = float(layers_cfg.get("lake_min_area_m2", 2e8))
        lakes = ne_layer("lakes").to_crs(crs)
        lakes = lakes[lakes.geometry.area > min_area].sort_values("scalerank")
        lakes = clip_to_region(lakes, plateau_geom, buffer_m=15000.0)
        lakes.plot(ax=ax, facecolor=colors["lake"], edgecolor=colors["lake_edge"],
                   linewidth=0.45, zorder=4)
        handles.append(
            Patch(facecolor=colors["lake"], edgecolor=colors["lake_edge"], label="湖泊")
        )
    else:
        lakes = None

    if on.get("rivers", True):
        width_spec = layers_cfg.get(
            "river_widths", {"1": 1.5, "2": 1.2, "3": 0.95, "4": 0.75, "5": 0.55}
        )
        rivers = ne_layer("rivers").to_crs(crs)
        rivers = rivers[rivers["scalerank"] <= max(int(k) for k in width_spec)]
        # 与江苏图同一规则：河流裁到高原范围内，避免在边界外继续延伸。
        rivers = clip_to_region(rivers, plateau_geom, buffer_m=15000.0)
        for rank, lw in sorted((int(k), float(v)) for k, v in width_spec.items()):
            subset = rivers[rivers["scalerank"] == rank]
            if not subset.empty:
                subset.plot(ax=ax, color=colors["river"], linewidth=lw, zorder=5)
        handles.append(Line2D([0], [0], color=colors["river"], lw=1.5, label="主要河流"))

    if on.get("region_boundary", True):
        plateau_proj.boundary.plot(
            ax=ax, color=colors["region"], linewidth=1.15, linestyle=(0, (6, 3)),
            zorder=5,
        )
        handles.insert(2, Line2D(
            [0], [0], color=colors["region"], lw=1.15, ls=(0, (6, 3)),
            label="青藏高原范围（流域界定）",
        ))

    if on.get("countries", True):
        # 国界为全图最重线型（省界次之、高原范围最弱）
        gpd.GeoSeries([china_geom_proj], crs=crs).boundary.plot(
            ax=ax, color=colors["border"], linewidth=1.5, zorder=6.5
        )

    if on.get("province_labels", True):
        fwd = Transformer.from_crs("EPSG:4326", crs, always_xy=True)
        province_labels = labels_cfg.get("province_labels", TP_PROVINCES)
        for name, spec in province_labels.items():
            if provinces[provinces["name"] == name].empty:
                continue
            label, lon, lat = spec
            px, py = fwd.transform(float(lon), float(lat))
            label_text(ax, px, py, label, size=9.5, color=colors["subtitle"],
                       weight="bold", style="italic", zorder=9)

    city_labels: list[tuple[str, float, float, int]] = []
    if on.get("cities", True):
        fwd = Transformer.from_crs("EPSG:4326", crs, always_xy=True)
        for item in labels_cfg.get("cities", TP_CITIES):
            name, lon, lat = item[0], item[1], item[2]
            rank = int(item[3]) if len(item) > 3 else 3
            city_labels.append((name, *fwd.transform(float(lon), float(lat)), rank))
        for rank, style in sorted(TP_CITY_STYLE.items()):
            subset = [item for item in city_labels if item[3] == rank]
            if not subset:
                continue
            for _name, px, py, _rank in subset:
                ax.plot(px, py, marker="o", ms=style["ms"],
                        mfc=colors["city_fill"], mec=colors["city_edge"],
                        mew=1.1, zorder=7)
            handles.append(Line2D(
                [0], [0], marker="o", color="none", mfc=colors["city_fill"],
                mec=colors["city_edge"], ms=style["ms"] * 0.9,
                label=style["label"],
            ))

    if on.get("lake_labels", True) and lakes is not None:
        lake_labels = labels_cfg.get("lake_labels", TP_LAKE_LABELS)
        for _, row in lakes.iterrows():
            zh = row.get("name_zh")
            if row.geometry.area < 2e7:
                # 省界内只剩很窄的湖汊时不标注，避免文字悬空在省界外。
                continue
            if isinstance(zh, str) and zh in lake_labels:
                point = row.geometry.representative_point()
                ax.annotate(zh, (point.x, point.y), xytext=lake_labels[zh],
                            textcoords="offset points", fontsize=6.9,
                            color=colors["lake_edge"], fontstyle="italic",
                            ha="center", va="bottom", path_effects=TEXT_STROKE,
                            zorder=15)

    if on.get("mountain_labels", True):
        fwd = Transformer.from_crs("EPSG:4326", crs, always_xy=True)
        mountains = labels_cfg.get("mountain_labels", MOUNTAIN_LABELS)
        for name, lon, lat, rotation in mountains:
            px, py = fwd.transform(float(lon), float(lat))
            label_text(ax, px, py, name, size=7.6, color=colors["mountain"],
                       style="italic", rotation=rotation)

    if on.get("peaks", True):
        fwd = Transformer.from_crs("EPSG:4326", crs, always_xy=True)
        for name, elevation, lon, lat, dx, dy in labels_cfg.get("peaks", TP_PEAKS):
            px, py = fwd.transform(float(lon), float(lat))
            ax.plot(px, py, marker="^", ms=4.0, mfc=colors["mountain"],
                    mec="white", mew=0.4, zorder=8)
            ax.annotate(
                f"{name} {elevation:g}", (px, py), xytext=(dx, dy),
                textcoords="offset points", fontsize=6.6,
                color=colors["mountain"], fontweight="bold",
                ha="left" if dx >= 0 else "right", va="center",
                path_effects=TEXT_STROKE, zorder=15,
            )
        handles.append(Line2D(
            [0], [0], marker="^", linestyle="none",
            markerfacecolor=colors["mountain"], markeredgecolor="white",
            markersize=4.5, label="山峰及高程 / m",
        ))

    handles.extend(draw_overlays(ax, crs, config["layers"].get("overlays", []), colors))
    draw_extra_labels(ax, crs, labels_cfg.get("extra", []), colors)

    ax.set_aspect("equal", adjustable="box")
    ax.set_xlim(extent[0], extent[1])
    ax.set_ylim(extent[2], extent[3])
    style_axes(ax)
    if on.get("city_labels", True):
        draw_city_labels(
            ax, fig,
            [(name, px, py) for name, px, py, _rank in city_labels],
            colors=colors,
            fontsize=[TP_CITY_STYLE[rank]["fontsize"] for *_rest, rank in city_labels],
        )
    if on.get("graticule", True):
        draw_graticule(ax, crs, bbox, float(config["graticule"]["tibetan"]),
                       color=colors["graticule"])
    if on.get("scale_bar", True):
        draw_scalebar_fig(fig, framed["scale"], framed["scale_km"])
    if on.get("numeric_scale", True):
        map_w_in = fig.get_size_inches()[0] * framed["axes"][2]
        denominator = (extent[1] - extent[0]) / max(map_w_in * 0.0254, 1e-9)
        rounded = math.floor(denominator / 100000.0) * 100000.0 or denominator
        draw_numeric_scale(fig, framed["scale"], rounded)
    if on.get("north_arrow", True):
        draw_north_arrow(ax)

    if on.get("relief", True):
        handles.append(Patch(facecolor=cmap(0.55), label="地形晕渲（0–6500 m）"))

    if on.get("legend", True) and handles:
        draw_rail_legend(fig, framed["legend"], handles)

    if on.get("title", True):
        fig.text(framed["axes"][0], framed["title_y"],
                 layout.get("title", "青藏高原多要素地图"),
                 fontsize=19, fontweight="bold", color=colors["text"],
                 ha="left", va="top")
        fig.text(framed["axes"][0], framed["subtitle_y"], layout.get(
                     "subtitle",
                     "地形 · 水系 · 冰川 · 行政边界 · 城镇体系 · 高原范围（流域界定）"
                     "   |   Tibetan Plateau, Multi-element Map"),
                 fontsize=9.5, color=colors["subtitle"], ha="left", va="top")

    draw_review_number(fig, config, "tibetan")

    if on.get("colorbar", True) and on.get("relief", True):
        add_colorbar(fig, framed["colorbar"], 6500,
                     [0, 1000, 2000, 3000, 4000, 5000, 6500], "高程 / m", cmap)

    if on.get("inset", True):
        draw_inset_overview(
            fig, framed["inset"], bbox=bbox, highlight=plateau_src,
            context=provinces, countries=countries, colors=colors,
            extent=layout.get("inset_extent"),
            china=china, south_sea=on.get("south_sea_inset", True),
        )

    if on.get("source_note", True):
        credits = config.get("credit") or "GeoBoundary"
        add_source_note(
            fig,
            f"国界、省界：{china['source']}；"
            "冰川、水系、湖泊：Natural Earth 10m（Public Domain）；\n"
            "高原范围：Zenodo 6784501（CC BY 4.0）流域合并边界，约 308 万 km²；"
            "张镱锂（2002）以山系界定约 254 万 km²，两种口径不重合，本图采用前者；"
            "地形：AWS elevation-tiles-prod terrarium（SRTM/ETOPO 派生，"
            "高程基准 EGM96）。\n"
            f"制图：{credits}；{datetime.now(UTC):%Y-%m-%d}；"
            "Albers 等积投影（CGCS2000）；"
            f"配色：{config['palette']}。"
        )

    OUT.mkdir(parents=True, exist_ok=True)
    path = OUT / layout.get("output", "tibetan_plateau_multielement.png")
    fig.savefig(path, dpi=220, facecolor="white")
    plt.close(fig)
    return path


# -------------------------------------------------------------------- 德国图


def render_germany(
    states: gpd.GeoDataFrame,
    countries: gpd.GeoDataFrame,
    *,
    zoom: int,
    config: dict,
) -> Path:
    colors = config["_colors"]
    cmap = config["_cmap"]
    on = config["elements"]
    layout = config["layout"]["germany"]
    labels_cfg = config["labels"].get("germany", {})
    layers_cfg = config["layers"].get("germany", {})

    crs = CRS.from_proj4(
        "+proj=aea +lat_1=48 +lat_2=53 +lat_0=51 +lon_0=10.5 +datum=WGS84 +units=m +no_defs"
    )
    country_src = countries[countries["ADMIN"] == "Germany"]
    country = country_src.to_crs(crs)
    country_geom = unary_union(country.geometry.tolist())
    states_proj = states.to_crs(crs)
    bbox = tuple(float(v) for v in layers_cfg.get("bbox", (5.3, 47.0, 15.7, 55.35)))
    extent = bbox_extent(bbox, crs)
    dem = None
    land_union = None
    if on.get("relief", True):
        dem, extent = sample_dem(bbox, crs, nx=2600, ny=2200, zoom=zoom)
        land_union = countries.to_crs(crs).clip(
            box(extent[0], extent[2], extent[1], extent[3])
        ).union_all().union(country_geom)

    framed = compute_layout(layout, extent, float(layers_cfg.get("scale_km", 200)))
    fig = plt.figure(figsize=framed["figsize"], dpi=220)
    ax = fig.add_axes(framed["axes"])
    ax.set_facecolor(colors["sea"] if dem is not None else "white")
    if dem is not None:
        render_relief(
            ax, dem, extent, vmax=3000, vert_exag=2.2,
            cmap=cmap, sea_color=colors["sea"], land_geom=land_union,
        )
    else:
        ax.set_xlim(extent[0], extent[1])
        ax.set_ylim(extent[2], extent[3])

    handles = []
    window = box(extent[0], extent[2], extent[1], extent[3])
    river_geoms: list = []
    if on.get("countries", True):
        neighbours = countries[countries["ADMIN"] != "Germany"].to_crs(crs)
        neighbours.boundary.intersection(window).plot(
            ax=ax, color=colors["country"], linewidth=0.45, alpha=0.7, zorder=2
        )
        handles.append(
            Line2D([0], [0], color=colors["country"], lw=0.6, label="邻国界")
        )

    if on.get("admin2", True):
        states_proj.boundary.plot(
            ax=ax, color=colors["admin"], linewidth=0.5, alpha=0.85, zorder=3
        )
        handles.append(
            Line2D([0], [0], color=colors["admin"], lw=0.7,
                   label=f"州界（{len(states)} 州）")
        )

    if on.get("rivers", True):
        width_spec = layers_cfg.get(
            "river_widths",
            {"2": 1.5, "4": 0.95, "5": 0.75, "6": 0.6, "7": 0.5, "8": 0.42},
        )
        rivers = ne_layer("rivers").to_crs(crs)
        rivers = rivers[rivers["scalerank"].isin([int(k) for k in width_spec])]
        rivers = clip_to_region(rivers, country_geom, buffer_m=6000.0)
        river_geoms = list(rivers.geometry)
        for rank, lw in sorted((int(k), float(v)) for k, v in width_spec.items()):
            subset = rivers[rivers["scalerank"] == rank]
            if not subset.empty:
                subset.plot(ax=ax, color=colors["river"], linewidth=lw, zorder=5)
        handles.append(
            Line2D([0], [0], color=colors["river"], lw=1.4, label="主要河流")
        )

    lakes = None
    if on.get("lakes", True):
        min_area = float(layers_cfg.get("lake_min_area_m2", 2e7))
        lakes = ne_layer("lakes").to_crs(crs)
        lakes = lakes[lakes.geometry.area > min_area].sort_values("scalerank")
        lakes = clip_to_region(lakes, country_geom, buffer_m=6000.0)
        lakes.plot(
            ax=ax, facecolor=colors["lake"], edgecolor=colors["lake_edge"],
            linewidth=0.5, zorder=4,
        )
        handles.append(
            Patch(facecolor=colors["lake"], edgecolor=colors["lake_edge"], label="湖泊")
        )

    if on.get("region_boundary", True):
        country.boundary.plot(ax=ax, color=colors["region"], linewidth=2.2, zorder=6)
        handles.insert(0, Line2D([0], [0], color=colors["region"], lw=2.2, label="国界"))

    if on.get("admin_labels", True):
        state_labels = [
            (row["name_zh"], float(row["longitude"]), float(row["latitude"]))
            for _, row in states.iterrows()
            if isinstance(row.get("name_zh"), str)
        ]
        draw_admin_labels(
            ax, crs, labels_cfg.get("admin_labels", state_labels), colors, size=6.8
        )

    fwd = Transformer.from_crs("EPSG:4326", crs, always_xy=True)
    city_labels = [
        (name, *fwd.transform(float(lon), float(lat)))
        for name, lon, lat in labels_cfg.get("cities", DE_CITIES)
    ]

    if on.get("physical_labels", True):
        draw_physical_labels(
            ax, crs, labels_cfg.get("physical", DE_PHYSICAL_LABELS), colors
        )
        handles.append(
            Line2D(
                [0], [0], marker="^", linestyle="none",
                markerfacecolor=colors["mountain"],
                markeredgecolor=colors["mountain"], markersize=6,
                label="平原 / 山脉",
            )
        )
    if on.get("water_labels", True):
        draw_water_labels(
            ax, crs, labels_cfg.get("water", DE_WATER_LABELS), colors,
            avoid_points=[(px, py) for _name, px, py in city_labels],
        )
    if on.get("context_labels", True):
        draw_context_labels(
            ax, crs, labels_cfg.get("context", DE_CONTEXT_LABELS), colors
        )
        handles.append(
            Patch(facecolor=colors["sea"], edgecolor="none", label="海域 / 邻国")
        )

    if on.get("cities", True):
        for _name, px, py in city_labels:
            ax.plot(px, py, marker="o", ms=4.6, mfc=colors["city_fill"],
                    mec=colors["city_edge"], mew=1.1, zorder=7)
        handles.append(
            Line2D([0], [0], marker="o", color="none",
                   mfc=colors["city_fill"], mec=colors["city_edge"],
                   ms=5, label="主要城市")
        )

    if on.get("lake_labels", True) and lakes is not None:
        lake_labels = labels_cfg.get("lake_labels", DE_LAKE_LABELS)
        for _, row in lakes.iterrows():
            zh = row.get("name_zh")
            if isinstance(zh, str) and zh in lake_labels:
                point = row.geometry.representative_point()
                dx, dy = lake_labels[zh]
                ax.annotate(
                    zh, (point.x, point.y), xytext=(dx, dy),
                    textcoords="offset points", fontsize=7.0,
                    color=colors["lake_edge"], fontstyle="italic",
                    ha="center", va="center", path_effects=TEXT_STROKE, zorder=15,
                )

    if on.get("relief", True):
        handles.append(Patch(facecolor=cmap(0.55), label="地形晕渲（0–3000 m）"))

    handles.extend(draw_overlays(ax, crs, config["layers"].get("overlays", []), colors))
    draw_extra_labels(ax, crs, labels_cfg.get("extra", []), colors)

    ax.set_aspect("equal", adjustable="box")
    ax.set_xlim(extent[0], extent[1])
    ax.set_ylim(extent[2], extent[3])
    style_axes(ax)
    if on.get("city_labels", True):
        draw_city_labels(
            ax, fig, city_labels, colors=colors, fontsize=8.8,
            line_obstacles=river_geoms,
        )
    if on.get("graticule", True):
        draw_graticule(ax, crs, bbox, float(config["graticule"]["germany"]),
                       color=colors["graticule"])
    if on.get("scale_bar", True):
        draw_scalebar_fig(fig, framed["scale"], framed["scale_km"])
    if on.get("north_arrow", True):
        draw_north_arrow(ax)
    if on.get("legend", True) and handles:
        draw_rail_legend(fig, framed["legend"], handles)
    if on.get("title", True):
        fig.text(framed["axes"][0], framed["title_y"],
                 layout.get("title", "德国多要素地图"),
                 fontsize=19, fontweight="bold", color=colors["text"],
                 ha="left", va="top")
        fig.text(framed["axes"][0], framed["subtitle_y"], layout.get(
                     "subtitle",
                     "地形 · 水系 · 行政区划 · 城镇体系   |   "
                     "Germany, Multi-element Map"),
                 fontsize=9.5, color=colors["subtitle"], ha="left", va="top")
    if on.get("colorbar", True) and on.get("relief", True):
        add_colorbar(fig, framed["colorbar"], 3000,
                     [0, 500, 1000, 1500, 2000, 2500, 3000], "高程 / m", cmap)
    if on.get("inset", True):
        draw_inset_overview(
            fig, framed["inset"], bbox=bbox, highlight=country_src,
            context=states, countries=countries, colors=colors,
            extent=layout.get("inset_extent"), label="位置示意图",
        )
    if on.get("source_note", True):
        add_source_note(
            fig,
            "国界、州界：Natural Earth 10m ADM0/ADM1（Public Domain，经 geoboundary "
            "获取并校验 SHA-256）；水系、湖泊、城镇：Natural Earth 10m（Public Domain）；\n"
            "地形：AWS elevation-tiles-prod terrarium（SRTM/ETOPO/NED 衍生）。"
            f" 制图：{datetime.now(UTC):%Y-%m-%d}，Albers 等积投影；"
            f"配色：{config['palette']}。"
        )

    OUT.mkdir(parents=True, exist_ok=True)
    path = OUT / layout.get("output", "germany_multielement.png")
    fig.savefig(path, dpi=220, facecolor="white")
    plt.close(fig)
    return path


# ------------------------------------------------------------------ 山东图


def render_shandong(
    adm1: gpd.GeoDataFrame,
    prefectures: gpd.GeoDataFrame | None,
    countries: gpd.GeoDataFrame,
    *,
    zoom: int,
    config: dict,
) -> Path:
    colors = config["_colors"]
    cmap = config["_cmap"]
    on = config["elements"]
    layout = config["layout"]["shandong"]
    labels_cfg = config["labels"].get("shandong", {})
    layers_cfg = config["layers"].get("shandong", {})

    crs = CRS.from_proj4(
        "+proj=aea +lat_1=35 +lat_2=37.5 +lat_0=36.3 +lon_0=118.3 +datum=WGS84 +units=m +no_defs"
    )
    sd_src = adm1[adm1["name"] == "Shandong"]
    if sd_src.empty:
        raise SystemExit("Natural Earth ADM1 中未找到 Shandong")
    sd = sd_src.to_crs(crs)
    sd_geom = unary_union(sd.geometry.tolist())
    bbox = tuple(
        float(v) for v in layers_cfg.get("bbox", (114.7, 34.25, 123.05, 38.65))
    )
    extent = bbox_extent(bbox, crs)
    dem = None
    land_union = None
    if on.get("relief", True):
        dem, extent = sample_dem(bbox, crs, nx=2800, ny=1700, zoom=zoom)
        land_union = countries.to_crs(crs).clip(
            box(extent[0], extent[2], extent[1], extent[3])
        ).union_all().union(sd_geom)

    sd_cmap = LinearSegmentedColormap.from_list(
        "terrain-shandong",
        [*cmap(np.linspace(0.0, 1.0, 13))[:-1], to_rgba("#e9e6e1")],
    )
    framed = compute_layout(layout, extent, float(layers_cfg.get("scale_km", 100)))
    fig = plt.figure(figsize=framed["figsize"], dpi=220)
    ax = fig.add_axes(framed["axes"])
    ax.set_facecolor(colors["sea"] if dem is not None else "white")
    if dem is not None:
        render_relief(
            ax, dem, extent, vmax=1600, vert_exag=2.8,
            cmap=sd_cmap, sea_color=colors["sea"], land_geom=land_union,
        )
    else:
        ax.set_xlim(extent[0], extent[1])
        ax.set_ylim(extent[2], extent[3])

    handles = []
    river_geoms: list = []
    if on.get("admin1", True):
        land_mask = countries.to_crs(crs).clip(
            box(extent[0], extent[2], extent[1], extent[3])
        ).union_all()
        context_mask = (
            box(extent[0], extent[2], extent[1], extent[3])
            .intersection(land_mask)
            .difference(sd_geom.buffer(50000.0))
        )
        others = adm1[adm1["name"] != "Shandong"].to_crs(crs)
        others.boundary.intersection(context_mask).plot(
            ax=ax, color=colors["country"], linewidth=0.5, alpha=0.55, zorder=2
        )
        handles.append(
            Line2D([0], [0], color=colors["country"], lw=0.5, label="邻省界")
        )

    if on.get("admin2", True) and prefectures is not None:
        cities_admin = prefectures.to_crs(crs)
        cities_admin = cities_admin[cities_admin.geometry.intersects(sd_geom)]
        cities_admin.boundary.intersection(sd_geom.buffer(-400.0)).plot(
            ax=ax, color=colors["admin"], linewidth=0.42, alpha=0.8, zorder=3
        )
        handles.append(
            Line2D([0], [0], color=colors["admin"], lw=0.5,
                   label=f"地级市界（{len(cities_admin)} 市）")
        )

    osm_rivers = None
    if on.get("rivers", True):
        osm_rivers = load_osm_shandong_rivers()
        if osm_rivers is not None:
            osm_rivers = clip_to_region(osm_rivers.to_crs(crs), sd_geom)
            if osm_rivers.empty:
                osm_rivers = None
        if osm_rivers is not None:
            river_geoms.extend(osm_rivers.geometry)
            for name, lw in SD_RIVER_WIDTHS.items():
                subset = osm_rivers[osm_rivers["name"] == name]
                if not subset.empty:
                    subset.plot(ax=ax, color=colors["river"], linewidth=lw, zorder=5)
        ne_rivers = ne_layer("rivers").to_crs(crs)
        ne_rivers = ne_rivers[ne_rivers["scalerank"] <= 9]
        if osm_rivers is not None:
            ne_rivers = ne_rivers[
                ~ne_rivers["name_zh"].isin(set(osm_rivers["name"]))
            ]
        ne_rivers = clip_to_region(ne_rivers, sd_geom)
        if not ne_rivers.empty:
            river_geoms.extend(ne_rivers.geometry)
            ne_rivers.plot(ax=ax, color=colors["river"], linewidth=0.6, zorder=5)
        handles.append(
            Line2D([0], [0], color=colors["river"], lw=1.4, label="主要河流")
        )

    lakes = None
    if on.get("lakes", True):
        min_area = float(layers_cfg.get("lake_min_area_m2", 1e7))
        lakes = ne_layer("lakes").to_crs(crs)
        lakes = lakes[lakes.geometry.area > min_area].sort_values("scalerank")
        lakes = clip_to_region(lakes, sd_geom)
        lakes.plot(
            ax=ax, facecolor=colors["lake"], edgecolor=colors["lake_edge"],
            linewidth=0.5, zorder=4,
        )
        handles.append(
            Patch(facecolor=colors["lake"], edgecolor=colors["lake_edge"], label="湖泊")
        )

    if on.get("region_boundary", True):
        sd.boundary.plot(ax=ax, color=colors["region"], linewidth=2.0, zorder=6)
        handles.insert(0, Line2D([0], [0], color=colors["region"], lw=2.0, label="省界"))

    fwd = Transformer.from_crs("EPSG:4326", crs, always_xy=True)
    if prefectures is not None:
        city_labels = resolve_city_anchors(prefectures, SD_CITIES, crs)
    else:
        city_labels = [
            (name, *fwd.transform(float(lon), float(lat)))
            for name, lon, lat in SD_CITIES
        ]

    if on.get("physical_labels", True):
        draw_physical_labels(
            ax, crs, labels_cfg.get("physical", SD_PHYSICAL_LABELS), colors
        )
        handles.append(
            Line2D(
                [0], [0], marker="^", linestyle="none",
                markerfacecolor=colors["mountain"],
                markeredgecolor=colors["mountain"], markersize=6,
                label="平原 / 山地丘陵",
            )
        )
    if on.get("water_labels", True):
        draw_water_labels(
            ax, crs, labels_cfg.get("water", SD_WATER_LABELS), colors,
            avoid_points=[(px, py) for _name, px, py in city_labels],
        )
    if on.get("context_labels", True):
        draw_context_labels(
            ax, crs, labels_cfg.get("context", SD_CONTEXT_LABELS), colors
        )
        handles.append(
            Patch(facecolor=colors["sea"], edgecolor="none", label="海域")
        )

    if on.get("cities", True):
        for _name, px, py in city_labels:
            ax.plot(px, py, marker="o", ms=4.6, mfc=colors["city_fill"],
                    mec=colors["city_edge"], mew=1.1, zorder=7)
        handles.append(
            Line2D([0], [0], marker="o", color="none",
                   mfc=colors["city_fill"], mec=colors["city_edge"],
                   ms=5, label="地级市")
        )

    if on.get("lake_labels", True) and lakes is not None:
        lake_labels = labels_cfg.get("lake_labels", SD_LAKE_LABELS)
        for _, row in lakes.iterrows():
            zh = row.get("name_zh")
            if isinstance(zh, str) and zh in lake_labels:
                point = row.geometry.representative_point()
                dx, dy = lake_labels[zh]
                ax.annotate(
                    zh, (point.x, point.y), xytext=(dx, dy),
                    textcoords="offset points", fontsize=7.0,
                    color=colors["lake_edge"], fontstyle="italic",
                    ha="center", va="center", path_effects=TEXT_STROKE, zorder=15,
                )

    if on.get("relief", True):
        handles.append(Patch(facecolor=sd_cmap(0.55), label="地形晕渲（0–1600 m）"))

    handles.extend(draw_overlays(ax, crs, config["layers"].get("overlays", []), colors))
    draw_extra_labels(ax, crs, labels_cfg.get("extra", []), colors)

    ax.set_aspect("equal", adjustable="box")
    ax.set_xlim(extent[0], extent[1])
    ax.set_ylim(extent[2], extent[3])
    style_axes(ax)
    if on.get("city_labels", True):
        draw_city_labels(
            ax, fig, city_labels, colors=colors, fontsize=8.8,
            line_obstacles=river_geoms,
        )
    if on.get("graticule", True):
        draw_graticule(ax, crs, bbox, float(config["graticule"]["shandong"]),
                       color=colors["graticule"])
    if on.get("scale_bar", True):
        draw_scalebar_fig(fig, framed["scale"], framed["scale_km"])
    if on.get("north_arrow", True):
        draw_north_arrow(ax)
    if on.get("legend", True) and handles:
        draw_rail_legend(fig, framed["legend"], handles)
    if on.get("title", True):
        fig.text(framed["axes"][0], framed["title_y"],
                 layout.get("title", "山东省多要素地图"),
                 fontsize=19, fontweight="bold", color=colors["text"],
                 ha="left", va="top")
        fig.text(framed["axes"][0], framed["subtitle_y"], layout.get(
                     "subtitle",
                     "地形 · 水系 · 行政区划 · 城镇体系   |   "
                     "Shandong Province, Multi-element Map"),
                 fontsize=9.5, color=colors["subtitle"], ha="left", va="top")
    if on.get("colorbar", True) and on.get("relief", True):
        add_colorbar(fig, framed["colorbar"], 1600,
                     [0, 200, 400, 600, 800, 1200, 1600], "高程 / m", sd_cmap)
    if on.get("inset", True):
        draw_inset_overview(
            fig, framed["inset"], bbox=bbox, highlight=sd_src,
            context=adm1, countries=countries, colors=colors,
            extent=layout.get("inset_extent"), label="位置示意图",
        )

    config["_used_osm_water"] = osm_rivers is not None
    config["_used_osm_admin"] = prefectures is not None

    if on.get("source_note", True):
        add_source_note(
            fig,
            "省界：Natural Earth 10m ADM1（Public Domain，经 geoboundary 获取并校验 "
            "SHA-256）；地级市界：OpenStreetMap（ODbL，Nominatim 获取）；"
            "水系：Natural Earth 10m + OpenStreetMap（ODbL）；\n"
            "地形：AWS elevation-tiles-prod terrarium（SRTM/ETOPO/NED 衍生）。"
            f" 制图：{datetime.now(UTC):%Y-%m-%d}，Albers 等积投影；"
            f"配色：{config['palette']}；行政边界仅用于制图示意。"
        )

    draw_review_number(fig, config, "shandong")

    OUT.mkdir(parents=True, exist_ok=True)
    path = OUT / layout.get("output", "shandong_multielement.png")
    fig.savefig(path, dpi=220, facecolor="white")
    plt.close(fig)
    return path


# ---------------------------------------------------------------------------


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    parser.add_argument(
        "--region",
        choices=["jiangsu", "tibetan", "germany", "shandong", "all"],
        default="all",
    )
    parser.add_argument("--zoom", type=int, default=None, help="地形瓦片 zoom（默认按区域）")
    parser.add_argument(
        "--style", type=Path, default=None,
        help="JSON 样式文件：配色、图层开关、边界叠加、注记与版式",
    )
    parser.add_argument(
        "--palette", choices=sorted(PALETTES), default=None, help="配色预设（覆盖样式文件）"
    )
    parser.add_argument("--no-inset", action="store_true", help="关闭缩略附图")
    parser.add_argument(
        "--jiangsu-shp", type=Path, default=None,
        help="本地官方江苏省界 SHP/GeoJSON（优先于在线源）",
    )
    parser.add_argument(
        "--jiangsu-city-shp", type=Path, default=None,
        help="本地官方地级市界 SHP/GeoJSON（配合 --jiangsu-shp）",
    )
    parser.add_argument(
        "--font", default=None,
        help="中文字体名（默认按平台自动选择，也可用 GEOBOUNDARY_MAP_FONT）",
    )
    parser.add_argument(
        "--review-number", default=None,
        help="中国国界图件审图号；多区域请用样式文件 review_numbers.<region>",
    )
    parser.add_argument("--list-palettes", action="store_true", help="列出可用配色后退出")
    args = parser.parse_args(argv)

    if args.list_palettes:
        print("\n".join(sorted(PALETTES)))
        return 0

    config = load_config(args.style, args.palette)
    if args.no_inset:
        config["elements"]["inset"] = False
    if args.review_number:
        config["_review_number_override"] = args.review_number
        config["elements"]["review_number"] = True

    override = args.font or os.environ.get("GEOBOUNDARY_MAP_FONT")
    font = select_cjk_font(override=override)
    plt.rcParams["font.sans-serif"] = [font, "DejaVu Sans"]
    plt.rcParams["axes.unicode_minus"] = False
    if font == "DejaVu Sans":
        print(
            "警告：未找到中文字体，图面中文将显示为方框。"
            "Windows 请安装微软雅黑，Linux 请安装 fonts-noto-cjk，"
            "或用 --font / GEOBOUNDARY_MAP_FONT 指定字体。",
            file=sys.stderr,
        )
    print(f"中文字体：{font}；配色：{config['palette']}")

    ensure_ne()
    adm1 = adm2 = None
    if args.region in {"jiangsu", "all"}:
        adm1, adm2 = ensure_geoboundaries()
    countries = ne_layer("countries")
    outputs: list[str] = []

    if args.region in {"jiangsu", "all"}:
        adm1, adm2, admin_note = load_jiangsu_admin(adm1, adm2, args)
        config["_admin_source_note"] = admin_note
        path = render_jiangsu(adm1, adm2, countries, zoom=args.zoom or 10, config=config)
        outputs.append(str(path))
        print(f"已写入 {path}")

    if args.region in {"tibetan", "all"}:
        china = ensure_china_admin()
        config["_china_source"] = china["source"]
        plateau = ensure_tibetan_plateau()
        path = render_tibetan(
            china, countries, plateau, zoom=args.zoom or 7, config=config
        )
        outputs.append(str(path))
        print(f"已写入 {path}")

    if args.region in {"germany", "all"}:
        states = ensure_adm1("DEU")
        path = render_germany(states, countries, zoom=args.zoom or 8, config=config)
        outputs.append(str(path))
        print(f"已写入 {path}")

    if args.region in {"shandong", "all"}:
        adm1_china = ensure_adm1("CHN")
        prefectures = load_osm_prefectures()
        path = render_shandong(
            adm1_china, prefectures, countries, zoom=args.zoom or 10, config=config
        )
        outputs.append(str(path))
        print(f"已写入 {path}")

    admin_sources = []
    if args.region in {"jiangsu", "all"}:
        admin_sources.append(
            "江苏："
            + (
                config.get("_admin_source_note")
                or "geoBoundaries CHN ADM1/ADM2"
            )
        )
    if args.region in {"tibetan", "all"}:
        admin_sources.append(
            "青藏高原：国界/省界 " + config.get("_china_source", "")
        )
    if args.region in {"germany", "all"}:
        admin_sources.append(
            "德国：Natural Earth 10m ADM0/ADM1 (Public Domain, geoboundary)"
        )
    if args.region in {"shandong", "all"}:
        admin_sources.append(
            "山东：省界 Natural Earth 10m ADM1 (Public Domain)；"
            "地级市界 OpenStreetMap (ODbL)"
        )

    meta = {
        "generated_at": datetime.now(UTC).isoformat(),
        "outputs": outputs,
        "sources": {
            "admin": "；".join(admin_sources),
            "water_cities_coast": (
                "Natural Earth 10m (Public Domain)"
                + (
                    "; Yangtze/Huai/Shandong rivers: OpenStreetMap (ODbL)"
                    if config.get("_used_osm_water")
                    else ""
                )
            ),
            "terrain": "AWS elevation-tiles-prod terrarium (SRTM/ETOPO/NED derived)",
            "plateau": "Zenodo 6784501, The Tibetan Plateau (CC BY 4.0)",
        },
        "projection": "Albers Equal Area (region-specific)",
        "style": {
            "palette": config["palette"],
            "style_file": config["_style_path"],
            "disabled_elements": [
                key for key, value in config["elements"].items() if not value
            ],
        },
    }
    (OUT / "map_metadata.json").write_text(
        json.dumps(meta, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())
