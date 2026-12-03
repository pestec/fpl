# Contract — Gold, phase 2 (team strength, projections, simulation)

Owner: tech-lead · quant-researcher (modelling sign-off) · backend-engineer (`gold.runs`, writer)
Status: **v0.2.2 (2026-12-03)** — quant-researcher signed off v0.1 with changes (T1 report); this
version folds those in plus T3's resolved ambiguities. See §11.
Sources: `docs/design/migration-plan.md` §7.0–§7.2, `docs/design/multi-team-plan.md` §7, `docs/PLAN.md`
("What the current model uses"), `docs/phases.md` Phase 2, `docs/reference/gw13.md`.

## 0. General rules
- **Naming:** in gold, `club_id Int32` = a Premier League club (silver `teams.team_id`,
  `player_gw.team_id`, `team_gw.team_id`); `opponent_id Int32` is also a club id; `team_id Int32` = an
  FPL entry (silver `my_squad.team_id`). Gold never uses `team_id` for a club.
- **Units:** ids `Int32`; money `Int32` tenths of £m; probabilities **and every `*_pct` column** are
  `Float64` fractions in [0, 1] (never 0–100); points, rates and minutes `Float64`; timestamps
  `Datetime("us","UTC")`; gw `Int32`. Non-nullable Float64 columns reject NaN/inf.
- **Provenance:** every gold row carries `run_id Utf8`, `model_version Utf8`, `inputs_hash Utf8`. If a
  frame lacks `model_version`, the writer fills it from the run's `model_versions` by table
  (`team_strength`, `fixture_rates` → `team_strength`; `projections` → `player_points`; sim tables →
  `sim`); a frame that supplies `run_id`/`inputs_hash` must match the run.
- **Team-agnostic vs per team:** `team_strength`, `fixture_rates`, `projections`, `sim_player` and the
  player/captain rows of `sim_hist` belong to a **projection run** (no `team_id`), computed once and
  shared by every team. `sim_squad` and the squad rows of `sim_hist` belong to a **decision run**
  (one per team) that points at its projection run.
- **Storage (owner Q-N6):** `data/gold/{table}/run_id={run_id}/part.parquet`; staged under
  `data/gold/_tmp/{run_id}/` and moved on finish; a complete partition is never rewritten. DuckDB views
  `gold.{table}` over partitions of **complete runs only** (hive on `run_id`); the `gold.runs` view
  lists every run in every status (audit log). Views exist for tables that have partitions; a
  locked DuckDB file logs a warning (Parquet is the source of truth; `refresh_views()` later).
- **As-of (no look-ahead):** every model function takes `as_of_gw` and uses only silver match rows
  with `gw <= as_of_gw`. Availability (`status`, `chance_of_playing_next_round`) and prices come from
  `silver.prices_daily` at the **last snapshot before the `target_gw` deadline**; if none exists
  (e.g. a reproduction run after the fact with no earlier snapshot), use the earliest snapshot and set
  `gold.runs.availability_note = 'after_deadline'`. A live run before the deadline uses the latest
  snapshot. `gold.runs.availability_snapshot` records the date used.
- **Determinism:** same silver + params + rules + team config + seed ⇒ byte-identical partitions
  (except `gold.runs.created_at`, `git_commit`). Every table sorted by its PK before writing.
- **No literals for tunables:** params from `config/params.yaml`, rules and scoring from
  `config/rules.yaml`, sims and horizon from `config/team.yaml`.

## 1. `run_id` and `inputs_hash`
- `run_id` = `{YYYYMMDDTHHMMSSZ}-{kind}-gw{target_gw:02d}[-t{team_id}]`. Same-second collision raises
  `GoldError`.
- `inputs_hash` = sha256 hex of canonical JSON (sorted keys, no whitespace) of
  `{"silver": {table: sha256 from silver/_manifest.json}, "params", "rules", "team" (team.yaml minus
  team_id/team_id_max), "as_of_gw", "target_gw", "n_sims", "seed", "team_id"}`. Default: every table
  in the manifest; `start_run(..., silver_tables=[...])` may narrow it. Only implementation:
  `fpl_intel.transform.gold.provenance.inputs_hash`.

## 2. `gold.runs` — PK `run_id` — producer: T3
| column | dtype | note |
|---|---|---|
| run_id | Utf8 | §1 |
| run_kind | Utf8 | `projection` or `decision` |
| team_id | Int32 nullable | null for `projection` |
| projection_run_id | Utf8 nullable | set for `decision` |
| as_of_gw, target_gw, gw_from, gw_to | Int32 | gw_to = min(gw_from + horizon_gws − 1, 38) |
| status | Utf8 | `running` (provisional row, replaced atomically), `complete`, `failed` |
| created_at | Datetime UTC | |
| model_versions | Utf8 | JSON module → version |
| model_role | Utf8 | `champion` / `challenger` |
| params_version | Utf8 | |
| rules_season | Utf8 | |
| inputs_hash | Utf8 | |
| silver_built_at | Datetime UTC | `silver/_manifest.json` |
| silver_bootstrap_run_ts | Utf8 | `bronze_run_ts` of `silver/teams.parquet` |
| availability_snapshot | Date nullable | §0 as-of rule (added v0.2) |
| availability_note | Utf8 nullable | null or `after_deadline` (added v0.2) |
| n_sims | Int32 | 0 when the run has no simulation |
| seed | Int64 | |
| haul_min_pts, blank_max_pts | Int32 | params `sim.haul_min_pts` (10), `sim.blank_max_pts` (2) |
| captain_threshold_basis | Utf8 | `player` (owner Q2) |
| git_commit | Utf8 nullable | |
| logged_at | Datetime UTC nullable | phase 4 |

Writer API (T3, `src/fpl_intel/transform/gold/`): `start_run(...) -> RunContext` (context manager),
`RunContext.write(table, df)`, `set_availability(snapshot, note=None)`, `finish()`, `fail()`;
`read_gold(table, run_id=None, team_id=None, kind=None)` = latest complete run matching the filters;
`sim_squad` needs `run_id` or `team_id`, `sim_hist` needs `run_id`, `team_id` or `kind`; a given
`run_id` must be complete (except table `runs`). A decision run requires `projection_run_id` of a
complete projection run with the same `target_gw`. Run ids are claimed with an exclusive `mkdir`.
**Single process:** gold runs are not safe to run concurrently in two processes (`start_run` sweeps
`_tmp` dirs not owned by this process); age-based sweep is a later follow-up. Steps registered in `transform/gold/registry.py`: `fpl_intel.models.pipeline:project(run)`,
`fpl_intel.sim.pipeline:sim_players(run)` (projection run), `fpl_intel.sim.pipeline:sim_squad(run)`
(decision run); a module may expose `MODEL_VERSIONS`.
**Make targets (v0.2):** `make project [GW=N]` = a projection run without sims (`n_sims = 0`).
`make sim [GW=N] [TEAM=a,b]` = a projection run **with** player sims (n_sims from config) followed by
one decision run per team (default team if none) linked to it. `--gw N` = target GW (as-of N−1);
default = silver `gameweeks.is_next`.

## 3. `gold.team_strength` — PK `(run_id, club_id)` — producer: T1
| column | dtype | note |
|---|---|---|
| club_id, as_of_gw | Int32 | |
| xg_for_season, xg_against_season | Float64 | per match, GW1..as_of_gw |
| xg_for_recent, xg_against_recent | Float64 | per match, GWs (as_of_gw − `recent_window_gws`, as_of_gw]; if a club has no match there, = season values |
| attack_index, defence_index | Float64 | blend (season 0.60 / recent 0.40) ÷ unweighted mean over clubs of the same blend |
| league_avg_goals | Float64 | **added v0.2**: unweighted mean over clubs of blended xG-for per match (same on every row) |
| matches_season, matches_recent | Int32 | `matches_recent = 0` flags the season fallback |
| model_version, inputs_hash | Utf8 | |
A club with no match at all, or a non-null `shrinkage` param, raises (not silently ignored).

## 4. `gold.fixture_rates` — PK `(run_id, fixture_id, club_id)` — producer: T1
Two rows per fixture with `gw_from <= gw <= gw_to`; unscheduled fixtures (gw null) excluded;
`gw_from > as_of_gw` enforced.
| column | dtype | note |
|---|---|---|
| fixture_id, gw, club_id, opponent_id | Int32 | |
| is_home | Boolean | |
| goals_for_rate | Float64 | `league_avg_goals` × attack(club) × defence(opp) × home/away factor (params) |
| goals_against_rate | Float64 | the opponent's `goals_for_rate` |
| cs_prob | Float64 | exp(−goals_against_rate) |
| model_version, inputs_hash | Utf8 | |
Reference (T1, live silver, as_of 12): GW13 mean abs error 2.08 %, max 4.5 %, 20/20 sides within 5 %.

## 5. `gold.projections` — PK `(run_id, player_id, fixture_id)` — producer: T2
One row per player per fixture in the horizon (double GW = two rows; blank GW = none).
| column | dtype | note |
|---|---|---|
| player_id, fixture_id, gw, club_id, opponent_id | Int32 | |
| position | Utf8 | `GKP`/`DEF`/`MID`/`FWD` |
| is_home | Boolean | |
| p_available | Float64 | from status + chance_of_playing; rule for GWs after the next one documented by T2 |
| p60, p1_59 | Float64 | **conditional on being available** |
| xmins | Float64 | `p_available × E[minutes | available]` |
| xg_per90, xa_per90 | Float64 | 50/50 season / last 6 |
| xg_share, xa_share | Float64 | `(x*_per90 × xmins/90) ÷ club blended x* per match`; not renormalised (remainder = rest of club) |
| exp_goals, exp_assists | Float64 | `xg_share × goals_for_rate`, `xa_share × goals_for_rate × assist rate` |
| saves_per90, bonus_per90, dc_prob, yellow_prob, red_prob | Float64 | rates the simulator needs (v0.2); `dc_prob` = P(DC threshold hit) per 90 |
| yellow_cards_season | Int32 | for the 5-yellow ban (v0.2) |
| pts_appearance, pts_goals, pts_assists, pts_clean_sheet, pts_goals_conceded, pts_saves, pts_dc, pts_bonus, pts_cards | Float64 | expected points; CS needs 60+ min; goals conceded only while on the pitch |
| xpts | Float64 | = sum of `pts_*` (tested to 1e-9) |
| set_piece_mult | Float64 | 1.0 when no adjustment |
| model_version, inputs_hash | Utf8 | |

## 6. `gold.sim_player` — PK `(run_id, player_id, gw_from, gw_to)` — producer: T4 (projection run)
Single-GW rows (`gw_from = gw_to`, a double GW sums both fixtures) plus one horizon row (omitted when
the horizon is a single GW). Quantiles and haul/blank use floor(points) (fractional expected bonus
is dropped there; the mean keeps it). Simulated:
every player with a projection row and `p_available > 0`. `mean Float64`; `p10, p50, p90 Float64`
(integer points, quantile method `inverted_cdf`); `haul_pct, blank_pct Float64` (player's own score);
`p_appear Float64` = P(minutes > 0 in at least one fixture in the window); `n_sims Int32`.

## 7. `gold.sim_hist` — PK `(run_id, subject_type, subject_id, basis, gw_from, gw_to, bin)` — T4
`subject_type` `player` (projection run) or `squad` (decision run); `subject_id Utf8` (player id or
`{team_id}:{plan_id}`); `basis` `player`, `captain` (= 2 × player points), `xi`; `bin Int32`, half-open
`[bin, bin+1)`, `lo = bin`, `hi = bin + 1` (T4 adds the `lo == bin`, `hi == bin + 1` and count-sum checks), negative bins allowed; `count Int32`, summing to `n_sims`
per (subject, basis, gw_from, gw_to).

## 8. `gold.sim_squad` — PK `(run_id, team_id, plan_id, gw_from, gw_to)` — producer: T4 (decision run)
Phase 2: `plan_id = 'hold'` only. Squad = silver `my_squad` for the team (latest picks; the picks GW is
recorded via `entries.last_picks_gw`). Best valid XI per GW by expected points; captain = highest
xpts, vice = second; **autosubs and vice-captain fallback simulated** (as FPL scores). Columns:
`xi_mean, xi_p10, xi_p50, xi_p90 Float64` (renamed v0.2); `delta_vs_hold_mean, beats_hold_pct,
worse_than_hold_pct Float64 nullable` (null for hold); `hit_cost Int32` (0); `net_after_hits_mean
Float64`. T5 also reports the XI mean without autosubs against the ~58 reference.

## 9. Simulation rules (T4)
- `n_sims`, `seed` from `config/team.yaml: sim`. **Keyed random streams** for common random numbers:
  team goals from `default_rng([seed, fixture_id])`, player draws from
  `default_rng([seed, fixture_id, player_id])` (or equivalent `SeedSequence`), so adding a player or a
  plan never shifts another draw.
- Availability drawn once per GW (a double is missed entirely); minutes per fixture from p60/p1_59.
- Team goals ~ Poisson(`goals_for_rate`). **v0.2.2:** each player's goals ~ Binomial(team goals,
  share × minutes/90) drawn from the player's own keyed stream — marginally correct and the team
  total is right in expectation, but players are conditionally independent, so in one sim teammates'
  goals can exceed the team total (accepted cost of keyed independence; squad variance for
  same-club pairs is slightly overstated; revisit in phase 3). Assist rate = league assists ÷ team
  goals incl. own goals, measured at run time by `models.player_points.attack.assist_rate` up to
  `as_of_gw` (no params key); assister by xA share likewise.
- Clean sheet from simulated goals against == 0 (not an independent draw); goals conceded counted for
  a player with probability minutes/90 per goal.
- Saves ~ Poisson, DC ~ Bernoulli(`dc_prob`), bonus = expected value per minute (PLAN); T4 checks
  against the reference haul/blank %. Yellows → 5-yellow ban per `rules.yaml cards`; reds ignored in
  phase 2 unless `rules.yaml` defines a red ban.
- Gate: same seed ⇒ identical output; 5,000 sims in reasonable time (target < 60 s; T4 reports).

## 10. Params added in phase 2 (chat-model values, `version` stays 0)
`sim.haul_min_pts: 10`, `sim.blank_max_pts: 2` (T3). No `sim.assist_rate` (measured at run time). Any other key a
task needs is added with the chat-model value and reported. Values never change without a backtest.
**Challenger noted (phase 4):** venue-specific league averages instead of one average × 1.07/0.93
(T1: GW13 mean error 1.0 % vs 2.1 %). Not adopted; needs a backtest.

## 11. Changelog
- **v0.2.2 (2026-12-03)** — T4a (QA PASS): keyed streams are domain-tagged `SeedSequence`s (team
  `[seed,1,fixture]`, player `[seed,2,fixture,player]`, availability `[seed,3,gw,player]`);
  conditionally independent goal allocation (above); assist rate measured at run time; no horizon row
  for a one-GW horizon; floor(points) for quantiles. Scoring layout: the simulator will read
  `rules.yaml scoring` + `scoring_thresholds` as written by T2b (reconciled at T2b merge).
- **v0.2.1 (2026-12-03)** — T3b (QA PASS): views over complete runs only, `gold.runs` view unfiltered;
  `read_gold` team/kind filters and rules; `set_availability`; registry steps `project`,
  `sim_players`, `sim_squad`; decision-run link rules; exclusive run claim; single-process rule;
  a failed decision run does not stop other teams (exit 1); stale `running` rows are not auto-failed;
  availability is not in `inputs_hash` (derived from hashed silver, recorded in `gold.runs`).
- **v0.2 (2026-12-03)** — quant-researcher sign-off with changes (T1) and T3 resolutions: projection vs
  decision run split for sims; `make sim` creates both; as-of availability from `prices_daily` +
  `availability_snapshot`/`availability_note`; `league_avg_goals` in `team_strength`; window and
  league-mean definitions; projection rates for the sim; `sim_player` quantile/p_appear; `sim_hist`
  bins; `sim_squad` autosubs, `xi_*` rename; keyed RNG streams; `*_pct` are fractions; nullable
  hold-comparison columns; `silver_bootstrap_run_ts` source; hash table selection.
- **v0.1 (2026-12-03)** — first draft.
