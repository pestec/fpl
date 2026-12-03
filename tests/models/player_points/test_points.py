"""Expected points per component (hand-checkable values, 2026-27 scoring from rules.yaml)."""

from __future__ import annotations

import copy
import math

import polars as pl
import pytest

from fpl_intel.models.config import load_params, load_rules
from fpl_intel.models.player_points import points as pts
from fpl_intel.models.player_points.poisson import expected_floor_div
from fpl_intel.models.scoring import load_scoring

S = load_scoring(load_rules(), load_params())
c = pl.col


def ev(expr: pl.Expr, **cols) -> list[float]:
    n = max(len(v) if isinstance(v, list) else 1 for v in cols.values())
    data = {k: v if isinstance(v, list) else [v] * n for k, v in cols.items()}
    return pl.DataFrame(data).select(expr.alias("v"))["v"].to_list()


def test_appearance_long_and_short() -> None:
    e = pts.pts_appearance(c("pa"), c("p60"), c("p1_59"), S)
    # sure starter: 2; sure sub: 1; 50 % available, 60/30 split: 0.5 * (0.6*2 + 0.3*1)
    got = ev(e, pa=[1.0, 1.0, 0.5, 0.0], p60=[1.0, 0.0, 0.6, 1.0], p1_59=[0.0, 1.0, 0.3, 0.0])
    assert got == pytest.approx([2.0, 1.0, 0.75, 0.0])


def test_goals_by_position_and_assists() -> None:
    e = pts.pts_goals(c("xg"), c("pos"), S)
    got = ev(e, xg=0.5, pos=["GKP", "DEF", "MID", "FWD"])
    assert got == pytest.approx([5.0, 3.0, 2.5, 2.0])
    assert ev(pts.pts_assists(c("xa"), S), xa=0.4) == pytest.approx([1.2])
    with pytest.raises(pl.exceptions.InvalidOperationError):
        ev(e, xg=0.5, pos=["AM"])


def test_clean_sheet_needs_60_minutes() -> None:
    e = pts.pts_clean_sheet(c("pa"), c("p60"), c("cs"), c("pos"), S)
    cs = math.exp(-1.2)
    got = ev(
        e, pa=0.9, p60=[0.5, 0.5, 0.5, 0.5, 0.0], cs=cs, pos=["GKP", "DEF", "MID", "FWD", "DEF"]
    )
    assert got == pytest.approx([0.9 * 0.5 * cs * 4, 0.9 * 0.5 * cs * 4, 0.9 * 0.5 * cs, 0.0, 0.0])


def test_clean_sheet_guard_when_thresholds_differ() -> None:
    rules = copy.deepcopy(load_rules())
    rules["scoring_thresholds"]["clean_sheet_minutes"] = 45
    with pytest.raises(ValueError, match="clean_sheet_minutes != long_play_minutes"):
        pts.pts_clean_sheet(c("a"), c("b"), c("c"), c("d"), load_scoring(rules, load_params()))


def gc_expr() -> pl.Expr:
    return pts.pts_goals_conceded(
        c("pa"), c("p60"), c("p1_59"), c("m60"), c("m1_59"), c("ga"), c("pos"), S
    )


def test_goals_conceded_only_on_pitch_per_two_goals() -> None:
    # 90-minute starter, opponent rate 1.5: -1 * E[floor(N/2)], N ~ Poisson(1.5)
    full = (1.5 - (1 - math.exp(-3.0)) / 2) / 2
    got = ev(gc_expr(), pa=1.0, p60=1.0, p1_59=0.0, m60=90.0, m1_59=0.0, ga=1.5, pos="DEF")
    assert got == pytest.approx([-full])
    # 30-minute sub only sees 30/90 of the goals
    mu = 1.5 * 30 / 90
    part = (mu - (1 - math.exp(-2 * mu)) / 2) / 2
    got = ev(gc_expr(), pa=1.0, p60=0.0, p1_59=1.0, m60=0.0, m1_59=30.0, ga=1.5, pos="GKP")
    assert got == pytest.approx([-part])
    # mixed, 80 % available, and MID / FWD lose nothing
    got = ev(
        gc_expr(),
        pa=0.8,
        p60=0.5,
        p1_59=0.25,
        m60=90.0,
        m1_59=30.0,
        ga=1.5,
        pos=["DEF", "MID", "FWD"],
    )
    assert got == pytest.approx([-0.8 * (0.5 * full + 0.25 * part), 0.0, 0.0])
    # not on the pitch: nothing conceded
    got = ev(gc_expr(), pa=0.0, p60=1.0, p1_59=0.0, m60=90.0, m1_59=0.0, ga=3.0, pos="DEF")
    assert got == [0.0]


def test_saves_per_three() -> None:
    e = pts.pts_saves(c("pa"), c("p60"), c("p1_59"), c("m60"), c("m1_59"), c("s90"), S)
    got = ev(e, pa=1.0, p60=1.0, p1_59=0.0, m60=90.0, m1_59=0.0, s90=3.0)
    want = pl.DataFrame({"mu": [3.0]}).select(expected_floor_div(c("mu"), 3))["mu"][0]
    assert got == pytest.approx([want])
    assert 0.0 < got[0] < 1.0  # E[floor(N/3)] < mu/3 = 1
    assert ev(e, pa=1.0, p60=1.0, p1_59=0.0, m60=90.0, m1_59=0.0, s90=0.0) == [0.0]


def test_dc_by_position_per_expected_minute() -> None:
    e = pts.pts_dc(c("xmins"), c("dc"), c("pos"), S)
    got = ev(e, xmins=45.0, dc=0.6, pos=["DEF", "MID", "FWD", "GKP"])
    assert got == pytest.approx([0.6 * 0.5 * 2, 0.6 * 0.5 * 2, 0.6 * 0.5 * 2, 0.0])


def test_bonus_and_cards() -> None:
    assert ev(pts.pts_bonus(c("xmins"), c("b90"), S), xmins=60.0, b90=0.9) == pytest.approx([0.6])
    e = pts.pts_cards(c("pa"), c("p60"), c("p1_59"), c("y"), c("r"), S)
    got = ev(e, pa=0.5, p60=0.6, p1_59=0.2, y=0.25, r=0.02)
    assert got == pytest.approx([0.5 * 0.8 * (0.25 * -1 + 0.02 * -3)])


def test_xpts_is_sum_of_components() -> None:
    vals = {name: float(i + 1) / 7 for i, name in enumerate(pts.PTS_COLS)}
    got = pl.DataFrame({k: [v] for k, v in vals.items()}).select(pts.xpts().alias("x"))["x"][0]
    assert got == pytest.approx(sum(vals.values()), abs=1e-12)
    assert len(pts.PTS_COLS) == 9
