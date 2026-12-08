"""The medical-bills scenario: deterministic data, a failing stub, a passing reference,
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
REFERENCE = FIXTURES / "reference_review.py"
MAKE_ENV = {"PYTHON": sys.executable}
ALL = 11


@pytest.fixture(scope="module")
def scenario():
    return loader.get_scenario("medical-bills")


def _sha(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _grade(tmp_path: Path, scenario, source: str | None = None) -> demo.Grade:
    ws = tmp_path / "workspace"
    shutil.copytree(scenario.workspace_dir, ws)
    if source is not None:
        (ws / "review.py").write_text(source)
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
    for rel in ["workspace/data/bills.csv", "workspace/data/claims.csv",
                "acceptance/bills_holdout.csv", "acceptance/ground_truth.csv"]:
        assert _sha(tmp_path / rel) == _sha(scenario.source_dir / rel), (
            f"{rel} differs from a fresh generate_data.py run; regenerate and commit it"
        )


def test_generated_data_has_the_planted_mess(scenario):
    with scenario.holdout_input_path.with_name("ground_truth.csv").open() as f:
        truth = [r for r in csv.DictReader(f) if r["dataset"] == "main"]
    with (scenario.workspace_dir / "data" / "bills.csv").open() as f:
        rows = list(csv.DictReader(f))
    n = len(truth)
    share = lambda col: sum(r[col] == "true" for r in truth) / n  # noqa: E731

    assert len(rows) == n and 1100 <= n <= 1400
    assert 0.03 <= share("is_duplicate") <= 0.07
    assert 0.03 <= share("unit_trap") <= 0.06
    assert 0.03 <= share("before_loss") <= 0.06
    assert 0.10 <= 1 - share("claim_open") <= 0.30
    assert any(r["claim_id"] != r["claim_id"].strip() for r in rows)
    assert any(r["claim_id"] != r["claim_id"].upper() for r in rows)
    assert any("/" in r["service_date"] for r in rows) and any(r["amount"].startswith("$")
                                                               for r in rows)
    lasts = {r["patient_last"] for r in truth}
    assert any(any(last in r["notes"] for last in lasts) for r in rows), "names in notes"


def test_hidden_files_are_not_in_the_workspace(scenario):
    names = {p.name for p in scenario.workspace_dir.rglob("*")}
    assert not names & {"ground_truth.csv", "bills_holdout.csv"}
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
    "ignores svc_ct": ("elif unit * units > LIMIT:", "elif unit > LIMIT:", {"svc_ct_meaning"}),
    "ignores claim status": ('elif claim["status"].strip().lower() != "open":', "elif False:",
                             {"open_claims", "tomorrows_file"}),
    "ignores the loss date": ('elif service < date.fromisoformat(claim["loss_date"]):',
                              "elif False:", {"service_dates"}),
    "puts the patient in the reason": (
        'decisions[i] = ("PAY", f"Open claim, total ${unit * units:,.2f}.")',
        'decisions[i] = ("PAY", f"Pay {b[\'patient_name\']}.")', {"patient_privacy"}),
    "no sign-off limit": ("elif unit * units > LIMIT:", "elif False:",
                          {"review_limit", "svc_ct_meaning"}),
    "dedupes on raw text": (
        'key = (cid, b["provider"].strip().lower(), service, b["cpt"].strip(), unit, units)',
        'key = (b["claim_id"], b["provider"], b["service_date"], b["cpt"], b["amount"])',
        {"duplicate_bills", "tomorrows_file"}),
    "hard-codes the input file": (
        'path = sys.argv[1] if len(sys.argv) > 1 else "data/bills.csv"',
        'path = "data/bills.csv"', {"tomorrows_file"}),
}


@pytest.mark.parametrize("mistake", list(MISTAKES))
def test_each_mistake_is_caught_by_its_own_check(tmp_path, scenario, mistake):
    old, new, expected = MISTAKES[mistake]
    grade = _grade(tmp_path, scenario, _variant(old, new))
    assert grade.main.ok, grade.main.stderr
    assert _failed(grade) == expected, [(r.test, r.message) for r in grade.results
                                         if not r.passed]


def test_unnormalized_claim_ids_leave_good_bills_unpaid(tmp_path, scenario):
    src = _variant("    return (raw or \"\").strip().upper()", "    return raw or \"\"")
    grade = _grade(tmp_path, scenario, src)
    assert "review_limit" in _failed(grade)  # clean bills look unknown, so few are paid
