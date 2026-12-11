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

---
**Added 2026-12-11** (detailed specs for the second half of phase 3; contract `gold-phase3.md` v0.5).

## T4b — Second-half chip set + triple-captain multiplier (quant-researcher) — after T4 (merged)
Files: `src/fpl_intel/optimise/chips.py`, `config/rules.yaml`, `tests/optimise/test_chips*.py`,
`src/fpl_intel/transform/gold/schemas.py` (chip_values column only).
- **Second set (contract §6 v0.5):** a horizon GW in a later half than `target_gw` sees a fresh set:
  every chip in `rules.chips.names` is available there, `expires_after_gw` = the last GW of the
  season (38, from silver `gameweeks`, not a literal). A GW in the same half uses `entry_state.chips_json`
  as today. A GW in an earlier half than target cannot occur.
- **Recommend per (chip, half):** `play` if available, gain > 0 and the max gain among that chip's
  available horizon GWs **in the same half**. So a 9-GW horizon from GW15 can say "play WC in GW18" and
  "play WC in GW21". `expiry_warnings()` per (chip, half).
- `rules.yaml`: `chips.triple_captain_multiplier: 3` (the official 2026-27 rule). The TC extra =
  (multiplier − 2) × captain xpts; delete the `TRIPLE_EXTRA` literal.
- Free Hit on a time-limited solve: keep the feasible value, log a warning, and record it in the new column
  `chip_values.solver_status Utf8` (`optimal`/`time_limit`/null for bboost and 3xc). It raises only when
  no feasible solution exists.
**Acceptance:** a test with target GW17 and a horizon to GW23: first-half chips used → unavailable in
GW17–19 and available in GW20–23; one `play` per (chip, half) at most; the warning fires for the first
half only; TC value uses the rules multiplier (a test that changes it to 4 doubles the extra); FH
time-limit path tested with a monkeypatched solver status. Existing chip tests stay green.

## T5 — Simulate every plan (quant-researcher) — after T3b (merged) · detail
Files: `src/fpl_intel/sim/plans.py` (new), `src/fpl_intel/sim/squad.py` only if a helper must be
generalised, `src/fpl_intel/transform/gold/schemas.py` (sim_squad `horizon` column), `tests/sim/`.
- `sim_plans(run, plans, lineup, player_sims_input) -> pl.DataFrame` of `gold.sim_squad` rows: one
  row per (horizon, plan_id, window), windows = each single GW plus the plan's whole horizon. Squad,
  XI, bench order, captain and vice **per GW come from `lineup`** (the squad changes between GWs).
  Autosubs and the vice fallback as phase-2 §8.
- **Common random numbers:** player draws from the phase-2 §9 keyed streams, so the same player in the
  same fixture gets the same draw in every plan and in every horizon. `delta_vs_hold_mean`,
  `beats_hold_pct`, `worse_than_hold_pct` are paired against the hold plan **of the same horizon**.
  Ties (delta = 0) count in neither.
- `hit_cost` = Σ plan hit costs over the window GWs; `net_after_hits_mean = xi_mean − hit_cost`; delta
  and beats-hold are computed **after hits** (net per sim).
- **Horizon (prepares T3c):** input frames carry `horizon Int32`; `sim_squad` gains `horizon Int32` and
  its PK becomes `(run_id, team_id, horizon, plan_id, gw_from, gw_to)`. The existing `make sim` hold
  path writes `horizon = gw_to − gw_from + 1`. Nothing outside sim/ and the schema changes.
- Do **not** wire it into the registry or `make report` (that is T6).
**Acceptance:** hold row identical (to 1e-9) to the phase-2 hold path on the same run; a plan equal to
hold has delta 0, beats 0, worse 0; a constructed plan that swaps a 0-xpts bench player for a better
starter has beats ≥ worse; same seed → byte-identical frame, different plan order → same rows; two
horizons in one call pair each plan with its own hold; runtime for 6 plans × 6 GWs × 5,000 sims on a
700-player synthetic set reported (target ≤ 10 s; mark slow if > 5 s).

## T10a — Beam-search baseline (quant-researcher) — after T3b (merged)
Files: `src/fpl_intel/optimise/beam.py` (new), `tests/optimise/test_beam.py`.
The old method from the planning chat: per GW consider hold, every single transfer and every double
transfer (the second one at `rules.transfers.hit_cost` if no FT is left), keep the best `beam_width` paths
by cumulative objective, greedy XI (`optimise/lineup.best_lineup`) and captain = max xpts. Same rules
and objective as `plan_transfers` (contract §3: budget with sell prices, 3/club, FT banking, hits,
`bench_weight`, `gw_decay`, `ft_value`). `beam_width` and the candidate cap per position come from a new
`optimise.beam:` params block; adding keys only, no version bump (they are a baseline, not the champion).
`compare(entry_state, xpts_by_gw, prices, ...) -> dict` returns both objectives, both GW+1 move sets
and the difference.
**Acceptance:** on synthetic markets beam ≤ IP objective (tolerance 1e-6) and beam = IP when one
transfer is obviously optimal; every beam path passes the §3 invariant checker; deterministic. Report
beam runtime on 700 × 6.
**T10b (later, after T10a):** replay over past GWs with as-of projections (holdout cut) for team 312597:
IP ≥ beam every GW, differences reported. Gate evidence.

## T3c — Plans over 3, 6 and 9 GWs + hold rule (quant-researcher) — after T5 and T4b
ADR 0003, owner answers §2.2. Files: `src/fpl_intel/optimise/horizons.py` (new),
`src/fpl_intel/optimise/transfers.py` (horizon argument only), `src/fpl_intel/transform/gold/schemas.py`
(`horizon` on plans/plan_moves/lineup/captain), `config/params.yaml`, tests.
- **Horizon is an argument:** `plan_transfers(..., horizon=H)` uses `gw_from..min(gw_from+H−1, 38)`;
  the default stays `config/team.yaml horizon_gws`. `config/team.yaml` gains `plan_horizons: [3, 6, 9]`
  and `headline_horizon: 6` (preferences, not params).
- `plan_horizons(...) -> HorizonPlans`: one call solves H ∈ `plan_horizons` from the **same** projection
  frames (one projection `run_id`) and returns plans, moves, lineup, captain with a `horizon Int32`
  column; PKs gain `horizon` after `team_id`. The sims for all horizons use the run's one seed (T5).
- **Hold rule (per horizon), `apply_hold_rule(plans, sim_squad, params) -> verdict frame`** with one row per
  horizon: `horizon, verdict ('hold'|'transfer'), plan_id, gain_xpts, beats_hold_pct, p10, p90,
  paid_transfers, rule_reason`. Candidates are p1..p5 in rank order; the first that passes wins, else hold.
  - gain = the plan's horizon `net_xpts` − hold's (after hits), from `plans`; beats-hold % from the
    horizon-window `sim_squad` row.
  - **No paid transfer:** passes if gain > 0.
  - **Paid transfers k ≥ 1:** passes if gain ≥ `min_gain_per_hit × k` **and** beats_hold_pct ≥
    `min_beats_hold_pct`. Tech-lead interpretation of "a −4 needs ≥ +6": the gain is net of the hit
    and scales per paid transfer (−8 needs +12). Flagged to the owner at the gate.
  - params (new block, version bump to 3, justification ADR 0003 owner decision, no tuning):
    `decision.hold_rule: {min_gain_per_hit: 6.0, min_beats_hold_pct: 0.65}`.
  - `headline = verdict row for headline_horizon`; `disagree = True` if any horizon's verdict
    differs from the headline's.
- 9-GW label: `verdict.long_range = True` for H = 9 (UI text "long range: least certain").
**Acceptance (ADR 0003):** the three horizons of one call share the projection `run_id` and the sim seed;
a −4 path at +5.9 gain or at 64 % beats-hold is not recommended, +6.0 and 65 % is; k = 2 needs +12;
a free-transfer plan at +0.1 passes; headline comes from H = 6; the disagree flag is tested; the H = 3 plan
is the IP optimum for 3 GWs (not a prefix of the 9-GW plan: a test with a market where they differ);
runtime of 3/6/9 on 700 players reported.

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
- 2026-12-11: merged T1, T2, T3a, T3b, T4, T7, T8a. Dispatched in parallel: T4b, T5, T10a (and W5a,
  phase 4). T3c specified; it starts when T5 and T4b are merged. Then T11, T6, T12, T8b, T9, T10b, gate.
- 2026-12-10: plan and contract v0.1 written. Code delegation is waiting on the broken
  PostToolUse hook (see `docs/progress.md`). O1 is dispatched (no code edits).
