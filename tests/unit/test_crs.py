from __future__ import annotations

import geopandas as gpd
import pytest
from shapely.geometry import Polygon

from geoboundary.crs import MetricCRSPlan, is_projected_metre, metric_crs_plan
from geoboundary.errors import ValidationInputError


def _frame(bounds: tuple[float, float, float, float], crs: str = "EPSG:4326"):
    minx, miny, maxx, maxy = bounds
    geometry = Polygon(
        [(minx, miny), (maxx, miny), (maxx, maxy), (minx, maxy)]
    )
    return gpd.GeoDataFrame({"name": ["unit"]}, geometry=[geometry], crs=crs)


def test_small_region_uses_utm_zone():
    plan = metric_crs_plan(_frame((1.0, 47.0, 3.0, 49.0)))

    assert plan.method == "utm"
    assert plan.crs == "EPSG:32631"
    assert "UTM 31N" in plan.reason


def test_wide_region_uses_local_equal_area():
    plan = metric_crs_plan(_frame((0.0, 44.0, 12.0, 52.0)))

    assert plan.method == "local_laea"
    assert plan.crs.startswith("+proj=laea")
    assert "+units=m" in plan.crs


def test_antimeridian_region_uses_global_equal_area():
    plan = metric_crs_plan(_frame((-179.0, -18.0, 179.0, -16.0)))

    assert plan.method == "global_equal_area"
    assert plan.crs == "EPSG:6933"


def test_wide_polar_region_uses_ease_grid():
    plan = metric_crs_plan(_frame((-180.0, -90.0, 180.0, -70.0)))

    assert plan.method == "polar_equal_area"
    assert plan.crs == "EPSG:6932"


def test_projected_input_is_reused():
    plan = metric_crs_plan(_frame((0.0, 0.0, 1.0, 1.0), crs="EPSG:3857"))

    assert plan.method == "input_projected"
    assert plan.crs == "EPSG:3857"


def test_explicit_crs_must_be_projected_metre():
    with pytest.raises(ValidationInputError):
        metric_crs_plan(_frame((0.0, 0.0, 1.0, 1.0)), preferred="EPSG:4326")


def test_explicit_projected_crs_is_recorded():
    plan: MetricCRSPlan = metric_crs_plan(
        _frame((0.0, 0.0, 1.0, 1.0)), preferred="EPSG:32631"
    )

    assert plan.method == "explicit"
    assert plan.crs == "EPSG:32631"


def test_is_projected_metre_rejects_geographic_and_feet():
    assert is_projected_metre("EPSG:6933") is True
    assert is_projected_metre("EPSG:4326") is False
    assert is_projected_metre("EPSG:2225") is False
