"""Backlog page smoke test: AppTest on a temp copy of the docs, never the real tree."""

from __future__ import annotations

import re
import shutil
from pathlib import Path

import pytest
from streamlit.testing.v1 import AppTest

from fpl_intel.backlog import PhaseStatus, load_board, read_items

REPO = Path(__file__).resolve().parents[2]
PAGE = str(REPO / "app" / "pages" / "4_Backlog.py")


@pytest.fixture
def docs(tmp_path, monkeypatch) -> Path:
    dest = tmp_path / "docs"
    shutil.copytree(REPO / "docs", dest)
    monkeypatch.setenv("FPL_DOCS_ROOT", str(dest))
    return dest


def run() -> AppTest:
    at = AppTest.from_file(PAGE, default_timeout=60).run()
    assert not at.exception, [e.value for e in at.exception]
    return at


def test_page_renders(docs):
    at = run()
    assert [h.value for h in at.header] == [
        "Phases",
        "Tasks",
        "Backlog items",
        "Research backlog",
        "Recent activity",
    ]
    metrics = {m.label: m.value for m in at.metric}
    n_phases = len(
        re.findall(r"^## Phase \d+", (docs / "phases.md").read_text(encoding="utf-8"), re.M)
    )
    assert re.fullmatch(r"\d+ / \d+", metrics["Phases done"])
    assert int(metrics["Phases done"].split(" / ")[1]) == n_phases
    board = load_board(docs)
    done = sum(p.status == PhaseStatus.DONE for p in board.phases)
    assert int(metrics["Phases done"].split(" / ")[0]) == done
    assert int(metrics["Open backlog items"]) >= 1
    assert any("land in `docs/backlog.md` as `proposed`" in c.value for c in at.caption)
    assert len(at.dataframe) >= 3


def test_task_filter_changes_rows(docs):
    at = run()
    total = len(at.dataframe[0].value)
    at.multiselect(key="task_phases").select(3).run()
    assert not at.exception
    assert len(at.dataframe[0].value) < total


def test_add_form_writes_one_item(docs):
    before = len(read_items(docs)[0])
    real_before = (REPO / "docs" / "backlog.md").read_bytes()
    at = run()
    at.text_input(key="new_title").set_value("Smoke test item from AppTest")
    at.text_area(key="new_description").set_value("Written by the page smoke test.")
    at.button[-1].click().run()  # the form's submit button
    assert not at.exception, [e.value for e in at.exception]
    items, _ = read_items(docs)
    assert len(items) == before + 1
    new = items[-1]
    assert new.title == "Smoke test item from AppTest" and new.status.value == "proposed"
    assert int(new.id[3:]) > int(items[-2].id[3:])
    assert any(new.id in s.value for s in at.success)
    assert (REPO / "docs" / "backlog.md").read_bytes() == real_before


def test_add_form_rejects_bad_title(docs):
    before = (docs / "backlog.md").read_bytes()
    at = run()
    at.text_input(key="new_title").set_value("x")
    at.button[-1].click().run()
    assert any("Not added" in e.value for e in at.error)
    assert (docs / "backlog.md").read_bytes() == before


def test_editing_status_and_saving(docs):
    items, _ = read_items(docs)
    target = next(i for i in items if i.status.value == "proposed")
    row = [i.id for i in items].index(target.id)
    at = run()
    at.session_state["items_editor"] = {"edited_rows": {row: {"status": "dropped"}}}
    at.button(key="save_items").click().run()
    assert not at.exception, [e.value for e in at.exception]
    after = {i.id: i for i in read_items(docs)[0]}
    assert after[target.id].status.value == "dropped"
    assert all(after[i.id].status == i.status for i in items if i.id != target.id)
