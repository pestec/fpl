"""Full `gold.projections` frame on the synthetic silver of test_frame (plus per-match stats).

Adds to test_frame's history: player 103 (DEF, club 2) GW1 DC 8 (hit at the synthetic DEF
threshold 8), bonus 2, one yellow; player 104 (made a GKP, club 3) GW1 2 saves in 30 minutes.
"""

from __future__ import annotations

import math

import polars as pl
import pytest

from fpl_intel.models import player_points
from fpl_intel.models.config import load_rules
from fpl_intel.models.player_points import assemble
from fpl_intel.models.player_points.poisson import expected_floor_div
from fpl_intel.transform.gold.schemas import PROJECTIONS, GoldValidationError, validate
from tests.models.player_points import test_frame as tf
from tests.models.player_points.synth import params, players

STATS = ("saves", "bonus", "defensive_contribution", "yellow_cards", "red_cards")
EXTRA = {
    (103, 10): {"defensive_contribution": 8, "bonus": 2, "yellow_cards": 1},
    (104, 11): {"saves": 2},
}


def player_gw() -> pl.DataFrame:
    pg = tf.PG.with_columns(pl.lit(0, dtype=pl.Int32).alias(c) for c in STATS)
    for (pid, fid), vals in EXTRA.items():
        hit = (pl.col("player_id") == pid) & (pl.col("fixture_id") == fid)
        pg = pg.with_columns(
            pl.when(hit).then(pl.lit(v, dtype=pl.Int32)).otherwise(pl.col(c)).alias(c)
            for c, v in vals.items()
        )
    return pg


PLAYERS = players(
    [(101, 1, "FWD"), (102, 4, "MID"), (103, 2, "DEF"), (104, 3, "GKP"), (105, 2, "FWD")]
)


def build(**over) -> assemble.Projections:
    silver = tf.silver(player_gw=player_gw(), players=PLAYERS, **over)
    return player_points.projections(
        silver, as_of_gw=2, gw_from=3, gw_to=4, params=params(), rules=load_rules()
    )


def with_run(df: pl.DataFrame) -> pl.DataFrame:
    return df.with_columns(pl.lit("r1").alias("run_id"), pl.lit("h1").alias("inputs_hash"))


def test_frame_has_every_contract_column_and_validates() -> None:
    res = build()
    out = res.frame
    assert out.columns == list(assemble.PROJECTION_COLS)
    assert set(PROJECTIONS.names) - set(out.columns) == {"run_id", "inputs_hash"}
    validate(PROJECTIONS, with_run(out))
    assert out["model_version"].unique().to_list() == [player_points.MODEL_VERSION]
    assert out["set_piece_mult"].unique().to_list() == [1.0]
    frame_name, avail, *_ = res
    assert frame_name.equals(out) and avail.after_deadline is False


def test_xpts_is_the_sum_of_components() -> None:
    out = build().frame
    total = out.select(pl.sum_horizontal(pl.col("^pts_.*$")).alias("s"))["s"]
    assert (out["xpts"] - total).abs().max() < 1e-9


def test_rows_doubles_and_blanks_follow_the_t2a_frame() -> None:
    out = build().frame
    base = tf.build().frame
    assert out.select("player_id", "fixture_id").equals(base.select("player_id", "fixture_id"))
    assert out.filter((pl.col("player_id") == 101) & (pl.col("gw") == 3)).height == 2  # double
    assert out.filter((pl.col("player_id") == 102) & (pl.col("gw") == 3)).height == 0  # blank


def test_hand_values_defender() -> None:
    res = build()
    r = tf.row(res.frame, 103, 40)  # GW4 away at club 4; injured now, 0.5 back by GW4
    fx = res.fixture_rates.filter((pl.col("fixture_id") == 40) & (pl.col("club_id") == 2)).row(
        0, named=True
    )
    pa, p60, xmins = 0.5, 0.5, 22.5
    assert (r["p_available"], r["p60"], r["p1_59"], r["xmins"]) == (pa, p60, 0.0, xmins)
    # DC: 1 hit in 90 min, no recent minutes -> 1.0 per 90; bonus 2 per 90 * scale 0.5
    assert (r["dc_prob"], r["bonus_per90"], r["yellow_prob"]) == pytest.approx((1.0, 1.0, 1.0))
    assert r["yellow_cards_season"] == 1
    assert r["pts_appearance"] == pytest.approx(pa * p60 * 2)
    assert r["pts_dc"] == pytest.approx(1.0 * xmins / 90 * 2)
    assert r["pts_bonus"] == pytest.approx(1.0 * xmins / 90)
    assert r["pts_cards"] == pytest.approx(pa * p60 * -1)
    assert r["pts_clean_sheet"] == pytest.approx(pa * p60 * fx["cs_prob"] * 4)
    mu = fx["goals_against_rate"]
    blocks = (mu - (1 - math.exp(-2 * mu)) / 2) / 2  # 90 minutes on the pitch
    assert r["pts_goals_conceded"] == pytest.approx(-pa * p60 * blocks)
    assert r["pts_goals"] == r["pts_assists"] == r["pts_saves"] == 0.0


def test_hand_values_goalkeeper_saves() -> None:
    r = tf.row(build().frame, 104, 31)  # GW3, available, 30-minute sub in a 2-GW window
    assert (r["p_available"], r["p60"], r["p1_59"]) == (1.0, 0.0, 0.5)
    assert r["saves_per90"] == pytest.approx(6.0)  # 2 saves in 30 min
    mu = pl.DataFrame({"m": [6.0 * 30 / 90]})
    blocks = mu.select(expected_floor_div(pl.col("m"), 3))["m"][0]
    assert r["pts_saves"] == pytest.approx(0.5 * blocks)
    assert r["pts_clean_sheet"] == 0.0  # never 60+ minutes
    assert r["pts_dc"] == 0.0  # GKP


def test_unavailable_row_scores_zero() -> None:
    # 103's GW3 row: injured (0 %) -> every component 0
    r = tf.row(build().frame, 103, 30)
    assert r["p_available"] == 0.0
    assert all(r[c] == 0.0 for c in (*player_points.points.PTS_COLS, "xpts"))


def test_deterministic_and_validates_on_bad_schema() -> None:
    a, b = build().frame, build().frame
    assert a.equals(b)
    with pytest.raises(GoldValidationError, match="missing columns"):
        validate(PROJECTIONS, with_run(a.drop("pts_dc")))
