"""Reference solution for the claims-triage scenario (used only by onsite's own tests).

Handles every hidden requirement and curveball: closed claims dropped,
duplicates resolved to the latest filing, IDs normalized, SV3 and injuries in
English or Spanish notes -> P1, claims open > 30 days -> at least P2, no
'reject' priority, and attorney mentions routed to a human.

Tests grade it on remixes too: REFERENCE_VARIANT (the remix's variant.json, as
JSON) tells it the names, codes and thresholds a real engineer would have asked
the customer for.
"""

import csv
import json
import os
import re
import sys
from datetime import date, datetime

TODAY = date(2026, 12, 1)
V = {
    "age_days": 30, "sev_col": "adj_cd", "sev_moderate": "SV2", "sev_injury": "SV3",
    "closed_status": "closed", "output_file": "triaged_claims.csv", "flag_col": "needs_human",
    "p1": "P1", "p2": "P2", "p3": "P3", "p4": "P4",
    **json.loads(os.environ.get("REFERENCE_VARIANT") or "{}"),
}
OUTPUT = "out/" + V["output_file"]
AGE = V["age_days"]

NEGATIONS = [
    "no injuries reported", "nobody hurt", "no one was injured",
    "no hubo lesionados", "nadie salió herido",
]
INJURY = re.compile(
    r"neck pain|\ber\b|whiplash|hospitali[sz]ed|injur|broken arm|concussion|hurt back"
    r"|lesionad|hospital|dolor de cuello|herid|ambulancia|ambulance|brazo roto|lastim",
)
ATTORNEY = re.compile(r"attorney|lawyer|abogad")


def parse_date(raw):
    raw = (raw or "").strip()
    for fmt in ("%Y-%m-%d", "%m/%d/%Y", "%d %b %Y"):
        try:
            return datetime.strptime(raw, fmt).date()
        except ValueError:
            pass
    return None


def parse_amount(raw):
    raw = (raw or "").replace("$", "").replace(",", "").strip()
    try:
        value = float(raw)
    except ValueError:
        return None
    return value if value >= 0 else None


def has_injury(notes):
    text = notes.lower()
    for phrase in NEGATIONS:
        text = text.replace(phrase, "")
    return bool(INJURY.search(text))


def triage(row):
    adj = (row[V["sev_col"]] or "").strip().upper()
    notes = row["notes"] or ""
    filed = parse_date(row["date_filed"])
    days_open = (TODAY - filed).days if filed else None
    amount = parse_amount(row["est_amount"])
    attorney = bool(ATTORNEY.search(notes.lower()))

    if adj == V["sev_injury"].upper():
        priority, reason = 1, "Bodily injury was reported at first notice."
    elif has_injury(notes):
        priority, reason = 1, "The notes mention an injury."
    elif days_open is not None and days_open > AGE:
        priority, reason = 2, f"Open {days_open} days, past the {AGE}-day limit."
    elif adj == V["sev_moderate"].upper():
        priority, reason = 2, "Moderate severity claim."
    elif amount is not None and amount >= 1000:
        priority, reason = 3, "Minor severity, moderate estimated cost."
    else:
        priority, reason = 4, "Minor severity, low estimated cost."

    needs_human = attorney or not adj or filed is None
    if attorney:
        reason += " An attorney is involved, so a person must review it."
    return priority, reason, needs_human, days_open or 0


def main():
    path = sys.argv[1] if len(sys.argv) > 1 else "data/claims.csv"
    with open(path, newline="", encoding="utf-8") as f:
        rows = list(csv.DictReader(f))

    latest = {}
    for i, row in enumerate(rows):
        cid = row["claim_id"].strip().upper()
        key = (parse_date(row["date_filed"]) or date.min, i)
        if cid not in latest or key > latest[cid][0]:
            latest[cid] = (key, row)

    out = []
    for cid, (_, row) in latest.items():
        if row["status"].strip().lower() == V["closed_status"]:
            continue
        priority, reason, needs_human, days = triage(row)
        out.append((priority, -days, cid, reason, needs_human))
    out.sort()

    os.makedirs(os.path.dirname(OUTPUT), exist_ok=True)
    with open(OUTPUT, "w", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        w.writerow(["claim_id", "priority", "reason", V["flag_col"]])
        for priority, _, cid, reason, needs_human in out:
            w.writerow([cid, V[f"p{priority}"], reason, str(needs_human).lower()])
    print(f"triaged {len(out)} claims -> {OUTPUT}")


if __name__ == "__main__":
    main()
