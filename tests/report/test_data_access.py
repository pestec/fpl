"""data_access: contract shapes from recorded fixtures, source switching, null columns."""

from __future__ import annotations

import polars as pl
import pytest

from fpl_intel.report import data_access as da

FUNCS = {
    "teams": da.teams,
    "gameweeks": da.gameweeks,
    "players": da.players,
    "fixtures": da.fixtures,
    "player_gw": da.player_gw,
    "entry_squad": da.entry_squad,
}


@pytest.fixture(autouse=True)
def _isolated(tmp_path, monkeypatch):
    monkeypatch.setenv("FPL_DATA_DIR", str(tmp_path))
    monkeypatch.delenv("FPL_APP_SOURCE", raising=False)


@pytest.mark.parametrize("table", list(FUNCS))
def test_contract_columns_and_dtypes(table):
    df = FUNCS[table]()
    assert df.columns == list(da.SCHEMAS[table])
    assert dict(df.schema) == da.SCHEMAS[table]
    assert df.height > 0


def test_table_sizes_and_ids():
    assert da.teams().height == 20
    assert da.gameweeks().height == 38
    assert da.fixtures().height == 380
    assert da.entry_squad().height == 15
    assert da.players()["player_id"].is_unique().all()
    assert set(da.players()["position"].unique()) <= {"GKP", "DEF", "MID", "FWD"}


def test_entry_squad_unfillable_columns_are_null():
    sq = da.entry_squad()
    for col in ("purchase_price", "sell_price", "purchase_gw", "purchase_source", "bronze_run_ts"):
        assert sq[col].null_count() == sq.height, col
    assert sq["is_captain"].sum() == 1
    assert sq["is_vice_captain"].sum() == 1
    assert sorted(sq["slot"].to_list()) == list(range(1, 16))
    assert sq["now_cost"].null_count() == 0


def test_entry_squad_default_and_explicit_team(monkeypatch):
    monkeypatch.delenv("FPL_TEAM_ID", raising=False)
    default = da.entry_squad()
    assert set(default["team_id"]) == {312597}
    other = da.entry_squad(team_id=99000001)
    assert other.height == 15 and set(other["team_id"]) == {99000001}
    assert da.entry_squad(team_id=312597).equals(default)


def test_unknown_team_is_a_clear_error():
    with pytest.raises(da.UnknownTeamError, match="99000002"):
        da.entry_squad(team_id=99000002)
    with pytest.raises(da.UnknownTeamError, match="99000002"):
        da.entry_gw(team_id=99000002)


def test_silver_filters_by_team(tmp_path):
    (tmp_path / "silver").mkdir()
    schema = {"team_id": pl.Int32, "gw": pl.Int32}
    frame = pl.DataFrame({"team_id": [1, 1, 2], "gw": [1, 2, 1]}, schema=schema)
    frame.write_parquet(tmp_path / "silver" / "entry_gw.parquet")
    assert da.entry_gw(team_id=1)["gw"].to_list() == [1, 2]
    with pytest.raises(da.UnknownTeamError, match="3"):
        da.entry_gw(team_id=3)


def test_player_gw_team_id_derived_and_filter():
    df = da.player_gw()
    assert df["team_id"].null_count() == 0
    pid = df["player_id"][0]
    one = da.player_gw(pid)
    assert one.height > 0
    assert set(one["player_id"]) == {pid}
    assert one.height < df.height
    assert (df["team_id"] != df["opponent_team_id"]).all()


def test_sources_default_to_fixtures_when_no_silver():
    for t in da.TABLES:
        assert da.source(t) == "recorded fixtures (GW13)"


def test_auto_prefers_silver_per_table(tmp_path):
    silver = tmp_path / "silver"
    silver.mkdir()
    marker = da.teams().head(3)
    marker.write_parquet(silver / "teams.parquet")
    assert da.source("teams") == "silver"
    assert da.teams().height == 3
    # other tables have no file yet, so they still come from fixtures
    assert da.source("players") == "recorded fixtures (GW13)"
    assert da.players().height == 50


def test_forced_fixtures_ignores_silver(tmp_path, monkeypatch):
    (tmp_path / "silver").mkdir()
    da.teams().head(3).write_parquet(tmp_path / "silver" / "teams.parquet")
    monkeypatch.setenv("FPL_APP_SOURCE", "fixtures")
    assert da.teams().height == 20
    assert da.source("teams") == "recorded fixtures (GW13)"


def test_forced_silver_missing_file_raises(monkeypatch):
    monkeypatch.setenv("FPL_APP_SOURCE", "silver")
    with pytest.raises(FileNotFoundError):
        da.teams()


def test_bad_mode_rejected(monkeypatch):
    monkeypatch.setenv("FPL_APP_SOURCE", "bogus")
    with pytest.raises(ValueError):
        da.teams()


def test_unknown_table_source():
    with pytest.raises(KeyError):
        da.source("nope")


def test_finished_fixtures_have_scores():
    fx = da.fixtures()
    finished = fx.filter(pl.col("finished"))
    assert finished.height == 120
    assert finished["team_h_score"].null_count() == 0
    assert finished["team_a_score"].null_count() == 0
    assert (
        fx.filter(pl.col("gw") >= 14)["team_h_score"].null_count()
        == fx.filter(pl.col("gw") >= 14).height
    )


@pytest.mark.parametrize("table", list(da.SCHEMAS))
def test_schema_matches_silver_module_cols(table):
    """Drift guard: data_access.SCHEMAS must equal the silver module's COLS (test side only)."""
    import importlib

    mod = importlib.import_module(f"fpl_intel.transform.silver.{table}")
    cols = getattr(mod, "COLS", None)
    if not cols:
        pytest.skip(f"silver.{table} COLS is empty; this becomes strict once T4/T5 merge")
    got = {name: getattr(spec, "dtype", spec) for name, spec in cols.items()}
    assert list(got) == list(da.SCHEMAS[table])
    assert got == da.SCHEMAS[table]
