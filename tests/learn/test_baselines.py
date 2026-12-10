"""RB-004 baselines (`learn/baselines.py`): hand-checkable synthetic cases, offline."""

from __future__ import annotations

import json
from datetime import UTC, datetime

import polars as pl
import pytest

from fpl_intel.learn import baselines as bl


def _pg(rows):
    """player_gw rows: (player_id, gw, minutes, total_points, finished)."""
    return pl.DataFrame(
        rows,
        schema={
            "player_id": pl.Int32,
            "gw": pl.Int32,
            "minutes": pl.Int32,
            "total_points": pl.Int32,
            "fixture_finished": pl.Boolean,
        },
        orient="row",
    )


# player 1: GW1 90' 2 pts; GW2 a double (90' 3 pts, 0' 4 pts); GW3 unfinished (ignored).
# player 2: GW1 0' 0 pts.
PG = _pg(
    [
        (1, 1, 90, 2, True),
        (1, 2, 90, 3, True),
        (1, 2, 0, 4, True),
        (1, 3, 90, 9, False),
        (2, 1, 0, 0, True),
    ]
)


def _val(frame: pl.DataFrame, col: str, pid: int) -> float:
    return frame.filter(pl.col("player_id") == pid)[col][0]


def test_window_is_capped_at_gw1() -> None:
    assert bl.window(6, 6) == [1, 2, 3, 4, 5]
    assert bl.window(10, 6) == [4, 5, 6, 7, 8, 9]
    assert bl.window(2, 6) == [1]


def test_b1_mean_points_zeros_included_doubles_summed() -> None:
    b1 = bl.b1_form(PG, 4, 6)  # window GW1-3 (3 GWs); GW3 is unfinished -> 0
    assert _val(b1, "b1", 1) == pytest.approx((2 + 3 + 4) / 3)
    assert _val(b1, "b1", 2) == 0.0


def test_b2_points_per_appearance_times_share_played() -> None:
    b2 = bl.b2_ppg_minutes(PG, 4, 6)
    # 9 pts over 2 appearances (minutes > 0) x played in 2 of 3 window GWs
    assert _val(b2, "b2", 1) == pytest.approx(9 / 2 * 2 / 3)
    assert _val(b2, "b2", 2) == 0.0  # no appearance


def test_b2_uses_only_gws_before_the_target() -> None:
    b2 = bl.b2_ppg_minutes(PG, 2, 6)  # GW1 only
    assert _val(b2, "b2", 1) == pytest.approx(2.0)


def test_p60_rate_share_of_window_gws_with_a_long_match() -> None:
    r = bl.p60_rate(PG, 4, 6, 60)
    assert _val(r, "p60_rate", 1) == pytest.approx(2 / 3)
    assert _val(r, "p60_rate", 2) == 0.0


def test_cs_rate_club_share_and_league_fallback() -> None:
    tg = pl.DataFrame(
        {
            "team_id": [1, 1, 2, 3, 3],
            "gw": [1, 2, 9, 1, 2],
            "goals_against": [0, 1, 0, 0, None],
        },
        schema={"team_id": pl.Int32, "gw": pl.Int32, "goals_against": pl.Int32},
    )
    r = bl.cs_rate(tg, 3, 6)
    assert _val_club(r, 1) == pytest.approx(0.5)
    assert _val_club(r, 3) == pytest.approx(1.0)  # the null (unfinished) row is skipped
    assert _val_club(r, 2) == pytest.approx(2 / 3)  # no window fixture: league share


def _val_club(frame: pl.DataFrame, club: int) -> float:
    return frame.filter(pl.col("club_id") == club)["cs_rate"][0]


# --- B3 ------------------------------------------------------------------------------------------


def _doc(next_gw: int, eps: dict[int, str]) -> dict:
    return {
        "events": [{"id": next_gw - 1, "is_next": False}, {"id": next_gw, "is_next": True}],
        "elements": [{"id": k, "ep_next": v} for k, v in eps.items()],
    }


def _ts(day: int, hour: int = 12) -> datetime:
    return datetime(2026, 12, day, hour, tzinfo=UTC)


def test_b3_takes_latest_snapshot_before_the_deadline() -> None:
    snaps = [
        (_ts(2), _doc(14, {1: "3.0"})),
        (_ts(4), _doc(14, {1: "4.5", 2: "1.0"})),
        (_ts(6), _doc(15, {1: "9.9"})),  # after the deadline
    ]
    b3 = bl.b3_ep_next(snaps, 14, _ts(5))
    assert b3 is not None
    assert dict(zip(b3["player_id"], b3["b3"], strict=True)) == {1: 4.5, 2: 1.0}


def test_b3_none_without_a_snapshot_for_that_gw() -> None:
    snaps = [(_ts(2), _doc(14, {1: "3.0"}))]
    assert bl.b3_ep_next(snaps, 15, _ts(9)) is None  # latest snapshot's next event is 14
    assert bl.b3_ep_next(snaps, 14, _ts(1)) is None  # nothing before the deadline
    assert bl.b3_ep_next([], 14, _ts(9)) is None


def test_bootstrap_snapshots_read_from_bronze(tmp_path) -> None:
    for stamp, doc in (
        ("20261204T120000Z", _doc(14, {1: "4.0"})),
        ("20261202T120000Z", _doc(14, {1: "2.0"})),
    ):
        d = tmp_path / "fpl" / "13" / stamp
        d.mkdir(parents=True)
        (d / "bootstrap-static.json").write_text(json.dumps(doc), encoding="utf-8")
    snaps = bl.bootstrap_snapshots(tmp_path)
    assert [ts for ts, _ in snaps] == [_ts(2), _ts(4)]
    b3 = bl.b3_ep_next(snaps, 14, _ts(5))
    assert b3["b3"].to_list() == [4.0]
    assert bl.bootstrap_snapshots(tmp_path / "missing") == []
    assert bl.bootstrap_snapshots(None) == []


# --- picks ---------------------------------------------------------------------------------------


def _write_picks(root, stamp: str, team: int, gw: int, captain: int) -> None:
    d = root / "fpl" / str(gw) / stamp / "entry" / str(team) / "picks"
    d.mkdir(parents=True, exist_ok=True)
    picks = [{"element": 100 + i, "position": i, "is_captain": 100 + i == captain} for i in (1, 2)]
    (d / f"{gw}.json").write_text(json.dumps({"picks": picks}), encoding="utf-8")


def test_own_picks_latest_snapshot_per_gw(tmp_path) -> None:
    _write_picks(tmp_path, "20261201T000000Z", 7, 5, captain=101)
    _write_picks(tmp_path, "20261203T000000Z", 7, 5, captain=102)  # later: wins
    _write_picks(tmp_path, "20261203T000000Z", 7, 6, captain=101)
    _write_picks(tmp_path, "20261203T000000Z", 8, 6, captain=101)  # another team
    p = bl.own_picks(tmp_path, 7)
    assert p.columns == list(bl.PICK_COLS)
    assert p["gw"].to_list() == [5, 5, 6, 6]
    caps = p.filter(pl.col("is_captain"))
    assert dict(zip(caps["gw"], caps["player_id"], strict=True)) == {5: 102, 6: 101}
    assert set(p["group"]) == {"7"}
    assert bl.own_picks(None, 7).height == 0


def test_team_picks_public_from_silver_without_own_team(tmp_path) -> None:
    _write_picks(tmp_path, "20261203T000000Z", 7, 6, captain=101)
    pub = pl.DataFrame(
        {
            "gw": [6, 6, 6],
            "entry_id": [7, 9, 9],
            "slot": [1, 1, 2],
            "player_id": [101, 201, 202],
            "is_captain": [True, True, False],
        }
    )
    picks = bl.team_picks({bl.PUBLIC_PICKS_TABLE: pub}, tmp_path, 7)
    assert picks.filter(pl.col("group") == "public")["entry_id"].unique().to_list() == [9]
    assert picks.filter(pl.col("group") == "7").height == 2
    assert bl.team_picks({}, None, 7).height == 0


def test_goals_against_from_the_opponent_when_absent() -> None:
    tg = pl.DataFrame(
        {"team_id": [1, 2, 3, 4], "fixture_id": [10, 10, 11, 11], "goals_for": [2, 0, 1, 1]}
    )
    out = bl.with_goals_against(tg).sort("team_id")
    assert out["goals_against"].to_list() == [0, 2, 1, 1]
    assert bl.with_goals_against(out.drop("goals_for")).equals(out.drop("goals_for"))
