#!/usr/bin/env python3
"""CI 校验：已跟踪文件不得包含真实凭据。

只做保守的高置信度模式匹配，避免把文档占位符或测试假数据当成泄露；
行内带 ``# pragma: allowlist secret`` 的测试假凭据会被跳过。
命中时输出 ``path:line: pattern`` 并返回非零退出码。
"""

from __future__ import annotations

import re
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SKIP_SUFFIXES = {
    ".gif",
    ".gpkg",
    ".gz",
    ".jpeg",
    ".jpg",
    ".parquet",
    ".pdf",
    ".png",
    ".whl",
    ".zip",
}
SKIP_PARTS = {"dist", "maps/data", "maps/out"}

PATTERNS: tuple[tuple[str, re.Pattern[str]], ...] = (
    ("private-key", re.compile(r"-----BEGIN (?:RSA |EC |OPENSSH |DSA )?PRIVATE KEY-----")),
    ("github-token", re.compile(r"\b(?:ghp|gho|ghu|ghs|ghr)_[A-Za-z0-9]{30,}\b")),
    ("github-fine-grained", re.compile(r"\bgithub_pat_[A-Za-z0-9_]{50,}\b")),
    ("aws-access-key", re.compile(r"\bAKIA[0-9A-Z]{16}\b")),
    ("slack-token", re.compile(r"\bxox[baprs]-[A-Za-z0-9-]{10,}\b")),
    ("bearer-token", re.compile(
        r"(?i)\bauthorization\s*[:=]\s*['\"]?bearer\s+[A-Za-z0-9._-]{20,}"
    )),
    ("tianditu-token-assignment", re.compile(
        r"(?i)\bTIANDITU_TOKEN\s*[:=]\s*['\"]?[A-Za-z0-9]{12,}"
    )),
    ("token-query-literal", re.compile(r"['\"]tk=[A-Za-z0-9]{16,}['\"]")),
)


def _tracked_files() -> list[Path]:
    completed = subprocess.run(
        ["git", "ls-files", "-z", "--cached", "--others", "--exclude-standard"],
        cwd=ROOT,
        capture_output=True,
        check=True,
    )
    names = completed.stdout.decode("utf-8").split("\0")
    return [ROOT / name for name in names if name]


def main() -> int:
    hits: list[str] = []
    scanned = 0
    for path in _tracked_files():
        relative = path.relative_to(ROOT).as_posix()
        if path.suffix.casefold() in SKIP_SUFFIXES:
            continue
        if any(relative == part or relative.startswith(part + "/") for part in SKIP_PARTS):
            continue
        try:
            text = path.read_text(encoding="utf-8")
        except (OSError, UnicodeDecodeError):
            continue
        scanned += 1
        for line_number, line in enumerate(text.splitlines(), start=1):
            if "# pragma: allowlist secret" in line:
                continue
            for label, pattern in PATTERNS:
                if pattern.search(line):
                    hits.append(f"{relative}:{line_number}: {label}")
    if hits:
        print("secret scan failed:")
        for hit in hits:
            print(f"  - {hit}")
        return 1
    print(f"secret scan passed ({scanned} tracked text files)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
