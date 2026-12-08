"""天地图安全回归：远端字段不得造成路径逃逸或凭证持久化。"""

from __future__ import annotations

import json
from pathlib import Path

import httpx
import pytest

from geoboundary.errors import SourceError
from geoboundary.sources.tianditu import TiandituSource

TOKEN = "unit-test-token-123456"
BOUNDARY = "POLYGON ((0 0, 1 0, 1 1, 0 1, 0 0))"


def _source(dataset_root: Path, *, gb: str) -> TiandituSource:
    payload = {
        "status": 200,
        "data": {
            "district": [
                {
                    "name": "测试区",
                    "gb": gb,
                    "level": "4",
                    "boundary": BOUNDARY,
                }
            ]
        },
    }

    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json=payload)

    client = httpx.Client(transport=httpx.MockTransport(handler))
    return TiandituSource(
        client=client, token=TOKEN, dataset_root=dataset_root
    )


def test_hostile_gb_code_cannot_escape_dataset_root(tmp_path: Path) -> None:
    root = tmp_path / "datasets"
    source = _source(root, gb="../../../../tmp/pwned")
    with pytest.raises(SourceError) as excinfo:
        source.fetch("测试区")
    assert excinfo.value.code == "payload_schema_error"
    assert not (tmp_path / "pwned").exists()
    assert not root.exists()


def test_token_is_not_persisted_in_dataset_files(tmp_path: Path) -> None:
    root = tmp_path / "datasets"
    source = _source(root, gb="320000000000")
    result = source.fetch("测试区")
    assert TOKEN not in Path(result.dataset_path).read_text(encoding="utf-8")
    for path in Path(result.manifest_path).parent.rglob("*"):
        if path.is_file():
            assert TOKEN not in path.read_text(encoding="utf-8")
    assert json.loads(Path(result.manifest_path).read_text(encoding="utf-8"))[
        "dataset_id"
    ].startswith("tianditu-320000000000-")
