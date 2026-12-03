"""Gate §9: 5,000 sims x ~700 players x 6 GWs in reasonable time (target < 60 s)."""

from __future__ import annotations

import time

import pytest

from fpl_intel.models.config import load_rules
from fpl_intel.sim import montecarlo as mc
from fpl_intel.sim.summary import captain_multiplier, hist_totals_ok, summarise
from tests.sim.conftest import config, proj_row, projections, rates

N_SIMS = 5_000
N_CLUBS = 20
PLAYERS_PER_CLUB = 35  # 700 players
GWS = range(13, 19)  # 6 GWs
POSITIONS = ("GKP", "DEF", "DEF", "MID", "MID", "FWD")


def league_fixtures() -> list[tuple[int, int, int, int, float, float]]:
    """10 fixtures per GW, every club once per GW (a rotating round robin)."""
    out = []
    clubs = list(range(1, N_CLUBS + 1))
    for k, gw in enumerate(GWS):
        order = [clubs[0], *clubs[1:][k:], *clubs[1:][:k]]
        for i in range(N_CLUBS // 2):
            home, away = order[i], order[-1 - i]
            out.append((gw * 100 + i, gw, home, away, 1.2 + 0.02 * home, 1.1 + 0.02 * away))
    return out


def league_projections(fixtures) -> list[dict]:
    rows = []
    for club in range(1, N_CLUBS + 1):
        mine = [(f, gw, h, a) for f, gw, h, a, *_ in fixtures if club in (h, a)]
        for j in range(PLAYERS_PER_CLUB):
            pid = club * 100 + j
            starter = j < 14
            for fid, gw, home, _ in mine:
                rows.append(
                    proj_row(
                        pid,
                        fid,
                        gw,
                        club,
                        position=POSITIONS[j % len(POSITIONS)],
                        is_home=club == home,
                        p_available=0.95 if starter else 0.6,
                        p60=0.8 if starter else 0.1,
                        p1_59=0.1 if starter else 0.3,
                        xmins=0.95 * (0.8 * 85 + 0.1 * 25)
                        if starter
                        else 0.6 * (0.1 * 70 + 0.3 * 20),
                        xg_share=0.04 if starter else 0.005,
                        xa_share=0.04 if starter else 0.005,
                        saves_per90=3.0 if j % len(POSITIONS) == 0 else 0.0,
                        dc_prob=0.3,
                        bonus_per90=0.25,
                        yellow_prob=0.1,
                        red_prob=0.005,
                        yellow_cards_season=j % 5,
                    )
                )
    return rows


@pytest.mark.slow
def test_5000_sims_700_players_6_gws_within_target() -> None:
    fixtures = league_fixtures()
    fx = rates(fixtures)
    proj = projections(league_projections(fixtures))
    played = dict.fromkeys(range(1, N_CLUBS + 1), 12)
    cfg = config(n_sims=N_SIMS, seed=13)

    start = time.perf_counter()
    sims = list(mc.simulate_players(proj, fx, played, cfg))
    simulated = time.perf_counter() - start
    sim_player, sim_hist = summarise(
        sims, GWS.start, GWS.stop - 1, N_SIMS, 10, 2, captain_mult=captain_multiplier(load_rules())
    )
    total = time.perf_counter() - start
    print(
        f"\nsim {N_SIMS} x {len(sims)} players x 6 GWs: "
        f"simulate {simulated:.1f}s, total {total:.1f}s"
    )

    assert len(sims) == N_CLUBS * PLAYERS_PER_CLUB
    assert sim_player.height == len(sims) * 7  # 6 single-GW rows + 1 horizon row
    assert hist_totals_ok(sim_hist, N_SIMS)
    assert total < 60.0
