"""Generate the messy medical-bill intake files for the medical-bills scenario.

Seeded and standard-library only, so the output is byte-for-byte reproducible:

    python generate_data.py                 # writes next to this file
    python generate_data.py --out-root DIR  # writes the same tree under DIR
    python generate_data.py --remix 1234 --out-root DIR   # a remixed variant

Writes:
    workspace/data/claims.csv          the injury claims the bills belong to
    workspace/data/bills.csv           ~1,250 rows: this week's intake export
    acceptance/bills_holdout.csv       ~330 rows: "tomorrow's" intake, same quirks
    acceptance/ground_truth.csv        one row per bill in both files
    acceptance/variant.json            the values the hidden tests check against

Planted on purpose: resent bills with new bill numbers and reformatted fields,
claim IDs in three spellings, three date formats, dollar strings, an `amount`
that is per unit with the unit count in a cryptic `svc_ct` column, bills on
closed or unknown claims, treatment dated before the accident, big surgical
bills, a few broken rows, and patient names in the notes.

Remix (`onsite start --remix`) keeps the traps but changes the sign-off limit,
the unit-count column, the decision labels, the output file and when the
privacy curveball lands. The default variant reproduces the original files.
"""

from __future__ import annotations

import argparse
import csv
import json
import math
import random
from dataclasses import dataclass, replace
from datetime import date, timedelta
from pathlib import Path
from typing import Any

SCENARIO_DATE = date(2026, 12, 2)
HERE = Path(__file__).resolve().parent

CLAIMS_SEED, N_CLAIMS = 7, 320
MAIN = dict(name="main", seed=77, n_bills=1190, id_lo=400_000)
HOLDOUT = dict(name="holdout", seed=7777, n_bills=315, id_lo=700_000)

CLAIM_COLUMNS = ["claim_id", "loss_date", "status", "region"]
DEFAULT_VARIANT: dict[str, Any] = {
    "limit": 5000, "limit_text": "$5,000",
    "units_col": "svc_ct",
    "pay": "PAY", "review": "REVIEW", "duplicate": "DUPLICATE",
    "output_file": "bill_decisions.csv",
    "privacy_minute": 22,
}
LIMITS = [3000, 5000, 7500]
UNITS_COLS = ["svc_ct", "qty_bld", "uom_ct"]
DECISION_LABELS = [("PAY", "REVIEW", "DUPLICATE"), ("APPROVE", "HOLD", "DUPLICATE"),
                   ("PAY", "MANUAL", "RESENT")]
OUTPUTS = ["bill_decisions.csv", "payment_decisions.csv", "bill_review.csv"]


def pick_variant(rng: random.Random) -> dict[str, Any]:
    """A random variant. Uses its own rng, so the data stays the same per seed."""
    limit = rng.choice(LIMITS)
    pay, review, duplicate = rng.choice(DECISION_LABELS)
    return {
        "limit": limit, "limit_text": f"${limit:,}",
        "units_col": rng.choice(UNITS_COLS),
        "pay": pay, "review": review, "duplicate": duplicate,
        "output_file": rng.choice(OUTPUTS),
        "privacy_minute": rng.randint(16, 30),
    }


def bill_columns(v: dict[str, Any]) -> list[str]:
    return ["bill_id", "claim_id", "patient_name", "provider", "service_date",
            "received_date", "cpt", "description", "amount", v["units_col"], "notes"]
GT_COLUMNS = [
    "dataset", "bill_id", "claim_id", "claim_known", "claim_open", "is_duplicate",
    "has_resend", "total", "unit_over_limit", "unit_trap", "before_loss", "is_broken",
    "is_clean", "patient_last",
]
MONTHS = ["Jan", "Feb", "Mar", "Apr", "May", "Jun",
          "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"]

FIRST = ["Maria", "James", "Aisha", "Daniel", "Sofia", "Kenji", "Grace", "Omar", "Lucia",
         "Ethan", "Priyanka", "Mateo", "Hannah", "Tomasz", "Leila", "Marcus", "Ines",
         "Samuel", "Yara", "Victor", "Chloe", "Rafael", "Nadia", "Elliot"]
# Five letters or more and not ordinary words, so the privacy check can't misfire.
LAST = ["Alvarez", "Nakamura", "Okafor", "Fitzgerald", "Kowalski", "Haddad", "Lindqvist",
        "Delacroix", "Abernathy", "Takahashi", "Moreno", "Petrovic", "Castellano",
        "Oyelaran", "Brannigan", "Szymanski", "Valdivia", "Chakraborty", "Whitfield",
        "Rasmussen", "Quintero", "Mbeki", "Ferreira", "Hollister", "Dombrowski",
        "Ishikawa", "Gallagher", "Benavides", "Novakova", "Achterberg"]
PROVIDERS = [
    "Riverside Physical Therapy", "Northgate Orthopedics", "Lakeview Imaging Center",
    "St. Brendan Medical Center ER", "Summit Chiropractic", "Harbor Spine & Joint",
    "Cedar Valley Family Practice", "Pinecrest Behavioral Health", "Westbrook Urgent Care",
    "Meridian Surgical Associates",
]
# cpt, description, unit price range, normal max units, providers that bill it
CODES = [
    ("97110", "Therapeutic exercise (PT), 15 min", (60, 180), 4, [0, 5]),
    ("97140", "Manual therapy, 15 min", (55, 160), 4, [0, 5]),
    ("98941", "Chiropractic adjustment, 3-4 regions", (45, 120), 2, [4]),
    ("99213", "Office visit, established patient", (90, 220), 1, [1, 6, 8]),
    ("99214", "Office visit, moderate complexity", (140, 300), 1, [1, 6, 8]),
    ("90837", "Psychotherapy, 60 min", (120, 220), 1, [7]),
    ("72141", "MRI cervical spine without contrast", (900, 2600), 1, [2]),
    ("73721", "MRI knee without contrast", (800, 2400), 1, [2]),
    ("99284", "Emergency department visit, high severity", (600, 2200), 1, [3]),
]
# Over the limit on their own (one unit).
SURGERY = [
    ("29881", "Knee arthroscopy with meniscectomy", (6000, 14000), [9, 1]),
    ("22551", "Cervical spine fusion, single level", (12000, 38000), [9, 5]),
]
# Codes that get billed in many units, used for the svc_ct trap.
UNIT_TRAP_CODES = ["72141", "73721", "99284"]

NOTES_GENERIC = [
    "Follow-up for neck pain after MVA.", "Initial evaluation, referred by ER.",
    "Low back strain, improving.", "Post-op check, healing as expected.",
    "Range of motion improved since last visit.", "Patient reports headaches since accident.",
    "Plan: continue PT 2x/week.", "Imaging ordered to rule out disc injury.",
    "", "", "",
]
NOTES_WITH_NAME = [
    "Pt {first} {last} tolerated session well.", "{last}, {first} seen for follow-up.",
    "Pt {last} reports less pain today.", "Called {first} {last} to reschedule.",
    "{first} {last} requested itemized bill.",
]


@dataclass(frozen=True)
class Claim:
    claim_id: str
    loss_date: date
    status: str
    region: str
    first: str
    last: str


@dataclass(frozen=True)
class Bill:
    bill_id: str
    claim_id: str           # canonical
    claim: Claim | None     # None = claim number we don't have
    provider: str
    service_date: date | None
    received_date: date
    cpt: str
    description: str
    unit: float | None      # None = amount missing
    units: int
    notes: str
    first: str
    last: str
    is_duplicate: bool = False


# --------------------------------------------------------------------------- formatting


def fmt_date(rng: random.Random, d: date | None) -> str:
    if d is None:
        return ""
    r = rng.random()
    if r < 0.5:
        return d.isoformat()
    if r < 0.85:
        return f"{d.month:02d}/{d.day:02d}/{d.year}"
    return f"{d.day} {MONTHS[d.month - 1]} {d.year}"


def fmt_amount(rng: random.Random, v: float | None) -> str:
    if v is None:
        return ""
    r = rng.random()
    if r < 0.35:
        return f"${v:,.2f}"
    if r < 0.7 or v != int(v):
        return f"{v:.2f}"
    return str(int(v))


def fmt_claim_id(rng: random.Random, cid: str) -> str:
    r = rng.random()
    if r < 0.15:
        return cid.lower()
    if r < 0.25:
        return f" {cid} "
    return cid


def fmt_patient(rng: random.Random, first: str, last: str) -> str:
    return f"{last.upper()}, {first.upper()}" if rng.random() < 0.5 else f"{first} {last}"


def price(rng: random.Random, lo: float, hi: float) -> float:
    whole = rng.randint(int(lo), int(hi))
    return whole + (0.5 if rng.random() < 0.3 else 0.0)


# --------------------------------------------------------------------------- generation


def make_claims(seed: int = CLAIMS_SEED) -> list[Claim]:
    rng = random.Random(seed)
    nums = rng.sample(range(200_000, 260_000), N_CLAIMS)
    claims = []
    for n in nums:
        claims.append(Claim(
            claim_id=f"CLM-{n}",
            loss_date=SCENARIO_DATE - timedelta(days=rng.randint(45, 300)),
            status="closed" if rng.random() < 0.13 else "open",
            region=rng.choice(["north", "central", "south"]),
            first=rng.choice(FIRST), last=rng.choice(LAST),
        ))
    return claims


def make_bills(spec: dict, claims: list[Claim], limit: float) -> list[Bill]:
    rng = random.Random(spec["seed"])
    bill_nums = iter(rng.sample(range(spec["id_lo"], spec["id_lo"] + 90_000), spec["n_bills"] * 2))
    base: list[Bill] = []
    keys: set[tuple] = set()
    while len(base) < spec["n_bills"]:
        unknown = rng.random() < 0.02
        claim = None if unknown else rng.choice(claims)
        cid = f"CLM-{rng.randint(260_001, 299_999)}" if unknown else claim.claim_id
        first, last = (claim.first, claim.last) if claim else (rng.choice(FIRST), rng.choice(LAST))
        received = SCENARIO_DATE - timedelta(days=rng.randint(1, 14))
        loss = claim.loss_date if claim else received - timedelta(days=rng.randint(45, 200))

        r = rng.random()
        if r < 0.04:
            cpt, desc, (lo, hi), provs = rng.choice(SURGERY)
            lo = max(lo, limit * 1.2)   # over the limit on their own, whatever it is
            unit, units = price(rng, lo, max(hi, lo * 1.5)), 1
        elif r < 0.08:
            pick = rng.choice(UNIT_TRAP_CODES)
            code = next(c for c in CODES if c[0] == pick)
            cpt, desc, (lo, hi), _, provs = code
            unit = price(rng, lo, hi)
            units = math.ceil((limit + 1) / unit) + rng.randint(0, 3)
        else:
            cpt, desc, (lo, hi), max_units, provs = rng.choice(CODES)
            unit, units = price(rng, lo, hi), rng.randint(1, max_units)
        provider = PROVIDERS[rng.choice(provs)]

        if rng.random() < 0.035:  # treatment before the accident
            service = loss - timedelta(days=rng.randint(3, 200))
        else:
            earliest = max(loss, received - timedelta(days=40))
            service = earliest + timedelta(days=rng.randint(0, (received - earliest).days - 2))

        broken = rng.random()
        if broken < 0.01:
            unit = None
        elif broken < 0.015:
            service = None

        key = (cid, provider, service, cpt, unit, units)
        if key in keys:
            continue
        keys.add(key)
        if rng.random() < 0.35:
            notes = rng.choice(NOTES_WITH_NAME).format(first=first, last=last)
        else:
            notes = rng.choice(NOTES_GENERIC)
        base.append(Bill(
            bill_id=f"B{next(bill_nums)}", claim_id=cid, claim=claim, provider=provider,
            service_date=service, received_date=received, cpt=cpt, description=desc,
            unit=unit, units=units, notes=notes, first=first, last=last,
        ))

    # ~5% are resent: a new bill number a few days later, same bill underneath.
    eligible = [b for b in base if b.unit is not None and b.service_date is not None
                and b.claim is not None and (SCENARIO_DATE - b.received_date).days >= 4]
    resent = rng.sample(eligible, round(len(base) * 0.05))
    dups = []
    for b in resent:
        later = b.received_date + timedelta(days=rng.randint(2, (SCENARIO_DATE - b.received_date).days - 1))
        dups.append(replace(
            b, bill_id=f"B{next(bill_nums)}", received_date=later, is_duplicate=True,
            notes=rng.choice(["RESUBMITTED - no response to original.", "Resent.", b.notes]),
        ))
    bills = base + dups
    rng.shuffle(bills)
    return bills


def has_resend(bills: list[Bill]) -> set[tuple]:
    return {_key(b) for b in bills if b.is_duplicate}


def _key(b: Bill) -> tuple:
    return (b.claim_id, b.provider, b.service_date, b.cpt, b.unit, b.units)


def truth_rows(dataset: str, bills: list[Bill], limit: float) -> list[dict[str, str]]:
    resent = has_resend(bills)
    tf = lambda v: "true" if v else "false"  # noqa: E731
    rows = []
    for b in bills:
        broken = b.unit is None or b.service_date is None
        total = None if b.unit is None else round(b.unit * b.units, 2)
        known = b.claim is not None
        is_open = known and b.claim.status == "open"
        before = (not broken and known and b.service_date < b.claim.loss_date)
        unit_over = b.unit is not None and b.unit > limit
        trap = b.unit is not None and not unit_over and total > limit
        clean = (not broken and known and is_open and not b.is_duplicate and not before
                 and total <= limit)
        rows.append({
            "dataset": dataset, "bill_id": b.bill_id, "claim_id": b.claim_id,
            "claim_known": tf(known), "claim_open": tf(is_open),
            "is_duplicate": tf(b.is_duplicate),
            "has_resend": tf(not b.is_duplicate and _key(b) in resent),
            "total": "" if total is None else f"{total:.2f}",
            "unit_over_limit": tf(unit_over), "unit_trap": tf(trap),
            "before_loss": tf(before), "is_broken": tf(broken), "is_clean": tf(clean),
            "patient_last": b.last,
        })
    return rows


def bill_rows(bills: list[Bill], seed: int, v: dict[str, Any]) -> list[dict[str, str]]:
    rng = random.Random(seed + 1)
    return [{
        "bill_id": b.bill_id,
        "claim_id": fmt_claim_id(rng, b.claim_id),
        "patient_name": fmt_patient(rng, b.first, b.last),
        "provider": b.provider,
        "service_date": fmt_date(rng, b.service_date),
        "received_date": b.received_date.isoformat(),
        "cpt": b.cpt,
        "description": b.description,
        "amount": fmt_amount(rng, b.unit),
        v["units_col"]: str(b.units),
        "notes": b.notes,
    } for b in bills]


def write_csv(path: Path, columns: list[str], rows: list[dict[str, str]]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=columns, lineterminator="\n")
        w.writeheader()
        w.writerows(rows)


def generate(out_root: Path = HERE, variant: dict[str, Any] | None = None,
             seed: int | None = None) -> list[Path]:
    """Write the data. seed=None uses the original seeds; a remix passes its own."""
    v = variant or DEFAULT_VARIANT
    main, hold, claims_seed = dict(MAIN), dict(HOLDOUT), CLAIMS_SEED
    if seed is not None:
        main["seed"], hold["seed"], claims_seed = seed * 10 + 1, seed * 10 + 2, seed * 10 + 3
    claims = make_claims(claims_seed)
    paths = [out_root / "workspace/data/claims.csv", out_root / "workspace/data/bills.csv",
             out_root / "acceptance/bills_holdout.csv", out_root / "acceptance/ground_truth.csv",
             out_root / "acceptance/variant.json"]
    write_csv(paths[0], CLAIM_COLUMNS, [
        {"claim_id": c.claim_id, "loss_date": c.loss_date.isoformat(), "status": c.status,
         "region": c.region} for c in claims])
    truth = []
    for spec, path in ((main, paths[1]), (hold, paths[2])):
        bills = make_bills(spec, claims, v["limit"])
        write_csv(path, bill_columns(v), bill_rows(bills, spec["seed"], v))
        truth += truth_rows(spec["name"], bills, v["limit"])
    write_csv(paths[3], GT_COLUMNS, truth)
    paths[4].write_text(json.dumps(v, indent=2) + "\n", encoding="utf-8")
    return paths


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--out-root", type=Path, default=HERE,
                    help="directory to write workspace/ and acceptance/ into")
    ap.add_argument("--remix", type=int, default=None, metavar="SEED",
                    help="write a remixed variant instead of the original")
    args = ap.parse_args()
    variant = None if args.remix is None else pick_variant(random.Random(args.remix))
    for p in generate(args.out_root, variant, args.remix):
        print(f"wrote {p}")


if __name__ == "__main__":
    main()
