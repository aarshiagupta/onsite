"""Claim assignment script.

Written by D.P. (contractor), Oct 2025.
Hands new claims to adjusters round-robin so everyone gets the same number.

TODO: supervisors say some of these go to the wrong people
"""

import csv
import os
import sys


def main():
    path = sys.argv[1] if len(sys.argv) > 1 else "data/new_claims.csv"
    with open(path, newline="") as f:
        claims = list(csv.DictReader(f))
    with open("data/adjusters.csv", newline="") as f:
        adjusters = [r["adj_id"] for r in csv.DictReader(f)]

    os.makedirs("out", exist_ok=True)
    with open("out/round_robin.csv", "w", newline="") as f:
        w = csv.writer(f)
        w.writerow(["claim_id", "adjuster"])
        for i, c in enumerate(claims):
            w.writerow([c["claim_id"], adjusters[i % len(adjusters)]])

    print(f"assigned {len(claims)} claims -> out/round_robin.csv")


if __name__ == "__main__":
    main()
