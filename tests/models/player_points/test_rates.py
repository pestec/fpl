"""Saves/90, bonus/90, DC hit rate, card rates and minutes buckets from synthetic history.

Synthetic params (`synth.params`): player_rates 0.75 season / 0.25 last 1 GW, DC thresholds
DEF 8 / MID-FWD 9, bonus scale 0.5, minutes window 2 GWs. as_of_gw = 3.
"""

from __future__ import annotations

import polars as pl
import pytest

from fpl_intel.models.config import load_rules
from fpl_intel.models.player_points import rates as rt
from fpl_intel.models.scoring import load_scoring
from tests.models.player_points.synth import params, players

COLS = {
    "player_id": pl.Int32,
    "gw": pl.Int32,
    "fixture_finished": pl.Boolean,
    "minutes": pl.Int32,
    "saves": pl.Int32,
    "bonus": pl.Int32,
    "defensive_contribution": pl.Int32,
    "yellow_cards": pl.Int32,
    "red_cards": pl.Int32,
}
PG = pl.DataFrame(
    [
        # player, gw, finished, minutes, saves, bonus, dc, yellow, red
        (1, 1, True, 90, 6, 3, 0, 0, 0),
        (1, 2, True, 90, 3, 0, 0, 1, 0),
        (1, 3, True, 45, 3, 0, 0, 0, 0),
        (1, 4, True, 90, 30, 3, 0, 1, 0),  # after as_of: ignored
        (2, 1, True, 90, 0, 0, 8, 1, 0),  # DEF: 8 = threshold -> hit
        (2, 2, True, 0, 0, 0, 0, 0, 0),  # no appearance
        (2, 3, True, 90, 0, 0, 7, 0, 1),  # miss
        (3, 1, True, 30, 0, 0, 9, 0, 0),  # MID: 9 -> hit
        (3, 2, True, 30, 0, 0, 9, 0, 0),
        (4, 3, False, 90, 9, 3, 20, 1, 0),  # unfinished: ignored
        (4, 4, True, 90, 9, 3, 20, 1, 0),  # after as_of: ignored
    ],
    schema=COLS,
    orient="row",
)
PLAYERS = players([(1, 1, "GKP"), (2, 1, "DEF"), (3, 2, "MID"), (4, 2, "FWD")])
P = params()
SCORING = load_scoring(load_rules(), P)


def rates() -> dict[int, dict]:
    out = rt.player_rates(PG, PLAYERS, 3, SCORING, P)
    assert dict(out.schema) == rt.RATES_COLS
    return {r["player_id"]: r for r in out.iter_rows(named=True)}


def test_as_of_cutoff_drops_later_and_unfinished_matches() -> None:
    r = rates()
    assert sorted(r) == [1, 2, 3]  # player 4 has no finished match up to GW3
    assert r[1]["yellow_cards_season"] == 1  # the GW4 booking is not counted


def test_saves_per90_blends_season_and_recent() -> None:
    # season 12 saves / 225 min -> 4.8; last GW 3 / 45 -> 6.0; 0.75 * 4.8 + 0.25 * 6.0
    assert rates()[1]["saves_per90"] == pytest.approx(5.1)


def test_bonus_per90_blend_and_scale() -> None:
    # season 3 / 225 -> 1.2; last GW 0 -> 0.0; blend 0.9; bonus.scale 0.5
    assert rates()[1]["bonus_per90"] == pytest.approx(0.45)


def test_dc_prob_by_position_threshold_from_params() -> None:
    r = rates()
    assert r[1]["dc_prob"] == 0.0  # GKP score no DC points
    # DEF: 1 hit in 180 min -> 0.5 per 90; last GW 0 hits -> 0.75 * 0.5
    assert r[2]["dc_prob"] == pytest.approx(0.375)
    # MID: 2 hits in 60 min -> 3 per 90, no recent minutes -> season, capped at 1
    assert r[3]["dc_prob"] == 1.0
    # with config thresholds (DEF 10, MID 12) nobody hits
    strict = load_scoring(load_rules(), {"defensive_contribution": {"threshold_def": 10,
                                                                    "threshold_mid_fwd": 12}})  # fmt: skip
    out = rt.player_rates(PG, PLAYERS, 3, strict, P)
    assert out["dc_prob"].to_list() == [0.0, 0.0, 0.0]


def test_cards_per_appearance() -> None:
    r = rates()
    assert (r[1]["yellow_prob"], r[1]["red_prob"]) == pytest.approx((1 / 3, 0.0))
    assert (r[2]["yellow_prob"], r[2]["red_prob"]) == pytest.approx((0.5, 0.5))  # 0-min GW2 out
    assert r[3]["yellow_cards_season"] == 0


def test_season_only_weights_ignore_the_recent_window() -> None:
    p = params(player_rates={"season_weight": 1.0, "recent_weight": 0.0})
    out = rt.player_rates(PG, PLAYERS, 3, SCORING, p)
    assert out.filter(pl.col("player_id") == 1)["saves_per90"][0] == pytest.approx(4.8)


def test_rates_guards() -> None:
    with pytest.raises(ValueError, match="sum to 1"):
        rt.rates_params(params(player_rates={"season_weight": 0.6}))
    with pytest.raises(ValueError, match="bonus.scale"):
        rt.rates_params(params(bonus={"scale": -1.0}))
    with pytest.raises(ValueError, match="recent_window_gws"):
        rt.rates_params(params(player_rates={"recent_window_gws": 0}))
    with pytest.raises(ValueError, match=r"not in silver players: \[3\]"):
        rt.player_rates(PG, PLAYERS.filter(pl.col("player_id") != 3), 3, SCORING, P)


def test_minutes_buckets_window_and_boundary() -> None:
    out = rt.minutes_buckets(PG, 3, P, load_rules())  # window GW2-3
    assert dict(out.schema) == rt.BUCKET_COLS
    got = {r[0]: r[1:] for r in out.rows()}
    assert got == {1: (90.0, 45.0), 2: (90.0, 0.0), 3: (0.0, 30.0)}


def test_deterministic() -> None:
    a = rt.player_rates(PG, PLAYERS, 3, SCORING, P)
    assert a.equals(rt.player_rates(PG.reverse(), PLAYERS, 3, SCORING, P))
