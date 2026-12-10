# BL-001 — Backlog dashboard (owner request, outside the phase plan)

Owner request 2026-12-10: "an interactive dashboard to watch the backlog of what we've built and what's
left; I should be able to add items, and they must land in the md files." Owner asked for
backend-engineer to build it. Contract: `docs/contracts/backlog.md` (read it fully first).

Independent of phase 3: touches no phase-3 file (`optimise/`, `analysis/`, `transform/gold/`, `report/`
templates, `config/`), so it can run in parallel with phase-3 tasks.

## Task (one session, backend-engineer)
Files to add:
- `src/fpl_intel/backlog/{__init__,model,sources,items,summary}.py` (contract §1–§5).
- `app/pages/4_Backlog.py` (contract §6). Owner exception: backend-engineer writes this page, following
  the style of the existing pages (`app/pages/1_My_squad.py`); frontend-engineer may restyle later.
- `tests/backlog/` with small synthetic Markdown fixtures in `tests/fixtures/backlog/` (copy them to
  `tmp_path` before any write test), plus a page smoke test in `tests/app/` using
  `streamlit.testing.v1.AppTest` against a temp docs root (look at `tests/app/test_pages.py`).

Files not to touch: anything under `docs/` (tests must never write the real docs), `config/`,
`.claude/`, phase-3 modules. The page needs a docs-root override for tests: env var
`FPL_DOCS_ROOT` (default `REPO_ROOT / "docs"`); add a `docs_root()` helper next to the existing path
helpers in `src/fpl_intel/paths.py` if that is the cleanest place.

## Acceptance tests
1. **Parsers on the real docs (read-only smoke):** the expectations in contract §5 (phases 1–2 done,
   3 in-progress, 4–5 not-started; phase-3 tasks planned; phase-1 T1 done on 2026-12-02; phase-2 T2 done
   via T2a…T2f; ≥ 16 items in `docs/backlog.md`; 0 warnings for phases/tasks). Copy the real docs
   tree to `tmp_path` first so the test cannot modify it.
2. **Parsers on fixtures:** heading variants from contract §3 (`T2b/T2c merged`, `T3 and T1 merged`,
   `T0b merged … — T0 complete`, `GATE passed` / `GATE ACCEPTED` / `GATE reached`, `GW13` not a task id,
   the fenced template block ignored, owner extracted from `(backend-engineer)` and `(quant-researcher)
   — after T2, T1`).
3. **Round trip:** contract §4.3, including the real `docs/backlog.md` (copied) and CRLF / no trailing
   newline / unknown key / empty description fixtures.
4. **Writes:** `add_item` appends `BL-017` style next id with status `proposed` and injected `today`;
   only the tail changes. `update_item` changes only that block. Stale hash → `BacklogConflictError`
   and file unchanged. Failed `os.replace` leaves the original intact. Invalid enum / duplicate id →
   `BacklogFormatError` with the line number. Description with a `###` line rejected.
5. **Page smoke:** AppTest renders the page on a temp docs copy without exceptions; submitting the
   Add form writes one new item to the temp `backlog.md`; editing one status and saving updates it.
6. `make test` and `make lint` green. No new dependency.

## Done means
Commit on your worktree branch; report: branch name, commits, files, test counts, a screenshot-free
description of the page sections, any contract gap you found (proposed change, don't deviate silently).

## Status
- 2026-12-10: spec + contract v0.1 written; delegated to backend-engineer.
- 2026-12-10: first session hit the turn limit (work committed); QA BLOCK on a time-bound smoke test;
  contract v0.1.1; fix-up merged on top; QA PASS; merged to main as 037ee5b. Done.
