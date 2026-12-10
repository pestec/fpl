---
description: Weekly run for any FPL team id. Ingest, build, simulate and write this GW's report (transfer paths, captain, XI, bench, chip call).
argument-hint: "[gw] [TEAM=<id>] [--skip-news]"
---

Run this week's recommendation. Arguments: `$ARGUMENTS`.

- Optional GW number (default: the next gameweek).
- Optional `TEAM=<id>`: any FPL team id. Default: `team_id` in `config/team.yaml` (resolved by
  `fpl_intel.paths.team_id()`; the env var `FPL_TEAM_ID` also works). Several teams can be given as
  `TEAM=<a>,<b>`; run and summarise each one separately.
- `--skip-news` skips the news sweep.

1. Unless `--skip-news` is given, run the `/fpl-news` steps first so availability is current.
2. Run in order, stopping at the first failure, passing the GW and team through
   (for example `make ingest TEAM=<id>`, `make report GW=<n> TEAM=<id>`; targets ignore what they
   do not use):
   `make ingest` → `make build` → `make sim` → `make report`.
   `make sim` writes the projection run with simulations that `make report` needs; if `make report`
   says "run `make sim` first", run it. If a target says "not implemented yet - phase N", stop, say
   which phase is missing, and do nothing else.
3. Open the report that `make report` wrote
   (`data/reports/{season}/gw{NN}/t{team_id}/latest.md`) and summarise it in chat:
   - squad flags (injuries, bans, price information)
   - top transfer paths: moves, hits, expected points over the horizon, P10/P90, beats-hold %
   - captain table: mean, haul %, blank %, and the pick for the `risk_appetite` in `config/team.yaml`
   - XI, bench order, and the chip call (Free Hit gain by GW, chip expiry after GW19)
   - top-100 ownership for the owned players
   - `run_id`s and model versions
4. Confirm the projections were logged to `gold.predictions` with this `run_id` before the deadline.

Every number must come from the report or the gold tables, never from memory. This is a
**recommendation only**: never log in to FPL or make transfers; the human makes any change.
