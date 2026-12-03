"""Small synthetic silver frames and params for the player-points tests.

Params deliberately differ from config/params.yaml (blend 0.75/0.25, short windows, d = 0.4,
recovery over 2 GWs, DC thresholds 8 / 9, bonus scale 0.5) so a test passes only if the code
reads them from params.
"""

from __future__ import annotations

from datetime import UTC, date, datetime

import polars as pl


def params(**sections) -> dict:
    base = {
        "team_strength": {
            "season_weight": 0.75,
            "recent_weight": 0.25,
            "recent_window_gws": 1,
            "home_factor": 1.2,
            "away_factor": 0.8,
            "shrinkage": None,
        },
        "player_attack": {"season_weight": 0.75, "recent_weight": 0.25, "recent_window_gws": 1},
        "minutes": {"window_gws": 2},
        "availability": {
            "status_prob": {"a": 1.0, "d": 0.4, "i": 0.0, "s": 0.0, "u": 0.0, "n": 0.0},
            "recovery_gws": {"a": 2, "d": 2, "i": 2, "s": 1, "n": 2},
            "no_recovery": ["u"],
        },
        "player_rates": {"season_weight": 0.75, "recent_weight": 0.25, "recent_window_gws": 1},
        "defensive_contribution": {"threshold_def": 8, "threshold_mid_fwd": 9},
        "bonus": {"scale": 0.5},
    }
    for name, over in sections.items():
        base[name] = {**base[name], **over}
    return base


PG_SCHEMA = {
    "player_id": pl.Int32,
    "fixture_id": pl.Int32,
    "gw": pl.Int32,
    "team_id": pl.Int32,
    "fixture_finished": pl.Boolean,
    "minutes": pl.Int32,
    "expected_goals": pl.Float64,
    "expected_assists": pl.Float64,
    "assists": pl.Int32,
}


def player_gw(rows: list[tuple]) -> pl.DataFrame:
    """Rows (player_id, fixture_id, gw, club, finished, minutes, xg, xa[, assists])."""
    full = [(*r, 0) if len(r) == 8 else r for r in rows]
    return pl.DataFrame(full, schema=PG_SCHEMA, orient="row")


TG_SCHEMA = {
    "team_id": pl.Int32,
    "fixture_id": pl.Int32,
    "gw": pl.Int32,
    "opponent_team_id": pl.Int32,
    "was_home": pl.Boolean,
    "goals_for": pl.Int32,
    "xg": pl.Float64,
    "xgc": pl.Float64,
    "xa": pl.Float64,
}


def team_gw(matches: list[tuple]) -> pl.DataFrame:
    """Rows from (gw, fixture_id, home, away, xg_h, xg_a, xa_h, xa_a, goals_h, goals_a)."""
    rows = []
    for gw, fid, h, a, xh, xa_, ah, aa, gh, ga in matches:
        rows.append((h, fid, gw, a, True, gh, xh, xa_, ah))
        rows.append((a, fid, gw, h, False, ga, xa_, xh, aa))
    return pl.DataFrame(rows, schema=TG_SCHEMA, orient="row")


def fixtures(rows: list[tuple[int, int | None, int, int]]) -> pl.DataFrame:
    return pl.DataFrame(
        rows,
        schema={"fixture_id": pl.Int32, "gw": pl.Int32, "team_h": pl.Int32, "team_a": pl.Int32},
        orient="row",
    )


def ts(day: int, hour: int) -> datetime:
    return datetime(2026, 8, day, hour, tzinfo=UTC)


PD_SCHEMA = {
    "snapshot_date": pl.Date,
    "snapshot_ts": pl.Datetime("us", "UTC"),
    "player_id": pl.Int32,
    "team_id": pl.Int32,
    "now_cost": pl.Int32,
    "status": pl.Utf8,
    "chance_of_playing_next_round": pl.Int32,
}


def prices_daily(snaps: dict[datetime, list[tuple[int, int, str, int | None]]]) -> pl.DataFrame:
    """{snapshot_ts: [(player_id, club, status, chance)]} -> prices_daily rows (cost 50)."""
    rows = [
        (t.date(), t, pid, club, 50, status, chance)
        for t, players in snaps.items()
        for pid, club, status, chance in players
    ]
    return pl.DataFrame(rows, schema=PD_SCHEMA, orient="row")


def gameweeks(deadlines: dict[int, datetime]) -> pl.DataFrame:
    return pl.DataFrame(
        {"gw": list(deadlines), "deadline_time": list(deadlines.values())},
        schema={"gw": pl.Int32, "deadline_time": pl.Datetime("us", "UTC")},
    )


def players(rows: list[tuple[int, int, str]]) -> pl.DataFrame:
    """(player_id, club, position): silver players (club = latest bootstrap)."""
    return pl.DataFrame(
        rows, schema={"player_id": pl.Int32, "team_id": pl.Int32, "position": pl.Utf8}, orient="row"
    )


def snapshot_date(day: int) -> date:
    return date(2026, 8, day)
