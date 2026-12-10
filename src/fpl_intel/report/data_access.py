"""Read-only data layer for the dashboard.

Pages read data only through this module. Every function returns a Polars frame shaped as the
silver contract table (`docs/contracts/silver.md`). A table is read from the silver Parquet under
`silver_dir()` when that file exists; otherwise (or when `FPL_APP_SOURCE=fixtures`) it is mapped
from the recorded fixtures under `tests/fixtures/fpl/api/`. Columns the fixtures cannot fill are
null, never guessed. No network, no writes; only `fpl_intel.paths` is imported from the package.
"""

from __future__ import annotations

import json
import os
from functools import cache
from pathlib import Path
from typing import Any

import polars as pl

from fpl_intel.paths import REPO_ROOT, silver_dir, team_id

FIXTURE_API = REPO_ROOT / "tests" / "fixtures" / "fpl" / "api"
SOURCE_ENV = "FPL_APP_SOURCE"
TABLES = ("teams", "gameweeks", "players", "fixtures", "player_gw", "entry_squad")

I32, F64, UTF, BOOL = pl.Int32, pl.Float64, pl.Utf8, pl.Boolean
TS = pl.Datetime("us", "UTC")

_INT_STATS = [
    "goals_scored", "assists", "clean_sheets", "goals_conceded", "own_goals", "penalties_saved",
    "penalties_missed", "yellow_cards", "red_cards", "saves", "bonus", "bps",
]  # fmt: skip
_DEF_STATS = ["defensive_contribution", "clearances_blocks_interceptions", "recoveries", "tackles"]
_XG = [
    "expected_goals",
    "expected_assists",
    "expected_goal_involvements",
    "expected_goals_conceded",
]
_ICT = ["influence", "creativity", "threat", "ict_index"]

SCHEMAS: dict[str, dict[str, Any]] = {
    "teams": {
        "team_id": I32, "code": I32, "name": UTF, "short_name": UTF, "strength": I32,
        "strength_attack_home": I32, "strength_attack_away": I32,
        "strength_defence_home": I32, "strength_defence_away": I32,
        "strength_overall_home": I32, "strength_overall_away": I32, "bronze_run_ts": UTF,
    },
    "gameweeks": {
        "gw": I32, "name": UTF, "deadline_time": TS, "finished": BOOL, "data_checked": BOOL,
        "is_previous": BOOL, "is_current": BOOL, "is_next": BOOL, "n_fixtures": I32,
        "total_players": I32, "bronze_run_ts": UTF,
    },
    "players": {
        "player_id": I32, "code": I32, "web_name": UTF, "first_name": UTF, "second_name": UTF,
        "team_id": I32, "position": UTF, "now_cost": I32, "cost_change_start": I32,
        "cost_change_event": I32, "status": UTF, "chance_of_playing_this_round": I32,
        "chance_of_playing_next_round": I32, "news": UTF, "news_added": TS,
        "selected_by_percent": F64, "form": F64, "points_per_game": F64, "ep_this": F64,
        "ep_next": F64, "total_points": I32, "minutes": I32, "starts": I32,
        **dict.fromkeys(_INT_STATS, I32), **dict.fromkeys(_XG, F64),
        **dict.fromkeys(_DEF_STATS, I32), **dict.fromkeys(_ICT, F64),
        "penalties_order": I32, "corners_and_indirect_freekicks_order": I32,
        "direct_freekicks_order": I32, "transfers_in_event": I32, "transfers_out_event": I32,
        "bronze_run_ts": UTF,
    },
    "fixtures": {
        "fixture_id": I32, "code": I32, "gw": I32, "kickoff_time": TS, "team_h": I32,
        "team_a": I32, "team_h_score": I32, "team_a_score": I32, "team_h_difficulty": I32,
        "team_a_difficulty": I32, "started": BOOL, "finished": BOOL,
        "finished_provisional": BOOL, "bronze_run_ts": UTF,
    },
    "player_gw": {
        "player_id": I32, "fixture_id": I32, "gw": I32, "kickoff_time": TS, "team_id": I32,
        "opponent_team_id": I32, "was_home": BOOL, "fixture_finished": BOOL, "minutes": I32,
        "starts": I32, "total_points": I32, **dict.fromkeys(_INT_STATS, I32),
        **dict.fromkeys(_DEF_STATS, I32), **dict.fromkeys(_XG, F64), **dict.fromkeys(_ICT, F64),
        "value": I32, "selected": I32, "transfers_in": I32, "transfers_out": I32,
        "transfers_balance": I32, "bronze_run_ts": UTF,
    },
    "entry_squad": {
        "team_id": I32, "gw": I32, "slot": I32, "player_id": I32, "position": UTF,
        "club_id": I32, "is_captain": BOOL, "is_vice_captain": BOOL, "multiplier": I32,
        "purchase_price": I32, "purchase_gw": I32, "purchase_source": UTF, "now_cost": I32,
        "sell_price": I32, "bronze_run_ts": UTF,
    },
}  # fmt: skip

_POS = {1: "GKP", 2: "DEF", 3: "MID", 4: "FWD"}


# --- source selection ----------------------------------------------------------------------
def _mode() -> str:
    mode = os.environ.get(SOURCE_ENV, "auto").strip().lower()
    if mode not in ("auto", "silver", "fixtures"):
        raise ValueError(f"{SOURCE_ENV} must be silver|fixtures|auto, got {mode!r}")
    return mode


def _silver_file(table: str) -> Path:
    return silver_dir() / f"{table}.parquet"


def _use_silver(table: str) -> bool:
    mode = _mode()
    if mode == "fixtures":
        return False
    if mode == "silver":
        if not _silver_file(table).is_file():
            raise FileNotFoundError(f"{SOURCE_ENV}=silver but {_silver_file(table)} is missing")
        return True
    return _silver_file(table).is_file()


class UnknownTeamError(LookupError):
    """The requested team has no rows in silver and no recorded fixtures."""


def _fixture_gw(tid: int | None = None) -> int:
    """The GW of the recorded picks the fixtures represent (highest recorded event folder)."""
    tid = team_id() if tid is None else tid
    base = FIXTURE_API / "entry" / str(tid) / "event"
    if not base.is_dir():
        raise UnknownTeamError(f"team {tid} has no recorded fixtures under {base}")
    return max(int(p.name) for p in base.iterdir() if p.is_dir() and p.name.isdigit())


def source(table: str) -> str:
    """Label of where `table` is read from right now: `silver` or `recorded fixtures (GW13)`."""
    if table not in TABLES:
        raise KeyError(table)
    return "silver" if _use_silver(table) else f"recorded fixtures (GW{_fixture_gw()})"


# --- fixture readers -----------------------------------------------------------------------
def _json(rel: str) -> Any:
    return json.loads((FIXTURE_API / rel).read_text(encoding="utf-8"))


def _frame(table: str, records: list[dict[str, Any]]) -> pl.DataFrame:
    """Build a frame with the contract columns, casting API strings; missing keys are null."""
    cols = []
    for name, dtype in SCHEMAS[table].items():
        vals = [r.get(name) for r in records]
        if dtype == TS:
            s = pl.Series(name, vals, dtype=pl.Utf8).str.to_datetime(
                format="%Y-%m-%dT%H:%M:%S%.fZ", time_unit="us", time_zone="UTC"
            )
        elif dtype == F64:
            s = pl.Series(name, [None if v is None else float(v) for v in vals], dtype=F64)
        else:
            s = pl.Series(name, vals, dtype=dtype)
        cols.append(s)
    return pl.DataFrame(cols)


@cache
def _bootstrap() -> dict[str, Any]:
    return _json("bootstrap-static.json")


def _teams_fx() -> pl.DataFrame:
    recs = [{**t, "team_id": t["id"]} for t in _bootstrap()["teams"]]
    return _frame("teams", recs).sort("team_id")


def _gameweeks_fx() -> pl.DataFrame:
    counts: dict[int, int] = {}
    for f in _json("fixtures.json"):
        if f["event"] is not None:
            counts[f["event"]] = counts.get(f["event"], 0) + 1
    evs = _bootstrap()["events"]
    total = _bootstrap()["total_players"]
    recs = [
        {**e, "gw": e["id"], "n_fixtures": counts.get(e["id"], 0), "total_players": total}
        for e in evs
    ]
    return _frame("gameweeks", recs).sort("gw")


def _players_fx() -> pl.DataFrame:
    recs = [
        {**e, "player_id": e["id"], "team_id": e["team"], "position": _POS[e["element_type"]]}
        for e in _bootstrap()["elements"]
    ]
    return _frame("players", recs).sort("player_id")


def _fixtures_fx() -> pl.DataFrame:
    recs = [{**f, "fixture_id": f["id"], "gw": f["event"]} for f in _json("fixtures.json")]
    return _frame("fixtures", recs).sort("fixture_id")


def _player_gw_fx() -> pl.DataFrame:
    by_id = {f["id"]: f for f in _json("fixtures.json")}
    recs: list[dict[str, Any]] = []
    for path in sorted((FIXTURE_API / "element-summary").glob("*.json")):
        for h in json.loads(path.read_text(encoding="utf-8"))["history"]:
            fx = by_id.get(h["fixture"])
            team = None if fx is None else (fx["team_h"] if h["was_home"] else fx["team_a"])
            recs.append(
                {
                    **h,
                    "player_id": h["element"],
                    "fixture_id": h["fixture"],
                    "gw": h["round"],
                    "team_id": team,
                    "opponent_team_id": h["opponent_team"],
                    "fixture_finished": None if fx is None else fx["finished"],
                }
            )
    return _frame("player_gw", recs).sort("player_id", "fixture_id")


def _entry_squad_fx(tid: int | None = None) -> pl.DataFrame:
    tid = team_id() if tid is None else tid
    gw = _fixture_gw(tid)
    picks = _json(f"entry/{tid}/event/{gw}/picks.json")["picks"]
    by_id = {e["id"]: e for e in _bootstrap()["elements"]}
    recs = [
        {
            "team_id": tid,
            "gw": gw,
            "slot": p["position"],
            "player_id": p["element"],
            "position": _POS[p["element_type"]],
            "club_id": by_id[p["element"]]["team"],
            "is_captain": p["is_captain"],
            "is_vice_captain": p["is_vice_captain"],
            "multiplier": p["multiplier"],
            "now_cost": by_id[p["element"]]["now_cost"],
            # purchase_price / purchase_gw / purchase_source / sell_price: not derivable here.
        }
        for p in picks
    ]
    return _frame("entry_squad", recs).sort("player_id")


_FIXTURE_BUILDERS = {
    "teams": _teams_fx,
    "gameweeks": _gameweeks_fx,
    "players": _players_fx,
    "fixtures": _fixtures_fx,
    "player_gw": _player_gw_fx,
    "entry_squad": _entry_squad_fx,
}


def _load(table: str) -> pl.DataFrame:
    if _use_silver(table):
        return pl.read_parquet(_silver_file(table))
    return _FIXTURE_BUILDERS[table]()


# --- public API ----------------------------------------------------------------------------
def teams() -> pl.DataFrame:
    return _load("teams")


def gameweeks() -> pl.DataFrame:
    return _load("gameweeks")


def players() -> pl.DataFrame:
    return _load("players")


def fixtures() -> pl.DataFrame:
    return _load("fixtures")


def player_gw(player_id: int | None = None) -> pl.DataFrame:
    df = _load("player_gw")
    return df if player_id is None else df.filter(pl.col("player_id") == player_id)


def _team_rows(table: str, tid: int | None) -> pl.DataFrame:
    """`table` filtered to one team (default: the resolver's); clear error when it has no rows."""
    tid = team_id() if tid is None else tid
    if _use_silver(table):
        df = pl.read_parquet(_silver_file(table)).filter(pl.col("team_id") == tid)
        if df.height == 0:
            raise UnknownTeamError(f"team {tid} has no rows in silver.{table}")
        return df
    if table == "entry_squad":
        return _entry_squad_fx(tid)
    raise UnknownTeamError(f"team {tid}: silver.{table} is not built and has no recorded fixtures")


def entry_squad(team_id: int | None = None) -> pl.DataFrame:
    return _team_rows("entry_squad", team_id)


def entry_gw(team_id: int | None = None) -> pl.DataFrame:
    return _team_rows("entry_gw", team_id)
