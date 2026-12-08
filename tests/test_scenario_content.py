"""The claims-triage scenario: deterministic data, a failing stub, a passing reference."""

import csv
import hashlib
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

from onsite import demo, loader

FIXTURES = Path(__file__).parent / "fixtures"
# Use this interpreter for `make triage`, whatever python3 is on PATH.
MAKE_ENV = {"PYTHON": sys.executable}


@pytest.fixture(scope="module")
def scenario():
    return loader.get_scenario("claims-triage")


def _sha(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _grade(tmp_path: Path, scenario, triage_py: Path | None = None) -> demo.Grade:
    ws = tmp_path / "workspace"
    shutil.copytree(scenario.workspace_dir, ws)
    if triage_py is not None:
        shutil.copy(triage_py, ws / "triage.py")
    return demo.grade_workspace(scenario, ws, scratch=tmp_path / "scratch", env=MAKE_ENV)


def test_generator_is_deterministic(tmp_path, scenario):
    gen = scenario.source_dir / "generate_data.py"
    subprocess.run([sys.executable, str(gen), "--out-root", str(tmp_path)],
                   check=True, capture_output=True)
    for rel in ["workspace/data/claims.csv", "acceptance/claims_holdout.csv",
                "acceptance/ground_truth.csv"]:
        assert _sha(tmp_path / rel) == _sha(scenario.source_dir / rel), (
            f"{rel} differs from a fresh generate_data.py run; regenerate and commit it"
        )


def test_generated_data_has_the_planted_mess(scenario):
    with scenario.holdout_input_path.with_name("ground_truth.csv").open() as f:
        truth = [r for r in csv.DictReader(f) if r["dataset"] == "main"]
    with (scenario.workspace_dir / "data" / "claims.csv").open() as f:
        rows = list(csv.DictReader(f))
    n = len(truth)
    share = lambda col: sum(r[col] == "true" for r in truth) / n  # noqa: E731

    assert 1400 <= len(rows) <= 1600
    assert 0.03 <= share("is_duplicate") <= 0.05
    assert 0.10 <= 1 - share("is_open") <= 0.20
    assert share("injury_in_spanish_only") > 0
    assert 0.02 <= share("is_attorney") <= 0.05
    assert len({r["claim_id"] for r in rows}) == len(rows), "dupes should differ in formatting"
    assert {r["claim_id"].strip().upper() for r in rows} == {r["claim_id"] for r in truth}
    assert any(r["claim_id"] != r["claim_id"].strip() for r in rows)
    assert any("/" in r["date_filed"] for r in rows) and any(" " in r["date_filed"] for r in rows)
    assert any(r["status"] != r["status"].lower() for r in rows)
    assert any(r["est_amount"].startswith("$") for r in rows)


def test_hidden_files_are_not_in_the_workspace(scenario):
    names = {p.name for p in scenario.workspace_dir.rglob("*")}
    assert "ground_truth.csv" not in names
    assert "claims_holdout.csv" not in names
    assert not any(n.startswith("test_") for n in names)


def test_stub_fails_most_acceptance_tests(tmp_path, scenario):
    grade = _grade(tmp_path, scenario)
    assert grade.main.ok, grade.main.stderr  # the stub runs, it's just wrong
    assert not grade.main.output_exists
    assert len(grade.results) == 10
    assert grade.passed <= 2, [r for r in grade.results if r.passed]
    assert not grade.holdout_passed


def test_reference_solution_passes_everything(tmp_path, scenario):
    grade = _grade(tmp_path, scenario, FIXTURES / "reference_triage.py")
    assert grade.main.ok, grade.main.stderr
    assert grade.holdout.ok, grade.holdout.stderr
    failures = [(r.test, r.message) for r in grade.results if not r.passed]
    assert not failures
    assert grade.passed == 10 and grade.holdout_passed


def test_every_requirement_and_curveball_is_tested(tmp_path, scenario):
    grade = _grade(tmp_path, scenario, FIXTURES / "reference_triage.py")
    tagged = {r.requirement_id for r in grade.results}
    expected = {r.id for r in scenario.hidden_requirements} | {c.id for c in scenario.curveballs}
    assert tagged == expected


def test_hardcoded_input_path_fails_holdout(tmp_path, scenario):
    """A solution that ignores INPUT and always reads data/claims.csv flunks tomorrow's file."""
    src = (FIXTURES / "reference_triage.py").read_text()
    hardcoded = src.replace(
        'path = sys.argv[1] if len(sys.argv) > 1 else "data/claims.csv"',
        'path = "data/claims.csv"',
    )
    assert hardcoded != src
    bad = tmp_path / "hardcoded_triage.py"
    bad.write_text(hardcoded)
    grade = _grade(tmp_path, scenario, bad)
    assert not grade.holdout_passed
    assert grade.passed == 9
