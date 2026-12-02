"""silver.player_gw: contract shape, derived team_id, validation failures, doubles. Offline."""

from __future__ import annotations

import json
from pathlib import Path

import polars as pl
import pytest

from fpl_intel.ingest.bronze import BronzeRun
from fpl_intel.paths import silver_dir
from fpl_intel.transform.build import build_silver
from fpl_intel.transform.schemas import SilverValidationError

from .conftest import _resp, load_bootstrap, load_fixtures, write_run

CORE = ["teams", "gameweeks", "players", "fixtures", "prices_daily"]
EL_DIR = Path(__file__).resolve().parents[1] / "fixtures" / "fpl" / "api" / "element-summary"
BASE = "https://fantasy.premierleague.com/api"


def read(name: str) -> pl.DataFrame:
    return pl.read_parquet(silver_dir() / f"{name}.parquet")


def _summary(pid: int) -> dict:
    return json.loads((EL_DIR / f"{pid}.json").read_text(encoding="utf-8"))


def _write_with(summaries: dict[int, dict], ts: str = "20261202T080000Z", gw: int = 13) -> None:
    """A later run carrying replacement element-summary files (newest copy wins)."""
    with BronzeRun("fpl", gw, ts, "full", 312597) as run:
        for pid, body in summaries.items():
            run.write(f"element-summary/{pid}.json", _resp(f"{BASE}/element-summary/{pid}/", body))


def test_shape_and_row_counts(bronze) -> None:
    prints = build_silver()
    expected = sum(len(_summary(int(p.stem))["history"]) for p in EL_DIR.glob("*.json"))
    assert prints["player_gw"].rows == expected > 0
    df = read("player_gw")
    assert df.columns[:8] == [
        "player_id",
        "fixture_id",
        "gw",
        "kickoff_time",
        "team_id",
        "opponent_team_id",
        "was_home",
        "fixture_finished",
    ]
    assert df.columns[-1] == "bronze_run_ts"
    assert df.schema["player_id"] == pl.Int32
    assert df.schema["kickoff_time"] == pl.Datetime("us", "UTC")
    assert df.schema["expected_goals"] == pl.Float64
    assert df.schema["influence"] == pl.Float64
    assert df.schema["was_home"] == pl.Boolean
    assert df["player_id"].n_unique() == 50
    keys = df.select("player_id", "fixture_id")
    assert keys.equals(keys.sort("player_id", "fixture_id"))
    assert df["fixture_finished"].sum() < df.height  # history includes the in-progress GW13 match


def test_team_id_matches_fixture_and_players(bronze) -> None:
    build_silver()
    df = read("player_gw")
    fx = read("fixtures").select("fixture_id", "team_h", "team_a")
    j = df.join(fx, on="fixture_id")
    own = pl.when(pl.col("was_home")).then(pl.col("team_h")).otherwise(pl.col("team_a"))
    assert j.filter(pl.col("team_id") != own).height == 0
    # the recorded data has real club movers (e.g. players 155, 240, 501 in GW1-2): their early
    # rows carry the old club, later rows the current one; deriving from the fixture gets both
    players = read("players").select("player_id", pl.col("team_id").alias("club"))
    moved = df.join(players, on="player_id").filter(pl.col("team_id") != pl.col("club"))
    assert moved.height == 11
    assert moved["gw"].max() <= 2


def test_player_who_changed_club_gets_club_from_fixture(data_dir) -> None:
    write_run()
    fx = {f["id"]: f for f in load_fixtures()}
    pid = 1
    hist = _summary(pid)["history"]
    club_now = load_bootstrap()["elements"][0]["team"]
    # pick two history rows, move the first to a different club by pointing it at another fixture
    first = hist[0]
    other_fixture = next(
        f
        for f in fx.values()
        if f["finished"] and club_now not in (f["team_h"], f["team_a"]) and f["event"] == 2
    )
    first["fixture"] = other_fixture["id"]
    first["was_home"] = True
    first["opponent_team"] = other_fixture["team_a"]
    _write_with({pid: {**_summary(pid), "history": hist}})
    build_silver()
    row = read("player_gw").filter(
        (pl.col("player_id") == pid) & (pl.col("fixture_id") == first["fixture"])
    )
    assert row["team_id"].item() == other_fixture["team_h"] != club_now


def test_latest_file_per_player_wins(bronze) -> None:
    body = _summary(1)
    body["history"] = body["history"][:1]
    _write_with({1: body})
    build_silver()
    df = read("player_gw").filter(pl.col("player_id") == 1)
    assert df.height == 1
    assert df["bronze_run_ts"].item() == "20261202T080000Z"
    # other players still come from the first run
    other = read("player_gw").filter(pl.col("player_id") != 1)
    assert other["bronze_run_ts"].unique().to_list() == ["20261202T070000Z"]


def test_double_gameweek_gives_two_rows_same_gw(data_dir) -> None:
    write_run()
    body = _summary(1)
    hist = body["history"]
    extra = dict(hist[0])
    fx = load_fixtures()
    gw_fixtures = [f for f in fx if f["event"] == extra["round"] and f["finished"]]
    # a second match in the same gw for the same player: another fixture of that gw, mapped to
    # his club by making it his (synthetic) fixture
    spare = next(f for f in fx if f["id"] not in {h["fixture"] for h in hist} and f["finished"])
    extra.update(fixture=spare["id"], was_home=True, opponent_team=spare["team_a"])
    extra["round"] = hist[0]["round"]
    assert gw_fixtures
    body["history"] = [*hist, extra]
    _write_with({1: body})
    build_silver()
    rows = read("player_gw").filter((pl.col("player_id") == 1) & (pl.col("gw") == hist[0]["round"]))
    assert rows.height == 2
    assert rows["fixture_id"].n_unique() == 2


def test_duplicate_player_fixture_fails(bronze) -> None:
    body = _summary(1)
    body["history"] = [*body["history"], body["history"][0]]
    _write_with({1: body})
    with pytest.raises(SilverValidationError, match="not unique"):
        build_silver()


def test_unknown_fixture_fails(bronze) -> None:
    body = _summary(1)
    body["history"][0]["fixture"] = 99999
    _write_with({1: body})
    with pytest.raises(SilverValidationError, match="fixture_id must be in fixtures"):
        build_silver()


def test_wrong_opponent_fails(bronze) -> None:
    body = _summary(1)
    rec = body["history"][0]
    rec["opponent_team"] = 20 if rec["opponent_team"] != 20 else 19
    _write_with({1: body})
    with pytest.raises(SilverValidationError, match="two sides of the fixture"):
        build_silver()


@pytest.mark.parametrize("minutes", [-1, 131])
def test_minutes_out_of_range_fails(bronze, minutes: int) -> None:
    body = _summary(1)
    body["history"][0]["minutes"] = minutes
    _write_with({1: body})
    with pytest.raises(SilverValidationError, match="minutes"):
        build_silver()


def test_negative_xg_fails(bronze) -> None:
    body = _summary(1)
    body["history"][0]["expected_goals"] = "-0.10"
    _write_with({1: body})
    with pytest.raises(SilverValidationError, match="expected_goals"):
        build_silver()


def test_missing_api_field_fails_even_for_nullable_column(bronze) -> None:
    body = _summary(1)
    del body["history"][0]["tackles"]
    _write_with({1: body})
    with pytest.raises(SilverValidationError, match="missing required API field"):
        build_silver()


def test_no_element_summary_fails_loudly(data_dir, monkeypatch) -> None:
    from tests.transform import conftest

    monkeypatch.setattr(conftest, "_bronze_helpers", lambda: [])
    write_run()
    with pytest.raises(SilverValidationError, match="bronze input missing"):
        build_silver()


def test_full_build_keeps_core_fingerprints_and_is_deterministic(bronze) -> None:
    first = build_silver()
    assert {"player_gw", "team_gw"} <= set(first)
    core = {k: first[k] for k in CORE}
    second = build_silver()
    assert second == first
    assert {k: second[k] for k in CORE} == core
