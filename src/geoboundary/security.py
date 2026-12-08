"""安全下载与解压：HTTPS、有界重试、大小上限、路径穿越拒绝、无 shell。"""

from __future__ import annotations

import contextlib
import hashlib
import os
import re
import shutil
import stat
import tempfile
import time
import zipfile
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path, PurePosixPath
from urllib.parse import urlparse

import httpx

from .errors import (
    ChecksumError,
    DownloadTooLargeError,
    NetworkTimeoutError,
    RateLimitedError,
    SourceError,
    UnsafeArchiveError,
)

DEFAULT_MAX_DOWNLOAD_BYTES = 200 * 1024 * 1024
DEFAULT_MAX_ARCHIVE_BYTES = 500 * 1024 * 1024
DEFAULT_MAX_ARCHIVE_ENTRIES = 1_000
DEFAULT_MAX_ARCHIVE_ENTRY_BYTES = 200 * 1024 * 1024
DEFAULT_MAX_COMPRESSION_RATIO = 100.0
DEFAULT_MAX_RETRIES = 2
DEFAULT_RETRY_BACKOFF = 0.5
DEFAULT_HTTP_TIMEOUT = 60.0
MAX_RETRY_DELAY = 30.0
_CHUNK_SIZE = 256 * 1024

_SECRET_QUERY_RE = re.compile(
    r"(?i)([?&](?:tk|token|access_token|api[_-]?key|apikey|key)=)[^&\s\"']+"
)
_SECRET_HEADER_RE = re.compile(
    r"(?i)(authorization\s*[:=]\s*(?:bearer|basic)\s+)[^\s,;\"']+"
)
_SECRET_USERINFO_RE = re.compile(r"(?i)(https?://)[^/@\s]+@")
_SECRET_ENV_VARS = ("TIANDITU_TOKEN",)


def safe_child_path(directory: Path, name: str) -> Path | None:
    """把 manifest 中的相对路径解析到目录内；绝对路径、`..` 或越界返回 None。"""
    candidate = Path(name)
    if candidate.is_absolute() or ".." in candidate.parts:
        return None
    try:
        root = Path(directory).resolve()
        target = (root / candidate).resolve()
    except OSError:
        return None
    return target if target.is_relative_to(root) else None


def transfer_callback(
    progress: Callable[[float, str], None] | None = None,
    is_cancelled: Callable[[], bool] | None = None,
) -> Callable[[int, int | None], None] | None:
    """构造下载回调：上报进度，并在协作式取消时中止传输。"""
    if progress is None and is_cancelled is None:
        return None

    def on_bytes(done: int, total: int | None) -> None:
        if is_cancelled is not None and is_cancelled():
            raise SourceError(
                "任务已取消",
                code="cancelled",
                recoverable=True,
            )
        if progress is not None and total:
            progress(min(done / total, 1.0), "downloading")

    return on_bytes


def redact_secrets(text: str) -> str:
    """移除文本中的凭据头、URL userinfo、查询参数与环境变量 token。"""
    redacted = _SECRET_HEADER_RE.sub(r"\1***", text)
    redacted = _SECRET_USERINFO_RE.sub(r"\1***@", redacted)
    redacted = _SECRET_QUERY_RE.sub(r"\1***", redacted)
    for name in _SECRET_ENV_VARS:
        value = os.environ.get(name, "").strip()
        if len(value) >= 4:
            redacted = redacted.replace(value, "***")
    return redacted


@dataclass(frozen=True)
class DownloadResult:
    path: Path
    sha256: str
    size_bytes: int
    content_type: str | None
    sha256_header: str | None


class _RetryableHTTPStatus(Exception):
    """内部信号：429/5xx 可重试状态，不暴露给调用方。"""

    def __init__(self, status: int, retry_after: str | None) -> None:
        super().__init__(status)
        self.status = status
        self.retry_after = retry_after


def _require_https(url: str) -> None:
    parsed = urlparse(url)
    if parsed.scheme != "https":
        raise SourceError(
            f"仅允许 HTTPS 下载，收到 {parsed.scheme or '空'} URL：{url}",
            code="insecure_url",
        )


_MAX_REDIRECTS = 5


def _open_stream(
    client: httpx.Client, url: str, *, timeout: float
) -> httpx.Response:
    """手动跟随重定向并逐跳校验 HTTPS，避免明文跳转被 httpx 静默发出。"""
    current = url
    for _ in range(_MAX_REDIRECTS + 1):
        _require_https(current)
        request = client.build_request("GET", current, timeout=timeout)
        response = client.send(request, stream=True, follow_redirects=False)
        if response.is_redirect:
            location = response.headers.get("Location")
            response.close()
            if not location:
                raise SourceError(
                    f"重定向缺少 Location：{current}",
                    code="http_error",
                    recoverable=True,
                )
            current = str(response.url.join(location))
            continue
        return response
    raise SourceError(
        f"重定向次数超过 {_MAX_REDIRECTS}：{url}",
        code="http_error",
        recoverable=True,
    )


def _retry_delay(attempt: int, retry_after: str | None, backoff: float) -> float:
    """指数退避；尊重 Retry-After（秒），并封顶以避免异常头导致长时间挂起。"""
    delay = backoff * (2**attempt)
    if retry_after is not None:
        with contextlib.suppress(ValueError):
            delay = max(delay, float(retry_after))
    return min(max(delay, 0.0), MAX_RETRY_DELAY)


def download(
    url: str,
    destination: Path,
    *,
    client: httpx.Client,
    max_bytes: int = DEFAULT_MAX_DOWNLOAD_BYTES,
    expected_sha256: str | None = None,
    max_retries: int = DEFAULT_MAX_RETRIES,
    sleep: Callable[[float], None] | None = None,
    backoff: float = DEFAULT_RETRY_BACKOFF,
    timeout: float = DEFAULT_HTTP_TIMEOUT,
    on_bytes: Callable[[int, int | None], None] | None = None,
) -> DownloadResult:
    """流式下载到私有临时文件，校验大小与 SHA-256 后原子替换目标。

    429/5xx 与超时按 ``max_retries`` 有界重试；``sleep`` 可注入以便测试不睡眠。
    每个请求都带显式超时，重试次数有上限，不会无限挂起。
    ``on_bytes`` 每写入一块数据后收到 ``(已下载字节, Content-Length 或 None)``，
    可用于进度上报或协作式取消（在回调里抛异常即中止下载）。
    """
    if max_retries < 0:
        raise ValueError("max_retries 不能为负数")
    sleep_fn = sleep or time.sleep
    _require_https(url)
    destination = Path(destination)
    destination.parent.mkdir(parents=True, exist_ok=True)
    tmp_dir = Path(tempfile.mkdtemp(prefix=".geoboundary-", dir=destination.parent))
    tmp_path = tmp_dir / "payload"
    digest = hashlib.sha256()
    size = 0
    sha256_header: str | None = None
    content_type: str | None = None
    declared_total: int | None = None
    try:
        attempt = 0
        while True:
            digest = hashlib.sha256()
            size = 0
            sha256_header = None
            content_type = None
            declared_total = None
            try:
                with contextlib.closing(
                    _open_stream(client, url, timeout=timeout)
                ) as response:
                    _require_https(str(response.url))
                    status = response.status_code
                    if status == 429 or status >= 500:
                        raise _RetryableHTTPStatus(status, response.headers.get("Retry-After"))
                    response.raise_for_status()
                    sha256_header = response.headers.get("X-Content-SHA256")
                    content_type = response.headers.get("Content-Type")
                    content_length = response.headers.get("Content-Length")
                    if content_length is not None:
                        try:
                            declared_size = int(content_length)
                        except ValueError:
                            raise SourceError(
                                f"响应 Content-Length 非法：{content_length!r}：{url}",
                                code="http_error",
                                recoverable=True,
                                suggestions=["稍后重试"],
                            ) from None
                        if declared_size > max_bytes:
                            raise DownloadTooLargeError(
                                f"响应 Content-Length={declared_size} 超过上限 {max_bytes}：{url}",
                                suggestions=["确认边界变体（simplified/full）或提高 max_bytes"],
                            )
                        declared_total = declared_size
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
                            if on_bytes is not None:
                                on_bytes(size, declared_total)
                break
            except _RetryableHTTPStatus as exc:
                if attempt >= max_retries:
                    if exc.status == 429:
                        raise RateLimitedError(
                            f"下载被限流（HTTP 429）：{url}",
                            suggestions=["退避后重试", "降低请求频率或改用缓存"],
                        ) from exc
                    raise SourceError(
                        f"下载失败，HTTP {exc.status}：{url}",
                        code="http_error",
                        recoverable=True,
                        suggestions=["稍后重试", "检查边界 ID/版本是否仍可用"],
                    ) from exc
                sleep_fn(_retry_delay(attempt, exc.retry_after, backoff))
                attempt += 1
            except httpx.TimeoutException as exc:
                if attempt >= max_retries:
                    raise NetworkTimeoutError(
                        f"下载超时（{timeout} 秒）：{url}",
                        suggestions=["检查网络后重试", "提高 timeout 后重试"],
                    ) from exc
                sleep_fn(_retry_delay(attempt, None, backoff))
                attempt += 1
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


def _normalize_entry_path(name: str) -> PurePosixPath:
    """校验并规范化 zip 条目名；拒绝 NUL、绝对、盘符、UNC 与 `..`。"""
    if not name or "\x00" in name:
        raise UnsafeArchiveError(f"压缩包包含非法条目名：{name!r}")
    pure = PurePosixPath(name.replace("\\", "/"))
    if pure.is_absolute():
        raise UnsafeArchiveError(f"压缩包包含绝对路径：{name!r}")
    parts = pure.parts
    if not parts or any(part in {"..", ""} for part in parts):
        raise UnsafeArchiveError(f"压缩包包含不安全路径：{name!r}")
    first = parts[0]
    if ":" in first or first.startswith("~"):
        raise UnsafeArchiveError(f"压缩包包含盘符或 UNC 路径：{name!r}")
    return pure


def _plan_extraction(
    infos: list[zipfile.ZipInfo],
    dest_root: Path,
    *,
    max_entries: int,
    max_total_bytes: int,
    max_entry_bytes: int,
    max_compression_ratio: float,
) -> list[tuple[zipfile.ZipInfo, Path]]:
    """只读校验全部条目；返回待写出的 (条目, 目标路径) 列表。"""
    if len(infos) > max_entries:
        raise UnsafeArchiveError(f"压缩包条目数 {len(infos)} 超过上限 {max_entries}")
    plans: list[tuple[zipfile.ZipInfo, Path]] = []
    seen: set[str] = set()
    file_names: set[str] = set()
    directory_names: set[str] = set()
    total_declared = 0
    for info in infos:
        relative = _normalize_entry_path(info.filename)
        key = relative.as_posix().casefold()
        if key in seen:
            raise UnsafeArchiveError(f"压缩包包含重复条目：{info.filename!r}")
        seen.add(key)
        if info.flag_bits & 0x1 or info.flag_bits & 0x40:
            raise UnsafeArchiveError(f"压缩包包含加密条目：{info.filename!r}")
        mode = info.external_attr >> 16
        file_type = stat.S_IFMT(mode)
        if file_type == stat.S_IFLNK:
            raise UnsafeArchiveError(f"压缩包包含符号链接：{info.filename!r}")
        if info.is_dir() or file_type == stat.S_IFDIR:
            if key in file_names:
                raise UnsafeArchiveError(f"压缩包条目与文件冲突：{info.filename!r}")
            directory_names.add(key)
            continue
        # 许多 zip 只写权限位（类型位为 0），按普通文件处理；明确的其他类型拒绝。
        if file_type not in {0, stat.S_IFREG}:
            raise UnsafeArchiveError(f"压缩包包含特殊文件条目：{info.filename!r}")
        if key in directory_names:
            raise UnsafeArchiveError(f"压缩包条目与目录冲突：{info.filename!r}")
        parts = relative.parts
        for index in range(1, len(parts)):
            ancestor = "/".join(parts[:index]).casefold()
            if ancestor in file_names:
                raise UnsafeArchiveError(f"压缩包条目与文件冲突：{info.filename!r}")
            directory_names.add(ancestor)
        file_names.add(key)
        total_declared += info.file_size
        if info.file_size > max_entry_bytes:
            raise UnsafeArchiveError(
                f"条目 {info.filename!r} 声明大小 {info.file_size} 超过上限 {max_entry_bytes}"
            )
        if total_declared > max_total_bytes:
            raise UnsafeArchiveError(f"解压总大小超过上限 {max_total_bytes}")
        if info.file_size > 0 and (
            info.compress_size == 0 or info.file_size / info.compress_size > max_compression_ratio
        ):
            raise UnsafeArchiveError(
                f"条目 {info.filename!r} 压缩比异常"
                f"（{info.file_size}/{info.compress_size}），疑似压缩炸弹"
            )
        target = (dest_root / relative.as_posix()).resolve()
        if not target.is_relative_to(dest_root):
            raise UnsafeArchiveError(f"压缩包路径逃逸：{info.filename!r}")
        plans.append((info, target))
    return plans


def _make_parents(directory: Path, dest_root: Path, created: list[Path]) -> None:
    if directory.is_dir():
        return
    missing: list[Path] = []
    current = directory
    while current != dest_root and not current.exists():
        missing.append(current)
        current = current.parent
    directory.mkdir(parents=True, exist_ok=True)
    created.extend(missing)


def _rollback(extracted: list[Path], created_dirs: list[Path]) -> None:
    """删除本次已写出的文件与新建目录，保证恶意压缩包不留下任何内容。"""
    for path in reversed(extracted):
        with contextlib.suppress(OSError):
            path.unlink(missing_ok=True)
    for directory in sorted(created_dirs, key=lambda p: len(p.parts), reverse=True):
        with contextlib.suppress(OSError):
            directory.rmdir()


def safe_extract_zip(
    archive: Path,
    destination: Path,
    *,
    max_entries: int = DEFAULT_MAX_ARCHIVE_ENTRIES,
    max_total_bytes: int = DEFAULT_MAX_ARCHIVE_BYTES,
    max_entry_bytes: int = DEFAULT_MAX_ARCHIVE_ENTRY_BYTES,
    max_compression_ratio: float = DEFAULT_MAX_COMPRESSION_RATIO,
) -> list[Path]:
    """校验全部条目后解压；失败时回滚已写文件。

    拒绝绝对路径、盘符/UNC、`..`、重复条目、符号链接、加密条目、
    特殊文件、超限条目数与声明/实际大小、以及异常压缩比（压缩炸弹）。
    """
    archive = Path(archive)
    destination = Path(destination)
    dest_root = destination.resolve()
    dest_existed = dest_root.exists()
    try:
        with zipfile.ZipFile(archive) as bundle:
            plans = _plan_extraction(
                bundle.infolist(),
                dest_root,
                max_entries=max_entries,
                max_total_bytes=max_total_bytes,
                max_entry_bytes=max_entry_bytes,
                max_compression_ratio=max_compression_ratio,
            )
            extracted: list[Path] = []
            created_dirs: list[Path] = [] if dest_existed else [dest_root]
            actual_total = 0
            try:
                for info, target in plans:
                    _make_parents(target.parent, dest_root, created_dirs)
                    sink = target.open("wb")
                    extracted.append(target)
                    entry_bytes = 0
                    with bundle.open(info) as source, sink:
                        while chunk := source.read(_CHUNK_SIZE):
                            entry_bytes += len(chunk)
                            actual_total += len(chunk)
                            if entry_bytes > max_entry_bytes:
                                raise UnsafeArchiveError(
                                    f"条目 {info.filename!r} 实际大小超过上限 {max_entry_bytes}"
                                )
                            if actual_total > max_total_bytes:
                                raise UnsafeArchiveError(f"解压总大小超过上限 {max_total_bytes}")
                            sink.write(chunk)
            except BaseException:
                _rollback(extracted, created_dirs)
                raise
            return extracted
    except zipfile.BadZipFile as exc:
        raise UnsafeArchiveError(f"无法安全读取压缩包 {archive}：{exc}") from exc
