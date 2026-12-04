from __future__ import annotations

import hashlib
import stat
import zipfile
from pathlib import Path

import httpx
import pytest

from geoboundary.errors import (
    ChecksumError,
    DownloadTooLargeError,
    SourceError,
    UnsafeArchiveError,
)
from geoboundary.security import download, safe_extract_zip, verify_sha256


def test_download_rejects_http(tmp_path):
    client = httpx.Client(transport=httpx.MockTransport(lambda request: httpx.Response(200)))
    with pytest.raises(SourceError) as excinfo:
        download("http://example.test/x", tmp_path / "x", client=client)
    assert excinfo.value.code == "insecure_url"


def test_download_size_cap(tmp_path):
    client = httpx.Client(
        transport=httpx.MockTransport(lambda request: httpx.Response(200, content=b"abcdef"))
    )
    with pytest.raises(DownloadTooLargeError):
        download(
            "https://example.test/x",
            tmp_path / "x",
            client=client,
            max_bytes=3,
        )
    assert not (tmp_path / "x").exists()


def test_download_checksum_mismatch(tmp_path):
    client = httpx.Client(
        transport=httpx.MockTransport(
            lambda request: httpx.Response(
                200,
                content=b"data",
                headers={"X-Content-SHA256": "0" * 64},
            )
        )
    )
    with pytest.raises(ChecksumError):
        download("https://example.test/x", tmp_path / "x", client=client)
    assert not (tmp_path / "x").exists()


def test_verify_sha256(tmp_path):
    target = tmp_path / "x"
    target.write_bytes(b"data")
    expected = hashlib.sha256(b"data").hexdigest()
    assert verify_sha256(target, expected) == expected
    with pytest.raises(ChecksumError):
        verify_sha256(target, "0" * 64)


def _zip(tmp_path: Path, entries: list[tuple[str, bytes]]) -> Path:
    archive = tmp_path / "archive.zip"
    with zipfile.ZipFile(archive, "w") as bundle:
        for name, data in entries:
            bundle.writestr(name, data)
    return archive


def test_extract_rejects_parent_traversal(tmp_path):
    archive = _zip(tmp_path, [("../evil.txt", b"x")])
    with pytest.raises(UnsafeArchiveError):
        safe_extract_zip(archive, tmp_path / "out")
    assert not (tmp_path / "evil.txt").exists()


def test_extract_rejects_absolute_path(tmp_path):
    archive = _zip(tmp_path, [("/tmp/evil.txt", b"x")])
    with pytest.raises(UnsafeArchiveError):
        safe_extract_zip(archive, tmp_path / "out")


def test_extract_rejects_symlink(tmp_path):
    archive = tmp_path / "archive.zip"
    info = zipfile.ZipInfo("link")
    info.external_attr = (stat.S_IFLNK | 0o777) << 16
    with zipfile.ZipFile(archive, "w") as bundle:
        bundle.writestr(info, "target")
    with pytest.raises(UnsafeArchiveError):
        safe_extract_zip(archive, tmp_path / "out")


def test_extract_safe_entry(tmp_path):
    archive = _zip(tmp_path, [("dir/file.txt", b"ok")])
    files = safe_extract_zip(archive, tmp_path / "out")
    assert len(files) == 1
    assert (tmp_path / "out" / "dir" / "file.txt").read_text() == "ok"
