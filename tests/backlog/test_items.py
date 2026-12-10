"""`docs/backlog.md` parser and writer: round trip, writes, concurrency, atomicity."""

from __future__ import annotations

import os
from datetime import date
from pathlib import Path

import pytest

from fpl_intel.backlog import (
    PREAMBLE,
    BacklogConflictError,
    BacklogFormatError,
    ItemStatus,
    add_item,
    read_items,
    render_item,
    update_item,
)
from fpl_intel.backlog.items import parse_backlog, read_backlog

TODAY = date(2026, 12, 11)
BASE_KW = dict(
    title="A brand new thing",
    type="feature",
    priority="P2",
    phase="unscheduled",
    owner="owner",
)


def lf_text(docs: Path) -> str:
    """The fixture backlog normalised to LF (checkout may have converted it to CRLF)."""
    return (docs / "backlog.md").read_bytes().decode().replace("\r\n", "\n")


@pytest.fixture
def lf_docs(fx_docs: Path) -> Path:
    (fx_docs / "backlog.md").write_bytes(lf_text(fx_docs).encode())
    return fx_docs


def raw(docs: Path) -> bytes:
    return (docs / "backlog.md").read_bytes()


# --- round trip ---------------------------------------------------------------------------------


def test_round_trip_real_docs(real_docs):
    data = raw(real_docs).decode()
    assert parse_backlog(data).serialise() == data


def test_round_trip_variants(lf_docs):
    base = lf_text(lf_docs)
    variants = {
        "lf": base,
        "crlf": base.replace("\n", "\r\n"),
        "no trailing newline": base.rstrip("\n"),
        "trailing blank line": base + "\n",
        "empty": "",
        "preamble only": PREAMBLE,
    }
    for name, text in variants.items():
        assert parse_backlog(text).serialise() == text, name


def test_fixture_parse_details(lf_docs):
    parsed, sha = read_backlog(lf_docs)
    items = {i.id: i for i in parsed.items}
    assert list(items) == ["BL-001", "BL-002", "BL-004"]
    assert items["BL-001"].description == "Description line one.\n\nMore description."
    assert items["BL-002"].source is None and items["BL-004"].description == ""
    assert any("colour" in w for w in parsed.warnings)  # unknown key warned, kept
    assert len(sha) == 64


def test_preamble_constant_matches_real_file(real_docs):
    text = raw(real_docs).decode().replace("\r\n", "\n")
    assert text.startswith(PREAMBLE)


def test_missing_file_is_empty(tmp_path):
    items, sha = read_items(tmp_path)
    assert items == []
    item = add_item(tmp_path, expected_sha256=sha, today=TODAY, **BASE_KW)
    assert item.id == "BL-001"
    assert (tmp_path / "backlog.md").read_bytes().decode().startswith(PREAMBLE)


# --- writes -------------------------------------------------------------------------------------


def test_add_item_appends_only_tail(lf_docs):
    before = raw(lf_docs)
    _, sha = read_items(lf_docs)
    item = add_item(
        lf_docs,
        description="Why.\n\nMore.",
        source="owner",
        expected_sha256=sha,
        today=TODAY,
        **BASE_KW,
    )
    assert item.id == "BL-005"  # max + 1, BL-003 was never present
    assert item.status == ItemStatus.PROPOSED and item.added == TODAY
    after = raw(lf_docs)
    assert after.startswith(before)
    tail = after[len(before) :].decode()
    assert tail == "\n" + render_item(item) + "\n"
    again, _ = read_items(lf_docs)
    assert again[-1] == item and again[:-1] == read_items(lf_docs)[0][:-1]


def test_add_item_preserves_crlf(lf_docs):
    crlf = lf_text(lf_docs).replace("\n", "\r\n").encode()
    (lf_docs / "backlog.md").write_bytes(crlf)
    _, sha = read_items(lf_docs)
    add_item(lf_docs, expected_sha256=sha, today=TODAY, **BASE_KW)
    after = raw(lf_docs)
    assert after.startswith(crlf)
    assert b"\n" not in after.replace(b"\r\n", b"")


def test_add_item_to_file_without_trailing_newline(lf_docs):
    (lf_docs / "backlog.md").write_bytes(lf_text(lf_docs).rstrip("\n").encode())
    _, sha = read_items(lf_docs)
    add_item(lf_docs, expected_sha256=sha, today=TODAY, **BASE_KW)
    assert raw(lf_docs).endswith(b"\n")
    assert [i.id for i in read_items(lf_docs)[0]][-1] == "BL-005"


def test_update_item_changes_only_that_block(lf_docs):
    before = lf_text(lf_docs).split("\n")
    _, sha = read_items(lf_docs)
    item = update_item(
        lf_docs, "BL-002", expected_sha256=sha, status="planned", phase="4", priority="P1"
    )
    assert (item.status.value, item.phase, item.priority.value) == ("planned", "4", "P1")
    after = lf_text(lf_docs).split("\n")
    assert len(after) == len(before)
    changed = [i for i, (a, b) in enumerate(zip(before, after, strict=True)) if a != b]
    start = before.index("### BL-002 — Second item")
    assert changed and all(start < i < start + 8 for i in changed)
    assert len(changed) == 3
    assert "- colour: blue" in after  # unknown key kept verbatim


def test_update_description_and_title(lf_docs):
    _, sha = read_items(lf_docs)
    update_item(
        lf_docs, "BL-001", expected_sha256=sha, description="New text.", title="Renamed item"
    )
    items = {i.id: i for i in read_items(lf_docs)[0]}
    assert items["BL-001"].description == "New text."
    assert items["BL-001"].title == "Renamed item"
    assert items["BL-002"].title == "Second item"  # neighbours untouched
    _, sha = read_items(lf_docs)
    update_item(lf_docs, "BL-004", expected_sha256=sha, description="Was empty.")
    update_item(lf_docs, "BL-004", expected_sha256=read_items(lf_docs)[1], description="")
    assert {i.id: i for i in read_items(lf_docs)[0]}["BL-004"].description == ""


def test_update_noop_keeps_bytes(lf_docs):
    before = raw(lf_docs)
    _, sha = read_items(lf_docs)
    update_item(lf_docs, "BL-001", expected_sha256=sha, status="in-progress")
    assert raw(lf_docs) == before


def test_stale_hash_conflict_leaves_file_unchanged(lf_docs):
    _, sha = read_items(lf_docs)
    (lf_docs / "backlog.md").write_bytes(raw(lf_docs) + b"\nhand edit\n")
    changed = raw(lf_docs)
    with pytest.raises(BacklogConflictError):
        add_item(lf_docs, expected_sha256=sha, today=TODAY, **BASE_KW)
    with pytest.raises(BacklogConflictError):
        update_item(lf_docs, "BL-001", expected_sha256=sha, status="done")
    assert raw(lf_docs) == changed


def test_failed_replace_leaves_original_intact(lf_docs, monkeypatch):
    before = raw(lf_docs)
    _, sha = read_items(lf_docs)

    def boom(*_a, **_k):
        raise OSError("disk on fire")

    monkeypatch.setattr(os, "replace", boom)
    with pytest.raises(OSError):
        add_item(lf_docs, expected_sha256=sha, today=TODAY, **BASE_KW)
    assert raw(lf_docs) == before
    assert [p.name for p in lf_docs.iterdir() if p.name.startswith(".backlog-")] == []


@pytest.mark.parametrize(
    "bad",
    [
        {"type": "chore"},
        {"priority": "P9"},
        {"phase": "soon"},
        {"owner": "somebody"},
        {"title": "ab"},
        {"title": "x" * 121},
        {"title": "line one\nline two"},
        {"title": "# heading"},
        {"description": "ok\n### Sneaky heading"},
        {"description": "# top"},
    ],
)
def test_add_item_rejects_invalid(lf_docs, bad):
    before = raw(lf_docs)
    _, sha = read_items(lf_docs)
    with pytest.raises(BacklogFormatError):
        add_item(lf_docs, expected_sha256=sha, today=TODAY, **{**BASE_KW, **bad})
    assert raw(lf_docs) == before


def test_update_rejects_invalid_and_unknown(lf_docs):
    _, sha = read_items(lf_docs)
    with pytest.raises(BacklogFormatError):
        update_item(lf_docs, "BL-001", expected_sha256=sha, status="finished")
    with pytest.raises(BacklogFormatError):
        update_item(lf_docs, "BL-001", expected_sha256=sha, added="2020-01-01")
    with pytest.raises(BacklogFormatError):
        update_item(lf_docs, "BL-999", expected_sha256=sha, status="done")


def test_hash_over_raw_bytes(lf_docs):
    import hashlib

    assert read_items(lf_docs)[1] == hashlib.sha256(raw(lf_docs)).hexdigest()


# --- malformed files fail loudly with a line number ---------------------------------------------


def test_invalid_enum_names_line():
    text = "## Items\n\n### BL-001 — Thing here\n- status: nope\n- type: bug\n- priority: P1\n"
    text += "- phase: 1\n- owner: owner\n- added: 2026-01-01\n"
    with pytest.raises(BacklogFormatError, match=r"line 4"):
        parse_backlog(text)


def test_duplicate_id_names_line():
    block = "### BL-001 — Thing here\n- status: done\n- type: bug\n- priority: P1\n"
    block += "- phase: 1\n- owner: owner\n- added: 2026-01-01\n\n"
    with pytest.raises(BacklogFormatError, match=r"line 11"):
        parse_backlog("## Items\n\n" + block + block)


def test_missing_field_and_bad_heading():
    with pytest.raises(BacklogFormatError, match="line 3"):
        parse_backlog("## Items\n\n### BL-001 — Thing\n- status: done\n")
    with pytest.raises(BacklogFormatError, match="line 3"):
        parse_backlog("## Items\n\n### Not an id\n")
    with pytest.raises(BacklogFormatError):
        parse_backlog("# Backlog\nno items heading\n")


def test_update_description_keeps_blank_line_before_next_heading(tmp_path):
    head = "- status: proposed\n- type: ops\n- priority: P3\n- phase: 3\n- owner: owner\n"
    text = (
        f"{PREAMBLE}\n### BL-001 — First\n{head}- added: 2026-12-01\n"
        f"### BL-002 — Second\n{head}- added: 2026-12-01\n"
    )
    (tmp_path / "backlog.md").write_bytes(text.encode())
    _, sha = read_items(tmp_path)
    update_item(tmp_path, "BL-001", expected_sha256=sha, description="Now described.")
    out = raw(tmp_path).decode().replace("\r\n", "\n")
    assert "Now described.\n\n### BL-002" in out
    items = {i.id: i for i in read_items(tmp_path)[0]}
    assert items["BL-001"].description == "Now described."
    assert items["BL-002"].description == ""
