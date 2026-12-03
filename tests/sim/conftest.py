"""Simulator test inputs: the real scoring table, synthetic fixture rates and projection rows."""

from __future__ import annotations

import math
from collections.abc import Iterable

import polars as pl

from fpl_intel.models.config import load_params, load_rules
from fpl_intel.models.scoring import load_scoring
from fpl_intel.sim.montecarlo import CardRules, SimConfig
from fpl_intel.transform.gold.schemas import PROJECTIONS

# The real points table: rules.yaml `scoring` + `scoring_thresholds` (+ params DC thresholds).
SCORING = load_scoring(load_rules(), load_params())
CARDS = CardRules(yellow_ban_threshold=5, yellow_ban_before_club_game=19, yellow_ban_matches=1)
ASSIST_RATE = 0.9


def config(n_sims: int = 4000, seed: int = 13, assist_rate: float = ASSIST_RATE) -> SimConfig:
    return SimConfig(n_sims, seed, assist_rate, SCORING, CARDS)


def rates(fixtures: Iterable[tuple[int, int, int, int, float, float]]) -> pl.DataFrame:
    """Fixture rates from (fixture_id, gw, home_club, away_club, rate_home, rate_away)."""
    rows = []
    for fid, gw, home, away, lam_h, lam_a in fixtures:
        for club, opp, is_home, lf, la in (
            (home, away, True, lam_h, lam_a),
            (away, home, False, lam_a, lam_h),
        ):
            rows.append(
                {
                    "fixture_id": fid,
                    "gw": gw,
                    "club_id": club,
                    "opponent_id": opp,
                    "is_home": is_home,
                    "goals_for_rate": lf,
                    "goals_against_rate": la,
                    "cs_prob": math.exp(-la),
                }
            )
    i32 = pl.Int32
    return pl.DataFrame(
        rows,
        schema={
            "fixture_id": i32,
            "gw": i32,
            "club_id": i32,
            "opponent_id": i32,
            "is_home": pl.Boolean,
            "goals_for_rate": pl.Float64,
            "goals_against_rate": pl.Float64,
            "cs_prob": pl.Float64,
        },
    )


_PROJ_SCHEMA = {
    c.name: c.dtype
    for c in PROJECTIONS.cols
    if c.name not in ("run_id", "model_version", "inputs_hash")
}


def proj_row(player_id: int, fixture_id: int, gw: int, club_id: int, **kw) -> dict:
    """A full contract §5 row; defaults = an always-available 90-minute player with no output."""
    row = {name: 0.0 for name, dtype in _PROJ_SCHEMA.items() if dtype == pl.Float64}
    row.update(
        {
            "player_id": player_id,
            "fixture_id": fixture_id,
            "gw": gw,
            "club_id": club_id,
            "opponent_id": 0,
            "position": "MID",
            "is_home": True,
            "p_available": 1.0,
            "p60": 1.0,
            "p1_59": 0.0,
            "xmins": 90.0,
            "set_piece_mult": 1.0,
            "yellow_cards_season": 0,
        }
    )
    row.update(kw)
    return row


def projections(rows: Iterable[dict]) -> pl.DataFrame:
    return pl.DataFrame(list(rows), schema=_PROJ_SCHEMA)
