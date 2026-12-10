"""docs/tracker.md: every activity, its agent and owner notes. Only `notes:` lines are written."""

from __future__ import annotations

import hashlib
import re
from dataclasses import dataclass
from pathlib import Path

import polars as pl

from fpl_intel.backlog.items import BacklogConflictError, _atomic_write

FILE_NAME = "tracker.md"
STATUSES = ("done", "in-progress", "waiting-owner", "next", "planned")
_ITEM = re.compile(r"^### (TR-\d+) — (.+?)\s*$")
_FIELD = re.compile(r"^- (status|phase|agent|ref|notes):[ \t]*(.*?)\s*$")


@dataclass
class TrackerItem:
    id: str
    title: str
    section: str
    status: str
    phase: int | None
    agent: str
    ref: str
    notes: str


def tracker_path(docs_root: Path) -> Path:
    return Path(docs_root) / FILE_NAME


def file_hash(docs_root: Path) -> str:
    p = tracker_path(docs_root)
    return hashlib.sha256(p.read_bytes() if p.exists() else b"").hexdigest()


def _scan(text: str):
    """Yield (item_id, title, section, {field: (line_index, value)}) over `\\n`-split lines."""
    lines = text.split("\n")
    fenced = False
    section = ""
    cur = None
    out = []
    for i, raw in enumerate(lines):
        line = raw.rstrip("\r")
        if line.lstrip().startswith("```"):
            fenced = not fenced
            continue
        if fenced:
            continue
        if line.startswith("## "):
            section = line[3:].strip()
            cur = None
        elif m := _ITEM.match(line):
            cur = [m.group(1), m.group(2), section, {}]
            out.append(cur)
        elif cur is not None and (f := _FIELD.match(line)):
            cur[3].setdefault(f.group(1), (i, f.group(2)))
    return lines, out


def parse_tracker(docs_root: Path) -> tuple[list[TrackerItem], list[str]]:
    p = tracker_path(docs_root)
    if not p.exists():
        return [], [f"{FILE_NAME} not found"]
    _, found = _scan(p.read_bytes().decode("utf-8"))
    items: list[TrackerItem] = []
    warnings: list[str] = []
    seen: set[str] = set()
    for iid, title, section, f in found:
        val = {k: v[1] for k, v in f.items()}
        if iid in seen:
            warnings.append(f"{iid}: duplicate id")
        seen.add(iid)
        status = val.get("status", "")
        if status not in STATUSES:
            warnings.append(f"{iid}: invalid status {status!r}")
        if not val.get("agent"):
            warnings.append(f"{iid}: missing agent")
        if "notes" not in f:
            warnings.append(f"{iid}: missing notes line")
        ph = val.get("phase", "")
        items.append(
            TrackerItem(
                iid,
                title,
                section,
                status,
                int(ph) if ph.isdigit() else None,
                val.get("agent", ""),
                val.get("ref", ""),
                val.get("notes", ""),
            )
        )
    return items, warnings


def tracker_df(items: list[TrackerItem]) -> pl.DataFrame:
    schema = {
        "id": pl.Utf8,
        "title": pl.Utf8,
        "section": pl.Utf8,
        "status": pl.Utf8,
        "phase": pl.Int64,
        "agent": pl.Utf8,
        "ref": pl.Utf8,
        "notes": pl.Utf8,
    }
    rows = [i.__dict__ for i in items]
    return pl.DataFrame(rows, schema=schema)


def save_notes(docs_root: Path, notes: dict[str, str], expected_hash: str) -> int:
    """Rewrite the `- notes:` line of items whose notes changed. Returns lines changed."""
    p = tracker_path(docs_root)
    data = p.read_bytes()
    if hashlib.sha256(data).hexdigest() != expected_hash:
        raise BacklogConflictError("tracker.md changed on disk since it was loaded; reload first")
    lines, found = _scan(data.decode("utf-8"))
    changed = 0
    for iid, _t, _s, f in found:
        if iid not in notes or "notes" not in f:
            continue
        new = " ".join(notes[iid].split())
        idx, old = f["notes"]
        if new == old:
            continue
        eol = "\r" if lines[idx].endswith("\r") else ""
        lines[idx] = ("- notes: " + new).rstrip() + eol
        changed += 1
    if changed:
        _atomic_write(p, "\n".join(lines).encode("utf-8"))
    return changed
