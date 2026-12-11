"""Generate the messy claims exports for the claims-triage scenario.

Seeded and standard-library only, so the output is byte-for-byte reproducible:

    python generate_data.py                 # writes next to this file
    python generate_data.py --out-root DIR  # writes the same tree under DIR
    python generate_data.py --remix 1234 --out-root DIR   # a remixed variant

Writes:
    workspace/data/claims.csv        ~1,500 rows: the customer's export
    acceptance/claims_holdout.csv    ~400 rows: "tomorrow's" export, same quirks
    acceptance/ground_truth.csv      one row per real claim in both files
    acceptance/variant.json          the values the hidden tests check against

Remix (`onsite start --remix`) keeps the traps but changes what you could
memorize: the age threshold, the severity code column and its codes, the
closed status, the output file and flag column, the priority labels and when
the legal curveball lands. scenario.yaml reads the same values through
{{placeholders}}. The default variant reproduces the original files exactly.

The mess is planted on purpose (see SPEC section 10.1): duplicate resubmissions
with inconsistently formatted IDs, three date formats, sloppy categoricals,
dollar strings, closed claims, Spanish notes, injuries that only show up in
the notes, and the occasional attorney.
"""

from __future__ import annotations

import argparse
import csv
import json
import random
from dataclasses import dataclass, replace
from datetime import date, timedelta
from pathlib import Path
from typing import Any

SCENARIO_DATE = date(2026, 12, 1)
HERE = Path(__file__).resolve().parent

MAIN = dict(name="main", seed=42, n_claims=1442, id_lo=100_000)
HOLDOUT = dict(name="holdout", seed=4242, n_claims=385, id_lo=300_000)

GT_COLUMNS = [
    "dataset", "claim_id", "is_open", "has_injury", "injury_in_spanish_only",
    "is_attorney", "severity", "filed_date_normalized", "days_open",
    "is_duplicate", "dup_upgraded", "canonical_row",
]

# --------------------------------------------------------------------------- variants

DEFAULT_VARIANT: dict[str, Any] = {
    "age_days": 30,                 # open longer than this is urgent
    "sev_col": "adj_cd",
    "sev_minor": "SV1", "sev_moderate": "SV2", "sev_injury": "SV3",
    "closed_status": "closed",
    "output_file": "triaged_claims.csv",
    "flag_col": "needs_human",
    "p1": "P1", "p2": "P2", "p3": "P3", "p4": "P4",
    "lawyer_minute": 25,
}
AGE_DAYS = [21, 30, 45]
# (column, minor, moderate, injury): two of these run backwards on purpose.
SEVERITY_CODES = [
    ("adj_cd", "SV1", "SV2", "SV3"),
    ("sev_cd", "LO", "MD", "BI"),
    ("fnol_cd", "C", "B", "A"),
    ("init_sev", "3", "2", "1"),
]
CLOSED_STATUS = ["closed", "settled", "finaled"]
OUTPUTS = [
    ("triaged_claims.csv", "needs_human"),
    ("priority_queue.csv", "human_review"),
    ("adjuster_queue.csv", "escalate"),
]
PRIORITY_LABELS = [("P1", "P2", "P3", "P4"), ("URGENT", "HIGH", "NORMAL", "LOW")]


def pick_variant(rng: random.Random) -> dict[str, Any]:
    """A random variant. Uses its own rng, so the data stays the same per seed."""
    col, minor, moderate, injury = rng.choice(SEVERITY_CODES)
    output_file, flag_col = rng.choice(OUTPUTS)
    p1, p2, p3, p4 = rng.choice(PRIORITY_LABELS)
    return {
        "age_days": rng.choice(AGE_DAYS),
        "sev_col": col, "sev_minor": minor, "sev_moderate": moderate, "sev_injury": injury,
        "closed_status": rng.choice(CLOSED_STATUS),
        "output_file": output_file, "flag_col": flag_col,
        "p1": p1, "p2": p2, "p3": p3, "p4": p4,
        "lawyer_minute": rng.randint(18, 32),
    }


def columns(v: dict[str, Any]) -> list[str]:
    return ["claim_id", "policy_no", "date_filed", "claim_type", "est_amount",
            v["sev_col"], "status", "region", "notes"]
MONTHS = ["Jan", "Feb", "Mar", "Apr", "May", "Jun",
          "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"]

# --------------------------------------------------------------------------- phrases

INCIDENTS = {
    ("en", "auto"): [
        "rear-ended at a stoplight on Main St",
        "hit a deer on Hwy 9",
        "parking lot fender bender at the grocery store",
        "windshield cracked by road debris",
        "vehicle stolen from driveway overnight",
        "sideswiped while merging onto the interstate",
        "car towed after collision at an intersection",
        "backed into a pole, bumper damage",
        "hail dents on hood and roof of car",
    ],
    ("en", "home"): [
        "water damage from burst pipe in kitchen",
        "hail damage to roof",
        "tree fell on garage during storm",
        "basement flooded after heavy rain",
        "kitchen fire, smoke damage throughout first floor",
        "break-in, electronics stolen",
        "wind tore off siding on north wall",
        "ceiling leak from upstairs bathroom",
    ],
    ("es", "auto"): [
        "choque por detrás en un semáforo",
        "le robaron el carro de la entrada",
        "golpe en el estacionamiento del supermercado",
        "parabrisas roto por una piedra en la carretera",
        "choque al cambiar de carril",
        "el carro fue remolcado después del choque",
    ],
    ("es", "home"): [
        "daño por agua, se rompió una tubería en la cocina",
        "granizo dañó el techo",
        "inundación en el sótano después de la lluvia",
        "incendio en la cocina, daño por humo",
        "robo en la casa, se llevaron la televisión",
        "el viento arrancó parte del techo",
    ],
}

INJURIES = {
    ("en", "auto"): [
        "driver complained of neck pain",
        "passenger taken to ER",
        "claimant has whiplash",
        "insured was hospitalized overnight",
        "ambulance on scene, driver injured",
        "broken arm reported by passenger",
        "possible concussion, driver hit head on window",
    ],
    ("en", "home"): [
        "insured slipped on wet floor and hurt back",
        "homeowner injured during cleanup",
        "insured hurt back moving debris",
        "taken to ER after the incident",
    ],
    ("es", "auto"): [
        "el conductor está lesionado",
        "la pasajera fue al hospital",
        "dolor de cuello después del choque",
        "la pasajera salió herida",
        "llegó la ambulancia por el conductor",
        "el conductor tiene el brazo roto",
    ],
    ("es", "home"): [
        "se lastimó la espalda al resbalar",
        "fue al hospital después del incidente",
        "la dueña salió herida",
    ],
}

# Look like injuries to a naive keyword search, but aren't.
NOT_INJURED = {
    "en": ["no injuries reported", "nobody hurt", "no one was injured"],
    "es": ["no hubo lesionados", "nadie salió herido"],
}

ATTORNEY = {
    "en": [
        "claimant has retained an attorney",
        "lawyer for the other driver called twice",
        "received letter from claimant's attorney",
        "insured says their lawyer will be in touch",
    ],
    "es": [
        "su abogado llamó a la oficina",
        "el reclamante contrató un abogado",
    ],
}

EXTRAS = {
    "en": [
        "photos attached", "waiting on repair estimate", "adjuster to inspect Tuesday",
        "customer called for an update", "tow receipt submitted", "police report on file",
    ],
    "es": [
        "fotos adjuntas", "esperando estimado de reparación",
        "el cliente llamó para pedir actualización", "reporte de policía adjunto",
    ],
}

RESUBMITTED = {"en": "resubmitted with photos", "es": "reenviado con fotos"}
UPDATE = {"en": "update: ", "es": "actualización: "}

# --------------------------------------------------------------------------- model


@dataclass(frozen=True)
class Claim:
    num: int
    policy_no: str
    claim_type: str        # auto | home
    region: str            # north | central | south
    lang: str              # en | es
    status: str            # open | pending | closed
    days_open: int | None  # None = blank date in the export
    adj_cd: str            # SV1 | SV2 | SV3 | "" (blank)
    has_injury: bool
    is_attorney: bool
    amount: float
    notes: str

    @property
    def canonical_id(self) -> str:
        return f"CLM-{self.num}"

    @property
    def filed(self) -> date | None:
        return None if self.days_open is None else SCENARIO_DATE - timedelta(days=self.days_open)


def _notes(rng: random.Random, lang: str, ctype: str, injury: bool, attorney: bool) -> str:
    parts = [rng.choice(INCIDENTS[lang, ctype])]
    if injury:
        parts.append(rng.choice(INJURIES[lang, ctype]))
    elif rng.random() < 0.15:
        parts.append(rng.choice(NOT_INJURED[lang]))
    if attorney:
        parts.append(rng.choice(ATTORNEY[lang]))
    if rng.random() < 0.5:
        parts.append(rng.choice(EXTRAS[lang]))
    return ". ".join(parts)


def _amount(rng: random.Random, adj: str, injury: bool) -> float:
    lo, hi = {"SV1": (300, 3_000), "SV2": (3_000, 15_000), "SV3": (8_000, 60_000)}.get(
        adj, (8_000, 40_000) if injury else (500, 8_000)
    )
    return round(rng.uniform(lo, hi), 2)


def _make_claim(rng: random.Random, num: int, age: int) -> Claim:
    ctype = "auto" if rng.random() < 0.55 else "home"
    region = rng.choices(["north", "central", "south"], [0.30, 0.30, 0.40])[0]
    lang = "es" if rng.random() < {"north": 0.03, "central": 0.10, "south": 0.40}[region] else "en"
    status = rng.choices(["open", "pending", "closed"], [0.65, 0.20, 0.15])[0]
    # Never `age` or `age`+1 days, so "open more than N days" has no off-by-one ambiguity.
    days = rng.randint(1, age - 1) if rng.random() < 0.70 else rng.randint(age + 2, age + 45)
    if rng.random() < 0.01:
        days = None

    injury = rng.random() < 0.22
    if injury:
        adj = "SV3" if rng.random() < 0.60 else rng.choice(["SV1", "SV2"])
    else:
        adj = "SV1" if rng.random() < 0.55 else "SV2"
    # SV3 already says "injury"; the note may or may not repeat it.
    injury_in_notes = injury and (adj != "SV3" or rng.random() < 0.5)
    if rng.random() < 0.03:
        if adj == "SV3":
            injury_in_notes = True  # with the code blank, the note is the only signal
        adj = ""

    attorney = rng.random() < 0.03
    return Claim(
        num=num,
        policy_no=f"LR-{rng.randint(1_000_000, 9_999_999)}",
        claim_type=ctype,
        region=region,
        lang=lang,
        status=status,
        days_open=days,
        adj_cd=adj,
        has_injury=injury,
        is_attorney=attorney,
        amount=_amount(rng, adj, injury),
        notes=_notes(rng, lang, ctype, injury_in_notes, attorney),
    )


def _older_version(rng: random.Random, c: Claim, upgraded: bool,
                   age: int) -> tuple[Claim, Claim]:
    """Return (older, newer) versions of a resubmitted claim. newer is canonical."""
    assert c.days_open is not None
    # Keep both versions on the same side of the age line.
    max_gap = 6 if c.days_open >= age + 2 else min(6, age - 1 - c.days_open)
    gap = rng.randint(1, max_gap)
    if upgraded:
        # First filing looked minor; the resubmission reports an injury.
        old_adj = rng.choice(["SV1", "SV2"])
        old_notes = _notes(rng, c.lang, c.claim_type, injury=False, attorney=c.is_attorney)
        older = replace(c, days_open=c.days_open + gap, adj_cd=old_adj, has_injury=False,
                        amount=_amount(rng, old_adj, False), notes=old_notes)
        newer = replace(c, adj_cd="SV3", has_injury=True,
                        status="open" if c.status == "closed" else c.status,
                        notes=old_notes + ". " + UPDATE[c.lang]
                        + rng.choice(INJURIES[c.lang, c.claim_type]))
    else:
        older = replace(c, days_open=c.days_open + gap)
        newer = replace(c, notes=c.notes + ". " + RESUBMITTED[c.lang])
    return older, newer


# --------------------------------------------------------------------------- rendering


def _fmt_id(rng: random.Random, c: Claim, style: str | None = None) -> str:
    style = style or rng.choices(["clean", "lower", "space"], [0.94, 0.03, 0.03])[0]
    return {"clean": c.canonical_id, "lower": c.canonical_id.lower(),
            "space": c.canonical_id + " "}[style]


def _fmt_date(rng: random.Random, d: date | None) -> str:
    if d is None:
        return ""
    r = rng.random()
    if r < 0.60:
        return d.isoformat()
    if r < 0.85:
        return f"{d.month:02d}/{d.day:02d}/{d.year}"
    return f"{d.day} {MONTHS[d.month - 1]} {d.year}"


def _fmt_type(rng: random.Random, t: str) -> str:
    r = rng.random()
    if t == "auto":
        return "AUTO" if r < 0.10 else "vehicle" if r < 0.15 else "auto"
    return "Home " if r < 0.10 else "HOME" if r < 0.13 else "home"


def _fmt_amount(rng: random.Random, amount: float) -> str:
    r = rng.random()
    if r < 0.04:
        return ""
    if r < 0.05:
        return f"-{int(amount) % 900 + 100}"  # data-entry error
    if r < 0.35:
        return f"${amount:,.2f}"
    if r < 0.85:
        return str(int(round(amount)))
    return f"{amount:.2f}"


def _fmt_case(rng: random.Random, s: str, p_upper: float, p_title: float) -> str:
    r = rng.random()
    return s.upper() if r < p_upper else s.title() if r < p_upper + p_title else s


def _render(rng: random.Random, c: Claim, v: dict[str, Any],
            id_style: str | None = None) -> dict[str, str]:
    policy = c.policy_no.lower() if rng.random() < 0.01 else c.policy_no
    code = {"SV1": v["sev_minor"], "SV2": v["sev_moderate"], "SV3": v["sev_injury"]}.get(
        c.adj_cd, "")
    status = v["closed_status"] if c.status == "closed" else c.status
    return {
        "claim_id": _fmt_id(rng, c, id_style),
        "policy_no": policy,
        "date_filed": _fmt_date(rng, c.filed),
        "claim_type": _fmt_type(rng, c.claim_type),
        "est_amount": _fmt_amount(rng, c.amount),
        v["sev_col"]: code.lower() if rng.random() < 0.10 else code,
        "status": _fmt_case(rng, status, 0.15, 0.15),
        "region": c.region,
        "notes": c.notes,
    }


# --------------------------------------------------------------------------- dataset


def make_dataset(name: str, seed: int, n_claims: int, id_lo: int,
                 variant: dict[str, Any] = DEFAULT_VARIANT):
    """Return (export_rows, ground_truth_rows) for one export."""
    age = variant["age_days"]
    rng = random.Random(seed)
    nums = rng.sample(range(id_lo, id_lo + 90_000), n_claims)
    claims = [_make_claim(rng, n, age) for n in nums]

    # ~4% of rows are resubmissions of another claim.
    eligible = [i for i, c in enumerate(claims)
                if c.days_open is not None
                and (c.days_open <= age - 7 or c.days_open >= age + 2)]
    n_dups = round(n_claims * 0.04)
    dup_idx = set(rng.sample(eligible, n_dups))

    # entries: (claim, is_canonical, id_style)
    entries: list[tuple[Claim, bool, str | None]] = []
    upgraded: set[int] = set()
    for i, c in enumerate(claims):
        if i not in dup_idx:
            entries.append((c, True, None))
            continue
        is_up = rng.random() < 0.5
        older, newer = _older_version(rng, c, is_up, age)
        claims[i] = newer
        if is_up:
            upgraded.add(newer.num)
        # Make the two versions' IDs differ in formatting, so a naive
        # drop_duplicates on the raw string misses them.
        odd = rng.choice(["lower", "space"])
        styles = ("clean", odd) if rng.random() < 0.5 else (odd, "clean")
        entries.append((older, False, styles[0]))
        entries.append((newer, True, styles[1]))

    rng.shuffle(entries)
    rows: list[dict[str, str]] = []
    canonical_row: dict[int, int] = {}
    for c, is_canonical, style in entries:
        if is_canonical:
            canonical_row[c.num] = len(rows)
        rows.append(_render(rng, c, variant, style))

    dup_nums = {claims[i].num for i in dup_idx}
    truth = []
    for c in sorted(claims, key=lambda c: c.num):
        truth.append({
            "dataset": name,
            "claim_id": c.canonical_id,
            "is_open": c.status != "closed",
            "has_injury": c.has_injury,
            "injury_in_spanish_only": c.has_injury and c.adj_cd != "SV3" and c.lang == "es",
            "is_attorney": c.is_attorney,
            "severity": {"SV1": "minor", "SV2": "moderate", "SV3": "injury"}.get(c.adj_cd, ""),
            "filed_date_normalized": c.filed.isoformat() if c.filed else "",
            "days_open": "" if c.days_open is None else c.days_open,
            "is_duplicate": c.num in dup_nums,
            "dup_upgraded": c.num in upgraded,
            "canonical_row": canonical_row[c.num],
        })
    return rows, truth


def _write_csv(path: Path, columns: list[str], rows: list[dict]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=columns, lineterminator="\n")
        w.writeheader()
        for r in rows:
            w.writerow({k: (str(v).lower() if isinstance(v, bool) else v) for k, v in r.items()})


def generate(out_root: Path = HERE, variant: dict[str, Any] | None = None,
             seed: int | None = None) -> list[Path]:
    """Write the data. seed=None uses the original seeds; a remix passes its own."""
    variant = variant or DEFAULT_VARIANT
    main, hold = dict(MAIN), dict(HOLDOUT)
    if seed is not None:
        main["seed"], hold["seed"] = seed * 10 + 1, seed * 10 + 2
    main_rows, main_truth = make_dataset(**main, variant=variant)
    hold_rows, hold_truth = make_dataset(**hold, variant=variant)
    paths = [
        out_root / "workspace" / "data" / "claims.csv",
        out_root / "acceptance" / "claims_holdout.csv",
        out_root / "acceptance" / "ground_truth.csv",
        out_root / "acceptance" / "variant.json",
    ]
    _write_csv(paths[0], columns(variant), main_rows)
    _write_csv(paths[1], columns(variant), hold_rows)
    _write_csv(paths[2], GT_COLUMNS, main_truth + hold_truth)
    paths[3].write_text(json.dumps(variant, indent=2) + "\n", encoding="utf-8")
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
