"""Parsers on synthetic fixtures (heading variants) and a read-only smoke over the real docs."""

from __future__ import annotations

import re
from datetime import date

from fpl_intel.backlog import (
    PhaseStatus,
    TaskStatus,
    load_board,
    parse_phases,
    parse_progress,
    parse_research,
    parse_tasks,
    phase_summary_df,
)


def test_phases_fixture(fx_docs):
    phases, warnings = parse_phases(fx_docs)
    assert warnings == []
    assert [p.number for p in phases] == [1, 2, 3]
    p1, p2, _ = phases
    assert p1.title == "Foundations" and p1.weeks == "≈ weeks 1–2"
    assert p1.scope == ["Ingest the thing with a long continuation line.", "Silver tables."]
    assert p1.owners == "backend-engineer (code), qa-reviewer (review)."
    assert p1.gate == ["It runs end to end."]
    assert p2.weeks == "after GW19"
    assert p2.gate == ["Reproduces GW13 numbers.", "Seeded."]


def test_tasks_fixture_owner_and_title(fx_docs):
    tasks, warnings = parse_tasks(fx_docs)
    assert warnings == []
    by = {(t.phase, t.id): t for t in tasks}
    # D1-design.md is not a phase-N file; Gate / Status / Owner questions are not tasks.
    assert set(by) == {(1, "T1"), (1, "T2"), (2, "T0"), (2, "T1"), (2, "T2"), (2, "C2"), (2, "T9")}
    assert by[(1, "T1")].owner is None
    assert by[(1, "T2")].owner == "backend-engineer" and by[(1, "T2")].title == "Ingest"
    t = by[(2, "T1")]
    assert (t.owner, t.title) == ("quant-researcher", "Team strength")  # " — after T2, T1" dropped
    assert by[(2, "T2")].title == "Points components"  # " — parallel with T1" dropped
    assert by[(2, "C2")].owner == "tech-lead"


def test_progress_fixture_heading_variants(fx_docs):
    entries, warnings = parse_progress(fx_docs)
    assert warnings == []
    by_title = {e.title: e for e in entries}
    # the fenced template block (Phase 9) is ignored
    assert all(e.phase != 9 for e in entries)
    e = by_title["T2b/T2c merged (points)"]
    assert e.task_ids == ["T2b", "T2c"] and e.merged and e.phase == 2
    e = by_title["T3 and T1 merged"]
    assert e.task_ids == ["T3", "T1"] and e.merged
    e = by_title["T0b merged (silver per team) — T0 complete"]
    assert e.task_ids == ["T0b", "T0"] and e.merged
    e = by_title["GW13 check merged"]
    assert e.task_ids == []  # GW13 is not a task id
    gates = {e.title: e.gate for e in entries if e.gate}
    assert gates == {
        "GATE reached (stopped for the owner)": "reached",
        "GATE passed": "passed",
        "GATE ACCEPTED by the owner": "accepted",
    }
    assert by_title["D1 merged"].phase is None
    assert any(
        e.date == date(2026, 12, 1) and e.title.startswith("Owner decisions") for e in entries
    )


def test_research_first_table_only(fx_docs):
    rows, warnings = parse_research(fx_docs)
    assert warnings == []
    assert [(r.rank, r.id, r.effort) for r in rows] == [(1, "RB-002", "S"), (2, None, "L")]


def test_research_missing_file(tmp_path):
    assert parse_research(tmp_path) == ([], [])


def test_board_derivation_fixture(fx_docs):
    board = load_board(fx_docs)
    status = {p.number: p.status for p in board.phases}
    assert status == {
        1: PhaseStatus.DONE,
        2: PhaseStatus.GATE_REACHED,
        3: PhaseStatus.DONE,
    }
    assert {p.number: p.gate_date for p in board.phases}[1] == date(2026, 12, 5)
    t = {(t.phase, t.id): t for t in board.tasks}
    assert t[(1, "T1")].merged_on == date(2026, 12, 4)
    assert t[(1, "T2")].status == TaskStatus.DONE and t[(1, "T2")].evidence == "phase gate passed"
    assert t[(2, "T2")].status == TaskStatus.DONE  # via T2b/T2c
    assert t[(2, "T0")].status == TaskStatus.DONE
    assert t[(2, "T1")].merged_on == date(2026, 12, 8)
    assert t[(2, "C2")].status == TaskStatus.PLANNED
    assert t[(2, "T9")].status == TaskStatus.PLANNED  # only mentioned in a body, never a heading
    # sub-ids merged but not in the task file appear as extra rows
    assert {"T2b", "T2c", "T0b"} <= {i for (p, i) in t if p == 2}
    summary = phase_summary_df(board)
    row = summary.filter(summary["phase"] == 2).row(0, named=True)
    assert (row["tasks_done"], row["tasks_total"]) == (6, 8)


def test_real_docs_smoke(real_docs):
    board = load_board(real_docs)
    status = {p.number: p.status for p in board.phases}
    headings = re.findall(
        r"^## Phase (\d+)", (real_docs / "phases.md").read_text(encoding="utf-8"), re.M
    )
    assert len(headings) >= 1
    assert [*status] == list(range(1, len(headings) + 1))
    assert status[1] == status[2] == PhaseStatus.DONE
    assert any(t.phase == 3 for t in board.tasks)
    # The rule itself, computed independently from the parsed progress entries.
    entries, _ = parse_progress(real_docs)
    gate_ok = {
        e.phase: True for e in entries if e.phase is not None and e.gate in ("passed", "accepted")
    }
    for t in board.tasks:
        merged_ids = {i for e in entries if e.merged and e.phase == t.phase for i in e.task_ids}
        named = any(i == t.id or re.fullmatch(re.escape(t.id) + r"[a-z]+", i) for i in merged_ids)
        expected = TaskStatus.DONE if named or gate_ok.get(t.phase) else TaskStatus.PLANNED
        assert t.status == expected, (t.phase, t.id)
    t1 = next(t for t in board.tasks if t.phase == 1 and t.id == "T1")
    assert t1.status == TaskStatus.DONE and t1.merged_on == date(2026, 12, 2)
    t2 = next(t for t in board.tasks if t.phase == 2 and t.id == "T2")
    assert t2.status == TaskStatus.DONE
    assert {"T2a", "T2b", "T2c", "T2d", "T2f"} <= {t.id for t in board.tasks if t.phase == 2}
    assert len(board.items) >= 16
    assert len(board.research) >= 10
    # Phases still sketched as prose (e.g. "to be planned") legitimately lack bullets.
    ignorable = ("has no scope bullets", "has no gate bullets")
    assert [w for w in board.warnings if not any(m in w for m in ignorable)] == []
