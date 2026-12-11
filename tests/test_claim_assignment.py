"""The claim-assignment scenario: deterministic data, a failing stub, a passing reference,
and one targeted mistake per requirement that only its own check catches."""

import csv
import hashlib
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

from onsite import demo, loader

FIXTURES = Path(__file__).parent / "fixtures"
REFERENCE = FIXTURES / "reference_assign.py"
MAKE_ENV = {"PYTHON": sys.executable}
ALL = 11
FILES = ["workspace/data/new_claims.csv", "workspace/data/adjusters.csv",
         "workspace/data/pto.csv", "acceptance/new_claims_holdout.csv",
         "acceptance/ground_truth.csv", "acceptance/adjusters_truth.csv",
         "acceptance/variant.json"]


@pytest.fixture(scope="module")
def scenario():
    return loader.get_scenario("claim-assignment")


def _sha(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _grade(tmp_path: Path, scenario, source: str | None = None) -> demo.Grade:
    ws = tmp_path / "workspace"
    shutil.copytree(scenario.workspace_dir, ws)
    if source is not None:
        (ws / "assign.py").write_text(source)
    return demo.grade_workspace(scenario, ws, scratch=tmp_path / "scratch", env=MAKE_ENV)


def _variant(old: str, new: str) -> str:
    src = REFERENCE.read_text()
    assert old in src, old
    return src.replace(old, new)


def _failed(grade: demo.Grade) -> set[str]:
    return {r.requirement_id for r in grade.results if not r.passed}


def test_generator_is_deterministic(tmp_path, scenario):
    gen = scenario.source_dir / "generate_data.py"
    subprocess.run([sys.executable, str(gen), "--out-root", str(tmp_path)],
                   check=True, capture_output=True)
    for rel in FILES:
        assert _sha(tmp_path / rel) == _sha(scenario.source_dir / rel), (
            f"{rel} differs from a fresh generate_data.py run; regenerate and commit it"
        )


def test_generated_data_has_the_planted_mess(scenario):
    acc = scenario.source_dir / "acceptance"
    with (acc / "ground_truth.csv").open() as f:
        truth = [r for r in csv.DictReader(f) if r["dataset"] == "main"]
    with (acc / "adjusters_truth.csv").open() as f:
        adjusters = list(csv.DictReader(f))
    data = scenario.workspace_dir / "data"
    with (data / "new_claims.csv").open() as f:
        claims = list(csv.DictReader(f))
    with (data / "adjusters.csv").open() as f:
        roster = list(csv.DictReader(f))
    with (data / "pto.csv").open() as f:
        pto = list(csv.DictReader(f))
    share = lambda rows, col: sum(r[col] == "true" for r in rows) / len(rows)  # noqa: E731

    assert len(claims) == len(truth) == 180
    assert 0.15 <= share(truth, "is_spanish") <= 0.30
    assert 0.12 <= share(truth, "is_injury") <= 0.30
    assert 0.02 <= 1 - share(truth, "assignable") <= 0.08   # a few nobody can take
    assert 5 <= sum(r["out_today"] == "true" for r in adjusters) <= 9
    assert len(pto) > sum(r["out_today"] == "true" for r in adjusters)  # most time off isn't today
    assert any(r["loss_state"] != r["loss_state"].upper() for r in claims)
    assert any(len(r["loss_state"]) > 2 for r in claims)
    assert any("," in r["lic"] for r in roster) and any("|" in r["lic"] for r in roster)
    assert any(int(r["open_ct"]) >= 30 for r in roster)
    assert any("/" in r["start"] for r in pto)


def test_hidden_files_are_not_in_the_workspace(scenario):
    names = {p.name for p in scenario.workspace_dir.rglob("*")}
    assert not names & {"ground_truth.csv", "adjusters_truth.csv", "new_claims_holdout.csv",
                        "variant.json"}
    assert not any(n.startswith("test_") for n in names)


def test_stub_fails_everything(tmp_path, scenario):
    grade = _grade(tmp_path, scenario)
    assert grade.main.ok, grade.main.stderr
    assert len(grade.results) == ALL and grade.passed == 0


def test_reference_passes_everything(tmp_path, scenario):
    grade = _grade(tmp_path, scenario, REFERENCE.read_text())
    assert grade.main.ok and grade.holdout.ok
    assert [(r.test, r.message) for r in grade.results if not r.passed] == []
    assert grade.passed == ALL and grade.holdout_passed


def test_every_requirement_and_curveball_is_tested(tmp_path, scenario):
    grade = _grade(tmp_path, scenario, REFERENCE.read_text())
    expected = {r.id for r in scenario.hidden_requirements} | {c.id for c in scenario.curveballs}
    assert {r.requirement_id for r in grade.results} == expected


MISTAKES = {
    # mistake -> (old, new, requirement ids that should fail)
    "ignores licenses": ('if state in info["states"] and info["room"] > 0',
                         'if info["room"] > 0', {"licensing", "tomorrows_file"}),
    "reads licenses as typed": (
        '{norm_state(s) for s in re.split(r"[|,;]", r[V["lic_col"]])}',
        'set(r[V["lic_col"]].split("|"))', {"licensing"}),
    "reads loss states as typed": ('state = norm_state(c["loss_state"])',
                                   'state = c["loss_state"]', {"licensing", "tomorrows_file"}),
    "ignores the caseload cap": ('room = CAP - int(r["open_ct"])', "room = 99",
                                 {"caseload_cap"}),
    "ignores Spanish": ('(not spanish or info["es"])', "True", {"spanish_claims"}),
    "ignores seniority": ('(not injury or info["senior"])', "True", {"senior_for_injury"}),
    "ignores time off": ("if start and end and start <= TODAY <= end:", "if False:",
                         {"out_today", "tomorrows_file"}),
    "ignores the daily limit": ('"room": min(room, DAILY)', '"room": room', {"daily_limit"}),
    "hard-codes the input file": (
        'path = sys.argv[1] if len(sys.argv) > 1 else "data/new_claims.csv"',
        'path = "data/new_claims.csv"', {"tomorrows_file"}),
}


@pytest.mark.parametrize("mistake", list(MISTAKES))
def test_each_mistake_is_caught_by_its_own_check(tmp_path, scenario, mistake):
    old, new, expected = MISTAKES[mistake]
    grade = _grade(tmp_path, scenario, _variant(old, new))
    assert grade.main.ok, grade.main.stderr
    assert _failed(grade) == expected, [(r.test, r.message) for r in grade.results
                                         if not r.passed]
