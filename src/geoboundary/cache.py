"""内容哈希缓存：同一 URL 二次请求命中本地文件，并校验哈希。"""

from __future__ import annotations

import hashlib
import json
import os
import re
import time
import uuid
from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path

import httpx

from .security import DEFAULT_MAX_DOWNLOAD_BYTES, download


def default_home() -> Path:
    return Path(os.environ.get("GEOBOUNDARY_HOME", "~/.geoboundary")).expanduser()


_SHA256_RE = re.compile(r"[0-9a-f]{64}")


def _load_meta(path: Path) -> dict[str, object] | None:
    try:
        payload = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    return payload if isinstance(payload, dict) else None


@dataclass(frozen=True)
class CacheEntry:
    path: Path
    sha256: str
    url: str
    from_cache: bool


class Cache:
    def __init__(self, root: Path | None = None) -> None:
        self.root = Path(root) if root is not None else default_home() / "cache"
        self.root.mkdir(parents=True, exist_ok=True)

    @staticmethod
    def _key(url: str) -> str:
        return hashlib.sha256(url.encode("utf-8")).hexdigest()[:32]

    def get(
        self,
        url: str,
        *,
        client: httpx.Client,
        max_bytes: int = DEFAULT_MAX_DOWNLOAD_BYTES,
        refresh: bool = False,
        expected_sha256: str | None = None,
        on_bytes: Callable[[int, int | None], None] | None = None,
    ) -> CacheEntry:
        expected = expected_sha256.strip().lower() if expected_sha256 else None
        entry_dir = self.root / self._key(url)
        meta_path = entry_dir / "meta.json"
        if not refresh and meta_path.exists():
            meta = _load_meta(meta_path)
            digest = meta.get("sha256") if meta is not None else None
            if not isinstance(digest, str) or not _SHA256_RE.fullmatch(digest):
                # 损坏或被篡改的缓存元数据按 cache miss 处理，绝不允许拼进路径。
                meta_path.unlink(missing_ok=True)
            else:
                cached_path = self.root / digest
                if cached_path.exists():
                    actual = _sha256_file(cached_path)
                    if actual == digest and (expected is None or actual == expected):
                        return CacheEntry(
                            path=cached_path,
                            sha256=actual,
                            url=url,
                            from_cache=True,
                        )
                # 缓存损坏或与固定哈希不一致：移除元数据后重新获取
                meta_path.unlink(missing_ok=True)

        entry_dir.mkdir(parents=True, exist_ok=True)
        # 唯一暂存文件：同一 URL 的并发下载不能共用路径，否则 os.replace 会互相移走。
        tmp_path = entry_dir / f"download.{os.getpid()}.{uuid.uuid4().hex}.tmp"
        try:
            result = download(
                url,
                tmp_path,
                client=client,
                max_bytes=max_bytes,
                expected_sha256=expected,
                on_bytes=on_bytes,
            )
            final_path = self.root / result.sha256
            try:
                os.replace(tmp_path, final_path)
            except PermissionError:
                # Windows：并发写同一内容寻址文件时目标可能被短暂占用；
                # 已有同哈希文件即视为写入成功。
                if not _file_matches(final_path, result.sha256):
                    raise
        finally:
            tmp_path.unlink(missing_ok=True)
        meta = {
            "url": url,
            "sha256": result.sha256,
            "size_bytes": result.size_bytes,
            "content_type": result.content_type,
            "fetched_at": datetime.now(UTC).isoformat(),
        }
        meta_path.write_text(json.dumps(meta, ensure_ascii=False, indent=2), encoding="utf-8")
        return CacheEntry(path=final_path, sha256=result.sha256, url=url, from_cache=False)

    def put_bytes(self, url: str, data: bytes) -> CacheEntry:
        entry_dir = self.root / self._key(url)
        entry_dir.mkdir(parents=True, exist_ok=True)
        digest = hashlib.sha256(data).hexdigest()
        final_path = self.root / digest
        final_path.write_bytes(data)
        meta = {
            "url": url,
            "sha256": digest,
            "size_bytes": len(data),
            "content_type": None,
            "fetched_at": datetime.now(UTC).isoformat(),
        }
        (entry_dir / "meta.json").write_text(
            json.dumps(meta, ensure_ascii=False, indent=2), encoding="utf-8"
        )
        return CacheEntry(path=final_path, sha256=digest, url=url, from_cache=False)


def _sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 256), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _file_matches(path: Path, digest: str, attempts: int = 20, delay: float = 0.05) -> bool:
    for attempt in range(attempts):
        try:
            return path.is_file() and _sha256_file(path) == digest
        except OSError:
            if attempt == attempts - 1:
                return False
            time.sleep(delay)
    return False
