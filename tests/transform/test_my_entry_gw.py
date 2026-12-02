"""silver.my_entry_gw from the recorded entry history. Offline."""

from __future__ import annotations

import copy

import polars as pl
import pytest

from fpl_intel.paths import silver_dir
from fpl_intel.transform.build import SILVER_TABLES, build_silver
from fpl_intel.transform.context import BuildContext
from fpl_intel.transform.schemas import SilverValidationError, table_spec, validate
from fpl_intel.transform.silver import my_entry_gw

from .bronze_entry import load, write_extra_run

HIST = "entry/312597/history.json"
ENTRY = "entry/312597/entry.json"


def built() -> pl.DataFrame:
    return my_entry_gw.build(BuildContext())


def test_columns_dtypes_and_rows(bronze) -> None:
    df = built()
    assert df.columns == list(my_entry_gw.COLS)
    assert df.height == 13 and df["gw"].to_list() == list(range(1, 14))
    assert df.schema["team_id"] == pl.Int32 and df.schema["rank"] == pl.Int32
    assert df.schema["chip"] == pl.Utf8 and df.schema["bronze_run_ts"] == pl.Utf8
    assert set(df["team_id"]) == {312597}
    validate(table_spec("my_entry_gw", my_entry_gw), df, {})


def test_values_come_from_history(bronze) -> None:
    hist = load(HIST)
    df = built()
    last = df.filter(pl.col("gw") == 13).row(0, named=True)
    src = hist["current"][-1]
    for k in ("points", "total_points", "rank", "overall_rank", "bank", "value"):
        assert last[k] == src[k]
    assert (last["bank"], last["value"]) == (39, 1029)


def test_chips_mapped_by_event(bronze) -> None:
    chips = dict(zip(*built().select("gw", "chip").get_columns(), strict=True))
    assert {g: c for g, c in chips.items() if c} == {1: "bboost", 3: "3xc", 6: "wildcard"}


def test_full_build_includes_table(bronze) -> None:
    prints = build_silver()
    assert prints["my_entry_gw"].rows == 13
    assert pl.read_parquet(silver_dir() / "my_entry_gw.parquet").height == 13
    assert "my_entry_gw" in SILVER_TABLES


def test_rank_may_be_null(bronze) -> None:
    hist = load(HIST)
    hist["current"][2]["rank"] = None
    write_extra_run("20261203T070000Z", {HIST: hist})
    df = built()
    assert df.filter(pl.col("gw") == 3)["rank"].to_list() == [None]


def test_latest_history_wins(bronze) -> None:
    hist = load(HIST)
    hist["current"][-1]["bank"] = 77
    write_extra_run("20261203T070000Z", {HIST: hist})
    df = built()
    assert df.filter(pl.col("gw") == 13)["bank"].to_list() == [77]
    assert set(df["bronze_run_ts"]) == {"20261203T070000Z"}


def test_gap_in_gw_fails(bronze) -> None:
    hist = load(HIST)
    del hist["current"][4]
    write_extra_run("20261203T070000Z", {HIST: hist})
    with pytest.raises(SilverValidationError, match="without gaps"):
        validate(table_spec("my_entry_gw", my_entry_gw), built(), {})


def test_history_must_start_at_started_event(bronze) -> None:
    hist = load(HIST)
    del hist["current"][0]
    write_extra_run("20261203T070000Z", {HIST: hist})
    with pytest.raises(SilverValidationError, match="started_event"):
        built()


def test_unknown_chip_fails(bronze) -> None:
    hist = load(HIST)
    hist["chips"].append({"name": "superchip", "time": "2026-11-01T00:00:00Z", "event": 9})
    write_extra_run("20261203T070000Z", {HIST: hist})
    with pytest.raises(SilverValidationError, match="unknown chip"):
        validate(table_spec("my_entry_gw", my_entry_gw), built(), {})


def test_two_chips_in_one_gw_fails(bronze) -> None:
    hist = load(HIST)
    hist["chips"].append({"name": "freehit", "time": "2026-11-01T00:00:00Z", "event": 6})
    write_extra_run("20261203T070000Z", {HIST: hist})
    with pytest.raises(SilverValidationError, match="two chips"):
        built()


def test_entry_id_mismatch_fails(bronze) -> None:
    entry = copy.deepcopy(load(ENTRY))
    entry["id"] = 1
    write_extra_run("20261203T070000Z", {ENTRY: entry})
    with pytest.raises(SilverValidationError, match="does not match"):
        built()


@pytest.mark.parametrize("key", ["bank", "overall_rank", "rank"])
def test_missing_api_key_fails_loudly(bronze, key) -> None:
    hist = load(HIST)
    del hist["current"][5][key]  # a missing key fails even for the nullable `rank`
    write_extra_run("20261203T070000Z", {HIST: hist})
    with pytest.raises(SilverValidationError, match="missing required API field"):
        built()


def test_null_in_non_nullable_column_fails(bronze) -> None:
    hist = load(HIST)
    hist["current"][5]["bank"] = None
    write_extra_run("20261203T070000Z", {HIST: hist})
    with pytest.raises(SilverValidationError, match="schema"):
        validate(table_spec("my_entry_gw", my_entry_gw), built(), {})


def test_missing_bronze_fails_loudly(data_dir) -> None:
    with pytest.raises(SilverValidationError, match="bronze input missing"):
        built()


def test_deterministic(bronze) -> None:
    a, b = build_silver(), build_silver()
    assert a["my_entry_gw"] == b["my_entry_gw"]
