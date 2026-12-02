---
description: Weekly run. Ingest, build, project, simulate and write this GW's report (transfer paths, captain, XI, bench, chip call).
argument-hint: "[gw] [--skip-news]"
---

Run this week's recommendation for team 312597. Arguments: `$ARGUMENTS` (optional GW number;
`--skip-news` to skip the news sweep).

1. Unless `--skip-news` is given, run the `/fpl-news` steps first so availability is current.
2. Run in order, stopping at the first failure:
   `make ingest` → `make build` → `make project` → `make sim` → `make report`.
   If a target says "not implemented yet - phase N", stop, say which phase is missing, and do nothing else.
3. Open the report that `make report` wrote and summarise it in chat:
   - squad flags (injuries, bans, price risks)
   - top transfer paths: moves, hits, expected points over the horizon, P10/P90
   - captain table: mean, haul %, blank %, and the pick for the `risk_appetite` in `config/team.yaml`
   - XI, bench order, and the chip call (Free Hit gain by GW, chip expiry after GW19)
   - `run_id` and model version
4. Confirm the projections were logged to `gold.predictions` with this `run_id` before the deadline.

Every number must come from the report or the gold tables, never from memory. This is a
**recommendation only**: never log in to FPL or make transfers.
