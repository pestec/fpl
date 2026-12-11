# Phase 4: local platform (task plan, partial)

Source: `docs/phases.md` (phase 4), `docs/tasks/roadmap.md` track E. This phase runs in parallel with
phase 3 (owner exception, 2026-12-10). Gates close in order 3 → 4. Only the tasks dispatched so far are
specified here. W0–W4 and W6–W8 are planned when phase 3's `recommend()` (T12) has a shape.

Rules for every task: those of `docs/tasks/phase-3.md` (contracts, no literals, determinism, offline
tests, recommend-only, `make test` + `make lint` green, report the branch).

## W5a: prediction log (backend-engineer), dispatched 2026-12-11
Contract: `docs/contracts/predictions.md` v0.1.
Files: `src/fpl_intel/learn/predlog.py` (new), `src/fpl_intel/transform/gold/schemas.py` (the
`predictions` table spec), `src/fpl_intel/transform/gold/cli.py` or the `make sim` path (the log after a
projection run), `Makefile` (`log-predictions`), `tests/learn/test_predlog.py`.
**Acceptance:**
- On a synthetic projection run with sims, `log_predictions` writes the §2 frame: double GW summed, blank
  GW absent, `lead` right, the components sum to xpts, sim columns from the single-GW `sim_player` rows.
- Eligibility: a run created after the target deadline raises `NotEligible` and writes nothing; a
  run that is not complete or has no sims raises too.
- Idempotent: a second call leaves the partition byte-identical (mtime unchanged); it never overwrites.
- Rebuild: deleting the partition and logging again gives identical bytes.
- The DuckDB view `gold.predictions` appears after a refresh; `read_gold('predictions', run_id=…)` works.
- `make sim` on the recorded fixtures logs automatically. An ineligible run logs a warning and still
  exits 0.
- An official-run selector (contract §3) is tested with two eligible runs and one challenger run.
- Live backfill (the agent may run it; data/ is git-ignored): log both GW15 projection runs
  `20261210T185143Z-projection-gw15` and `20261210T192414Z-projection-gw15`, and report the row counts
  and which one is official.

## W5b: minimal grading (backend-engineer + quant sign-off), after GW15 is finished and W5a is merged
Contract §4. To be detailed when W5a merges (the GW15 actuals are expected about 2026-12-15).
