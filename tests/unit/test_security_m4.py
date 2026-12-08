from __future__ import annotations

import hashlib
import stat
import struct
import warnings
import zipfile
from collections.abc import Callable
from pathlib import Path

import httpx
import pytest

from geoboundary.errors import (
    NetworkTimeoutError,
    RateLimitedError,
    SourceError,
    UnsafeArchiveError,
)
from geoboundary.security import download, safe_extract_zip

URL = "https://example.test/data.bin"
Handler = Callable[[httpx.Request], httpx.Response]


def _client(handler: Handler) -> httpx.Client:
    return httpx.Client(transport=httpx.MockTransport(handler))


# ---------------------------------------------------------------------------
# download: retries, rate limiting, timeouts, HTTPS
# ---------------------------------------------------------------------------


def test_download_retries_429_then_succeeds(tmp_path: Path) -> None:
    attempts: list[int] = []
    sleeps: list[float] = []

    def handler(request: httpx.Request) -> httpx.Response:
        attempts.append(1)
        if len(attempts) < 3:
            return httpx.Response(429, headers={"Retry-After": "0"})
        return httpx.Response(200, content=b"payload")

    destination = tmp_path / "out.bin"
    result = download(URL, destination, client=_client(handler), sleep=sleeps.append)

    assert len(attempts) == 3
    assert len(sleeps) == 2
    assert all(delay >= 0 for delay in sleeps)
    assert destination.read_bytes() == b"payload"
    assert result.sha256 == hashlib.sha256(b"payload").hexdigest()


def test_download_429_exhausted_rate_limited(tmp_path: Path) -> None:
    attempts: list[int] = []
    sleeps: list[float] = []

    def handler(request: httpx.Request) -> httpx.Response:
        attempts.append(1)
        return httpx.Response(429, headers={"Retry-After": "1"})

    destination = tmp_path / "out.bin"
    with pytest.raises(RateLimitedError) as excinfo:
        download(URL, destination, client=_client(handler), sleep=sleeps.append)

    assert excinfo.value.code == "rate_limited"
    assert excinfo.value.recoverable is True
    assert excinfo.value.suggestions
    assert len(attempts) == 3  # 1 次初始 + 默认 2 次重试
    assert len(sleeps) == 2
    assert not destination.exists()


def test_download_5xx_retried_then_succeeds(tmp_path: Path) -> None:
    attempts: list[int] = []

    def handler(request: httpx.Request) -> httpx.Response:
        attempts.append(1)
        if len(attempts) == 1:
            return httpx.Response(503)
        return httpx.Response(200, content=b"ok")

    result = download(URL, tmp_path / "out.bin", client=_client(handler), sleep=lambda _: None)
    assert len(attempts) == 2
    assert result.size_bytes == 2


def test_download_5xx_exhausted_http_error(tmp_path: Path) -> None:
    attempts: list[int] = []

    def handler(request: httpx.Request) -> httpx.Response:
        attempts.append(1)
        return httpx.Response(502)

    with pytest.raises(SourceError) as excinfo:
        download(
            URL,
            tmp_path / "out.bin",
            client=_client(handler),
            sleep=lambda _: None,
        )
    assert excinfo.value.code == "http_error"
    assert excinfo.value.recoverable is True
    assert len(attempts) == 3
    assert not (tmp_path / "out.bin").exists()


def test_download_timeout_retried_then_succeeds(tmp_path: Path) -> None:
    attempts: list[int] = []

    def handler(request: httpx.Request) -> httpx.Response:
        attempts.append(1)
        if len(attempts) == 1:
            raise httpx.ConnectTimeout("connect timed out", request=request)
        return httpx.Response(200, content=b"ok")

    result = download(URL, tmp_path / "out.bin", client=_client(handler), sleep=lambda _: None)
    assert len(attempts) == 2
    assert result.size_bytes == 2


def test_download_timeout_exhausted_network_timeout(tmp_path: Path) -> None:
    attempts: list[int] = []

    def handler(request: httpx.Request) -> httpx.Response:
        attempts.append(1)
        raise httpx.ReadTimeout("read timed out", request=request)

    destination = tmp_path / "out.bin"
    with pytest.raises(NetworkTimeoutError) as excinfo:
        download(URL, destination, client=_client(handler), sleep=lambda _: None)

    assert excinfo.value.code == "timeout"
    assert excinfo.value.recoverable is True
    assert excinfo.value.suggestions
    assert len(attempts) == 3
    assert not destination.exists()


def test_download_max_retries_zero_does_not_retry(tmp_path: Path) -> None:
    attempts: list[int] = []
    sleeps: list[float] = []

    def handler(request: httpx.Request) -> httpx.Response:
        attempts.append(1)
        return httpx.Response(429)

    with pytest.raises(RateLimitedError):
        download(
            URL,
            tmp_path / "out.bin",
            client=_client(handler),
            max_retries=0,
            sleep=sleeps.append,
        )
    assert len(attempts) == 1
    assert sleeps == []


def test_download_404_not_retried(tmp_path: Path) -> None:
    attempts: list[int] = []
    sleeps: list[float] = []

    def handler(request: httpx.Request) -> httpx.Response:
        attempts.append(1)
        return httpx.Response(404)

    with pytest.raises(SourceError) as excinfo:
        download(URL, tmp_path / "out.bin", client=_client(handler), sleep=sleeps.append)
    assert excinfo.value.code == "http_error"
    assert len(attempts) == 1
    assert sleeps == []


def test_download_rejects_redirect_downgrade_to_http(tmp_path: Path) -> None:
    seen: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(str(request.url))
        if request.url.scheme == "https":
            return httpx.Response(302, headers={"Location": "http://insecure.test/payload"})
        return httpx.Response(200, content=b"data")

    destination = tmp_path / "out.bin"
    with pytest.raises(SourceError) as excinfo:
        download(URL, destination, client=_client(handler))
    assert excinfo.value.code == "insecure_url"
    assert not destination.exists()
    # 必须在发出明文请求之前拒绝，而不是先请求再检查最终 URL。
    assert not any(url.startswith("http://") for url in seen)


def test_download_follows_https_redirect(tmp_path: Path) -> None:
    seen: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(str(request.url))
        if request.url.path == "/data.bin":
            return httpx.Response(302, headers={"Location": "https://cdn.test/payload"})
        return httpx.Response(200, content=b"data")

    destination = tmp_path / "out.bin"
    result = download(URL, destination, client=_client(handler))
    assert result.size_bytes == 4
    assert destination.read_bytes() == b"data"
    assert seen == [URL, "https://cdn.test/payload"]


def test_download_applies_explicit_timeout(tmp_path: Path) -> None:
    captured: dict[str, float] = {}

    def handler(request: httpx.Request) -> httpx.Response:
        timeout = request.extensions.get("timeout")
        assert isinstance(timeout, dict)
        captured.update(timeout)
        return httpx.Response(200, content=b"ok")

    download(URL, tmp_path / "out.bin", client=_client(handler), timeout=12.5)
    assert captured == {"connect": 12.5, "read": 12.5, "write": 12.5, "pool": 12.5}


# ---------------------------------------------------------------------------
# safe_extract_zip: malicious archives built locally
# ---------------------------------------------------------------------------


def _make_zip(
    tmp_path: Path,
    entries: list[tuple[str, bytes]],
    *,
    compression: int = zipfile.ZIP_STORED,
) -> Path:
    archive = tmp_path / "archive.zip"
    with zipfile.ZipFile(archive, "w", compression=compression) as bundle:
        for name, data in entries:
            bundle.writestr(name, data)
    return archive


def _patch_central_field(archive: Path, name: str, offset: int, fmt: str, value: int) -> None:
    """改写中央目录中指定条目的字段，用于伪造恶意 zip 元数据。"""
    data = bytearray(archive.read_bytes())
    eocd = data.rfind(b"PK\x05\x06")
    assert eocd >= 0
    (cd_offset,) = struct.unpack_from("<I", data, eocd + 16)
    pos = cd_offset
    while data[pos : pos + 4] == b"PK\x01\x02":
        name_len = struct.unpack_from("<H", data, pos + 28)[0]
        extra_len = struct.unpack_from("<H", data, pos + 30)[0]
        comment_len = struct.unpack_from("<H", data, pos + 32)[0]
        entry_name = bytes(data[pos + 46 : pos + 46 + name_len]).decode("utf-8")
        if entry_name == name:
            struct.pack_into(fmt, data, pos + offset, value)
            archive.write_bytes(data)
            return
        pos += 46 + name_len + extra_len + comment_len
    raise AssertionError(f"entry {name!r} not found in {archive}")


def _files_under(root: Path) -> list[Path]:
    return [path for path in root.rglob("*") if path.is_file()] if root.exists() else []


def test_extract_rejects_parent_traversal_and_writes_nothing(tmp_path: Path) -> None:
    archive = _make_zip(tmp_path, [("safe.txt", b"ok"), ("../evil.txt", b"evil")])
    destination = tmp_path / "out"
    with pytest.raises(UnsafeArchiveError) as excinfo:
        safe_extract_zip(archive, destination)
    assert excinfo.value.code == "unsafe_archive"
    assert _files_under(destination) == []
    assert not (tmp_path / "evil.txt").exists()


@pytest.mark.parametrize(
    "name",
    [
        "/abs/evil.txt",
        "C:/evil.txt",
        "C:evil.txt",
        "\\\\server\\share\\evil.txt",
    ],
)
def test_extract_rejects_absolute_drive_and_unc_paths(tmp_path: Path, name: str) -> None:
    archive = _make_zip(tmp_path, [(name, b"x")])
    destination = tmp_path / "out"
    with pytest.raises(UnsafeArchiveError):
        safe_extract_zip(archive, destination)
    assert _files_under(destination) == []


def test_extract_rejects_symlink_entry(tmp_path: Path) -> None:
    archive = tmp_path / "archive.zip"
    info = zipfile.ZipInfo("link")
    info.external_attr = (stat.S_IFLNK | 0o777) << 16
    with zipfile.ZipFile(archive, "w") as bundle:
        bundle.writestr(info, "target")
    destination = tmp_path / "out"
    with pytest.raises(UnsafeArchiveError):
        safe_extract_zip(archive, destination)
    assert _files_under(destination) == []


def test_extract_rejects_duplicate_entries(tmp_path: Path) -> None:
    archive = tmp_path / "archive.zip"
    with warnings.catch_warnings():
        warnings.simplefilter("ignore", UserWarning)
        with zipfile.ZipFile(archive, "w") as bundle:
            bundle.writestr("dup.txt", b"one")
            bundle.writestr("dup.txt", b"two")
    destination = tmp_path / "out"
    with pytest.raises(UnsafeArchiveError):
        safe_extract_zip(archive, destination)
    assert _files_under(destination) == []


def test_extract_rejects_backslash_normalized_duplicate(tmp_path: Path) -> None:
    archive = _make_zip(tmp_path, [("dir/file.txt", b"one"), ("dir\\file.txt", b"two")])
    with pytest.raises(UnsafeArchiveError):
        safe_extract_zip(archive, tmp_path / "out")


def test_extract_rejects_encrypted_entry(tmp_path: Path) -> None:
    archive = _make_zip(tmp_path, [("secret.txt", b"x")])
    _patch_central_field(archive, "secret.txt", 8, "<H", 0x1)
    destination = tmp_path / "out"
    with pytest.raises(UnsafeArchiveError):
        safe_extract_zip(archive, destination)
    assert _files_under(destination) == []


def test_extract_rejects_oversized_declared_size(tmp_path: Path) -> None:
    archive = _make_zip(tmp_path, [("big.bin", b"tiny")])
    _patch_central_field(archive, "big.bin", 24, "<I", 500_000_000)
    destination = tmp_path / "out"
    with pytest.raises(UnsafeArchiveError):
        safe_extract_zip(archive, destination)
    assert _files_under(destination) == []


def test_extract_rejects_high_compression_ratio(tmp_path: Path) -> None:
    archive = tmp_path / "bomb.zip"
    with zipfile.ZipFile(archive, "w", compression=zipfile.ZIP_DEFLATED) as bundle:
        bundle.writestr("zeros.bin", b"\x00" * (1024 * 1024))
    destination = tmp_path / "out"
    with pytest.raises(UnsafeArchiveError):
        safe_extract_zip(archive, destination)
    assert _files_under(destination) == []


def test_extract_rejects_excessive_entry_count(tmp_path: Path) -> None:
    archive = _make_zip(tmp_path, [(f"f{i}.txt", b"x") for i in range(5)])
    with pytest.raises(UnsafeArchiveError):
        safe_extract_zip(archive, tmp_path / "out", max_entries=3)


def test_extract_rejects_entry_over_size_cap(tmp_path: Path) -> None:
    archive = _make_zip(tmp_path, [("big.txt", b"12345")])
    with pytest.raises(UnsafeArchiveError):
        safe_extract_zip(archive, tmp_path / "out", max_entry_bytes=4)


def test_extract_rejects_file_directory_conflict(tmp_path: Path) -> None:
    archive = _make_zip(tmp_path, [("a", b"x"), ("a/b", b"y")])
    destination = tmp_path / "out"
    with pytest.raises(UnsafeArchiveError):
        safe_extract_zip(archive, destination)
    assert _files_under(destination) == []


def test_extract_rolls_back_partial_files_on_corrupt_entry(tmp_path: Path) -> None:
    archive = _make_zip(tmp_path, [("dir/good.txt", b"good"), ("dir/bad.txt", b"bad")])
    _patch_central_field(archive, "dir/bad.txt", 16, "<I", 0)  # 错误 CRC
    destination = tmp_path / "out"
    with pytest.raises(UnsafeArchiveError):
        safe_extract_zip(archive, destination)
    assert _files_under(destination) == []
    assert not destination.exists()


def test_extract_safe_archive(tmp_path: Path) -> None:
    archive = _make_zip(tmp_path, [("dir/file.txt", b"ok")])
    destination = tmp_path / "out"
    files = safe_extract_zip(archive, destination)
    target = (destination / "dir" / "file.txt").resolve()
    assert files == [target]
    assert target.read_text() == "ok"
