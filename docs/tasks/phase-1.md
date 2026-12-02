# Phase 1 — Data foundations: task plan

Source: `docs/phases.md` (Phase 1). Contracts: `docs/contracts/bronze.md`, `docs/contracts/silver.md`.
All tasks are owned by **backend-engineer** and reviewed by **qa-reviewer** before merge.

Environment note: `make` (ezwinports 4.4.1) is installed but not on the PATH of the current shells.
Prefix commands with
`export PATH="/c/Users/Cosmin/AppData/Local/Microsoft/WinGet/Packages/ezwinports.make_Microsoft.Winget.Source_8wekyb3d8bbwe/bin:$PATH"`.
The PostToolUse hook (`make test-fast`) reports "make: command not found" until Claude Code is restarted
from a shell that has make on PATH. Ignore that message and run the tests yourself.

```
T1 bronze core + fixtures ──► T2 fpl_api ingest ─────────────────────┐
                          └─► T3 silver core (teams, gw, players,    │
                                fixtures, prices_daily, build, duckdb)│
                                   ├─► T4 player_gw + team_gw          │
                                   └─► T5 my_entry_gw, my_squad, top100│
                                                    T6 gate e2e test ◄─┘
```

## T1 — HTTP client, bronze writer/reader, recorded fixtures
- **Owner:** backend-engineer · **Depends on:** none
- **Files:** `src/fpl_intel/paths.py`, `src/fpl_intel/ingest/http.py`, `src/fpl_intel/ingest/bronze.py`,
  `config/sources.yaml`, `tests/fixtures/fpl/record_fixtures.py`, `tests/fixtures/fpl/api/**`,
  `tests/conftest.py` (`fpl_mock_transport` fixture), `tests/ingest/test_http.py`, `tests/ingest/test_bronze.py`.
- **Acceptance:**
  - Throttle: N requests through a fake clock take at least (N-1)/rate seconds (injected sleep/clock, no real waiting).
  - Retry: 503, 503, 200 → success after 2 back-offs; 429 honours Retry-After; 5 failures → `FetchError`.
  - Only GET; the User-Agent comes from config; timeout set.
  - BronzeRun writes exact bytes, refuses overwrite (`FileExistsError`), writes the manifest with a correct sha256,
    and writes the manifest with `complete=false` when the block raises.
  - `list_runs` / `latest_file` / `all_files` / `latest_files_glob` ignore runs without a manifest and order by run_ts.
  - Recorded fixtures exist as specified in the bronze contract §7 (trimmed, names scrubbed), and
    `fpl_mock_transport` serves them by URL path (404 for unknown paths).

## T2 — `ingest/fpl_api.py` + `make ingest` / `make ingest-daily`
- **Owner:** backend-engineer · **Depends on:** T1
- **Files:** `src/fpl_intel/ingest/fpl_api.py`, `Makefile` (ingest, ingest-daily targets), `tests/ingest/test_fpl_api.py`.
- **Acceptance:**
  - `ingest("full", client=<mock>)` against the recorded fixtures writes the full layout of bronze contract §3:
    every element-summary for bootstrap elements, picks for every gw in history, top-N picks and transfers, live for current gw.
  - `ingest("daily")` writes only bootstrap-static + fixtures.
  - The gw folder comes from `is_current`; run_ts format is correct; a second run creates a new directory and leaves the first untouched.
  - One element-summary 404 → recorded in `errors`, `complete=false`, other files still written.
    Bootstrap failure → aborts, manifest `complete=false`.
  - Team id from `config/team.yaml`; top_n and league from `config/sources.yaml`.
  - No network in tests. `make ingest` runs the CLI.

## T3 — Silver core: build framework, DuckDB, teams/gameweeks/players/fixtures/prices_daily
- **Owner:** backend-engineer · **Depends on:** T1 (fixtures and reader)
- **Files:** `pyproject.toml`/`uv.lock` (`uv add "pandera[polars]"`), `src/fpl_intel/transform/build.py`,
  `transform/schemas.py`, `transform/silver/{__init__,teams,gameweeks,players,fixtures,prices_daily}.py`,
  stub modules `transform/silver/{player_gw,team_gw,my_entry_gw,my_squad,top100_picks}.py` whose `build` raises
  `NotImplementedError` and which the registry **skips while unimplemented** (so T4/T5 only fill in their own modules and
  never touch the registry), `Makefile` build target, `tests/transform/test_silver_core.py`, `tests/transform/test_determinism.py`.
- **Acceptance:**
  - Tables match the silver contract (names, dtypes, column order, PK sort).
  - Validation fails loudly in tests: 19 teams, a duplicate player_id, a null player id, a GW with 11 fixtures
    where a team plays 3 times, a missing required API field → `SilverValidationError`.
  - Blank/double GW (e.g. 9 fixtures, no team > 2) passes and is logged.
  - prices_daily: two bootstrap snapshots on different dates → 2 rows per player; two on the same date → latest wins.
  - Parquet in `data/silver/`, DuckDB `silver.*` tables queryable; `_manifest.json` fingerprints.
  - Determinism: building twice gives identical fingerprints.

## T4 — Silver `player_gw` + `team_gw`
- **Owner:** backend-engineer · **Depends on:** T3 · **Parallel with:** T5
- **Files:** `transform/silver/player_gw.py`, `transform/silver/team_gw.py`, schemas in `transform/schemas.py`
  (add, don't restructure), `tests/transform/test_player_gw.py`, `tests/transform/test_team_gw.py`.
- **Acceptance:** contract checks; team_id derived from the fixture (test with a player who changed club,
  synthetic); a duplicate (player, fixture) fails; team_gw has 2 rows per finished fixture, xgc = opponent xg,
  goals from fixtures; a double GW gives two player rows with the same gw.

## T5 — Silver `my_entry_gw`, `my_squad`, `top100_picks`
- **Owner:** backend-engineer · **Depends on:** T3 · **Parallel with:** T4. `my_squad` uses `player_gw` for initial
  purchase prices: if T4 hasn't merged, read the element-summary bronze directly through a small helper, or build the
  T5 branch on top of the merged T4.
- **Files:** `transform/silver/{my_entry_gw,my_squad,top100_picks}.py`, schemas, tests.
- **Acceptance:**
  - Sell-price table tests: purchase 50 / now 53 → 51; 50/54 → 52; 50/55 → 52; 50/48 → 48; 50/50 → 50; share read from rules.yaml.
  - Purchase price from the latest non-Free-Hit transfer; initial-squad fallback; a Free Hit GW as the latest picks → previous squad.
  - my_squad checks (15, 2/5/5/3, ≤3/club, one C/VC) and their failure tests.
  - top100: 15 per entry, top_n entries, one captain, no name columns; union across runs, later run wins per gw.

## T6 — Gate: end-to-end offline replay + live run
- **Owner:** backend-engineer (test), ops-runner (live run), qa-reviewer (gate review) · **Depends on:** T2, T4, T5
- **Files:** `tests/test_e2e_phase1.py`.
- **Acceptance:** with `FPL_DATA_DIR=tmp_path` and the mock transport: `ingest("full")` → `build_silver()` → all
  validations pass → `build_silver()` again → identical fingerprints for all 10 tables. Then ops-runner runs
  `make ingest && make build` against the live API twice-built and reports row counts, validation and fingerprints.

## Gate (from `docs/phases.md`)
1. `make ingest && make build` runs end-to-end (live); a test replays recorded sample responses offline (T6).
2. Validation passes: 20 teams, 10 fixtures per GW, no null player ids, one row per player per match.
3. Rebuilding silver from bronze twice gives identical tables (row counts + hash).
