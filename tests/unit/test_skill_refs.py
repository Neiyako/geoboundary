from __future__ import annotations

import importlib.util
import sys
from pathlib import Path
from types import ModuleType

REPO_ROOT = Path(__file__).resolve().parents[2]
SCRIPT_PATH = REPO_ROOT / "scripts" / "check_skills.py"


def _load_check_skills() -> ModuleType:
    spec = importlib.util.spec_from_file_location("geoboundary_check_skills", SCRIPT_PATH)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


check_skills = _load_check_skills()


def _write_skill(root: Path, body: str) -> Path:
    skill_dir = root / "skills" / "broken"
    skill_dir.mkdir(parents=True)
    path = skill_dir / "SKILL.md"
    path.write_text(body, encoding="utf-8")
    return path


def test_current_skills_pass() -> None:
    result = check_skills.check_skills(REPO_ROOT)

    assert result.skill_files >= 5
    assert result.tool_calls > 0
    assert "fetch_boundary" in result.tools
    assert result.findings == ()


def test_repository_cli_exits_zero(capsys) -> None:
    exit_code = check_skills.main(["--root", str(REPO_ROOT)])
    captured = capsys.readouterr()

    assert exit_code == 0
    assert "OK:" in captured.out


def test_missing_tool_and_parameter_fail(tmp_path: Path, capsys) -> None:
    _write_skill(
        tmp_path,
        "# broken skill\n"
        "\n"
        '`missing_tool(region_ref="SEN")`\n'
        '`fetch_boundary(region_ref="SEN", bogus_param="x")`\n',
    )

    exit_code = check_skills.main(["--root", str(tmp_path)])
    captured = capsys.readouterr()

    assert exit_code == 1
    errors = captured.err.replace("\\", "/")
    assert "skills/broken/SKILL.md:3: missing tool 'missing_tool'" in errors
    assert (
        "skills/broken/SKILL.md:4: tool 'fetch_boundary' "
        "has no parameter 'bogus_param'" in errors
    )


def test_fenced_calls_and_job_tool_allowlist(tmp_path: Path) -> None:
    _write_skill(
        tmp_path,
        "# fenced\n"
        "```text\n"
        "fetch_boundary(\n"
        '    region_ref="SEN:ADM1",\n'
        '    source="geoboundaries",\n'
        ")\n"
        'get_job_status(job_id="abc")\n'
        'cancel_job(job_id="abc")\n'
        "```\n",
    )

    result = check_skills.check_skills(tmp_path)

    assert result.findings == ()
    assert [call.tool for call in check_skills.parse_skill_file(
        tmp_path / "skills" / "broken" / "SKILL.md"
    )] == ["fetch_boundary", "get_job_status", "cancel_job"]


def test_prose_and_environment_assignments_ignored(tmp_path: Path) -> None:
    _write_skill(
        tmp_path,
        "# notes\n"
        "\n"
        "Use fetch_boundary(bogus_param=1) in prose, not a code span.\n"
        "\n"
        "`GEOBOUNDARY_LIVE=1`\n",
    )

    result = check_skills.check_skills(tmp_path)

    assert result.findings == ()
    assert result.tool_calls == 0
