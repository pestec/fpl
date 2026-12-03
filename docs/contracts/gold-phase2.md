# Contract — Gold, phase 2 (team strength, projections, simulation)

Owner: tech-lead (draft) · quant-researcher (sign-off pending) · backend-engineer (`gold.runs`, writer)
Status: **v0.1 draft (2026-12-03)**: T1 and T3 build to it; quant-researcher sign-off is recorded in
`docs/progress.md` before T2 starts.
Sources: `docs/design/migration-plan.md` §7.0–§7.2 (drafts, now fixed here), `docs/design/multi-team-plan.md`
§7, `docs/PLAN.md` ("What the current model uses"), `docs/phases.md` Phase 2, `docs/reference/gw13.md`.

## 0. General rules
- **Naming (avoid the silver clash):** in gold, `club_id Int32` = a Premier League club (silver
  `teams.team_id`, `player_gw.team_id`, `team_gw.team_id`); `team_id Int32` = an FPL entry (a
  manager's team, silver `my_squad.team_id`). Gold never uses `team_id` for a club.
- **Units:** ids `Int32`; money `Int32` tenths of £m; probabilities `Float64` in [0, 1]; points,
  rates and minutes `Float64`; timestamps `Datetime("us","UTC")`; gw `Int32`.
- **Provenance:** every gold row carries `run_id Utf8`, `model_version Utf8` (of the producing
  module) and `inputs_hash Utf8`; `gold.runs` holds the full set per run.
- **Team-agnostic:** player-level tables (`team_strength`, `fixture_rates`, `projections`,
  `sim_player`, `sim_hist`) have no `team_id`. Only `sim_squad` is per team.
- **Storage (owner Q-N6):** `data/gold/{table}/run_id={run_id}/part.parquet`, one partition per run,
  never rewritten after the run is `complete`. DuckDB views `gold.{table}` over all partitions.
  `gold.runs` is one file per run: `data/gold/runs/run_id={run_id}/part.parquet`.
- **As-of:** every model function takes `as_of_gw`; it uses only silver rows with `gw <= as_of_gw`
  (finished matches), plus the latest bootstrap for availability/prices. A run records `as_of_gw`.
- **Determinism:** same silver + params + rules + team config + seed ⇒ byte-identical partitions
  (except `gold.runs.created_at`, `git_commit`). Sort every table by its PK before writing.
- **No literals for tunables:** parameters from `config/params.yaml`, game rules and scoring from
  `config/rules.yaml`, sims and horizon from `config/team.yaml`.

## 1. `run_id` and `inputs_hash`
- `run_id` = `{YYYYMMDDTHHMMSSZ}-{kind}-gw{target_gw:02d}[-t{team_id}]`, e.g.
  `20261203T120000Z-projection-gw13`, `20261203T120500Z-decision-gw13-t312597`. Unique; same-second
  collision fails loudly.
- `inputs_hash` = sha256 hex of the canonical JSON (sorted keys, no whitespace) of:
  `{"silver": {table: sha256 from silver/_manifest.json for every table the run reads},
    "params": parsed config/params.yaml, "rules": parsed config/rules.yaml,
    "team": parsed config/team.yaml minus team_id/team_id_max, "as_of_gw": int,
    "target_gw": int, "n_sims": int, "seed": int, "team_id": int|null}`.
  Helper `fpl_intel.transform.gold.provenance.inputs_hash(...)` (T3) is the only implementation.

## 2. `gold.runs` — PK `run_id` — producer: T3 (backend-engineer)
| column | dtype | note |
|---|---|---|
| run_id | Utf8 | §1 |
| run_kind | Utf8 | `projection` (shared, player-level) or `decision` (per team) |
| team_id | Int32 nullable | null for `projection` |
| projection_run_id | Utf8 nullable | the projection run a decision run used; null for `projection` |
| as_of_gw | Int32 | last finished GW used |
| target_gw | Int32 | first GW projected (= as_of_gw + 1 normally) |
| gw_from, gw_to | Int32 | horizon, gw_to = gw_from + horizon_gws − 1 (capped at 38) |
| status | Utf8 | `running`, `complete`, `failed` |
| created_at | Datetime UTC | |
| model_versions | Utf8 | JSON object module → version: `team_strength`, `player_points`, `sim` |
| model_role | Utf8 | `champion` / `challenger` |
| params_version | Utf8 | `config/params.yaml: version` |
| rules_season | Utf8 | `config/rules.yaml: season` |
| inputs_hash | Utf8 | §1 |
| silver_built_at | Datetime UTC | from `silver/_manifest.json` |
| silver_bootstrap_run_ts | Utf8 | bronze run of the bootstrap silver used |
| n_sims | Int32 | 0 if no sim in this run |
| seed | Int64 | |
| haul_min_pts, blank_max_pts | Int32 | from params `sim.haul_min_pts` (10), `sim.blank_max_pts` (2) |
| captain_threshold_basis | Utf8 | `player` (owner Q2) |
| git_commit | Utf8 nullable | |
| logged_at | Datetime UTC nullable | phase 4 |

Writer API (T3, `src/fpl_intel/transform/gold/`, per the CLAUDE.md medallion rule): `start_run(kind, target_gw, as_of_gw, team_id=None,
projection_run_id=None) -> RunContext`; `RunContext.write(table, df)` validates columns/dtypes/PK
against this contract (pandera or explicit checks), adds `run_id`/`inputs_hash`, writes to a temp
partition; `RunContext.finish()` moves partitions into place and sets `status=complete`; an exception
sets `failed` and leaves no partition under the final path. `read_gold(table, run_id=None)` returns
the latest complete run's rows by default.

## 3. `gold.team_strength` — PK `(run_id, club_id)` — producer: T1
| column | dtype | note |
|---|---|---|
| club_id | Int32 | |
| as_of_gw | Int32 | |
| xg_for_season, xg_against_season | Float64 | per match, season to `as_of_gw` |
| xg_for_recent, xg_against_recent | Float64 | per match, last `team_strength.recent_window_gws` (5) |
| attack_index, defence_index | Float64 | blend 0.60/0.40 ÷ league mean of the same blend (1.0 = average; defence > 1 = concedes more) |
| matches_season, matches_recent | Int32 | |
| model_version, inputs_hash | Utf8 | |

## 4. `gold.fixture_rates` — PK `(run_id, fixture_id, club_id)` — producer: T1
Two rows per fixture (one per side), for every fixture with `gw_from <= gw <= gw_to`.
| column | dtype | note |
|---|---|---|
| fixture_id, gw, club_id, opponent_id | Int32 | |
| is_home | Boolean | |
| goals_for_rate | Float64 | λ = league avg goals × attack_index(club) × defence_index(opp) × home/away factor |
| goals_against_rate | Float64 | the opponent's `goals_for_rate` (equal by construction; tested) |
| cs_prob | Float64 | exp(−goals_against_rate) |
| model_version, inputs_hash | Utf8 | |
Reference check (T1 report, T5 gate): GW13 rates vs `docs/reference/gw13.md` with `as_of_gw = 12`.

## 5. `gold.projections` — PK `(run_id, player_id, fixture_id)` — producer: T2
One row per player per fixture in the horizon (a double GW gives two rows; a blank GW gives none).
| column | dtype | note |
|---|---|---|
| player_id, fixture_id, gw, club_id, opponent_id | Int32 | |
| position | Utf8 | `GKP`/`DEF`/`MID`/`FWD` |
| is_home | Boolean | |
| p_available | Float64 | status + chance_of_playing scaling |
| p60, p1_59 | Float64 | minutes probabilities (before availability is applied: see `xmins`) |
| xmins | Float64 | expected minutes after availability |
| xg_per90, xa_per90 | Float64 | 50/50 season / last 6 blend |
| xg_share, xa_share | Float64 | share of club xG/xA |
| exp_goals, exp_assists | Float64 | per fixture |
| pts_appearance, pts_goals, pts_assists, pts_clean_sheet, pts_goals_conceded, pts_saves, pts_dc, pts_bonus, pts_cards | Float64 | expected points per component (scoring from `rules.yaml`) |
| xpts | Float64 | **= sum of the `pts_*` columns** (tested to 1e-9) |
| set_piece_mult | Float64 | 1.0 when no adjustment |
| model_version, inputs_hash | Utf8 | |

## 6. `gold.sim_player` — PK `(run_id, player_id, gw_from, gw_to)` — producer: T4
Single-GW rows have `gw_from = gw_to`; one horizon row `gw_from..gw_to`.
`mean, p10, p50, p90 Float64`, `haul_pct, blank_pct Float64` (thresholds from `gold.runs`; points
on the player's own score), `p_appear Float64`, `n_sims Int32`, `model_version, inputs_hash Utf8`.

## 7. `gold.sim_hist` — PK `(run_id, subject_type, subject_id, basis, gw_from, gw_to, bin)` — T4
`subject_type Utf8` (`player`, `squad`), `subject_id Utf8` (player id, or `{team_id}:{plan_id}`),
`basis Utf8` (`player`, `captain`, `xi`), `bin Int32`, `lo, hi Float64` (integer-point bins, data
driven), `count Int32`, `model_version, inputs_hash Utf8`. Counts per subject sum to `n_sims`.

## 8. `gold.sim_squad` — PK `(run_id, team_id, plan_id, gw_from, gw_to)` — producer: T4
Phase 2 fills `plan_id = 'hold'` only (current squad, best valid XI per GW by expected points, captain
= highest xpts; no transfers). `xi_mean, p10, p50, p90 Float64`; `delta_vs_hold_mean,
beats_hold_pct, worse_than_hold_pct Float64` (0 / null for hold); `hit_cost Int32` (0);
`net_after_hits_mean Float64`; `model_version, inputs_hash Utf8`. Written by a `decision` run.

## 9. Simulation rules (T4)
- `n_sims`, `seed` from `config/team.yaml: sim`; NumPy `default_rng(seed)`; fixtures drawn in a fixed
  order so player and squad results share random numbers (common random numbers, needed in phase 3).
- Goals per side ~ Poisson(`goals_for_rate`); goals and assists assigned to players by xG/xA share
  among those on the pitch; minutes drawn from p60/p1_59; cards and 5-yellow bans per `rules.yaml`.
- Gate (phases.md): same seed ⇒ identical output; 5,000 sims in reasonable time (target < 60 s for
  the horizon on the owner's laptop; T4 reports the timing).

## 10. Params added in phase 2 (chat-model values, version stays 0)
`sim.haul_min_pts: 10`, `sim.blank_max_pts: 2` in `config/params.yaml` (T3 adds them). Any other key
a task needs is added by that task with the chat-model value and reported; values never change
without a backtest.

## 11. Changelog
- **v0.1 (2026-12-03)** — first draft from migration plan §7 + multi-team §7; `club_id`/`team_id`
  naming rule; run_id format; inputs hash definition; writer API.
