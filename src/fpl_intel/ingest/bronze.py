"""Append-only bronze writer and reader. See docs/contracts/bronze.md (sections 3-6).

Layout: `data/bronze/{source}/{gw:02d}/{run_ts}/...` with `manifest.json` written last.
Nothing here ever deletes or rewrites a file.
"""

from __future__ import annotations

import fnmatch
import hashlib
import json
import re
from collections.abc import Callable, Sequence
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path, PurePosixPath

import httpx

from fpl_intel.paths import bronze_dir

RUN_TS_FORMAT = "%Y%m%dT%H%M%SZ"
MANIFEST_NAME = "manifest.json"
SCHEMA_VERSION = 2
_TEAM_FILE = re.compile(r"^entry/(\d+)/")


def format_ts(moment: datetime) -> str:
    return moment.astimezone(UTC).strftime(RUN_TS_FORMAT)


def _iso(moment: datetime) -> str:
    return moment.astimezone(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")


def _now() -> datetime:
    return datetime.now(UTC)


class BronzeRun:
    """One ingest run = one new directory. Use as a context manager."""

    def __init__(
        self,
        source: str,
        gw: int,
        run_ts: str,
        mode: str,
        team_id: int | None = None,
        *,
        team_ids: Sequence[int] | None = None,
        now: Callable[[], datetime] = _now,
    ) -> None:
        self.source = source
        self.gw = gw
        self.run_ts = run_ts
        self.mode = mode
        # `team_ids` = teams this run fetches; `team_id` (the v1 field) = the first of them. A bare
        # `team_id` (v1 call style) means `team_ids=[team_id]`.
        if team_ids is None:
            team_ids = [] if team_id is None else [team_id]
        self.team_ids = [int(t) for t in team_ids]
        self.team_id = self.team_ids[0] if self.team_ids else team_id
        self._now = now
        self.path = bronze_dir() / source / f"{gw:02d}" / run_ts
        self.files: list[dict] = []
        self.errors: list[dict] = []
        self._started_at = datetime.strptime(run_ts, RUN_TS_FORMAT).replace(tzinfo=UTC)

    def __enter__(self) -> BronzeRun:
        self.path.mkdir(parents=True, exist_ok=False)
        return self

    def write(self, rel_path: str, response: httpx.Response) -> Path:
        """Save the exact response bytes under `rel_path` and record the manifest entry."""
        rel = PurePosixPath(rel_path)
        if rel.is_absolute() or ".." in rel.parts or not rel.parts:
            raise ValueError(f"bronze path must be relative and inside the run: {rel_path!r}")
        target = self.path.joinpath(*rel.parts)
        target.parent.mkdir(parents=True, exist_ok=True)
        content = response.content
        with open(target, "xb") as fh:  # raises FileExistsError: bronze is append-only
            fh.write(content)
        self.files.append(
            {
                "path": rel.as_posix(),
                "url": str(response.url),
                "status": response.status_code,
                "bytes": len(content),
                "sha256": hashlib.sha256(content).hexdigest(),
                "fetched_at": _iso(self._now()),
            }
        )
        return target

    def record_error(self, url: str, error: str, attempts: int) -> None:
        self.errors.append({"url": url, "error": error, "attempts": attempts})

    def _write_manifest(self) -> None:
        manifest = {
            "schema_version": SCHEMA_VERSION,
            "source": self.source,
            "mode": self.mode,
            "run_ts": self.run_ts,
            "gw": self.gw,
            "team_id": self.team_id,
            "team_ids": self.team_ids,
            "started_at": _iso(self._started_at),
            "finished_at": _iso(self._now()),
            "complete": not self.errors,
            "files": self.files,
            "errors": self.errors,
        }
        with open(self.path / MANIFEST_NAME, "xb") as fh:
            fh.write(json.dumps(manifest, indent=2).encode("utf-8"))

    def __exit__(self, exc_type, exc, tb) -> None:
        if exc_type is not None:
            self.record_error("", f"{exc_type.__name__}: {exc}", 0)
        try:
            self._write_manifest()
        except Exception as write_exc:
            if exc_type is None:
                raise
            # the original exception is already propagating: never mask it
            if exc is not None:
                exc.add_note(f"manifest write also failed: {type(write_exc).__name__}: {write_exc}")
        return None  # never swallow the exception


@dataclass
class RunInfo:
    gw: int
    run_ts: str
    mode: str
    complete: bool
    path: Path
    files: set[str]
    team_ids: list[int] = field(default_factory=list)


def manifest_team_ids(manifest: dict) -> list[int]:
    """Teams a run fetched: `team_ids` (schema v2), else `[team_id]` (schema v1, or none)."""
    if "team_ids" in manifest:
        return [int(t) for t in manifest["team_ids"]]
    team_id = manifest.get("team_id")
    return [] if team_id is None else [int(team_id)]


def list_runs(source: str = "fpl") -> list[RunInfo]:
    """Runs that have a manifest, sorted by run_ts ascending. Manifest-less runs are ignored."""
    root = bronze_dir() / source
    runs: list[RunInfo] = []
    for manifest_path in root.glob(f"*/*/{MANIFEST_NAME}"):
        manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
        runs.append(
            RunInfo(
                gw=int(manifest["gw"]),
                run_ts=manifest["run_ts"],
                mode=manifest["mode"],
                complete=bool(manifest["complete"]),
                path=manifest_path.parent,
                files={f["path"] for f in manifest["files"]},
                team_ids=manifest_team_ids(manifest),
            )
        )
    return sorted(runs, key=lambda r: (r.run_ts, r.gw))


def all_files(rel_path: str, source: str = "fpl") -> list[tuple[RunInfo, Path]]:
    """Every run whose manifest lists `rel_path`, ascending by run_ts."""
    return [(r, r.path / rel_path) for r in list_runs(source) if rel_path in r.files]


def latest_file(rel_path: str, source: str = "fpl") -> tuple[RunInfo, Path] | None:
    found = all_files(rel_path, source)
    return found[-1] if found else None


def latest_files_glob(pattern: str, source: str = "fpl") -> dict[str, tuple[RunInfo, Path]]:
    """Newest copy of each distinct relative path matching `pattern`."""
    out: dict[str, tuple[RunInfo, Path]] = {}
    for run in list_runs(source):  # ascending, so later runs overwrite earlier ones
        for rel in run.files:
            if fnmatch.fnmatchcase(rel, pattern):
                out[rel] = (run, run.path / rel)
    return dict(sorted(out.items()))


def team_files(source: str = "fpl") -> dict[int, set[str]]:
    """Every team id with at least one stored `entry/{id}/...` file -> its relative paths (all runs)."""
    out: dict[int, set[str]] = {}
    for run in list_runs(source):
        for rel in run.files:
            match = _TEAM_FILE.match(rel)
            if match:
                out.setdefault(int(match.group(1)), set()).add(rel)
    return dict(sorted(out.items()))


def teams_in_bronze(source: str = "fpl") -> list[int]:
    """Team ids with a stored `entry/{id}/history.json`, ascending."""
    return [tid for tid, rels in team_files(source).items() if f"entry/{tid}/history.json" in rels]
