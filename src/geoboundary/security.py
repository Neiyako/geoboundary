"""安全下载与解压：HTTPS、大小上限、路径穿越拒绝、无 shell。"""

from __future__ import annotations

import hashlib
import os
import shutil
import stat
import tempfile
import zipfile
from dataclasses import dataclass
from pathlib import Path, PurePosixPath
from urllib.parse import urlparse

import httpx

from .errors import (
    ChecksumError,
    DownloadTooLargeError,
    SourceError,
    UnsafeArchiveError,
)

DEFAULT_MAX_DOWNLOAD_BYTES = 200 * 1024 * 1024
DEFAULT_MAX_ARCHIVE_BYTES = 500 * 1024 * 1024
DEFAULT_MAX_ARCHIVE_ENTRIES = 1_000
DEFAULT_MAX_ARCHIVE_ENTRY_BYTES = 200 * 1024 * 1024
_CHUNK_SIZE = 256 * 1024


@dataclass(frozen=True)
class DownloadResult:
    path: Path
    sha256: str
    size_bytes: int
    content_type: str | None
    sha256_header: str | None


def _require_https(url: str) -> None:
    parsed = urlparse(url)
    if parsed.scheme != "https":
        raise SourceError(
            f"仅允许 HTTPS 下载，收到 {parsed.scheme or '空'} URL：{url}",
            code="insecure_url",
        )


def download(
    url: str,
    destination: Path,
    *,
    client: httpx.Client,
    max_bytes: int = DEFAULT_MAX_DOWNLOAD_BYTES,
    expected_sha256: str | None = None,
) -> DownloadResult:
    """流式下载到私有临时文件，校验大小与 SHA-256 后原子替换目标。"""
    _require_https(url)
    destination = Path(destination)
    destination.parent.mkdir(parents=True, exist_ok=True)
    tmp_dir = Path(tempfile.mkdtemp(prefix=".geoboundary-", dir=destination.parent))
    tmp_path = tmp_dir / "payload"
    digest = hashlib.sha256()
    size = 0
    sha256_header: str | None = None
    content_type: str | None = None
    try:
        try:
            with client.stream("GET", url, follow_redirects=True, timeout=60.0) as response:
                _require_https(str(response.url))
                response.raise_for_status()
                sha256_header = response.headers.get("X-Content-SHA256")
                content_type = response.headers.get("Content-Type")
                content_length = response.headers.get("Content-Length")
                if content_length is not None and int(content_length) > max_bytes:
                    raise DownloadTooLargeError(
                        f"响应 Content-Length={content_length} 超过上限 {max_bytes}：{url}",
                        suggestions=["确认边界变体（simplified/full）或提高 max_bytes"],
                    )
                with tmp_path.open("wb") as handle:
                    for chunk in response.iter_bytes(_CHUNK_SIZE):
                        size += len(chunk)
                        if size > max_bytes:
                            raise DownloadTooLargeError(
                                f"下载超过上限 {max_bytes} 字节：{url}",
                                suggestions=[
                                    "改用 simplified 变体",
                                    "提高 max_bytes 后重试",
                                ],
                            )
                        digest.update(chunk)
                        handle.write(chunk)
        except httpx.HTTPStatusError as exc:
            raise SourceError(
                f"下载失败，HTTP {exc.response.status_code}：{url}",
                code="http_error",
                recoverable=True,
                suggestions=["稍后重试", "检查边界 ID/版本是否仍可用"],
            ) from exc
        except httpx.HTTPError as exc:
            raise SourceError(
                f"网络错误：{exc}",
                code="network_error",
                recoverable=True,
                suggestions=["检查网络后重试"],
            ) from exc

        computed = digest.hexdigest()
        expected = expected_sha256 or sha256_header
        if expected:
            expected_norm = expected.strip().lower()
            if computed != expected_norm:
                raise ChecksumError(
                    f"SHA-256 不匹配：期望 {expected_norm}，实际 {computed}（{url}）",
                    suggestions=["重新下载", "检查上游快照是否变化"],
                )

        os.replace(tmp_path, destination)
    finally:
        shutil.rmtree(tmp_dir, ignore_errors=True)
    return DownloadResult(
        path=destination,
        sha256=computed,
        size_bytes=size,
        content_type=content_type,
        sha256_header=sha256_header,
    )


def verify_sha256(path: Path, expected: str) -> str:
    digest = hashlib.sha256()
    with Path(path).open("rb") as handle:
        for chunk in iter(lambda: handle.read(_CHUNK_SIZE), b""):
            digest.update(chunk)
    computed = digest.hexdigest()
    if computed != expected.strip().lower():
        raise ChecksumError(
            f"SHA-256 不匹配：期望 {expected}，实际 {computed}",
            suggestions=["重新获取文件"],
        )
    return computed


def _entry_is_safe(name: str) -> bool:
    pure = PurePosixPath(name.replace("\\", "/"))
    if pure.is_absolute():
        return False
    if any(part in {"..", ""} for part in pure.parts):
        return False
    # Windows 盘符/UNC 路径
    return not (pure.parts and (":" in pure.parts[0] or pure.parts[0].startswith("~")))


def safe_extract_zip(
    archive: Path,
    destination: Path,
    *,
    max_entries: int = DEFAULT_MAX_ARCHIVE_ENTRIES,
    max_total_bytes: int = DEFAULT_MAX_ARCHIVE_BYTES,
    max_entry_bytes: int = DEFAULT_MAX_ARCHIVE_ENTRY_BYTES,
) -> list[Path]:
    """拒绝绝对路径、`..`、符号链接、加密条目与超限压缩包。"""
    archive = Path(archive)
    destination = Path(destination)
    destination.mkdir(parents=True, exist_ok=True)
    dest_root = destination.resolve()
    extracted: list[Path] = []

    with zipfile.ZipFile(archive) as bundle:
        infos = bundle.infolist()
        if len(infos) > max_entries:
            raise UnsafeArchiveError(
                f"压缩包条目数 {len(infos)} 超过上限 {max_entries}",
            )
        total = 0
        for info in infos:
            if not _entry_is_safe(info.filename):
                raise UnsafeArchiveError(f"压缩包包含不安全路径：{info.filename!r}")
            if info.flag_bits & 0x1:
                raise UnsafeArchiveError(f"压缩包包含加密条目：{info.filename!r}")
            mode = info.external_attr >> 16
            if stat.S_ISLNK(mode):
                raise UnsafeArchiveError(f"压缩包包含符号链接：{info.filename!r}")
            if info.is_dir():
                continue
            total += info.file_size
            if info.file_size > max_entry_bytes:
                raise UnsafeArchiveError(
                    f"条目 {info.filename!r} 大小 {info.file_size} "
                    f"超过上限 {max_entry_bytes}",
                )
            if total > max_total_bytes:
                raise UnsafeArchiveError(f"解压总大小超过上限 {max_total_bytes}")

        for info in infos:
            if info.is_dir():
                continue
            relative = PurePosixPath(info.filename.replace("\\", "/"))
            target = (dest_root / relative).resolve()
            if not target.is_relative_to(dest_root):
                raise UnsafeArchiveError(f"压缩包路径逃逸：{info.filename!r}")
            target.parent.mkdir(parents=True, exist_ok=True)
            with bundle.open(info) as source, target.open("wb") as sink:
                shutil.copyfileobj(source, sink)
            extracted.append(target)

    return extracted
