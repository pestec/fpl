"""Read-only parsers for phases, task plans, progress headings and the research table (§3).

All parsers are tolerant: an unrecognised line is skipped, never an exception. Each returns
`(records, warnings)`. Nothing here ever writes.
"""

from __future__ import annotations

import re
from datetime import date
from pathlib import Path

from fpl_intel.backlog.model import AGENT_ROLES, Phase, ProgressEntry, ResearchItem, Task

PHASE_HEADING = re.compile(r"^## Phase (\d+) — (.+?)(?: \((.+)\))?$")
TASK_HEADING = re.compile(r"^## ([A-Z]{1,2}\d+[a-z]?) — (.+)$")
PROGRESS_HEADING = re.compile(r"^## (\d{4}-\d{2}-\d{2}) — (.+?) — (.+)$")
PROGRESS_SHORT = re.compile(r"^## (\d{4}-\d{2}-\d{2}) — (.+)$")
TASK_TOKEN = re.compile(r"\b([A-Z]{1,2}\d+[a-z]?)\b")
PHASE_SCOPE = re.compile(r"^Phase (\d+)$")
TRAILING_CLAUSE = re.compile(r"\s+—\s+(?:after|parallel)\b.*$")
PAREN_GROUP = re.compile(r"\s*\(([^()]*)\)")


def read_lines(path: Path) -> list[str]:
    """File as lines, tolerant of CRLF. Missing file -> []."""
    if not path.exists():
        return []
    return path.read_text(encoding="utf-8").replace("\r\n", "\n").split("\n")


def _unfenced(lines: list[str]) -> list[str]:
    """Lines outside ``` fenced blocks (fence lines themselves dropped)."""
    out: list[str] = []
    fenced = False
    for line in lines:
        if line.lstrip().startswith("```"):
            fenced = not fenced
            continue
        if not fenced:
            out.append(line)
    return out


def parse_phases(docs_root: Path) -> tuple[list[Phase], list[str]]:
    lines = _unfenced(read_lines(docs_root / "phases.md"))
    phases: list[Phase] = []
    warnings: list[str] = []
    if not lines:
        return phases, ["docs/phases.md not found or empty"]
    current: Phase | None = None
    section: str | None = None
    bullets: list[str] | None = None
    for line in lines:
        m = PHASE_HEADING.match(line)
        if m:
            current = Phase(number=int(m.group(1)), title=m.group(2), weeks=m.group(3))
            phases.append(current)
            section, bullets = None, None
            continue
        if current is None:
            continue
        stripped = line.strip()
        if line.startswith("## ") or stripped == "---":
            current, section, bullets = None, None, None
            continue
        if stripped.startswith("**Scope**"):
            section, bullets = "scope", current.scope
        elif stripped.startswith("**Gate**"):
            section, bullets = "gate", current.gate
        elif stripped.startswith("**Owners:**"):
            current.owners = stripped[len("**Owners:**") :].strip() or None
            section, bullets = None, None
        elif section and stripped.startswith("- "):
            assert bullets is not None
            bullets.append(stripped[2:].strip())
        elif section and bullets and line[:1] in (" ", "\t") and stripped:
            bullets[-1] = f"{bullets[-1]} {stripped}"
    for p in phases:
        if not p.scope:
            warnings.append(f"phases.md: phase {p.number} has no scope bullets")
        if not p.gate:
            warnings.append(f"phases.md: phase {p.number} has no gate bullets")
    return phases, warnings


def split_owner(title: str) -> tuple[str, str | None]:
    """Strip a trailing `— after/parallel ...` clause and an owner `(...)` group from a title."""
    title = TRAILING_CLAUSE.sub("", title).strip()
    groups = list(PAREN_GROUP.finditer(title))
    if not groups:
        return title, None
    last = groups[-1]
    inner = last.group(1)
    found = [(inner.find(r), r) for r in AGENT_ROLES if r in inner]
    if not found:
        return title, None
    owner = min(found)[1]
    cleaned = (title[: last.start()] + title[last.end() :]).strip()
    return cleaned, owner


def parse_tasks(docs_root: Path) -> tuple[list[Task], list[str]]:
    tasks: list[Task] = []
    warnings: list[str] = []
    for path in sorted((docs_root / "tasks").glob("phase-*.md")):
        m = re.fullmatch(r"phase-(\d+)\.md", path.name)
        if not m:
            continue
        phase = int(m.group(1))
        seen: set[str] = set()
        for line in _unfenced(read_lines(path)):
            h = TASK_HEADING.match(line)
            if not h:
                continue
            tid = h.group(1)
            if tid in seen:
                warnings.append(f"{path.name}: duplicate task id {tid}")
                continue
            seen.add(tid)
            title, owner = split_owner(h.group(2).strip())
            tasks.append(Task(phase=phase, id=tid, title=title, owner=owner))
    return tasks, warnings


def parse_progress(docs_root: Path) -> tuple[list[ProgressEntry], list[str]]:
    entries: list[ProgressEntry] = []
    warnings: list[str] = []
    path = docs_root / "progress.md"
    if not path.exists():
        return entries, ["docs/progress.md not found"]
    for line in _unfenced(read_lines(path)):
        if not line.startswith("## "):
            continue
        m = PROGRESS_HEADING.match(line)
        if not m:
            short = PROGRESS_SHORT.match(line)
            if short:  # "## date — Title" with no scope: keep it, scope "Note"
                m = re.match(
                    r"^## (\S+) — (Note) — (.+)$", f"## {short.group(1)} — Note — {short.group(2)}"
                )
        if not m:
            if re.match(r"^## \d{4}-", line):
                warnings.append(f"progress.md: unrecognised heading {line!r}")
            continue
        try:
            when = date.fromisoformat(m.group(1))
        except ValueError:
            warnings.append(f"progress.md: bad date in {line!r}")
            continue
        scope, title = m.group(2).strip(), m.group(3).strip()
        pm = PHASE_SCOPE.match(scope)
        gate = None
        if "GATE" in title:
            gate = (
                "accepted" if "ACCEPTED" in title else "passed" if "passed" in title else "reached"
            )
        ids = [t for t in TASK_TOKEN.findall(title) if not t.startswith("GW")]
        entries.append(
            ProgressEntry(
                date=when,
                scope=scope,
                phase=int(pm.group(1)) if pm else None,
                title=title,
                task_ids=list(dict.fromkeys(ids)),
                merged=bool(re.search(r"\b(merged|complete)\b", title, re.IGNORECASE)),
                gate=gate,
            )
        )
    return entries, warnings


def _cells(line: str) -> list[str]:
    return [c.strip() for c in line.strip().strip("|").split("|")]


def parse_research(docs_root: Path) -> tuple[list[ResearchItem], list[str]]:
    lines = read_lines(docs_root / "research" / "backlog.md")
    rows: list[str] = []
    started = False
    for line in lines:
        if line.lstrip().startswith("|"):
            rows.append(line)
            started = True
        elif started:
            break
    if len(rows) < 2:
        return [], []
    header = [h.lower() for h in _cells(rows[0])]
    warnings: list[str] = []
    need = ("hypothesis", "effort", "status")
    if any(n not in header for n in need):
        return [], [f"research/backlog.md: table lacks columns {need}"]
    out: list[ResearchItem] = []
    for row in rows[2:]:
        cells = _cells(row)
        rec = dict(zip(header, cells, strict=False))

        def val(key: str, rec: dict[str, str] = rec) -> str | None:
            v = rec.get(key, "").strip()
            return None if v in ("", "—") else v

        rank = val("rank")
        out.append(
            ResearchItem(
                rank=int(rank) if rank and rank.isdigit() else None,
                id=val("id"),
                hypothesis=val("hypothesis") or "",
                effort=val("effort") or "",
                status=val("status") or "",
            )
        )
    return out, warnings
