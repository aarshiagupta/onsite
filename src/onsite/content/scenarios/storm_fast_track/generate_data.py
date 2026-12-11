"""Generate the files for the storm-fast-track scenario.

Seeded and standard-library only, so the output is byte-for-byte reproducible:

    python generate_data.py                 # writes next to this file
    python generate_data.py --out-root DIR  # writes the same tree under DIR
    python generate_data.py --remix 1234 --out-root DIR   # a remixed variant

Writes:
    workspace/data/storm_claims.csv      claims filed since the hailstorm
    workspace/data/policies.csv          the policies they're filed against
    workspace/data/storm_zips.txt        ZIP codes in the storm's path
    acceptance/storm_claims_holdout.csv  "tomorrow's" claims, same quirks
    acceptance/ground_truth.csv          one row per claim in both files
    acceptance/variant.json              the values the hidden tests check against

Planted on purpose: ZIPs written as ZIP+4 or with stray spaces, three date
formats, damage dated before the storm, policies that lapsed before it or were
bought after it, a deductible column mixing percentages of the dwelling limit
with flat dollar amounts, estimates over the fast-track limit, and contractor
names in several spellings.

Remix (`onsite start --remix`) keeps the traps but changes the storm's dates,
the fast-track limit, the deductible column, the decision labels, the output
file, which contractors get flagged and when that curveball lands.
"""

from __future__ import annotations

import argparse
import csv
import json
import random
from dataclasses import dataclass
from datetime import date, timedelta
from pathlib import Path
from typing import Any

SCENARIO_DATE = date(2026, 12, 4)
HERE = Path(__file__).resolve().parent

ZONE_SEED = 21
MAIN = dict(name="main", seed=212, n_claims=900, id_lo=600_000)
HOLDOUT = dict(name="holdout", seed=2121, n_claims=300, id_lo=900_000)

CONTRACTORS = ["Apex Roofing", "Summit Storm Restoration", "Front Range Exteriors",
               "Peak Roof & Gutter", "Rocky Mountain Restoration", "Hailstone Builders"]

DEFAULT_VARIANT: dict[str, Any] = {
    "storm_start": "2026-11-28", "storm_end": "2026-11-29",
    "storm_day": "November 28",
    "limit": 15000, "limit_text": "$15,000",
    "ded_col": "wh_ded",
    "fast": "FAST_TRACK", "inspect": "INSPECT",
    "output_file": "fast_track.csv",
    "flagged_1": "Apex Roofing", "flagged_2": "Summit Storm Restoration",
    "chaser_minute": 26,
}
STORM_STARTS = [date(2026, 11, 26), date(2026, 11, 27), date(2026, 11, 28)]
LIMITS = [10000, 15000, 20000]
DED_COLS = ["wh_ded", "wnd_hl_ded", "cat_ded"]
LABELS = [("FAST_TRACK", "INSPECT"), ("FAST", "FIELD"), ("PAY_NOW", "ADJUSTER")]
OUTPUTS = ["fast_track.csv", "storm_decisions.csv", "hail_payouts.csv"]


def pick_variant(rng: random.Random) -> dict[str, Any]:
    """A random variant. Uses its own rng, so the data stays the same per seed."""
    start = rng.choice(STORM_STARTS)
    limit = rng.choice(LIMITS)
    fast, inspect = rng.choice(LABELS)
    flagged = rng.sample(CONTRACTORS, 2)
    return {
        "storm_start": start.isoformat(), "storm_end": (start + timedelta(days=1)).isoformat(),
        "storm_day": f"November {start.day}",
        "limit": limit, "limit_text": f"${limit:,}",
        "ded_col": rng.choice(DED_COLS),
        "fast": fast, "inspect": inspect,
        "output_file": rng.choice(OUTPUTS),
        "flagged_1": flagged[0], "flagged_2": flagged[1],
        "chaser_minute": rng.randint(16, 30),
    }


# --------------------------------------------------------------------------- model


@dataclass(frozen=True)
class Policy:
    policy_no: str
    cov_a: int
    ded: str            # "1%" or "2%" (of cov_a) or a dollar amount like "1000"
    eff: date
    exp: date

    def deductible(self) -> float:
        if self.ded.endswith("%"):
            return self.cov_a * float(self.ded[:-1]) / 100
        return float(self.ded)


@dataclass(frozen=True)
class Claim:
    claim_id: str
    policy: Policy | None   # None = policy number we don't have
    policy_no: str
    zip5: str
    in_zone: bool
    loss: date
    peril: str
    estimate: float
    contractor: str         # "" = none named


def make_zone(seed: int = ZONE_SEED) -> tuple[list[str], list[str]]:
    """(ZIPs in the storm's path, nearby ZIPs outside it)."""
    rng = random.Random(seed)
    zips = [f"{n:05d}" for n in rng.sample(range(80001, 80299), 90)]
    return sorted(zips[:45]), sorted(zips[45:])


def _policy(rng: random.Random, loss: date, kind: str) -> Policy:
    cov_a = rng.randrange(150_000, 650_000, 5_000)
    ded = rng.choices(["1%", "2%", "1000", "2500"], [35, 25, 20, 20])[0]
    if kind == "lapsed":          # ran out before the storm
        exp = loss - timedelta(days=rng.randint(3, 120))
        eff = exp - timedelta(days=365)
    elif kind == "after":         # bought after the storm
        eff = loss + timedelta(days=rng.randint(1, 5))
        exp = eff + timedelta(days=365)
    else:
        eff = loss - timedelta(days=rng.randint(10, 360))
        exp = eff + timedelta(days=365)
    return Policy(f"HO-{rng.randint(1_000_000, 9_999_999)}", cov_a, ded, eff, exp)


def make_claims(spec: dict, zone: list[str], outside: list[str],
                v: dict[str, Any]) -> list[Claim]:
    rng = random.Random(spec["seed"])
    start = date.fromisoformat(v["storm_start"])
    nums = rng.sample(range(spec["id_lo"], spec["id_lo"] + 90_000), spec["n_claims"])
    claims = []
    for n in nums:
        in_zone = rng.random() < 0.82
        zip5 = rng.choice(zone if in_zone else outside)
        r = rng.random()
        if r < 0.12:      # older damage, reported after the storm
            loss = start - timedelta(days=rng.randint(2, 20))
        elif r < 0.15:    # after the storm (not hail from it)
            loss = start + timedelta(days=rng.randint(3, 5))
        else:
            loss = start + timedelta(days=rng.choice([0, 0, 0, 1]))
        kind = rng.choices(["ok", "lapsed", "after"], [93, 5, 2])[0]
        policy = None if rng.random() < 0.01 else _policy(rng, loss, kind)
        over = rng.random() < 0.18
        estimate = round(v["limit"] * (rng.uniform(1.05, 3.0) if over else rng.uniform(0.08, 0.97)),
                         2)
        contractor = rng.choice(CONTRACTORS) if rng.random() < 0.55 else ""
        claims.append(Claim(
            claim_id=f"CAT-{n}", policy=policy,
            policy_no=policy.policy_no if policy else f"HO-{rng.randint(1_000_000, 9_999_999)}",
            zip5=zip5, in_zone=in_zone, loss=loss,
            peril=rng.choices(["hail", "hail", "wind", "hail/wind"], [5, 3, 1, 1])[0],
            estimate=estimate, contractor=contractor,
        ))
    return claims


# --------------------------------------------------------------------------- rendering

MONTHS = ["Jan", "Feb", "Mar", "Apr", "May", "Jun",
          "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"]


def _fmt_date(rng: random.Random, d: date) -> str:
    r = rng.random()
    if r < 0.55:
        return d.isoformat()
    if r < 0.85:
        return f"{d.month:02d}/{d.day:02d}/{d.year}"
    return f"{d.day} {MONTHS[d.month - 1]} {d.year}"


def _fmt_zip(rng: random.Random, z: str) -> str:
    r = rng.random()
    if r < 0.70:
        return z
    if r < 0.92:
        return f"{z}-{rng.randint(1000, 9999)}"
    return f" {z}"


def _fmt_money(rng: random.Random, v: float) -> str:
    return f"${v:,.2f}" if rng.random() < 0.35 else f"{v:.2f}"


def _fmt_contractor(rng: random.Random, name: str) -> str:
    if not name:
        return ""
    r = rng.random()
    if r < 0.5:
        return name
    if r < 0.7:
        return name.upper()
    if r < 0.85:
        return f"{name} LLC"
    return f"{name.lower()}, llc"


def _fmt_ded(rng: random.Random, ded: str) -> str:
    if ded.endswith("%"):
        return ded if rng.random() < 0.8 else ded.replace("%", " %")
    return f"${int(ded):,}" if rng.random() < 0.5 else ded


def claim_rows(claims: list[Claim], seed: int) -> list[dict[str, str]]:
    rng = random.Random(seed + 1)
    return [{
        "claim_id": c.claim_id,
        "policy_no": c.policy_no,
        "zip": _fmt_zip(rng, c.zip5),
        "loss_date": _fmt_date(rng, c.loss),
        "peril": c.peril,
        "est_amount": _fmt_money(rng, c.estimate),
        "contractor": _fmt_contractor(rng, c.contractor),
    } for c in claims]


def policy_rows(claims: list[Claim], v: dict[str, Any], seed: int) -> list[dict[str, str]]:
    rng = random.Random(seed + 2)
    seen, rows = set(), []
    for c in claims:
        p = c.policy
        if p is None or p.policy_no in seen:
            continue
        seen.add(p.policy_no)
        rows.append({
            "policy_no": p.policy_no,
            "cov_a": f"${p.cov_a:,}" if rng.random() < 0.3 else str(p.cov_a),
            v["ded_col"]: _fmt_ded(rng, p.ded),
            "eff_date": _fmt_date(rng, p.eff),
            "exp_date": _fmt_date(rng, p.exp),
        })
    rng.shuffle(rows)
    return rows


def truth_rows(dataset: str, claims: list[Claim], v: dict[str, Any]) -> list[dict[str, str]]:
    tf = lambda b: "true" if b else "false"  # noqa: E731
    start, end = date.fromisoformat(v["storm_start"]), date.fromisoformat(v["storm_end"])
    flagged = {v["flagged_1"], v["flagged_2"]}
    rows = []
    for c in claims:
        in_window = start <= c.loss <= end
        in_force = c.policy is not None and c.policy.eff <= c.loss <= c.policy.exp
        over = c.estimate > v["limit"]
        chaser = c.contractor in flagged
        eligible = c.in_zone and in_window and in_force and not over and not chaser
        payout = max(0.0, c.estimate - c.policy.deductible()) if c.policy else 0.0
        rows.append({
            "dataset": dataset, "claim_id": c.claim_id, "in_zone": tf(c.in_zone),
            "in_window": tf(in_window), "in_force": tf(in_force), "over_limit": tf(over),
            "flagged_contractor": tf(chaser), "eligible": tf(eligible),
            "payout": f"{payout:.2f}" if eligible else "",
        })
    return rows


def write_csv(path: Path, rows: list[dict[str, str]]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=list(rows[0]), lineterminator="\n")
        w.writeheader()
        w.writerows(rows)


def generate(out_root: Path = HERE, variant: dict[str, Any] | None = None,
             seed: int | None = None) -> list[Path]:
    """Write the data. seed=None uses the original seeds; a remix passes its own."""
    v = variant or DEFAULT_VARIANT
    main, hold, zone_seed = dict(MAIN), dict(HOLDOUT), ZONE_SEED
    if seed is not None:
        main["seed"], hold["seed"], zone_seed = seed * 10 + 1, seed * 10 + 2, seed * 10 + 3
    zone, outside = make_zone(zone_seed)
    main_claims = make_claims(main, zone, outside, v)
    hold_claims = make_claims(hold, zone, outside, v)
    paths = {
        "claims": out_root / "workspace/data/storm_claims.csv",
        "policies": out_root / "workspace/data/policies.csv",
        "zips": out_root / "workspace/data/storm_zips.txt",
        "holdout": out_root / "acceptance/storm_claims_holdout.csv",
        "truth": out_root / "acceptance/ground_truth.csv",
        "variant": out_root / "acceptance/variant.json",
    }
    write_csv(paths["claims"], claim_rows(main_claims, main["seed"]))
    write_csv(paths["holdout"], claim_rows(hold_claims, hold["seed"]))
    # One policy file covers both days' claims, as the real policy system would.
    write_csv(paths["policies"], policy_rows(main_claims + hold_claims, v, main["seed"]))
    paths["zips"].write_text(
        "# ZIP codes in the hail path, from the weather service report\n"
        + "\n".join(zone) + "\n", encoding="utf-8")
    write_csv(paths["truth"], truth_rows("main", main_claims, v)
              + truth_rows("holdout", hold_claims, v))
    paths["variant"].write_text(json.dumps(v, indent=2) + "\n", encoding="utf-8")
    return list(paths.values())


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
