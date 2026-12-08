"""凭据脱敏：错误信息不得回显 token 或 URL 查询参数。"""

from __future__ import annotations

from types import SimpleNamespace

import httpx
import pytest

from geoboundary.errors import SourceError
from geoboundary.security import redact_secrets
from geoboundary.sources.tianditu import TiandituSource

TOKEN = "unit-test-token-123456"


def test_redact_secrets_masks_query_parameters():
    text = f"GET https://api.example/v2/administrative?tk={TOKEN}&lang=zh"
    redacted = redact_secrets(text)
    assert TOKEN not in redacted
    assert "tk=***" in redacted


def test_redact_secrets_masks_environment_token(monkeypatch):
    monkeypatch.setenv("TIANDITU_TOKEN", TOKEN)
    redacted = redact_secrets(f"request failed for token {TOKEN}")
    assert TOKEN not in redacted
    assert "***" in redacted


def test_tianditu_curl_stderr_does_not_leak_token(monkeypatch):
    source = TiandituSource(token=TOKEN)
    completed = SimpleNamespace(
        returncode=1,
        stdout="",
        stderr=f"curl: (3) URL rejected: ...?tk={TOKEN}",
    )
    monkeypatch.setattr(
        "geoboundary.sources.tianditu.shutil.which", lambda _: "/usr/bin/curl"
    )
    monkeypatch.setattr(
        "geoboundary.sources.tianditu.subprocess.run", lambda *a, **k: completed
    )
    with pytest.raises(SourceError) as excinfo:
        source._query("江苏省")
    assert TOKEN not in str(excinfo.value)
    assert "***" in str(excinfo.value)


def test_tianditu_httpx_error_does_not_leak_token():
    def handler(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError(f"connect failed: {request.url}")

    client = httpx.Client(transport=httpx.MockTransport(handler))
    source = TiandituSource(client=client, token=TOKEN)
    with pytest.raises(SourceError) as excinfo:
        source._query("江苏省")
    assert TOKEN not in str(excinfo.value)


def test_redact_secrets_masks_authorization_headers():
    text = "Authorization: Bearer abcdefghijklmnopqrstuvwxyz123456"  # pragma: allowlist secret
    redacted = redact_secrets(text)
    assert "abcdefghijklmnopqrstuvwxyz123456" not in redacted
    assert "Bearer ***" in redacted


def test_redact_secrets_masks_url_userinfo():
    text = "GET https://user:pass@example.test/data.bin failed"
    redacted = redact_secrets(text)
    assert "user:pass" not in redacted
    assert "https://***@example.test/data.bin" in redacted
