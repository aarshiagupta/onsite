"""Reference solution for the storm-fast-track scenario (used only by onsite's own tests).

Handles every hidden requirement and curveball: only ZIPs in the hail path
(first five digits), only damage dated during the storm, only policies in
force that day, the fast-track limit, flagged contractors to inspection, and
payouts as the estimate minus the deductible (a percentage of cov_a or a flat
amount), never below zero.

Tests grade it on remixes too: REFERENCE_VARIANT (the remix's variant.json, as
JSON) tells it the dates, labels and limits a real engineer would have asked
the customer for.
"""

import csv
import json
import os
import re
import sys
from datetime import date, datetime

V = {
    "storm_start": "2026-11-28", "storm_end": "2026-11-29", "limit": 15000,
    "ded_col": "wh_ded", "fast": "FAST_TRACK", "inspect": "INSPECT",
    "output_file": "fast_track.csv",
    "flagged_1": "Apex Roofing", "flagged_2": "Summit Storm Restoration",
    **json.loads(os.environ.get("REFERENCE_VARIANT") or "{}"),
}
OUTPUT = "out/" + V["output_file"]
START, END = date.fromisoformat(V["storm_start"]), date.fromisoformat(V["storm_end"])
LIMIT = float(V["limit"])
FLAGGED = [V["flagged_1"].lower(), V["flagged_2"].lower()]


def parse_date(raw):
    raw = (raw or "").strip()
    for fmt in ("%Y-%m-%d", "%m/%d/%Y", "%d %b %Y"):
        try:
            return datetime.strptime(raw, fmt).date()
        except ValueError:
            pass
    return None


def money(raw):
    try:
        return float((raw or "").replace("$", "").replace(",", "").strip())
    except ValueError:
        return None


def deductible(raw, cov_a):
    raw = (raw or "").strip()
    if raw.endswith("%"):
        return cov_a * float(raw[:-1].strip()) / 100
    return money(raw)


def main():
    path = sys.argv[1] if len(sys.argv) > 1 else "data/storm_claims.csv"
    with open("data/storm_zips.txt", encoding="utf-8") as f:
        zone = {line.strip() for line in f if line.strip() and not line.startswith("#")}
    with open("data/policies.csv", newline="", encoding="utf-8") as f:
        policies = {r["policy_no"].strip(): r for r in csv.DictReader(f)}
    with open(path, newline="", encoding="utf-8") as f:
        claims = list(csv.DictReader(f))

    rows = []
    for c in claims:
        zip5 = re.sub(r"\D", "", c["zip"])[:5]
        loss = parse_date(c["loss_date"])
        estimate = money(c["est_amount"])
        policy = policies.get(c["policy_no"].strip())
        contractor = c["contractor"].lower()
        why = None
        if zip5 not in zone:
            why = "Outside the hail path."
        elif loss is None or not START <= loss <= END:
            why = "Damage isn't dated during the storm."
        elif policy is None:
            why = "We can't find the policy."
        elif not (parse_date(policy["eff_date"]) or date.max) <= loss \
                <= (parse_date(policy["exp_date"]) or date.min):
            why = "The policy wasn't in force on the day of the damage."
        elif estimate is None or estimate > LIMIT:
            why = "Too big to pay without an adjuster."
        elif any(name in contractor for name in FLAGGED):
            why = "The contractor was flagged by the fraud team."
        if why:
            rows.append([c["claim_id"], V["inspect"], "0.00", why])
            continue
        ded = deductible(policy[V["ded_col"]], money(policy["cov_a"]))
        payout = max(0.0, estimate - ded)
        rows.append([c["claim_id"], V["fast"], f"{payout:.2f}",
                     f"Storm damage, covered; paying the estimate minus a ${ded:,.0f} deductible."])

    os.makedirs(os.path.dirname(OUTPUT), exist_ok=True)
    with open(OUTPUT, "w", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        w.writerow(["claim_id", "decision", "payout", "reason"])
        w.writerows(rows)
    print(f"checked {len(rows)} claims -> {OUTPUT}")


if __name__ == "__main__":
    main()
