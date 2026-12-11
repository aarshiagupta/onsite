# claim-assignment

Assigns the day's new claims to adjusters for the Claims Ops team at Lumen Ridge.

Every morning the intake job runs `make assign INPUT=<path to new claims>` and
loads whatever's in `out/` into the claims system.

## Running it

```
make assign INPUT=data/new_claims.csv
```

## Notes

- `data/new_claims.csv` is this morning's batch of new claims. This copy was
  pulled on 2026-12-03.
- `data/adjusters.csv` is the adjuster roster from HR, with current caseloads.
- `data/pto.csv` is the team's time-off calendar export.
- `assign.py` was written by a contractor. It hands claims out round-robin.
  Supervisors keep fixing its assignments by hand.
- Ask Dana (Claims Ops) how assignments are supposed to work.

_Last updated: Oct 2025_
