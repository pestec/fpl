"""Hold-out backtest (T6a): metrics, bootstrap, leakage guard, variants, the default option.

Offline: hand-checkable synthetic numbers plus the checked-in GW13 extract
(`tests/fixtures/gw13/`, silver up to GW12). The extract has fixtures and a deadline for GW13
only, so `extract_until_12` adds GW12's fixtures (from its `team_gw` rows) and a GW12 deadline,
letting a projection with as_of 11 be scored against GW12's actual points.
"""

from __future__ import annotations

import copy
import io
import json
import sys
from datetime import UTC, datetime

import numpy as np
import polars as pl
import pytest

from fpl_intel.learn import holdout as ho
from fpl_intel.models import player_points
from fpl_intel.models import team_strength as ts
from fpl_intel.models.config import load_params, load_rules
from fpl_intel.models.player_points import attack as at
from fpl_intel.models.reference_check import DEFAULT_SILVER, load_silver_dir

GW12_DEADLINE = datetime(2026, 11, 27, 18, 30, tzinfo=UTC)  # test input, as in silver gameweeks


@pytest.fixture(scope="module")
def extract() -> dict[str, pl.DataFrame]:
    return load_silver_dir(DEFAULT_SILVER)


@pytest.fixture(scope="module")
def silver12(extract) -> dict[str, pl.DataFrame]:
    """The extract plus GW12 fixtures and deadline, so GW12 can be a hold-out target."""
    s = dict(extract)
    fx12 = (
        s["team_gw"]
        .filter(pl.col("gw") == 12)
        .group_by("fixture_id", "gw")
        .agg(pl.col("team_id").min().alias("team_h"), pl.col("team_id").max().alias("team_a"))
        .select(s["fixtures"].columns)
    )
    s["fixtures"] = pl.concat([s["fixtures"], fx12.cast(s["fixtures"].schema)])
    gw = pl.DataFrame({"gw": [12], "deadline_time": [GW12_DEADLINE]})
    s["gameweeks"] = pl.concat([s["gameweeks"], gw.cast(s["gameweeks"].schema)])
    return s


@pytest.fixture(scope="module")
def params() -> dict:
    return load_params()


@pytest.fixture(scope="module")
def rules() -> dict:
    return load_rules()


# --- metrics on hand-checkable numbers -----------------------------------------------------------


def test_metrics_hand_values() -> None:
    # err = pred - actual = [-1, 0, -2]; pred mean 2, actual mean 3; cov 1, var(pred) 2/3
    m = ho.metrics(np.array([1.0, 2.0, 3.0]), np.array([2.0, 2.0, 5.0]))
    assert m["n"] == 3
    assert m["mae"] == pytest.approx(1.0)
    assert m["rmse"] == pytest.approx(np.sqrt(5 / 3))
    assert m["bias"] == pytest.approx(-1.0)
    assert m["cal_slope"] == pytest.approx(1.5)
    assert m["cal_intercept"] == pytest.approx(0.0)


def test_metrics_calibration_recovers_a_line() -> None:
    pred = np.array([0.5, 1.0, 2.0, 4.0])
    m = ho.metrics(pred, 2.0 * pred + 1.0)
    assert m["cal_slope"] == pytest.approx(2.0)
    assert m["cal_intercept"] == pytest.approx(1.0)


def test_metrics_edge_cases() -> None:
    assert ho.metrics(np.array([]), np.array([]))["n"] == 0
    flat = ho.metrics(np.array([2.0, 2.0]), np.array([1.0, 3.0]))
    assert flat["mae"] == pytest.approx(1.0) and np.isnan(flat["cal_slope"])


def test_top_k_actual_per_gw_then_mean() -> None:
    rows = pl.DataFrame(
        {
            "gw": [1, 1, 1, 2, 2],
            "player_id": [1, 2, 3, 1, 2],
            "pred": [5.0, 4.0, 1.0, 2.0, 3.0],
            "actual": [10.0, 0.0, 20.0, 1.0, 7.0],
        }
    )
    # GW1 top 2 by pred: players 1, 2 -> (10 + 0) / 2 = 5; GW2: players 2, 1 -> 4 -> mean 4.5
    assert ho.top_k_actual(rows, 2) == pytest.approx(4.5)
    assert ho.top_k_by_gw(rows, 1)["top_k"].to_list() == [10.0, 7.0]


# --- bootstrap ---------------------------------------------------------------------------------


def test_bootstrap_same_seed_same_ci_and_seed_matters() -> None:
    d = np.random.default_rng(0).normal(size=500)
    a, b = ho.paired_bootstrap(d, seed=7, n_boot=300), ho.paired_bootstrap(d, seed=7, n_boot=300)
    assert a == b
    assert ho.paired_bootstrap(d, seed=8, n_boot=300) != a
    blocks = np.repeat(np.arange(5), 100)
    assert ho.paired_bootstrap(d, 7, 300, blocks=blocks) == ho.paired_bootstrap(
        d, 7, 300, blocks=blocks
    )


def test_bootstrap_hand_cases() -> None:
    const = ho.paired_bootstrap(np.full(10, -0.5), seed=1, n_boot=200)
    assert const == {"mean": -0.5, "lo": -0.5, "hi": -0.5}
    # blocks a = [1, 1], b = [4]: every resample mean is a size-weighted mix in [1, 4]
    ci = ho.paired_bootstrap(np.array([1.0, 1.0, 4.0]), 3, 500, level=0.9, blocks=["a", "a", "b"])
    assert ci["mean"] == pytest.approx(2.0)
    assert 1.0 <= ci["lo"] < ci["hi"] <= 4.0


# --- leakage guard -------------------------------------------------------------------------------


def test_cut_silver_passes_the_guard(silver12) -> None:
    cut = ho.cut_silver(silver12, 11)
    ho.check_cut(cut, 11)
    assert cut["player_gw"]["gw"].max() == 11 and cut["team_gw"]["gw"].max() == 11
    assert cut["prices_daily"]["snapshot_ts"].max() < GW12_DEADLINE


def test_cut_players_drop_current_club(silver12) -> None:
    """`players.team_id` is today's club, not the one at as_of; the projection takes the club from
    the snapshot, so the cut drops it and the guard refuses it."""
    assert "team_id" in silver12["players"].columns
    cut = ho.cut_silver(silver12, 11)
    assert "team_id" not in cut["players"].columns
    cut["players"] = cut["players"].with_columns(pl.lit(1).alias("team_id"))
    with pytest.raises(ho.LeakageError, match=r"players carries post-as-of columns \['team_id'\]"):
        ho.check_cut(cut, 11)


def test_guard_fires_on_uncut_silver(silver12) -> None:
    with pytest.raises(ho.LeakageError, match="player_gw has rows after GW11"):
        ho.check_cut(silver12, 11)


@pytest.mark.parametrize(
    ("table", "change", "match"),
    [
        ("team_gw", "future_row", "team_gw has rows after GW11"),
        ("prices_daily", "late_snapshot", "prices_daily snapshot at/after the GW12 deadline"),
        ("players", "extra_col", r"players carries post-as-of columns \['total_points'\]"),
        ("fixtures", "extra_col", r"fixtures carries post-as-of columns \['total_points'\]"),
    ],
)
def test_guard_fires_per_rule(silver12, table, change, match) -> None:
    cut = ho.cut_silver(silver12, 11)
    if change == "future_row":
        cut[table] = silver12[table]
    elif change == "late_snapshot":
        cut[table] = cut[table].with_columns(pl.lit(GW12_DEADLINE).alias("snapshot_ts"))
    else:
        cut[table] = cut[table].with_columns(pl.lit(0).alias("total_points"))
    with pytest.raises(ho.LeakageError, match=match):
        ho.check_cut(cut, 11)


def test_gw_rows_refuses_leaky_inputs(silver12, params, rules, monkeypatch) -> None:
    monkeypatch.setattr(ho, "cut_silver", lambda silver, as_of: dict(silver))
    with pytest.raises(ho.LeakageError):
        ho.gw_rows(silver12, params, rules, 12)


def test_neutral_snapshot_club_of_last_match_and_available() -> None:
    pg = pl.DataFrame(
        {
            "player_id": [1, 1, 1, 2],
            "fixture_id": [10, 20, 30, 10],
            "gw": [1, 2, 3, 1],
            "team_id": [5, 6, 7, 5],  # player 1 moves to club 6 in GW2, 7 only after as_of 2
            "value": [50, 51, 52, 45],
        },
        schema_overrides={"player_id": pl.Int32, "team_id": pl.Int32, "value": pl.Int32},
    )
    deadline = datetime(2026, 9, 1, 18, 0, tzinfo=UTC)
    prices = pl.DataFrame(
        schema={
            "snapshot_date": pl.Date,
            "snapshot_ts": pl.Datetime("us", "UTC"),
            "player_id": pl.Int32,
            "team_id": pl.Int32,
            "now_cost": pl.Int32,
            "status": pl.Utf8,
            "chance_of_playing_next_round": pl.Int32,
        }
    )
    snap = ho.neutral_snapshot(pg, prices, 2, deadline).sort("player_id")
    assert snap.schema == prices.schema
    assert snap["team_id"].to_list() == [6, 5]
    assert snap["now_cost"].to_list() == [51, 45]
    assert snap["status"].to_list() == ["a", "a"]
    assert snap["chance_of_playing_next_round"].null_count() == 2
    assert snap["snapshot_ts"].max() < deadline


# --- actuals, predictions --------------------------------------------------------------------


def test_double_gw_rows_are_summed() -> None:
    pg = pl.DataFrame(
        {
            "player_id": [1, 1, 2, 3],
            "gw": [7, 7, 7, 7],
            "fixture_finished": [True, True, True, False],
            "total_points": [2, 9, 1, 15],
            "minutes": [90, 30, 0, 90],
        }
    )
    act = ho.actual_points(pg, 7).sort("player_id")
    assert act.rows() == [(1, 11.0, 120), (2, 1.0, 0)]  # unfinished match excluded
    frame = pl.DataFrame({"player_id": [1, 1, 2], "gw": [7, 7, 8], "xpts": [1.5, 2.0, 9.0]})
    assert ho.predicted_points(frame, 7).rows() == [(1, 3.5)]


# --- variants and the default denominator ---------------------------------------------------


def test_variant_params_in_memory_only(params) -> None:
    before = json.dumps(params, sort_keys=True, default=str)
    v = ho.variant_params(params, "v0")  # the previous champion (params version 0)
    assert v["bonus"]["scale"] == 1.0
    assert v["player_attack"]["share_denominator"] == "player_attack"
    assert json.dumps(params, sort_keys=True, default=str) == before
    assert load_params()["player_attack"]["share_denominator"] == "team_strength"  # T6b
    assert ho.variant_params(params, "champion") == params
    # params v2 (ADR 0002): the champion has full bonus; `v1` is the previous champion, scale 0
    assert ho.variant_params(params, "champion")["bonus"]["scale"] == 1
    v1 = ho.variant_params(params, "v1")
    assert v1["bonus"]["scale"] == 0
    assert v1["player_attack"]["share_denominator"] == "team_strength"


def test_share_denominator_default_and_validation(params) -> None:
    assert at.share_denominator(params) == "team_strength"  # champion since T6b
    missing = copy.deepcopy(params)
    del missing["player_attack"]["share_denominator"]
    assert at.share_denominator(missing) == at.DEFAULT_SHARE_DENOMINATOR == "player_attack"
    bad = ho.variant_params(params, "champion")
    bad["player_attack"]["share_denominator"] = "typo"
    with pytest.raises(ValueError, match="share_denominator"):
        at.share_denominator(bad)


def test_default_option_leaves_projections_unchanged(extract, params, rules) -> None:
    """Without the key, projections are the T2a `player_attack` definition (the code default)."""
    explicit = ho.variant_params(params, "denom_pa")
    base = player_points.projections(extract, 12, 13, 13, params=explicit, rules=rules).frame
    missing = copy.deepcopy(params)
    del missing["player_attack"]["share_denominator"]
    same = player_points.projections(extract, 12, 13, 13, params=missing, rules=rules).frame
    assert same.equals(base)
    ts_frame = player_points.projections(extract, 12, 13, 13, params=params, rules=rules).frame
    assert not ts_frame["exp_goals"].equals(base["exp_goals"])


def test_team_strength_denominator_equals_team_strength_xg(extract, params) -> None:
    p = ho.variant_params(params, "champion")  # share_denominator: team_strength
    club = at.club_attack_rates(extract["team_gw"], 12, p)
    strength = ts.team_strength(extract, 12, p)
    blend = strength.select(
        "club_id", (pl.col("league_avg_goals") * pl.col("attack_index")).alias("ts_xg")
    )
    j = club.join(blend, on="club_id")
    assert j.height == 20
    np.testing.assert_allclose(j["club_xg_per_match"], j["ts_xg"], rtol=1e-12)


# --- end to end on the extract ---------------------------------------------------------------


def test_holdout_on_extract_is_deterministic(silver12, params, rules) -> None:
    kw = dict(params=params, rules=rules, n_boot=200, reference_sims=None, seed=5)
    a = ho.holdout(silver12, [12], **kw)
    b = ho.holdout(silver12, [12], **kw)
    assert a.overall.equals(b.overall) and a.bootstrap.equals(b.bootstrap)
    assert set(a.rows["variant"].unique()) == set(ho.VARIANTS)
    assert a.rows["gw"].unique().to_list() == [12]
    champ = a.overall.filter((pl.col("variant") == "champion") & (pl.col("subset") == "all"))
    assert champ["n"][0] > 0 and champ["mae"][0] > 0
    zero = a.bootstrap.filter(pl.col("variant") == "denom_pa")
    assert zero.height == 9  # 2 subsets x 2 metrics x 2 methods + top-k
    assert a.reference.height == 0


def test_holdout_needs_the_champion(silver12) -> None:
    with pytest.raises(ValueError, match="champion"):
        ho.holdout(silver12, [12], variants=("v1",), reference_sims=None)


def test_cli_prints_and_writes_only_out(silver12, tmp_path, capsys, monkeypatch) -> None:
    monkeypatch.setattr(ho, "load_silver_dir", lambda path: silver12)
    out = tmp_path / "holdout.json"
    rc = ho.main(["--silver", "x", "--from", "12", "--to", "12", "--boot", "50", "--sims", "0"])
    assert rc == 0
    assert "Hold-out GW12-12" in capsys.readouterr().out
    assert list(tmp_path.iterdir()) == []
    ho.main(
        ["--silver", "x", "--from", "12", "--to", "12", "--boot", "50", "--sims", "0"]
        + ["--out", str(out)]
    )
    data = json.loads(out.read_text(encoding="utf-8"))
    assert {"overall", "per_gw", "bootstrap", "reference", "unprojected", "seconds"} <= set(data)


def test_cli_survives_a_cp1252_console(silver12, monkeypatch) -> None:
    """`make holdout` on a cp1252 Windows console: polars' box-drawing table characters are not in
    cp1252 and used to raise UnicodeEncodeError; the CLI switches stdout to UTF-8."""
    monkeypatch.setattr(ho, "load_silver_dir", lambda path: silver12)
    raw = io.BytesIO()
    console = io.TextIOWrapper(raw, encoding="cp1252", errors="strict")
    monkeypatch.setattr(sys, "stdout", console)
    rc = ho.main(["--silver", "x", "--from", "12", "--to", "12", "--boot", "50", "--sims", "0"])
    console.flush()
    assert rc == 0
    assert console.encoding.lower().replace("-", "") == "utf8"
    assert "Hold-out GW12-12" in raw.getvalue().decode("utf-8")
