from __future__ import annotations

import geopandas as gpd
import pytest
from shapely import affinity
from shapely.geometry import Polygon

from geoboundary.compare import compare_boundaries, normalize_unit_name
from geoboundary.models import Verdict


def _square(x: float) -> Polygon:
    return Polygon([(x, 0), (x + 1, 0), (x + 1, 1), (x, 1)])


def _frame(
    names: list[str],
    geometries: list[Polygon],
    *,
    crs: str = "EPSG:4326",
) -> gpd.GeoDataFrame:
    return gpd.GeoDataFrame({"name": names}, geometry=geometries, crs=crs)


def test_compare_matches_across_crs_and_suffixes():
    left = _frame(["Alpha County", "Beta District"], [_square(0), _square(1)])
    right = _frame(["Alpha", "Beta"], [_square(0), _square(1)]).to_crs("EPSG:3857")

    report = compare_boundaries(left, right)

    assert report.matched_count == 2
    assert report.crs_converted is True
    assert report.left_crs == "EPSG:4326"
    assert report.right_crs == "EPSG:3857"
    assert report.comparison_crs == "EPSG:6933"
    assert all(match.match_method == "name" for match in report.matches)
    assert all(match.iou == pytest.approx(1.0, abs=1e-6) for match in report.matches)
    assert report.verdict is Verdict.PASSED


def test_compare_reports_geometry_mismatch_metrics():
    left = _frame(["Alpha"], [_square(0)])
    right = _frame(["Alpha"], [affinity.translate(_square(0), 0.4)])

    report = compare_boundaries(left, right, min_iou=0.9)

    assert report.matched_count == 1
    match = report.matches[0]
    assert match.status == "geometry_mismatch"
    assert 0 < match.iou < 0.9
    assert match.symmetric_difference_m2 > 0
    assert match.hausdorff_m is not None
    assert match.hausdorff_m > 0
    assert match.centroid_distance_m is not None
    assert report.verdict is Verdict.PASSED_WITH_WARNINGS


def test_compare_reports_area_error_ratio():
    left = _frame(["Alpha"], [_square(0)])
    right = _frame(["Alpha"], [affinity.scale(_square(0), 1.1, 1.1, origin=(0, 0))])

    report = compare_boundaries(left, right, min_iou=0.9)

    match = report.matches[0]
    assert match.area_error_ratio == pytest.approx(0.21, rel=1e-3)
    assert report.boundary_area_error_ratio == pytest.approx(0.21, rel=1e-3)


def test_compare_warns_when_distance_metrics_are_high_latitude():
    left = _frame(
        ["Alpha"],
        [Polygon([(0, 70), (1, 70), (1, 71), (0, 71)])],
    )
    right = _frame(
        ["Alpha"],
        [Polygon([(0.1, 70), (1.1, 70), (1.1, 71), (0.1, 71)])],
    )

    report = compare_boundaries(left, right)

    assert any("高纬" in warning for warning in report.warnings)


def test_compare_uses_containment_when_names_differ():
    left = _frame(["Alpha"], [_square(0)])
    right = _frame(["Zone One"], [affinity.translate(_square(0), 0.05)])

    report = compare_boundaries(left, right, min_iou=0.9, containment_threshold=0.7)

    assert report.matched_count == 1
    assert report.matches[0].match_method == "containment"
    assert report.matches[0].status == "match"


def test_compare_reports_left_only_and_right_only():
    left = _frame(["Alpha", "Beta"], [_square(0), _square(1)])
    right = _frame(["Beta", "Gamma"], [_square(1), _square(2)])

    report = compare_boundaries(left, right)

    assert [unit.name for unit in report.left_only] == ["Alpha"]
    assert [unit.name for unit in report.right_only] == ["Gamma"]
    assert report.left_only_count == 1
    assert report.right_only_count == 1
    assert report.verdict is Verdict.PASSED_WITH_WARNINGS


def test_compare_without_any_match_fails():
    left = _frame(["Alpha"], [_square(0)])
    right = _frame(["Zulu"], [_square(50)])

    report = compare_boundaries(left, right, containment_threshold=0.99)

    assert report.matched_count == 0
    assert report.verdict is Verdict.FAILED


def test_normalize_unit_name_strips_diacritics_and_admin_suffixes():
    assert normalize_unit_name("Álpha County") == "alpha"
    assert normalize_unit_name("Beta  District") == "beta"
    assert normalize_unit_name("Gamma") == "gamma"


def _dataset_with_iso(tmp_path, name: str, iso3: str, geometry: Polygon):
    directory = tmp_path / name
    directory.mkdir()
    frame = _frame(["Alpha"], [geometry])
    frame.to_file(directory / "boundary.geojson", driver="GeoJSON")
    (directory / "manifest.json").write_text(
        __import__("json").dumps(
            {
                "layers": [{"path": "boundary.geojson"}],
                "sources": [{"iso3": iso3}],
            }
        ),
        encoding="utf-8",
    )
    return directory


def test_compare_name_fallback_when_only_one_side_has_iso(tmp_path):
    shifted = affinity.translate(_square(0), 0.4)
    dataset = _dataset_with_iso(tmp_path, "gb", "SEN", shifted)
    plain = tmp_path / "plain.geojson"
    _frame(["Alpha"], [_square(0)]).to_file(plain, driver="GeoJSON")

    report = compare_boundaries(plain, dataset, min_iou=0.9)

    assert report.matched_count == 1
    match = report.matches[0]
    assert match.match_method == "name"
    assert match.status == "geometry_mismatch"
    assert report.left_only_count == 0
    assert report.right_only_count == 0


def test_compare_refuses_name_fallback_when_iso_conflicts(tmp_path):
    left = _dataset_with_iso(tmp_path, "left", "SEN", _square(0))
    right = _dataset_with_iso(tmp_path, "right", "GMB", _square(20))

    report = compare_boundaries(left, right, min_iou=0.9)

    assert report.matched_count == 0
    assert report.left_only_count == 1
    assert report.right_only_count == 1


def test_compare_rejects_geographic_target_crs():
    from geoboundary.errors import ComparisonError

    left = _frame(["Alpha"], [_square(0)])
    right = _frame(["Alpha"], [_square(0)])

    with pytest.raises(ComparisonError) as exc:
        compare_boundaries(left, right, target_crs="EPSG:4326")
    assert exc.value.code == "invalid_crs"


def test_normalize_unit_name_keeps_non_latin_text():
    assert normalize_unit_name("北京市") == "北京市"
    assert normalize_unit_name("São Paulo") == "sao paulo"
    assert normalize_unit_name("القاهرة") == "القاهرة"


def test_containment_rejects_nested_small_unit():
    left = _frame(["Hamlet"], [Polygon([(0, 0), (0.01, 0), (0.01, 0.01), (0, 0.01)])])
    right = _frame(["Province"], [_square(0)])

    report = compare_boundaries(
        left,
        right,
        containment_threshold=0.8,
    )

    assert report.matched_count == 0
    assert report.left_only_count == 1
    assert report.right_only_count == 1


def test_duplicate_names_assign_by_iou_not_row_order():
    far = affinity.translate(_square(0), 10.0)
    exact = _square(0)
    left = _frame(["Alpha", "Alpha"], [far, exact])
    right = _frame(["Alpha"], [exact])

    report = compare_boundaries(left, right, min_iou=0.9)

    assert report.matched_count == 1
    match = report.matches[0]
    assert match.left_index == 1
    assert match.iou == pytest.approx(1.0, abs=1e-6)
    assert [unit.index for unit in report.left_only] == [0]


def test_empty_geometry_match_has_no_fake_zero_symmetric_difference():
    from shapely.geometry import GeometryCollection

    left = _frame(["Empty"], [GeometryCollection()])
    right = _frame(["Empty"], [GeometryCollection()])

    report = compare_boundaries(left, right)

    assert report.matched_count == 1
    match = report.matches[0]
    assert match.symmetric_difference_m2 is None
    assert match.status == "geometry_mismatch"


def test_containment_requires_bidirectional_overlap():
    # 7.2x7.2 完全套在 10x10 里：min 口径会给出 1.0，双向口径只有 ~0.52。
    nested = Polygon([(0, 0), (7.2, 0), (7.2, 7.2), (0, 7.2)])
    outer = Polygon([(0, 0), (10, 0), (10, 10), (0, 10)])
    left = _frame(["Inner"], [nested])
    right = _frame(["Outer"], [outer])

    report = compare_boundaries(left, right, containment_threshold=0.8)

    assert report.matched_count == 0
    assert report.left_only_count == 1
    assert report.right_only_count == 1


def test_suffix_stripping_only_used_as_fallback():
    city = Polygon([(0, 0), (1, 0), (1, 1), (0, 1)])
    county = affinity.translate(city, 5.0)
    left = _frame(["Franklin City", "Franklin County"], [city, county])
    right = _frame(["Franklin City", "Franklin"], [city, county])

    report = compare_boundaries(left, right, min_iou=0.9)

    by_left = {match.left_index: match for match in report.matches}
    assert by_left[0].right_index == 0  # 精确名优先，不把 City 配给无后缀项
    assert by_left[1].right_index == 1  # 去后缀作为后备
    assert report.matched_count == 2
