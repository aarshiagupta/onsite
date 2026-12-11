"""The answer key ships sealed, and onsite still works from the sealed copy."""

import shutil
import subprocess
from pathlib import Path

import pytest

from onsite import config, demo, loader, sealed, session
from onsite.clock import FakeClock

REFERENCE = Path(__file__).parent / "fixtures" / "reference_triage.py"
ROOT = Path(__file__).parent.parent


def test_round_trip_and_header():
    data = "Any claim mentioning an abogado goes to a person.".encode()
    s = sealed.seal(data)
    assert s.startswith(sealed.HEADER) and b"abogado" not in s
    assert sealed.unseal(s) == data
    with pytest.raises(ValueError):
        sealed.unseal(b"plain text")


@pytest.fixture
def sealed_content(tmp_path):
    """content/ as it ships in the wheel."""
    content = tmp_path / "content"
    shutil.copytree(config.CONTENT_DIR, content,
                    ignore=shutil.ignore_patterns("__pycache__", ".DS_Store"))
    sealed.seal_tree(content)
    return content


def test_nothing_secret_is_left_readable(sealed_content):
    plain = [p for p in sealed_content.rglob("*") if p.is_file() and p.suffix != ".sealed"]
    assert {p.relative_to(sealed_content).parts[0] for p in plain} <= {"personas", "scenarios"}
    for p in plain:
        assert p.parent.name != "acceptance" and p.name not in ("scenario.yaml", "generate_data.py")
        assert "workspace" in p.parts or p.parent.name == "personas", p
    for p in sealed_content.rglob("*.sealed"):
        assert b"abogado" not in p.read_bytes().lower()


def test_onsite_runs_from_sealed_content(sealed_content):
    scenario = loader.load_scenarios(sealed_content / "scenarios")["claims-triage"]
    assert len(scenario.hidden_requirements) == 6
    persona = loader.get_persona("dana")
    s = session.create_session(scenario, persona, clock=FakeClock())
    shutil.copy(REFERENCE, s.workspace / "triage.py")
    grade = demo.grade_workspace(scenario, s.workspace)
    assert grade.failed == 0 and grade.holdout_passed


def test_sample_unseals(sealed_content, tmp_path):
    out = sealed.materialize(sealed_content / "sample_sessions" / "claims-triage-dana",
                             tmp_path / "sample")
    assert (out / "events.jsonl").read_text().startswith("{")


def test_wheel_excludes_match_what_gets_sealed():
    """pyproject's wheel excludes must cover every plain file that gets sealed."""
    from fnmatch import fnmatch

    import re

    # Read the list by hand: tomllib only exists from Python 3.11.
    text = (ROOT / "pyproject.toml").read_text()
    section = text.split("[tool.hatch.build.targets.wheel]", 1)[1]
    block = re.search(r"^exclude = \[(.*?)^\]", section, re.S | re.M).group(1)
    excludes = re.findall(r'"([^"]+)"', block)
    assert excludes

    def excluded(rel: str) -> bool:  # a file pattern, or everything under a folder pattern
        return any(fnmatch(rel, pat) or fnmatch(rel, pat + "/*") for pat in excludes)

    content = config.CONTENT_DIR
    for p in sealed.secret_files(content) + sealed.unshipped_files(content):
        rel = p.relative_to(ROOT).as_posix()
        assert excluded(rel), f"{rel} would ship unsealed"


def test_workspace_tells_agents_to_stay_inside():
    s = session.create_session(loader.get_scenario("claims-triage"),
                               loader.get_persona("dana"), clock=FakeClock())
    for name in session.AGENT_RULE_FILES:
        text = (s.workspace / name).read_text()
        assert "Work only inside this folder" in text
    tracked = subprocess.run(["git", "ls-files"], cwd=s.workspace, capture_output=True,
                             text=True).stdout.split()
    assert "AGENTS.md" in tracked and "CLAUDE.md" in tracked


def test_doctor_and_pyproject_agree_on_the_oldest_python():
    import re

    text = (ROOT / "pyproject.toml").read_text()
    major, minor = re.search(r'requires-python = ">=(\d+)\.(\d+)"', text).groups()
    assert config.MIN_PYTHON == (int(major), int(minor))
