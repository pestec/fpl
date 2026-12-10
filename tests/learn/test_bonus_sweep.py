"""RB-002 step 1 sweep (`learn/bonus_sweep.py`): weighted statistics, bootstrap weights, bonus
deciles, the optimal-scale diagnostic, determinism and the CLI. Offline: hand-checkable synthetic
frames plus the GW13 extract (`silver12` in `conftest.py`)."""

from __future__ import annotations

import json

import numpy as np
import polars as pl
import pytest

from fpl_intel.learn import bonus_sweep as bs
from fpl_intel.learn import holdout as ho


def _rows(n_players: int = 40, gws=(6, 7, 8), seed: int = 0) -> pl.DataFrame:
    """Synthetic `holdout` rows for the three arms: xpts = x0 + scale * b."""
    rng = np.random.default_rng(seed)
    out = []
    for gw in gws:
        b = rng.uniform(0, 1, n_players)
        x0 = rng.uniform(0, 6, n_players)
        actual = np.round(x0 + 0.5 * b + rng.normal(0, 1, n_players))
        minutes = rng.choice([0, 30, 90], n_players)
        actual_bonus = rng.choice([0.0, 1.0, 2.0, 3.0], n_players)
        for arm, scale in (("bonus1", 1.0), ("bonus05", 0.5), ("bonus0", 0.0)):
            out.append(
                pl.DataFrame(
                    {
                        "variant": arm,
                        "player_id": np.arange(n_players, dtype=np.int32),
                        "gw": np.full(n_players, gw, dtype=np.int32),
                        "pred": x0 + scale * b,
                        "actual": actual,
                        "minutes": minutes.astype(np.int32),
                        "pred_bonus": scale * b,
                        "actual_bonus": actual_bonus,
                        "pred_attack": np.zeros(n_players),
                        "actual_attack": np.zeros(n_players),
                        "selected": np.zeros(n_players),
                    }
                )
            )
    return pl.concat(out).select(ho.ROW_COLS)


# --- weighted statistics -----------------------------------------------------------------------


def test_unit_weights_match_holdout_metrics() -> None:
    pred = np.array([1.0, 2.0, 3.0, 0.5])
    actual = np.array([2.0, 2.0, 5.0, 0.0])
    m = ho.metrics(pred, actual)
    w = np.ones((1, 4))
    assert bs.w_bias(w, pred, actual)[0] == pytest.approx(m["bias"])
    assert bs.w_slope(w, pred, actual)[0] == pytest.approx(m["cal_slope"])


def test_weights_act_as_repeated_rows() -> None:
    pred, actual = np.array([1.0, 2.0, 4.0]), np.array([0.0, 3.0, 4.0])
    w = np.array([[2.0, 0.0, 1.0]])
    rep_p, rep_a = np.array([1.0, 1.0, 4.0]), np.array([0.0, 0.0, 4.0])
    assert bs.w_bias(w, pred, actual)[0] == pytest.approx(np.mean(rep_p - rep_a))
    assert bs.w_slope(w, pred, actual)[0] == pytest.approx(ho.metrics(rep_p, rep_a)["cal_slope"])
    assert np.isnan(bs.w_slope(np.array([[1.0, 0.0, 0.0]]), pred, actual)[0])  # no variance


def test_optimal_scale_recovers_the_scale() -> None:
    b = np.array([0.2, 0.9, 0.0, 0.5])
    x0 = np.array([3.0, 1.0, 2.0, 6.0])
    w = np.ones((1, 4))
    for s in (0.0, 0.5, 1.0):
        assert bs.w_optimal_scale(w, b, x0 + b, x0 + s * b)[0] == pytest.approx(s)


def test_boot_weights_player_and_block() -> None:
    w = bs.boot_weights(5, seed=3, n_boot=50)
    assert w.shape == (50, 5) and np.all(w.sum(axis=1) == 5)
    blocks = np.array([6, 6, 7, 8, 8])
    wb = bs.boot_weights(5, seed=3, n_boot=50, blocks=blocks)
    assert np.all(wb[:, 0] == wb[:, 1]) and np.all(wb[:, 3] == wb[:, 4])
    assert np.all(wb[:, [0, 2, 3]].sum(axis=1) == 3)  # 3 blocks drawn per resample
    np.testing.assert_array_equal(wb, bs.boot_weights(5, seed=3, n_boot=50, blocks=blocks))
    assert not np.array_equal(w, bs.boot_weights(5, seed=4, n_boot=50))


def test_bootstrap_stat_point_and_ci() -> None:
    x = np.arange(10, dtype=float)
    ci = bs.bootstrap_stat(lambda w: bs._wmean(w, x), 10, seed=1, n_boot=500)
    assert ci["mean"] == pytest.approx(4.5)
    assert ci["lo"] < 4.5 < ci["hi"]
    const = bs.bootstrap_stat(lambda w: bs._wmean(w, np.ones(10)), 10, seed=1, n_boot=100)
    assert const == {"mean": 1.0, "lo": 1.0, "hi": 1.0}


# --- tables on synthetic rows ------------------------------------------------------------------


def test_identical_arm_gives_zero_differences() -> None:
    rows = _rows()
    same = rows.filter(pl.col("variant") == "bonus1").with_columns(pl.lit("twin").alias("variant"))
    t = bs.bias_slope_bootstrap(pl.concat([rows, same]), 60, seed=1, n_boot=100)
    twin = t.filter(pl.col("variant") == "twin")
    assert twin.height == 3 * 2 * 2 + 2 * 2  # sets x {abs_bias, cal_slope} x methods + errs
    for c in ("mean", "lo", "hi"):
        assert twin[c].abs().max() == pytest.approx(0.0, abs=1e-12)
    assert set(t["subset"]) == {"projected", "all", "60+"}


def test_bias_slope_bootstrap_signs() -> None:
    rows = _rows(n_players=400)  # truth = x0 + 0.5 b
    t = bs.bias_slope_bootstrap(rows, 60, seed=1, n_boot=200)
    proj = t.filter((pl.col("subset") == "projected") & (pl.col("method") == "player_gw"))
    sq = proj.filter(pl.col("metric") == "sq_err").sort("variant")["mean"].to_list()
    assert sq[1] < 0  # bonus05 (the true scale) beats bonus1 on squared error
    assert t.equals(bs.bias_slope_bootstrap(rows, 60, seed=1, n_boot=200))  # deterministic


def test_optimal_scale_table_near_truth() -> None:
    t = bs.optimal_scale(_rows(n_players=400), 60, seed=1, n_boot=200)
    proj = t.filter(pl.col("subset") == "projected")
    assert proj.height == 2
    assert proj["mean"][0] == pytest.approx(0.5, abs=0.2)
    assert (proj["lo"] < proj["mean"]).all() and (proj["mean"] < proj["hi"]).all()


def test_bonus_deciles_hand_case() -> None:
    rows = pl.DataFrame(
        {
            "variant": ["bonus1"] * 4 + ["bonus0"] * 4,
            "player_id": [1, 2, 3, 4] * 2,
            "gw": [6] * 8,
            "pred_bonus": [0.8, 0.0, 0.4, 0.2, 0.0, 0.0, 0.0, 0.0],
            "actual_bonus": [3.0, 0.0, 1.0, 0.0] * 2,
        }
    )
    d = bs.bonus_deciles(rows, n_bins=2)
    assert d["decile"].to_list() == [1, 2]
    assert d["n"].to_list() == [2, 2]
    assert d["pred_bonus1"].to_list() == pytest.approx([0.1, 0.6])
    assert d["pred_bonus0"].to_list() == [0.0, 0.0]
    assert d["actual"].to_list() == pytest.approx([0.0, 2.0])
    assert d["lo"].to_list() == pytest.approx([0.0, 0.4])


def test_bonus_totals() -> None:
    t = bs.bonus_totals(_rows(), 60)
    one = t.filter((pl.col("variant") == "bonus05") & (pl.col("subset") == "projected"))
    full = t.filter((pl.col("variant") == "bonus1") & (pl.col("subset") == "projected"))
    assert one["pred_bonus"][0] == pytest.approx(0.5 * full["pred_bonus"][0])
    assert one["n"][0] == 120


# --- end to end on the extract -----------------------------------------------------------------


def test_sweep_window_on_extract_is_deterministic(silver12, params, rules) -> None:
    a = bs.sweep_window(silver12, [12], params, rules, seed=5, n_boot=100)
    b = bs.sweep_window(silver12, [12], params, rules, seed=5, n_boot=100)
    for k in ("overall", "top_k", "bias_slope", "optimal_scale", "bonus_deciles"):
        assert a[k].equals(b[k]), k
    assert set(a["overall"]["subset"]) == {"projected", "all", "60+"}
    assert a["overall"]["variant"].unique().sort().to_list() == sorted(bs.ARMS)
    assert (
        a["bonus_deciles"]["n"].sum()
        == a["holdout"]
        .rows.filter((pl.col("variant") == "bonus1") & (pl.col("minutes") > 0))
        .height
    )
    json.dumps(bs.to_json(a), default=str)


def test_manifest_built_at(tmp_path) -> None:
    assert bs.manifest_built_at(tmp_path) is None
    (tmp_path / "_manifest.json").write_text('{"built_at": "2026-12-10T16:05:25Z"}')
    assert bs.manifest_built_at(tmp_path) == "2026-12-10T16:05:25Z"


def test_cli_prints_and_writes_only_out(silver12, tmp_path, capsys, monkeypatch) -> None:
    monkeypatch.setattr(bs, "load_silver_dir", lambda path: silver12)
    silver_dir = tmp_path / "silver"
    silver_dir.mkdir()
    argv = ["--silver", str(silver_dir), "--from", "12", "--to", "12", "--boot", "50"]
    assert bs.main(argv) == 0
    assert "RB-002 step 1, target GW12-12" in capsys.readouterr().out
    assert sorted(p.name for p in tmp_path.iterdir()) == ["silver"]
    out = tmp_path / "rb002.json"
    assert bs.main(argv + ["--window", "12-12", "--out", str(out)]) == 0
    doc = json.loads(out.read_text(encoding="utf-8"))
    assert len(doc["windows"]) == 2 and doc["seed"] == ho.DEFAULT_SEED
    with pytest.raises(SystemExit):
        bs.main(argv + ["--window", "9-7"])
