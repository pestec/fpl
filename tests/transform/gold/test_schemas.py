"""Gold table specs and the validator."""

from __future__ import annotations

import polars as pl
import pytest

from fpl_intel.transform.gold.schemas import (
    ALL_TABLES,
    GOLD_TABLES,
    GoldValidationError,
    table_spec,
    validate,
)
from tests.transform.gold.conftest import fixture_rates_frame, team_strength_frame

CONTRACT_PK = {
    "runs": ("run_id",),
    "team_strength": ("run_id", "club_id"),
    "fixture_rates": ("run_id", "fixture_id", "club_id"),
    "projections": ("run_id", "player_id", "fixture_id"),
    "sim_player": ("run_id", "player_id", "gw_from", "gw_to"),
    "sim_hist": ("run_id", "subject_type", "subject_id", "basis", "gw_from", "gw_to", "bin"),
    "sim_squad": ("run_id", "team_id", "horizon", "plan_id", "gw_from", "gw_to"),
    # phase 3 (contract gold-phase3 s2-s7)
    "entry_state": ("run_id", "team_id"),
    "plans": ("run_id", "team_id", "plan_id", "gw"),
    "plan_moves": ("run_id", "team_id", "plan_id", "gw", "direction", "player_id"),
    "lineup": ("run_id", "team_id", "plan_id", "gw", "player_id"),
    "captain": ("run_id", "team_id", "plan_id", "player_id"),
    "chip_values": ("run_id", "team_id", "chip", "gw"),
    "template": ("run_id", "player_id"),
    "card_risk": ("run_id", "player_id"),
    "price_watch": ("run_id", "player_id"),
    # phase 4 (contract predictions s2): derived from a complete run, not written by a run
    "predictions": ("run_id", "player_id", "gw"),
}


def full(table: str, df: pl.DataFrame) -> pl.DataFrame:
    return df.with_columns(run_id=pl.lit("r"), inputs_hash=pl.lit("h"), model_version=pl.lit("v"))


def good_team_strength() -> pl.DataFrame:
    return full("team_strength", team_strength_frame())


def test_specs_match_contract_keys() -> None:
    assert {n: s.pk for n, s in ALL_TABLES.items()} == CONTRACT_PK
    assert set(GOLD_TABLES) == set(CONTRACT_PK) - {"runs", "predictions"}
    with pytest.raises(GoldValidationError):
        table_spec("nope")


def test_every_player_level_table_has_no_team_id() -> None:
    for name in ("team_strength", "fixture_rates", "projections", "sim_player", "sim_hist"):
        assert "team_id" not in ALL_TABLES[name].names
    assert "team_id" in ALL_TABLES["sim_squad"].names


def test_projections_has_every_component_column() -> None:
    names = ALL_TABLES["projections"].names
    comps = [n for n in names if n.startswith("pts_")]
    assert len(comps) == 9 and "xpts" in names


def test_valid_frames_pass_and_get_spec_column_order() -> None:
    out = validate(
        ALL_TABLES["team_strength"],
        good_team_strength().select(sorted(good_team_strength().columns)),
    )
    assert out.columns == ALL_TABLES["team_strength"].names
    validate(ALL_TABLES["fixture_rates"], full("fixture_rates", fixture_rates_frame()))


def test_missing_column() -> None:
    with pytest.raises(GoldValidationError, match="missing columns"):
        validate(ALL_TABLES["team_strength"], good_team_strength().drop("attack_index"))


def test_extra_column() -> None:
    with pytest.raises(GoldValidationError, match="unexpected columns"):
        validate(ALL_TABLES["team_strength"], good_team_strength().with_columns(extra=pl.lit(1)))


def test_wrong_dtype() -> None:
    bad = good_team_strength().with_columns(club_id=pl.col("club_id").cast(pl.Int64))
    with pytest.raises(GoldValidationError, match="wrong dtype"):
        validate(ALL_TABLES["team_strength"], bad)


def test_null_in_non_nullable() -> None:
    bad = good_team_strength().with_columns(
        attack_index=pl.Series([1.0, None, 1.2], dtype=pl.Float64)
    )
    with pytest.raises(GoldValidationError, match="null in non-nullable"):
        validate(ALL_TABLES["team_strength"], bad)


def test_null_pk() -> None:
    bad = good_team_strength().with_columns(club_id=pl.Series([1, None, 3], dtype=pl.Int32))
    with pytest.raises(GoldValidationError, match="null"):
        validate(ALL_TABLES["team_strength"], bad)


def test_duplicate_pk() -> None:
    bad = pl.concat([good_team_strength(), good_team_strength().head(1)])
    with pytest.raises(GoldValidationError, match="duplicate primary key"):
        validate(ALL_TABLES["team_strength"], bad)


@pytest.mark.parametrize("value", [1.01, -0.01])
def test_probability_outside_unit_interval(value) -> None:
    bad = full("fixture_rates", fixture_rates_frame()).with_columns(
        cs_prob=pl.Series([0.2, value], dtype=pl.Float64)
    )
    with pytest.raises(GoldValidationError, match=r"probability outside \[0, 1\]"):
        validate(ALL_TABLES["fixture_rates"], bad)


def test_nan_rejected() -> None:
    bad = good_team_strength().with_columns(
        attack_index=pl.Series([1.0, float("nan"), 1.2], dtype=pl.Float64)
    )
    with pytest.raises(GoldValidationError, match="NaN"):
        validate(ALL_TABLES["team_strength"], bad)


def test_nullable_prob_columns_allow_null_and_check_range() -> None:
    spec = ALL_TABLES["sim_squad"]
    row = {
        "run_id": "r",
        "team_id": 1,
        "horizon": 6,
        "plan_id": "hold",
        "gw_from": 13,
        "gw_to": 18,
        "xi_mean": 50.0,
        "xi_p10": 40.0,
        "xi_p50": 50.0,
        "xi_p90": 60.0,
        "delta_vs_hold_mean": None,
        "beats_hold_pct": None,
        "worse_than_hold_pct": None,
        "hit_cost": 0,
        "net_after_hits_mean": 50.0,
        "model_version": "v",
        "inputs_hash": "h",
    }
    df = pl.DataFrame([row], schema=spec.schema)
    validate(spec, df)
    with pytest.raises(GoldValidationError, match="probability"):
        validate(spec, df.with_columns(beats_hold_pct=pl.lit(1.5)))


def test_position_choices() -> None:
    spec = ALL_TABLES["projections"]
    assert spec.by_name["position"].choices == ("GKP", "DEF", "MID", "FWD")


# --- v0.2 columns and sanity checks ---------------------------------------------------------


def runs_row(**override) -> pl.DataFrame:
    from datetime import UTC, date, datetime

    spec = ALL_TABLES["runs"]
    now = datetime(2026, 12, 3, tzinfo=UTC)
    row = {
        "run_id": "r",
        "run_kind": "projection",
        "team_id": None,
        "projection_run_id": None,
        "as_of_gw": 12,
        "target_gw": 13,
        "gw_from": 13,
        "gw_to": 18,
        "status": "complete",
        "created_at": now,
        "model_versions": "{}",
        "model_role": "champion",
        "params_version": "0",
        "rules_season": "2026-27",
        "inputs_hash": "h",
        "silver_built_at": now,
        "silver_bootstrap_run_ts": "t",
        "availability_snapshot": date(2026, 12, 3),
        "availability_note": None,
        "n_sims": 0,
        "seed": 13,
        "haul_min_pts": 10,
        "blank_max_pts": 2,
        "captain_threshold_basis": "player",
        "git_commit": None,
        "logged_at": None,
    }
    row.update(override)
    return pl.DataFrame([row], schema=spec.schema)


def test_runs_accepts_availability_columns_and_rejects_bad_note() -> None:
    spec = ALL_TABLES["runs"]
    assert spec.by_name["availability_snapshot"].dtype == pl.Date
    assert spec.by_name["availability_snapshot"].nullable
    assert spec.by_name["availability_note"].nullable
    validate(spec, runs_row())
    validate(spec, runs_row(availability_snapshot=None, availability_note="after_deadline"))
    with pytest.raises(GoldValidationError, match="value not allowed"):
        validate(spec, runs_row(availability_note="late"))
    with pytest.raises(GoldValidationError, match="missing columns"):
        validate(spec, runs_row().drop("availability_note"))


def test_runs_gw_from_must_not_exceed_gw_to() -> None:
    spec = ALL_TABLES["runs"]
    validate(spec, runs_row(gw_from=38, gw_to=38))
    with pytest.raises(GoldValidationError, match="gw_from <= gw_to"):
        validate(spec, runs_row(gw_from=19, gw_to=18))


def test_team_strength_has_league_avg_goals() -> None:
    spec = ALL_TABLES["team_strength"]
    assert spec.by_name["league_avg_goals"].dtype == pl.Float64
    with pytest.raises(GoldValidationError, match="missing columns"):
        validate(spec, good_team_strength().drop("league_avg_goals"))
    with pytest.raises(GoldValidationError, match="NaN"):
        validate(
            spec,
            good_team_strength().with_columns(league_avg_goals=pl.lit(float("nan"))),
        )


def test_projections_has_v02_rate_columns() -> None:
    from tests.transform.gold.conftest import projections_frame

    spec = ALL_TABLES["projections"]
    for name in ("saves_per90", "bonus_per90", "dc_prob", "yellow_prob", "red_prob"):
        assert spec.by_name[name].dtype == pl.Float64, name
    assert spec.by_name["yellow_cards_season"].dtype == pl.Int32
    good = full("projections", projections_frame())
    validate(spec, good)
    with pytest.raises(GoldValidationError, match="missing columns"):
        validate(spec, good.drop("yellow_cards_season"))
    with pytest.raises(GoldValidationError, match="wrong dtype"):
        validate(spec, good.with_columns(yellow_cards_season=pl.lit(0.0)))


def _sim_squad_frame(**override) -> pl.DataFrame:
    spec = ALL_TABLES["sim_squad"]
    row = {
        "run_id": "r",
        "team_id": 1,
        "horizon": 6,
        "plan_id": "hold",
        "gw_from": 13,
        "gw_to": 18,
        "xi_mean": 50.0,
        "xi_p10": 40.0,
        "xi_p50": 50.0,
        "xi_p90": 60.0,
        "delta_vs_hold_mean": None,
        "beats_hold_pct": None,
        "worse_than_hold_pct": None,
        "hit_cost": 0,
        "net_after_hits_mean": 50.0,
        "model_version": "v",
        "inputs_hash": "h",
    }
    row.update(override)
    return pl.DataFrame([row], schema=spec.schema)


def test_sim_squad_columns_renamed_to_xi_percentiles() -> None:
    spec = ALL_TABLES["sim_squad"]
    assert {"xi_p10", "xi_p50", "xi_p90"} <= set(spec.names)
    assert not {"p10", "p50", "p90"} & set(spec.names)
    validate(spec, _sim_squad_frame())
    old = _sim_squad_frame().rename({"xi_p10": "p10", "xi_p50": "p50", "xi_p90": "p90"})
    with pytest.raises(GoldValidationError, match="unexpected columns"):
        validate(spec, old)


def test_percentiles_must_be_ordered() -> None:
    spec = ALL_TABLES["sim_squad"]
    validate(spec, _sim_squad_frame(xi_p10=50.0, xi_p50=50.0, xi_p90=50.0))  # ties are fine
    with pytest.raises(GoldValidationError, match=r"p10 <= .*p50 <= .*p90"):
        validate(spec, _sim_squad_frame(xi_p10=55.0))
    with pytest.raises(GoldValidationError, match=r"p10 <= .*p50 <= .*p90"):
        validate(spec, _sim_squad_frame(xi_p90=45.0))
    sp = ALL_TABLES["sim_player"]
    row = {c.name: 0.5 for c in sp.cols if c.dtype == pl.Float64}
    row.update(
        run_id="r",
        player_id=1,
        gw_from=13,
        gw_to=13,
        n_sims=5000,
        model_version="v",
        inputs_hash="h",
        p10=2.0,
        p50=3.0,
        p90=9.0,
    )
    df = pl.DataFrame([row], schema=sp.schema)
    validate(sp, df)
    with pytest.raises(GoldValidationError, match=r"p10 <= .*p50 <= .*p90"):
        validate(sp, df.with_columns(p10=pl.lit(4.0)))


def _hist(**override) -> pl.DataFrame:
    spec = ALL_TABLES["sim_hist"]
    row = {
        "run_id": "r",
        "subject_type": "player",
        "subject_id": "1",
        "basis": "player",
        "gw_from": 13,
        "gw_to": 13,
        "bin": 2,
        "lo": 2.0,
        "hi": 3.0,
        "count": 10,
        "model_version": "v",
        "inputs_hash": "h",
    }
    row.update(override)
    return pl.DataFrame([row], schema=spec.schema)


def test_sim_hist_hi_above_lo_and_counts_non_negative() -> None:
    spec = ALL_TABLES["sim_hist"]
    validate(spec, _hist())
    validate(spec, _hist(bin=-2, lo=-2.0, hi=-1.0, count=0))
    with pytest.raises(GoldValidationError, match="hi > lo"):
        validate(spec, _hist(hi=2.0))
    with pytest.raises(GoldValidationError, match="hi > lo"):
        validate(spec, _hist(hi=1.0))
    with pytest.raises(GoldValidationError, match="below 0"):
        validate(spec, _hist(count=-1))


def test_sim_hist_bins_are_unit_half_open_intervals() -> None:
    spec = ALL_TABLES["sim_hist"]
    validate(spec, _hist(bin=-3, lo=-3.0, hi=-2.0))
    with pytest.raises(GoldValidationError, match="lo == bin"):
        validate(spec, _hist(bin=2, lo=1.0, hi=3.0))
    with pytest.raises(GoldValidationError, match=r"hi == bin \+ 1"):
        validate(spec, _hist(bin=2, lo=2.0, hi=4.0))


def test_sim_hist_counts_sum_to_the_same_total_per_histogram() -> None:
    spec = ALL_TABLES["sim_hist"]
    ok = pl.concat(
        [
            _hist(bin=0, lo=0.0, hi=1.0, count=4),
            _hist(bin=1, lo=1.0, hi=2.0, count=6),
            _hist(subject_id="2", count=10),
            _hist(basis="captain", count=10),
        ]
    )
    validate(spec, ok)
    bad = pl.concat([ok, _hist(subject_id="3", count=9)])
    with pytest.raises(GoldValidationError, match="count sums equal"):
        validate(spec, bad)
