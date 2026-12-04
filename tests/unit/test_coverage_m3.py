from __future__ import annotations

import geopandas as gpd
import pytest
from shapely.geometry import Polygon

from geoboundary.coverage import check_coverage
from geoboundary.errors import CoverageError
from geoboundary.models import Verdict


def _square(x: float) -> Polygon:
    return Polygon([(x, 0), (x + 1, 0), (x + 1, 1), (x, 1)])


def _frame(names: list[str]) -> gpd.GeoDataFrame:
    return gpd.GeoDataFrame(
        {"name": names},
        geometry=[_square(index) for index in range(len(names))],
        crs="EPSG:4326",
    )


def test_coverage_detects_missing_unit():
    expected = _frame(["Alpha", "Beta", "Gamma"])
    actual = _frame(["Alpha", "Beta"])

    report = check_coverage(actual, expected)

    assert [unit.name for unit in report.missing] == ["Gamma"]
    assert report.expected_count == 3
    assert report.actual_count == 2
    assert report.matched_count == 2
    assert report.verdict is Verdict.FAILED
    assert "Gamma" in " ".join(report.evidence)


def test_coverage_detects_extra_unit():
    expected = _frame(["Alpha", "Beta"])
    actual = _frame(["Alpha", "Beta", "Gamma"])

    report = check_coverage(actual, expected)

    assert [unit.name for unit in report.extra] == ["Gamma"]
    assert report.verdict is Verdict.FAILED


def test_coverage_reports_geometry_mismatch_as_warning():
    expected = _frame(["Alpha"])
    actual = gpd.GeoDataFrame(
        {"name": ["Alpha"]},
        geometry=[Polygon([(0.4, 0), (1.4, 0), (1.4, 1), (0.4, 1)])],
        crs="EPSG:4326",
    )

    report = check_coverage(actual, expected, min_iou=0.9)

    assert report.missing == []
    assert report.extra == []
    assert len(report.geometry_mismatches) == 1
    assert report.verdict is Verdict.PASSED_WITH_WARNINGS


def test_coverage_by_name_list_detects_missing():
    actual = _frame(["Alpha", "Beta"])

    report = check_coverage(actual, expected_units=["Alpha", "Beta", "Gamma"])

    assert report.expected_source == "list"
    assert [unit.name for unit in report.missing] == ["Gamma"]
    assert report.verdict is Verdict.FAILED


def test_coverage_count_only_is_insufficient_when_equal():
    actual = _frame(["Alpha", "Beta"])

    report = check_coverage(actual, expected_count=2)

    assert report.expected_source == "count"
    assert report.verdict is Verdict.INSUFFICIENT_EVIDENCE
    assert report.warnings


def test_coverage_count_only_fails_when_different():
    actual = _frame(["Alpha", "Beta"])

    report = check_coverage(actual, expected_count=3)

    assert report.verdict is Verdict.FAILED
    assert report.warnings


def test_coverage_requires_expected_evidence():
    with pytest.raises(CoverageError):
        check_coverage(_frame(["Alpha"]))


def test_unnamed_actual_units_count_as_extra():
    actual = gpd.GeoDataFrame(
        {"name": [None]},
        geometry=[Polygon([(0, 0), (1, 0), (1, 1), (0, 1)])],
        crs="EPSG:4326",
    )

    report = check_coverage(actual, expected_units=["Alpha"])

    assert report.verdict is Verdict.FAILED
    assert len(report.missing) == 1
    assert len(report.extra) == 1
    assert any("规范化后为空" in item for item in report.warnings)


def test_count_only_matched_count_is_not_fabricated():
    actual = gpd.GeoDataFrame(
        {"name": ["Alpha"]},
        geometry=[Polygon([(0, 0), (1, 0), (1, 1), (0, 1)])],
        crs="EPSG:4326",
    )

    report = check_coverage(actual, expected_count=1)

    assert report.matched_count == 0
    assert report.verdict is Verdict.INSUFFICIENT_EVIDENCE
