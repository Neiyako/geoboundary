from __future__ import annotations

import re
import tomllib
from pathlib import Path

import geoboundary

ROOT = Path(__file__).resolve().parents[2]
REPO_BLOB_PREFIX = "https://github.com/Neiyako/geoboundary/blob/main/"
_MD_LINK_RE = re.compile(r"\[[^\]]*\]\(([^)\s]+)(?:\s+\"[^\"]*\")?\)")
_HTML_ATTR_RE = re.compile(r"""(?:src|href)=["']([^"']+)["']""")
_FENCE_RE = re.compile(r"^```[^\n]*\n.*?^```\s*$", re.MULTILINE | re.DOTALL)


def _strip_fences(text: str) -> str:
    return _FENCE_RE.sub("", text)


def _relative_links(path: Path) -> list[str]:
    text = _strip_fences(path.read_text(encoding="utf-8"))
    raw = [*_MD_LINK_RE.findall(text), *_HTML_ATTR_RE.findall(text)]
    links: list[str] = []
    for target in raw:
        target = target.strip()
        if not target or target.startswith("#"):
            continue
        if target.startswith(("http://", "https://", "mailto:")):
            continue
        target = target.split("#", 1)[0]
        if target:
            links.append(target)
    return links


def test_release_version_is_consistent() -> None:
    version = geoboundary.__version__
    pyproject = tomllib.loads((ROOT / "pyproject.toml").read_text(encoding="utf-8"))
    citation = (ROOT / "CITATION.cff").read_text(encoding="utf-8")
    llms = (ROOT / "llms.txt").read_text(encoding="utf-8")

    assert pyproject["project"]["version"] == version
    assert re.search(rf"^version:\s*{re.escape(version)}\s*$", citation, re.MULTILINE)
    assert f"- Version: {version};" in llms

    expected_mentions = {
        "README.md": f"[v{version}]",
        "README.zh-CN.md": f"[v{version}]",
        "docs/api.md": f'geoboundary.__version__ == "{version}"',
        "docs/faq.md": f"v{version}",
    }
    for relative, needle in expected_mentions.items():
        text = (ROOT / relative).read_text(encoding="utf-8")
        assert needle in text, f"{relative} 缺少版本引用 {needle!r}"


def test_readme_local_links_exist() -> None:
    for name in ("README.md", "README.zh-CN.md"):
        path = ROOT / name
        for target in _relative_links(path):
            resolved = (path.parent / target).resolve()
            assert resolved.exists(), f"{name} 中的本地链接不存在：{target}"


def test_llms_links_exist_and_cover_key_docs() -> None:
    llms = (ROOT / "llms.txt").read_text(encoding="utf-8")
    links = _MD_LINK_RE.findall(llms)
    assert links
    for target in links:
        assert target.startswith(REPO_BLOB_PREFIX), target
        relative = target.removeprefix(REPO_BLOB_PREFIX).split("#", 1)[0]
        assert (ROOT / relative).exists(), f"llms.txt 链接目标不存在：{target}"

    for doc in (
        "README.md",
        "README.zh-CN.md",
        "docs/README.md",
        "docs/quickstart.md",
        "docs/cli.md",
        "docs/api.md",
        "docs/mcp.md",
        "docs/sources.md",
        "docs/precision.md",
        "docs/reproducibility.md",
        "docs/faq.md",
        "docs/troubleshooting.md",
        "docs/skills.md",
        "docs/agent-deployment.md",
        "docs/agent-protocol.md",
        "docs/architecture.md",
        "docs/requirements.md",
    ):
        assert f"{REPO_BLOB_PREFIX}{doc}" in llms


def test_search_metadata_and_llms_faq_are_present() -> None:
    pyproject = tomllib.loads((ROOT / "pyproject.toml").read_text(encoding="utf-8"))
    keywords = set(pyproject["project"]["keywords"])
    assert {
        "geojson",
        "geopackage",
        "geoparquet",
        "mcp",
        "overture-maps",
        "tianditu",
        "cgaz",
        "topology",
        "precision",
    } <= keywords
    assert "llms.txt" in pyproject["project"]["urls"]["LLM Index"]

    citation = (ROOT / "CITATION.cff").read_text(encoding="utf-8")
    for keyword in ("cgaz", "precision", "topology"):
        assert f"  - {keyword}" in citation

    llms = (ROOT / "llms.txt").read_text(encoding="utf-8")
    assert "## FAQ" in llms
    assert "## Quick start" in llms
