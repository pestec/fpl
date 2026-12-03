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
    "sim_squad": ("run_id", "team_id", "plan_id", "gw_from", "gw_to"),
}


def full(table: str, df: pl.DataFrame) -> pl.DataFrame:
    return df.with_columns(run_id=pl.lit("r"), inputs_hash=pl.lit("h"), model_version=pl.lit("v"))


def good_team_strength() -> pl.DataFrame:
    return full("team_strength", team_strength_frame())


def test_specs_match_contract_keys() -> None:
    assert {n: s.pk for n, s in ALL_TABLES.items()} == CONTRACT_PK
    assert set(GOLD_TABLES) == set(CONTRACT_PK) - {"runs"}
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
        "plan_id": "hold",
        "gw_from": 13,
        "gw_to": 18,
        "xi_mean": 50.0,
        "p10": 40.0,
        "p50": 50.0,
        "p90": 60.0,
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
