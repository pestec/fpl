"""Silver core tables: contract shape, validation failures, prices_daily selection. Offline."""

from __future__ import annotations

import json
import logging
from datetime import date

import duckdb
import polars as pl
import pytest

from fpl_intel.paths import duckdb_path, silver_dir
from fpl_intel.transform.build import SILVER_TABLES, build_silver
from fpl_intel.transform.schemas import SilverValidationError

from .conftest import load_bootstrap, load_fixtures, write_run

CORE = ["teams", "gameweeks", "players", "fixtures", "prices_daily"]


def read(name: str) -> pl.DataFrame:
    return pl.read_parquet(silver_dir() / f"{name}.parquet")


def test_registry_order_and_stub_skipping(bronze) -> None:
    assert list(SILVER_TABLES) == CORE + [
        "player_gw",
        "team_gw",
        "my_entry_gw",
        "my_squad",
        "top100_picks",
    ]
    prints = build_silver()
    assert list(prints) == CORE  # unimplemented stubs skipped, not failed


def test_row_counts_and_dtypes(bronze) -> None:
    prints = build_silver()
    assert {k: v.rows for k, v in prints.items()} == {
        "teams": 20,
        "gameweeks": 38,
        "players": 50,
        "fixtures": 380,
        "prices_daily": 50,
    }
    teams = read("teams")
    assert teams.columns == [
        "team_id",
        "code",
        "name",
        "short_name",
        "strength",
        "strength_attack_home",
        "strength_attack_away",
        "strength_defence_home",
        "strength_defence_away",
        "strength_overall_home",
        "strength_overall_away",
        "bronze_run_ts",
    ]
    assert teams.schema["team_id"] == pl.Int32 and teams.schema["name"] == pl.Utf8
    assert teams["team_id"].to_list() == sorted(teams["team_id"].to_list())

    gws = read("gameweeks")
    assert gws.schema["deadline_time"] == pl.Datetime("us", "UTC")
    assert gws.schema["is_current"] == pl.Boolean
    assert gws.filter(pl.col("is_current"))["gw"].to_list() == [13]
    assert gws["n_fixtures"].to_list() == [10] * 38

    players = read("players")
    assert players.schema["now_cost"] == pl.Int32
    assert players.schema["expected_goals"] == pl.Float64
    assert players.schema["selected_by_percent"] == pl.Float64
    assert players.schema["news_added"] == pl.Datetime("us", "UTC")
    assert set(players["position"]) <= {"GKP", "DEF", "MID", "FWD"}
    assert players.filter(pl.col("player_id") == 1)["now_cost"].item() == 62
    assert players.filter(pl.col("player_id") == 1)["position"].item() == "GKP"
    assert players["bronze_run_ts"].unique().to_list() == ["20261202T070000Z"]

    fixtures = read("fixtures")
    assert fixtures.schema["gw"] == pl.Int32
    assert fixtures.schema["kickoff_time"] == pl.Datetime("us", "UTC")
    assert fixtures["fixture_id"].to_list() == list(range(1, 381))

    prices = read("prices_daily")
    assert prices.columns[:4] == ["snapshot_date", "snapshot_ts", "player_id", "team_id"]
    assert prices.schema["snapshot_date"] == pl.Date


def test_duckdb_and_manifest(bronze) -> None:
    prints = build_silver()
    con = duckdb.connect(str(duckdb_path()), read_only=True)
    try:
        assert con.execute("select count(*) from silver.fixtures").fetchone()[0] == 380
        assert con.execute("select count(*) from silver.teams").fetchone()[0] == 20
        names = {
            r[0]
            for r in con.execute(
                "select table_name from information_schema.tables where table_schema='silver'"
            ).fetchall()
        }
    finally:
        con.close()
    assert names == set(CORE)
    manifest = json.loads((silver_dir() / "_manifest.json").read_text(encoding="utf-8"))
    assert set(manifest["tables"]) == set(CORE)
    assert manifest["tables"]["teams"]["rows"] == 20
    assert manifest["tables"]["teams"]["sha256"] == prints["teams"].sha256
    assert "built_at" in manifest


# --- validation failures ----------------------------------------------------
def fails(match: str, **kwargs) -> None:
    write_run(**kwargs)
    with pytest.raises(SilverValidationError, match=match):
        build_silver()


def test_19_teams(data_dir) -> None:
    boot = load_bootstrap()
    boot["teams"] = boot["teams"][:19]
    fails("exactly 20 teams", bootstrap=boot)


def test_duplicate_player_id(data_dir) -> None:
    boot = load_bootstrap()
    boot["elements"][1]["id"] = boot["elements"][0]["id"]
    fails("not unique", bootstrap=boot)


def test_null_player_id(data_dir) -> None:
    boot = load_bootstrap()
    boot["elements"][0]["id"] = None
    fails(r"silver\.players: schema - player_id: not_nullable", bootstrap=boot)


def test_unknown_team_and_bad_position_and_cost(data_dir) -> None:
    boot = load_bootstrap()
    boot["elements"][0]["team"] = 99
    fails("team_id must be in teams", bootstrap=boot)


def test_unknown_element_type(data_dir) -> None:
    boot = load_bootstrap()
    boot["elements"][0]["element_type"] = 9
    fails("players", bootstrap=boot)


def test_nonpositive_cost(data_dir) -> None:
    boot = load_bootstrap()
    boot["elements"][0]["now_cost"] = 0
    fails("players", bootstrap=boot)


def test_missing_required_api_field(data_dir) -> None:
    boot = load_bootstrap()
    del boot["elements"][3]["now_cost"]
    fails("missing required API field.*now_cost", bootstrap=boot)


def test_missing_required_fixture_field(data_dir) -> None:
    fx = load_fixtures()
    del fx[5]["team_h_difficulty"]
    fails("missing required API field.*team_h_difficulty", fixtures=fx)


def test_extra_api_fields_ignored(bronze) -> None:
    boot = load_bootstrap()
    boot["elements"][0]["brand_new_field"] = 1
    boot["teams"][0]["another"] = "x"
    write_run("20261203T070000Z", bootstrap=boot)
    assert build_silver()["players"].rows == 50


def test_gw_with_11_fixtures_where_a_team_plays_three_times(data_dir) -> None:
    fx = load_fixtures()
    # Pull one team's GW2 and GW3 fixtures into GW1 so that team plays 3 times there.
    team = next(f for f in fx if f["event"] == 2)["team_h"]
    for gw in (2, 3):
        next(f for f in fx if f["event"] == gw and team in (f["team_h"], f["team_a"]))["event"] = 1
    next(f for f in fx if f["event"] == 1 and team not in (f["team_h"], f["team_a"]))["event"] = 4
    gw1 = [f for f in fx if f["event"] == 1]
    assert len(gw1) == 11
    fails("no team may play more than twice", fixtures=fx)


def test_double_gw_with_11_fixtures_passes(data_dir, caplog) -> None:
    fx = load_fixtures()
    next(f for f in fx if f["event"] == 2)["event"] = 1  # two teams double in GW1, none thrice
    write_run(fixtures=fx)
    with caplog.at_level(logging.WARNING, logger="fpl_intel.silver"):
        build_silver()
    assert any("GW1 has 11" in r.message and "BLANK/DOUBLE" in r.message for r in caplog.records)


def test_blank_gw_passes_and_is_logged(data_dir, caplog) -> None:
    fx = load_fixtures()
    next(f for f in fx if f["event"] == 1)["event"] = None  # GW1 left with 9 fixtures
    write_run(fixtures=fx)
    with caplog.at_level(logging.WARNING, logger="fpl_intel.silver"):
        prints = build_silver()
    assert prints["fixtures"].rows == 380
    assert any("GW1" in r.message and "BLANK/DOUBLE" in r.message for r in caplog.records)
    assert read("gameweeks").filter(pl.col("gw") == 1)["n_fixtures"].item() == 9
    assert read("fixtures")["gw"].null_count() == 1


def test_duplicate_fixture_pair(data_dir) -> None:
    fx = load_fixtures()
    fx[1]["team_h"], fx[1]["team_a"] = fx[0]["team_h"], fx[0]["team_a"]
    fails("fixtures", fixtures=fx)


def test_finished_fixture_needs_scores(data_dir) -> None:
    fx = load_fixtures()
    done = next(f for f in fx if f["finished"])
    done["team_h_score"] = None
    fails("finished fixtures must have both scores", fixtures=fx)


def test_wrong_gameweek_count(data_dir) -> None:
    boot = load_bootstrap()
    boot["events"] = boot["events"][:37]
    fails("exactly 38 gameweeks", bootstrap=boot)


def test_two_current_gameweeks(data_dir) -> None:
    boot = load_bootstrap()
    boot["events"][0]["is_current"] = True
    fails("at most one is_current", bootstrap=boot)


def test_failed_validation_writes_nothing(data_dir) -> None:
    boot = load_bootstrap()
    boot["teams"] = boot["teams"][:19]
    write_run(bootstrap=boot)
    with pytest.raises(SilverValidationError):
        build_silver()
    assert not silver_dir().exists()


def test_missing_bronze(data_dir) -> None:
    with pytest.raises(SilverValidationError, match="bronze input missing"):
        build_silver()


# --- prices_daily -----------------------------------------------------------
def test_prices_two_dates_two_rows_per_player(two_price_snapshots) -> None:
    two_price_snapshots("20261201T013500Z", "20261202T013500Z")
    prices = build_silver() and read("prices_daily")
    assert prices.height == 100
    assert prices.group_by("player_id").len()["len"].unique().to_list() == [2]
    p1 = prices.filter(pl.col("player_id") == 1).sort("snapshot_date")
    assert p1["snapshot_date"].to_list() == [date(2026, 12, 1), date(2026, 12, 2)]
    assert p1["now_cost"].to_list() == [62, 63]
    assert p1["bronze_run_ts"].to_list() == ["20261201T013500Z", "20261202T013500Z"]
    assert prices.sort(["snapshot_date", "player_id"]).equals(prices)


def test_prices_same_date_latest_wins(two_price_snapshots) -> None:
    two_price_snapshots("20261202T013500Z", "20261202T180000Z")
    build_silver()
    prices = read("prices_daily")
    assert prices.height == 50
    assert prices["bronze_run_ts"].unique().to_list() == ["20261202T180000Z"]
    assert prices.filter(pl.col("player_id") == 1)["now_cost"].item() == 63
    # state tables use the latest bronze copy too
    assert read("players").filter(pl.col("player_id") == 1)["now_cost"].item() == 63
