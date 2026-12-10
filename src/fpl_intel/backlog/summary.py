"""Derived status and DataFrame helpers for the page (contract §5)."""

from __future__ import annotations

import re
from datetime import datetime
from pathlib import Path

import polars as pl

from fpl_intel.backlog.items import read_backlog, read_items, update_item
from fpl_intel.backlog.model import (
    Board,
    ItemStatus,
    Phase,
    PhaseStatus,
    ProgressEntry,
    Task,
    TaskStatus,
)
from fpl_intel.backlog.sources import (
    parse_phases,
    parse_progress,
    parse_research,
    parse_tasks,
)

_SUFFIX = re.compile(r"^([A-Z]{1,2}\d+)[a-z]$")


def _base(task_id: str) -> str | None:
    m = _SUFFIX.match(task_id)
    return m.group(1) if m else None


def _is_sub(candidate: str, task_id: str) -> bool:
    return candidate == task_id or _base(candidate) == task_id


def _latest_gate(progress: list[ProgressEntry], phase: int) -> ProgressEntry | None:
    gates = [e for e in progress if e.phase == phase and e.gate]
    if not gates:
        return None
    # Newest date wins; progress.md is newest-first so the first of equals is the latest.
    return max(gates, key=lambda e: e.date)


def derive_tasks(
    tasks: list[Task], progress: list[ProgressEntry], phases: list[Phase]
) -> list[Task]:
    gates = {p.number: _latest_gate(progress, p.number) for p in phases}
    out = [t.model_copy() for t in tasks]
    known = {(t.phase, t.id) for t in out}
    # Sub-ids merged in progress but absent from the task file become extra rows.
    for e in progress:
        if not e.merged or e.phase is None:
            continue
        for tid in e.task_ids:
            base = _base(tid)
            if base and (e.phase, tid) not in known and (e.phase, base) in known:
                out.append(Task(phase=e.phase, id=tid, title=e.title))
                known.add((e.phase, tid))
    for t in out:
        hits = [
            e
            for e in progress
            if e.merged and e.phase == t.phase and any(_is_sub(i, t.id) for i in e.task_ids)
        ]
        if hits:
            latest = max(hits, key=lambda e: e.date)
            t.status, t.merged_on, t.evidence = TaskStatus.DONE, latest.date, latest.title
            continue
        gate = gates.get(t.phase)
        if gate and gate.gate in ("passed", "accepted"):
            t.status, t.evidence = TaskStatus.DONE, "phase gate passed"
    return sorted(out, key=lambda t: (t.phase, t.id))


def derive_phases(phases: list[Phase], progress: list[ProgressEntry]) -> list[Phase]:
    out = []
    for p in phases:
        p = p.model_copy()
        gate = _latest_gate(progress, p.number)
        if gate and gate.gate in ("passed", "accepted"):
            p.status, p.gate_date = PhaseStatus.DONE, gate.date
        elif gate:
            p.status = PhaseStatus.GATE_REACHED
        elif any(e.phase == p.number for e in progress):
            p.status = PhaseStatus.IN_PROGRESS
        out.append(p)
    return out


def load_board(docs_root: Path) -> Board:
    docs_root = Path(docs_root)
    phases, w1 = parse_phases(docs_root)
    tasks, w2 = parse_tasks(docs_root)
    progress, w3 = parse_progress(docs_root)
    research, w4 = parse_research(docs_root)
    parsed, sha = read_backlog(docs_root)
    return Board(
        phases=derive_phases(phases, progress),
        tasks=derive_tasks(tasks, progress, phases),
        progress=progress,
        research=research,
        items=parsed.items,
        backlog_sha256=sha,
        loaded_at=datetime.now(),
        warnings=[*w1, *w2, *w3, *w4, *parsed.warnings],
    )


def tasks_df(board: Board) -> pl.DataFrame:
    return pl.DataFrame(
        {
            "phase": [t.phase for t in board.tasks],
            "id": [t.id for t in board.tasks],
            "title": [t.title for t in board.tasks],
            "owner": [t.owner for t in board.tasks],
            "status": [t.status.value for t in board.tasks],
            "merged_on": [t.merged_on for t in board.tasks],
        },
        schema={
            "phase": pl.Int64,
            "id": pl.String,
            "title": pl.String,
            "owner": pl.String,
            "status": pl.String,
            "merged_on": pl.Date,
        },
    )


def items_df(board: Board) -> pl.DataFrame:
    return pl.DataFrame(
        {
            "id": [i.id for i in board.items],
            "title": [i.title for i in board.items],
            "status": [i.status.value for i in board.items],
            "type": [i.type.value for i in board.items],
            "priority": [i.priority.value for i in board.items],
            "phase": [i.phase for i in board.items],
            "owner": [i.owner for i in board.items],
            "added": [i.added for i in board.items],
            "source": [i.source for i in board.items],
        },
        schema={
            "id": pl.String,
            "title": pl.String,
            "status": pl.String,
            "type": pl.String,
            "priority": pl.String,
            "phase": pl.String,
            "owner": pl.String,
            "added": pl.Date,
            "source": pl.String,
        },
    )


def progress_df(board: Board) -> pl.DataFrame:
    return pl.DataFrame(
        {
            "date": [e.date for e in board.progress],
            "scope": [e.scope for e in board.progress],
            "title": [e.title for e in board.progress],
        },
        schema={"date": pl.Date, "scope": pl.String, "title": pl.String},
    )


def phase_summary_df(board: Board) -> pl.DataFrame:
    rows = []
    for p in board.phases:
        ts = [t for t in board.tasks if t.phase == p.number]
        open_items = [
            i
            for i in board.items
            if i.phase == str(p.number) and i.status not in (ItemStatus.DONE, ItemStatus.DROPPED)
        ]
        rows.append(
            {
                "phase": p.number,
                "title": p.title,
                "status": p.status.value,
                "tasks_done": sum(t.status == TaskStatus.DONE for t in ts),
                "tasks_total": len(ts),
                "open_items": len(open_items),
            }
        )
    return pl.DataFrame(
        rows,
        schema={
            "phase": pl.Int64,
            "title": pl.String,
            "status": pl.String,
            "tasks_done": pl.Int64,
            "tasks_total": pl.Int64,
            "open_items": pl.Int64,
        },
    )


EDITABLE_COLUMNS = ("status", "priority", "phase", "owner")


def apply_item_edits(
    docs_root: Path, original: pl.DataFrame, edited: pl.DataFrame, expected_sha256: str
) -> list[str]:
    """Write the changed status/priority/phase/owner cells back, one `update_item` per row.

    Rows are matched on `id`. The first write uses the hash taken when the page loaded; later
    writes use the hash of our own previous write. Returns the ids updated.
    """
    before = {r["id"]: r for r in original.iter_rows(named=True)}
    sha = expected_sha256
    updated: list[str] = []
    for row in edited.iter_rows(named=True):
        old = before.get(row["id"])
        if old is None:
            continue
        changes = {c: row[c] for c in EDITABLE_COLUMNS if row[c] != old[c]}
        if not changes:
            continue
        update_item(docs_root, row["id"], expected_sha256=sha, **changes)
        sha = read_items(docs_root)[1]
        updated.append(row["id"])
    return updated
