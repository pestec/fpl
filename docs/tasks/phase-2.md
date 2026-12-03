# Phase 2 — Rules model and simulator: task plan

Source: `docs/phases.md` (Phase 2), `docs/PLAN.md` ("What the current model uses", "Modelling
layer"), `docs/design/multi-team-plan.md` (owner decision 2026-12-03: any team id, 312597 default).
Phase 1 gate passed 2026-12-03 (`docs/progress.md`). Owner-approved start relayed 2026-12-03.

```
T0 team-id refactor + phase-1 findings ─┬─► T1 team strength + fixture rates ─► T2 player points ─┐
                                        │                                                       ├─► T4 simulator ─► T5 GW13 repro ─► gate
C2 gold phase-2 contract (tech-lead) ───┴─► T3 gold run infrastructure (gold.runs, writer) ──────┘
```
Every task branches from `main`, is reviewed by qa-reviewer and merged into `main` before a dependent
task starts (CLAUDE.md). T1 and T3 may run in parallel after T0 and C2 (no file overlap).

**Rules for every phase-2 task**
1. Model code reads parameters from `config/params.yaml` and rules from `config/rules.yaml`; no
   literals for tunables. Do not change `params.yaml` values (version 0 = the chat model); only add
   keys the contract names, with the chat-model values, and say so in the report.
2. Gold is team-agnostic for player-level tables (no `team_id`); per-team gold carries `team_id`
   (multi-team plan §7).
3. **As-of cutoff:** every model function takes `as_of_gw` and uses only matches with
   `gw <= as_of_gw` and, for availability, the latest bootstrap. The GW13 reproduction uses
   `as_of_gw = 12` (reference: "FPL API data up to GW12").
4. Seeded randomness only (`config/team.yaml: sim.seed`); offline tests on recorded fixtures or small
   synthetic frames; long tests `@pytest.mark.slow`.
5. New dependencies only where the task says (`uv add`), e.g. `numpy` in T1.
6. Finish with `make test` and `make lint` green; report the branch name, commits and test counts.

---

## T0 — Team id as an input + phase-1 findings (backend-engineer)
- **Depends on:** nothing (main at 1d7abed or later). Does **not** wait for the CLAUDE.md/PLAN.md
  wording approval: it is a code refactor that keeps 312597 as the default.
- **Spec:** `docs/design/multi-team-plan.md` §4–§6, §8 (ingest/build rows only), §9, §10.
- **Files:** `src/fpl_intel/paths.py` (or new `src/fpl_intel/team.py`), `src/fpl_intel/ingest/fpl_api.py`,
  `src/fpl_intel/ingest/bronze.py`, `src/fpl_intel/transform/build.py`,
  `src/fpl_intel/transform/silver/{_entry,my_entry_gw,my_squad,fixtures}.py`, new
  `src/fpl_intel/transform/silver/entries.py`, `src/fpl_intel/report/data_access.py` (team_id argument;
  pages keep working with the default), `Makefile`, `config/team.yaml` (comment only),
  tests under `tests/ingest/`, `tests/transform/`, `tests/report/`, a synthetic second team under
  `tests/fixtures/fpl/api/entry/<fictional id>/`. Do not edit `docs/` (tech-lead folds the contract
  delta below into `docs/contracts/bronze.md` v1.4 and `silver.md` v1.2 at merge).
- **Work:**
  1. One team-id resolver: CLI `--team` > env `FPL_TEAM_ID` > `config/team.yaml: team_id`; validates a
     positive int ≤ a configured upper bound (new key in `config/team.yaml`, e.g. `team_id_max`), fails
     loudly otherwise. Replace the three private readers (`fpl_api.load_team_id`, `_entry.team_id`,
     `data_access.team_id`).
  2. Ingest: `--team` accepts a comma-separated list; `full` = shared + default team + listed teams;
     new mode `team` = bootstrap + per-team endpoints only (`make ingest-team TEAM=<id>`). A 404 on
     `entry/{id}/` records the error in the manifest, skips that team's remaining endpoints, and the
     CLI exits non-zero naming the team. Manifest `schema_version: 2` with `team_ids: [...]`; keep
     `team_id` (= first id). Readers accept v1 manifests as `team_ids = [team_id]`. Add
     `teams_in_bronze()`. Bronze stays append-only; no existing file is touched.
  3. Silver: `my_entry_gw` PK `(team_id, gw)`, `my_squad` PK `(team_id, player_id)`, every check per
     team; new `entries` table (PK `team_id`: `team_name`, `started_event`, `last_picks_gw`,
     `bronze_run_ts`; **no manager names or other personal fields**). Build every team found in
     bronze; skip an incomplete non-default team with a logged reason; the default team missing still
     raises as today. `--team` on build asserts that team is present.
  4. Makefile: `TEAM` passed as `$(if $(TEAM),--team $(TEAM))` on `ingest`, `ingest-team`, `build`.
  5. **Finding (a):** the atomic silver swap in `transform/build.py` (~L190–212) must keep
     `data/silver/.gitkeep` (recreate it in the new directory before the swap, or exclude it). Test:
     a build into a data dir containing `silver/.gitkeep` leaves it in place.
  6. **Finding (b):** the fixtures validator (`silver/fixtures.py` ~L60) uses a literal `10`; derive it
     from the teams table (`n_teams // 2`). Keep the owner-approved rule: a GW with a different count
     passes only if no team plays more than twice, and is logged `BLANK/DOUBLE`. Test with a synthetic
     blank GW and double GW.
- **Acceptance tests:**
  - Resolver precedence and validation (CLI > env > config; bad ids fail loudly).
  - Ingest over the recorded fixtures with two teams (default + synthetic): files under both
    `entry/{id}/`; manifest v2 `team_ids`; `team` mode fetches only bootstrap + entry endpoints;
    404 team recorded and non-zero exit; a v1 manifest still reads.
  - Silver with two teams: PKs unique, per-team checks, sell prices per team equal to the single-team
    result for 312597 (no cross-team leakage), `entries` has no personal columns.
  - Rebuild twice gives identical fingerprints (excluding `built_at`); `.gitkeep` survives the build.
  - Existing tests (incl. `tests/test_e2e_phase1.py`) pass; the Streamlit `data_access` works with the
    default team and an explicit team id.
  - `make test` and `make lint` green.

**T0 contract delta (tech-lead folds it in at merge):** bronze v1.4 = manifest v2 (`team_ids`), mode
`team`, `teams_in_bronze()`; silver v1.2 = `my_entry_gw` PK `(team_id, gw)`, `my_squad` PK
`(team_id, player_id)`, per-team checks, new `entries`, skip rule for incomplete non-default teams,
fixtures count derived from teams.

## C2 — Gold phase-2 contract (tech-lead, quant-researcher sign-off)
- **Depends on:** T0 merged (for team-agnostic keys).
- **Output:** `docs/contracts/gold-phase2.md`: `gold.runs` (migration plan §7.1 + multi-team §7:
  `run_kind`, `team_id` nullable, `projection_run_id`), `gold.team_strength`, `gold.fixture_rates`,
  `gold.projections` (per player per fixture, every component a column), `gold.sim_player`,
  `gold.sim_hist`, `gold.sim_squad` (`plan_id='hold'`, per team); run-partitioned storage
  `data/gold/{table}/run_id={run_id}/part.parquet` (Q-N6); inputs hash definition; haul/blank
  thresholds (haul ≥ 10, blank ≤ 2, from params; captain basis = player, spec Q2).
- **Acceptance:** quant-researcher reviews the contract (sign-off recorded in `docs/progress.md`),
  including `gold.runs` (open follow-up from D1).

## T1 — Team strength and fixture goal rates (quant-researcher)
- **Depends on:** T0, C2.
- **Files:** `src/fpl_intel/models/team_strength.py`, tests under `tests/models/`; `uv add numpy`.
- **Spec:** PLAN "Team strength" and "Fixture goals" rows: attack/defence index vs league average
  from `silver.team_gw` xG/xGC, 60 % season / 40 % last 5 GWs, home 1.07 / away 0.93 (params);
  Poisson rate per side per fixture; CS probability = e^−(goals conceded rate). Functions take
  `as_of_gw`. Output frames match `gold.team_strength` and `gold.fixture_rates` (C2).
- **Acceptance:** unit tests per function on synthetic data (hand-checkable numbers); on the recorded
  fixtures with `as_of_gw=12`, GW13 fixture rates are printed beside `docs/reference/gw13.md` in the
  task report (not yet a pass/fail gate; T5 is).

## T2 — Player points components (quant-researcher)
- **Depends on:** T1 merged.
- **Files:** `src/fpl_intel/models/player_points.py` (+ submodules if large), tests.
- **Spec:** PLAN "Player attack", "Minutes", "Other points", "Availability" rows and the modelling
  layer item 2: one tested function each for minutes (P60, P1–59, xmins over last 6), goals (xG share
  × team goals, 50/50 season/last 6), assists (xA share), clean sheet, goals conceded, saves, DC hit
  rate (DEF 10+, MID/FWD 12+), bonus, availability scaling (status, chance of playing), set-piece
  multiplier. Points per component from `config/rules.yaml` scoring (add a `scoring` section to
  rules only if missing, with a source note, and flag it in the report). Output = `gold.projections`
  rows for the next 6 GWs (`horizon_gws`), one row per player per fixture (doubles give two rows).
- **Acceptance:** each component tested in isolation; expected-points sum equals the components;
  double GW and blank GW cases; no player numbers hard-coded.

## T3 — Gold run infrastructure (backend-engineer)
- **Depends on:** T0, C2. Parallel with T1/T2 (no shared files).
- **Files:** `src/fpl_intel/gold/` or `src/fpl_intel/transform/gold/` (per C2): run id, inputs hash
  (silver fingerprints + params + rules + team config), `gold.runs` writer, run-partitioned Parquet
  writer/reader, DuckDB views over the partitions; `make project` / `make sim` entry points that call
  the model functions through a registry (stubs until T2/T4 land).
- **Acceptance:** same inputs → same inputs hash; a run writes its partition and a `gold.runs` row;
  an older run stays readable; a failed run is marked `failed`; offline tests.

## T4 — Monte Carlo simulator (quant-researcher)
- **Depends on:** T2, T3 merged.
- **Files:** `src/fpl_intel/sim/montecarlo.py`, tests.
- **Spec:** phases.md Phase 2 + PLAN "Monte Carlo": per-fixture Poisson goals, goals/assists assigned
  by xG/xA share, minutes rolled, yellow cards rolled per match with the 5-card ban (rules.yaml)
  removing the next match; vectorised NumPy; seeded. Outputs `gold.sim_player` (mean, P10/P50/P90,
  haul %, blank %), `gold.sim_hist`, and `gold.sim_squad` hold rows per team (`team_id`).
  `make project` and `make sim` work end to end.
- **Acceptance:** same seed → byte-identical outputs; 5,000 sims for GW+1..GW+6 run in a stated time
  on the laptop (report it; `slow` test); sim means converge to T2 expected points within tolerance.

## T5 — GW13 reproduction harness (quant-researcher)
- **Depends on:** T4 merged.
- **Files:** `src/fpl_intel/models/reference_check.py` (or a test), reading `docs/reference/gw13.md`
  values through a small parser or a checked-in machine-readable copy under `tests/fixtures/`.
- **Spec:** run the model with `as_of_gw = 12`, compare GW13 fixture goal rates and the player
  means / haul % / blank % in `docs/reference/gw13.md`, plus team 312597's XI expectation (~58).
- **Acceptance:** a table of model vs reference with % error; within ~5 % on the gate players
  (Haaland, Tavernier, Jacquet and the rest of the list); misses explained, not tuned away (any
  parameter change is a challenger with a backtest, CLAUDE.md).

## Gate (qa-reviewer + ops-runner)
- `docs/phases.md` Phase 2 gate: GW13 numbers within ~5 %; same seed identical output; 5,000 sims in
  reasonable time. ops-runner runs `make build && make project && make sim` on live bronze;
  qa-reviewer runs T5 and the determinism check. Evidence goes to `docs/progress.md`, then stop for
  the owner.

## Status
- T0: first attempt (backend-engineer, 2026-12-03) hit its 40-turn limit with **uncommitted** partial
  work in worktree `.claude/worktrees/agent-ac4ed4eb6f1505110` (branch
  `worktree-agent-ac4ed4eb6f1505110`, no commits): resolver/config, ingest + bronze manifest, build
  `--team`, `_entry`/`my_entry_gw`/`my_squad` edits, new `silver/entries.py`, synthetic team
  `tests/fixtures/fpl/api/entry/99000001/` + generator, ingest tests. Not reviewed. The pre-created
  worktree `.claude/worktrees/phase2-t0-team-id` (branch `phase2-t0-team-id`) is empty and unused.
- **T0 is split** (too large for one session), each its own delegation, reviewed and merged in order:
  - **T0a — resolver + ingest** (work items 1, 2, 4-ingest): continue in the agent worktree above;
    first commit the partial work as-is on its branch, then finish and test only resolver, ingest
    modes, manifest v2, `teams_in_bronze`, Makefile `ingest`/`ingest-team`. Silver edits from the
    partial work are either finished only if already green or moved out (stashed into T0b).
  - **T0b — silver per team** (work item 3, Makefile `build`): PKs, per-team checks, `entries`,
    skip rule, `--team` on build, `data_access` team argument, two-team silver tests.
  - **T0c — phase-1 findings** (work items 5, 6): `.gitkeep` survives the swap; fixture count from
    teams. Small and independent; can run in parallel with T0a (touches only `build.py` swap block
    and `silver/fixtures.py`; whichever merges second merges `main` first).
- 2026-12-03 (owner): go for T0a and T0c in parallel. T0a: the agent first commits the partial
  work as a WIP commit (kept in history so T0b can recover the silver edits from it), then either
  finishes the silver edits (only if green) or reverts them in a separate commit. T0c branches from
  `main` in a fresh worktree. The empty `phase2-t0-team-id` worktree is removed.
- T0a re-launch: agents are worktree-isolated and cannot commit in another agent's worktree, so
  tech-lead committed the partial work unchanged as WIP 7b35d73 on `worktree-agent-ac4ed4eb6f1505110`
  (no content edits). T0a now runs in its own worktree from `main` and merges that branch first.
- T0c merged (dd3ca3a), T0a merged (2be797c). Worktrees removed. Next: T0b; silver edits to recover
  from 7b35d73 (`git show 7b35d73 -- src/fpl_intel/transform`).
- T0b merged (df95fd4): **T0 complete.**
- C2 drafted as `docs/contracts/gold-phase2.md` v0.1. To save a round trip, T1 (quant-researcher)
  builds to it and reviews it in the same session; its sign-off/changes are recorded before T2. T3
  (backend-engineer) runs in parallel. Gold package: `src/fpl_intel/transform/gold/` (T3), models in
  `src/fpl_intel/models/` (T1).
- T3 merged (c6f5250), T1 merged (4176c96), gold contract v0.2 (1e7f6fd).
- **T2 split up front** (T0 lesson): **T2a** minutes, availability (as-of `prices_daily`), xG/xA
  blend, shares, exp goals/assists, `league_avg_goals` column in `team_strength`; **T2b** clean
  sheet, goals conceded, saves, DC, bonus, cards, points per component from `rules.yaml` scoring,
  `xpts`, `models/pipeline.py:project`. **T3b** (backend, parallel with T2a): gold v0.2 schema columns,
  `make sim` = projection run with sims + decision run per team, `read_gold(team_id=)`, views over
  complete runs only, sim GW check, stale `_tmp` sweep, one shared `load_params`, silver `team_gw`
  completeness warning.
- T4a merged (31d1215). T2b hit its turn limit; work preserved as WIP 46519b6 on
  `worktree-agent-a05c6ab75924d9415` (scoring from `game_config` + thresholds checked against 7,911
  live player-matches with 0 differences; rates; points; per-status recovery). Remainder split:
  **T2c** tests + full §5 frame (running); **T2d** `models/pipeline.py:project`, simulator reads
  `rules.yaml scoring` + `scoring_thresholds` (replacing its nested `SCORING_LAYOUT`), `make project
  GW=13` on a scratch copy of live data. Then **T4b** squad sim, **T5** GW13 reproduction, gate.
- Lesson: quant tasks with more than ~3 modules hit the 40-turn limit; size tasks to 1–2 modules +
  tests.
- 2026-12-03 (owner): extract for the 15 reference players (+ their clubs, + whatever club-level
  rows the model needs) under `tests/fixtures/` approved. **T5 started** before the three open
  decisions (bonus scale, per-player vs average 5 %, attack-share denominator): T5 builds the harness
  and reports under the **current champion params** with no params change; it can also report
  what-if variants through an in-memory params override (report only, never written to config).
  The gate verdict waits for the owner's decisions.
  - **T5 files:** `tests/fixtures/reference/gw13.yaml` (machine-readable copy of
    `docs/reference/gw13.md`: fixture rates, 15 players mean/haul/blank, XI ~58);
    `tests/fixtures/gw13/` (silver extract as of GW12, generated by a checked-in script
    `tests/fixtures/make_gw13_extract.py` from live silver); `src/fpl_intel/models/reference_check.py`
    (run project + sim in memory on given silver, return a model-vs-reference table with % error);
    `tests/models/test_reference_check.py` (offline, seeded; asserts the table builds, fixture rates
    within 5 %, determinism; player tolerance asserted only once the owner sets it, until then
    `xfail(strict=False)` with the reason); `make repro` target printing the table.
- 2026-12-03 (owner decisions): (1) **bonus in projected points: none** (`bonus.scale: 0`) as the
  reproduction definition; (2) gate tolerance definition and (3) attack-share denominator delegated
  to quant-researcher to choose the best approach, with the reasoning recorded. Per CLAUDE.md every
  parameter/model change still carries a held-out backtest, so:
  - **T6a — hold-out backtest (quant-researcher), after T5 merges.** `src/fpl_intel/learn/holdout.py`
    + tests + `make holdout`. For each target GW k in a held-out window (as_of k-1, every finished GW
    with as_of >= 5 that live silver supports), run projections in memory (reuse
    `models.reference_check.run_model` / `player_points.projections`, no gold writes) and compare
    `xpts` to actual `total_points` from silver `player_gw` for players who played. Metrics per
    variant: MAE, RMSE, bias, calibration slope (actual ~ predicted), on all players and on players
    with >= 60 min. Variants via in-memory `params_override` and a `variant` hook for the denominator.
    Paired bootstrap (seeded, 90 %) of the per-player-GW abs-error difference vs the champion.
    Report only; no params change. Tests on synthetic data, offline, seeded.
  - **T6b — apply decisions (quant-researcher), after T6a merges.** `bonus.scale: 0`, the chosen
    attack-share denominator, `params.yaml` version bump with a comment linking the T6a evidence in
    `docs/progress.md`; set the T5 player tolerance to the quant's chosen definition (replace the
    xfail with a real assertion, documented in the test and in `reference_check.TOLERANCE`); re-run
    `make repro`. Rogers and any other misses explained, not tuned away.
- 2026-12-03 (owner): the ~58 XI reference is the **post-transfer squad** (Calafiori→Jacquet, with
  Bentley), i.e. silver `my_squad` as used by T5. T6b proceeds once T6a reports.
- T6b hit the 40-turn limit after items 1–3 (params v1: `bonus.scale: 0`,
  `share_denominator: team_strength`, evidence comments; tests updated). Uncommitted `gate_verdict`
  work preserved unchanged by tech-lead as WIP 49f50bf on `worktree-agent-a111cb71f1bdfa472`.
  **T6b-finish** (quant) merges that branch and does items 4–5 only. The QA follow-ups (item 6:
  extract size bound ~100 KB, extract script default path from the repo root, `holdout.py`
  residual-leak docstring) move to a small **T6c** after T6b merges.
- T6c merged (0acf467). **Phase 2 gate reached**; evidence in `docs/progress.md`. Stopped for the
  owner: determinism and timing pass; GW13 passes on fixtures, average player error and the XI, and
  misses the per-player cap on Barnes and Rogers (−10 %).
