# claims-triage

Internal tooling for the Claims Ops team at Lumen Ridge.

The nightly job runs `make triage INPUT=<path to export>` and picks up
whatever's in `out/`.

## Running it

```
make triage INPUT=data/claims.csv
```

## Notes

- `data/claims.csv` is the nightly export from the claims system. This copy
  was pulled on 2026-12-01.
- `triage.py` was written by a contractor last year. It sorts by filing date.
  Needs work.
- Ask Dana (Claims Ops) if you have questions about the data.

_Last updated: Aug 2025_
