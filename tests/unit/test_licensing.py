from __future__ import annotations

import pytest

from geoboundary.errors import LicenseBlockedError
from geoboundary.licensing import (
    ensure_exportable,
    license_flags,
    license_is_unknown,
    summarize_licenses,
)
from geoboundary.models import LicenseEvidence


def _evidence(name: str, *, attribution: str | None = None) -> LicenseEvidence:
    return LicenseEvidence(
        name=name,
        attribution=attribution,
        **license_flags(name),
    )


def test_cc_by_summary():
    summary = summarize_licenses(
        [_evidence("Creative Commons Attribution 3.0 IGO", attribution="Government")]
    )
    assert summary.blocked is False
    assert summary.obligations.share_alike is False
    assert summary.obligations.must_indicate_changes is True
    assert summary.obligations.commercial_use is True
    assert summary.obligations.redistribution_allowed is True
    assert summary.obligations.attribution == ["Government"]
    assert summary.unknown == []


def test_odbl_share_alike_warning():
    summary = summarize_licenses([_evidence("ODbL 1.0")])
    assert summary.obligations.share_alike is True
    assert any("share-alike" in warning for warning in summary.warnings)
    assert any("ODbL" in warning for warning in summary.warnings)


def test_unknown_license_blocks_by_default():
    summary = summarize_licenses([_evidence("Mystery License 9.9")])
    assert summary.blocked is True
    assert summary.unknown
    with pytest.raises(LicenseBlockedError):
        ensure_exportable(summary)


def test_na_license_is_unknown():
    evidence = LicenseEvidence(name="NA")
    assert license_is_unknown(evidence) is not None
    summary = summarize_licenses([evidence])
    assert summary.blocked is True


def test_unknown_can_be_confirmed():
    summary = summarize_licenses(
        [_evidence("Mystery License 9.9")], allow_unknown=True
    )
    assert summary.blocked is False
    assert summary.unknown


def test_redistribution_forbidden_blocks_even_when_confirmed():
    evidence = LicenseEvidence(
        name="All Rights Reserved",
        redistribution_allowed=False,
        commercial_use=False,
        share_alike=None,
    )
    summary = summarize_licenses([evidence], allow_unknown=True)
    assert summary.blocked is True
    assert any("不允许再分发" in reason for reason in summary.block_reasons)


def test_missing_license_evidence_blocks():
    summary = summarize_licenses([])
    assert summary.blocked is True
    assert any("没有许可证据" in reason for reason in summary.block_reasons)


def test_mixed_licenses_union_obligations():
    summary = summarize_licenses(
        [
            _evidence("Creative Commons Attribution 4.0", attribution="geoBoundaries"),
            _evidence("ODbL 1.0", attribution="OpenStreetMap contributors"),
        ]
    )
    assert summary.obligations.share_alike is True
    assert summary.obligations.attribution == [
        "geoBoundaries",
        "OpenStreetMap contributors",
    ]
    assert any("2 种不同许可" in warning for warning in summary.warnings)
    assert summary.blocked is False


@pytest.mark.parametrize(
    "name",
    [
        "CC BY-NC 4.0",
        "Creative Commons Attribution-NonCommercial 4.0",
        "CC BY-ND 4.0",
        "Creative Commons Attribution-NoDerivatives 4.0",
    ],
)
def test_noncommercial_and_noderivatives_are_not_permissive(name):
    flags = license_flags(name)
    assert flags == {
        "commercial_use": None,
        "redistribution_allowed": None,
        "share_alike": None,
        "must_indicate_changes": None,
        "special_use": None,
    }
    summary = summarize_licenses([_evidence(name)])
    assert summary.blocked is True
    assert summary.unknown
    assert any("NonCommercial" in reason for reason in summary.unknown)


def test_partial_license_flags_fail_closed():
    evidence = LicenseEvidence(
        name="Proprietary Data License v9",
        commercial_use=True,
        share_alike=False,
        redistribution_allowed=None,
    )
    assert license_is_unknown(evidence) is not None
    summary = summarize_licenses([evidence])
    assert summary.blocked is True


def test_flags_diverging_from_name_mapping_fail_closed():
    evidence = LicenseEvidence(
        name="Creative Commons Attribution 4.0",
        commercial_use=True,
        redistribution_allowed=True,
        share_alike=True,
    )
    assert license_is_unknown(evidence) is not None


def test_same_license_keeps_distinct_attributions():
    summary = summarize_licenses(
        [
            _evidence("Creative Commons Attribution 4.0", attribution="Dataset A"),
            _evidence("Creative Commons Attribution 4.0", attribution="Dataset B"),
        ]
    )
    assert summary.blocked is False
    assert summary.obligations.attribution == ["Dataset A", "Dataset B"]
