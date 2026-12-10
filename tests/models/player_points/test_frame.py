"""Per-player-per-fixture frame: doubles, blanks, transfers, availability by GW, hand values."""

from __future__ import annotations

import polars as pl
import pytest

from fpl_intel.models import player_points
from fpl_intel.models.player_points import frame as fr
from tests.models.player_points.synth import (
    fixtures,
    gameweeks,
    params,
    player_gw,
    players,
    prices_daily,
    snapshot_date,
    team_gw,
    ts,
)

# History (GW1-2, as_of_gw = 2). Clubs 1-4.
# GW1: f10 1 v 2 (xG 1.0-0.5, xA 0.5-0.4, 2-1), f11 3 v 4 (0.8-0.8, 0.6-0.6, 1-1)
# GW2: f20 2 v 1 (1.5-2.0, 1.0-1.0, 0-1),      f21 4 v 3 (1.0-1.0, 0.5-0.5, 1-0)
TG = team_gw(
    [
        (1, 10, 1, 2, 1.0, 0.5, 0.5, 0.4, 2, 1),
        (1, 11, 3, 4, 0.8, 0.8, 0.6, 0.6, 1, 1),
        (2, 20, 2, 1, 1.5, 2.0, 1.0, 1.0, 0, 1),
        (2, 21, 4, 3, 1.0, 1.0, 0.5, 0.5, 1, 0),
    ]
)
PG = player_gw(
    [
        # (player, fixture, gw, club at match, finished, minutes, xg, xa, assists)
        (101, 10, 1, 1, True, 90, 0.6, 0.2, 1),
        (101, 20, 2, 1, True, 90, 0.9, 0.1, 0),
        (102, 10, 1, 2, True, 90, 0.3, 0.0, 0),  # 102 played for club 2 ...
        (102, 20, 2, 2, True, 90, 0.3, 0.3, 0),
        (103, 10, 1, 2, True, 90, 0.0, 0.0, 0),
        (103, 20, 2, 2, True, 0, 0.0, 0.0, 0),
        (104, 11, 1, 3, True, 30, 0.0, 0.0, 0),
        (104, 21, 2, 3, True, 0, 0.0, 0.0, 0),
    ]
)
# Horizon GW3-4: club 1 double in GW3 (f30, f31), club 4 blank in GW3; f50 is outside the
# horizon and f99 is unscheduled.
FX = fixtures([(30, 3, 1, 2), (31, 3, 3, 1), (40, 4, 4, 2), (41, 4, 1, 3), (50, 5, 1, 4)])
FX = pl.concat([FX, fixtures([(99, None, 2, 4)])])
PLAYERS = players(
    [(101, 1, "FWD"), (102, 4, "MID"), (103, 2, "DEF"), (104, 3, "MID"), (105, 2, "FWD")]
)
# As-of snapshot (before the GW3 deadline): ... and has moved to club 4 (doubtful, 75 %).
# The later snapshot (after the deadline) adds player 105 and must not be used.
PD = prices_daily(
    {
        ts(1, 10): [(101, 1, "a", None), (102, 4, "d", 75), (103, 2, "i", 0), (104, 3, "a", None)],
        ts(5, 10): [
            (101, 1, "i", 0),
            (102, 4, "a", None),
            (103, 2, "a", None),
            (104, 3, "a", None),
            (105, 2, "a", None),
        ],
    }
)
GWS = gameweeks({3: ts(3, 12), 4: ts(10, 12)})
TEAMS = pl.DataFrame({"team_id": [1, 2, 3, 4]}, schema={"team_id": pl.Int32})


def silver(**over) -> dict[str, pl.DataFrame]:
    base = {
        "teams": TEAMS,
        "team_gw": TG,
        "fixtures": FX,
        "players": PLAYERS,
        "player_gw": PG,
        "prices_daily": PD,
        "gameweeks": GWS,
    }
    return {**base, **over}


def build(**over) -> fr.PlayerFixtureFrame:
    return fr.player_fixture_frame(silver(**over), as_of_gw=2, gw_from=3, gw_to=4, params=params())


def row(df: pl.DataFrame, player_id: int, fixture_id: int) -> dict:
    hit = df.filter((pl.col("player_id") == player_id) & (pl.col("fixture_id") == fixture_id))
    assert hit.height == 1
    return hit.row(0, named=True)


def test_rows_doubles_blanks_and_horizon() -> None:
    out = build().frame
    by_player = {
        pid: sorted(g["fixture_id"].to_list())
        for (pid,), g in out.group_by(["player_id"], maintain_order=True)
    }
    assert by_player == {101: [30, 31, 41], 102: [40], 103: [30, 40], 104: [31, 41]}
    assert out.filter(pl.col("player_id") == 101).filter(pl.col("gw") == 3).height == 2  # double
    assert out.filter(pl.col("player_id") == 102)["gw"].to_list() == [4]  # club 4 blank in GW3
    assert 105 not in out["player_id"].to_list()  # not in the as-of snapshot


def test_columns_dtypes_sort_and_version() -> None:
    res = build()
    out = res.frame
    assert out.columns == list(fr.FRAME_COLS)
    assert dict(out.schema) == fr.FRAME_COLS
    assert out.select(fr.FRAME_PK).rows() == sorted(out.select(fr.FRAME_PK).rows())
    assert out.select(fr.FRAME_PK).n_unique() == out.height
    assert out["model_version"].unique().to_list() == [player_points.MODEL_VERSION]
    assert out["set_piece_mult"].unique().to_list() == [1.0]
    assert res.availability.snapshot_date == snapshot_date(1)
    assert res.availability.after_deadline is False
    assert res.assist_rate == pytest.approx(1 / 7)  # 1 assist / 7 goals in GW1-2


def test_hand_values_regular_starter() -> None:
    out = build().frame
    r = row(out, 101, 30)
    # minutes 90, 90 -> p60 1, mean 90; available
    assert (r["p_available"], r["p60"], r["p1_59"], r["xmins"]) == (1.0, 1.0, 0.0, 90.0)
    # xG/90 season 0.75, recent 0.9 -> 0.7875; xA/90 season 0.15, recent 0.1 -> 0.1375
    assert r["xg_per90"] == pytest.approx(0.7875)
    assert r["xa_per90"] == pytest.approx(0.1375)
    # club 1 per match: xG 1.5 / 2.0 -> 1.625, xA 0.75 / 1.0 -> 0.8125
    assert r["xg_share"] == pytest.approx(0.7875 / 1.625)
    assert r["xa_share"] == pytest.approx(0.1375 / 0.8125)
    assert (r["club_id"], r["opponent_id"], r["is_home"], r["position"]) == (1, 2, True, "FWD")


def test_mid_season_transfer_uses_current_club_for_the_future() -> None:
    out = build().frame
    r = row(out, 102, 40)
    assert (r["club_id"], r["opponent_id"], r["is_home"], r["gw"]) == (4, 2, True, 4)
    # doubtful 75 % next GW -> one GW later 0.75 + 0.25 * 1/2 = 0.875 (recovery_gws 2)
    assert r["p_available"] == pytest.approx(0.875)
    assert r["xmins"] == pytest.approx(0.875 * 90)
    # per 90 from his club-2 matches; share against club 4 (xG 0.9 / 1.0 -> 0.925)
    assert r["xg_per90"] == pytest.approx(0.3)
    assert r["xg_share"] == pytest.approx(0.3 * 0.875 / 0.925)
    assert r["xa_share"] == pytest.approx(0.1875 * 0.875 / 0.5375)


def test_availability_varies_by_gw_and_scales_xmins_not_p60() -> None:
    out = build().frame
    gw3, gw4 = row(out, 103, 30), row(out, 103, 40)
    assert (gw3["p_available"], gw4["p_available"]) == (0.0, 0.5)
    assert gw3["p60"] == gw4["p60"] == 0.5  # conditional on available
    assert (gw3["xmins"], gw4["xmins"]) == (0.0, 22.5)
    assert gw3["xg_share"] == gw3["exp_goals"] == 0.0
    r = row(out, 104, 31)
    assert (r["p60"], r["p1_59"], r["xmins"]) == (0.0, 0.5, 15.0)


def test_exp_goals_and_assists_use_fixture_rates() -> None:
    res = build()
    j = res.frame.join(
        res.rates.select("fixture_id", "club_id", "goals_for_rate"), on=["fixture_id", "club_id"]
    )
    assert j.height == res.frame.height
    assert (j["exp_goals"] - j["xg_share"] * j["goals_for_rate"]).abs().max() < 1e-12
    expected_a = j["xa_share"] * j["goals_for_rate"] * res.assist_rate
    assert (j["exp_assists"] - expected_a).abs().max() < 1e-12
    # club 1's double: the two GW3 rows differ only through the fixture rate
    a, b = row(res.frame, 101, 30), row(res.frame, 101, 31)
    assert a["xg_share"] == b["xg_share"]
    assert a["exp_goals"] != b["exp_goals"]


def test_snapshot_club_wins_over_later_information() -> None:
    # Silver players (latest bootstrap) says 102 later moved to club 1; the as-of snapshot
    # still has him at club 4, so the projection made before the GW3 deadline uses club 4.
    moved = players([(101, 1, "FWD"), (102, 1, "MID"), (103, 2, "DEF"), (104, 3, "MID")])
    out = build(players=moved).frame
    assert out.filter(pl.col("player_id") == 102)["club_id"].unique().to_list() == [4]


def test_after_deadline_reproduction_uses_earliest_snapshot() -> None:
    late = prices_daily(
        {
            ts(5, 10): [
                (101, 1, "i", 0),
                (102, 4, "a", None),
                (103, 2, "a", None),
                (104, 3, "a", None),
            ]
        }
    )
    res = build(prices_daily=late)
    assert res.availability.after_deadline is True
    assert row(res.frame, 101, 30)["p_available"] == 0.0


def test_guards_and_determinism() -> None:
    with pytest.raises(ValueError, match="as_of_gw < gw_from"):
        fr.player_fixture_frame(silver(), as_of_gw=3, gw_from=3, gw_to=4, params=params())
    with pytest.raises(ValueError, match="not in silver players"):
        build(players=PLAYERS.filter(pl.col("player_id") != 104))
    # club 4's xG set to 0 while player 102 (now at club 4) has xG/90 > 0 -> loud failure
    zero4 = TG.with_columns(xg=pl.when(pl.col("team_id") == 4).then(0.0).otherwise(pl.col("xg")))
    with pytest.raises(ValueError, match=r"club with 0 per match: \[\(102, 4\)\]"):
        build(team_gw=zero4)
    assert build().frame.equals(build().frame)
