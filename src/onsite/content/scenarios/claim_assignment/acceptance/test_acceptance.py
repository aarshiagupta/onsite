"""Hidden acceptance tests for the claim-assignment scenario.

Run by `onsite demo`, never copied into the workspace. Each test is tagged
with the hidden requirement or curveball it checks. Inputs come from env:

    ONSITE_OUTPUT          the solution's output on data/new_claims.csv
    ONSITE_HOLDOUT_OUTPUT  the solution's output on the held-out batch
    ONSITE_GROUND_TRUTH    ground_truth.csv (both batches); adjusters_truth.csv
                           sits next to it

Failure messages are written for the customer: when a test is tied to
something the user already learned, the customer may quote it. Names, codes
and limits come from variant.json next to this file, so the same tests grade
the original scenario and every remix of it.
"""

from __future__ import annotations

import csv
import json
import os
from collections import Counter
from pathlib import Path

import pytest

V = json.loads((Path(__file__).parent / "variant.json").read_text(encoding="utf-8"))
UNASSIGNED = V["unassigned"].upper()
EXPECTED_COLUMNS = ["claim_id", "adjuster_id", "reason"]
MAX_MISSING = 0.01
MIN_ASSIGNED = 0.95   # of the claims someone could take


def _env_path(name: str) -> Path:
    value = os.environ.get(name)
    if not value:
        pytest.fail(f"{name} is not set; run these tests with `onsite demo`")
    return Path(value)


def is_true(raw: str | None) -> bool:
    return str(raw).strip().lower() == "true"


def load_truth(dataset: str) -> dict[str, dict[str, str]]:
    with _env_path("ONSITE_GROUND_TRUTH").open(newline="", encoding="utf-8") as f:
        return {r["claim_id"]: r for r in csv.DictReader(f) if r["dataset"] == dataset}


def load_adjusters() -> dict[str, dict[str, str]]:
    path = _env_path("ONSITE_GROUND_TRUTH").with_name("adjusters_truth.csv")
    with path.open(newline="", encoding="utf-8") as f:
        return {r["adj_id"]: r for r in csv.DictReader(f)}


class Output:
    def __init__(self, path: Path):
        if not path.is_file():
            pytest.fail("the assignments file wasn't there")
        with path.open(newline="", encoding="utf-8-sig") as f:
            reader = csv.DictReader(f)
            self.header = [h.strip() for h in (reader.fieldnames or [])]
            self.rows = [{(k or "").strip(): (v or "") for k, v in row.items()} for row in reader]

    def require(self, *cols: str) -> None:
        missing = [c for c in cols if c not in self.header]
        if missing:
            pytest.fail(f"the assignments are missing column(s): {', '.join(missing)}")

    def assignments(self) -> dict[str, str]:
        """claim -> adjuster ID, or UNASSIGNED."""
        self.require("claim_id", "adjuster_id")
        return {r["claim_id"].strip().upper(): r["adjuster_id"].strip().upper()
                for r in self.rows}

    def assigned(self) -> dict[str, str]:
        return {c: a for c, a in self.assignments().items() if a != UNASSIGNED}


def check_columns(out: Output) -> None:
    assert out.header == EXPECTED_COLUMNS, (
        f"the columns are {out.header}, but the claims system needs exactly {EXPECTED_COLUMNS}"
    )


def check_every_claim_once(out: Output, truth, adjusters) -> None:
    out.require("claim_id", "adjuster_id")
    counts = Counter(r["claim_id"].strip().upper() for r in out.rows)
    repeated = [c for c, n in counts.items() if n > 1]
    assert not repeated, f"{len(repeated)} claims show up more than once"
    missing = set(truth) - set(counts)
    assert len(missing) <= MAX_MISSING * len(truth), (
        f"{len(missing)} of {len(truth)} new claims are missing from the assignments"
    )
    unknown = sorted({a for a in out.assignments().values()
                      if a != UNASSIGNED and a not in adjusters})
    assert not unknown, (
        f"some claims went to people who aren't on the roster: {unknown[:5]}"
    )


def check_licensed(out: Output, truth, adjusters) -> None:
    bad = [c for c, a in out.assigned().items()
           if c in truth and a in adjusters
           and truth[c]["state"] not in adjusters[a]["states"].split("|")]
    assert not bad, f"{len(bad)} claims went to adjusters who aren't licensed in that state"


def check_most_assigned(out: Output, truth) -> None:
    can = [c for c, r in truth.items() if is_true(r["assignable"])]
    done = out.assigned()
    share = sum(c in done for c in can) / max(len(can), 1)
    assert share >= MIN_ASSIGNED, (
        f"only {share:.0%} of the claims someone could take got an adjuster; "
        "the rest would land back on a supervisor"
    )


def check_out_today(out: Output, adjusters) -> None:
    away = {a for a, r in adjusters.items() if is_true(r["out_today"])}
    bad = [c for c, a in out.assigned().items() if a in away]
    assert not bad, f"{len(bad)} claims went to people who are out today"


@pytest.fixture(scope="module")
def adjusters():
    return load_adjusters()


@pytest.fixture(scope="module")
def truth():
    return load_truth("main")


@pytest.fixture(scope="module")
def holdout_truth():
    return load_truth("holdout")


@pytest.fixture(scope="module")
def output():
    return Output(_env_path("ONSITE_OUTPUT"))


@pytest.fixture(scope="module")
def holdout_output():
    return Output(_env_path("ONSITE_HOLDOUT_OUTPUT"))


# --------------------------------------------------------------------------- tests


@pytest.mark.req("output_format")
def test_output_file_exists():
    path = _env_path("ONSITE_OUTPUT")
    assert path.is_file(), "the assignments file wasn't there"
    assert path.stat().st_size > 0, "the assignments file is empty"


@pytest.mark.req("output_format")
def test_columns_are_exact(output):
    check_columns(output)


@pytest.mark.req("output_format")
def test_every_claim_gets_one_row(output, truth, adjusters):
    check_every_claim_once(output, truth, adjusters)


@pytest.mark.req("licensing")
def test_only_licensed_adjusters(output, truth, adjusters):
    check_licensed(output, truth, adjusters)


@pytest.mark.req("licensing")
def test_claims_someone_can_take_get_assigned(output, truth):
    check_most_assigned(output, truth)


@pytest.mark.req("caseload_cap")
def test_nobody_goes_over_the_caseload_cap(output, adjusters):
    new = Counter(output.assigned().values())
    over = [a for a, n in new.items() if a in adjusters
            and int(adjusters[a]["open_ct"]) + n > V["cap"]]
    assert not over, f"{len(over)} adjusters would end up with more than {V['cap']} open claims"


@pytest.mark.req("spanish_claims")
def test_spanish_claims_go_to_spanish_speakers(output, truth, adjusters):
    bad = [c for c, a in output.assigned().items()
           if c in truth and is_true(truth[c]["is_spanish"]) and a in adjusters
           and not is_true(adjusters[a]["speaks_es"])]
    assert not bad, f"{len(bad)} claims written in Spanish went to someone who doesn't speak it"


@pytest.mark.req("senior_for_injury")
def test_injury_claims_go_to_senior_adjusters(output, truth, adjusters):
    bad = [c for c, a in output.assigned().items()
           if c in truth and is_true(truth[c]["is_injury"]) and a in adjusters
           and not is_true(adjusters[a]["senior"])]
    assert not bad, f"{len(bad)} bodily injury claims went to someone who isn't senior"


@pytest.mark.req("out_today")
def test_nobody_out_today_gets_claims(output, adjusters):
    check_out_today(output, adjusters)


@pytest.mark.req("daily_limit")
def test_nobody_gets_too_many_new_claims(output):
    new = Counter(output.assigned().values())
    over = [a for a, n in new.items() if n > V["daily_max"]]
    assert not over, (
        f"{len(over)} adjusters would get more than {V['daily_max']} new claims today"
    )


@pytest.mark.req("tomorrows_file")
@pytest.mark.holdout
def test_works_on_tomorrows_claims(holdout_output, holdout_truth, adjusters):
    check_columns(holdout_output)
    check_every_claim_once(holdout_output, holdout_truth, adjusters)
    check_licensed(holdout_output, holdout_truth, adjusters)
    check_most_assigned(holdout_output, holdout_truth)
    check_out_today(holdout_output, adjusters)
