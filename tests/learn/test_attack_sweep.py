"""RB-001 part 1 (`learn/attack_sweep.py`) and its holdout hooks: the window arms, attack points,
ownership as of k-1, the captain metric, paired bootstraps, determinism and the CLI. Offline:
hand-checkable synthetic frames plus the GW13 extract (`silver12` in `conftest.py`)."""

from __future__ import annotations

import copy
import json

import numpy as np
import polars as pl
import pytest

from fpl_intel.learn import attack_sweep as asw
from fpl_intel.learn import holdout as ho
from fpl_intel.models.scoring import load_scoring

# --- variants --------------------------------------------------------------------------------


def test_window_arms_set_window_and_bonus_one_whatever_the_params(params) -> None:
    want = {
        "base": ("blend", None),
        "C1_season": ("season", None),
        "C2_recent": ("recent", None),
        "C3_decay4": ("decay", 4),
        "C3_decay8": ("decay", 8),
    }
    for name, (window, half_life) in want.items():
        for scale in (0, 1):
            p = copy.deepcopy(params)
            p["bonus"]["scale"] = scale
            vp = ho.variant_params(p, name)
            assert vp["bonus"]["scale"] == 1.0
            assert vp["player_attack"]["window"] == window
            assert vp["player_attack"].get("half_life_gws") == half_life
            assert (
                vp["player_attack"]["share_denominator"]
                == params["player_attack"]["share_denominator"]
            )
            assert "window" not in p["player_attack"]  # never written back


def test_existing_variants_unchanged(params) -> None:
    for name in ("champion", "v0", "v1", "bonus1", "bonus05", "bonus025", "bonus0", "denom_pa"):
        assert "window" not in ho.variant_params(params, name)["player_attack"]


def test_variant_keys_need_an_existing_section(params, monkeypatch) -> None:
    monkeypatch.setitem(ho.VARIANT_KEYS, "base", {"no_such_section": {"x": 1}})
    with pytest.raises(KeyError, match="no_such_section"):
        ho.variant_params(params, "base")


# --- attack points and ownership --------------------------------------------------------------


def test_attack_points_hand_values(rules, params) -> None:
    s = load_scoring(rules, params)
    frame = pl.DataFrame(
        {
            "player_id": [1, 2, 2, 3],
            "gw": [7, 7, 7, 7],
            "pts_goals": [1.0, 0.5, 0.25, 0.0],
            "pts_assists": [0.5, 0.0, 0.25, 0.0],
        }
    )
    pgw = pl.DataFrame(
        {
            "player_id": [1, 2, 2, 1],
            "gw": [7, 7, 7, 6],
            "fixture_finished": [True, True, True, True],
            "goals_scored": [1, 1, 0, 3],
            "assists": [1, 0, 2, 3],
        }
    )
    players = pl.DataFrame({"player_id": [1, 2, 3], "position": ["MID", "FWD", "DEF"]})
    out = {r[0]: r[1:] for r in ho.attack_points(frame, pgw, players, rules, params, 7).rows()}
    assert out[1] == (pytest.approx(1.5), s.goals_scored["MID"] + s.assists)
    assert out[2] == (pytest.approx(1.0), s.goals_scored["FWD"] + 2 * s.assists)  # double summed
    assert out[3] == (0.0, None)  # no match in GW7


def test_selected_as_of_takes_the_last_row() -> None:
    pgw = pl.DataFrame(
        {
            "player_id": [1, 1, 2],
            "gw": [5, 6, 5],
            "fixture_id": [50, 60, 51],
            "selected": [100, 250, 7],
        }
    )
    out = dict(ho.selected_as_of(pgw).rows())
    assert out == {1: 250.0, 2: 7.0}
    assert ho.selected_as_of(pgw.drop("selected"))["selected"].null_count() == 2


# --- decision metrics -------------------------------------------------------------------------


def _rows(variant: str, gw: int, pred, actual, selected) -> pl.DataFrame:
    n = len(pred)
    return pl.DataFrame(
        {
            "variant": variant,
            "player_id": np.arange(1, n + 1, dtype=np.int32),
            "gw": np.full(n, gw, dtype=np.int32),
            "pred": np.asarray(pred, float),
            "actual": np.asarray(actual, float),
            "selected": np.asarray(selected, float),
        }
    )


def test_captain_is_the_top_xpts_player_of_the_owned_pool() -> None:
    # player 1 has the highest xpts but is outside the 2 most-owned (players 2 and 3)
    r = _rows("base", 6, [9.0, 5.0, 6.0, 1.0], [0.0, 10.0, 3.0, 20.0], [1, 50, 40, 30])
    cap = asw.captain_by_gw(r, pool=2)
    assert cap.rows() == [(6, 3, 3.0)]
    assert asw.captain_by_gw(r, pool=4).rows() == [(6, 1, 0.0)]
    # ties in xpts go to the lower player_id
    tie = _rows("base", 6, [5.0, 5.0], [1.0, 2.0], [10, 20])
    assert asw.captain_by_gw(tie, pool=2).rows() == [(6, 1, 1.0)]


def test_decision_levels_and_paired_difference() -> None:
    sel = [50, 40, 30, 1]
    act = [2.0, 8.0, 4.0, 0.0]
    rows = pl.concat(
        [
            _rows("base", 6, [3.0, 2.0, 1.0, 0.0], act, sel),  # picks player 1 (2 pts)
            _rows("C1", 6, [1.0, 3.0, 2.0, 0.0], act, sel),  # picks player 2 (8 pts)
            _rows("base", 7, [3.0, 2.0, 1.0, 0.0], act, sel),
            _rows("C1", 7, [3.0, 2.0, 1.0, 0.0], act, sel),
        ]
    )
    levels, boot = asw.decision(rows, top_k=2, seed=1, n_boot=100, pool=3)
    lv = {r["variant"]: r for r in levels.to_dicts()}
    assert lv["base"]["captain"] == pytest.approx(2.0)
    assert lv["C1"]["captain"] == pytest.approx(5.0)
    assert lv["base"]["top2"] == pytest.approx(5.0)  # (2 + 8) / 2 both GWs
    assert lv["C1"]["top2"] == pytest.approx((6.0 + 5.0) / 2)
    cap = boot.filter(pl.col("metric") == "captain").to_dicts()[0]
    assert cap["mean"] == pytest.approx(3.0) and cap["lo"] <= 3.0 <= cap["hi"]


# --- bootstraps -------------------------------------------------------------------------------


def _paired_rows(seed: int = 0) -> pl.DataFrame:
    rng = np.random.default_rng(seed)
    out = []
    for gw in (6, 7, 8):
        n = 30
        pa = rng.uniform(0, 2, n)
        base = rng.uniform(0, 6, n)
        actual_attack = rng.poisson(pa).astype(float)
        actual = np.round(base + actual_attack + rng.normal(0, 1, n))
        minutes = rng.choice([0, 30, 90], n).astype(np.int32)
        for arm, shift in (("base", 0.0), ("same", 0.0), ("worse", 0.5)):
            out.append(
                pl.DataFrame(
                    {
                        "variant": arm,
                        "player_id": np.arange(n, dtype=np.int32),
                        "gw": np.full(n, gw, dtype=np.int32),
                        "pred": base + pa + shift,
                        "actual": actual,
                        "minutes": minutes,
                        "pred_attack": pa + shift,
                        "actual_attack": actual_attack,
                    }
                )
            )
    return pl.concat(out)


def test_error_bootstrap_identical_arm_is_zero_and_shift_is_detected() -> None:
    boot = asw.error_bootstrap(_paired_rows(), 60, seed=3, n_boot=200)
    same = boot.filter(pl.col("variant") == "same")
    assert same.height == 2 * 2 * 4 * 2  # targets x sets x stats x methods
    assert np.allclose(same.select("mean", "lo", "hi").to_numpy(), 0.0, equal_nan=True)
    worse = boot.filter(
        (pl.col("variant") == "worse") & (pl.col("metric") == "abs_bias")
    ).to_dicts()
    # adding +0.5 to every prediction moves the bias by 0.5: |bias| grows unless it was < -0.25
    assert all(r["mean"] != 0 for r in worse)


def test_error_bootstrap_point_matches_holdout_metrics() -> None:
    rows = _paired_rows()
    boot = asw.error_bootstrap(rows, 60, seed=3, n_boot=50)
    ov = asw.overall(rows, 60)

    def get(v, t, s, col):
        return ov.filter(
            (pl.col("variant") == v) & (pl.col("target") == t) & (pl.col("subset") == s)
        )[col][0]

    for target in ("attack", "total"):
        for subset in ("all", "60+"):
            d = boot.filter(
                (pl.col("variant") == "worse")
                & (pl.col("target") == target)
                & (pl.col("subset") == subset)
                & (pl.col("method") == "gw_block")
            )
            sq = d.filter(pl.col("metric") == "sq_err")["mean"][0]
            assert sq == pytest.approx(
                get("worse", target, subset, "mse") - get("base", target, subset, "mse")
            )
            slope = d.filter(pl.col("metric") == "cal_slope")["mean"][0]
            assert slope == pytest.approx(
                get("worse", target, subset, "cal_slope") - get("base", target, subset, "cal_slope")
            )


# --- end to end on the extract ----------------------------------------------------------------


def test_sweep_on_extract_is_deterministic(silver12, params, rules) -> None:
    kw = dict(seed=5, n_boot=100)
    a = asw.sweep(silver12, [12], params, rules, **kw)
    b = asw.sweep(silver12, [12], params, rules, **kw)
    for k in ("overall", "errors", "decision", "decision_boot"):
        assert a[k].equals(b[k]), k
    rows = a["holdout"].rows
    assert tuple(rows.columns) == ho.ROW_COLS
    assert set(rows["variant"].unique()) == set(asw.ARMS)
    base = rows.filter(pl.col("variant") == "base").sort("player_id")
    assert base["pred_attack"].sum() > 0 and base["actual_attack"].sum() > 0
    # the extract's player_gw has no `selected` column (live silver does): ownership is null
    assert "selected" not in silver12["player_gw"].columns
    assert base["selected"].null_count() == base.height
    # the arms differ in the attack term only: pred - pred_attack is the same for every arm
    for arm in asw.ARMS[1:]:
        v = rows.filter(pl.col("variant") == arm).sort("player_id")
        np.testing.assert_allclose(
            v["pred"] - v["pred_attack"], base["pred"] - base["pred_attack"], atol=1e-9
        )
        assert not np.allclose(v["pred_attack"], base["pred_attack"])
    # base (blend, bonus 1) equals the existing bonus1 arm, and the champion under params v2
    assert params["version"] == 2 and params["bonus"]["scale"] == 1
    ref = ho.holdout(
        silver12,
        [12],
        params=params,
        rules=rules,
        variants=("base", "bonus1", "champion"),
        baseline="base",
        n_boot=10,
        reference_sims=None,
    ).rows
    base_pred = ref.filter(pl.col("variant") == "base").sort("player_id")["pred"].to_numpy()
    for other in ("bonus1", "champion"):
        np.testing.assert_array_equal(
            base_pred,
            ref.filter(pl.col("variant") == other).sort("player_id")["pred"].to_numpy(),
        )


def test_cli_prints_and_writes_only_out(silver12, tmp_path, capsys, monkeypatch) -> None:
    monkeypatch.setattr(asw, "load_silver_dir", lambda path: silver12)
    out = tmp_path / "rb001.json"
    rc = asw.main(
        ["--silver", str(tmp_path), "--from", "12", "--to", "12", "--boot", "20", "--sims", "0"]
        + ["--out", str(out)]
    )
    assert rc == 0
    text = capsys.readouterr().out
    assert "RB-001 part 1" in text and "captain" in text
    doc = json.loads(out.read_text(encoding="utf-8"))
    assert doc["gws"] == [12] and doc["boot"] == 20 and "reference" not in doc
    assert sorted(p.name for p in tmp_path.iterdir()) == ["rb001.json"]
