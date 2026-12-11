"""Reference solution for the medical-bills scenario (used only by onsite's own tests).

Handles every hidden requirement and curveball: resent bills marked DUPLICATE
(first one received is kept), no payment on closed or unknown claims, totals
counted as amount x svc_ct with a $5,000 sign-off limit, treatment before the
accident sent to review, broken rows sent to review, and no patient names in
the output.

Tests grade it on remixes too: REFERENCE_VARIANT (the remix's variant.json, as
JSON) tells it the labels, column and limit a real engineer would have asked
the customer for.
"""

import csv
import json
import os
import sys
from datetime import date, datetime

V = {
    "limit": 5000, "units_col": "svc_ct", "output_file": "bill_decisions.csv",
    "pay": "PAY", "review": "REVIEW", "duplicate": "DUPLICATE",
    **json.loads(os.environ.get("REFERENCE_VARIANT") or "{}"),
}
OUTPUT = "out/" + V["output_file"]
CLAIMS = "data/claims.csv"
LIMIT = float(V["limit"])
PAY, REVIEW, DUPLICATE = V["pay"], V["review"], V["duplicate"]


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
        return float(raw)
    except ValueError:
        return None


def norm_claim(raw):
    return (raw or "").strip().upper()


def main():
    path = sys.argv[1] if len(sys.argv) > 1 else "data/bills.csv"
    with open(CLAIMS, newline="", encoding="utf-8") as f:
        claims = {norm_claim(r["claim_id"]): r for r in csv.DictReader(f)}
    with open(path, newline="", encoding="utf-8") as f:
        bills = list(csv.DictReader(f))

    seen = {}
    order = sorted(range(len(bills)), key=lambda i: (bills[i]["received_date"], i))
    decisions = {}
    for i in order:
        b = bills[i]
        unit, units = parse_amount(b["amount"]), int(b[V["units_col"]] or 1)
        service = parse_date(b["service_date"])
        cid = norm_claim(b["claim_id"])
        key = (cid, b["provider"].strip().lower(), service, b["cpt"].strip(), unit, units)
        if unit is not None and service is not None and key in seen:
            decisions[i] = (DUPLICATE, f"Same bill as {seen[key]}, sent again.")
            continue
        seen[key] = b["bill_id"]
        claim = claims.get(cid)
        if unit is None or service is None:
            decisions[i] = (REVIEW, "The amount or date of service is missing.")
        elif claim is None:
            decisions[i] = (REVIEW, "The claim number isn't in our claims list.")
        elif claim["status"].strip().lower() != "open":
            decisions[i] = (REVIEW, "The claim is closed.")
        elif service < date.fromisoformat(claim["loss_date"]):
            decisions[i] = (REVIEW, "Treatment is dated before the accident.")
        elif unit * units > LIMIT:
            decisions[i] = (REVIEW, f"Total ${unit * units:,.2f} is over the ${LIMIT:,.0f} limit.")
        else:
            decisions[i] = (PAY, f"Open claim, total ${unit * units:,.2f}.")

    os.makedirs(os.path.dirname(OUTPUT), exist_ok=True)
    with open(OUTPUT, "w", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        w.writerow(["bill_id", "decision", "reason"])
        for i, b in enumerate(bills):
            w.writerow([b["bill_id"].strip(), *decisions[i]])
    print(f"reviewed {len(bills)} bills -> {OUTPUT}")


if __name__ == "__main__":
    main()
