"""Test bronze for the top-N files (bronze contract section 3), mapped from the recorded fixtures.

Called by `write_run` inside every bronze run (see tests/transform/conftest.py).
"""

from __future__ import annotations

import json
from pathlib import Path

import httpx

from fpl_intel.ingest.bronze import BronzeRun

API = Path(__file__).resolve().parents[1] / "fixtures" / "fpl" / "api"
BASE = "https://fantasy.premierleague.com/api"


def resp(url: str, obj) -> httpx.Response:
    return httpx.Response(
        200, content=json.dumps(obj).encode("utf-8"), request=httpx.Request("GET", url)
    )


def load(rel: str):
    return json.loads((API / rel).read_text(encoding="utf-8"))


def write(run: BronzeRun) -> None:
    standings = load("leagues-classic/314/standings/page-1.json")
    run.write(
        "top100/standings/1.json",
        resp(f"{BASE}/leagues-classic/314/standings/?page_standings=1", standings),
    )
    for rec in standings["standings"]["results"]:
        eid = rec["entry"]
        run.write(
            f"top100/picks/{eid}.json",
            resp(f"{BASE}/entry/{eid}/event/13/picks/", load(f"entry/{eid}/event/13/picks.json")),
        )
        run.write(
            f"top100/transfers/{eid}.json",
            resp(f"{BASE}/entry/{eid}/transfers/", load(f"entry/{eid}/transfers.json")),
        )
