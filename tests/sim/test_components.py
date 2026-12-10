"""Pure pieces of the simulator: points per component, draws, minutes buckets, bans, config."""

from __future__ import annotations

import numpy as np
import pytest

from fpl_intel.sim import montecarlo as mc
from tests.sim.conftest import CARDS, SCORING

DEF = mc.position_scoring(SCORING, "DEF")
MID = mc.position_scoring(SCORING, "MID")
GKP = mc.position_scoring(SCORING, "GKP")


def arr(*values) -> np.ndarray:
    return np.array(values, dtype=float)


# --- points per component -----------------------------------------------------------------


def test_appearance_points_by_minutes() -> None:
    out = mc.appearance_points(arr(0, 1, 59, 60, 90), MID)
    assert out.tolist() == [0, 1, 1, 2, 2]


def test_goal_and_assist_points_by_position() -> None:
    goals = np.array([0, 1, 2])
    assert mc.goal_points(goals, DEF).tolist() == [0, 6, 12]
    assert mc.goal_points(goals, MID).tolist() == [0, 5, 10]
    assert mc.goal_points(goals, GKP).tolist() == [0, 10, 20]
    assert mc.assist_points(goals, MID).tolist() == [0, 3, 6]


def test_clean_sheet_needs_threshold_minutes_and_zero_against() -> None:
    cs = mc.clean_sheet(arr(90, 59, 60, 90), np.array([0, 0, 0, 1]), 60)
    assert cs.tolist() == [True, False, True, False]
    assert mc.clean_sheet_points(cs, DEF).tolist() == [4, 0, 4, 0]
    assert mc.clean_sheet_points(cs, MID).tolist() == [1, 0, 1, 0]


def test_goals_conceded_points_per_two_goals() -> None:
    conceded = np.array([0, 1, 2, 3, 4, 5])
    assert mc.goals_conceded_points(conceded, DEF).tolist() == [0, 0, -1, -1, -2, -2]
    assert mc.goals_conceded_points(conceded, MID).tolist() == [0] * 6


def test_saves_points_per_three_saves() -> None:
    assert mc.saves_points(np.array([0, 2, 3, 5, 6, 9]), GKP).tolist() == [0, 0, 1, 1, 2, 3]


def test_dc_card_and_bonus_points() -> None:
    assert mc.dc_points(np.array([True, False]), DEF).tolist() == [2, 0]
    assert mc.dc_points(np.array([True]), GKP).tolist() == [0]
    yellow, red = np.array([True, False, True]), np.array([False, True, True])
    assert mc.card_points(yellow, red, MID).tolist() == [-1, -3, -4]
    assert mc.bonus_points(arr(0, 45, 90), 0.6).tolist() == pytest.approx([0, 0.3, 0.6])


# --- draws ----------------------------------------------------------------------------------


def test_bucket_minutes_reproduces_the_conditional_mean() -> None:
    long, short = mc.bucket_minutes(36.5, 0.3, 0.5, 60)
    assert 60 <= long <= 90 and 1 <= short <= 59
    assert 0.3 * long + 0.5 * short == pytest.approx(36.5)
    # a starter who always plays 60+ and averages 75
    long, _ = mc.bucket_minutes(75.0, 1.0, 0.0, 60)
    assert long == pytest.approx(75.0)
    # infeasible means clip to the bucket ranges
    assert mc.bucket_minutes(95.0, 1.0, 0.0, 60)[0] == pytest.approx(90.0)
    assert mc.bucket_minutes(10.0, 1.0, 0.0, 60)[0] == pytest.approx(60.0)
    assert mc.bucket_minutes(0.0, 0.0, 0.0, 60) == (60.0, 1.0)


def test_draw_minutes_buckets_from_one_uniform() -> None:
    u = arr(0.1, 0.5, 0.75, 0.95, 0.1)
    avail = np.array([True, True, True, True, False])
    out = mc.draw_minutes(u, avail, 0.6, 0.3, 85.0, 20.0)
    assert out.tolist() == [85, 85, 20, 0, 0]


def test_draw_dc_is_capped_and_card_needs_an_appearance() -> None:
    rng = np.random.default_rng(0)
    assert mc.draw_dc(rng, 2.0, arr(90, 90)).all()
    assert not mc.draw_dc(rng, 0.5, arr(0, 0)).any()
    assert mc.draw_card(rng, 1.0, arr(90, 0, 1)).tolist() == [True, False, True]


def test_draw_share_events_clips_weight() -> None:
    rng = np.random.default_rng(0)
    assert mc.draw_share_events(rng, np.array([3, 2]), arr(1.7, -0.2)).tolist() == [3, 0]


def test_draw_conceded_counts_all_goals_for_a_full_match() -> None:
    rng = np.random.default_rng(0)
    assert mc.draw_conceded(rng, np.array([2, 3, 1]), arr(90, 120, 0)).tolist() == [2, 3, 0]


# --- yellow-card ban ------------------------------------------------------------------------


def test_fifth_yellow_before_game_19_triggers_a_one_match_ban() -> None:
    count = np.array([4, 4, 3, 5])
    yellow = np.array([True, False, True, True])
    new, ban = mc.yellow_ban(count, yellow, 18, CARDS)
    assert new.tolist() == [5, 4, 4, 6]
    assert ban.tolist() == [1, 0, 0, 0]  # crossing only; a count already at 5 does not re-ban


def test_yellows_from_game_19_do_not_count() -> None:
    count, yellow = np.array([4]), np.array([True])
    new, ban = mc.yellow_ban(count, yellow, 19, CARDS)
    assert new.tolist() == [4] and ban.tolist() == [0]


def test_ban_length_comes_from_rules() -> None:
    cards = mc.CardRules(
        yellow_ban_threshold=2, yellow_ban_before_club_game=5, yellow_ban_matches=3
    )
    _, ban = mc.yellow_ban(np.array([1]), np.array([True]), 4, cards)
    assert ban.tolist() == [3]


def test_card_rules_from_rules_yaml() -> None:
    from fpl_intel.transform.gold import provenance

    cards = mc.CardRules.from_rules(provenance.load_rules())
    assert cards.yellow_ban_threshold == 5 and cards.yellow_ban_before_club_game == 19


# --- scoring / config ----------------------------------------------------------------------


def test_position_scoring_is_the_rules_yaml_table() -> None:
    from dataclasses import replace

    from fpl_intel.models.config import load_rules

    rules = load_rules()
    s, t = rules["scoring"], rules["scoring_thresholds"]
    for name, table in (("DEF", DEF), ("MID", MID), ("GKP", GKP)):
        assert table.goals_scored == s["goals_scored"][name]
        assert table.clean_sheets == s["clean_sheets"][name]
        assert table.goals_conceded == s["goals_conceded"][name]
        assert table.defensive_contribution == s["defensive_contribution"][name]
        assert (table.long_play, table.short_play) == (s["long_play"], s["short_play"])
        assert (table.assists, table.saves) == (s["assists"], s["saves"])
        assert (table.yellow_cards, table.red_cards) == (s["yellow_cards"], s["red_cards"])
        assert table.long_play_minutes == t["long_play_minutes"]
        assert table.clean_sheet_minutes == t["clean_sheet_minutes"]
        assert table.saves_per_point == t["saves_per_point"]
        assert table.goals_conceded_per_point == t["goals_conceded_per_point"]
    with pytest.raises(ValueError, match="unknown position"):
        mc.position_scoring(SCORING, "ST")
    with pytest.raises(ValueError, match="clean_sheet_minutes"):
        mc.position_scoring(replace(SCORING, clean_sheet_minutes=95), "DEF")


def test_clean_sheet_uses_clean_sheet_minutes_not_long_play_minutes() -> None:
    """With the two thresholds apart, a 50-minute player keeps a CS but gets short-play points."""
    from dataclasses import replace

    from tests.sim.conftest import proj_row, projections, rates

    scoring = replace(SCORING, long_play_minutes=60, clean_sheet_minutes=45)
    cfg = mc.SimConfig(200, 13, 0.9, scoring, CARDS)
    fx = rates([(100, 11, 1, 2, 1.0, 0.0)])  # the opponent never scores
    proj = projections([proj_row(1, 100, 11, 1, position="DEF", xmins=50.0, p60=0.0, p1_59=1.0)])
    (sim,) = mc.simulate_players(proj, fx, {1: 0, 2: 0}, cfg)
    assert (sim.minutes == 50.0).all()
    assert (sim.events["clean_sheets"] == 1).all()
    # short play 1 + DEF clean sheet 4
    assert np.allclose(sim.points, scoring.short_play + scoring.clean_sheets["DEF"])


def test_sim_config_reads_scoring_from_rules_and_takes_the_assist_rate() -> None:
    from fpl_intel.models.config import load_params, load_rules

    rules, params = load_rules(), load_params()
    with pytest.raises(KeyError, match="scoring"):
        mc.sim_config(10, 1, 0.8, {"cards": rules["cards"]}, params)
    cfg = mc.sim_config(10, 1, 0.8, rules, params)
    assert cfg.scoring == SCORING
    assert cfg.assist_rate == 0.8 and cfg.points("FWD").goals_scored == 4
    assert cfg.points("MID") == MID
    with pytest.raises(ValueError):
        mc.sim_config(0, 1, 0.8, rules, params)
    with pytest.raises(ValueError, match="assist_rate"):
        mc.sim_config(10, 1, 1.2, rules, params, scoring=SCORING)


# --- streams --------------------------------------------------------------------------------


def test_streams_are_reproducible_and_distinct_per_key() -> None:
    a = mc.team_rng(13, 5).random(4)
    assert np.array_equal(a, mc.team_rng(13, 5).random(4))
    assert not np.array_equal(a, mc.team_rng(14, 5).random(4))
    p = mc.player_rngs(13, 5, 7)
    q = mc.player_rngs(13, 5, 7)
    assert all(np.array_equal(p[k].random(3), q[k].random(3)) for k in mc.PLAYER_COMPONENTS)
    draws = [g.random(3).tolist() for g in mc.player_rngs(13, 5, 7).values()]
    assert len({tuple(d) for d in draws}) == len(mc.PLAYER_COMPONENTS)  # independent children
    # availability [seed, 3, gw, player] never collides with a player key [seed, 2, fixture, player]
    avail = mc.availability_rng(13, 5, 7).random(3)
    assert not any(np.array_equal(avail, np.array(d)) for d in draws)
