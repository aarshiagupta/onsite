"""Storm fast-track script.

Started by M.L. during the June hailstorm, 2025. Never finished.
Fast-tracks every hail claim and pays the estimate.

TODO: deductibles, limits, everything else
"""

import csv
import os
import sys


def main():
    path = sys.argv[1] if len(sys.argv) > 1 else "data/storm_claims.csv"
    with open(path, newline="") as f:
        claims = list(csv.DictReader(f))

    os.makedirs("out", exist_ok=True)
    with open("out/hail_claims.csv", "w", newline="") as f:
        w = csv.writer(f)
        w.writerow(["claim_id", "fast_track", "amount"])
        for c in claims:
            w.writerow([c["claim_id"], "hail" in c["peril"], c["est_amount"]])

    print(f"checked {len(claims)} claims -> out/hail_claims.csv")


if __name__ == "__main__":
    main()
