"""FPL public API -> bronze. Read-only GETs only. See docs/contracts/bronze.md (sections 3-5).

`make ingest` runs `--mode full`, `make ingest-daily` runs `--mode daily`.
"""

from __future__ import annotations

import argparse
import json
import math
import sys
from collections.abc import Callable
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, Literal

import httpx
import yaml

from fpl_intel.ingest.bronze import BronzeRun, format_ts
from fpl_intel.ingest.http import FetchError, ThrottledClient
from fpl_intel.paths import CONFIG_DIR, load_source_settings

SOURCE = "fpl"
Mode = Literal["daily", "full"]


class IngestAborted(RuntimeError):
    """bootstrap-static or fixtures could not be fetched; the run was closed incomplete."""


def load_team_id() -> int:
    cfg = yaml.safe_load((CONFIG_DIR / "team.yaml").read_text(encoding="utf-8"))
    return int(cfg["team_id"])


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


def ingest(
    mode: Mode,
    client: ThrottledClient | None = None,
    now: datetime | None = None,
) -> Path:
    """Run one ingest and return the new bronze run directory."""
    if mode not in ("daily", "full"):
        raise ValueError(f"mode must be 'daily' or 'full', got {mode!r}")
    # a supplied client carries its own settings (tests lower top_n); default is sources.yaml
    settings = client.settings if client is not None else load_source_settings(SOURCE)
    team_id = load_team_id()
    started = now if now is not None else datetime.now(UTC)
    run_ts = format_ts(started)
    own_client = client is None
    client = client if client is not None else ThrottledClient(settings)
    clock = (lambda: now) if now is not None else (lambda: datetime.now(UTC))
    try:
        return _run(mode, client, settings, team_id, run_ts, clock)
    finally:
        if own_client:
            client.close()


def _run(mode, client, settings, team_id, run_ts, clock) -> Path:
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
        with BronzeRun(SOURCE, 0, run_ts, mode, team_id, now=clock) as run:
            run.record_error(boot_url, *(boot_error or ("no response", 0)))
        raise IngestAborted(f"bootstrap-static failed ({run.path}); run closed incomplete")

    bootstrap = boot_resp.json()
    gw = _current_gw(bootstrap)
    aborted = False
    with BronzeRun(SOURCE, gw, run_ts, mode, team_id, now=clock) as run:
        run.write("bootstrap-static.json", boot_resp)
        if _fetch(client, run, "fixtures/", "fixtures.json", _check_fixtures) is None:
            aborted = True
        elif mode == "full":
            _full(client, run, settings, team_id, gw, bootstrap)
    if aborted:
        raise IngestAborted(f"fixtures failed ({run.path}); run closed incomplete")
    return run.path


def _full(client, run, settings, team_id, gw, bootstrap) -> None:
    base = f"entry/{team_id}"
    _fetch(client, run, f"{base}/", f"{base}/entry.json")
    history = _fetch(client, run, f"{base}/history/", f"{base}/history.json", _check_history)
    _fetch(client, run, f"{base}/transfers/", f"{base}/transfers.json")
    if history is not None:
        for row in history.json()["current"]:
            n = int(row["event"])
            _fetch(client, run, f"{base}/event/{n}/picks/", f"{base}/picks/{n}.json")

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


def main(argv: list[str] | None = None) -> int:
    """Exit codes: 0 complete, 2 incomplete, 1 aborted, 3 any other unexpected exception."""
    parser = argparse.ArgumentParser(description="Ingest the public FPL API into bronze.")
    parser.add_argument("--mode", choices=["daily", "full"], required=True)
    args = parser.parse_args(argv)
    try:
        path = ingest(args.mode)
        manifest = json.loads((path / "manifest.json").read_text(encoding="utf-8"))
        summary = (
            f"ingest {args.mode}: {path} files={len(manifest['files'])} "
            f"errors={len(manifest['errors'])} complete={manifest['complete']}"
        )
        complete = bool(manifest["complete"])
    except IngestAborted as exc:
        print(f"ingest aborted: {exc}", file=sys.stderr)
        return 1
    except Exception as exc:  # noqa: BLE001 - the CLI reports, never dumps a traceback
        print(f"ingest failed unexpectedly: {type(exc).__name__}: {exc}", file=sys.stderr)
        return 3
    print(summary)
    return 0 if complete else 2


if __name__ == "__main__":
    sys.exit(main())
