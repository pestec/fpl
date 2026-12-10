# Contract: project backlog dashboard (v0.1)

Owner request 2026-12-10: an interactive dashboard showing what has been built and what is left, and
letting the owner add backlog items that land in the Markdown docs. Task spec: `docs/tasks/BL-dashboard.md`.

## 0. Principles
- **Markdown is the source of truth.** The dashboard has no database. It parses the docs on every load
  and writes back to exactly **one** file: `docs/backlog.md`.
- **Everything else is read-only** for the dashboard: `docs/phases.md`, `docs/tasks/phase-*.md`,
  `docs/progress.md`, `docs/research/backlog.md`. Status of planned work is *derived* from them, never
  stored twice.
- **Lossless writes.** Parsing then serialising an unchanged `docs/backlog.md` gives the same bytes.
  An edit changes only the lines of the item edited (or appends one item). Hand edits by the owner or
  tech-lead elsewhere in the file are preserved.
- **No silent clobber.** A write re-reads the file and refuses (`BacklogConflictError`) if its sha256
  differs from the hash taken when the page was loaded. Atomic write: temp file in the same directory
  + `os.replace`. UTF-8, `\n` line endings preserved as found.
- Docs root is an argument everywhere (default `fpl_intel.paths.REPO_ROOT / "docs"`), so tests run
  on temp copies and never touch the real docs.
- Stdlib + Pydantic + Polars + Streamlit only. No new dependency.

## 1. Module layout
`src/fpl_intel/backlog/`
| File | Contents |
|---|---|
| `__init__.py` | re-exports the public API below |
| `model.py` | Pydantic models + enums (§2) |
| `sources.py` | read-only parsers for phases / tasks / progress / research (§3) |
| `items.py` | `docs/backlog.md` parser + writer (§4) |
| `summary.py` | `load_board(docs_root) -> Board` and DataFrame helpers for the page (§5) |

UI: `app/pages/4_Backlog.py` (§6). Tests: `tests/backlog/`, `tests/app/` (page smoke test).

## 2. Models (`model.py`)
Enums (string values exactly as written):
- `PhaseStatus`: `not-started`, `in-progress`, `gate-reached`, `done`
- `TaskStatus`: `planned`, `done`
- `ItemStatus`: `proposed`, `planned`, `in-progress`, `done`, `dropped`
- `ItemType`: `feature`, `bug`, `tech-debt`, `research`, `design`, `ops`, `decision`
- `Priority`: `P1`, `P2`, `P3`

```
Phase:        number:int (1..), title:str, weeks:str|None, status:PhaseStatus,
              scope:list[str], gate:list[str], owners:str|None,
              gate_date:date|None            # date of the GATE passed/ACCEPTED entry
Task:         phase:int, id:str ("T3b", "F1", "O1", "P0", "R1", "C2"), title:str,
              owner:str|None, status:TaskStatus, merged_on:date|None,
              evidence:str|None              # progress heading that proved it, or "phase gate passed"
ProgressEntry: date:date, scope:str ("Phase 2", "Design", "Owner decisions", ...),
              phase:int|None, title:str, task_ids:list[str], merged:bool, gate:str|None
              # gate ∈ {"passed","accepted","reached"} or None
ResearchItem: rank:int|None, id:str|None ("RB-002" or None for "—"), hypothesis:str,
              effort:str, status:str
BacklogItem:  id:str (BL-\d{3}), title:str, status:ItemStatus, type:ItemType,
              priority:Priority, phase:str ("1".."9" or "unscheduled"), owner:str,
              added:date, source:str|None, description:str  # free Markdown, may be ""
Board:        phases, tasks, progress, research, items, backlog_sha256:str, loaded_at:datetime
```
Titles keep their Markdown backticks as written (the page renders them).

## 3. Read-only sources (`sources.py`)
All parsers are tolerant: an unrecognised heading or line is skipped, never an exception. Each
returns `(records, warnings: list[str])`; the page shows warnings in an expander.

**3.1 `parse_phases(docs_root)`** — `docs/phases.md`.
- Phase heading: `^## Phase (\d+) — (.+?)(?: \((.+)\))?$` → number, title, weeks (text inside the
  trailing parentheses, e.g. `≈ weeks 1–2`; may be `after GW19`).
- Within a phase: bullets under the `**Scope**` line → `scope`; bullets under `**Gate**` → `gate`;
  `**Owners:** …` line → `owners`. Continuation lines (indented) join their bullet with a space.
- Status is set in `summary.py` (§5), not here.

**3.2 `parse_tasks(docs_root)`** — every `docs/tasks/phase-(\d+).md`.
- Task heading: `^## ([A-Z]{1,2}\d+[a-z]?) — (.+)$`. Owner = text of the **last** `(...)` group in the
  title if it names one of: `backend-engineer`, `quant-researcher`, `frontend-engineer`,
  `qa-reviewer`, `ops-runner`, `data-scout`, `tech-lead`, `owner` (match the first such word inside
  it); that group is removed from the title, and so is a trailing ` — after …` / ` — parallel …` clause.
  Headings such as `## Gate …`, `## Status`, `## Owner questions …` don't match and are skipped.
- `docs/tasks/D1-design.md` and other non-`phase-N` files are ignored.

**3.3 `parse_progress(docs_root)`** — `docs/progress.md`, headings only (bodies are not parsed).
- `^## (\d{4}-\d{2}-\d{2}) — (.+?) — (.+)$` → date, scope, title. `phase` = N if scope is `Phase N`.
- `merged` = title contains the word `merged` or `complete` (case-insensitive).
- `task_ids` = all tokens `\b([A-Z]{1,2}\d+[a-z]?)\b` in the title (so `T2b/T2c merged`, `T3 and T1
  merged`, `T0b merged (silver per team) — T0 complete` all work). Exclude tokens that are GW
  references (`GW\d+`) — the regex already does, since `GW13` has two letters then digits: exclude
  explicitly any token starting with `GW`.
- `gate`: title contains `GATE` → `accepted` if it also contains `ACCEPTED`, `passed` if `passed`,
  else `reached`.
- Lines inside the fenced ```` ``` ```` template block at the top are skipped.

**3.4 `parse_research(docs_root)`** — the first Markdown table in `docs/research/backlog.md`,
columns by header name (`Rank`, `ID`, `Hypothesis`, `Effort`, `Status`); `—` → None. Missing file → `[]`.

## 4. `docs/backlog.md` (read **and write**, `items.py`)
**4.1 File format.** Free Markdown preamble, then a line `## Items`, then one block per item:

```
### BL-007 — Title in plain text
- status: proposed
- type: bug
- priority: P2
- phase: 3
- owner: quant-researcher
- added: 2026-12-10
- source: progress.md 2026-12-03 Phase 2 gate

Optional description, any Markdown except headings of level ≤ 3.
```
- Field lines are exactly `- key: value`, keys in the order above, directly under the heading.
  `source` is optional (omit the line when None). Unknown keys → warning, kept verbatim on write.
- An item block ends at the next `### ` heading, the next `## ` heading, or end of file.
- IDs are unique; the next ID is `max(existing) + 1`, zero-padded to 3 digits. IDs are never reused.
- Invalid enum value or duplicate ID → `BacklogFormatError` naming the line number (loud, like silver
  validation; the owner fixes the file by hand). Missing file → the page offers to create it with the
  preamble in §4.4.

**4.2 Public API**
```
read_items(docs_root) -> (list[BacklogItem], sha256:str)
add_item(docs_root, *, title, type, priority, phase, owner, description="", source=None,
         expected_sha256:str, today:date|None=None) -> BacklogItem   # status = proposed, appended at end
update_item(docs_root, item_id, *, expected_sha256:str, **changes) -> BacklogItem
         # changes ⊂ {status, type, priority, phase, owner, title, description}
render_item(item) -> str                                            # the §4.1 block
```
Validation on write: title 3–120 chars, one line, no `#` at start; description has no line starting
with `#`, `##` or `###` (reject, don't rewrite); owner ∈ the agent list in §3.2 or `owner`.
`today` is injectable (tests). Both writers return the new sha via `read_items` afterwards if needed.

**4.3 Invariants (tests)**
- Round trip: `serialise(parse(text)) == text` for the real `docs/backlog.md` and for fixtures with
  CRLF endings, a trailing blank line, no trailing newline, unknown keys and an empty description.
- `update_item` changes only that item's lines; `add_item` changes only the tail of the file.
- Stale hash → `BacklogConflictError`, file unchanged.
- A failure during write leaves the original file intact (simulate by patching `os.replace`).

**4.4 Preamble** for a newly created file: the preamble of the current `docs/backlog.md` (copy it as
a module constant; a test asserts they match).

## 5. Derived status (`summary.py`)
`load_board(docs_root) -> Board` calls the parsers, then:
- **Task status:** `done` if any progress entry with `merged=True` and the same `phase` lists the task
  id **or** a sub-id (`T2` is done by `T2a`…`T2f`; `T0` by `T0a`… or `T0 complete`). `merged_on` =
  latest such date. Else, if the phase gate is `passed`/`accepted`, `done` with evidence
  `"phase gate passed"`. Else `planned`. Sub-ids found in progress but not in the task file are
  **added** as extra `Task` rows (title = the progress title) so the page shows them.
- **Phase status:** gate `passed`/`accepted` → `done`; `reached` (latest gate entry) → `gate-reached`;
  any progress entry for the phase → `in-progress`; else `not-started`.
- `tasks_df(board)`, `items_df(board)`, `progress_df(board)`, `phase_summary_df(board)`
  (phase, title, status, tasks_done, tasks_total, open_items) as Polars frames for the page.

Expected on the real docs (smoke test over a tmp copy of the **real** `docs/`). Assert only facts
that stay true as phases progress (v0.1.1, QA finding: the real docs move while a branch is open):
phases 1–5 found; phases 1 and 2 `done`; phase-1 T1 `done` merged 2026-12-02; phase-2 T2 `done` via
T2a…T2f; all phase-3 ids (O1, P0, R1, R2, T1, T2, T3a, T3b, T4, T5, T6, T7, T8a, T9, T10) present;
**every task is `done` iff a merged progress entry (or a passed gate) proves it, else `planned`**
(check the rule, not a frozen list); ≥ 16 backlog items; 0 parser warnings on phases/tasks.
Don't assert the status of phases 3–5.

## 6. Page `app/pages/4_Backlog.py`
Read on every rerun (the docs are small; no cache, or a cache keyed by file mtimes). Sections:
1. **Header metrics:** phases done / total; tasks done / total; open items (status not done/dropped);
   last progress entry date + title.
2. **Phases:** one row/card per phase: status badge, `tasks_done/tasks_total` progress bar, weeks,
   expander with scope and gate bullets.
3. **Tasks:** table (phase, id, title, owner, status, merged_on) with filters by phase and status.
4. **Backlog items** (`docs/backlog.md`): filters (status, type, phase, priority); `st.data_editor`
   where only `status`, `priority`, `phase`, `owner` are editable (select boxes from the enums) and a
   **Save changes** button that calls `update_item` per changed row with the hash from load; an
   **Add item** form (title, type, priority, phase, owner, description, source) calling `add_item`.
   After a write: success message with the item id and file path, then rerun. On
   `BacklogConflictError`: an error asking to reload, nothing written.
5. **Research backlog:** read-only table from `docs/research/backlog.md`.
6. **Activity:** last 15 progress headings (date, scope, title).
7. Expander **Parser warnings**.

Caption on the page: "Items you add land in `docs/backlog.md` as `proposed`. tech-lead triages them
into a phase task plan; nothing here changes code or your FPL account."
The page performs no network calls and writes nothing except `docs/backlog.md`.

## 7. Workflow hook-up (docs, tech-lead)
- tech-lead reads `docs/backlog.md` at every phase plan: `proposed` items are triaged to `planned`
  (with a phase), `dropped`, or kept; when a task for an item merges, its status becomes `done` and the
  progress entry names the BL id.
