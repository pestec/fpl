"""Test bronze for the entry files (bronze contract section 3), mapped from the recorded fixtures.

Called by `write_run` inside every bronze run (see tests/transform/conftest.py).
"""

from __future__ import annotations

import json
from pathlib import Path

import httpx

from fpl_intel.ingest.bronze import BronzeRun

API = Path(__file__).resolve().parents[1] / "fixtures" / "fpl" / "api"
BASE = "https://fantasy.premierleague.com/api"
TEAM_ID = 312597


def resp(url: str, obj) -> httpx.Response:
    return httpx.Response(
        200, content=json.dumps(obj).encode("utf-8"), request=httpx.Request("GET", url)
    )


def load(rel: str):
    return json.loads((API / rel).read_text(encoding="utf-8"))


def write_extra_run(run_ts: str, files: dict[str, object], *, gw: int = 13, mode: str = "full"):
    """Write one extra bronze run holding only `files` (rel path -> JSON object).

    Later runs shadow earlier copies of the same path, so tests override single files.
    """
    with BronzeRun("fpl", gw, run_ts, mode, TEAM_ID) as run:
        for rel, obj in files.items():
            run.write(rel, resp(f"{BASE}/{rel}", obj))


def write(run: BronzeRun) -> None:
    base = f"entry/{TEAM_ID}"
    for name in ("entry", "history", "transfers"):
        run.write(f"{base}/{name}.json", resp(f"{BASE}/{base}/", load(f"{base}/{name}.json")))
    for gw in range(1, 14):
        run.write(
            f"{base}/picks/{gw}.json",
            resp(f"{BASE}/{base}/event/{gw}/picks/", load(f"{base}/event/{gw}/picks.json")),
        )
