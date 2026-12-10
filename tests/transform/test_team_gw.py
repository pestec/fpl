"""silver.team_gw: 2 rows per finished fixture, xgc = opponent xg, goals from fixtures. Offline."""

from __future__ import annotations

import polars as pl
import pytest

from fpl_intel.paths import silver_dir
from fpl_intel.transform.build import SILVER_TABLES, build_silver
from fpl_intel.transform.context import BuildContext
from fpl_intel.transform.schemas import SilverValidationError, table_spec, validate
from fpl_intel.transform.silver import team_gw


def read(name: str) -> pl.DataFrame:
    return pl.read_parquet(silver_dir() / f"{name}.parquet")


def test_two_rows_per_finished_fixture_and_contract_columns(bronze) -> None:
    build_silver()
    tg, fx = read("team_gw"), read("fixtures")
    finished = fx.filter(pl.col("finished"))
    assert finished.height > 0
    assert tg.height == 2 * finished.height
    assert tg.group_by("fixture_id").len()["len"].unique().to_list() == [2]
    assert set(tg["fixture_id"]) == set(finished["fixture_id"])
    assert tg.columns == [
        "team_id",
        "fixture_id",
        "gw",
        "kickoff_time",
        "opponent_team_id",
        "was_home",
        "goals_for",
        "goals_against",
        "xg",
        "xgc",
        "xa",
        "n_players",
    ]
    assert tg.schema["xg"] == pl.Float64 and tg.schema["n_players"] == pl.Int32
    assert tg.schema["kickoff_time"] == pl.Datetime("us", "UTC")


def test_xgc_is_opponent_xg_and_goals_match_fixtures(bronze) -> None:
    build_silver()
    tg, fx = read("team_gw"), read("fixtures")
    opp = tg.select("fixture_id", pl.col("team_id").alias("opponent_team_id"), "xg")
    j = tg.join(opp, on=["fixture_id", "opponent_team_id"], suffix="_opp")
    assert j.height == tg.height
    assert (j["xgc"] == j["xg_opp"]).all()
    j = tg.join(fx, on="fixture_id")
    home = j.filter(pl.col("was_home"))
    away = j.filter(~pl.col("was_home"))
    assert (home["team_id"] == home["team_h"]).all()
    assert (home["goals_for"] == home["team_h_score"]).all()
    assert (home["goals_against"] == home["team_a_score"]).all()
    assert (away["team_id"] == away["team_a"]).all()
    assert (away["goals_for"] == away["team_a_score"]).all()


def test_sums_match_player_gw_and_missing_players_give_zero(bronze) -> None:
    """The recorded bootstrap keeps 50 players, so most sums are partial; teams without any kept
    player rows still get their two rows with 0.0."""
    build_silver()
    tg, pg = read("team_gw"), read("player_gw")
    sums = pg.group_by("team_id", "fixture_id").agg(
        pl.col("expected_goals").sum().alias("s"), (pl.col("minutes") > 0).sum().alias("n")
    )
    j = tg.join(sums, on=["team_id", "fixture_id"], how="left")
    covered = j.filter(pl.col("s").is_not_null())
    assert covered.height > 0
    assert (covered["xg"] == covered["s"]).all()
    assert (covered["n_players"] == covered["n"]).all()
    empty = j.filter(pl.col("s").is_null())
    assert empty.height > 0
    assert (empty["xg"] == 0.0).all() and (empty["n_players"] == 0).all()


def _tables(xg_home: float = 1.0, xg_away: float = 2.0) -> dict[str, pl.DataFrame]:
    """Synthetic: one finished fixture 1 (team 1 home 3-0 team 2) and one unfinished fixture 2."""
    ts = pl.lit(None, dtype=pl.Datetime("us", "UTC"))
    fixtures = pl.DataFrame(
        {
            "fixture_id": [1, 2],
            "gw": [1, 2],
            "team_h": [1, 2],
            "team_a": [2, 1],
            "team_h_score": [3, None],
            "team_a_score": [0, None],
            "finished": [True, False],
        },
        schema_overrides={
            "fixture_id": pl.Int32,
            "gw": pl.Int32,
            "team_h": pl.Int32,
            "team_a": pl.Int32,
            "team_h_score": pl.Int32,
            "team_a_score": pl.Int32,
        },
    ).with_columns(kickoff_time=ts)
    player_gw = pl.DataFrame(
        {
            "team_id": [1, 1, 2],
            "fixture_id": [1, 1, 1],
            "expected_goals": [xg_home / 2, xg_home / 2, xg_away],
            "expected_assists": [0.1, 0.1, 0.3],
            "minutes": [90, 0, 90],
        },
        schema_overrides={"team_id": pl.Int32, "fixture_id": pl.Int32, "minutes": pl.Int32},
    )
    return {"fixtures": fixtures, "player_gw": player_gw}


def test_synthetic_build_validates_and_sums() -> None:
    tables = _tables()
    df = team_gw.build(BuildContext(tables=tables)).sort(team_gw.PK)
    validate(table_spec("team_gw", team_gw), df, tables)
    assert df["fixture_id"].to_list() == [1, 1]  # unfinished fixture 2 excluded
    home, away = df.row(0, named=True), df.row(1, named=True)
    assert (home["xg"], home["xgc"], home["xa"], home["n_players"]) == (1.0, 2.0, 0.2, 1)
    assert (away["xg"], away["xgc"]) == (2.0, 1.0)
    assert (home["goals_for"], home["goals_against"]) == (3, 0)


def test_team_without_player_rows_still_gets_row() -> None:
    tables = _tables()
    tables["player_gw"] = tables["player_gw"].filter(pl.col("team_id") == 1)
    df = team_gw.build(BuildContext(tables=tables))
    assert df.height == 2
    away = df.filter(pl.col("team_id") == 2).row(0, named=True)
    assert (away["xg"], away["xa"], away["n_players"]) == (0.0, 0.0, 0)
    assert df.filter(pl.col("team_id") == 1)["xgc"].item() == 0.0


def test_check_catches_xgc_mismatch_and_wrong_goals() -> None:
    tables = _tables()
    spec = table_spec("team_gw", team_gw)
    good = team_gw.build(BuildContext(tables=tables)).sort(team_gw.PK)
    bad_xgc = good.with_columns(xgc=pl.col("xgc") + 1.0)
    with pytest.raises(SilverValidationError, match="xgc"):
        validate(spec, bad_xgc, tables)
    bad_goals = good.with_columns(goals_for=pl.col("goals_for") + 1)
    with pytest.raises(SilverValidationError, match="goals"):
        validate(spec, bad_goals, tables)
    with pytest.raises(SilverValidationError, match="exactly 2 rows"):
        validate(spec, good.head(1), tables)


def test_skipped_while_dependencies_missing() -> None:
    with pytest.raises(NotImplementedError, match="player_gw"):
        team_gw.build(BuildContext(tables={"fixtures": _tables()["fixtures"]}))
    with pytest.raises(NotImplementedError, match="fixtures"):
        team_gw.build(BuildContext(tables={"player_gw": _tables()["player_gw"]}))
    assert list(SILVER_TABLES).index("team_gw") > list(SILVER_TABLES).index("player_gw")


def test_warns_about_team_matches_built_from_fewer_than_11_players(bronze, caplog) -> None:
    import logging

    with caplog.at_level(logging.WARNING, logger="fpl_intel.silver"):
        build_silver()
    recs = [r for r in caplog.records if "team_gw" in r.getMessage()]
    tg = read("team_gw")
    short = tg.filter(pl.col("n_players") < 11)
    assert short.height > 0  # recorded fixtures hold only a few players per match
    assert len(recs) == 1
    msg = recs[0].getMessage()
    assert f"{short.height} of {tg.height}" in msg
    assert "fewer than 11 players" in msg
    assert recs[0].name == "fpl_intel.silver" and recs[0].levelno == logging.WARNING
    assert tg.height > 0  # a warning, not a failure: the table was built


def test_warn_incomplete_lists_only_short_team_matches(caplog) -> None:
    import logging

    from fpl_intel.transform.silver.team_gw import warn_incomplete

    tg = pl.DataFrame(
        {"team_id": [1, 2], "fixture_id": [5, 5], "gw": [1, 1], "n_players": [11, 14]}
    )
    with caplog.at_level(logging.WARNING, logger="fpl_intel.silver"):
        assert warn_incomplete(tg) == 0
        assert caplog.records == []
        assert warn_incomplete(tg.with_columns(n_players=pl.Series([10, 14], dtype=pl.Int32))) == 1
    assert len(caplog.records) == 1
    assert "team 1 fixture 5 (GW1, 10 players)" in caplog.records[0].getMessage()
    assert "team 2" not in caplog.records[0].getMessage()
