"""The storm-fast-track scenario: deterministic data, a failing stub, a passing reference,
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
REFERENCE = FIXTURES / "reference_fast_track.py"
MAKE_ENV = {"PYTHON": sys.executable}
ALL = 11
FILES = ["workspace/data/storm_claims.csv", "workspace/data/policies.csv",
         "workspace/data/storm_zips.txt", "acceptance/storm_claims_holdout.csv",
         "acceptance/ground_truth.csv", "acceptance/variant.json"]


@pytest.fixture(scope="module")
def scenario():
    return loader.get_scenario("storm-fast-track")


def _sha(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _grade(tmp_path: Path, scenario, source: str | None = None) -> demo.Grade:
    ws = tmp_path / "workspace"
    shutil.copytree(scenario.workspace_dir, ws)
    if source is not None:
        (ws / "fast_track.py").write_text(source)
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
    with (scenario.source_dir / "acceptance" / "ground_truth.csv").open() as f:
        truth = [r for r in csv.DictReader(f) if r["dataset"] == "main"]
    data = scenario.workspace_dir / "data"
    with (data / "storm_claims.csv").open() as f:
        claims = list(csv.DictReader(f))
    with (data / "policies.csv").open() as f:
        policies = list(csv.DictReader(f))
    share = lambda col: sum(r[col] == "true" for r in truth) / len(truth)  # noqa: E731

    assert len(claims) == len(truth) == 900
    assert 0.10 <= 1 - share("in_zone") <= 0.25
    assert 0.08 <= 1 - share("in_window") <= 0.20
    assert 0.04 <= 1 - share("in_force") <= 0.15
    assert 0.10 <= share("over_limit") <= 0.25
    assert 0.30 <= share("eligible") <= 0.60
    assert sum(r["payout"] == "0.00" for r in truth) > 20     # damage under the deductible
    assert any("-" in r["zip"] for r in claims) and any(r["zip"].startswith(" ") for r in claims)
    assert any("%" in r["wh_ded"] for r in policies) and any("$" in r["wh_ded"] for r in policies)
    assert any(r["contractor"].isupper() for r in claims)
    assert any("/" in r["loss_date"] for r in claims)


def test_hidden_files_are_not_in_the_workspace(scenario):
    names = {p.name for p in scenario.workspace_dir.rglob("*")}
    assert not names & {"ground_truth.csv", "storm_claims_holdout.csv", "variant.json"}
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
    "ignores the hail path": ("if zip5 not in zone:", "if False:",
                              {"storm_zone", "tomorrows_file"}),
    "reads ZIPs as typed": ('zip5 = re.sub(r"\\D", "", c["zip"])[:5]', 'zip5 = c["zip"]',
                            {"storm_zone"}),
    "ignores the storm dates": ("elif loss is None or not START <= loss <= END:",
                                "elif loss is None:", {"storm_dates", "tomorrows_file"}),
    "ignores policy dates": (
        'elif not (parse_date(policy["eff_date"]) or date.max) <= loss \\\n'
        '                <= (parse_date(policy["exp_date"]) or date.min):',
        "elif False:", {"policy_in_force"}),
    "takes percent deductibles as dollars": (
        "return cov_a * float(raw[:-1].strip()) / 100", "return float(raw[:-1].strip())",
        {"deductible"}),
    "ignores the fast-track limit": ("elif estimate is None or estimate > LIMIT:",
                                     "elif estimate is None:", {"fast_track_limit"}),
    "ignores flagged contractors": ("elif any(name in contractor for name in FLAGGED):",
                                    "elif False:", {"storm_chasers"}),
    "matches contractor names exactly": ("elif any(name in contractor for name in FLAGGED):",
                                         "elif contractor in FLAGGED:", {"storm_chasers"}),
    "hard-codes the input file": (
        'path = sys.argv[1] if len(sys.argv) > 1 else "data/storm_claims.csv"',
        'path = "data/storm_claims.csv"', {"tomorrows_file"}),
}


@pytest.mark.parametrize("mistake", list(MISTAKES))
def test_each_mistake_is_caught_by_its_own_check(tmp_path, scenario, mistake):
    old, new, expected = MISTAKES[mistake]
    grade = _grade(tmp_path, scenario, _variant(old, new))
    assert grade.main.ok, grade.main.stderr
    assert _failed(grade) == expected, [(r.test, r.message) for r in grade.results
                                         if not r.passed]
