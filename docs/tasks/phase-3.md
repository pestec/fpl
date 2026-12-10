# Phase 3 — Decisions, report and dashboard: task plan

Source: `docs/phases.md` (Phase 3), `docs/PLAN.md` ("Modelling layer" 4–7, "First prompts" 6–7),
contract `docs/contracts/gold-phase3.md`, ADRs 0001/0002, `docs/research/backlog.md`.
Phase 2 gate accepted by the owner on 2026-12-10 (`docs/progress.md`). Team id is an input everywhere
(T0 is done; 312597 is the default and test team).

```
O1 live ingest+build (ops) ──► R1 RB-002 step 1 ──► R2 RB-001                     (research track)
P0 params v2, bonus scale 1 (quant) ──► owner-approved merge                       (ADR 0002 track)

T1 entry_state + phase-3 gold schemas (backend) ─┬─► T4 chips (quant) ─┐
T2 lineup + captain IP (quant) ──► T3a transfer IP ──► T3b top-5 paths ─┼─► T5 plan sims ─► T6 wiring + make report (backend) ─► T8b report wired ─► gate
T7 analysis tables (backend, after T1) ────────────────────────────────┘                     T8a report renderer (frontend, after T1) ─► T9 app page
                                                         T3b ─► T10 beam baseline + replay (gate evidence)
```
**2026-12-10 direction change:** public platform for all FPL managers (`docs/PRODUCT.md`). Phase 3 is
now the decision engine. T11 (what-if) and T12 (`recommend()` + latency) are added. The Markdown report
and Streamlit stay as developer/QA tools, and the web MVP is phase 4.

Every task branches from `main`, is reviewed by qa-reviewer and merged before a dependent task
starts. Tasks with no shared files run in parallel. Size: 1–2 modules per task (phase-2 lesson:
quant tasks with more than about 3 modules hit the 40-turn limit).

**Rules for every phase-3 task**
1. Read `docs/contracts/gold-phase3.md` (and phase-2 §0). Build to it. A contract gap goes in your
   report as a proposed change; don't invent columns silently.
2. Rules come from `config/rules.yaml`, tunables from `config/params.yaml`, preferences from
   `config/team.yaml`. No literals. **Do not change existing params values.** Only P0 changes the bonus
   scale; new `optimise:` keys use the contract §9 values.
3. Team id is an argument everywhere (default from `fpl_intel.paths.team_id()`). Tests cover the
   default team and the synthetic second team `99000001`.
4. Deterministic (contract §1); seeded; offline tests on recorded fixtures or small synthetic frames;
   anything over ~5 s gets `@pytest.mark.slow`.
5. Recommend only: no code path logs in to FPL or calls a non-GET endpoint.
6. Finish with `make test` and `make lint` green. Report the branch, commits, test counts, and any
   contract change you propose.

---

## O1 — Refresh live data (ops-runner)
`make ingest && make build` on live data (last build 2026-12-03, GW13). Report the rows per table,
current/next GW, and any validation warnings (BLANK/DOUBLE). No code. **Needed by:** R1, P0's holdout
re-run, the gate.

## P0 — Params v2: full bonus for live, scale 0 only for the repro (quant-researcher) — ADR 0002
- `config/params.yaml`: `bonus.scale: 1`, `version: 2`, `updated`, plus a changelog comment linking
  `docs/decisions/0002-bonus-in-live-projections.md` and the T6a hold-out numbers.
- `make repro` and `test_reference_run_passes_the_gate` (plus any GW13 reference test) apply
  `bonus.scale: 0` as a **repro profile in code** (e.g. `reference_check.REPRO_OVERRIDES`), not through
  the champion params.
- **Acceptance:** `make repro` output identical to before (fixtures 2.08 %, MAPE 4.01 %, XI 56.96;
  the strict xfail still xfails); a test asserts the live path reads scale 1 and `params_version` 2;
  `make holdout` on the branch gives bonus bias about −0.435 (the T6a v0 numbers). Paste the numbers.
- **Merge:** QA, then **held for the owner's approval** (promotion rule). Tech-lead does not merge it alone.

## R1 — RB-002 step 1: bonus scale sweep (quant-researcher) — after O1
Brief `docs/research/briefs/RB-002-bonus-model.md`, step 1 only: scale 1 vs 0.5 vs 0 on every finished GW
via `learn/holdout.py` variants. Output `docs/research/results/RB-002.md`. No champion change. Half a day.

## R2 — RB-001: attack-rate challengers (quant-researcher) — after R1
Brief `docs/research/briefs/RB-001-player-attack-rate.md`. Up to 6 variants. Output
`docs/research/results/RB-001.md` and a challenger params override. No champion change. May split in two.

## T1 — Entry state + phase-3 gold schemas (backend-engineer)
- `src/fpl_intel/analysis/entry_state.py`: `entry_state(team_id, target_gw) -> pl.DataFrame` per contract
  §2 (FT derivation, override, chip halves).
- `config/rules.yaml`: `transfers.chips_keep_banked: [wildcard, freehit]`. `config/team.yaml`:
  `free_transfers_override: {}` (documented).
- `src/fpl_intel/transform/gold/schemas.py`: schemas for every table in contract §2–§7, so later tasks
  validate against them. Register the tables in the writer if needed (no steps yet).
- **Acceptance:** 312597 on the recorded fixtures gives an FT count hand-checked from `my_entry_gw`
  (show the per-GW trace in the report); WC/FH keep-banked case; cap at 5; floor at 1; override
  applied only for the matching GW; chips: 312597's used BB/TC/WC in the first half → only freehit available
  until GW19; second-half reset tested on a synthetic history.

## T2 — Lineup + captain (quant-researcher) — parallel with T1
- `uv add pulp`. `src/fpl_intel/optimise/lineup.py`: best XI + bench order for a 15-man squad and a GW
  (IP, formations from rules); captain candidates and the safe/balanced/bold rule (contract §4); pure
  functions on frames, no gold I/O. A shared helper for the formation/squad constraints in
  `optimise/_constraints.py` for reuse by T3a/T4.
- Review contract v0.1 as the optimiser owner; propose changes in the report (they go in §10).
- **Acceptance:** valid formation on every case including double/blank GWs (a 0-xpts blank player goes to the
  bench); bench GK first; captain rule ties; agrees with `sim/squad.py:pick_lineup` XI on the GW13
  fixtures (or explains the difference); deterministic.

## T3a — Multi-week transfer IP, best path (quant-researcher) — after T2, T1
`src/fpl_intel/optimise/transfers.py`: horizon IP (contract §3): budget with sell prices, 2/5/5/3, 3/club,
FT banking to 5, −4 hits, `max_transfers_per_gw`, objective with the `optimise.*` params. Returns `p1` +
`hold` frames for `plans`/`plan_moves`/`lineup`. Adds the `optimise:` params keys (the version bump
happens at merge, with a "no projection change" note; `make repro` unchanged).
**Acceptance (constraint tests, phase gate):** a budget that binds only with sell price ≠ now_cost; a 4th player from
a club is rejected; banking 1→2→… capped at 5; a hit taken only when the gain is > 4; hold has 0 moves;
a small hand-solved case.

## T3b — Top-5 paths (quant-researcher) — after T3a
Cuts on the GW+1 transfer set (contract §3), ranks, `solver_status`/gap, determinism (two runs
identical), runtime on live data for 6 GWs (target < 60 s per team).

## T4 — Chips (quant-researcher) — after T3a, T1
`src/fpl_intel/optimise/chips.py`: contract §6 values and the recommend rule, expiry warning.
**Acceptance:** FH gain ≥ 0 by construction; unavailable chips are flagged; the expiry warning
fires when GW19 is in the horizon.

## T5 — Simulate every plan (quant-researcher) — after T3b
`sim/pipeline.py` / `sim/squad.py`: `sim_squad` per plan with paired deltas vs hold (contract §5).

## T6 — Decision-run wiring + `make report` compute (backend-engineer) — after T4, T5
Registry steps in contract §0 order; `make report [GW] [TEAM]` = a decision run per team, then the T8
renderer; a clear failure if there is no projection run with sims.

## T7 — Analysis tables (backend-engineer) — after T1, parallel with T2–T5
`src/fpl_intel/analysis/{template,cards,prices}.py` + projection-run step: contract §7.
**Acceptance:** EO hand-checked for 2 players on the recorded top-100 fixtures; card-ban edge cases (4 yellows,
19th club game passed); price_watch ranks.

## T8a — Report renderer (frontend-engineer) — after T1
`src/fpl_intel/report/weekly_report.py` + template: contract §8, from gold frames (a synthetic decision run
in tests, golden file). Update `.claude/commands/fpl-week.md` to take `TEAM` (any team id; default from
config) and to call `make sim` before `make report`. **T8b** (after T6): wire it to `make report`
and run it end-to-end on the recorded fixtures.

## T9 — Streamlit "This week" page (frontend-engineer) — after T8b
Plans, captain table, XI/bench, chips, EO for a chosen team, read from gold.

## T10 — Beam-search baseline + replay (quant-researcher) — after T3b
`src/fpl_intel/optimise/beam.py` (the old method: single, double (−4) and multi-week beam over transfer
paths with a greedy XI) and a replay over past GWs (team 312597's squads at each past deadline from
bronze picks; projections as-of k−1 via the holdout cut). Gate evidence: IP objective ≥ beam objective on
every replayed GW (same projections, same constraints); report the differences.

## T11 — What-if engine (quant-researcher) — after T5 (added 2026-12-10, public platform)
`src/fpl_intel/optimise/whatif.py`: `evaluate(team_id, gw, moves, captain, horizon) -> WhatIfResult`
(rule checks, hit cost, auto XI, common-random-number sim vs hold) + CLI; `/fpl-what-if` calls the CLI.
One code path for the CLI, the command and the future API (`docs/design/migration-plan.md` §6).

## T12 — `recommend()` entry point + latency (backend-engineer + quant-researcher) — after T6
`fpl_intel.recommend(team_id, gw, mode='fast'|'full')`: loads the team's public state (cached bronze →
entry_state), reuses the latest shared projection run, and returns the verdict (hold vs transfer, gain,
beats-hold %), XI, captain, alternatives and chips as one typed object (the future API response).
**Fast** = XI, captain and 1-GW best moves without the 6-GW IP; **full** = the decision run (T6).
Measure p50/p95 on 20 real team ids (top-100 entries already in bronze); gate: fast p95 ≤ 3 s, full p95 ≤ 30 s
or a documented plan.

## Gate (docs/phases.md)
- ops-runner: from a clean `make build`, `/fpl-week` steps (`make sim`, `make report`) produce a full
  report for 312597 and for a second team id.
- qa-reviewer: constraint tests pass (budget with sell prices, 3/club, formations, FT banking).
- T10 replay: IP ≥ beam on expected points on past GWs.

## Owner questions (phase 3)
- **Q-P3-1 FT rule interpretation (contract §2):** FTs bank to 5 and a WC/FH week keeps the banked FTs
  (the current FPL rule as we read it). Any extra FT top-ups FPL grants mid-season (as in past
  seasons) are not in the API history, so you set them with `free_transfers_override`. Is that OK?
- **Q-P3-2 Chip call:** v1 values each chip and recommends a GW, but never stacks chips inside a
  transfer plan (no "WC in GW16, then BB in GW17" paths). Is that OK for phase 3?
- M1/M2/M3 (multi-team plan §13) stay open; phase 3 does not depend on them.
- **2026-12-10 (owner): Q-P3-1 yes, Q-P3-2 yes**, as written above.

## Status
- 2026-12-10: plan and contract v0.1 written. Code delegation is waiting on the broken
  PostToolUse hook (see `docs/progress.md`). O1 is dispatched (no code edits).
