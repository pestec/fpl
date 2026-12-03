"""Simulator behaviour on tiny synthetic setups with analytic expectations (fixed seeds)."""

from __future__ import annotations

import math

import numpy as np
import pytest

from fpl_intel.sim import montecarlo as mc
from tests.sim.conftest import ASSIST_RATE, config, proj_row, projections, rates

N = 20_000
LAM_H, LAM_A = 1.8, 1.1  # club 1 at home to club 2
RATES = rates([(100, 11, 1, 2, LAM_H, LAM_A)])
PLAYED = {1: 10, 2: 10}


def run(rows, fixture_rates=RATES, played=PLAYED, n=N, seed=13, **kw) -> dict[int, mc.PlayerSim]:
    sims = mc.simulate_players(projections(rows), fixture_rates, played, config(n, seed), **kw)
    return {s.player_id: s for s in sims}


def tol(mean_sd: float, n: int = N) -> float:
    """4 standard errors of a mean."""
    return 4 * mean_sd / math.sqrt(n)


# --- team goals -----------------------------------------------------------------------------


def test_team_goals_are_poisson_with_the_fixture_rate() -> None:
    goals = mc.simulate_team_goals(RATES, 13, N)
    home_for, home_against = goals[(100, 1)]
    away_for, away_against = goals[(100, 2)]
    assert np.array_equal(home_for, away_against) and np.array_equal(away_for, home_against)
    assert abs(home_for.mean() - LAM_H) < tol(math.sqrt(LAM_H))
    assert abs(home_for.var() - LAM_H) < 0.1
    assert abs((away_for == 0).mean() - math.exp(-LAM_A)) < 0.015


def test_fixture_rates_must_be_consistent() -> None:
    bad = RATES.with_columns(goals_against_rate=RATES["goals_against_rate"] + 0.1)
    with pytest.raises(ValueError, match="goals_against_rate"):
        mc.simulate_team_goals(bad, 13, 10)
    with pytest.raises(ValueError, match="home"):
        mc.simulate_team_goals(RATES.head(1), 13, 10)


# --- goals, assists, clean sheets, conceded ---------------------------------------------------


def test_mean_goals_and_assists_match_share_times_rate() -> None:
    s, a = 0.3, 0.2
    sims = run([proj_row(1, 100, 11, 1, xg_share=s, xa_share=a)])
    ev = sims[1].events
    mu_g, mu_a = s * LAM_H, a * ASSIST_RATE * LAM_H
    assert abs(ev["goals"].mean() - mu_g) < tol(math.sqrt(mu_g))
    assert abs(ev["assists"].mean() - mu_a) < tol(math.sqrt(mu_a))
    # a player's goals never exceed the team's goals
    team = mc.simulate_team_goals(RATES, 13, N)[(100, 1)][0]
    assert (ev["goals"][0] <= team).all()


def test_rest_of_club_keeps_the_team_total() -> None:
    """Shares summing to 0.7: players' expected goals = 0.7 * rate; the rest is the club's."""
    rows = [proj_row(p, 100, 11, 1, xg_share=0.35) for p in (1, 2)]
    sims = run(rows)
    total = sims[1].events["goals"] + sims[2].events["goals"]
    assert abs(total.mean() - 0.7 * LAM_H) < tol(math.sqrt(LAM_H))


def test_clean_sheet_rate_and_goals_conceded_for_a_90_minute_defender() -> None:
    sims = run([proj_row(1, 100, 11, 1, position="DEF")])
    ev = sims[1].events
    assert abs(ev["clean_sheets"].mean() - math.exp(-LAM_A)) < 0.015
    assert abs(ev["conceded"].mean() - LAM_A) < tol(math.sqrt(LAM_A))
    # the clean sheet is the simulated goals against == 0, not an independent draw
    against = mc.simulate_team_goals(RATES, 13, N)[(100, 1)][1]
    assert np.array_equal(ev["clean_sheets"][0] == 1, against == 0)


def test_sub_concedes_in_proportion_to_minutes_and_gets_no_clean_sheet() -> None:
    sims = run([proj_row(1, 100, 11, 1, position="DEF", p60=0.0, p1_59=1.0, xmins=30.0)])
    ev = sims[1].events
    assert ev["clean_sheets"].sum() == 0
    assert np.allclose(sims[1].minutes, 30.0)
    assert abs(ev["conceded"].mean() - LAM_A / 3) < tol(math.sqrt(LAM_A))


# --- minutes and availability -----------------------------------------------------------------


def test_minutes_reproduce_xmins_and_p_appear() -> None:
    p_avail, p60, p1_59 = 0.5, 0.6, 0.3
    xmins = p_avail * (p60 * 80 + p1_59 * 25)
    sims = run([proj_row(1, 100, 11, 1, p_available=p_avail, p60=p60, p1_59=p1_59, xmins=xmins)])
    minutes = sims[1].minutes[0]
    assert abs(minutes.mean() - xmins) < tol(45.0)
    assert abs((minutes > 0).mean() - p_avail * (p60 + p1_59)) < 0.015
    assert abs((minutes >= 60).mean() - p_avail * p60) < 0.015


def test_goal_share_scales_with_minutes_so_expected_goals_hold_for_part_timers() -> None:
    s = 0.2
    sims = run(
        [
            proj_row(
                1,
                100,
                11,
                1,
                xg_share=s,
                p_available=0.75,
                p60=0.5,
                p1_59=0.4,
                xmins=0.75 * (0.5 * 85 + 0.4 * 20),
            )
        ]
    )
    mu = s * LAM_H
    assert abs(sims[1].events["goals"].mean() - mu) < tol(math.sqrt(3 * mu))


def test_availability_is_drawn_once_per_gameweek() -> None:
    fx = rates([(100, 11, 1, 2, LAM_H, LAM_A), (101, 11, 3, 1, 1.2, 1.4)])
    rows = [proj_row(1, f, 11, 1, p_available=0.5) for f in (100, 101)]
    sims = run(rows, fixture_rates=fx, played={1: 10, 2: 10, 3: 10})
    apps = sims[1].events["appearances"][0]
    assert set(np.unique(apps).tolist()) == {0, 2}  # a double is played or missed entirely
    assert abs((apps == 2).mean() - 0.5) < 0.015


def test_player_with_no_availability_is_not_simulated() -> None:
    sims = run([proj_row(1, 100, 11, 1), proj_row(2, 100, 11, 1, p_available=0.0)])
    assert list(sims) == [1]


# --- expected points ----------------------------------------------------------------------------


def test_mean_points_match_the_analytic_expectation_for_a_midfielder() -> None:
    s, a, dc, bonus, yel, red = 0.25, 0.2, 0.3, 0.5, 0.1, 0.01
    rows = [
        proj_row(
            1,
            100,
            11,
            1,
            xg_share=s,
            xa_share=a,
            dc_prob=dc,
            bonus_per90=bonus,
            yellow_prob=yel,
            red_prob=red,
        )
    ]
    sim = run(rows)[1]
    pts = sim.points[0] + sim.bonus[0]
    expected = (
        2
        + 5 * s * LAM_H
        + 3 * a * ASSIST_RATE * LAM_H
        + 1 * math.exp(-LAM_A)
        + 2 * dc
        + bonus
        - 1 * yel
        - 3 * red
    )
    assert abs(pts.mean() - expected) < tol(pts.std())
    assert sim.mean_points[0] == pytest.approx(pts.mean())


# --- event points vs expected bonus (T2f) ---------------------------------------------------


def test_points_are_whole_event_points_and_bonus_is_kept_apart() -> None:
    rows = [proj_row(1, 100, 11, 1, xg_share=0.3, xa_share=0.2, dc_prob=0.3, bonus_per90=0.7)]
    sim = run(rows, n=2000)[1]
    assert sim.points.dtype == np.int64
    # bonus = bonus_per90 x minutes / 90 per sim, nothing else
    assert np.allclose(sim.bonus, 0.7 * sim.minutes / 90)
    # the event points alone are the components' sum (no bonus in them)
    pts = mc.position_scoring(config().scoring, "MID")
    ev = sim.events
    rebuilt = (
        mc.appearance_points(sim.minutes, pts)
        + mc.goal_points(ev["goals"], pts)
        + mc.assist_points(ev["assists"], pts)
        + mc.clean_sheet_points(ev["clean_sheets"].astype(bool), pts)
        + mc.goals_conceded_points(ev["conceded"], pts)
        + mc.dc_points(ev["dc"].astype(bool), pts)
    )
    assert np.array_equal(sim.points, rebuilt)


def test_a_high_bonus_player_with_certain_90_minutes_can_still_blank() -> None:
    # bonus_per90 >= 1: before T2f every sim was 2 + 1.2 -> floor 3, so never a blank (<= 2)
    rows = [proj_row(1, 100, 11, 1, position="FWD", xg_share=0.2, bonus_per90=1.2)]
    sim = run(rows, n=5000)[1]
    assert (sim.minutes == 90).all()
    blank = (sim.points[0] <= 2).mean()
    # a FWD playing 90 blanks iff he neither scores nor assists: P = exp(-0.2 * LAM_H)
    assert blank == pytest.approx(math.exp(-0.2 * LAM_H), abs=0.03)
    assert np.allclose(sim.bonus, 1.2)


def test_fractional_event_points_are_refused() -> None:
    from dataclasses import replace

    with pytest.raises(ValueError, match="whole"):
        mc.position_scoring(replace(config().scoring, assists=2.5), "MID")


def test_goalkeeper_saves_mean() -> None:
    sims = run([proj_row(1, 100, 11, 1, position="GKP", saves_per90=3.3)])
    assert abs(sims[1].events["saves"].mean() - 3.3) < tol(math.sqrt(3.3))


# --- yellow-card bans -----------------------------------------------------------------------------


def _three_gws(played: int, yellows: int) -> dict[int, mc.PlayerSim]:
    fx = rates([(100, 11, 1, 2, 1.5, 1.2), (110, 12, 2, 1, 1.3, 1.4), (120, 13, 1, 2, 1.5, 1.2)])
    rows = [
        proj_row(1, f, gw, 1, yellow_prob=1.0, yellow_cards_season=yellows)
        for f, gw in ((100, 11), (110, 12), (120, 13))
    ]
    return run(rows, fixture_rates=fx, played={1: played, 2: played}, n=200)


def test_fifth_yellow_bans_the_next_match() -> None:
    sim = _three_gws(played=10, yellows=4)[1]  # games 11, 12, 13
    assert sim.minutes[0].min() == 90  # booked in game 11: 5th yellow
    assert (sim.minutes[1] == 0).all() and (sim.events["banned"][1] == 1).all()
    assert (sim.minutes[2] == 90).all()  # one-match ban served
    assert (sim.events["yellow"][1] == 0).all()


def test_yellow_in_game_19_does_not_ban() -> None:
    sim = _three_gws(played=18, yellows=4)[1]  # games 19, 20, 21
    assert (sim.minutes == 90).all() and sim.events["banned"].sum() == 0


def test_yellow_in_game_18_bans_game_19() -> None:
    sim = _three_gws(played=17, yellows=4)[1]  # games 18, 19, 20
    assert (sim.minutes[1] == 0).all() and (sim.minutes[2] == 90).all()


def test_ban_in_a_double_removes_the_second_fixture_of_the_gameweek() -> None:
    fx = rates([(100, 11, 1, 2, 1.5, 1.2), (101, 11, 3, 1, 1.2, 1.4)])
    rows = [proj_row(1, f, 11, 1, yellow_prob=1.0, yellow_cards_season=4) for f in (100, 101)]
    sim = run(rows, fixture_rates=fx, played={1: 10, 2: 10, 3: 10}, n=100)[1]
    assert (sim.minutes[0] == 90).all() and (sim.events["banned"][0] == 1).all()


def test_ban_probability_follows_the_booking_rate() -> None:
    fx = rates([(100, 11, 1, 2, 1.5, 1.2), (110, 12, 2, 1, 1.3, 1.4)])
    rows = [
        proj_row(1, f, gw, 1, yellow_prob=0.25, yellow_cards_season=4)
        for f, gw in ((100, 11), (110, 12))
    ]
    sim = run(rows, fixture_rates=fx, played={1: 10, 2: 10})[1]
    assert abs(sim.events["banned"][1].mean() - 0.25) < 0.015


# --- doubles, blanks ----------------------------------------------------------------------------


def test_double_gameweek_is_the_sum_of_its_fixtures() -> None:
    fx = rates([(100, 11, 1, 2, LAM_H, LAM_A), (101, 11, 3, 1, 1.2, 1.4)])
    played = {1: 10, 2: 10, 3: 10}
    kw = {"xg_share": 0.3, "xa_share": 0.1, "dc_prob": 0.2, "bonus_per90": 0.4}
    both = run([proj_row(1, f, 11, 1, **kw) for f in (100, 101)], fx, played, n=500)[1]
    a = run([proj_row(1, 100, 11, 1, **kw)], fx, played, n=500)[1]
    b = run([proj_row(1, 101, 11, 1, **kw)], fx, played, n=500)[1]
    assert both.gws == (11,)
    assert np.array_equal(both.points[0], a.points[0] + b.points[0])
    assert np.allclose(both.bonus[0], a.bonus[0] + b.bonus[0])
    assert np.array_equal(both.events["goals"][0], a.events["goals"][0] + b.events["goals"][0])


def test_blank_gameweek_has_no_entry() -> None:
    fx = rates([(100, 11, 1, 2, 1.5, 1.2), (120, 13, 1, 2, 1.5, 1.2)])
    sim = run([proj_row(1, f, gw, 1) for f, gw in ((100, 11), (120, 13))], fx, n=50)[1]
    assert sim.gws == (11, 13) and sim.points.shape == (2, 50)


def test_missing_fixture_rate_fails_loudly() -> None:
    with pytest.raises(KeyError, match="fixture"):
        run([proj_row(1, 999, 11, 1)], n=10)


# --- determinism and keyed streams ----------------------------------------------------------------


def _squad_rows(players):
    fx_ids = ((100, 11), (110, 12))
    return [
        proj_row(
            p,
            f,
            gw,
            1 if p % 2 else 2,
            xg_share=0.05 * (p % 5),
            xa_share=0.04,
            p_available=0.9,
            p60=0.7,
            p1_59=0.2,
            xmins=0.9 * (0.7 * 85 + 0.2 * 25),
            dc_prob=0.3,
            bonus_per90=0.3,
            yellow_prob=0.15,
            yellow_cards_season=p % 6,
            position=("GKP", "DEF", "MID", "FWD")[p % 4],
            saves_per90=2.5 if p % 4 == 0 else 0,
        )
        for p in players
        for f, gw in fx_ids
    ]


FX2 = rates([(100, 11, 1, 2, 1.6, 1.0), (110, 12, 2, 1, 1.2, 1.3)])


def _assert_same(a: mc.PlayerSim, b: mc.PlayerSim) -> None:
    assert a.gws == b.gws
    assert np.array_equal(a.points, b.points) and np.array_equal(a.minutes, b.minutes)
    assert np.array_equal(a.bonus, b.bonus)
    assert all(np.array_equal(a.events[k], b.events[k]) for k in mc.EVENTS)


def test_same_seed_same_output_and_other_seed_differs() -> None:
    first = run(_squad_rows(range(1, 9)), FX2, n=1000)
    second = run(_squad_rows(range(1, 9)), FX2, n=1000)
    for pid in first:
        _assert_same(first[pid], second[pid])
    other = run(_squad_rows(range(1, 9)), FX2, n=1000, seed=14)
    assert not np.array_equal(first[3].points, other[3].points)


def test_adding_or_removing_a_player_leaves_every_other_player_bit_identical() -> None:
    base = run(_squad_rows(range(1, 9)), FX2, n=1000)
    more = run(_squad_rows(range(1, 13)), FX2, n=1000)  # teammates and opponents added
    fewer = run(_squad_rows([2, 5, 7]), FX2, n=1000)
    for pid, sim in base.items():
        _assert_same(sim, more[pid])
    for pid, sim in fewer.items():
        _assert_same(sim, base[pid])


def test_player_ids_filter_gives_the_same_draws() -> None:
    full = run(_squad_rows(range(1, 9)), FX2, n=500)
    some = run(_squad_rows(range(1, 9)), FX2, n=500, player_ids=[4, 6])
    assert list(some) == [4, 6]
    _assert_same(some[4], full[4])
