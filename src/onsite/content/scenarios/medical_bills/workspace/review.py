"""Medical bill review script.

Started by R.K. (contractor), Sep 2025.
Approves anything under $10k so the queue moves.

TODO: real rules
"""

import csv
import os
import sys


def main():
    path = sys.argv[1] if len(sys.argv) > 1 else "data/bills.csv"
    with open(path, newline="") as f:
        rows = list(csv.DictReader(f))

    os.makedirs("out", exist_ok=True)
    with open("out/approved.csv", "w", newline="") as f:
        w = csv.writer(f)
        w.writerow(["bill_id", "amount", "approved"])
        for r in rows:
            try:
                amount = float(r["amount"].replace("$", "").replace(",", ""))
            except ValueError:
                amount = 0.0
            w.writerow([r["bill_id"], amount, amount < 10000])

    print(f"reviewed {len(rows)} bills -> out/approved.csv")


if __name__ == "__main__":
    main()
