"""Append-only bronze writer and reader. See docs/contracts/bronze.md (sections 3-6).

Layout: `data/bronze/{source}/{gw:02d}/{run_ts}/...` with `manifest.json` written last.
Nothing here ever deletes or rewrites a file.
"""

from __future__ import annotations

import fnmatch
import hashlib
import json
from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path, PurePosixPath

import httpx

from fpl_intel.paths import bronze_dir

RUN_TS_FORMAT = "%Y%m%dT%H%M%SZ"
MANIFEST_NAME = "manifest.json"
SCHEMA_VERSION = 1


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
        now: Callable[[], datetime] = _now,
    ) -> None:
        self.source = source
        self.gw = gw
        self.run_ts = run_ts
        self.mode = mode
        self.team_id = team_id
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
