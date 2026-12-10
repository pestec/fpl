"""Player attack: per-90 blend, club per-match blend, assist rate, shares, exp goals/assists."""

from __future__ import annotations

import polars as pl
import pytest

from fpl_intel.models.config import load_params
from fpl_intel.models.player_points import attack as at
from tests.models.player_points.synth import params, player_gw, team_gw

# Synthetic params: blend 0.75 season / 0.25 recent, recent window 1 GW.
PG = player_gw(
    [
        # (player, fixture, gw, club, finished, minutes, xg, xa, assists)
        (1, 10, 1, 1, True, 90, 0.3, 0.1, 1),
        (1, 20, 2, 1, True, 45, 0.6, 0.0, 0),
        (1, 30, 3, 1, True, 90, 9.0, 9.0, 5),  # after as_of_gw=2
        (2, 10, 1, 1, True, 90, 0.45, 0.3, 0),  # no recent minutes -> season fallback
        (2, 20, 2, 1, True, 0, 0.0, 0.0, 0),
        (3, 10, 1, 1, True, 0, 0.0, 0.0, 0),  # never played -> 0
        (4, 11, 1, 2, True, 90, 0.2, 0.2, 1),
        (4, 21, 2, 2, False, 90, 5.0, 5.0, 3),  # unfinished -> excluded
    ]
)


def rates(as_of_gw=2, p=None) -> dict[int, tuple]:
    out = at.player_attack_rates(PG, as_of_gw, p or params())
    assert out.columns == list(at.PLAYER_ATTACK_COLS)
    assert dict(out.schema) == at.PLAYER_ATTACK_COLS
    return {r[0]: r[1:] for r in out.rows()}


def test_per90_blend_hand_values() -> None:
    r = rates()
    # player 1: season xG 0.9 in 135' = 0.6/90, recent (GW2) 0.6 in 45' = 1.2/90
    # -> 0.75 * 0.6 + 0.25 * 1.2 = 0.75; xA season 0.1 in 135' = 1/15, recent 0 -> 0.05
    assert r[1][:2] == (135, 45)
    assert r[1][2] == pytest.approx(0.75)
    assert r[1][3] == pytest.approx(0.05)


def test_recent_fallback_zero_minutes_cutoff_and_unfinished() -> None:
    r = rates()
    assert r[2] == (90, 0, pytest.approx(0.45), pytest.approx(0.3))  # season value both sides
    assert r[3] == (0, 0, 0.0, 0.0)
    assert r[4] == (90, 0, pytest.approx(0.2), pytest.approx(0.2))  # GW2 unfinished ignored
    later = rates(as_of_gw=3)
    assert later[1][0] == 225  # GW3 now counts


def test_blend_weights_and_window_from_params() -> None:
    equal = rates(p=params(player_attack={"season_weight": 0.5, "recent_weight": 0.5}))
    assert equal[1][2] == pytest.approx(0.9)
    wide = rates(p=params(player_attack={"recent_window_gws": 2}))
    assert wide[1][2] == pytest.approx(0.6)  # recent == season
    with pytest.raises(ValueError, match="weights"):
        rates(p=params(player_attack={"season_weight": 0.5, "recent_weight": 0.6}))
    with pytest.raises(ValueError, match="recent_window_gws"):
        rates(p=params(player_attack={"recent_window_gws": 0}))


# GW1: 1 v 2 xG 1.0-0.5 xA 0.5-0.4 goals 2-1; GW2: 2 v 1 xG 1.5-2.0 xA 1.0-1.0 goals 0-1;
# GW3: 1 v 3 (after as_of 2). Club 3 only plays GW1 v 4 (no match in the 1-GW recent window).
TG = team_gw(
    [
        (1, 10, 1, 2, 1.0, 0.5, 0.5, 0.4, 2, 1),
        (1, 11, 3, 4, 0.8, 0.8, 0.6, 0.6, 1, 1),
        (2, 20, 2, 1, 1.5, 2.0, 1.0, 1.0, 0, 1),
        (3, 30, 1, 3, 9.0, 9.0, 9.0, 9.0, 9, 9),
    ]
)


def club(as_of_gw=2, p=None, tg=TG) -> dict[int, tuple]:
    out = at.club_attack_rates(tg, as_of_gw, p or params())
    assert out.columns == list(at.CLUB_ATTACK_COLS)
    return {r[0]: r[1:] for r in out.rows()}


def test_club_per_match_blend_and_fallback() -> None:
    c = club()
    # club 1: xG season 1.5, recent 2.0 -> 1.625; xA season 0.75, recent 1.0 -> 0.8125
    assert c[1] == pytest.approx((1.625, 0.8125))
    assert c[2] == pytest.approx((0.75 * 1.0 + 0.25 * 1.5, 0.75 * 0.7 + 0.25 * 1.0))
    assert c[3] == pytest.approx((0.8, 0.6))  # no GW2 match -> season values
    assert club(as_of_gw=3)[1][0] != c[1][0]  # GW3 counts only from as_of 3


def test_club_at_zero_is_allowed_negative_fails_loudly() -> None:
    zero = team_gw([(1, 10, 1, 2, 0.0, 0.5, 0.5, 0.4, 0, 1)])
    assert club(as_of_gw=1, tg=zero)[1] == (0.0, 0.5)
    negative = team_gw([(1, 10, 1, 2, -0.1, 0.5, 0.5, 0.4, 0, 1)])
    with pytest.raises(ValueError, match=">= 0"):
        club(as_of_gw=1, tg=negative)


def test_share_at_a_zero_club_is_zero_or_null_never_inf() -> None:
    df = pl.DataFrame({"per90": [0.0, 0.5, 0.5], "xmins": [90.0, 0.0, 90.0], "club": [0.0] * 3})
    out = df.select(at.share(pl.col("per90"), pl.col("xmins"), pl.col("club")).alias("s"))
    assert out["s"].to_list() == [0.0, 0.0, None]


def test_assist_rate_is_measured_up_to_as_of() -> None:
    # finished, gw <= 2: assists 1 + 1 = 2; goals 2+1+1+1+0+1 = 6
    assert at.assist_rate(PG, TG, 2) == pytest.approx(2 / 6)
    # gw <= 1: assists 2, goals 5
    assert at.assist_rate(PG, TG, 1) == pytest.approx(2 / 5)
    nil = team_gw([(1, 10, 1, 2, 1.0, 0.5, 0.5, 0.4, 0, 0)])
    with pytest.raises(ValueError, match="assist rate"):
        at.assist_rate(PG, nil, 1)


def test_share_and_expected_goals_assists() -> None:
    df = pl.DataFrame(
        {"per90": [0.6, 0.6, 0.0], "xmins": [90.0, 45.0, 90.0], "club": [1.5, 1.5, 1.5]}
    )
    out = df.select(
        at.share(pl.col("per90"), pl.col("xmins"), pl.col("club")).alias("s")
    ).with_columns(
        at.expected_goals(pl.col("s"), pl.lit(2.0)).alias("g"),
        at.expected_assists(pl.col("s"), pl.lit(2.0), 0.9).alias("a"),
    )
    assert out["s"].to_list() == pytest.approx([0.4, 0.2, 0.0])
    assert out["g"].to_list() == pytest.approx([0.8, 0.4, 0.0])
    assert out["a"].to_list() == pytest.approx([0.72, 0.36, 0.0])


def test_default_params_come_from_config_file() -> None:
    cfg = load_params()
    assert at.player_attack_rates(PG, 2).equals(at.player_attack_rates(PG, 2, cfg))
    assert at.club_attack_rates(TG, 2).equals(at.club_attack_rates(TG, 2, cfg))
