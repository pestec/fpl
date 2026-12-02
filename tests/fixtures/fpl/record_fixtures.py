"""Record the offline test fixtures from the live public FPL API (manual; NOT run by pytest).

    uv run python tests/fixtures/fpl/record_fixtures.py

Public read-only GETs only, through ThrottledClient (about 2 req/s). Never logs in, never POSTs.
Output: tests/fixtures/fpl/api/** following docs/contracts/bronze.md section 7. The script
overwrites the fixture folder's files; the fixtures are committed, so review the diff.
"""

from __future__ import annotations

import json
import shutil
from pathlib import Path

from fpl_intel.ingest.http import ThrottledClient
from fpl_intel.paths import load_source_settings

OUT = Path(__file__).resolve().parent / "api"
TEAM_ID = 312597
LEAGUE_ID = 314
TOP_N = 3
TRANSFERS_KEEP = 10
REDACTED = "REDACTED"

SCRUB_ANYWHERE = {"player_name", "player_first_name", "player_last_name", "entry_name"}
SCRUB_ENTRY = {
    "name",
    "player_region_name",
    "player_region_iso_code_short",
    "player_region_iso_code_long",
}


def scrub(node, keys: set[str]):
    """Replace the given keys with REDACTED at every depth."""
    if isinstance(node, dict):
        return {k: (REDACTED if k in keys else scrub(v, keys)) for k, v in node.items()}
    if isinstance(node, list):
        return [scrub(v, keys) for v in node]
    return node


def scrub_entry(entry: dict) -> dict:
    """entry/{id}/entry.json: scrub everywhere, plus top-level team name and region fields."""
    out = scrub(entry, SCRUB_ANYWHERE)
    for key in SCRUB_ENTRY:
        if key in out:
            out[key] = REDACTED
    if "player_region_id" in out:
        out["player_region_id"] = 0
    # private leagues (league_type "x"); system/public ("s") keep their names
    for group in (out.get("leagues") or {}).values():
        if not isinstance(group, list):
            continue
        for league in group:
            if league.get("league_type") == "x":
                league["name"] = REDACTED
                if league.get("short_name") is not None:
                    league["short_name"] = REDACTED
                if "admin_entry" in league:
                    league["admin_entry"] = 0  # the organiser's entry id identifies a person
    return out


def save(rel: str, data) -> None:
    path = OUT / rel
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data, separators=(",", ":"), ensure_ascii=False), encoding="utf-8")


def main() -> None:
    settings = load_source_settings("fpl")
    if OUT.exists():
        shutil.rmtree(OUT)

    with ThrottledClient(settings) as client:

        def fetch(path: str):
            response = client.get(path)
            response.raise_for_status()
            return response.json()

        bootstrap = fetch("bootstrap-static/")
        gw = next(e["id"] for e in bootstrap["events"] if e["is_current"])
        fixtures = fetch("fixtures/")
        live = fetch(f"event/{gw}/live/")

        entry = fetch(f"entry/{TEAM_ID}/")
        history = fetch(f"entry/{TEAM_ID}/history/")
        transfers = fetch(f"entry/{TEAM_ID}/transfers/")
        save(f"entry/{TEAM_ID}/entry.json", scrub_entry(entry))
        save(f"entry/{TEAM_ID}/history.json", scrub(history, SCRUB_ANYWHERE))
        save(f"entry/{TEAM_ID}/transfers.json", transfers)

        keep: set[int] = set()
        for row in history["current"]:
            picks = fetch(f"entry/{TEAM_ID}/event/{row['event']}/picks/")
            save(f"entry/{TEAM_ID}/event/{row['event']}/picks.json", picks)
            if row["event"] == gw:
                keep |= {p["element"] for p in picks["picks"]}

        standings = fetch(f"leagues-classic/{LEAGUE_ID}/standings/?page_standings=1")
        standings["standings"]["results"] = standings["standings"]["results"][:TOP_N]
        standings["standings"]["has_next"] = False
        if "new_entries" in standings:
            standings["new_entries"]["results"] = []
            standings["new_entries"]["has_next"] = False
        top_ids = [r["entry"] for r in standings["standings"]["results"]]
        save(
            f"leagues-classic/{LEAGUE_ID}/standings/page-1.json",
            scrub(standings, SCRUB_ANYWHERE),
        )

        for entry_id in top_ids:
            picks = fetch(f"entry/{entry_id}/event/{gw}/picks/")
            save(f"entry/{entry_id}/event/{gw}/picks.json", picks)
            keep |= {p["element"] for p in picks["picks"]}
            top_transfers = fetch(f"entry/{entry_id}/transfers/")
            # keep the newest transfers whatever order the API lists them in
            top_transfers.sort(key=lambda t: t["time"])
            save(f"entry/{entry_id}/transfers.json", top_transfers[-TRANSFERS_KEEP:])

        # at least one player per club (lowest id of each team)
        by_team: dict[int, int] = {}
        for el in sorted(bootstrap["elements"], key=lambda e: e["id"]):
            by_team.setdefault(el["team"], el["id"])
        keep |= set(by_team.values())

        bootstrap["elements"] = [e for e in bootstrap["elements"] if e["id"] in keep]
        live["elements"] = [e for e in live["elements"] if e["id"] in keep]
        save("bootstrap-static.json", scrub(bootstrap, SCRUB_ANYWHERE))
        save("fixtures.json", fixtures)
        save(f"event/{gw}/live.json", live)

        for element_id in sorted(keep):
            save(f"element-summary/{element_id}.json", fetch(f"element-summary/{element_id}/"))

    print(f"recorded GW{gw}; {len(keep)} elements kept; top entries {top_ids}")


if __name__ == "__main__":
    main()
