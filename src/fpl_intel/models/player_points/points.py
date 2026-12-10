"""Expected FPL points per component, per player per fixture (contract §5 `pts_*`, `xpts`).

Every function returns a Polars expression from expressions for its inputs and a `Scoring`
(`config/rules.yaml` `scoring` + `scoring_thresholds`); no points value is a literal here.
Notation per fixture: ``pa`` = p_available, ``p60`` / ``p1_59`` = P(60+ / 1-59 minutes | available),
``m60`` / ``m1_59`` = mean minutes of such appearances (`rates.minutes_buckets`),
``xmins = pa * (p60 * m60 + p1_59 * m1_59)``.

- appearance: ``pa * (p60 * long_play + p1_59 * short_play)``.
- goals / assists: ``exp_goals * goals_scored[pos]``, ``exp_assists * assists`` (exp_* already
  include availability and minutes through ``xmins``).
- clean sheet: ``pa * p60 * cs_prob * clean_sheets[pos]``. Needs 60+ minutes
  (`clean_sheet_minutes` = `long_play_minutes`, checked); ``cs_prob = exp(-goals_against_rate)``
  for the whole match, as the simulator draws it (contract §9). Ignores the case of a player
  subbed off after 60+ minutes before a late goal (which FPL still scores as a clean sheet).
- goals conceded: only while on the pitch. Goals against while on for ``m`` minutes are
  ``Poisson(goals_against_rate * m / 90)``; FPL scores ``goals_conceded[pos]`` per
  ``goals_conceded_per_point`` goals (floor), so per appearance type the expectation is
  ``E[floor(N / k)]`` (`poisson.expected_floor_div`), weighted by ``pa * p60`` and ``pa * p1_59``.
- saves: ``saves * E[floor(S / saves_per_point)]``, ``S ~ Poisson(saves_per90 * m / 90)``, same
  appearance-type weighting.
- defensive contribution: ``defensive_contribution[pos] * dc_prob * xmins / 90`` (PLAN: hit rate
  added per expected minute).
- bonus: ``bonus * bonus_per90 * xmins / 90`` (expected value per minute; ``bonus.scale`` is
  already in ``bonus_per90``).
- cards: ``pa * (p60 + p1_59) * (yellow_prob * yellow_cards + red_prob * red_cards)`` (per
  appearance).
- not modelled (no PLAN input): own goals, penalties saved / missed.
- ``xpts`` = sum of the nine ``pts_*`` columns.

``set_piece_mult`` stays 1.0: the chat model had no set-piece adjustment (PLAN lists set pieces
only as a later ML feature), so nothing is multiplied by it yet.
"""

from __future__ import annotations

import polars as pl

from fpl_intel.models.player_points.poisson import expected_floor_div
from fpl_intel.models.scoring import Scoring

PTS_COLS = (
    "pts_appearance",
    "pts_goals",
    "pts_assists",
    "pts_clean_sheet",
    "pts_goals_conceded",
    "pts_saves",
    "pts_dc",
    "pts_bonus",
    "pts_cards",
)


def pts_appearance(p_available: pl.Expr, p60: pl.Expr, p1_59: pl.Expr, s: Scoring) -> pl.Expr:
    return p_available * (p60 * s.long_play + p1_59 * s.short_play)


def pts_goals(exp_goals: pl.Expr, position: pl.Expr, s: Scoring) -> pl.Expr:
    return exp_goals * s.by_position("goals_scored", position)


def pts_assists(exp_assists: pl.Expr, s: Scoring) -> pl.Expr:
    return exp_assists * s.assists


def pts_clean_sheet(
    p_available: pl.Expr, p60: pl.Expr, cs_prob: pl.Expr, position: pl.Expr, s: Scoring
) -> pl.Expr:
    if s.clean_sheet_minutes != s.long_play_minutes:
        raise ValueError(
            "clean_sheet_minutes != long_play_minutes: p60 is not P(eligible for a clean sheet)"
        )
    return p_available * p60 * cs_prob * s.by_position("clean_sheets", position)


def _by_appearance(
    p_available: pl.Expr,
    p60: pl.Expr,
    p1_59: pl.Expr,
    mins_60: pl.Expr,
    mins_1_59: pl.Expr,
    rate_per90: pl.Expr,
    k: int,
) -> pl.Expr:
    """``pa * (p60 E[floor(N60/k)] + p1_59 E[floor(N1_59/k)])``, N ~ Poisson(rate * m / 90)."""
    full = expected_floor_div(rate_per90 * mins_60 / 90.0, k)
    part = expected_floor_div(rate_per90 * mins_1_59 / 90.0, k)
    return p_available * (p60 * full + p1_59 * part)


def pts_goals_conceded(
    p_available: pl.Expr,
    p60: pl.Expr,
    p1_59: pl.Expr,
    mins_60: pl.Expr,
    mins_1_59: pl.Expr,
    goals_against_rate: pl.Expr,
    position: pl.Expr,
    s: Scoring,
) -> pl.Expr:
    blocks = _by_appearance(
        p_available, p60, p1_59, mins_60, mins_1_59, goals_against_rate,
        s.goals_conceded_per_point,
    )  # fmt: skip
    return blocks * s.by_position("goals_conceded", position)


def pts_saves(
    p_available: pl.Expr,
    p60: pl.Expr,
    p1_59: pl.Expr,
    mins_60: pl.Expr,
    mins_1_59: pl.Expr,
    saves_per90: pl.Expr,
    s: Scoring,
) -> pl.Expr:
    blocks = _by_appearance(
        p_available, p60, p1_59, mins_60, mins_1_59, saves_per90, s.saves_per_point
    )
    return blocks * s.saves


def pts_dc(xmins: pl.Expr, dc_prob: pl.Expr, position: pl.Expr, s: Scoring) -> pl.Expr:
    return dc_prob * xmins / 90.0 * s.by_position("defensive_contribution", position)


def pts_bonus(xmins: pl.Expr, bonus_per90: pl.Expr, s: Scoring) -> pl.Expr:
    return bonus_per90 * xmins / 90.0 * s.bonus


def pts_cards(
    p_available: pl.Expr,
    p60: pl.Expr,
    p1_59: pl.Expr,
    yellow_prob: pl.Expr,
    red_prob: pl.Expr,
    s: Scoring,
) -> pl.Expr:
    return p_available * (p60 + p1_59) * (yellow_prob * s.yellow_cards + red_prob * s.red_cards)


def xpts() -> pl.Expr:
    """Sum of the `PTS_COLS` columns."""
    return pl.sum_horizontal([pl.col(c) for c in PTS_COLS])
