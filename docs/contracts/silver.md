# Contract — Silver layer

Owner: backend-engineer · Phase 1 · Status: **v1.3 (2026-12-10)** — see §4 changelog
Consumers: phase 2 models (`models/`, `sim/`), phase 3 optimisers/analysis, grading.

## 0. General rules
- Built **only from bronze** (`docs/contracts/bronze.md`) by `src/fpl_intel/transform/`. No network.
- Output: `data/silver/{table}.parquet` **and** the DuckDB table `silver.{table}` in
  `data/fpl.duckdb` (`CREATE SCHEMA IF NOT EXISTS silver; CREATE OR REPLACE TABLE silver.x AS
  SELECT * FROM read_parquet(...)`). The whole silver layer is rebuilt every time (no incremental logic).
- Polars dtypes as listed. `Int32` ids, `Int32` money in **tenths of £m** (FPL native: 55 = £5.5m),
  `Float64` for xG-type stats (API strings like `"0.12"` are cast), `Datetime("us","UTC")` timestamps,
  `Boolean` flags, `Utf8` text. Positions are the strings `GKP|DEF|MID|FWD`.
- Rows sorted by the primary key before writing. Column order as listed.
- **Selection rule.** State tables use the latest bronze copy of a file (`latest_file`). History tables
  union across files as stated per table. Ties are impossible (`run_ts` is unique).
- `bronze_run_ts` (Utf8) records which bronze run a row came from.
- Validation with **pandera (polars backend)**; any failure raises `SilverValidationError` naming the
  table and check. Unknown extra API fields are ignored. **Every mapped API key is required, even for
  nullable columns:** a missing key raises (schema drift fails loudly), a `null` value is allowed only
  where the column is nullable. T4/T5 apply the same rule to element-summary, history and picks keys.
- **Each table declares its own schema.** `src/fpl_intel/transform/silver/{table}.py` exposes, next to
  `build(ctx)`, the module constants `COLS` (column name → dtype, nullable, API source, in output
  order), `PK` (list of key columns) and optionally `CHECKS` (table-level check functions).
  `transform/schemas.py` holds only the shared machinery (`SilverValidationError`, the column-spec
  type, `validate()`, reusable check helpers) and has **no per-table entries**. `build.py` collects
  `COLS`/`PK`/`CHECKS` from the registered modules. Adding a table never edits `schemas.py` or
  `build.py`; a module still raising `NotImplementedError` is skipped.
- Config: team id from `config/team.yaml`, sell-price rule from `config/rules.yaml`
  (`prices.sell_profit_share`), top-N from `config/sources.yaml`.

## 1. Build entry point
- `src/fpl_intel/transform/build.py`: `build_silver(data_dir=None) -> dict[str, TableFingerprint]`.
- Registry: `SILVER_TABLES: dict[str, Callable[[BronzeReader/ctx], pl.DataFrame]]` in build order:
  `teams, gameweeks, players, fixtures, prices_daily, player_gw, team_gw, my_entry_gw, my_squad, top100_picks`.
  Each builder lives in `src/fpl_intel/transform/silver/{table}.py` and exposes `build(ctx) -> pl.DataFrame`
  plus `COLS`, `PK`, `CHECKS` (§0). Builders that need other silver tables get them from
  `ctx.tables[name]` (built earlier in the same run).
- `src/fpl_intel/transform/context.py`: `BuildContext` (bronze readers, `latest_json(table, rel_path)`,
  `ctx.tables`) and `extract(table, records, extra)` (maps API records to `COLS`, enforcing the
  missing-key rule). Builders read bronze **only** through it.
- **Bronze selection is by file only** (`latest_file` / `all_files` / `latest_files_glob`). Never pick a
  run by its gw folder, `max(gw)` or position in `list_runs()`: an aborted ingest leaves a gw-`00` run
  with no files (bronze §3). The current gw comes from bootstrap `events[].is_current`.
- CLI: `uv run python -m fpl_intel.transform.build` → `make build`.
- `TableFingerprint = {rows: int, sha256: str, columns: list[str]}`; sha256 over `df.write_csv()`
  bytes of the sorted frame (deterministic, independent of parquet metadata).
- Writes `data/silver/_manifest.json`: `{"built_at": iso, "tables": {name: fingerprint}}`.
  `built_at` is the only non-deterministic field.
- **Atomic write.** All tables are built and validated in memory first; a validation failure writes
  nothing. Then: write every Parquet file and `_manifest.json` into a fresh sibling directory
  `data/silver.tmp-{run}/`; rename the current `data/silver/` to `data/silver.old-{run}/`, rename the
  tmp dir to `data/silver/`, then delete the old dir. DuckDB: all `silver.*` tables are replaced in
  **one transaction**, and `silver.*` tables the build no longer produces are dropped in the same
  transaction. A build starts by deleting leftover `silver.tmp-*` dirs; if `data/silver/` is missing
  but a `silver.old-*` exists, it is restored first. Readers never see a mix of two builds.

## 2. Tables

### `teams` — PK `team_id` — source: latest `bootstrap-static.json` → `teams`
| column | dtype | from |
|---|---|---|
| team_id | Int32 | id |
| code | Int32 | code |
| name | Utf8 | name |
| short_name | Utf8 | short_name |
| strength | Int32 **nullable** | strength (deprecated: `null` for all 20 teams in the live API; key still required) |
| strength_attack_home / strength_attack_away | Int32 | same |
| strength_defence_home / strength_defence_away | Int32 | same |
| strength_overall_home / strength_overall_away | Int32 | same |
| bronze_run_ts | Utf8 | |
**Checks:** exactly 20 rows; team_id unique and non-null; short_name unique.

### `gameweeks` — PK `gw` — source: latest bootstrap → `events`
`gw Int32 (id)`, `name Utf8`, `deadline_time Datetime UTC`, `finished Boolean`, `data_checked Boolean`,
`is_previous Boolean`, `is_current Boolean`, `is_next Boolean`, `n_fixtures Int32` (from silver
fixtures count; computed from the same latest `fixtures.json` inside the gameweeks builder, counting
fixtures whose `event` equals the gw; unscheduled fixtures, `event` null, count for no gw),
`total_players Int32` (bootstrap top-level `total_players`, same snapshot; the same value on every row;
the build raises if it is missing, not an int or < 1), `bronze_run_ts`.
**Checks:** 38 rows; at most one `is_current`, at most one `is_next`; `total_players` one value ≥ 1 on every row.

### `players` — PK `player_id` — source: latest bootstrap → `elements`
| column | dtype | note |
|---|---|---|
| player_id | Int32 | id, non-null |
| code | Int32 | |
| web_name, first_name, second_name | Utf8 | |
| team_id | Int32 | team (FK teams) |
| position | Utf8 | element_type 1..4 → GKP/DEF/MID/FWD, mapped via bootstrap `element_types[].singular_name_short` |
| now_cost | Int32 | tenths £m |
| cost_change_start, cost_change_event | Int32 | |
| status | Utf8 | a/d/i/s/u/n |
| chance_of_playing_this_round, chance_of_playing_next_round | Int32 | nullable |
| news | Utf8 | |
| news_added | Datetime UTC | nullable |
| selected_by_percent | Float64 | |
| form, points_per_game, ep_this, ep_next | Float64 | nullable for ep_* |
| total_points, minutes, starts | Int32 | |
| goals_scored, assists, clean_sheets, goals_conceded, own_goals, penalties_saved, penalties_missed, yellow_cards, red_cards, saves, bonus, bps | Int32 | season totals |
| expected_goals, expected_assists, expected_goal_involvements, expected_goals_conceded | Float64 | |
| defensive_contribution, clearances_blocks_interceptions, recoveries, tackles | Int32 | |
| influence, creativity, threat, ict_index | Float64 | |
| penalties_order, corners_and_indirect_freekicks_order, direct_freekicks_order | Int32 | nullable |
| transfers_in_event, transfers_out_event | Int32 | |
| bronze_run_ts | Utf8 | |
**Checks:** player_id unique, non-null; team_id ∈ teams; position ∈ {GKP,DEF,MID,FWD}; now_cost > 0.

### `fixtures` — PK `fixture_id` — source: latest `fixtures.json`
`fixture_id Int32 (id)`, `code Int32`, `gw Int32 (event, nullable = unscheduled)`,
`kickoff_time Datetime UTC (nullable)`, `team_h Int32`, `team_a Int32`, `team_h_score Int32 (nullable)`,
`team_a_score Int32 (nullable)`, `team_h_difficulty Int32`, `team_a_difficulty Int32`,
`started Boolean`, `finished Boolean`, `finished_provisional Boolean`, `bronze_run_ts`.
(The per-fixture `stats` array is not in silver; it is in bronze if needed later.)
**Checks:**
- n·(n−1) rows where n = rows in silver `teams` (= 380 for 20 teams); each ordered pair
  (team_h, team_a) exactly once; team_h ≠ team_a; both ∈ teams.
- **No team appears more than twice in any GW** (applies to every GW, including those with 10).
- **10 fixtures per GW**: a gw with ≠ 10 fixtures passes only under the rule above and is listed in
  the build log as `BLANK/DOUBLE`. Today all 38 GWs have 10. *(Owner-approved: strict "10 per GW"
  would fail the first blank GW of the season.)*
- finished ⇒ both scores non-null.

### `prices_daily` — PK `(snapshot_date, player_id)` — source: **every** bronze `bootstrap-static.json`
For each UTC date keep the **latest** snapshot of that date.
`snapshot_date Date`, `snapshot_ts Datetime UTC` (from run_ts), `player_id Int32`, `team_id Int32`,
`now_cost Int32`, `cost_change_event Int32`, `cost_change_start Int32`, `selected_by_percent Float64`,
`transfers_in_event Int32`, `transfers_out_event Int32`, `status Utf8`,
`chance_of_playing_next_round Int32 (nullable)`, `bronze_run_ts`.
**Checks:** PK unique; no null player_id.

### `player_gw` — PK `(player_id, fixture_id)` — source: latest `element-summary/{id}.json` per player → `history`
One row per player per match (double GWs give two rows with the same gw).
| column | dtype | from / rule |
|---|---|---|
| player_id | Int32 | element |
| fixture_id | Int32 | fixture |
| gw | Int32 | round |
| kickoff_time | Datetime UTC | |
| team_id | Int32 | **derived**: fixtures.team_h if was_home else fixtures.team_a (the player's club *at that match*, correct for mid-season moves) |
| opponent_team_id | Int32 | opponent_team |
| was_home | Boolean | |
| fixture_finished | Boolean | from silver fixtures. **player_gw includes unfinished (in-progress) matches**; consumers that fit or grade on completed matches must filter `fixture_finished` |
| minutes, starts, total_points | Int32 | |
| goals_scored, assists, clean_sheets, goals_conceded, own_goals, penalties_saved, penalties_missed, yellow_cards, red_cards, saves, bonus, bps | Int32 | |
| defensive_contribution, clearances_blocks_interceptions, recoveries, tackles | Int32 | |
| expected_goals, expected_assists, expected_goal_involvements, expected_goals_conceded | Float64 | |
| influence, creativity, threat, ict_index | Float64 | |
| value | Int32 | price at the match, tenths £m |
| selected, transfers_in, transfers_out, transfers_balance | Int32 | |
| bronze_run_ts | Utf8 | |
**Checks:** PK unique (one row per player per match); player_id/fixture_id non-null; fixture_id ∈
fixtures; opponent_team_id equals the other side of the fixture; minutes ∈ [0, 130];
xG-type columns ≥ 0.
**Missing input:** if bronze holds no `element-summary/*.json` at all, the build raises
`SilverValidationError` ("bronze input missing"); it is not skipped (only `NotImplementedError` skips).

### `team_gw` — PK `(team_id, fixture_id)` — derived from silver `player_gw` + `fixtures`, **finished fixtures only**
`team_id Int32`, `fixture_id Int32`, `gw Int32 (nullable)`, `kickoff_time Datetime UTC (nullable)`, `opponent_team_id Int32`,
`was_home Boolean`, `goals_for Int32` (fixture score), `goals_against Int32`,
`xg Float64` (sum of this team's players' `expected_goals` in that fixture),
`xgc Float64` (= opponent's `xg` in the same fixture), `xa Float64` (sum of expected_assists),
`n_players Int32` (players with minutes > 0).
**Checks:** exactly 2 rows per finished fixture; `xgc` equals opponent row's `xg`; goals match fixtures.
`gw`/`kickoff_time` are nullable only because `fixtures.gw` is (a finished fixture with no gw does not
happen in the live API); rows are kept so the 2-rows invariant holds, and GW-level consumers filter nulls.
This is the input for the phase 2 team-strength model ("per-fixture team xG/xGC summed from player
match histories").

### `my_entry_gw` — PK `(team_id, gw)` (v1.2) — source: latest `entry/{team_id}/history.json`
`team_id Int32`, `gw Int32 (event)`, `points Int32`, `total_points Int32`, `rank Int32 (nullable)`,
`overall_rank Int32`, `bank Int32` (tenths), `value Int32` (tenths, as reported by FPL),
`event_transfers Int32`, `event_transfers_cost Int32`, `points_on_bench Int32`,
`chip Utf8 (nullable)` (from `history.chips` where event = gw: `wildcard|freehit|bboost|3xc`), `bronze_run_ts`.
**Checks:** PK unique; gw ascending without gaps from the entry's `started_event`.

### `my_squad` — PK `(team_id, player_id)` (v1.2) — the squad as of the latest picks GW for `team.yaml: team_id`
Source: latest `entry/{team_id}/picks/{gw}.json` for the max gw; if that gw's `active_chip ==
"freehit"`, use the latest gw before it that is not a Free Hit (the squad reverts). Purchase prices from
`transfers.json` + `element-summary`.
| column | dtype | rule |
|---|---|---|
| team_id | Int32 | entry id |
| gw | Int32 | picks gw used |
| slot | Int32 | pick `position` 1..15 (1–11 XI, 12–15 bench order) |
| player_id | Int32 | |
| position | Utf8 | from silver players |
| club_id | Int32 | current club from silver players |
| is_captain, is_vice_captain | Boolean | |
| multiplier | Int32 | |
| purchase_price | Int32 | see rule below |
| purchase_gw | Int32 | |
| purchase_source | Utf8 | `transfer` or `initial` |
| now_cost | Int32 | silver players |
| sell_price | Int32 | `now_cost` if `now_cost <= purchase_price`, else `purchase_price + floor((now_cost - purchase_price) * sell_profit_share)` (integer tenths, so floor = round down to £0.1m) |
| bronze_run_ts | Utf8 | |
**Purchase price rule:** take the latest transfer (by `time`) with `element_in == player_id` and
`event <= gw`, **excluding transfers in Free Hit GWs**; purchase_price = `element_in_cost`,
purchase_gw = `event`, source `transfer`. If none, the player has been held since `started_event`:
purchase_price = the player's `value` in `player_gw` at the earliest row with `gw >= started_event`
(ties broken by `fixture_id`), purchase_gw = `started_event`, source `initial`. Free Hit GWs are
collected from `history.chips` **and** every stored picks file's `active_chip`. The current club
(`max_per_club` check, displayed club) comes from silver `players.team_id`, never `player_gw.team_id`
(which is the club at the match and differs for mid-season movers).
**Missing input:** `my_entry_gw`, `my_squad` and `top100_picks` raise `SilverValidationError`
("bronze input missing") when no full ingest run has stored their files; `my_squad` is skipped
(`NotImplementedError`) only while `player_gw` or `players` is not built.
**Checks:** 15 rows; positions 2/5/5/3 (from `rules.yaml squad.positions`); ≤ `max_per_club` per club;
exactly one captain and one vice; sell_price ≤ max(now_cost, purchase_price) and
sell_price ≥ min(now_cost, purchase_price). Report (don't assert) whether `sum(now_cost) + bank`
matches `my_entry_gw.value` for that gw. The public API doesn't expose FPL's own selling prices,
so this is the best available derivation.

### `top100_picks` — PK `(gw, entry_id, player_id)` — source: latest `top100/standings/*.json` + `top100/picks/{entry_id}.json` from the **same run**
`gw Int32` (picks `entry_history.event`), `entry_id Int32`, `overall_rank Int32` (standings `rank`),
`slot Int32`, `player_id Int32`, `multiplier Int32`, `is_captain Boolean`, `is_vice_captain Boolean`,
`active_chip Utf8 (nullable)`, `event_transfers Int32`, `event_transfers_cost Int32`, `bronze_run_ts`.
Keeps one gw per run. **Union** across full runs so history accumulates (if two runs have the same
gw, the later run wins for that gw). **No manager or team names in silver.**
**Checks:** 15 rows per (gw, entry_id); entries per gw = the number of distinct entry ids in that
run's stored standings pages, capped at `top_n` (from `sources.yaml`), so always ≤ `top_n` (bronze
v1.3 de-duplicates standings, so a run can hold fewer than `top_n`); exactly one captain per entry;
player_id ∈ players.

## 3. Determinism (gate)
`build_silver()` run twice on the same bronze gives identical `{rows, sha256}` for every table
(`tests/transform/test_determinism.py`). No `now()`, randomness or dict-order dependence inside builders.

## 4. Changelog
- **v1.3 (2026-12-10)** — phase 3 T7 (QA PASS): `gameweeks.total_players` so gold `price_watch`
  reads the manager count from silver (hashed via the manifest), not from bronze.
- **v1.1 (2026-12-02)** — from the T3 QA review, owner-approved: `teams.strength` nullable (null in the
  live API); per-table `COLS`/`PK`/`CHECKS` declared in each silver module, `schemas.py` keeps only
  shared machinery; `context.py` documented; select bronze by file only; missing-key rule spelled out;
  ≤2-per-team check on every GW; `n_fixtures` from `fixtures.json` excluding unscheduled; fixture total
  = n(n−1); atomic silver write (tmp dir + swap, one DuckDB transaction).
- **v1.1b (2026-12-02)** — from the T4/T5 reviews: `team_gw.gw`/`kickoff_time` nullable; `player_gw`
  includes unfinished matches (filter `fixture_finished`); missing element-summary / entry bronze
  raises; `my_squad` initial `purchase_gw = started_event`, Free Hit GWs from chips and every picks
  file, current club from `players.team_id`.
- **v1.2 (2026-12-03)** — phase 2 T0b, QA PASS (multi-team): `my_entry_gw` PK `(team_id, gw)`,
  `my_squad` PK `(team_id, player_id)`; `team_id` here = the FPL entry (clubs stay `teams.team_id` /
  `club_id`); every check runs per team. New `entries` — PK `team_id`: `team_id` Int32, `team_name`
  Utf8 (FPL team name only), `started_event` Int32, `last_picks_gw` Int32 (highest stored
  `entry/{id}/picks/{gw}.json`, a Free Hit GW counts), `bronze_run_ts` Utf8; no personal fields.
  The same team set in `entries`, `my_squad`, `my_entry_gw`. Teams built = every team with any file
  under `entry/{id}/` (`team_files()`) whose bronze is complete (`entry.json`, `history.json`,
  `transfers.json`, ≥ 1 picks file), plus the default team always; an incomplete non-default team is
  skipped with a warning on `fpl_intel.silver`; a missing/incomplete default team raises. Each team
  uses its own newest copy of each file. CLI `build [--team ID[,ID]]` asserts those teams are built
  (exit 1, nothing written), bad id exit 2; `build_silver(data_dir=None, teams=None)`.
  `report/data_access`: `my_squad(team_id=None)`, `my_entry_gw(team_id=None)`, `UnknownTeamError`.
- **v1.1c (2026-12-03)** — phase 2 T0c, QA PASS: `fixtures` expects `n_teams // 2` fixtures per GW
  (n from the `teams` table) instead of a literal 10; blank/double rule unchanged. The atomic silver
  swap keeps a pre-existing `silver/.gitkeep` (not part of the manifest or fingerprints). Per-team
  silver (PKs with `team_id`, `entries`) follows in v1.2 with T0b.
- **v1.1a (2026-12-02)** — `top100_picks` entry-count check follows bronze v1.3 standings
  de-duplication: entries per gw = distinct entry ids in the run's standings, capped at `top_n`.
