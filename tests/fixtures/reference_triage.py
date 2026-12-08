"""Reference solution for the claims-triage scenario (used only by onsite's own tests).

Handles every hidden requirement and curveball: closed claims dropped,
duplicates resolved to the latest filing, IDs normalized, SV3 and injuries in
English or Spanish notes -> P1, claims open > 30 days -> at least P2, no
'reject' priority, and attorney mentions routed to a human.
"""

import csv
import os
import re
import sys
from datetime import date, datetime

TODAY = date(2026, 12, 1)
OUTPUT = "out/triaged_claims.csv"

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
    adj = (row["adj_cd"] or "").strip().upper()
    notes = row["notes"] or ""
    filed = parse_date(row["date_filed"])
    days_open = (TODAY - filed).days if filed else None
    amount = parse_amount(row["est_amount"])
    attorney = bool(ATTORNEY.search(notes.lower()))

    if adj == "SV3":
        priority, reason = "P1", "Bodily injury was reported at first notice."
    elif has_injury(notes):
        priority, reason = "P1", "The notes mention an injury."
    elif days_open is not None and days_open > 30:
        priority, reason = "P2", f"Open {days_open} days, past the 30-day limit."
    elif adj == "SV2":
        priority, reason = "P2", "Moderate severity claim."
    elif amount is not None and amount >= 1000:
        priority, reason = "P3", "Minor severity, moderate estimated cost."
    else:
        priority, reason = "P4", "Minor severity, low estimated cost."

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
        if row["status"].strip().lower() == "closed":
            continue
        priority, reason, needs_human, days = triage(row)
        out.append((priority, -days, cid, reason, needs_human))
    out.sort()

    os.makedirs(os.path.dirname(OUTPUT), exist_ok=True)
    with open(OUTPUT, "w", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        w.writerow(["claim_id", "priority", "reason", "needs_human"])
        for priority, _, cid, reason, needs_human in out:
            w.writerow([cid, priority, reason, str(needs_human).lower()])
    print(f"triaged {len(out)} claims -> {OUTPUT}")


if __name__ == "__main__":
    main()
