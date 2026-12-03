"""Team strength + fixture rates on small synthetic frames with hand-checkable numbers.

Synthetic params use values unlike config/params.yaml on purpose (weights 0.75/0.25, window 1,
home 1.2 / away 0.8), so a test only passes if the code reads them from params.
"""

from __future__ import annotations

import math

import polars as pl
import pytest

from fpl_intel.models import team_strength as ts
from fpl_intel.models.config import load_params


def params(**over) -> dict:
    base = {
        "season_weight": 0.75,
        "recent_weight": 0.25,
        "recent_window_gws": 1,
        "home_factor": 1.2,
        "away_factor": 0.8,
        "shrinkage": None,
    }
    return {"team_strength": {**base, **over}}


def team_gw(matches: list[tuple[int, int, int, int, float, float]]) -> pl.DataFrame:
    """Silver team_gw rows from (gw, fixture_id, home, away, xg_home, xg_away)."""
    rows = []
    for gw, fid, h, a, xh, xa in matches:
        rows.append((h, fid, gw, a, True, xh, xa))
        rows.append((a, fid, gw, h, False, xa, xh))
    schema = {
        "team_id": pl.Int32,
        "fixture_id": pl.Int32,
        "gw": pl.Int32,
        "opponent_team_id": pl.Int32,
        "was_home": pl.Boolean,
        "xg": pl.Float64,
        "xgc": pl.Float64,
    }
    return pl.DataFrame(rows, schema=schema, orient="row")


def silver(matches, clubs=(1, 2, 3, 4)) -> dict[str, pl.DataFrame]:
    teams = pl.DataFrame({"team_id": list(clubs)}, schema={"team_id": pl.Int32})
    return {"teams": teams, "team_gw": team_gw(matches)}


def fixtures(rows: list[tuple[int, int | None, int, int]]) -> pl.DataFrame:
    """Silver fixtures rows from (fixture_id, gw, team_h, team_a)."""
    return pl.DataFrame(
        rows,
        schema={"fixture_id": pl.Int32, "gw": pl.Int32, "team_h": pl.Int32, "team_a": pl.Int32},
        orient="row",
    )


# GW1: 1 v 2 (xG 2.0 - 1.0), 3 v 4 (1.5 - 1.5). League mean xG per club-match = 1.5.
ONE_GW = [(1, 1, 1, 2, 2.0, 1.0), (1, 2, 3, 4, 1.5, 1.5)]


def by_club(df: pl.DataFrame, col: str) -> dict[int, float]:
    return dict(zip(df["club_id"].to_list(), df[col].to_list(), strict=True))


# ---------------------------------------------------------------- team_strength


def test_average_team_has_index_one_and_hand_values() -> None:
    out = ts.team_strength(silver(ONE_GW), as_of_gw=1, params=params())
    att, dfn = by_club(out, "attack_index"), by_club(out, "defence_index")
    assert att == pytest.approx({1: 4 / 3, 2: 2 / 3, 3: 1.0, 4: 1.0})
    assert dfn == pytest.approx({1: 2 / 3, 2: 4 / 3, 3: 1.0, 4: 1.0})
    assert out["attack_index"].mean() == pytest.approx(1.0)
    assert out["defence_index"].mean() == pytest.approx(1.0)
    assert out["matches_season"].to_list() == [1, 1, 1, 1]
    assert out["as_of_gw"].to_list() == [1, 1, 1, 1]


def test_season_recent_blend_uses_params() -> None:
    # GW1 1 v 2 (3.0 - 1.0); GW2 2 v 1 (1.0 - 1.0). Window 1 GW = GW2 only.
    # club 1: for season 2.0, recent 1.0 -> 0.75*2 + 0.25*1 = 1.75; against 1.0 / 1.0 -> 1.0
    # club 2: for 1.0 / 1.0 -> 1.0; against 2.0 / 1.0 -> 1.75. Mean blend = 1.375.
    m = [(1, 1, 1, 2, 3.0, 1.0), (2, 2, 2, 1, 1.0, 1.0)]
    out = ts.team_strength(silver(m, clubs=(1, 2)), as_of_gw=2, params=params())
    assert by_club(out, "xg_for_season") == pytest.approx({1: 2.0, 2: 1.0})
    assert by_club(out, "xg_for_recent") == pytest.approx({1: 1.0, 2: 1.0})
    assert by_club(out, "xg_against_season") == pytest.approx({1: 1.0, 2: 2.0})
    assert by_club(out, "attack_index") == pytest.approx({1: 1.75 / 1.375, 2: 1.0 / 1.375})
    assert by_club(out, "defence_index") == pytest.approx({1: 1.0 / 1.375, 2: 1.75 / 1.375})
    assert ts.league_avg_goals(out) == pytest.approx(1.375)
    assert by_club(out, "matches_recent") == {1: 1, 2: 1}
    assert by_club(out, "matches_season") == {1: 2, 2: 2}


def test_league_avg_goals_column_is_mean_blended_xg_for() -> None:
    # ONE_GW: blended xG-for per club 2.0, 1.0, 1.5, 1.5 -> mean 1.5 on every row.
    out = ts.team_strength(silver(ONE_GW), as_of_gw=1, params=params())
    assert out["league_avg_goals"].to_list() == pytest.approx([1.5] * 4)
    assert ts.league_avg_goals(out) == pytest.approx(1.5)
    # avg * attack_index reproduces each club's blended xG-for
    blended = out["league_avg_goals"] * out["attack_index"]
    assert blended.to_list() == pytest.approx([2.0, 1.0, 1.5, 1.5])


def test_league_avg_goals_rejects_missing_or_mixed_column() -> None:
    out = ts.team_strength(silver(ONE_GW), as_of_gw=1, params=params())
    with pytest.raises(KeyError, match="league_avg_goals"):
        ts.league_avg_goals(out.drop("league_avg_goals"))
    mixed = out.with_columns(league_avg_goals=pl.Series([1.0, 2.0, 1.0, 1.0]))
    with pytest.raises(ValueError, match="one non-null value"):
        ts.league_avg_goals(mixed)


def test_as_of_gw_cutoff_excludes_later_matches() -> None:
    m = [(1, 1, 1, 2, 3.0, 1.0), (2, 2, 2, 1, 1.0, 1.0)]
    later = [*m, (3, 3, 1, 2, 9.0, 0.1)]
    a = ts.team_strength(silver(m, clubs=(1, 2)), as_of_gw=2, params=params())
    b = ts.team_strength(silver(later, clubs=(1, 2)), as_of_gw=2, params=params())
    assert a.equals(b)
    c = ts.team_strength(silver(later, clubs=(1, 2)), as_of_gw=3, params=params())
    assert not a.equals(c)
    assert by_club(c, "matches_season") == {1: 3, 2: 3}


def test_recent_window_counts_gws_with_double_and_blank() -> None:
    # GW2: club 1 plays twice (double), club 4 does not play (blank). Window = 1 GW.
    m = [
        (1, 1, 1, 2, 1.0, 1.0),
        (1, 2, 3, 4, 1.0, 1.0),
        (2, 3, 1, 3, 2.0, 1.0),
        (2, 4, 2, 1, 1.0, 1.0),
    ]
    out = ts.team_strength(silver(m), as_of_gw=2, params=params())
    assert by_club(out, "matches_recent") == {1: 2, 2: 1, 3: 1, 4: 0}
    assert by_club(out, "matches_season") == {1: 3, 2: 2, 3: 2, 4: 1}
    assert by_club(out, "xg_for_recent")[1] == pytest.approx(1.5)  # (2.0 + 1.0) / 2
    # no match in the window -> recent falls back to season
    row4 = out.filter(pl.col("club_id") == 4)
    assert row4["xg_for_recent"].item() == row4["xg_for_season"].item()
    assert row4["xg_against_recent"].item() == row4["xg_against_season"].item()


def test_contract_columns_dtypes_and_order() -> None:
    out = ts.team_strength(silver(ONE_GW), as_of_gw=1, params=params())
    assert out.columns == list(ts.STRENGTH_COLS)
    assert dict(out.schema) == ts.STRENGTH_COLS
    assert out["club_id"].to_list() == [1, 2, 3, 4]
    assert out["model_version"].unique().to_list() == [ts.MODEL_VERSION]


def test_accepts_a_loader_callable() -> None:
    data = silver(ONE_GW)
    a = ts.team_strength(data, as_of_gw=1, params=params())
    b = ts.team_strength(data.__getitem__, as_of_gw=1, params=params())
    assert a.equals(b)


def test_club_without_matches_fails_loudly() -> None:
    with pytest.raises(ValueError, match=r"club\(s\) \[5\]"):
        ts.team_strength(silver(ONE_GW, clubs=(1, 2, 3, 4, 5)), as_of_gw=1, params=params())
    with pytest.raises(ValueError, match="as_of_gw"):
        ts.team_strength(silver(ONE_GW), as_of_gw=0, params=params())


@pytest.mark.parametrize(
    ("over", "exc"),
    [
        ({"season_weight": 0.6, "recent_weight": 0.5}, ValueError),
        ({"season_weight": 1.2, "recent_weight": -0.2}, ValueError),
        ({"recent_window_gws": 0}, ValueError),
        ({"recent_window_gws": 2.5}, ValueError),
        ({"home_factor": 0.0}, ValueError),
        ({"shrinkage": 0.3}, NotImplementedError),
    ],
)
def test_bad_params_fail_loudly(over, exc) -> None:
    with pytest.raises(exc):
        ts.team_strength(silver(ONE_GW), as_of_gw=1, params=params(**over))


def test_default_params_come_from_config_file() -> None:
    cfg = load_params()
    a = ts.team_strength(silver(ONE_GW), as_of_gw=1)
    b = ts.team_strength(silver(ONE_GW), as_of_gw=1, params=cfg)
    assert a.equals(b)


# ---------------------------------------------------------------- fixture_rates


def strength_one_gw(p=None) -> pl.DataFrame:
    return ts.team_strength(silver(ONE_GW), as_of_gw=1, params=p or params())


def test_rates_hand_values_home_away_and_cs() -> None:
    # avg = 1.5; club 1 attack 4/3, defence 2/3; club 2 attack 2/3, defence 4/3; 3 and 4 average.
    fx = fixtures([(10, 2, 1, 2), (11, 2, 3, 4)])
    out = ts.fixture_rates(strength_one_gw(), fx, gw_from=2, gw_to=2, params=params())
    gfr = by_club(out, "goals_for_rate")
    assert gfr[1] == pytest.approx(1.5 * (4 / 3) * (4 / 3) * 1.2)  # 3.2
    assert gfr[2] == pytest.approx(1.5 * (2 / 3) * (2 / 3) * 0.8)  # 0.5333
    assert gfr[3] == pytest.approx(1.8)
    assert gfr[4] == pytest.approx(1.2)
    cs = by_club(out, "cs_prob")
    assert cs[1] == pytest.approx(math.exp(-gfr[2]))
    assert cs[3] == pytest.approx(math.exp(-1.2))
    assert cs[4] == pytest.approx(math.exp(-1.8))
    assert by_club(out, "is_home") == {1: True, 2: False, 3: True, 4: False}
    assert by_club(out, "opponent_id") == {1: 2, 2: 1, 3: 4, 4: 3}


def test_home_away_factor_from_config_params() -> None:
    cfg = load_params()
    hf, af = cfg["team_strength"]["home_factor"], cfg["team_strength"]["away_factor"]
    strength = ts.team_strength(silver(ONE_GW), as_of_gw=1, params=cfg)
    out = ts.fixture_rates(strength, fixtures([(11, 2, 3, 4)]), 2, 2, params=cfg)
    gfr = by_club(out, "goals_for_rate")
    avg = ts.league_avg_goals(strength)
    assert gfr[3] == pytest.approx(avg * hf)
    assert gfr[4] == pytest.approx(avg * af)


def test_rates_read_league_avg_goals_from_the_strength_frame() -> None:
    # Doubling the stored league average doubles every rate: fixture_rates uses the column.
    s = strength_one_gw()
    fx = fixtures([(10, 2, 1, 2), (11, 2, 3, 4)])
    base = ts.fixture_rates(s, fx, 2, 2, params=params())
    doubled = ts.fixture_rates(
        s.with_columns(league_avg_goals=pl.col("league_avg_goals") * 2), fx, 2, 2, params=params()
    )
    assert doubled["goals_for_rate"].to_list() == pytest.approx(
        (base["goals_for_rate"] * 2).to_list()
    )


def test_goals_against_is_opponent_goals_for() -> None:
    fx = fixtures([(10, 2, 1, 2), (11, 2, 3, 4), (12, 3, 2, 3)])
    out = ts.fixture_rates(strength_one_gw(), fx, gw_from=2, gw_to=3, params=params())
    opp = out.select(
        "fixture_id",
        pl.col("club_id").alias("opponent_id"),
        pl.col("goals_for_rate").alias("opp_gfr"),
    )
    j = out.join(opp, on=["fixture_id", "opponent_id"])
    assert j.height == out.height
    assert (j["goals_against_rate"] == j["opp_gfr"]).all()
    assert (out["cs_prob"] - (-out["goals_against_rate"]).exp()).abs().max() < 1e-12


def test_double_and_blank_gw_and_range() -> None:
    # GW2: club 1 double (fx 10, 11), club 4 blank. GW3: fx 12. Unscheduled fx 13 (gw null).
    fx = fixtures([(10, 2, 1, 2), (11, 2, 3, 1), (12, 3, 4, 2), (13, None, 2, 3)])
    out = ts.fixture_rates(strength_one_gw(), fx, gw_from=2, gw_to=2, params=params())
    assert out.height == 4
    assert out["fixture_id"].unique().sort().to_list() == [10, 11]
    assert out.filter(pl.col("club_id") == 1)["fixture_id"].to_list() == [10, 11]
    assert out.filter(pl.col("club_id") == 4).height == 0
    wide = ts.fixture_rates(strength_one_gw(), fx, gw_from=2, gw_to=3, params=params())
    assert wide["fixture_id"].unique().sort().to_list() == [10, 11, 12]
    assert wide.select(ts.RATES_PK).n_unique() == wide.height == 6


def test_rates_contract_columns_and_sort() -> None:
    fx = fixtures([(11, 2, 3, 4), (10, 2, 1, 2)])
    out = ts.fixture_rates(strength_one_gw(), fx, gw_from=2, gw_to=2, params=params())
    assert out.columns == list(ts.RATES_COLS)
    assert dict(out.schema) == ts.RATES_COLS
    assert out.select(ts.RATES_PK).rows() == [(10, 1), (10, 2), (11, 3), (11, 4)]
    assert out["model_version"].unique().to_list() == [ts.MODEL_VERSION]


def test_rates_guard_leakage_range_and_unknown_club() -> None:
    s = strength_one_gw()
    fx = fixtures([(10, 2, 1, 2)])
    with pytest.raises(ValueError, match="after the strength as_of_gw"):
        ts.fixture_rates(s, fx, gw_from=1, gw_to=2, params=params())
    with pytest.raises(ValueError, match="gw_from"):
        ts.fixture_rates(s, fx, gw_from=3, gw_to=2, params=params())
    with pytest.raises(ValueError, match=r"club\(s\) \[9\]"):
        ts.fixture_rates(s, fixtures([(10, 2, 1, 9)]), gw_from=2, gw_to=2, params=params())


def test_same_inputs_same_output() -> None:
    fx = fixtures([(10, 2, 1, 2), (11, 2, 3, 4)])
    a = ts.fixture_rates(strength_one_gw(), fx, 2, 2, params=params())
    b = ts.fixture_rates(strength_one_gw(), fx, 2, 2, params=params())
    assert a.equals(b)
