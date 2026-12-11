"""Generate the files for the claim-assignment scenario.

Seeded and standard-library only, so the output is byte-for-byte reproducible:

    python generate_data.py                 # writes next to this file
    python generate_data.py --out-root DIR  # writes the same tree under DIR
    python generate_data.py --remix 1234 --out-root DIR   # a remixed variant

Writes:
    workspace/data/new_claims.csv        today's new claims, waiting for an adjuster
    workspace/data/adjusters.csv         the adjusters, their licenses and caseloads
    workspace/data/pto.csv               time off, past, present and future
    acceptance/new_claims_holdout.csv    "tomorrow's" new claims, same quirks
    acceptance/ground_truth.csv          one row per claim in both files
    acceptance/adjusters_truth.csv       what each adjuster can actually take
    acceptance/variant.json              the values the hidden tests check against

Planted on purpose: license lists in four spellings, loss states written three
ways, a cryptic level column (sometimes running backwards), Spanish-language
claim notes, adjusters already at or over their caseload cap, time off in two
date formats with most of it not today, and a few claims nobody is licensed for.

Remix (`onsite start --remix`) keeps the traps but changes the caseload cap,
the daily limit, the license and level columns and codes, the label for an
unassigned claim, the output file and when the daily-limit curveball lands.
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

SCENARIO_DATE = date(2026, 12, 3)
HERE = Path(__file__).resolve().parent

ADJ_SEED, N_ADJ = 11, 60
MAIN = dict(name="main", seed=111, n_claims=180, id_lo=500_000)
HOLDOUT = dict(name="holdout", seed=1111, n_claims=95, id_lo=800_000)

STATES = ["TX", "NM", "OK", "AZ", "CO", "LA"]
STATE_NAMES = {"TX": "Texas", "NM": "New Mexico", "OK": "Oklahoma", "AZ": "Arizona",
               "CO": "Colorado", "LA": "Louisiana"}
NOBODY = ["KS", "WY"]  # loss states no adjuster is licensed in

DEFAULT_VARIANT: dict[str, Any] = {
    "cap": 30, "daily_max": 8,
    "lic_col": "lic",
    "lvl_col": "lvl", "lvl_junior": "1", "lvl_mid": "2", "lvl_senior": "3",
    "unassigned": "UNASSIGNED",
    "output_file": "assignments.csv",
    "daily_minute": 24,
}
CAPS = [25, 30, 35]
DAILY = [6, 8, 10]
LIC_COLS = ["lic", "lic_st", "st_lic"]
# (column, junior, mid, senior): two run backwards on purpose.
LEVELS = [("lvl", "1", "2", "3"), ("tier", "C", "B", "A"), ("grade", "3", "2", "1"),
          ("lvl", "JR", "AD", "SR")]
UNASSIGNED = ["UNASSIGNED", "NONE", "QUEUE"]
OUTPUTS = ["assignments.csv", "claim_assignments.csv", "adjuster_routing.csv"]


def pick_variant(rng: random.Random) -> dict[str, Any]:
    """A random variant. Uses its own rng, so the data stays the same per seed."""
    lvl_col, junior, mid, senior = rng.choice(LEVELS)
    return {
        "cap": rng.choice(CAPS), "daily_max": rng.choice(DAILY),
        "lic_col": rng.choice(LIC_COLS),
        "lvl_col": lvl_col, "lvl_junior": junior, "lvl_mid": mid, "lvl_senior": senior,
        "unassigned": rng.choice(UNASSIGNED),
        "output_file": rng.choice(OUTPUTS),
        "daily_minute": rng.randint(16, 30),
    }


# --------------------------------------------------------------------------- phrases

FIRST = ["Ana", "Ben", "Carla", "Derek", "Elena", "Frank", "Gloria", "Hector", "Irene",
         "Jamal", "Karen", "Luis", "Mona", "Nate", "Olga", "Pedro", "Quinn", "Rosa",
         "Sean", "Tara", "Victor", "Wendy", "Xavier", "Yolanda", "Zach", "Beatriz",
         "Carlos", "Diane", "Ernesto", "Fiona"]
LAST = ["Garza", "Holt", "Ibarra", "Jensen", "Kim", "Lozano", "Mercer", "Nash", "Ortega",
        "Price", "Quiroga", "Reyes", "Sato", "Trevino", "Underwood", "Vance", "Webb",
        "Young", "Zamora", "Becker", "Cruz", "Dalton", "Esparza", "Flynn"]

NOTES = {
    "en": [
        "rear-ended at a stoplight, bumper damage",
        "hail dented the hood and roof",
        "tree limb fell on the carport during the storm",
        "kitchen pipe burst, water on the floor",
        "sideswiped in a parking garage",
        "windshield cracked on the highway",
        "insured slipped on the porch steps and hurt her back",
        "driver taken to urgent care with neck pain",
        "break-in, laptop and TV stolen",
        "basement took on water after heavy rain",
    ],
    "es": [
        "me chocaron por detrás en el semáforo",
        "el granizo dañó el techo del carro",
        "se cayó una rama sobre la cochera durante la tormenta",
        "se rompió la tubería de la cocina y hay agua en el piso",
        "me rayaron el carro en el estacionamiento",
        "se rompió el parabrisas en la carretera",
        "la asegurada se cayó en las escaleras y le duele la espalda",
        "llevaron al conductor a la clínica por dolor de cuello",
        "entraron a robar y se llevaron la computadora",
        "se inundó el sótano después de la lluvia",
    ],
}
INJURY_NOTES = {6, 7}  # indexes into NOTES of the notes that describe an injury
EXTRAS = {
    "en": ["photos attached", "called twice for an update", "police report on file", ""],
    "es": ["fotos adjuntas", "llamó dos veces para preguntar", "hay reporte de policía", ""],
}
COVERAGES = [("BI", 0.20), ("PD", 0.30), ("COLL", 0.25), ("COMP", 0.15), ("HO", 0.10)]


# --------------------------------------------------------------------------- model


@dataclass(frozen=True)
class Adjuster:
    adj_id: str
    name: str
    states: tuple[str, ...]
    speaks_es: bool
    level: str          # junior | mid | senior
    headroom: int       # cap - open caseload (<= 0 means full)
    out_today: bool


@dataclass(frozen=True)
class Claim:
    claim_id: str
    state: str
    coverage: str
    lang: str
    notes: str


def _adjuster(rng: random.Random, num: int, *, home: str | None = None,
              senior_es: bool = False) -> Adjuster:
    home = home or rng.choice(STATES)
    others = rng.sample([s for s in STATES if s != home], rng.choice([0, 1, 1, 2]))
    level = "senior" if senior_es else rng.choices(["junior", "mid", "senior"], [4, 3, 3])[0]
    r = rng.random()
    headroom = rng.randint(6, 18) if r < 0.72 else rng.randint(1, 5) if r < 0.88 \
        else rng.randint(-3, 0)
    if senior_es:
        headroom = max(headroom, 8)
    return Adjuster(
        adj_id=f"ADJ-{num}",
        name=f"{rng.choice(FIRST)} {rng.choice(LAST)}",
        states=tuple([home, *others]),
        speaks_es=senior_es or rng.random() < 0.35,
        level=level,
        headroom=headroom,
        out_today=False,
    )


def make_adjusters(seed: int = ADJ_SEED) -> list[Adjuster]:
    rng = random.Random(seed)
    nums = rng.sample(range(100, 999), N_ADJ)
    # Two available senior Spanish speakers per state, so every claim has someone.
    adjs = [_adjuster(rng, nums[i], home=STATES[i // 2], senior_es=True)
            for i in range(2 * len(STATES))]
    adjs += [_adjuster(rng, n) for n in nums[len(adjs):]]
    out = set(rng.sample(range(len(STATES) * 2, N_ADJ), 7))
    adjs = [Adjuster(**{**a.__dict__, "out_today": i in out}) for i, a in enumerate(adjs)]
    rng.shuffle(adjs)
    return adjs


def make_claims(spec: dict) -> list[Claim]:
    rng = random.Random(spec["seed"])
    nums = rng.sample(range(spec["id_lo"], spec["id_lo"] + 90_000), spec["n_claims"])
    claims = []
    for n in nums:
        state = rng.choice(NOBODY) if rng.random() < 0.025 else \
            rng.choices(STATES, [0.30, 0.15, 0.15, 0.15, 0.15, 0.10])[0]
        lang = "es" if rng.random() < 0.22 else "en"
        coverage = rng.choices([c for c, _ in COVERAGES], [w for _, w in COVERAGES])[0]
        pool = [i for i in range(len(NOTES[lang])) if (i in INJURY_NOTES) == (coverage == "BI")]
        notes = NOTES[lang][rng.choice(pool)]
        extra = rng.choice(EXTRAS[lang])
        claims.append(Claim(
            claim_id=f"CLM-{n}", state=state, coverage=coverage,
            lang=lang, notes=f"{notes}. {extra}" if extra else notes,
        ))
    return claims


# --------------------------------------------------------------------------- rendering


def _fmt_lic(rng: random.Random, states: tuple[str, ...]) -> str:
    r = rng.random()
    if r < 0.40:
        return "|".join(states)
    if r < 0.65:
        return ", ".join(states)
    if r < 0.85:
        return " | ".join(s.lower() for s in states)
    return ";".join(states)


def _fmt_langs(rng: random.Random, es: bool) -> str:
    if not es:
        return rng.choice(["EN", "EN", "en", "English"])
    return rng.choice(["EN/ES", "EN, ES", "es/en", "English, Spanish", "EN/ES"])


def _fmt_state(rng: random.Random, state: str) -> str:
    r = rng.random()
    if r < 0.82 or state not in STATE_NAMES:
        return state
    return state.lower() if r < 0.92 else STATE_NAMES[state]


def _fmt_date(rng: random.Random, d: date) -> str:
    return d.isoformat() if rng.random() < 0.6 else f"{d.month:02d}/{d.day:02d}/{d.year}"


def adjuster_rows(adjs: list[Adjuster], v: dict[str, Any], seed: int) -> list[dict[str, str]]:
    rng = random.Random(seed + 1)
    code = {"junior": v["lvl_junior"], "mid": v["lvl_mid"], "senior": v["lvl_senior"]}
    return [{
        "adj_id": a.adj_id,
        "name": a.name,
        v["lic_col"]: _fmt_lic(rng, a.states),
        v["lvl_col"]: code[a.level],
        "langs": _fmt_langs(rng, a.speaks_es),
        "open_ct": str(v["cap"] - a.headroom),
    } for a in adjs]


def pto_rows(adjs: list[Adjuster], seed: int) -> list[dict[str, str]]:
    """Today's absences plus older and upcoming ones that don't matter today."""
    rng = random.Random(seed + 2)
    rows = []
    for a in adjs:
        if a.out_today:
            start = SCENARIO_DATE - timedelta(days=rng.randint(0, 3))
            end = SCENARIO_DATE + timedelta(days=rng.randint(0, 6))
        elif rng.random() < 0.15:
            if rng.random() < 0.5:   # already back
                end = SCENARIO_DATE - timedelta(days=rng.randint(1, 20))
                start = end - timedelta(days=rng.randint(0, 6))
            else:                    # leaving later
                start = SCENARIO_DATE + timedelta(days=rng.randint(1, 20))
                end = start + timedelta(days=rng.randint(0, 6))
        else:
            continue
        rows.append({
            "adj_id": a.adj_id.lower() if rng.random() < 0.15 else a.adj_id,
            "start": _fmt_date(rng, start), "end": _fmt_date(rng, end),
            "type": rng.choice(["vacation", "sick", "training", "personal"]),
        })
    rng.shuffle(rows)
    return rows


def claim_rows(claims: list[Claim], seed: int) -> list[dict[str, str]]:
    rng = random.Random(seed + 1)
    return [{
        "claim_id": c.claim_id,
        "policy_no": f"LR-{rng.randint(1_000_000, 9_999_999)}",
        "loss_state": _fmt_state(rng, c.state),
        "cov": c.coverage,
        "reported": (SCENARIO_DATE - timedelta(days=rng.choice([0, 0, 1]))).isoformat(),
        "notes": c.notes,
    } for c in claims]


def qualifies(a: Adjuster, c: Claim) -> bool:
    """Static qualifications: licensed, in today, has room, speaks the language,
    senior for injuries."""
    return (c.state in a.states and not a.out_today and a.headroom > 0
            and (c.lang != "es" or a.speaks_es)
            and (c.coverage != "BI" or a.level == "senior"))


def truth_rows(dataset: str, claims: list[Claim], adjs: list[Adjuster]) -> list[dict[str, str]]:
    tf = lambda b: "true" if b else "false"  # noqa: E731
    return [{
        "dataset": dataset, "claim_id": c.claim_id, "state": c.state,
        "is_spanish": tf(c.lang == "es"), "is_injury": tf(c.coverage == "BI"),
        "assignable": tf(any(qualifies(a, c) for a in adjs)),
    } for c in claims]


def adjuster_truth(adjs: list[Adjuster], v: dict[str, Any]) -> list[dict[str, str]]:
    tf = lambda b: "true" if b else "false"  # noqa: E731
    return [{
        "adj_id": a.adj_id, "states": "|".join(a.states), "speaks_es": tf(a.speaks_es),
        "senior": tf(a.level == "senior"), "out_today": tf(a.out_today),
        "open_ct": str(v["cap"] - a.headroom),
    } for a in sorted(adjs, key=lambda a: a.adj_id)]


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
    main, hold, adj_seed = dict(MAIN), dict(HOLDOUT), ADJ_SEED
    if seed is not None:
        main["seed"], hold["seed"], adj_seed = seed * 10 + 1, seed * 10 + 2, seed * 10 + 3
    adjs = make_adjusters(adj_seed)
    main_claims, hold_claims = make_claims(main), make_claims(hold)
    paths = {
        "claims": out_root / "workspace/data/new_claims.csv",
        "adjusters": out_root / "workspace/data/adjusters.csv",
        "pto": out_root / "workspace/data/pto.csv",
        "holdout": out_root / "acceptance/new_claims_holdout.csv",
        "truth": out_root / "acceptance/ground_truth.csv",
        "adj_truth": out_root / "acceptance/adjusters_truth.csv",
        "variant": out_root / "acceptance/variant.json",
    }
    write_csv(paths["claims"], claim_rows(main_claims, main["seed"]))
    write_csv(paths["holdout"], claim_rows(hold_claims, hold["seed"]))
    write_csv(paths["adjusters"], adjuster_rows(adjs, v, adj_seed))
    write_csv(paths["pto"], pto_rows(adjs, adj_seed))
    write_csv(paths["truth"], truth_rows("main", main_claims, adjs)
              + truth_rows("holdout", hold_claims, adjs))
    write_csv(paths["adj_truth"], adjuster_truth(adjs, v))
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
