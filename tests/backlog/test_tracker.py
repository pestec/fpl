"""Tracker parser and notes write-back, on a temp copy of the real docs/tracker.md."""

from __future__ import annotations

import shutil
from pathlib import Path

import pytest
from streamlit.testing.v1 import AppTest

from fpl_intel.backlog.items import BacklogConflictError
from fpl_intel.backlog.tracker import STATUSES, file_hash, parse_tracker, save_notes

REPO = Path(__file__).resolve().parents[2]
PAGE = str(REPO / "app" / "pages" / "0_Plan.py")


@pytest.fixture
def docs(tmp_path, monkeypatch) -> Path:
    d = tmp_path / "docs"
    d.mkdir()
    shutil.copy(REPO / "docs" / "tracker.md", d / "tracker.md")
    monkeypatch.setenv("FPL_DOCS_ROOT", str(d))
    return d


def test_parse_real_tracker(docs):
    items, warnings = parse_tracker(docs)
    assert warnings == []
    ids = [i.id for i in items]
    assert len(ids) == len(set(ids)) and len(ids) > 10
    assert all(i.agent and i.status in STATUSES for i in items)
    present = {i.status for i in items}
    assert "done" in present
    assert present & {"in-progress", "waiting-owner"}
    assert present & {"planned", "next"}


def test_save_notes_changes_only_notes_lines(docs):
    p = docs / "tracker.md"
    p.write_bytes(p.read_bytes().replace(b"\r\n", b"\n").replace(b"\n", b"\r\n"))  # CRLF case
    before = p.read_bytes()
    items, _ = parse_tracker(docs)
    target = items[0].id
    assert save_notes(docs, {target: "my note\nsecond line"}, file_hash(docs)) == 1
    after = p.read_bytes()
    b, a = before.split(b"\r\n"), after.split(b"\r\n")
    assert len(a) == len(b)
    diff = [(x, y) for x, y in zip(b, a, strict=True) if x != y]
    assert len(diff) == 1 and diff[0][1] == b"- notes: my note second line"
    assert next(i for i in parse_tracker(docs)[0] if i.id == target).notes == "my note second line"


def test_conflict_raises(docs):
    stale = file_hash(docs)
    p = docs / "tracker.md"
    p.write_bytes(p.read_bytes() + b"\nextra\n")
    with pytest.raises(BacklogConflictError):
        save_notes(docs, {"TR-001": "x"}, stale)


def test_plan_page_renders(docs):
    at = AppTest.from_file(PAGE, default_timeout=60).run()
    assert not at.exception
    labels = {m.label for m in at.metric}
    assert {"Done", "In progress", "Waiting on you", "Remaining"} <= labels
    heads = [h.value for h in at.header]
    assert "Done" in heads and "In progress and waiting" in heads and "Remaining" in heads
