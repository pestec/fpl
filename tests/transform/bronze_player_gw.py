"""Extra bronze for player_gw tests: element-summary/{id}.json from the recorded fixtures."""

from __future__ import annotations

from pathlib import Path

import httpx

from fpl_intel.ingest.bronze import BronzeRun

_DIR = Path(__file__).resolve().parents[1] / "fixtures" / "fpl" / "api" / "element-summary"
_BASE = "https://fantasy.premierleague.com/api/element-summary"


def write(run: BronzeRun) -> None:
    for path in sorted(_DIR.glob("*.json"), key=lambda p: int(p.stem)):
        url = f"{_BASE}/{path.stem}/"
        resp = httpx.Response(200, content=path.read_bytes(), request=httpx.Request("GET", url))
        run.write(f"element-summary/{path.stem}.json", resp)
