"""`docs/backlog.md`: lossless parser and writer (contract §4).

The only file the dashboard ever writes. The file is held as a list of lines plus the newline
style and a trailing-newline flag, so parse -> serialise is byte-identical and an edit touches
only the lines of the item concerned.
"""

from __future__ import annotations

import contextlib
import hashlib
import os
import re
import tempfile
from dataclasses import dataclass, field
from datetime import date
from pathlib import Path

from pydantic import ValidationError

from fpl_intel.backlog.model import (
    AGENT_ROLES,
    BacklogItem,
    ItemStatus,
    ItemType,
    Priority,
)

FILE_NAME = "backlog.md"
ITEMS_HEADING = "## Items"
FIELD_ORDER = ("status", "type", "priority", "phase", "owner", "added", "source")
REQUIRED = ("status", "type", "priority", "phase", "owner", "added")
EDITABLE = {"status", "type", "priority", "phase", "owner", "title", "description"}
ITEM_HEADING = re.compile(r"^### (BL-\d{3,}) — (.*)$")
FIELD_LINE = re.compile(r"^- ([A-Za-z_][\w-]*): ?(.*)$")
BAD_DESC_LINE = re.compile(r"^#{1,3}(\s|$)")

PREAMBLE = """# Backlog

Work that is not (yet) in a phase task plan: owner requests, follow-ups carried forward from QA and
gates, and ideas. Planned phase work lives in `docs/phases.md` and `docs/tasks/phase-N.md`; model
research lives in `docs/research/backlog.md`.

How it works:
- Add items from the dashboard (`make app` → Backlog) or by hand, in the format below
  (contract: `docs/contracts/backlog.md` §4). New items start as `proposed`.
- tech-lead triages `proposed` items at each phase plan: `planned` (with a phase), `dropped`, or kept.
  When the task for an item merges, the item becomes `done` and the progress entry names its id.
- Fields: status `proposed|planned|in-progress|done|dropped`; type
  `feature|bug|tech-debt|research|design|ops|decision`; priority `P1|P2|P3`; phase a number or
  `unscheduled`. IDs are never reused.

## Items
"""  # noqa: E501


class BacklogFormatError(ValueError):
    """The backlog file is malformed, or a write was invalid. Message names the line number."""


class BacklogConflictError(RuntimeError):
    """The file changed on disk since the page loaded it (sha256 mismatch)."""


@dataclass
class _Block:
    """One item: `start` is the heading line index, `field_end` the index after its field lines,
    `end` the index after its last line (exclusive)."""

    id: str
    start: int
    field_end: int
    end: int


@dataclass
class ParsedBacklog:
    lines: list[str]
    newline: str
    final_newline: bool
    blocks: list[_Block] = field(default_factory=list)
    items: list[BacklogItem] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)

    def serialise(self) -> str:
        text = self.newline.join(self.lines)
        return text + self.newline if self.final_newline else text


def sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def backlog_path(docs_root: Path) -> Path:
    return Path(docs_root) / FILE_NAME


def _split(text: str) -> tuple[list[str], str, bool]:
    newline = "\r\n" if "\r\n" in text else "\n"
    final = text.endswith(newline)
    body = text[: -len(newline)] if final else text
    lines = body.split(newline) if (body or final) else []
    if not text:
        return [], newline, False
    return lines, newline, final


def parse_backlog(text: str) -> ParsedBacklog:
    lines, newline, final = _split(text)
    parsed = ParsedBacklog(lines=lines, newline=newline, final_newline=final)
    if not text:
        return parsed
    try:
        items_at = lines.index(ITEMS_HEADING)
    except ValueError:
        raise BacklogFormatError(f"line 1: no '{ITEMS_HEADING}' heading in backlog.md") from None
    starts: list[int] = []
    for i in range(items_at + 1, len(lines)):
        line = lines[i]
        if line.startswith("### "):
            if not ITEM_HEADING.match(line):
                raise BacklogFormatError(f"line {i + 1}: item heading must be '### BL-nnn — Title'")
            starts.append(i)
        elif line.startswith("## "):
            break
    limit = len(lines)
    for i in range(items_at + 1, len(lines)):
        if lines[i].startswith("## "):
            limit = i
            break
    seen: dict[str, int] = {}
    for n, start in enumerate(starts):
        end = starts[n + 1] if n + 1 < len(starts) else limit
        m = ITEM_HEADING.match(lines[start])
        assert m
        item_id, title = m.group(1), m.group(2).strip()
        if item_id in seen:
            raise BacklogFormatError(
                f"line {start + 1}: duplicate id {item_id} (first at line {seen[item_id]})"
            )
        seen[item_id] = start + 1
        fields: dict[str, str] = {}
        j = start + 1
        while j < end and (fm := FIELD_LINE.match(lines[j])):
            key = fm.group(1)
            if key not in FIELD_ORDER:
                parsed.warnings.append(f"backlog.md line {j + 1}: unknown key {key!r} in {item_id}")
            fields[key] = fm.group(2).strip()
            j += 1
        missing = [k for k in REQUIRED if k not in fields]
        if missing:
            raise BacklogFormatError(f"line {start + 1}: {item_id} is missing {missing}")
        desc_lines = lines[j:end]
        while desc_lines and not desc_lines[0].strip():
            desc_lines = desc_lines[1:]
        while desc_lines and not desc_lines[-1].strip():
            desc_lines = desc_lines[:-1]
        try:
            item = BacklogItem(
                id=item_id,
                title=title,
                status=fields["status"],
                type=fields["type"],
                priority=fields["priority"],
                phase=fields["phase"],
                owner=fields["owner"],
                added=fields["added"],
                source=fields.get("source") or None,
                description="\n".join(desc_lines),
            )
        except ValidationError as exc:
            bad = exc.errors()[0]
            key = str(bad["loc"][0])
            where = start + 1
            for k in range(start + 1, j):
                if lines[k].startswith(f"- {key}:"):
                    where = k + 1
            raise BacklogFormatError(
                f"line {where}: {item_id} invalid {key}: {bad['msg']}"
            ) from exc
        parsed.items.append(item)
        parsed.blocks.append(_Block(item_id, start, j, end))
    return parsed


def _read(docs_root: Path) -> tuple[ParsedBacklog, str]:
    path = backlog_path(docs_root)
    data = path.read_bytes() if path.exists() else b""
    return parse_backlog(data.decode("utf-8")), sha256_bytes(data)


def read_backlog(docs_root: Path) -> tuple[ParsedBacklog, str]:
    """Parsed file (items + warnings) and the sha256 of its bytes. Missing file -> empty."""
    return _read(docs_root)


def read_items(docs_root: Path) -> tuple[list[BacklogItem], str]:
    parsed, sha = _read(docs_root)
    return parsed.items, sha


def render_item(item: BacklogItem) -> str:
    """The §4.1 block with `\\n` endings (no trailing newline)."""
    out = [f"### {item.id} — {item.title}"]
    out += [f"- status: {item.status.value}", f"- type: {item.type.value}"]
    out += [f"- priority: {item.priority.value}", f"- phase: {item.phase}"]
    out += [f"- owner: {item.owner}", f"- added: {item.added.isoformat()}"]
    if item.source:
        out.append(f"- source: {item.source}")
    if item.description:
        out += ["", *item.description.split("\n")]
    return "\n".join(out)


def _validate_title(title: str) -> str:
    title = title.strip()
    if "\n" in title or "\r" in title:
        raise BacklogFormatError("title must be a single line")
    if not 3 <= len(title) <= 120:
        raise BacklogFormatError("title must be 3-120 characters")
    if title.startswith("#"):
        raise BacklogFormatError("title must not start with '#'")
    return title


def _validate_description(desc: str) -> str:
    desc = desc.replace("\r\n", "\n").strip("\n")
    for n, line in enumerate(desc.split("\n"), start=1):
        if BAD_DESC_LINE.match(line):
            raise BacklogFormatError(
                f"description line {n}: headings of level 1-3 are not allowed ({line!r})"
            )
    return desc


def _validate_owner(owner: str) -> str:
    owner = owner.strip()
    if owner not in AGENT_ROLES:
        raise BacklogFormatError(f"owner must be one of {AGENT_ROLES}, got {owner!r}")
    return owner


def _clean_source(source: str | None) -> str | None:
    if source is None or not source.strip():
        return None
    if "\n" in source or "\r" in source:
        raise BacklogFormatError("source must be a single line")
    return source.strip()


def _enum(cls, value, name: str):
    try:
        return cls(value)
    except ValueError:
        raise BacklogFormatError(
            f"{name} must be one of {[e.value for e in cls]}, got {value!r}"
        ) from None


def _phase(value) -> str:
    value = str(value).strip()
    if not re.fullmatch(r"\d+|unscheduled", value):
        raise BacklogFormatError(f"phase must be a number or 'unscheduled', got {value!r}")
    return value


def _atomic_write(path: Path, data: bytes) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=path.parent, prefix=".backlog-", suffix=".tmp")
    try:
        with os.fdopen(fd, "wb") as fh:
            fh.write(data)
            fh.flush()
            os.fsync(fh.fileno())
        os.replace(tmp, path)
    except BaseException:
        with contextlib.suppress(OSError):
            os.unlink(tmp)
        raise


def _commit(docs_root: Path, parsed: ParsedBacklog, expected_sha256: str) -> None:
    """Re-check the hash on disk, then write atomically."""
    path = backlog_path(docs_root)
    current = path.read_bytes() if path.exists() else b""
    if sha256_bytes(current) != expected_sha256:
        raise BacklogConflictError(
            "backlog.md changed on disk since it was loaded; reload before saving"
        )
    _atomic_write(path, parsed.serialise().encode("utf-8"))


def next_id(items: list[BacklogItem]) -> str:
    top = max((int(i.id.split("-")[1]) for i in items), default=0)
    return f"BL-{top + 1:03d}"


def add_item(
    docs_root: Path,
    *,
    title: str,
    type: ItemType | str,
    priority: Priority | str,
    phase: str | int,
    owner: str,
    description: str = "",
    source: str | None = None,
    expected_sha256: str,
    today: date | None = None,
) -> BacklogItem:
    """Append a `proposed` item at the end of the file. A missing file is created from PREAMBLE."""
    path = backlog_path(docs_root)
    text = path.read_bytes().decode("utf-8") if path.exists() else ""
    if not path.exists():
        text = PREAMBLE
    parsed = parse_backlog(text)
    item = BacklogItem(
        id=next_id(parsed.items),
        title=_validate_title(title),
        status=ItemStatus.PROPOSED,
        type=_enum(ItemType, type, "type"),
        priority=_enum(Priority, priority, "priority"),
        phase=_phase(phase),
        owner=_validate_owner(owner),
        added=today or date.today(),
        source=_clean_source(source),
        description=_validate_description(description),
    )
    if parsed.lines and parsed.lines[-1].strip():
        parsed.lines.append("")
    parsed.lines.extend(render_item(item).split("\n"))
    parsed.final_newline = True
    _commit(docs_root, parsed, expected_sha256)
    return item


def update_item(docs_root: Path, item_id: str, *, expected_sha256: str, **changes) -> BacklogItem:
    """Change fields of one item in place; only that item's lines are touched."""
    unknown = set(changes) - EDITABLE
    if unknown:
        raise BacklogFormatError(f"cannot edit {sorted(unknown)}; editable: {sorted(EDITABLE)}")
    parsed, _ = _read(docs_root)
    idx = next((n for n, i in enumerate(parsed.items) if i.id == item_id), None)
    if idx is None:
        raise BacklogFormatError(f"no item {item_id} in backlog.md")
    block, old = parsed.blocks[idx], parsed.items[idx]
    values: dict[str, str] = {}
    if "title" in changes:
        values["title"] = _validate_title(changes["title"])
    if "status" in changes:
        values["status"] = _enum(ItemStatus, changes["status"], "status").value
    if "type" in changes:
        values["type"] = _enum(ItemType, changes["type"], "type").value
    if "priority" in changes:
        values["priority"] = _enum(Priority, changes["priority"], "priority").value
    if "phase" in changes:
        values["phase"] = _phase(changes["phase"])
    if "owner" in changes:
        values["owner"] = _validate_owner(changes["owner"])
    desc = _validate_description(changes["description"]) if "description" in changes else None

    lines = parsed.lines
    for key, value in values.items():
        if key == "title":
            lines[block.start] = f"### {item_id} — {value}"
            continue
        for k in range(block.start + 1, block.field_end):
            if lines[k].startswith(f"- {key}:"):
                if lines[k] != f"- {key}: {value}":
                    lines[k] = f"- {key}: {value}"
                break
    if desc is not None and desc != old.description:
        rest = lines[block.field_end : block.end]
        trailing = 0
        while trailing < len(rest) and not rest[len(rest) - 1 - trailing].strip():
            trailing += 1
        new_rest = [""] * trailing
        if desc:
            new_rest = ["", *desc.split("\n"), *new_rest]
            if not trailing and block.end < len(lines):
                new_rest.append("")  # keep a blank line before the next heading
        lines[block.field_end : block.end] = new_rest
    _commit(docs_root, parsed, expected_sha256)
    reread, _ = _read(docs_root)
    return next(i for i in reread.items if i.id == item_id)
