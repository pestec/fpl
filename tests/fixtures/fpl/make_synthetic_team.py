"""Write the synthetic second team used by the multi-team tests (manual; NOT run by pytest).

    uv run python tests/fixtures/fpl/make_synthetic_team.py

The team id is obviously fictional (above any real id) and every value is invented: a different
squad drawn from the recorded players, made-up points and ranks, a placeholder team name and no
personal fields. Output: tests/fixtures/fpl/api/entry/{SYNTHETIC_TEAM_ID}/ in the same layout as
the recorded team. Deterministic (seeded). `record_fixtures.py` wipes the whole api folder, so rerun
this script after re-recording.
"""

from __future__ import annotations

import json
import random
from pathlib import Path

OUT = Path(__file__).resolve().parent / "api"
SYNTHETIC_TEAM_ID = 99000001
TEAM_NAME = "Synthetic Test FC"
SEED = 99000001
GWS = range(1, 14)

# (element id, element_type). Valid squad: 2 GKP, 5 DEF, 5 MID, 3 FWD, at most 2 per club.
GKP = [(29, 1), (57, 1)]
DEF = [(4, 2), (8, 2), (566, 2), (91, 2), (501, 2)]
MID_FINAL = [(154, 3), (183, 3), (42, 3), (21, 3), (240, 3)]
MID_EARLY = [(260, 3), (183, 3), (42, 3), (21, 3), (240, 3)]  # 154 replaces 260 at gw 9
FWD = [(165, 4), (346, 4), (379, 4)]
TRANSFER_GW = 9
CAPTAIN, VICE = 165, 154
WILDCARD_GW = 5
TRANSFERS = [  # invented moves: (event, element_in, in_cost, element_out, out_cost, time)
    (9, 154, 95, 260, 61, "2026-10-31T10:30:00.000000Z"),
    (5, 240, 49, 155, 66, "2026-09-12T09:15:00.000000Z"),
]


def picks_for(gw: int) -> list[dict]:
    mid = MID_FINAL if gw >= TRANSFER_GW else MID_EARLY
    # XI 4-4-2-ish: GKP 29, DEF 4 8 566 91, MID x4, FWD 165 346; bench 57 501 240-or-last mid 379
    xi = [GKP[0], DEF[0], DEF[1], DEF[2], DEF[3], mid[0], mid[1], mid[2], mid[3], FWD[0], FWD[1]]
    bench = [GKP[1], DEF[4], mid[4], FWD[2]]
    vice = VICE if gw >= TRANSFER_GW else mid[0]  # 154 is not owned before the transfer
    out = []
    for slot, (element, etype) in enumerate(xi + bench, start=1):
        cap = element == CAPTAIN
        out.append(
            {
                "element": element,
                "position": slot,
                "multiplier": 2 if cap else (1 if slot <= 11 else 0),
                "is_captain": cap,
                "is_vice_captain": element == vice,
                "element_type": etype,
            }
        )
    return out


def save(rel: str, data) -> None:
    target = OUT / rel
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(json.dumps(data, separators=(",", ":")), encoding="utf-8")


def main() -> None:
    rng = random.Random(SEED)
    base = f"entry/{SYNTHETIC_TEAM_ID}"
    current, total, value, bank = [], 0, 1000, 0
    for gw in GWS:
        points = rng.randint(30, 90)
        total += points
        value += rng.choice([0, 1, 2])
        bank = rng.choice([0, 4, 9, 14])
        moved = 15 if gw == WILDCARD_GW else (1 if gw in (TRANSFER_GW,) else 0)
        current.append(
            {
                "event": gw,
                "points": points,
                "total_points": total,
                "rank": rng.randint(500_000, 6_000_000),
                "rank_sort": rng.randint(500_000, 6_000_000),
                "overall_rank": rng.randint(500_000, 6_000_000),
                "percentile_rank": rng.choice([5, 10, 20, 35, 50]),
                "overall_rank_percentage": "5",
                "bank": bank,
                "value": value,
                "event_transfers": moved,
                "event_transfers_cost": 0,
                "points_on_bench": rng.randint(0, 12),
            }
        )
    save(
        f"{base}/entry.json",
        {
            "id": SYNTHETIC_TEAM_ID,
            "joined_time": "2026-07-01T00:00:00.000000Z",
            "started_event": 1,
            "favourite_team": None,
            "player_first_name": "REDACTED",
            "player_last_name": "REDACTED",
            "player_region_id": 0,
            "player_region_name": "REDACTED",
            "years_active": 1,
            "current_event": 13,
            "leagues": {"classic": [], "h2h": [], "cup": {}, "cup_matches": []},
            "name": TEAM_NAME,
            "last_deadline_bank": bank,
            "last_deadline_value": value,
            "summary_overall_points": total,
            "summary_event_points": 0,
        },
    )
    save(
        f"{base}/history.json",
        {
            "current": current,
            "past": [],
            "chips": [
                {"name": "wildcard", "time": "2026-09-12T09:00:00.000000Z", "event": WILDCARD_GW}
            ],
        },
    )
    save(
        f"{base}/transfers.json",
        [
            {
                "element_in": e_in,
                "element_in_cost": c_in,
                "element_out": e_out,
                "element_out_cost": c_out,
                "entry": SYNTHETIC_TEAM_ID,
                "event": event,
                "time": time,
            }
            for event, e_in, c_in, e_out, c_out, time in sorted(TRANSFERS, reverse=True)
        ],
    )
    for row in current:
        gw = row["event"]
        save(
            f"{base}/event/{gw}/picks.json",
            {
                "active_chip": "wildcard" if gw == WILDCARD_GW else None,
                "automatic_subs": [],
                "entry_history": {k: row[k] for k in row},
                "picks": picks_for(gw),
            },
        )
    print(f"wrote {base} ({len(list(GWS))} gameweeks)")


if __name__ == "__main__":
    main()
