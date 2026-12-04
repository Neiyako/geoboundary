from __future__ import annotations

from geoboundary.models import (
    CheckStatus,
    LicenseEvidence,
    QualityCheck,
    Verdict,
    derive_verdict,
)


def _check(status: CheckStatus) -> QualityCheck:
    return QualityCheck(check_id="x", category="test", status=status, message="m")


def test_license_unknown_fields_are_none():
    license = LicenseEvidence()
    assert license.commercial_use is None
    assert license.redistribution_allowed is None
    assert license.share_alike is None
    assert license.must_indicate_changes is None
    assert license.special_use is None


def test_verdict_passed():
    assert derive_verdict([_check(CheckStatus.PASS)]) is Verdict.PASSED


def test_verdict_failed_wins():
    verdict = derive_verdict([_check(CheckStatus.PASS), _check(CheckStatus.FAIL)])
    assert verdict is Verdict.FAILED


def test_verdict_warnings():
    verdict = derive_verdict([_check(CheckStatus.PASS), _check(CheckStatus.WARN)])
    assert verdict is Verdict.PASSED_WITH_WARNINGS


def test_verdict_not_run_outranks_warning():
    verdict = derive_verdict([_check(CheckStatus.WARN), _check(CheckStatus.NOT_RUN)])
    assert verdict is Verdict.INSUFFICIENT_EVIDENCE
    verdict = derive_verdict([_check(CheckStatus.WARN), _check(CheckStatus.SKIPPED)])
    assert verdict is Verdict.INSUFFICIENT_EVIDENCE


def test_verdict_not_run_is_not_pass():
    verdict = derive_verdict([_check(CheckStatus.PASS), _check(CheckStatus.NOT_RUN)])
    assert verdict is Verdict.INSUFFICIENT_EVIDENCE


def test_verdict_empty_is_insufficient():
    assert derive_verdict([]) is Verdict.INSUFFICIENT_EVIDENCE
