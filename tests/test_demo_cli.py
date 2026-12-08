"""`onsite demo` end to end against a real session workspace."""

import shutil
import sys
from pathlib import Path

import pytest
from typer.testing import CliRunner

from onsite import events, loader, session
from onsite.cli import app

runner = CliRunner(env={"COLUMNS": "200"})
REFERENCE = Path(__file__).parent / "fixtures" / "reference_triage.py"


@pytest.fixture
def ws(monkeypatch):
    s = session.create_session(loader.get_scenario("claims-triage"), loader.get_persona("dana"))
    monkeypatch.chdir(s.workspace)
    monkeypatch.setenv("PYTHON", sys.executable)  # what `make triage` runs
    return s


def demo_events(s):
    return [e for e in events.read_all(s.dir) if e.type.startswith("demo_")]


def test_demo_with_the_stub(ws):
    result = runner.invoke(app, ["demo"])
    assert result.exit_code == 0, result.stdout
    assert "0/10 checks passed" in result.stdout
    assert "no output file" in result.stdout
    started, done = demo_events(ws)
    assert started.type == "demo_started" and done.type == "demo_result"
    assert done.data["passed"] == 0 and done.data["run_ok"] and not done.data["output_exists"]
    assert len(done.data["results"]) == 10


def test_demo_with_a_full_solution(ws):
    shutil.copy(REFERENCE, ws.workspace / "triage.py")
    result = runner.invoke(app, ["demo"])
    assert "10/10 checks passed" in result.stdout
    done = demo_events(ws)[-1]
    assert done.data["passed"] == 10 and done.data["holdout_passed"]


def test_demo_output_never_names_tests_or_requirements(ws):
    result = runner.invoke(app, ["demo"])
    sc = loader.get_scenario("claims-triage")
    for word in ["test_", "spanish", "duplicate", "closed", "SV3", "holdout", "held-out",
                 *[r.id for r in sc.hidden_requirements]]:
        assert word.lower() not in result.stdout.lower(), word


def test_demo_shows_the_users_own_crash(ws):
    (ws.workspace / "triage.py").write_text("raise SystemExit('boom: bad column')\n")
    result = runner.invoke(app, ["demo"])
    assert "exited with code" in result.stdout and "boom: bad column" in result.stdout
    assert not demo_events(ws)[-1].data["run_ok"]


def test_demo_after_end_is_refused(ws):
    session.end_session(ws, "user_ended", 1)
    result = runner.invoke(app, ["demo"])
    assert result.exit_code == 1 and "onsite score" in result.stdout
