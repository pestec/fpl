# Contract — Bronze layer (FPL API)

Owner: backend-engineer · Phase 1 · Status: **v1.4 (2026-12-03)** — see §8 changelog (v1.4 = multi-team; it overrides §3–§5 where they differ)
Consumers: `transform/silver/*`, gate tests, ops-runner.

## 1. Settings: `config/sources.yaml` (new, created in T1)
```yaml
fpl:
  base_url: "https://fantasy.premierleague.com/api"
  user_agent: "fpl-intel/0.1 (personal research)"   # generic, no personal details
  max_requests_per_second: 2.0
  timeout_seconds: 20
  max_retries: 5            # TOTAL attempts incl. the first; retry on 429, 5xx, timeouts, connection errors
  backoff_base_seconds: 1.0 # sleep = base * 2**attempt (+ jitter <= 0.25 s); with Retry-After: max(backoff, Retry-After)
  top100_league_id: 314     # overall league
  top_n: 100
```
Code reads these. Nothing is hard-coded in modules except defaults that are used only when a key is missing (and that fails loudly instead).

## 2. Data root
`src/fpl_intel/paths.py` holds every path and config lookup:
`REPO_ROOT`, `CONFIG_DIR`, `data_dir()`, `bronze_dir()`, `silver_dir()`, `duckdb_path()`, and
`load_source_settings(source="fpl") -> dict`, which reads that section of `config/sources.yaml` and
fails loudly if it is missing. Use these; don't rebuild paths or re-read the YAML elsewhere.
`fpl_intel.paths.data_dir()` returns `Path(os.environ.get("FPL_DATA_DIR", "<repo>/data"))`.
Every reader and writer resolves paths through it so tests can point at `tmp_path`.
- bronze root: `data_dir()/bronze`
- silver root: `data_dir()/silver`
- DuckDB file: `data_dir()/fpl.duckdb`

## 3. Layout (append-only)
One ingest **run** = one new directory. CLAUDE.md's `{source}/{gw}/{timestamp}` with the timestamp
as a directory, because one run fetches many endpoints:

```
data/bronze/fpl/{gw:02d}/{run_ts}/
  manifest.json                         # written LAST
  bootstrap-static.json
  fixtures.json
  element-summary/{player_id}.json      # every element in bootstrap (full mode)
  event-live/{gw}.json                  # current gw (full mode)
  entry/{team_id}/entry.json
  entry/{team_id}/history.json
  entry/{team_id}/transfers.json
  entry/{team_id}/picks/{gw}.json       # every gw in history.current
  top100/standings/{page}.json          # leagues-classic/{league}/standings/?page_standings={page}
  top100/picks/{entry_id}.json          # entry/{entry_id}/event/{gw}/picks/
  top100/transfers/{entry_id}.json      # entry/{entry_id}/transfers/
```
- `gw` = the bootstrap event with `is_current == true`; `0` before GW1. Zero-padded, 2 digits.
  **`00` is also where an aborted run goes when bootstrap itself failed** (no gw is known): its manifest
  has `complete: false` and an empty `files` list. Readers therefore **select by file**
  (`latest_file`, `all_files`, `latest_files_glob`), never by gw folder, `max(gw)` or position in
  `list_runs()`, and take the current gw from bootstrap `is_current`.
- `run_ts` = UTC start time of the run, format `%Y%m%dT%H%M%SZ` (for example `20261202T070000Z`).
  Two runs started in the same second collide and the second raises `FileExistsError` (append-only,
  by design). Schedulers must never start two runs in the same second.
- Files hold the **exact response bytes** (`response.content`). No re-serialisation, no pretty-printing.
- Files are opened with mode `"xb"`. Writing an existing path raises; nothing ever deletes or
  rewrites anything under `data/bronze/`.

### Modes
| mode | endpoints | make target |
|---|---|---|
| `daily` | bootstrap-static, fixtures | `make ingest-daily` |
| `full` | everything above | `make ingest` |

## 4. `manifest.json`
```json
{
  "schema_version": 1,
  "source": "fpl",
  "mode": "full",
  "run_ts": "20261202T070000Z",
  "gw": 13,
  "team_id": 312597,
  "started_at": "2026-12-02T07:00:00Z",
  "finished_at": "2026-12-02T07:07:12Z",
  "complete": true,
  "files": [
    {"path": "bootstrap-static.json", "url": "https://.../bootstrap-static/", "status": 200,
     "bytes": 1534000, "sha256": "...", "fetched_at": "2026-12-02T07:00:01Z"}
  ],
  "errors": [{"url": "...", "error": "HTTP 404", "attempts": 5}]
}
```
- If the `with` block raises, the manifest is still written with `complete: false` and one extra
  error entry `{"url": "", "error": "<ExcType>: <message>", "attempts": 0}`; then the exception re-raises.
- `complete` is `false` if `errors` is non-empty. A run without `manifest.json` is incomplete
  (crashed) and **readers ignore it**.
- `path` is relative to the run directory, with forward slashes.

## 5. Python API
`src/fpl_intel/ingest/http.py`
- `class ThrottledClient(settings=None, *, transport=None, sleep=time.sleep, clock=time.monotonic,
  rng=None)` wraps `httpx.Client`: `get(url) -> httpx.Response`; enforces `max_requests_per_second`
  (min interval between request starts), retries with exponential back-off on 429/5xx/timeout/connect
  errors, raises `FetchError(url, attempts, reason)` after `max_retries` attempts in total
  (5 → 1 try + 4 retries, 4 back-offs). GET only. `settings` defaults to
  `load_source_settings("fpl")`. `transport` (for `httpx.MockTransport`), `sleep` and `clock` are
  injectable so tests don't wait; `rng` (`random.Random`) is injectable so back-off jitter is seeded
  in tests.
- **Non-retryable responses are returned, not raised.** `get()` returns any response that is not
  429 or 5xx (2xx, 3xx, 404, other 4xx). `FetchError` is raised only when retries are exhausted.
  **Callers must check `response.status_code`:** a non-2xx response is recorded with
  `BronzeRun.record_error(url, "HTTP <code>", attempts)` and is **not** written as a bronze file.
- **Retry-After:** on a retryable response with a `Retry-After` header (seconds or HTTP-date), the
  sleep is `max(backoff, retry_after)`: the server's wait is honoured and never undercuts the
  exponential floor.

`src/fpl_intel/ingest/bronze.py`
- `class BronzeRun(source, gw, run_ts, mode, team_id)`: context manager. `write(rel_path, response)`
  saves bytes and records the manifest entry; `record_error(url, error, attempts)`. On exit writes
  `manifest.json` (also on exception, with `complete=false`, then re-raises).
- `list_runs(source="fpl") -> list[RunInfo]`: runs with a manifest, sorted by `run_ts` ascending.
  `RunInfo` has `gw: int, run_ts: str, mode: str, complete: bool, path: Path, files: set[str]`.
- `latest_file(rel_path, source="fpl") -> tuple[RunInfo, Path] | None`: newest run whose manifest
  lists `rel_path`.
- `all_files(rel_path, source="fpl") -> list[tuple[RunInfo, Path]]`: every run that has it, ascending.
- `latest_files_glob(pattern, source="fpl") -> dict[str, tuple[RunInfo, Path]]`: for patterns
  such as `element-summary/*.json`, newest copy of each distinct relative path.

`src/fpl_intel/ingest/fpl_api.py`
- `ingest(mode: Literal["daily","full"], client=None, now=None) -> Path` returns the run directory.
  Raises `IngestAborted` (after writing the manifest) when bootstrap or fixtures fail.
  - **Settings:** if a `client` is passed, its `client.settings` (e.g. `top_n`, `top100_league_id`)
    take precedence; otherwise a `ThrottledClient` is built from `load_source_settings("fpl")` and
    closed at the end. Team id always from `config/team.yaml`.
  - **`now`** (UTC `datetime`) sets `run_ts`; when injected it also drives `started_at`,
    `fetched_at` and `finished_at` (deterministic tests).
  - **Errors:** a non-2xx response → `record_error(url, "HTTP <code>", 1)` (exactly one request was
    made); retry exhaustion → `record_error(url, reason, FetchError.attempts)`. Neither is written.
  - **Malformed bodies:** a 2xx body that is not valid JSON, or lacks a key the ingest needs to
    continue (`events`, `elements`, `history.current`, `standings.results`, ...), is recorded with
    `record_error(url, "malformed: <ExcType>: <message>", 1)` and **not** written. For bootstrap or
    fixtures this aborts (`IngestAborted`, manifest `complete: false`; for bootstrap under gw `00`).
    Elsewhere the run continues and skips only the fetches that depend on that body. No raw
    traceback escapes the CLI for these cases.
  - **Standings:** fetch `?page_standings=N` from 1 while `has_next` is true and fewer than `top_n`
    distinct entries are collected. Entries are de-duplicated by entry id (a live league can shift
    between pages), so `top100/picks` may hold slightly fewer than `top_n` entries. Stop also when a
    page adds no new entry, and never fetch more than `ceil(top_n / 50) + 2` pages. Raw pages are
    stored unmodified.
- CLI: `uv run python -m fpl_intel.ingest.fpl_api --mode full|daily`. **Exit codes:** `0` complete;
  `2` incomplete (manifest written, `errors` non-empty); `1` aborted (`IngestAborted`); `3` any other
  unexpected exception. `make ingest && make build` therefore stops on an incomplete run on purpose:
  inspect `errors` first, then run `make build` by hand if the run is usable.
- Order: bootstrap → fixtures → (full) entry/history/transfers/picks → event-live → standings →
  top100 picks/transfers → element-summaries (the long one last, so a failure there leaves the
  rest saved). One failed element-summary is recorded in `errors` and the run continues; a failed
  bootstrap or fixtures fetch aborts the run.

## 6. Invariants (tested)
1. No file under `data/bronze/` is ever overwritten (test: second write to same path raises).
2. Manifest sha256 equals sha256 of the file bytes.
3. Readers skip runs without a manifest.
4. Re-reading bronze never needs the network.
5. No POST, no auth headers, no cookies. Only the endpoints listed above.

## 7. Recorded fixtures (offline tests)
`tests/fixtures/fpl/api/` mirrors the URL path after `/api/`, for example
`bootstrap-static.json`, `fixtures.json`, `element-summary/1.json`, `entry/312597/entry.json`,
`entry/312597/history.json`, `entry/312597/transfers.json`, `entry/312597/event/13/picks.json`,
`leagues-classic/314/standings/page-1.json`, `event/13/live.json`.
- **URL → fixture file:** take the path after `/api/`, strip the trailing slash, append `.json`.
  Exceptions: `entry/{id}/` (the entry itself) → `entry/{id}/entry.json`;
  `leagues-classic/{league}/standings/?page_standings=N` → `leagues-classic/{league}/standings/page-N.json`.
  Any other query string → 404.
- Recorded once from the live API (GW13, Dec 2026) by `tests/fixtures/fpl/record_fixtures.py`
  (not collected by pytest; network, run manually).
- Trimmed: bootstrap `elements` cut to the team 312597 squad, the players in the recorded top-N
  picks and at least one player per club. element-summary/live only for those. `teams`,
  `events` and `fixtures` are **not** trimmed (the 20-team and 10-per-GW checks need them).
- Top-N trimmed to 3 entries (tests set `top_n=3`). Standings `has_next=false`.
- Personal details scrubbed to `"REDACTED"`, wherever these keys appear: `player_name`,
  `player_first_name`, `player_last_name`, `entry_name`. In `entry/{id}/entry.json` also the top-level
  team `name` and the region fields `player_region_name`, `player_region_iso_code_short`,
  `player_region_iso_code_long` (`player_region_id` → `0`), and for every private league in
  `leagues.classic[]` and `leagues.h2h[]` (`league_type == "x"`) its `name` and a non-null
  `short_name` (→ `"REDACTED"`) and its `admin_entry` (→ `0`). Public/system leagues (`league_type == "s"`, e.g. overall league 314, club and
  country leagues) keep their names. Never scrub `name` elsewhere: in
  bootstrap it is a club or event name.
- `tests/conftest.py` provides `fpl_mock_transport` (serves the fixtures by URL path) and
  a `data_dir` fixture (monkeypatches `FPL_DATA_DIR` to `tmp_path`) — both in **T1**.
- `bronze_from_fixtures(tmp_path)` (builds a full bronze run under `FPL_DATA_DIR=tmp_path` by calling
  `ingest("full")` with the mock transport) is added in **T2**, because it needs `fpl_api.ingest()`.

## 8. Changelog
- **v1.1 (2026-12-02)** — answers to backend-engineer's T1 questions: `max_retries` = total attempts;
  manifest error entry for an exception inside the block; `entry/{id}/entry.json` fixture path and the
  URL → file mapping; wider scrubbing (team name, region fields, private league names in
  entry.json); `bronze_from_fixtures` moved to T2.
- **v1.2 (2026-12-02)** — records T1 decisions approved by qa-reviewer: `get()` returns non-retryable
  responses (callers check `status_code`, non-2xx → `record_error`, not written); Retry-After sleep
  = `max(backoff, retry_after)`; injectable `rng` (and `clock`) on `ThrottledClient`; `paths.py`
  helpers (`bronze_dir`, `silver_dir`, `duckdb_path`, `load_source_settings`).
- **v1.3 (2026-12-02)** — from the T2 QA review, owner-approved: gw `00` for an aborted bootstrap and
  the select-by-file rule; same-second runs collide; `attempts=1` for non-2xx; supplied client
  settings take precedence; injected `now` drives all timestamps; malformed-body handling; standings
  de-duplication and page cap; CLI exit codes 0/2/1/3; private leagues' `admin_entry` scrubbed to 0.
- **v1.4 (2026-12-03)** — phase 2 T0a, multi-team (`docs/design/multi-team-plan.md` §4–§5), QA PASS:
  - **Team id resolver** `fpl_intel.paths.team_id(cli=None)`: `--team` > env `FPL_TEAM_ID` >
    `config/team.yaml: team_id`; positive int ≤ `config/team.yaml: team_id_max` (100000000); blank =
    unset; an invalid higher-priority value raises (never falls through). `parse_team_ids("a,b")`
    de-duplicates keeping order; empty items raise. All ids validated before any request.
  - **Manifest `schema_version: 2`**: adds `team_ids: [int]`; `team_id` kept = `team_ids[0]` (or null).
    Readers treat a v1 manifest as `team_ids = [team_id]` (or `[]` if null); `RunInfo.team_ids`.
  - **Modes**: `full` = bootstrap + shared data + default team + `--team` ids; new `team` = bootstrap +
    `entry/{id}/…` only (no fixtures, no shared data); `daily` takes no teams (`--team` is an error).
    `bootstrap-static` is always fetched (it gives the gw folder).
  - **Unknown team**: HTTP 404 on `entry/{id}/` → `errors` entry `HTTP 404`, that team's other
    endpoints skipped, nothing stored for it, `complete: false`, CLI exit 2 naming the team on stderr.
    Other failures on `entry/{id}/` (5xx, timeout) do not skip the team.
  - **Helpers**: `team_files()`; `teams_in_bronze()` = ids with a stored `entry/{id}/history.json`,
    ascending.
  - **Make**: `make ingest [TEAM=a,b]`, `make ingest-team TEAM=a,b`.
  - **Fixtures**: fictional second team `tests/fixtures/fpl/api/entry/99000001/` (generator
    `tests/fixtures/fpl/make_synthetic_team.py`); no personal fields.
