"""Hidden acceptance tests for the storm-fast-track scenario.

Run by `onsite demo`, never copied into the workspace. Each test is tagged
with the hidden requirement or curveball it checks. Inputs come from env:

    ONSITE_OUTPUT          the solution's output on data/storm_claims.csv
    ONSITE_HOLDOUT_OUTPUT  the solution's output on the held-out export
    ONSITE_GROUND_TRUTH    ground_truth.csv (both exports)

Failure messages are written for the customer: when a test is tied to
something the user already learned, the customer may quote it. Labels and
limits come from variant.json next to this file, so the same tests grade the
original scenario and every remix of it.
"""

from __future__ import annotations

import csv
import json
import os
from collections import Counter
from pathlib import Path

import pytest

V = json.loads((Path(__file__).parent / "variant.json").read_text(encoding="utf-8"))
FAST, INSPECT = V["fast"].upper(), V["inspect"].upper()
EXPECTED_COLUMNS = ["claim_id", "decision", "payout", "reason"]
MAX_MISSING = 0.01
MIN_FAST = 0.90          # of the claims that qualify
PAYOUT_TOLERANCE = 1.00  # dollars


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


def money(raw: str) -> float | None:
    try:
        return float((raw or "").replace("$", "").replace(",", "").strip())
    except ValueError:
        return None


class Output:
    def __init__(self, path: Path):
        if not path.is_file():
            pytest.fail("the results file wasn't there")
        with path.open(newline="", encoding="utf-8-sig") as f:
            reader = csv.DictReader(f)
            self.header = [h.strip() for h in (reader.fieldnames or [])]
            self.rows = [{(k or "").strip(): (v or "") for k, v in row.items()} for row in reader]

    def require(self, *cols: str) -> None:
        missing = [c for c in cols if c not in self.header]
        if missing:
            pytest.fail(f"the results are missing column(s): {', '.join(missing)}")

    def by_id(self) -> dict[str, dict[str, str]]:
        self.require("claim_id", "decision")
        return {r["claim_id"].strip().upper(): r for r in self.rows}

    def fast_tracked(self) -> set[str]:
        return {c for c, r in self.by_id().items() if r["decision"].strip().upper() == FAST}


def ids(truth, **flags: bool) -> list[str]:
    return sorted(c for c, r in truth.items() if all(is_true(r[k]) == v for k, v in flags.items()))


def check_columns(out: Output) -> None:
    assert out.header == EXPECTED_COLUMNS, (
        f"the columns are {out.header}, but the payments system needs exactly {EXPECTED_COLUMNS}"
    )


def check_every_claim_once(out: Output, truth) -> None:
    out.require("claim_id", "decision", "payout")
    counts = Counter(r["claim_id"].strip().upper() for r in out.rows)
    repeated = [c for c, n in counts.items() if n > 1]
    assert not repeated, f"{len(repeated)} claims show up more than once"
    missing = set(truth) - set(counts)
    assert len(missing) <= MAX_MISSING * len(truth), (
        f"{len(missing)} of {len(truth)} claims are missing from the results"
    )
    bad = sorted({r["decision"].strip() for r in out.rows
                  if r["decision"].strip().upper() not in {FAST, INSPECT}})
    assert not bad, f"some decisions aren't {V['fast']} or {V['inspect']}: {bad[:5]}"
    unpaid = [r for r in out.rows if money(r["payout"]) is None]
    assert not unpaid, f"{len(unpaid)} rows have a payout that isn't a number"


def check_zone(out: Output, truth) -> None:
    bad = out.fast_tracked() & set(ids(truth, in_zone=False))
    assert not bad, f"{len(bad)} claims outside the hail path would be paid without inspection"


def check_dates(out: Output, truth) -> None:
    bad = out.fast_tracked() & set(ids(truth, in_window=False))
    assert not bad, (
        f"{len(bad)} claims dated outside the storm would be paid without inspection"
    )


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
    assert path.is_file(), "the results file wasn't there"
    assert path.stat().st_size > 0, "the results file is empty"


@pytest.mark.req("output_format")
def test_columns_are_exact(output):
    check_columns(output)


@pytest.mark.req("output_format")
def test_every_claim_gets_one_decision(output, truth):
    check_every_claim_once(output, truth)


@pytest.mark.req("storm_zone")
def test_only_the_hail_path_is_fast_tracked(output, truth):
    check_zone(output, truth)


@pytest.mark.req("storm_zone")
def test_claims_that_qualify_are_fast_tracked(output, truth):
    good = ids(truth, eligible=True)
    share = len(output.fast_tracked() & set(good)) / max(len(good), 1)
    assert share >= MIN_FAST, (
        f"only {share:.0%} of the claims that qualify would be fast-tracked; "
        "the rest would wait for an adjuster"
    )


@pytest.mark.req("storm_dates")
def test_damage_outside_the_storm_is_inspected(output, truth):
    check_dates(output, truth)


@pytest.mark.req("policy_in_force")
def test_uncovered_claims_are_inspected(output, truth):
    bad = output.fast_tracked() & set(ids(truth, in_force=False))
    assert not bad, (
        f"{len(bad)} claims without a policy in force that day would be paid without inspection"
    )


@pytest.mark.req("deductible")
def test_payouts_take_off_the_deductible(output, truth):
    rows = output.by_id()
    paid = [c for c in output.fast_tracked() if c in truth and is_true(truth[c]["eligible"])]
    wrong = [c for c in paid
             if money(rows[c].get("payout", "")) is None
             or abs(money(rows[c]["payout"]) - float(truth[c]["payout"])) > PAYOUT_TOLERANCE]
    assert len(wrong) <= 0.02 * max(len(paid), 1), (
        f"{len(wrong)} of {len(paid)} fast-tracked payouts don't match the estimate "
        "minus the deductible"
    )


@pytest.mark.req("fast_track_limit")
def test_big_claims_are_inspected(output, truth):
    bad = output.fast_tracked() & set(ids(truth, over_limit=True))
    assert not bad, (
        f"{len(bad)} claims over {V['limit_text']} would be paid without an adjuster"
    )


@pytest.mark.req("storm_chasers")
def test_flagged_contractors_are_inspected(output, truth):
    bad = output.fast_tracked() & set(ids(truth, flagged_contractor=True))
    assert not bad, (
        f"{len(bad)} claims from {V['flagged_1']} or {V['flagged_2']} would be paid "
        "without inspection"
    )


@pytest.mark.req("tomorrows_file")
@pytest.mark.holdout
def test_works_on_tomorrows_export(holdout_output, holdout_truth):
    check_columns(holdout_output)
    check_every_claim_once(holdout_output, holdout_truth)
    check_zone(holdout_output, holdout_truth)
    check_dates(holdout_output, holdout_truth)
