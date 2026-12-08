# bill-review

Medical bill intake for the Injury Claims team at Lumen Ridge.

Clinics send their bills to the intake inbox, and the inbox export lands in
`data/bills.csv`. The nightly payments job runs `make review INPUT=<path>`
and picks up whatever's in `out/`.

## Running it

```
make review INPUT=data/bills.csv
```

## Notes

- `data/bills.csv` is this week's intake export. This copy was pulled on
  2026-12-02.
- `data/claims.csv` is the list of injury claims, from the claims system.
- `review.py` was started by a contractor. It approves anything under $10k.
  Not finished.
- Ask Dana (Claims Ops) about how the team reviews bills.

_Last updated: Sep 2025_
