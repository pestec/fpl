# Contract: `gold.predictions` (the prediction log) and grading

Owner: tech-lead · backend-engineer (W5a logging, W5b grading) · quant-researcher (metric sign-off).
Status: **v0.1 (2026-12-11)**, draft. Builds on `gold-phase2.md` v0.2.2 §0–§2. Every rule there
(units, provenance, storage, determinism, no literals) applies unchanged.

## 0. Purpose
`gold.predictions` is the **track record**. The learning loop grades only this table (CLAUDE.md).
A prediction counts only if it was fixed **before the target GW's deadline**. Nothing in it is ever
edited or deleted.

## 1. What is logged and when
- Unit: one complete **projection run with sims** (`run_kind = 'projection'`, `n_sims > 0`).
- `log_predictions(projection_run_id) -> Path` (module `src/fpl_intel/learn/predlog.py`) writes the
  partition `data/gold/predictions/run_id={projection_run_id}/part.parquet`. It is derived only from
  that run's own `gold.projections` and `gold.sim_player` partitions, so it can be rebuilt byte for byte.
- **Immutable runs stay immutable.** This adds a new table partition for an already complete run; it
  never rewrites `projections`, `sim_player` or `runs`. If the partition exists, it does nothing and
  returns the path (idempotent). It never overwrites.
- **Deadline rule:** `logged_at` = `gold.runs.created_at` of the projection run (the moment its
  inputs were fixed). The run is **eligible** only if `created_at < deadline_time(target_gw)` (silver
  `gameweeks.deadline_time`) and `status = 'complete'`. An ineligible run raises `NotEligible` and
  writes nothing. A backfill of GW15's runs (created 2026-12-10, deadline 2026-12-12 13:30 UTC) is
  therefore allowed at any time.
- `gold.runs.logged_at` stays null (complete run rows are not rewritten). `gold.predictions.logged_at`
  is the authority. (Supersedes the "phase 4" note on `runs.logged_at` in gold-phase2 §2.)
- `make sim` logs automatically after the projection run completes, if eligible. If it is not eligible, it
  logs a warning and continues. `make log-predictions [RUN=<id>]` (default: the latest eligible run
  for the next GW) is the manual path.

## 2. `gold.predictions` PK `(run_id, player_id, gw)`
One row per player per GW in the run's horizon with at least one projection row (a double GW sums both
fixtures; a blank GW has no row).
| column | dtype | note |
|---|---|---|
| run_id | Utf8 | the projection run |
| player_id, gw, club_id | Int32 | club at the run (first fixture's club) |
| position | Utf8 | GKP/DEF/MID/FWD |
| target_gw | Int32 | from runs |
| lead | Int32 | `gw − target_gw` (0 = next GW) |
| n_fixtures | Int32 | 1 or 2 |
| xpts | Float64 | Σ projections.xpts |
| pts_appearance … pts_cards | Float64 | Σ of each `pts_*` component (the nine phase-2 §5 columns) |
| xmins | Float64 | Σ xmins |
| p_available | Float64 | first fixture's value |
| p60_any | Float64 | P(≥ 60 min in at least one fixture); single fixture: `p_available × p60` |
| sim_mean, sim_p10, sim_p50, sim_p90, haul_pct, blank_pct, p_appear | Float64 nullable | the single-GW `sim_player` row (`gw_from = gw_to = gw`); null if not simulated |
| logged_at | Datetime UTC | §1 |
| deadline_time | Datetime UTC | of `target_gw` |
| model_version, inputs_hash | Utf8 | from the run (provenance rule) |
| params_version | Utf8 | from runs |
Invariants (tested): `xpts` = Σ components (1e-9); `logged_at < deadline_time`; PK unique; sorted by PK.

## 3. Which logged run is official for a GW
**Official** for target GW g = the latest-created eligible logged run for g with `model_role = 'champion'`.
Others (for example GW15 params v1 at 18:51) stay in the table and can be graded with `--run-id`.

## 4. Grading (W5b, later: spec in `docs/tasks/phase-4.md`)
`learn/grade.py` joins official predictions (lead 0, plus an error-by-lead table) to silver
`player_gw` actuals after GW g is finished and `data_checked`, using the metric functions in
`learn/scoreboard.py` (no second implementation). It writes `data/grades/gw{g:02d}/{run_id}.json` and
rewrites `docs/scorecard.md` from every graded GW. Deterministic: the same inputs give the same files.

## 5. Changelog
- v0.1 (2026-12-11): first draft for W5a.
