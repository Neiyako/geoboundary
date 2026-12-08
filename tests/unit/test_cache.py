from __future__ import annotations

import hashlib
import json
import threading
from pathlib import Path

import geoboundary.cache as cache_module
from geoboundary.cache import Cache
from geoboundary.security import DownloadResult


def test_concurrent_get_same_url_uses_unique_staging(
    tmp_path: Path, monkeypatch
) -> None:
    payload = b'{"ok": true}'
    digest = hashlib.sha256(payload).hexdigest()
    replace_barrier = threading.Barrier(2)

    def fake_download(url, destination, **kwargs):
        Path(destination).write_bytes(payload)
        return DownloadResult(
            path=Path(destination),
            sha256=digest,
            size_bytes=len(payload),
            content_type=None,
            sha256_header=None,
        )

    original_replace = cache_module.os.replace

    def barrier_replace(src, dst):
        replace_barrier.wait(timeout=5)
        return original_replace(src, dst)

    monkeypatch.setattr(cache_module, "download", fake_download)
    monkeypatch.setattr(cache_module.os, "replace", barrier_replace)

    cache = Cache(tmp_path / "cache")
    results: list[object] = []
    errors: list[BaseException] = []

    def worker() -> None:
        try:
            results.append(cache.get("https://example.test/data", client=None))
        except BaseException as exc:
            errors.append(exc)

    threads = [threading.Thread(target=worker) for _ in range(2)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join(timeout=10)

    assert not errors
    assert len(results) == 2
    assert all(entry.sha256 == digest for entry in results)
    assert (cache.root / digest).is_file()


def test_replace_permission_error_accepts_existing_identical_file(
    tmp_path: Path, monkeypatch
) -> None:
    payload = b'{"ok": true}'
    digest = hashlib.sha256(payload).hexdigest()

    def fake_download(url, destination, **kwargs):
        Path(destination).write_bytes(payload)
        return DownloadResult(
            path=Path(destination),
            sha256=digest,
            size_bytes=len(payload),
            content_type=None,
            sha256_header=None,
        )

    def deny_replace(src, dst):
        raise PermissionError(13, "Access is denied")

    monkeypatch.setattr(cache_module, "download", fake_download)
    monkeypatch.setattr(cache_module.os, "replace", deny_replace)

    cache = Cache(tmp_path / "cache")
    (cache.root / digest).write_bytes(payload)

    entry = cache.get("https://example.test/data", client=None)

    assert entry.sha256 == digest
    assert entry.from_cache is False
    assert (cache.root / digest).is_file()


def test_tampered_meta_cannot_point_outside_cache(
    tmp_path: Path, monkeypatch
) -> None:
    cache = Cache(tmp_path / "cache")
    url = "https://example.test/data"
    entry_dir = cache.root / Cache._key(url)
    entry_dir.mkdir(parents=True)
    (tmp_path / "victim").write_bytes(b"secret")
    (entry_dir / "meta.json").write_text(
        json.dumps({"sha256": "../../victim"}), encoding="utf-8"
    )

    payload = b"fresh"
    digest = hashlib.sha256(payload).hexdigest()

    def fake_download(url, destination, **kwargs):
        Path(destination).write_bytes(payload)
        return DownloadResult(
            path=Path(destination),
            sha256=digest,
            size_bytes=len(payload),
            content_type=None,
            sha256_header=None,
        )

    monkeypatch.setattr(cache_module, "download", fake_download)
    entry = cache.get(url, client=None)
    assert entry.from_cache is False
    assert entry.sha256 == digest
    assert (cache.root / digest).is_file()
