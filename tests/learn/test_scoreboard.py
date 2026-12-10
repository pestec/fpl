"""RB-004 launch scoreboard (`learn/scoreboard.py`): metric hand cases, the pass/fail logic on
synthetic data, the B3 code path, and an end-to-end deterministic run on the GW12 extract."""

from __future__ import annotations

import json

import numpy as np
import polars as pl
import pytest

from fpl_intel.learn import scoreboard as sb

# --- metric hand cases ---------------------------------------------------------------------------


def test_p60_any_over_a_double_gw() -> None:
    f = pl.DataFrame({"pid": [1, 1, 2], "pa": [0.5, 1.0, 0.9], "p60": [0.8, 0.5, 1.0]})
    out = f.group_by("pid").agg(sb.p60_any(pl.col("pa"), pl.col("p60")).alias("p")).sort("pid")
    assert out["p"].to_list() == pytest.approx([1 - 0.6 * 0.5, 0.9])


def test_error_metrics_squared_error_first() -> None:
    m = sb.error_metrics(np.array([1.0, 2.0, 3.0]), np.array([1.0, 1.0, 1.0]))
    assert tuple(m) == sb.ERROR_COLS
    assert m["mse"] == pytest.approx(5 / 3)
    assert m["mae"] == pytest.approx(1.0)
    assert m["bias"] == pytest.approx(1.0)
    assert sb.error_metrics(np.array([]), np.array([]))["n"] == 0


def test_decile_table_equal_bins_and_tolerance() -> None:
    pred = np.arange(20, dtype=float)
    actual = np.where(pred < 10, pred + 0.25, pred - 1.0)
    t = sb.decile_table(pred[::-1], actual[::-1], n_bins=2, tol=0.5)
    assert [d["n"] for d in t] == [10, 10]
    assert t[0]["mean_pred"] == pytest.approx(4.5)
    assert t[0]["diff"] == pytest.approx(0.25) and t[0]["within"]
    assert t[1]["diff"] == pytest.approx(-1.0) and not t[1]["within"]


def test_brier_hand_case() -> None:
    assert sb.brier(np.array([0.2, 0.9]), np.array([0.0, 1.0])) == pytest.approx(0.025)


def test_top_k_ties_to_lower_id_and_skips_nulls() -> None:
    rows = pl.DataFrame(
        {
            "gw": [1, 1, 1, 1],
            "player_id": [3, 1, 2, 4],
            "x": [5.0, 5.0, 1.0, None],
            "actual": [10.0, 2.0, 7.0, 99.0],
        }
    )
    assert sb.top_k_by_gw(rows, "x", 1)["top_k"].to_list() == [2.0]  # id 1 beats id 3
    assert sb.top_k_by_gw(rows, "x", 3)["top_k"].to_list() == pytest.approx([19 / 3])


def test_captain_xi_only_ties_and_unprojected() -> None:
    picks = pl.DataFrame(
        {
            "group": ["t"] * 4,
            "entry_id": [1] * 4,
            "gw": [5] * 4,
            "slot": [1, 2, 3, 12],
            "player_id": [10, 11, 12, 13],
            "is_captain": [False, False, True, False],
        },
        schema_overrides={"entry_id": pl.Int32, "gw": pl.Int32, "slot": pl.Int32},
    )
    rows = pl.DataFrame(
        {
            "player_id": [11, 10, 13],  # 12 is unprojected (pred 0); 13 is on the bench
            "gw": [5, 5, 5],
            "champion": [4.0, 4.0, 9.0],
            "b1": [1.0, 0.5, 9.0],
        },
        schema_overrides={"player_id": pl.Int32, "gw": pl.Int32},
    )
    actuals = pl.DataFrame(
        {"player_id": [10, 11, 12, 13], "gw": [5] * 4, "actual": [3.0, 8.0, 6.0, 20.0]},
        schema_overrides={"player_id": pl.Int32, "gw": pl.Int32},
    )
    ch = sb.captain_choices(
        picks.with_columns(pl.col("player_id").cast(pl.Int32)), rows, actuals, ("champion", "b1")
    )
    got = dict(zip(ch["arm"], ch["player_id"], strict=True))
    assert got == {"champion": 10, "b1": 11, "manager": 12}  # tie 4.0 -> lower id 10
    assert dict(zip(ch["arm"], ch["actual"], strict=True))["manager"] == 6.0


def test_locked_and_eval_windows() -> None:
    gws = list(range(6, 15))
    assert sb.locked(gws, 4) == [11, 12, 13, 14]
    assert sb.eval_gws(gws, [11, 12, 13, 14], "iterate") == [6, 7, 8, 9, 10]
    assert sb.eval_gws(gws, [11, 12, 13, 14], "locked") == [11, 12, 13, 14]
    assert sb.eval_gws(gws, [], "all") == gws
    with pytest.raises(ValueError):
        sb.eval_gws(gws, [], "test")


def test_champion_params_sets_full_bonus(params) -> None:
    assert sb.champion_params(params)["bonus"]["scale"] == 1.0


# --- score + pass/fail on synthetic data ---------------------------------------------------------


def _synthetic(n_gw: int = 4, n_pl: int = 40, champ=lambda a: a, b3: bool = False, seed=0):
    rng = np.random.default_rng(seed)
    frames = []
    for gw in range(1, n_gw + 1):
        actual = rng.integers(0, 10, n_pl).astype(float)
        starter = np.arange(n_pl) % 2 == 0
        frames.append(
            pl.DataFrame(
                {
                    "player_id": np.arange(n_pl, dtype=np.int32),
                    "gw": np.full(n_pl, gw, dtype=np.int32),
                    "position": np.where(np.arange(n_pl) % 4 == 0, "FWD", "MID"),
                    "champion": champ(actual),
                    "p60": np.where(starter, 1.0, 0.0),
                    "b1": actual + 1.0,
                    "b2": actual + 2.0,
                    "p60_rate": np.full(n_pl, 0.5),
                    "actual": actual,
                    "minutes": np.where(starter, 90, 0),
                    "played60": starter,
                    "b3": (actual + 1.5) if b3 else np.full(n_pl, np.nan),
                }
            ).with_columns(pl.col("b3").fill_nan(None))
        )
    rows = pl.concat(frames)
    clubs = pl.DataFrame(
        {
            "club_id": [1, 2] * n_gw,
            "fixture_id": list(range(2 * n_gw)),
            "gw": [g for g in range(1, n_gw + 1) for _ in (0, 1)],
            "cs_prob": [1.0, 0.0] * n_gw,
            "cs_rate": [0.5, 0.5] * n_gw,
            "cs_actual": [True, False] * n_gw,
        },
        schema_overrides={"gw": pl.Int32},
    )
    picks = pl.DataFrame(
        {
            "group": ["7"] * (11 * n_gw),
            "entry_id": [7] * (11 * n_gw),
            "gw": [g for g in range(1, n_gw + 1) for _ in range(11)],
            "slot": list(range(1, 12)) * n_gw,
            "player_id": list(range(11)) * n_gw,
            "is_captain": ([True] + [False] * 10) * n_gw,
        },
        schema_overrides={
            "entry_id": pl.Int32,
            "gw": pl.Int32,
            "slot": pl.Int32,
            "player_id": pl.Int32,
        },
    )
    actuals = rows.select("player_id", "gw", "actual")
    gws = list(range(1, n_gw + 1))
    b3_gws = gws if b3 else []
    return rows, clubs, picks, actuals, gws, b3_gws


def _result(bar: pl.DataFrame, check: str, subset: str) -> str:
    r = bar.filter(pl.col("check").str.starts_with(check) & (pl.col("set") == subset))
    assert r.height == 1, (check, subset)
    return r["result"][0]


def test_perfect_champion_passes_every_measured_part() -> None:
    rows, clubs, picks, actuals, gws, b3_gws = _synthetic()
    s = sb.score(rows, clubs, picks, actuals, gws, gws[-2:], b3_gws, seed=1, n_boot=200)
    for subset in sb.SETS:
        for check in ("sq err < B1", "sq err < B2", "|bias|", "calibration slope", "deciles"):
            assert _result(s.bar, check, subset) == "PASS", (check, subset)
        assert _result(s.bar, "sq err < B3", subset) == "n/a"  # no B3 GWs
        assert _result(s.bar, "Brier p60", subset) == "PASS"
    assert _result(s.bar, "Brier clean_sheet", "clubs") == "PASS"
    assert _result(s.bar, "top-20 actual >= B1", "all") == "PASS"
    assert _result(s.bar, "captain actual >= B1", "7") == "PASS"
    assert _result(s.bar, "transfers", "-") == "n/a"
    assert s.per_gw.filter(pl.col("locked"))["gw"].unique().sort().to_list() == gws[-2:]
    boot = s.bootstrap.filter(
        (pl.col("comparison") == "champion-b1") & (pl.col("metric") == "sq_err")
    )
    assert boot["mean"].to_list() == pytest.approx([-1.0] * 4)  # 0 - 1 on every row
    assert set(s.errors["position"]) == {"all", "FWD", "MID"}


def test_biased_flat_champion_fails_calibration() -> None:
    rows, clubs, picks, actuals, gws, b3_gws = _synthetic(champ=lambda a: 0.5 * a + 1.0)
    s = sb.score(rows, clubs, picks, actuals, gws, [], b3_gws, seed=1, n_boot=100)
    assert _result(s.bar, "calibration slope", "all") == "FAIL"  # slope 2
    err = s.errors.filter((pl.col("arm") == "champion") & (pl.col("position") == "all"))
    assert err["cal_slope"].to_list() == pytest.approx([2.0, 2.0])


def test_b3_graded_only_with_enough_gws() -> None:
    for n_gw, expected in ((4, "PASS"), (2, "n/a")):
        rows, clubs, picks, actuals, gws, b3_gws = _synthetic(n_gw=n_gw, b3=True)
        s = sb.score(rows, clubs, picks, actuals, gws, [], b3_gws, seed=1, n_boot=100)
        assert _result(s.bar, "sq err < B3", "all") == expected
        assert s.errors.filter(pl.col("arm") == "b3")["n"].max() == 40 * n_gw


def test_score_is_deterministic_for_a_seed() -> None:
    data = _synthetic(champ=lambda a: 0.8 * a + 0.3)
    a = sb.score(*data[:4], data[4], [], data[5], seed=3, n_boot=150)
    b = sb.score(*data[:4], data[4], [], data[5], seed=3, n_boot=150)
    for k in ("errors", "deciles", "brier", "top_k", "captain", "bootstrap", "bar"):
        assert getattr(a, k).equals(getattr(b, k)), k


# --- end to end on the extract -------------------------------------------------------------------


def test_cli_same_numbers_twice_and_read_only(silver12, tmp_path, capsys, monkeypatch) -> None:
    monkeypatch.setattr(sb, "load_silver_dir", lambda path: silver12)
    silver_dir = tmp_path / "silver"
    silver_dir.mkdir()
    argv = ["--silver", str(silver_dir), "--from", "12", "--to", "12", "--boot", "50"]
    outs = []
    for name in ("a.json", "b.json"):
        assert sb.main([*argv, "--out", str(tmp_path / name)]) == 0
        outs.append((tmp_path / name).read_bytes())
    printed = capsys.readouterr().out
    assert outs[0] == outs[1]
    assert "Pass/fail vs ADR 0005" in printed and "run_id: rb004-1-" in printed
    assert sorted(p.name for p in tmp_path.iterdir()) == ["a.json", "b.json", "silver"]
    doc = json.loads(outs[0])
    assert doc["gws"] == [12] and doc["b3_gws"] == []
    assert {r["arm"] for r in doc["errors"]} == {"champion", "b1", "b2"}
    champ_all = [
        r
        for r in doc["errors"]
        if r["arm"] == "champion" and r["set"] == "all" and r["position"] == "all"
    ]
    assert champ_all[0]["n"] > 0
    with pytest.raises(SystemExit):
        sb.main([*argv[:2], "--from", "1", "--to", "1"])
