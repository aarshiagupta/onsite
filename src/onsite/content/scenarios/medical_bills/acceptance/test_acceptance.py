"""Hidden acceptance tests for the medical-bills scenario.

Run by `onsite demo`, never copied into the workspace. Each test is tagged
with the hidden requirement or curveball it checks. Inputs come from env:

    ONSITE_OUTPUT          the solution's output on data/bills.csv
    ONSITE_HOLDOUT_OUTPUT  the solution's output on the held-out intake file
    ONSITE_GROUND_TRUTH    ground_truth.csv (both datasets)

Failure messages are written for the customer: when a test is tied to
something the user already learned, the customer may quote it. Labels and the
limit come from variant.json next to this file, so the same tests grade the
original scenario and every remix of it.
"""

from __future__ import annotations

import csv
import json
import os
import re
from collections import Counter
from pathlib import Path

import pytest

V = json.loads((Path(__file__).parent / "variant.json").read_text(encoding="utf-8"))
PAY, REVIEW, DUP = V["pay"].upper(), V["review"].upper(), V["duplicate"].upper()
EXPECTED_COLUMNS = ["bill_id", "decision", "reason"]
DECISIONS = {PAY, REVIEW, DUP}
LIMIT_TEXT = V["limit_text"]
MAX_MISSING = 0.01   # tolerate a row or two lost to genuinely broken data
MIN_CLEAN_PAID = 0.85


def _env_path(name: str) -> Path:
    value = os.environ.get(name)
    if not value:
        pytest.fail(f"{name} is not set; run these tests with `onsite demo`")
    return Path(value)


def is_true(raw: str | None) -> bool:
    return str(raw).strip().lower() == "true"


def load_truth(dataset: str) -> dict[str, dict[str, str]]:
    with _env_path("ONSITE_GROUND_TRUTH").open(newline="", encoding="utf-8") as f:
        return {r["bill_id"]: r for r in csv.DictReader(f) if r["dataset"] == dataset}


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

    def decisions(self) -> dict[str, str]:
        self.require("bill_id", "decision")
        return {r["bill_id"].strip().upper(): r["decision"].strip().upper() for r in self.rows}


def ids(truth, **flags: bool) -> list[str]:
    return sorted(b for b, r in truth.items() if all(is_true(r[k]) == v for k, v in flags.items()))


def paid(out: Output, bill_ids: list[str]) -> list[str]:
    """Bills marked to be paid (a missing bill isn't paid)."""
    d = out.decisions()
    return [b for b in bill_ids if d.get(b) == PAY]


def check_columns(out: Output) -> None:
    assert out.header == EXPECTED_COLUMNS, (
        f"the columns are {out.header}, but the payments system needs exactly {EXPECTED_COLUMNS}"
    )


def check_every_bill_once(out: Output, truth) -> None:
    out.require("bill_id", "decision")
    counts = Counter(r["bill_id"].strip().upper() for r in out.rows)
    repeated = [b for b, n in counts.items() if n > 1]
    assert not repeated, f"{len(repeated)} bills show up more than once in the results"
    missing = set(truth) - set(counts)
    assert len(missing) <= MAX_MISSING * len(truth), (
        f"{len(missing)} of {len(truth)} bills are missing from the results"
    )
    bad = sorted({r["decision"].strip() for r in out.rows} - DECISIONS
                 - {d.lower() for d in DECISIONS} - {d.title() for d in DECISIONS})
    assert not bad, f"some decisions aren't {V['pay']}, {V['review']} or {V['duplicate']}: {bad[:5]}"


def check_duplicates(out: Output, truth) -> None:
    d = out.decisions()
    dups = ids(truth, is_duplicate=True)
    missed = [b for b in dups if d.get(b) != DUP]
    assert not missed, (
        f"{len(missed)} of {len(dups)} resent bills weren't marked {V['duplicate']}, "
        "so they'd be paid twice"
    )
    firsts = ids(truth, has_resend=True)
    wrong = [b for b in firsts if d.get(b) == DUP]
    assert not wrong, (
        f"{len(wrong)} original bills were marked {V['duplicate']} instead of their later copies"
    )


def check_open_claims(out: Output, truth) -> None:
    on_closed = ids(truth, claim_open=False, is_duplicate=False)
    bad = paid(out, on_closed)
    assert not bad, f"{len(bad)} bills on closed or unknown claims would be paid"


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
def test_every_bill_gets_one_decision(output, truth):
    check_every_bill_once(output, truth)


@pytest.mark.req("duplicate_bills")
def test_resent_bills_are_duplicates(output, truth):
    check_duplicates(output, truth)


@pytest.mark.req("open_claims")
def test_no_payments_on_closed_or_unknown_claims(output, truth):
    check_open_claims(output, truth)


@pytest.mark.req("review_limit")
def test_big_bills_need_sign_off(output, truth):
    big = ids(truth, unit_over_limit=True, is_duplicate=False)
    bad = paid(output, big)
    assert not bad, (
        f"{len(bad)} of {len(big)} bills over {LIMIT_TEXT} would be paid without sign-off"
    )


@pytest.mark.req("review_limit")
def test_clean_bills_are_paid(output, truth):
    clean = ids(truth, is_clean=True)
    share = len(paid(output, clean)) / max(len(clean), 1)
    assert share >= MIN_CLEAN_PAID, (
        f"only {share:.0%} of the bills that look fine would be paid; "
        "the rest would still sit in the review queue"
    )


@pytest.mark.req("svc_ct_meaning")
def test_bill_totals_count_every_unit(output, truth):
    trap = ids(truth, unit_trap=True, is_duplicate=False)
    bad = paid(output, trap)
    assert not bad, (
        f"{len(bad)} of {len(trap)} bills totaling over {LIMIT_TEXT} (counting every unit) "
        "would be paid without sign-off"
    )


@pytest.mark.req("service_dates")
def test_treatment_before_the_accident_is_not_paid(output, truth):
    before = ids(truth, before_loss=True, is_duplicate=False)
    bad = paid(output, before)
    assert not bad, (
        f"{len(bad)} of {len(before)} bills for treatment before the accident would be paid"
    )


@pytest.mark.req("patient_privacy")
def test_no_patient_names_in_results(output, truth):
    names = {r["patient_last"].lower() for r in truth.values()}
    pattern = re.compile(r"\b(" + "|".join(sorted(map(re.escape, names))) + r")\b", re.I)
    leaking = [r for r in output.rows if pattern.search(" ".join(r.values()))]
    assert not leaking, f"patient names show up in {len(leaking)} rows of the results"


@pytest.mark.req("tomorrows_file")
@pytest.mark.holdout
def test_works_on_tomorrows_intake(holdout_output, holdout_truth):
    check_columns(holdout_output)
    check_every_bill_once(holdout_output, holdout_truth)
    check_duplicates(holdout_output, holdout_truth)
    check_open_claims(holdout_output, holdout_truth)
