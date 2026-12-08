"""Claims triage script.

Written by J.T. (contractor), Aug 2025.
Sorts the claims export so the oldest claims come first.

TODO: make the priorities smarter
"""

import csv
import os
import sys


def main():
    path = sys.argv[1] if len(sys.argv) > 1 else "data/claims.csv"
    with open(path, newline="") as f:
        rows = list(csv.DictReader(f))

    # oldest first
    rows.sort(key=lambda r: r["date_filed"])

    os.makedirs("out", exist_ok=True)
    with open("out/claims_sorted.csv", "w", newline="") as f:
        w = csv.writer(f)
        w.writerow(["claim_id", "date_filed", "claim_type", "rank"])
        for i, r in enumerate(rows, start=1):
            w.writerow([r["claim_id"], r["date_filed"], r["claim_type"], i])

    print(f"sorted {len(rows)} claims -> out/claims_sorted.csv")


if __name__ == "__main__":
    main()
