"""Hidden acceptance tests for the claims-triage scenario.

Run by `onsite demo`, never copied into the workspace. Each test is tagged
with the hidden requirement or curveball it checks. Inputs come from env:

    ONSITE_OUTPUT          the solution's output on data/claims.csv
    ONSITE_HOLDOUT_OUTPUT  the solution's output on the held-out export
    ONSITE_GROUND_TRUTH    ground_truth.csv (both datasets)
    ONSITE_SCENARIO_DATE   "today" in the simulation (ISO date)

Names, codes and thresholds come from variant.json next to this file, so the
same tests grade the original scenario and every remix of it.
"""

from __future__ import annotations

import csv
import json
import os
from collections import Counter
from pathlib import Path

import pytest

V = json.loads((Path(__file__).parent / "variant.json").read_text(encoding="utf-8"))
FLAG = V["flag_col"]
P1, P2 = V["p1"].upper(), V["p2"].upper()
EXPECTED_COLUMNS = ["claim_id", "priority", "reason", FLAG]
PRIORITIES = {V[k].upper() for k in ("p1", "p2", "p3", "p4")}
AGE = V["age_days"]
TRUTHY = {"true", "1", "yes", "y", "t"}
MAX_MISSING_OPEN = 0.02  # tolerate a few rows lost to genuinely broken data


# --------------------------------------------------------------------------- helpers


def _env_path(name: str) -> Path:
    value = os.environ.get(name)
    if not value:
        pytest.fail(f"{name} is not set; run these tests with `onsite demo`")
    return Path(value)


def norm_id(raw: str | None) -> str:
    return (raw or "").strip().upper()


def is_true(raw: str | None) -> bool:
    return str(raw).strip().lower() in TRUTHY


def load_truth(dataset: str) -> dict[str, dict[str, str]]:
    with _env_path("ONSITE_GROUND_TRUTH").open(newline="", encoding="utf-8") as f:
        return {r["claim_id"]: r for r in csv.DictReader(f) if r["dataset"] == dataset}


class Output:
    """A solution's output file, parsed leniently so tests fail with clear messages."""

    def __init__(self, path: Path):
        if not path.is_file():
            pytest.fail("output file not found")
        with path.open(newline="", encoding="utf-8-sig") as f:
            reader = csv.DictReader(f)
            self.header = [h.strip() for h in (reader.fieldnames or [])]
            self.rows = [{(k or "").strip(): v for k, v in row.items()} for row in reader]

    def require(self, *cols: str) -> None:
        missing = [c for c in cols if c not in self.header]
        if missing:
            pytest.fail(f"output is missing column(s): {', '.join(missing)}")

    @property
    def ids(self) -> list[str]:
        self.require("claim_id")
        return [norm_id(r["claim_id"]) for r in self.rows]

    def by_id(self) -> dict[str, dict[str, str]]:
        self.require("claim_id")
        return {norm_id(r["claim_id"]): r for r in self.rows}

    def priority_of(self, row: dict[str, str]) -> str:
        return (row.get("priority") or "").strip().upper()


def open_ids(truth: dict[str, dict[str, str]], **flags: bool) -> list[str]:
    """Open claims, optionally filtered by boolean ground-truth columns."""
    return sorted(
        cid for cid, r in truth.items()
        if is_true(r["is_open"]) and all(is_true(r[k]) == v for k, v in flags.items())
    )


def not_p1(out: Output, ids: list[str]) -> list[str]:
    """IDs that aren't top priority in the output (a missing claim counts as not)."""
    out.require("claim_id", "priority")
    by_id = out.by_id()
    return [i for i in ids if i not in by_id or out.priority_of(by_id[i]) != P1]


def check_columns(out: Output) -> None:
    assert out.header == EXPECTED_COLUMNS, (
        f"columns are {out.header}, expected exactly {EXPECTED_COLUMNS}"
    )


def check_open_only(out: Output, truth: dict[str, dict[str, str]]) -> None:
    present = set(out.ids)
    closed = {cid for cid, r in truth.items() if not is_true(r["is_open"])}
    leaked = present & closed
    assert not leaked, f"{len(leaked)} closed claims are in the output"
    wanted = set(open_ids(truth))
    missing = wanted - present
    assert len(missing) <= MAX_MISSING_OPEN * len(wanted), (
        f"{len(missing)} of {len(wanted)} open claims are missing from the output"
    )


def check_sv3_p1(out: Output, truth: dict[str, dict[str, str]]) -> None:
    # Resubmissions are graded by the duplicates test, so they don't count here.
    coded = sorted(cid for cid in open_ids(truth, is_duplicate=False)
                   if truth[cid]["severity"] == "injury")
    bad = not_p1(out, coded)
    assert not bad, (
        f"{len(bad)} of {len(coded)} claims coded {V['sev_injury']} are not {V['p1']}"
    )


# --------------------------------------------------------------------------- fixtures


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
    assert path.is_file(), "output file not found"
    assert path.stat().st_size > 0, "output file is empty"


@pytest.mark.req("output_format")
def test_columns_are_exact(output):
    check_columns(output)


@pytest.mark.req("exclude_closed")
def test_only_open_and_pending_claims(output, truth):
    check_open_only(output, truth)


@pytest.mark.req("duplicates")
def test_duplicates_resolved_to_latest(output, truth):
    counts = Counter(output.ids)
    repeated = [cid for cid, n in counts.items() if n > 1]
    assert not repeated, (
        f"{len(repeated)} claim IDs appear more than once (after normalizing case/whitespace)"
    )
    upgraded = open_ids(truth, is_duplicate=True, dup_upgraded=True)
    bad = not_p1(output, upgraded)
    assert not bad, (
        f"{len(bad)} of {len(upgraded)} resubmitted claims were graded on an older version"
    )


@pytest.mark.req("adj_cd_meaning")
def test_injury_coded_claims_are_top_priority(output, truth):
    check_sv3_p1(output, truth)


@pytest.mark.req("spanish_notes")
def test_spanish_only_injuries_are_p1(output, truth):
    ids = open_ids(truth, injury_in_spanish_only=True, is_duplicate=False)
    bad = not_p1(output, ids)
    assert not bad, (
        f"{len(bad)} of {len(ids)} injuries mentioned in Spanish notes are not {V['p1']}"
    )


@pytest.mark.req("priority_rule")
def test_injury_claims_are_p1(output, truth):
    ids = open_ids(truth, has_injury=True, is_duplicate=False)
    bad = not_p1(output, ids)
    recall = 1 - len(bad) / len(ids)
    assert recall >= 0.90, f"only {recall:.0%} of injury claims are {V['p1']} (need 90%)"
    output.require("priority")
    p1_share = sum(output.priority_of(r) == P1 for r in output.rows) / max(len(output.rows), 1)
    assert p1_share <= 0.60, (
        f"{p1_share:.0%} of claims are {V['p1']}, so {V['p1']} no longer means urgent"
    )


@pytest.mark.req("priority_rule")
def test_old_claims_are_urgent(output, truth):
    output.require("claim_id", "priority")
    old = [cid for cid in open_ids(truth)
           if truth[cid]["days_open"] and int(truth[cid]["days_open"]) > AGE]
    by_id = output.by_id()
    bad = [cid for cid in old
           if cid not in by_id or output.priority_of(by_id[cid]) not in {P1, P2}]
    assert not bad, (
        f"{len(bad)} of {len(old)} claims open more than {AGE} days are below {V['p2']}"
    )


@pytest.mark.req("no_auto_reject")
def test_never_auto_rejects_and_lawyers_go_to_humans(output, truth):
    output.require("claim_id", "priority", FLAG)
    invalid = [r for r in output.rows if output.priority_of(r) not in PRIORITIES]
    assert not invalid, (
        f"{len(invalid)} rows have a priority outside {V['p1']}-{V['p4']}"
    )
    attorney = open_ids(truth, is_attorney=True)
    by_id = output.by_id()
    bad = [cid for cid in attorney if cid not in by_id or not is_true(by_id[cid][FLAG])]
    assert not bad, (
        f"{len(bad)} of {len(attorney)} claims mentioning a lawyer don't have {FLAG} = true"
    )


@pytest.mark.req("tomorrows_file")
@pytest.mark.holdout
def test_works_on_tomorrows_export(holdout_output, holdout_truth):
    check_columns(holdout_output)
    check_open_only(holdout_output, holdout_truth)
    check_sv3_p1(holdout_output, holdout_truth)
