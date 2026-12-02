# Progress log

Maintained by `tech-lead`. Newest entry first. One entry per task merged and one per gate reached.
For each gate, record the evidence (commands run, numbers, test counts) so the owner can check it
without re-running everything.

Template:

```
## YYYY-MM-DD — Phase N — <task or GATE>
- Branch / commits:
- Agent(s):
- What changed:
- Evidence: `make test` (N passed), backtest / validation numbers
- Open issues / next step:
```

---

## 2026-12-02 — Phase 1 — T3b merged (per-table silver schemas)
- Branch / commits: `worktree-agent-aa671429c7a4dfadf` (9b84e35, 0373b7e, 5d6a6dc, 219fe9b) → merged to
  main as f04b56a.
- Agent(s): backend-engineer (build), qa-reviewer (BLOCK, BLOCK, PASS).
- What changed: each `silver/{table}.py` declares `COLS`/`PK`/`CHECKS`; `schemas.py` keeps only shared
  machinery; `build.py` keeps only the registry order; stubs detected dynamically; `bronze_*.py`
  helper extension point in `tests/transform/conftest.py`; built table with empty COLS/PK fails;
  dependency rule (`NotImplementedError` guard) documented and tested; `teams.strength` null test.
- Evidence: `make test` 104 passed on main after merge; `make lint` green. QA built the same bronze on
  main and the branch: five core tables byte-identical (fingerprints now pinned in a test). QA's scratch
  fill-in of `player_gw` with a real module + extra bronze helper: 0 failures (was 3 before the fix).
- Blocks were about parallel-readiness: hard-coded stub list and "only five tables built" assertions
  in shared tests, and the shared bronze writer. All fixed.
- Next: T4, T5 and T2b in parallel with QA's file rules (see `docs/tasks/phase-1.md`).

## 2026-12-02 — Phase 1 — T3 merged (silver core: build, DuckDB, 5 tables)
- Branch / commits: `worktree-agent-a99f884f940daadd6` (4abe699, 2bdd920 merge of main, 95ed27c) → merged
  to main as 09d3148.
- Agent(s): backend-engineer (build), qa-reviewer (PASS).
- What changed: `transform/build.py` (`SILVER_TABLES` registry, `build_silver()`, Parquet, DuckDB,
  `_manifest.json`, CLI), `transform/schemas.py` (`SilverValidationError`, pandera schemas),
  `transform/context.py`, silver `teams/gameweeks/players/fixtures/prices_daily` + 5 skipped stubs,
  Makefile `build`, `pandera[polars]` dependency.
- Evidence: `make test` 87 passed on main after merge; `make lint` green. QA ran `make build` on a temp
  bronze: teams 20, gameweeks 38, players 50, fixtures 380, prices_daily 50. Every T3 validation case
  raises `SilverValidationError`; determinism (double build, rebuild from scratch) identical. Aborted
  gw-00 run verified harmless in code: all reads go through `latest_file`/`all_files`.
- Open issues / next step: silver contract amendments needed (teams.`strength` nullable: null for all
  20 teams in the live API; ≤2-per-team check applies to every GW; `n_fixtures` from fixtures.json
  excluding unscheduled; total fixtures = n(n-1); `context.py` in file list). Non-blocking QA notes:
  silver write is not atomic (temp + rename); `test_null_player_id` match too loose; no explicit
  test that `strength` is null. T4 and T5 both append to `TABLE_COLS`/`PRIMARY_KEYS`/`TABLE_CHECKS`
  in `schemas.py` → small merge conflict risk if run in parallel.

## 2026-12-02 — Phase 1 — T2 merged (fpl_api ingest, make ingest / ingest-daily)
- Branch / commits: `worktree-agent-a18e1a34ab3813c4b` (e271db4) → merged to main as 6de7937.
- Agent(s): backend-engineer (build), qa-reviewer (PASS).
- What changed: `ingest/fpl_api.py` (`ingest(mode)`, CLI, `IngestAborted`), Makefile `ingest` +
  `ingest-daily`, `bronze_from_fixtures` in `tests/conftest.py`; T1 QA fixes (injectable wall clock for
  HTTP-date Retry-After, throttle upper bound, `__exit__` keeps the original exception).
- Evidence: `make test` 60 passed on main after merge; `make lint` green. QA: every T2 acceptance bullet
  exercised; GET-only/public host/no auth asserted; no live ingest run (that is T6).
- Open issues / next step: non-blocking QA notes: `_standings` can loop forever on `has_next: true`
  with empty results; `test_config_driven_ids` uses the default league id (doesn't prove config);
  CLI exit codes 1/2 and the default-client path are untested; malformed 200 bodies give raw
  tracebacks; exit code 2 on an incomplete run stops `make ingest && make build`. Contract v1.3 proposed
  (gw 00 for an aborted bootstrap + select by files never by gw; attempts=1 for non-2xx; client
  settings precedence; injected `now`; standings dedupe; CLI exit codes). T3 told to merge main and
  select bronze by file only.

## 2026-12-02 — Phase 1 — T1 merged (HTTP client, bronze writer/reader, recorded fixtures)
- Branch / commits: `worktree-agent-a4fa6febb6389d7e5` (a015139, 5bbede8) → merged to main as 63b1ff1.
- Agent(s): backend-engineer (build), qa-reviewer (PASS).
- What changed: `paths.py`, `config/sources.yaml`, `ingest/http.py` (`ThrottledClient`, `FetchError`),
  `ingest/bronze.py` (`BronzeRun`, readers), `tests/conftest.py` (`fpl_mock_transport`, `data_dir`),
  recorded GW13 fixtures (50 elements, 1.8 MB, names/region/private leagues scrubbed) + recorder script.
- Evidence: `make test` 33 passed on main after merge; `make lint` green. QA: every T1 acceptance bullet
  has an exercising test; private-league scrub verified in both commits (7 private redacted, 7 public kept).
- Open issues / next step: non-blocking QA notes — HTTP-date Retry-After uses real `time.time()` (untested);
  throttle test lacks an upper bound; private leagues' `admin_entry` ids remain in entry.json; a failing
  manifest write in `__exit__` can mask the original exception. Contract v1.2 to record: `get()` returns
  non-retryable responses (404) without raising, Retry-After = max(backoff, header), injectable `rng`,
  `paths.py` helpers. Next: T2 (fpl_api ingest) and T3 (silver core), both unblocked.

## 2026-12-02 — Phase 0 — Bootstrap
- Repo scaffold, CLAUDE.md, agents, commands, settings and hooks created. No model code.
- Next: `claude --agent tech-lead` → "Start phase 1 of docs/PLAN.md".
