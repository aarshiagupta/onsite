# storm-fast-track

Catastrophe response tooling for the Property Claims team at Lumen Ridge.

After a big storm, claims pour in faster than adjusters can drive out to see
roofs. The CAT desk runs `make fast-track INPUT=<path to claims export>` each
night and loads whatever's in `out/` into the payments system.

## Running it

```
make fast-track INPUT=data/storm_claims.csv
```

## Notes

- `data/storm_claims.csv` is every claim filed since the hailstorm. This copy
  was pulled on 2026-12-04.
- `data/policies.csv` is the matching policy data from the policy system.
- `data/storm_zips.txt` came from the weather service report.
- `fast_track.py` was started during the last storm and never finished. It
  fast-tracks anything that mentions hail.
- Ask Dana (Claims Ops) how the CAT desk decides what gets fast-tracked.

_Last updated: Jun 2025_
