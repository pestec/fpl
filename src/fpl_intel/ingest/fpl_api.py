"""FPL public API -> bronze. Read-only GETs only. See docs/contracts/bronze.md (sections 3-5).

`make ingest` runs `--mode full`, `make ingest-daily` runs `--mode daily`, `make ingest-team`
runs `--mode team` (bootstrap + the given teams' endpoints only). `--team 1,2` adds teams.
"""

from __future__ import annotations

import argparse
import json
import math
import re
import sys
from collections.abc import Callable, Sequence
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, Literal

import httpx

from fpl_intel.ingest.bronze import BronzeRun, format_ts
from fpl_intel.ingest.http import FetchError, ThrottledClient
from fpl_intel.paths import load_source_settings, parse_team_ids, team_id

SOURCE = "fpl"
Mode = Literal["daily", "full", "team"]
MODES = ("daily", "full", "team")
EXIT_NOT_FOUND = 2  # same code as "incomplete": a 404 team is recorded in the manifest errors
_ENTRY_ROOT_URL = re.compile(r"/entry/(\d+)/$")


class IngestAborted(RuntimeError):
    """bootstrap-static or fixtures could not be fetched; the run was closed incomplete."""


def _current_gw(bootstrap: dict) -> int:
    for event in bootstrap["events"]:
        if event.get("is_current"):
            return int(event["id"])
    return 0


def _malformed(exc: Exception) -> str:
    return f"malformed: {type(exc).__name__}: {exc}"


def _check_body(response: httpx.Response, check: Callable[[Any], None]) -> str | None:
    """Parse the body as JSON and run `check` on it; return an error string or None if usable."""
    try:
        check(response.json())
    except (ValueError, KeyError, TypeError, AttributeError) as exc:
        return _malformed(exc)
    return None


def _check_bootstrap(body: Any) -> None:
    for event in body["events"]:
        int(event["id"])
        event.get("is_current")
    for element in body["elements"]:
        int(element["id"])


def _check_fixtures(body: Any) -> None:
    if not isinstance(body, list):
        raise TypeError(f"expected a JSON list, got {type(body).__name__}")


def _check_history(body: Any) -> None:
    for row in body["current"]:
        int(row["event"])


def _check_standings(body: Any) -> None:
    for row in body["standings"]["results"]:
        int(row["entry"])


def _fetch(
    client: ThrottledClient,
    run: BronzeRun,
    path: str,
    rel: str | None,
    check: Callable[[Any], None] | None = None,
) -> httpx.Response | None:
    """GET `path` (relative to the API base). On 2xx (and, if `check` is given, a body it accepts)
    write `rel` to bronze (if given) and return the response; otherwise record the error in the
    manifest and return None."""
    url = client.url(path)
    try:
        response = client.get(url)
    except FetchError as exc:
        run.record_error(url, exc.reason, exc.attempts)
        return None
    if not 200 <= response.status_code < 300:
        run.record_error(url, f"HTTP {response.status_code}", 1)
        return None
    if check is not None:
        problem = _check_body(response, check)
        if problem is not None:
            run.record_error(url, problem, 1)
            return None
    if rel is not None:
        run.write(rel, response)
    return response


def _standings(client: ThrottledClient, run: BronzeRun, league_id: int, top_n: int) -> list[int]:
    """Fetch standings pages until `top_n` entries or no more pages; return the entry ids."""
    entries: list[int] = []
    max_pages = math.ceil(top_n / 50) + 2
    for page in range(1, max_pages + 1):
        if len(entries) >= top_n:
            break
        path = f"leagues-classic/{league_id}/standings/?page_standings={page}"
        response = _fetch(client, run, path, f"top100/standings/{page}.json", _check_standings)
        if response is None:
            break
        standings = response.json()["standings"]
        before = len(entries)
        for row in standings["results"]:  # a live league can shift between pages: dedupe
            if int(row["entry"]) not in entries:
                entries.append(int(row["entry"]))
        if not standings.get("has_next") or len(entries) == before:
            break  # last page, or has_next with an empty / all-duplicate page
    return entries[:top_n]


def teams_for_run(mode: str, extra: Sequence[int] | None = None) -> list[int]:
    """The team ids a run fetches, validated before any request.

    `daily`: none (`extra` must be empty). `full`: the default team (env `FPL_TEAM_ID`, else
    `config/team.yaml`) followed by `extra`. `team`: `extra`, or the default team if empty.
    Order is kept, duplicates dropped; the first id becomes the manifest's `team_id`.
    """
    listed = [team_id(t) for t in (extra or [])]  # validates each id
    if mode == "daily":
        if listed:
            raise ValueError("daily mode fetches no team data: drop --team")
        return []
    ids = [team_id()] + listed if mode == "full" else (listed or [team_id()])
    return list(dict.fromkeys(ids))


def ingest(
    mode: Mode,
    client: ThrottledClient | None = None,
    now: datetime | None = None,
    team_ids: Sequence[int] | None = None,
) -> Path:
    """Run one ingest and return the new bronze run directory.

    `team_ids` are the teams to fetch besides the default one (`full`), or instead of it (`team`).
    A team whose `entry/{id}/` answers 404 is recorded in the manifest and skipped (see `main`).
    """
    if mode not in MODES:
        raise ValueError(f"mode must be one of {MODES}, got {mode!r}")
    teams = teams_for_run(mode, team_ids)
    # a supplied client carries its own settings (tests lower top_n); default is sources.yaml
    settings = client.settings if client is not None else load_source_settings(SOURCE)
    started = now if now is not None else datetime.now(UTC)
    run_ts = format_ts(started)
    own_client = client is None
    client = client if client is not None else ThrottledClient(settings)
    clock = (lambda: now) if now is not None else (lambda: datetime.now(UTC))
    try:
        return _run(mode, client, settings, teams, run_ts, clock)
    finally:
        if own_client:
            client.close()


def _run(mode, client, settings, teams, run_ts, clock) -> Path:
    # The gw folder comes from bootstrap, so fetch it before the run directory exists.
    boot_url = client.url("bootstrap-static/")
    boot_resp: httpx.Response | None = None
    boot_error: tuple[str, int] | None = None
    try:
        boot_resp = client.get(boot_url)
        if not 200 <= boot_resp.status_code < 300:
            boot_error = (f"HTTP {boot_resp.status_code}", 1)
        elif (problem := _check_body(boot_resp, _check_bootstrap)) is not None:
            boot_error = (problem, 1)
    except FetchError as exc:
        boot_error = (exc.reason, exc.attempts)

    if boot_error is not None or boot_resp is None:
        with BronzeRun(SOURCE, 0, run_ts, mode, team_ids=teams, now=clock) as run:
            run.record_error(boot_url, *(boot_error or ("no response", 0)))
        raise IngestAborted(f"bootstrap-static failed ({run.path}); run closed incomplete")

    bootstrap = boot_resp.json()
    gw = _current_gw(bootstrap)
    aborted = False
    with BronzeRun(SOURCE, gw, run_ts, mode, team_ids=teams, now=clock) as run:
        run.write("bootstrap-static.json", boot_resp)
        if mode == "team":  # bootstrap (for the gw folder) + the teams' endpoints only
            for tid in teams:
                _team(client, run, tid)
        elif _fetch(client, run, "fixtures/", "fixtures.json", _check_fixtures) is None:
            aborted = True
        elif mode == "full":
            for tid in teams:
                _team(client, run, tid)
            _shared(client, run, settings, gw, bootstrap)
    if aborted:
        raise IngestAborted(f"fixtures failed ({run.path}); run closed incomplete")
    return run.path


def _team(client, run, tid: int) -> None:
    """One team's endpoints. A 404 on `entry/{id}/` means the team does not exist: the error is
    recorded and the team's other endpoints are skipped (shared data is unaffected)."""
    base = f"entry/{tid}"
    if (
        _fetch(client, run, f"{base}/", f"{base}/entry.json") is None
        and run.errors[-1]["error"] == "HTTP 404"
    ):
        return
    history = _fetch(client, run, f"{base}/history/", f"{base}/history.json", _check_history)
    _fetch(client, run, f"{base}/transfers/", f"{base}/transfers.json")
    if history is not None:
        for row in history.json()["current"]:
            n = int(row["event"])
            _fetch(client, run, f"{base}/event/{n}/picks/", f"{base}/picks/{n}.json")


def _shared(client, run, settings, gw, bootstrap) -> None:
    if gw > 0:
        _fetch(client, run, f"event/{gw}/live/", f"event-live/{gw}.json")

    league_id = int(settings["top100_league_id"])
    top_n = int(settings["top_n"])
    entry_ids = _standings(client, run, league_id, top_n)
    for entry_id in entry_ids:
        if gw > 0:
            _fetch(
                client,
                run,
                f"entry/{entry_id}/event/{gw}/picks/",
                f"top100/picks/{entry_id}.json",
            )
        _fetch(client, run, f"entry/{entry_id}/transfers/", f"top100/transfers/{entry_id}.json")

    # the long one last: a failure here leaves everything above saved
    for element in bootstrap["elements"]:
        pid = int(element["id"])
        _fetch(client, run, f"element-summary/{pid}/", f"element-summary/{pid}.json")


def not_found_teams(manifest: dict) -> list[int]:
    """Team ids whose `entry/{id}/` answered 404 in this run (recorded in `errors`)."""
    found = []
    for err in manifest["errors"]:
        match = _ENTRY_ROOT_URL.search(err["url"])
        if match and err["error"] == "HTTP 404":
            found.append(int(match.group(1)))
    return found


def main(argv: list[str] | None = None) -> int:
    """Exit codes: 0 complete, 2 incomplete (also: a team id the API does not know), 1 aborted,
    3 any other unexpected exception."""
    parser = argparse.ArgumentParser(description="Ingest the public FPL API into bronze.")
    parser.add_argument("--mode", choices=list(MODES), required=True)
    parser.add_argument(
        "--team",
        default=None,
        help="comma-separated team ids: added to the default team in full mode, "
        "the only teams in team mode",
    )
    args = parser.parse_args(argv)
    try:  # reject a bad team id (or --team with daily) before any request
        extra = parse_team_ids(args.team)
        teams_for_run(args.mode, extra)
    except ValueError as exc:
        parser.error(str(exc))  # usage error: exit code 2
    try:
        path = ingest(args.mode, team_ids=extra)
        manifest = json.loads((path / "manifest.json").read_text(encoding="utf-8"))
        summary = (
            f"ingest {args.mode}: {path} files={len(manifest['files'])} "
            f"errors={len(manifest['errors'])} complete={manifest['complete']}"
        )
        complete = bool(manifest["complete"])
        missing = not_found_teams(manifest)
    except IngestAborted as exc:
        print(f"ingest aborted: {exc}", file=sys.stderr)
        return 1
    except Exception as exc:  # noqa: BLE001 - the CLI reports, never dumps a traceback
        print(f"ingest failed unexpectedly: {type(exc).__name__}: {exc}", file=sys.stderr)
        return 3
    print(summary)
    for tid in missing:
        msg = f"team {tid} not found (HTTP 404 on entry/{tid}/); nothing stored for it"
        print(msg, file=sys.stderr)
    return 0 if complete else EXIT_NOT_FOUND


if __name__ == "__main__":
    sys.exit(main())
