"""Structured errors shared by the core, adapters, and MCP tools."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any


@dataclass
class GeoBoundaryError(Exception):
    """Base error carrying a stable code and recovery hints."""

    code: str
    message: str
    recoverable: bool = False
    suggestions: list[str] = field(default_factory=list)

    def __str__(self) -> str:
        return f"[{self.code}] {self.message}"

    def to_dict(self) -> dict[str, object]:
        return {
            "code": self.code,
            "message": self.message,
            "recoverable": self.recoverable,
            "suggestions": list(self.suggestions),
        }


class SourceError(GeoBoundaryError):
    def __init__(self, message: str, *, code: str = "source_error", **kwargs: Any) -> None:
        super().__init__(code=code, message=message, **kwargs)


class NotFoundError(GeoBoundaryError):
    def __init__(self, message: str, **kwargs: Any) -> None:
        super().__init__(code="not_found", message=message, **kwargs)


class ChecksumError(GeoBoundaryError):
    def __init__(self, message: str, **kwargs: Any) -> None:
        super().__init__(code="checksum_mismatch", message=message, **kwargs)


class DownloadTooLargeError(GeoBoundaryError):
    def __init__(self, message: str, **kwargs: Any) -> None:
        super().__init__(code="download_too_large", message=message, **kwargs)


class UnsafeArchiveError(GeoBoundaryError):
    def __init__(self, message: str, **kwargs: Any) -> None:
        super().__init__(code="unsafe_archive", message=message, **kwargs)


class FeatureCountMismatchError(GeoBoundaryError):
    def __init__(self, message: str, **kwargs: Any) -> None:
        super().__init__(code="feature_count_mismatch", message=message, **kwargs)


class ValidationInputError(GeoBoundaryError):
    def __init__(self, message: str, **kwargs: Any) -> None:
        super().__init__(code="invalid_input", message=message, **kwargs)


class AmbiguousRegionError(GeoBoundaryError):
    """请求命中多个区域时拒绝静默选择，并携带候选供调用方确认。"""

    candidates: list[dict[str, Any]]

    def __init__(
        self,
        message: str,
        *,
        candidates: list[dict[str, Any]],
        **kwargs: Any,
    ) -> None:
        super().__init__(code="ambiguous_region", message=message, **kwargs)
        self.candidates = candidates

    def to_dict(self) -> dict[str, object]:
        payload = super().to_dict()
        payload["candidates"] = list(self.candidates)
        return payload


class OptionalDependencyError(GeoBoundaryError):
    def __init__(self, message: str, **kwargs: Any) -> None:
        super().__init__(code="missing_optional_dependency", message=message, **kwargs)


class LicenseBlockedError(GeoBoundaryError):
    def __init__(self, message: str, **kwargs: Any) -> None:
        super().__init__(code="license_blocked", message=message, **kwargs)


class ExportError(GeoBoundaryError):
    def __init__(self, message: str, *, code: str = "export_error", **kwargs: Any) -> None:
        super().__init__(code=code, message=message, **kwargs)
