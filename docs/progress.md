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
