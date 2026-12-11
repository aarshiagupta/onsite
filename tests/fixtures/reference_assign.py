"""Reference solution for the claim-assignment scenario (used only by onsite's own tests).

Handles every hidden requirement and curveball: licensed states only (with the
license lists and loss states normalized), the caseload cap, Spanish claims to
Spanish speakers, bodily injury claims to senior adjusters, nobody who's out
today, at most the daily limit of new claims each, and UNASSIGNED when nobody
qualifies. Hardest claims are placed first, each with whoever has most room.

Tests grade it on remixes too: REFERENCE_VARIANT (the remix's variant.json, as
JSON) tells it the names, codes and limits a real engineer would have asked
the customer for.
"""

import csv
import json
import os
import re
import sys
from datetime import date, datetime

TODAY = date(2026, 12, 3)
V = {
    "cap": 30, "daily_max": 8, "lic_col": "lic", "lvl_col": "lvl", "lvl_senior": "3",
    "unassigned": "UNASSIGNED", "output_file": "assignments.csv",
    **json.loads(os.environ.get("REFERENCE_VARIANT") or "{}"),
}
OUTPUT = "out/" + V["output_file"]
CAP, DAILY = V["cap"], V["daily_max"]
STATE_NAMES = {"TEXAS": "TX", "NEW MEXICO": "NM", "OKLAHOMA": "OK", "ARIZONA": "AZ",
               "COLORADO": "CO", "LOUISIANA": "LA"}
SPANISH = re.compile(r"\b(el|la|los|las|se|me|del|por|después|está|carro|llamó|hay)\b")


def parse_date(raw):
    raw = (raw or "").strip()
    for fmt in ("%Y-%m-%d", "%m/%d/%Y"):
        try:
            return datetime.strptime(raw, fmt).date()
        except ValueError:
            pass
    return None


def norm_state(raw):
    s = (raw or "").strip().upper()
    return STATE_NAMES.get(s, s)


def load_adjusters():
    out_today = set()
    with open("data/pto.csv", newline="", encoding="utf-8") as f:
        for r in csv.DictReader(f):
            start, end = parse_date(r["start"]), parse_date(r["end"])
            if start and end and start <= TODAY <= end:
                out_today.add(r["adj_id"].strip().upper())
    adjusters = {}
    with open("data/adjusters.csv", newline="", encoding="utf-8") as f:
        for r in csv.DictReader(f):
            aid = r["adj_id"].strip().upper()
            if aid in out_today:
                continue
            room = CAP - int(r["open_ct"])
            if room <= 0:
                continue
            adjusters[aid] = {
                "states": {norm_state(s) for s in re.split(r"[|,;]", r[V["lic_col"]])},
                "es": "ES" in r["langs"].upper() or "SPANISH" in r["langs"].upper(),
                "senior": r[V["lvl_col"]].strip().upper() == V["lvl_senior"].upper(),
                "room": min(room, DAILY),
            }
    return adjusters


def main():
    path = sys.argv[1] if len(sys.argv) > 1 else "data/new_claims.csv"
    with open(path, newline="", encoding="utf-8") as f:
        claims = list(csv.DictReader(f))
    adjusters = load_adjusters()

    def needs(c):
        return (c["cov"].strip().upper() == "BI", bool(SPANISH.search(c["notes"].lower())))

    # Hardest first: injury and Spanish, then injury, then Spanish, then the rest.
    order = sorted(range(len(claims)), key=lambda i: (-sum(needs(claims[i])), i))
    result = {}
    for i in order:
        c = claims[i]
        injury, spanish = needs(c)
        state = norm_state(c["loss_state"])
        fits = [a for a, info in adjusters.items()
                if state in info["states"] and info["room"] > 0
                and (not spanish or info["es"]) and (not injury or info["senior"])]
        if not fits:
            result[i] = (V["unassigned"], "Nobody available can take this claim; a supervisor should.")
            continue
        best = max(fits, key=lambda a: (adjusters[a]["room"], a))
        adjusters[best]["room"] -= 1
        why = f"Licensed in {state}" + (", senior" if injury else "") + \
            (", speaks Spanish" if spanish else "") + ", and has room."
        result[i] = (best, why)

    os.makedirs(os.path.dirname(OUTPUT), exist_ok=True)
    with open(OUTPUT, "w", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        w.writerow(["claim_id", "adjuster_id", "reason"])
        for i, c in enumerate(claims):
            w.writerow([c["claim_id"].strip(), *result[i]])
    print(f"assigned {len(claims)} claims -> {OUTPUT}")


if __name__ == "__main__":
    main()
