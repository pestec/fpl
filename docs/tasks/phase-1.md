# Phase 1 — Data foundations: task plan

Source: `docs/phases.md` (Phase 1). Contracts: `docs/contracts/bronze.md`, `docs/contracts/silver.md`.
All tasks are owned by **backend-engineer** and reviewed by **qa-reviewer** before merge.

Environment note: `make` is on PATH (Claude Code restarted 2026-12-02). The PostToolUse hook runs
`uv run pytest -q -x -m "not slow"` after every Edit/Write; a failure there is a real test failure.

```
T1 bronze core ─► T2 ingest ─────────────────────────────► T2b ingest hardening + atomic silver ─┐
             └──► T3 silver core ─► T3b per-table schemas ─┬► T4 player_gw + team_gw             ├► T6 gate
                                                           └► T5 my_entry_gw, my_squad, top100 ──┘
```
Order (owner, 2026-12-02): contracts → T3b → **T4, T5 and T2b in parallel** → T6 → phase 1 gate.
Every task branches from `main` and is merged into `main` after a qa-reviewer PASS.
Status: T1, T2, T3, T3b merged.

**Rules for the parallel tasks T4, T5, T2b (from the T3b QA review):**
1. Edit only your own `silver/{table}.py` modules and your own new test files. Never edit
   `schemas.py`, `context.py`, `tests/transform/conftest.py`, `test_schema_registry.py`,
   `test_silver_core.py`, the five core silver modules, or `build.py` (T2b only: `_write` and the
   manifest step; the registry and build loop stay). If a shared edit seems unavoidable, stop and ask.
2. Follow the template in `silver/player_gw.py`: real `COLS`, `PK`, `CHECKS`. A built table with empty
   `COLS`/`PK` fails the build.
3. A builder that reads another table starts with
   `if "x" not in ctx.tables: raise NotImplementedError("silver.<me> needs x")`.
4. Extra bronze for tests goes in your own `tests/transform/bronze_<name>.py` exposing `write(run)`,
   with distinct names and bronze paths; absolute imports only; `write_run` defaults unchanged.
5. The five core fingerprints stay identical. No new dependencies (F1 owns `pyproject.toml`/`uv.lock`).
6. Offline tests, seeded randomness, `@pytest.mark.slow` on long ones.
7. Whichever of T4/T5 merges second merges `main` first and proves the combined build (`my_squad`
   with the real `player_gw`) passes before its review.

**Parallel frontend track (owner, 2026-12-02):** F1 (Streamlit skeleton) runs alongside the backend
tasks, is owned by **frontend-engineer** and never blocks T4, T5, T2b or T6. It has no file overlap
with them; if a merge conflict appears, the backend task merges first and F1 rebases onto main.

## T1 — HTTP client, bronze writer/reader, recorded fixtures
- **Owner:** backend-engineer · **Depends on:** none
- **Files:** `src/fpl_intel/paths.py`, `src/fpl_intel/ingest/http.py`, `src/fpl_intel/ingest/bronze.py`,
  `config/sources.yaml`, `tests/fixtures/fpl/record_fixtures.py`, `tests/fixtures/fpl/api/**`,
  `tests/conftest.py` (`fpl_mock_transport` fixture), `tests/ingest/test_http.py`, `tests/ingest/test_bronze.py`.
- **Acceptance:**
  - Throttle: N requests through a fake clock take at least (N-1)/rate seconds (injected sleep/clock, no real waiting).
  - Retry: 503, 503, 200 → success after 2 back-offs; 429 honours Retry-After; 5 failures → `FetchError`
    (`max_retries` = total attempts, so exactly 5 requests are made).
  - Only GET; the User-Agent comes from config; timeout set.
  - BronzeRun writes exact bytes, refuses overwrite (`FileExistsError`), writes the manifest with a correct sha256,
    and writes the manifest with `complete=false` when the block raises.
  - `list_runs` / `latest_file` / `all_files` / `latest_files_glob` ignore runs without a manifest and order by run_ts.
  - Recorded fixtures exist as specified in the bronze contract §7 (trimmed, names scrubbed), and
    `fpl_mock_transport` serves them by URL path (404 for unknown paths).

## T2 — `ingest/fpl_api.py` + `make ingest` / `make ingest-daily`
- **Owner:** backend-engineer · **Depends on:** T1
- **Files:** `src/fpl_intel/ingest/fpl_api.py`, `Makefile` (ingest, ingest-daily targets), `tests/ingest/test_fpl_api.py`,
  `tests/conftest.py` (add `bronze_from_fixtures`, bronze contract §7).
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

## T3b — Per-table schema declarations (refactor) + `strength` null test
- **Owner:** backend-engineer · **Depends on:** T3 · **Blocks:** T4, T5, T2b
- **Files:** `transform/schemas.py`, `transform/build.py`, `transform/silver/*.py` (all ten modules),
  `tests/transform/*`.
- **Goal:** silver contract v1.1 §0/§1. Each `silver/{table}.py` declares `COLS`, `PK` and optional
  `CHECKS` next to `build(ctx)`; `schemas.py` keeps only shared machinery (no per-table entries);
  `build.py` collects them from the registered modules. After this, adding a table edits only its
  own module and its own tests. Pure refactor: no output change.
- **Acceptance:**
  - Fingerprints of all five core tables are identical before and after (record them on main first
    and assert them in a test).
  - `schemas.py` and `build.py` contain no per-table column/key entries (only the registry order).
  - The five stubs stay skipped; a test registers a fake table module and builds it without touching
    `schemas.py` or `build.py`.
  - A module missing `COLS` or `PK` fails loudly at build time, naming the module.
  - **New test:** `teams.strength` is null for all 20 teams built from the recorded fixtures; the
    column is declared nullable while the key stays required (missing key → `SilverValidationError`).
  - `test_null_player_id` matches the specific schema failure on `player_id`.
  - All existing tests pass; `make test` and `make lint` green.

## T4 — Silver `player_gw` + `team_gw`
- **Owner:** backend-engineer · **Depends on:** T3b · **Parallel with:** T5, T2b
- **Files:** `transform/silver/player_gw.py`, `transform/silver/team_gw.py` (each with its own `COLS`/`PK`/`CHECKS`;
  no edits to `schemas.py` or `build.py`), `tests/transform/test_player_gw.py`, `tests/transform/test_team_gw.py`.
- **Acceptance:** contract checks; team_id derived from the fixture (test with a player who changed club,
  synthetic); a duplicate (player, fixture) fails; team_gw has 2 rows per finished fixture, xgc = opponent xg,
  goals from fixtures; a double GW gives two player rows with the same gw.

## T5 — Silver `my_entry_gw`, `my_squad`, `top100_picks`
- **Owner:** backend-engineer · **Depends on:** T3b · **Parallel with:** T4, T2b. `my_squad` uses `player_gw` for initial
  purchase prices: if T4 hasn't merged, read the element-summary bronze directly through a small helper, or build the
  T5 branch on top of the merged T4.
- **Files:** `transform/silver/{my_entry_gw,my_squad,top100_picks}.py` (each with its own `COLS`/`PK`/`CHECKS`;
  no edits to `schemas.py` or `build.py`), tests under `tests/transform/`.
- **Acceptance:**
  - Sell-price table tests: purchase 50 / now 53 → 51; 50/54 → 52; 50/55 → 52; 50/48 → 48; 50/50 → 50; share read from rules.yaml.
  - Purchase price from the latest non-Free-Hit transfer; initial-squad fallback; a Free Hit GW as the latest picks → previous squad.
  - my_squad checks (15, 2/5/5/3, ≤3/club, one C/VC) and their failure tests.
  - top100: 15 per entry, top_n entries, one captain, no name columns; union across runs, later run wins per gw.

## T2b — Ingest hardening + atomic silver writes
- **Owner:** backend-engineer · **Depends on:** T2, T3b · **Parallel with:** T4, T5
- **Files:** `ingest/fpl_api.py`, `tests/ingest/test_fpl_api.py`, `tests/fixtures/fpl/record_fixtures.py`,
  `tests/fixtures/fpl/api/entry/312597/entry.json`, `tests/ingest/test_bronze.py` (scrub test),
  `transform/build.py` (write step only), `tests/transform/test_atomic_write.py` (new).
  Do **not** edit `transform/silver/*`, `schemas.py` or `context.py` (T4/T5 are working there).
- **Acceptance (bronze contract v1.3, silver contract v1.1):**
  - Standings: `has_next: true` with an empty or all-duplicate page stops; never more than
    `ceil(top_n/50)+2` pages; tested.
  - Malformed bodies: non-JSON bootstrap 200 → `IngestAborted`, manifest under gw `00`,
    `complete=false`; non-JSON fixtures → abort; malformed `history.json` / standings → recorded as
    `malformed: ...`, not written, dependent fetches skipped, run continues; no raw traceback from the CLI.
  - CLI exit codes 0/2/1/3 each tested; the default-client path (no `client` passed) tested with
    `ThrottledClient` patched onto the mock transport, and the client is closed.
  - `test_config_driven_ids` uses a non-default league id and the mock handler asserts it in the URL.
  - Private leagues' `admin_entry` → `0` in `record_fixtures.py` and in the committed `entry.json`
    (apply the recorder's scrub function; no re-recording); test asserts it for every
    `league_type == "x"` league.
  - Atomic silver write per silver v1.1 §1: tmp dir + swap, leftover tmp/old dirs handled, one DuckDB
    transaction that also drops `silver.*` tables no longer produced. Tests: a failure injected during
    the Parquet write leaves the previous `data/silver/` and DuckDB tables intact; a stale DuckDB
    table is dropped; leftover `silver.tmp-*` is cleaned; fingerprints unchanged.

## F1 — Streamlit app skeleton (parallel frontend track)
- **Owner:** frontend-engineer · **Depends on:** T3 (merged) · **Parallel with:** T3b, T4, T5, T2b ·
  **Blocks:** nothing. Not part of the phase 1 gate.
- **Files (only these):** `app/**` (Streamlit entry `app/Home.py` + `app/pages/*`),
  `src/fpl_intel/report/data_access.py` (the **only** file under `src/` it may touch),
  `tests/app/**`, `tests/report/**`, `Makefile` (`app` target only), `pyproject.toml`/`uv.lock`
  (`uv add streamlit` and, if needed, one chart library; pulled forward from phase 3 by the owner).
  Not `transform/`, `ingest/`, `schemas.py`, `tests/transform/`, `tests/conftest.py`, `config/`, `docs/`.
- **Data access (`report/data_access.py`):**
  - The app reads data **only** through this module; pages never open Parquet, DuckDB or JSON.
  - Functions return Polars frames shaped as the silver contract (`docs/contracts/silver.md`) tables:
    `teams()`, `players()`, `fixtures()`, `gameweeks()`, `player_gw(player_id=None)`, `my_squad()`.
  - **Source per table:** read the silver Parquet under `silver_dir()` (`fpl_intel.paths`) when that
    table exists. Until phase 1 merges, a table that isn't built (`player_gw`, `my_squad`, ...) falls
    back to the recorded fixtures under `tests/fixtures/fpl/api/`, mapped to the silver columns it can
    fill. Columns it can't fill (e.g. `purchase_price`, `sell_price` before T5) are null, never
    guessed. Every function also reports its source (`silver` or `recorded fixtures (GW13)`), and the
    page shows it.
  - `FPL_APP_SOURCE=silver|fixtures|auto` (default `auto`, as above) forces a source; this lets tests
    and demos run without a silver build.
  - Read-only. No network, no writes, no imports from `fpl_intel.transform` or `fpl_intel.ingest`
    (only `fpl_intel.paths`). When T4/T5 land, only the source switch changes, not the pages.
- **Pages:**
  - **My squad:** team 312597's 15 players (id from `config/team.yaml`): position, club, price, XI/bench
    order, captain/vice, status/news; purchase and sell price columns shown as "pending (T5)" while
    null.
  - **Player explorer:** filters by position, club and price range; a sortable table of season stats
    from `players` (points, minutes, goals, assists, xG, xA, ICT, form, ownership...); selecting a
    player shows a per-match history chart from `player_gw` (points and xG/xA per gw, with minutes).
  - **Fixtures:** fixture list by gw with difficulty; filter by club and gw range; results where finished.
  - Display only what the data contains: filtering, sorting and charting are fine; no derived model
    numbers. Plain and fast; no external CDNs or trackers. The wording never implies the app acts on
    the FPL account.
- **`make app`:** `uv run streamlit run app/Home.py` (replaces the stub).
- **Acceptance:**
  - `data_access` tests: each function returns the contract columns/dtypes from the recorded fixtures;
    `auto` picks silver when a Parquet file exists (build one in `tmp_path`) and fixtures otherwise;
    missing values are null; source label correct; no network.
  - Page smoke tests with `streamlit.testing.v1.AppTest`: each page runs without exceptions on the
    recorded fixtures; filters change the row count; the player chart renders for a player with
    history; my squad shows 15 rows.
  - `make test` and `make lint` green. Report how to view it (`make app`, URL) and any silver
    contract gaps the pages hit.

## T6 — Gate: end-to-end offline replay + live run
- **Owner:** backend-engineer (test), ops-runner (live run), qa-reviewer (gate review) · **Depends on:** T2b, T4, T5
- **Files:** `tests/test_e2e_phase1.py`.
- **Acceptance:** with `FPL_DATA_DIR=tmp_path` and the mock transport: `ingest("full")` → `build_silver()` → all
  validations pass → `build_silver()` again → identical fingerprints for all 10 tables. Then ops-runner runs
  `make ingest && make build` against the live API twice-built and reports row counts, validation and fingerprints.

## Gate (from `docs/phases.md`)
1. `make ingest && make build` runs end-to-end (live); a test replays recorded sample responses offline (T6).
2. Validation passes: 20 teams, 10 fixtures per GW, no null player ids, one row per player per match.
3. Rebuilding silver from bronze twice gives identical tables (row counts + hash).
