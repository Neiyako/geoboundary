"""许可账本：逐条证据聚合为复合输出义务，未知许可不默认允许。"""

from __future__ import annotations

import re
from collections.abc import Sequence

from .errors import LicenseBlockedError
from .models import LicenseEvidence, LicenseObligations, LicenseSummary

UNKNOWN_LICENSE_TOKENS = {"", "na", "n/a", "none", "null", "unknown", "not specified"}
UNKNOWN_LICENSE_REASON = "许可缺失或不在标准映射中；不能默认视为允许"
_RESTRICTED_PATTERNS = (
    re.compile(r"\bnon[- ]?commercial\b"),
    re.compile(r"\bby[- ]?nc\b"),
    re.compile(r"\bnc\b"),
    re.compile(r"\bno[- ]?deriv(?:ative)?s?\b"),
    re.compile(r"\bby[- ]?nd\b"),
    re.compile(r"\bnd\b"),
)


def _has_restricted_terms(normalized: str) -> bool:
    return any(pattern.search(normalized) for pattern in _RESTRICTED_PATTERNS)


def license_flags(name: str | None) -> dict[str, bool | None]:
    """把标准许可名映射为义务标志；非标准许可保持 None，等待人工复核。"""
    if name is None:
        return {
            "commercial_use": None,
            "redistribution_allowed": None,
            "share_alike": None,
            "must_indicate_changes": None,
            "special_use": None,
        }
    normalized = name.casefold()
    if _has_restricted_terms(normalized):
        # NC/ND 的义务无法用当前 flags 完整表达；保守地保持未知，等待人工复核。
        return {
            "commercial_use": None,
            "redistribution_allowed": None,
            "share_alike": None,
            "must_indicate_changes": None,
            "special_use": None,
        }
    if "open database license" in normalized or "odbl" in normalized:
        return {
            "commercial_use": True,
            "redistribution_allowed": True,
            "share_alike": True,
            "must_indicate_changes": True,
            "special_use": True,
        }
    if normalized.startswith("public domain") or "cc0" in normalized:
        return {
            "commercial_use": True,
            "redistribution_allowed": True,
            "share_alike": False,
            "must_indicate_changes": False,
            "special_use": False,
        }
    if "attribution-sharealike" in normalized or "by-sa" in normalized:
        return {
            "commercial_use": True,
            "redistribution_allowed": True,
            "share_alike": True,
            "must_indicate_changes": True,
            "special_use": False,
        }
    if "creative commons attribution" in normalized or "cc by" in normalized:
        return {
            "commercial_use": True,
            "redistribution_allowed": True,
            "share_alike": False,
            "must_indicate_changes": True,
            "special_use": False,
        }
    return {
        "commercial_use": None,
        "redistribution_allowed": None,
        "share_alike": None,
        "must_indicate_changes": None,
        "special_use": None,
    }


def license_is_unknown(evidence: LicenseEvidence) -> str | None:
    """返回未知原因；None 表示该许可已被标准映射覆盖且证据完整。"""
    name = (evidence.name or "").strip()
    if name.casefold() in UNKNOWN_LICENSE_TOKENS:
        return UNKNOWN_LICENSE_REASON
    if _has_restricted_terms(name.casefold()):
        return (
            "许可含 NonCommercial/NoDerivatives 限制；现有义务模型无法完整表达，"
            "需人工复核"
        )
    mapped = license_flags(name)
    core_flags = ("commercial_use", "redistribution_allowed", "share_alike")
    if all(mapped[flag] is None for flag in core_flags):
        return f"许可 {name!r} 未在标准映射中验证；无法确认再分发义务"
    for flag in core_flags:
        actual = getattr(evidence, flag)
        expected = mapped[flag]
        if actual is None:
            return f"许可 {name!r} 缺少 {flag} 证据；不能默认视为允许"
        if expected is not None and actual != expected:
            return (
                f"许可 {name!r} 的 {flag}={actual!r} 与标准映射 {expected!r} 不一致；"
                "需人工复核原文"
            )
    return None


def _combine_bool(values: Sequence[bool | None]) -> bool | None:
    if not values:
        return None
    if any(value is False for value in values):
        return False
    if any(value is None for value in values):
        return None
    return True


def summarize_licenses(
    licenses: Sequence[LicenseEvidence],
    *,
    allow_unknown: bool = False,
) -> LicenseSummary:
    """聚合许可证据；返回义务并集与阻断原因，不修改调用方输入。"""
    unique: list[LicenseEvidence] = []
    seen: set[tuple[str | None, str | None, str | None]] = set()
    for evidence in licenses:
        key = (evidence.name, evidence.url, evidence.attribution)
        if key in seen:
            continue
        seen.add(key)
        unique.append(evidence)

    unknown: list[str] = []
    block_reasons: list[str] = []
    warnings: list[str] = []
    if not unique:
        block_reasons.append("没有许可证据，不能默认视为允许")
    for evidence in unique:
        reason = license_is_unknown(evidence)
        if reason is not None:
            label = evidence.name or "<缺失>"
            unknown.append(f"{label}: {reason}")
            if not allow_unknown:
                block_reasons.append(f"许可 {label!r} 未知或未验证，导出已阻断")
        if evidence.redistribution_allowed is False:
            block_reasons.append(
                f"许可 {evidence.name!r} 明确不允许再分发，不能导出"
            )

    attributions: list[str] = []
    for evidence in unique:
        if evidence.attribution and evidence.attribution not in attributions:
            attributions.append(evidence.attribution)

    share_alike = any(evidence.share_alike is True for evidence in unique)
    must_indicate_changes = any(
        evidence.must_indicate_changes is True for evidence in unique
    )
    commercial = _combine_bool([evidence.commercial_use for evidence in unique])
    redistribution = _combine_bool(
        [evidence.redistribution_allowed for evidence in unique]
    )

    names = {evidence.name for evidence in unique if evidence.name}
    if len(names) > 1:
        warnings.append(
            f"输出包含 {len(names)} 种不同许可："
            f"{', '.join(sorted(names))}；义务已取并集，不得静默合并"
        )
    if share_alike:
        warnings.append(
            "存在 share-alike 义务：派生数据库需以相同许可发布，"
            "并说明修改内容"
        )
        if any(
            "odbl" in (evidence.name or "").casefold()
            or "open database license" in (evidence.name or "").casefold()
            for evidence in unique
        ):
            warnings.append(
                "ODbL 1.0 share-alike：公开使用派生数据库时需保留 ODbL 许可与署名，"
                "不得附加额外限制"
            )
    if attributions:
        warnings.append(
            f"输出必须保留 {len(attributions)} 条署名/归属信息，见 license summary"
        )

    summary = LicenseSummary(
        licenses=unique,
        obligations=LicenseObligations(
            attribution=attributions,
            share_alike=share_alike,
            must_indicate_changes=must_indicate_changes,
            commercial_use=commercial,
            redistribution_allowed=redistribution,
        ),
        unknown=unknown,
        blocked=bool(block_reasons),
        block_reasons=block_reasons,
        warnings=warnings,
    )
    return summary


def ensure_exportable(summary: LicenseSummary) -> None:
    """许可门禁：阻断时抛出带证据的结构化错误。"""
    if summary.blocked:
        raise LicenseBlockedError(
            "；".join(summary.block_reasons),
            recoverable=False,
            suggestions=[
                "向用户确认许可原文后显式设置 confirm_unknown_license",
                "改用许可明确的来源",
            ],
        )


__all__ = [
    "UNKNOWN_LICENSE_REASON",
    "UNKNOWN_LICENSE_TOKENS",
    "ensure_exportable",
    "license_flags",
    "license_is_unknown",
    "summarize_licenses",
]
