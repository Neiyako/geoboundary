# GeoBoundary

**English** | [简体中文](README.zh-CN.md)

**An administrative-boundary data layer for AI agents.** Resolve a region, fetch its
boundaries, measure precision and quality, pass a license gate, and export — with
provenance, license terms, and validation evidence attached to every result. Ships a
Python SDK, CLI, and MCP server that write GeoJSON, GeoPackage, or GeoParquet. It is
not a GIS engine, a data catalog, or a mapping platform.

[![CI](https://github.com/Neiyako/geoboundary/actions/workflows/ci.yml/badge.svg?branch=main)](https://github.com/Neiyako/geoboundary/actions/workflows/ci.yml)
[![License: MIT](https://img.shields.io/badge/License-MIT-yellow.svg)](LICENSE)
[![Python](https://img.shields.io/badge/python-3.12%20%7C%203.13-blue)](pyproject.toml)
[![Release](https://img.shields.io/github/v/release/Neiyako/geoboundary)](https://github.com/Neiyako/geoboundary/releases)
[![M8ven Verified Publisher](https://m8ven.ai/badge/mcp/neiyako/geoboundary?variant=verified)](https://m8ven.ai/mcp/neiyako/geoboundary)

**Contents:** [Why](#why) · [Capabilities](#capabilities) · [Use cases](#use-cases) · [Positioning](#positioning) · [Install](#install) · [Quick start](#quick-start) · [FAQ](#faq) · [Sources & licenses](#sources--licenses) · [Precision & compliance](#precision--compliance) · [Map samples](#map-samples) · [Project layout](#project-layout) · [Documentation](#documentation) · [Development](#development) · [Releases](#milestones--releases) · [License](#license)

<p align="center">
  <a href="docs/images/tibetan-plateau.jpg">
    <img src="docs/images/tibetan-plateau.jpg" alt="Multi-element map of the Tibetan Plateau" width="100%">
  </a>
</p>

The image above was rendered by this repo's `scripts/render_multielement_maps.py`:
terrain hillshade, national and provincial borders, rivers, glaciers, peaks, graded
cities, contour lines, scale bar, and the South China Sea islands inset.

## Why

The hard part of boundary data usually isn't getting a file. It's what comes after:
Where did this come from? Is it precise enough? Does the license allow export? How far
apart are two sources on the same border? GeoBoundary turns those answers into
structured evidence:

- **Every dataset has a paper trail.** `manifest.json`, `lockfile.json`, and a SHA-256 per file.
- **Licenses are read per record, not assumed.** geoBoundaries is not one license; unknown licenses block export by default.
- **Precision is measured, not claimed.** Vertex counts, mean segment length, worst feature — anything over the 5 km threshold gets a WARN.
- **Nothing gets rounded up to "pass".** `NOT_RUN` and `INSUFFICIENT_EVIDENCE` stay what they are.
- **Agent-native.** MCP tools, skills, and a runtime protocol for Claude, Codex, Cursor, and other clients.

## Capabilities

| Capability | What it does |
|---|---|
| Region resolution | pycountry, geoBoundaries, wkls, OSM, and natural regions; ambiguity returns candidates instead of a silent pick |
| Multi-source fetch | geoBoundaries, Natural Earth, wkls, OSM, CGAZ, Tianditu |
| Geometry processing | Antimeridian splitting and `make_valid` on the OSM/wkls ingest path; other sources can opt into explicit processing via `simplify --level native`; multiparts and interior rings preserved; precision profile |
| Quality reports | Full GeoQC adapter with built-in fallback checks, topology consistency (overlaps/gaps/rings/duplicate vertices), coverage completeness, per-unit cross-source comparison, offline replay |
| License gate | Per-record licenses, union of obligations, unknown licenses blocked, `*.license.json` written on export |
| Async jobs | SQLite persistence, progress, cancellation, restart recovery; terminal states never downgraded |
| Agent surface | 6 MCP tools, 2 resources, 5 skills, deployment prompt and protocol |

## Use cases

- **Data engineering** — prepare auditable boundaries for a pipeline, with provenance, license, and validation evidence attached.
- **AI agents** — let Claude, Cursor, and other clients fetch and validate boundaries over MCP instead of guessing coordinates.
- **Research and cartography** — compare precision and topology across sources, and clear license gates before export.
- **China map compliance** — avoid the Natural Earth border problem, use compliant sources, and finish the review process before publishing.

## Positioning

GeoBoundary is not another boundary data source. It is the layer that combines existing
sources into auditable results.

| Project | What it solves | Relationship |
|---|---|---|
| geopandas / shapely | Geometry I/O and spatial operations | GeoBoundary depends on them for geometry; does not replace them |
| geoBoundaries | Global administrative boundaries | One data source; license read per record |
| Natural Earth | Global basemaps and country borders | One data source; not used for China's national border |
| OSM / Overture | Community and commercial boundary data | Optional sources (osmnx / wkls) |
| QGIS | Desktop GIS editing and analysis | No GUI; exported results open in QGIS |
| Geocoding services | Place names to coordinates | Resolves administrative regions, not street addresses |

## Install

Python 3.12+ and [uv](https://docs.astral.sh/uv/) are required:

```bash
git clone https://github.com/Neiyako/geoboundary.git
cd geoboundary
uv sync --locked --dev --extra quality
uv run geoboundary --help   # confirm the install
```

Optional backends:

```bash
uv sync --locked --dev --extra quality --extra overture   # Overture/wkls
uv sync --locked --dev --extra quality --extra osm        # OSM/osmnx
```

> Not on PyPI yet — install from source. The published package contains no runtime
> boundary datasets.

### Platform support

| Platform | Status | Notes |
|---|---|---|
| macOS | Verified | CJK fonts: PingFang/Hiragino Sans GB; `start_new_session` detaches background jobs |
| Linux | CI-verified | Install `fonts-noto-cjk`; system curl is used for Tianditu |
| Windows | CI-verified | CJK fonts: Microsoft YaHei/SimHei; background jobs use `DETACHED_PROCESS`; Windows 10+ ships `curl.exe` |

CI runs Ubuntu / macOS / Windows × Python 3.12 / 3.13.

## Quick start

### CLI

```bash
# Resolve a region; on ambiguity, list candidates and exit with code 3
uv run geoboundary plan SEN --json

# Fetch boundaries
uv run geoboundary fetch "SEN:ADM1" --source naturalearth --scale 10m --json

# CGAZ or --background returns a job_id; poll it with job
uv run geoboundary fetch global --source cgaz --level ADM1 --json
uv run geoboundary job <job_id> --wait 60 --json

# Quality report (the fixture runs as-is; add --reference for cross-source comparison)
uv run geoboundary validate tests/fixtures/geoboundaries/CHN_ADM1 --json

# Simplify at a precision level, with a before/after deviation report
uv run geoboundary simplify <dataset_path> --level high --output simplified.geojson

# Export after the license gate passes
uv run geoboundary export <dataset_path> sen.gpkg --format gpkg --json
```

### Precision levels and simplification

`simplify` exposes four **processing** levels — these are not claims about source-data
accuracy:

| Level | Target scale | Tolerance | Use |
|---|---:|---:|---|
| `low` | 1:5,000,000 | 1000 m | Quick preview |
| `medium` | 1:1,000,000 | 200 m | General map display |
| `high` | 1:250,000 | 50 m | Analysis and detailed cartography |
| `native` | — | none | Keep original geometry |

Tolerance is derived as 0.2 mm × scale denominator, or set explicitly with
`--tolerance-m`. It is a simplification parameter, not a maximum-displacement
guarantee — the Hausdorff value in the report is the actual maximum offset. For
multi-feature inputs, `coverage_simplify` keeps shared borders consistent; if
simplification would reduce parts or interior rings, the original geometry is kept and
counted. Reports include the metric-CRS choice and rationale, before/after statistics,
Hausdorff, symmetric difference, IoU, and area error. Details in
[docs/precision.md](docs/precision.md).

### Python SDK

```python
from pathlib import Path

from geoboundary import GeoBoundary

with GeoBoundary() as gb:
    regions = gb.resolve("SEN")
    if len(regions) != 1:
        raise SystemExit(f"User confirmation needed, got {len(regions)} candidates")

    dataset = gb.fetch(regions[0], source="geoboundaries", level="ADM1")
    report = dataset.validate()
    print(report.verdict, report.summary)

    exported = dataset.export(Path("sen.gpkg"))
    print(exported.output_path, exported.license_summary_path)
```

### MCP

```bash
uv run geoboundary-mcp
```

Client configuration (Claude Desktop / Cursor):

```json
{
  "mcpServers": {
    "geoboundary": {
      "command": "uv",
      "args": ["run", "--directory", "/absolute/path/to/geoboundary", "geoboundary-mcp"]
    }
  }
}
```

| Tool | Purpose |
|---|---|
| `resolve_region` | Resolve a region; ambiguity returns candidates |
| `fetch_boundary` | Fetch from a source and write the manifest; CGAZ/background returns `job_id` |
| `get_job_status` | Job status, progress, result, or structured error |
| `cancel_job` | Cooperative cancellation |
| `validate_boundary` | Quality, coverage, cross-source comparison, offline replay |
| `export_boundary` | Export GeoPackage/GeoParquet/GeoJSON after the license gate |

All six tools declare MCP Tool Annotations in `tools/list` (strict booleans, exposed per
the protocol as `readOnlyHint` / `destructiveHint` / `idempotentHint` / `openWorldHint`):

| Tool | readOnly | destructive | idempotent | openWorld |
|---|:---:|:---:|:---:|:---:|
| `resolve_region` | false | false | true | true |
| `fetch_boundary` | false | false | false | true |
| `get_job_status` | true | false | true | false |
| `cancel_job` | false | true | true | false |
| `validate_boundary` | true | false | true | false |
| `export_boundary` | false | true | false | false |

`resolve_region` / `fetch_boundary` reach external sources and may write to the
content-addressed cache or dataset directory; `export_boundary` writes output files and
can replace existing ones with `overwrite=true`; `cancel_job` aborts an in-flight job.
The reasoning and file-access boundaries are in
[docs/mcp.md](docs/mcp.md#11-tool-annotations-与安全边界).

Deployment, system prompt, and runtime protocol:
[agent-deployment.md](docs/agent-deployment.md), [system-prompt.md](agents/system-prompt.md),
[agent-protocol.md](docs/agent-protocol.md).

## FAQ

### What is GeoBoundary, and how is it different from downloading geoBoundaries directly?

Upstream projects like geoBoundaries publish data files. GeoBoundary runs the whole
chain — pick a source, fetch, validate, clear the license gate, export — and writes
provenance, SHA-256, license obligations, a precision profile, and a quality verdict
into structured evidence. It produces no new boundary data and makes no claim that
upstream data is correct.

### Which sources and administrative levels are supported?

geoBoundaries, Natural Earth, Overture Maps (wkls), OpenStreetMap (osmnx), CGAZ, and
Tianditu. Levels cover ADM0–ADM5; CGAZ covers ADM0–ADM2. Region resolution also accepts
country codes, names, and natural regions; ambiguity returns candidates instead of a
silent pick.

### Can I get China's national and provincial boundaries?

Yes — but not from Natural Earth, which follows the McMahon Line and omits South Tibet.
Use Tianditu, a local official SHP, or Alibaba Cloud DataV, and submit maps for review
under the Map Management Regulation with the approval number printed before publishing.
Geometry evidence and measured data are in [precision.md](docs/precision.md).

### Which formats can I export?

GeoPackage (`.gpkg`), GeoParquet (`.parquet`), and GeoJSON (`.geojson`). GeoJSON is
EPSG:4326 only. Every export must pass the license gate and produces a matching
`*.license.json`.

### How do I use it from Claude Desktop, Cursor, or another MCP client?

Run `uv run geoboundary-mcp` and register it with the JSON above. The server exposes six
tools (resolve, fetch, job status, cancel, validate, export) and two resources (sources,
natural regions).

### How are licenses handled?

Each dataset's license fields are read per record. Unknown or `NA` licenses block export
by default; CGAZ composite licenses block export by default; Tianditu exports need a
manual terms-of-service review first. The code is MIT, but MIT does not change upstream
data obligations.

### Does the Python package ship data? Does it need network access?

No data. Neither the wheel nor the sdist contains boundary datasets. Fetching needs
network access; downloaded data can be verified and replayed offline using lockfiles and
fingerprints.

### Is it on PyPI?

Not yet. Install from source (`uv sync --locked --dev --extra quality`). Release plans
and changes are in [CHANGELOG.md](CHANGELOG.md).

### Can I convert boundary data between GeoJSON, GeoPackage, and GeoParquet?

Yes. Fetch a dataset first so it carries `manifest.json` and license evidence, then run
`uv run geoboundary export <dataset_path> <output> --format gpkg|geoparquet|geojson`
(or `dataset.export(...)` in the SDK). The export must pass the license gate and writes
`<output>.license.json`. GeoJSON is EPSG:4326 only; GeoPackage and GeoParquet keep the
input CRS by default, and the SDK/MCP export calls can pass a target CRS.

### How do I compare two boundary datasets or check topology and precision?

Run `uv run geoboundary validate <dataset_path> --reference <reference_path> --json`
(or `assess_dataset`, `GeoBoundary.validate`, or MCP `validate_boundary`). The report
covers invalid/empty/duplicate geometry, overlaps, enclosed gaps, duplicate vertices,
validity after reprojection, a WGS84 geodesic precision profile (mean segment length
over 5 km is a WARN), coverage missing/extra units, and per-unit IoU, Hausdorff,
symmetric difference, and area error. `geoboundary simplify` adds before/after deviation
evidence for simplification.

### Can I use GeoBoundary offline or in a reproducible pipeline?

Fetching needs network access, but every fetched dataset records `manifest.json`,
`lockfile.json`, source URLs, and SHA-256 hashes; cached content can be verified and
replayed offline with the lockfile and dataset fingerprint. The wheel and sdist ship no
boundary datasets.

### How should I cite GeoBoundary?

Use [CITATION.cff](CITATION.cff) for the software. Cite and follow the license and
attribution terms of the upstream dataset you fetched (see `*.license.json` and
[THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md)); map samples also credit Natural Earth,
OpenStreetMap, Alibaba Cloud DataV, and Tianditu where applicable.

More questions: [docs/faq.md](docs/faq.md).

## Sources & licenses

| Source | License notes | Obligations |
|---|---|---|
| geoBoundaries | Per-record `boundaryLicense / licenseSource / licenseDetail` | Attribute per record; share-alike obligations on derived databases where present |
| Natural Earth 5.1.2 | Public domain | "Made with Natural Earth" suggested |
| Overture (wkls) | ODbL 1.0 + CC BY 4.0 | Attribution and share-alike |
| OSM (osmnx) | ODbL 1.0 | Attribution and share-alike |
| Tianditu | Official service; needs `TIANDITU_TOKEN` | Follow the terms of service; manual review before export |
| CGAZ | Composite file has no per-composite license | Union of obligations; export blocked by default |
| Alibaba Cloud DataV | Derived from the Amap open platform | Public maps need review; sample cartography source only |

Code and docs are **MIT**; data is not redistributed with the package, and licenses are
recorded per dataset. Third-party dependencies:
[THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md).

## Precision & compliance

Precision is measured on the WGS84 geodesic with a threshold of
`MAX_MEAN_SEGMENT_KM = 5.0`. Measurements from 2026-12-05:

| Data | Features | Vertices | Mean segment km | Worst feature mean segment km | Verdict |
|---|---:|---:|---:|---:|---|
| geoBoundaries CHN ADM1 | 34 | 5,720 | 17.083 | 26.526 | FAIL (too coarse) |
| Alibaba Cloud DataV, China provinces | 35 | 24,738 | 5.336 | 9.041 | CONDITIONAL_PASS |
| Natural Earth 10m CHN ADM1 | 32 | 53,266 | 2.192 | 4.028 | Precision PASS, border compliance FAIL |
| Natural Earth 10m DEU ADM1 | 16 | 14,445 | 1.088 | 1.633 | PASS |
| OSM Shandong prefectures | 16 | 76,310 | 0.199 | 1.196 | PASS |

China border compliance: at 94.6°E, DataV's southernmost latitude is **27.626°N** — it
includes South Tibet and Taiwan, and carries nine-dash-line features. Natural Earth
stops at 29.317°N and omits South Tibet. That is why this project does not use Natural
Earth for China's national border. DataV's mean segment length is still slightly above
the 5 km threshold; for formal publication, prefer the National Geomatics Center
1:1,000,000 BOUA dataset or the Ministry of Natural Resources standard map, and submit
for review under the Map Management Regulation with the approval number printed.

Reproduce:

```bash
uv run python scripts/report_precision.py \
  --dataset fixture=tests/fixtures/geoboundaries/CHN_ADM1/boundary.geojson \
  --dataset datav=maps/data/china_boundary/datav_100000_full.json \
  --output docs/architecture/evidence/precision-2026-12-05.json
```

Details in [docs/precision.md](docs/precision.md).

## Map samples

All four samples were rendered by this repo's script. Raw PNGs live in `maps/out/` (not
committed); the README uses compressed copies.

| Jiangsu | Germany |
|---|---|
| [![Multi-element map of Jiangsu](docs/images/jiangsu.jpg)](docs/images/jiangsu.jpg) | [![Multi-element map of Germany](docs/images/germany.jpg)](docs/images/germany.jpg) |

| Shandong | Tibetan Plateau |
|---|---|
| [![Multi-element map of Shandong](docs/images/shandong.jpg)](docs/images/shandong.jpg) | [![Multi-element map of the Tibetan Plateau](docs/images/tibetan-plateau.jpg)](docs/images/tibetan-plateau.jpg) |

Run:

```bash
uv run --with matplotlib python scripts/render_multielement_maps.py
uv run --with matplotlib python scripts/render_multielement_maps.py --region jiangsu
```

CJK fonts are picked per platform; override with `--font` or `GEOBOUNDARY_MAP_FONT`.
Layer, color, and layout configuration is in [maps/README.md](maps/README.md). The map
approval number is injected via `--review-number` or `review_numbers.<region>` in the
style file; China border maps fail closed when no number is supplied, and the Germany
map does not take a Chinese approval number.

## Project layout

```text
src/geoboundary/      # resolution, fetch, validation, export, jobs, licenses, MCP, CLI, SDK
schemas/              # JSON Schemas for manifest / quality / license
skills/               # 5 agent skills
agents/               # system prompt and MCP config examples
scripts/              # checks, precision reports, license audit, map rendering
maps/                 # map script docs, style examples, local artifacts (data/output not committed)
docs/                 # architecture, acceptance, precision, deployment, protocol, research
tests/                # unit, contract, offline integration, live tests
```

## Documentation

Full index: [docs/README.md](docs/README.md). Machine-readable summary for AI retrieval:
[llms.txt](llms.txt).

| Doc | Contents |
|---|---|
| [Quick start](docs/quickstart.md) | Environment, MCP server, minimal SDK example |
| [CLI](docs/cli.md) | Commands, options, exit codes |
| [Python API](docs/api.md) | Models, SDK, source adapters |
| [MCP interface](docs/mcp.md) | 6 tools, 2 resources, error envelope |
| [Sources](docs/sources.md) | Per-source behavior and license mapping |
| [Precision & compliance](docs/precision.md) | 5 km threshold, measured China border evidence |
| [FAQ](docs/faq.md) | Install, licenses, formats, offline use, deployment |
| [Troubleshooting](docs/troubleshooting.md) | Common errors and fixes |

## Development

```bash
uv run ruff check .
uv run mypy src
uv run pytest -q -rs
uv run python scripts/check_schemas.py
uv run python scripts/check_skills.py
uv run python scripts/license_audit.py
uv build
uv run python scripts/check_artifacts.py dist
```

Live network tests are skipped by default:

```bash
GEOBOUNDARY_LIVE=1 uv run pytest -q -rs tests/live -m live
```

Contribution flow: [CONTRIBUTING.md](CONTRIBUTING.md). Security reports:
[SECURITY.md](SECURITY.md). Release requirements and acceptance records:
[docs/requirements.md](docs/requirements.md).

## Milestones & releases

M6 (production hardening) closed **PASS**; M5 **CONDITIONAL_PASS**; M4/M3 **PASS**; M2
**CONDITIONAL_PASS**. V3 (topology validation, precision simplification, accuracy
benchmarks) is **CONDITIONAL_PASS**, with open items in
[v3-verification.md](docs/architecture/v3-verification.md). Acceptance evidence lives in
`docs/architecture/`, changes in [CHANGELOG.md](CHANGELOG.md), and release operations in
[worklog.md](docs/worklog.md). Current version:
[v0.7.1](https://github.com/Neiyako/geoboundary/releases/tag/v0.7.1). Versioning follows
semver, tags are `v*`, and the release workflow builds the wheel/sdist and publishes a
GitHub Release.

## License

Code and documentation are under the [MIT License](LICENSE). Third-party dependency and
data licenses are in [THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md) and each dataset's
`*.license.json`. MIT does not change upstream data obligations, nor does it replace the
review requirement for China border maps.

## Citation

If the code or the evidence model helped your research, cite it via
[CITATION.cff](CITATION.cff). Attribute map-sample upstream data to its respective
sources (Natural Earth, OpenStreetMap, Alibaba Cloud DataV, Tianditu, Zenodo, etc.).
