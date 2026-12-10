"""silver.entry_squad: sell prices, purchase prices, Free Hit handling, checks. Offline.

`player_gw` is T4's table, so these tests hand-build the part entry_squad reads of it (player_id,
gw, fixture_id, value) from the recorded element-summary `history`.
"""

from __future__ import annotations

import copy
import json
import logging

import polars as pl
import pytest

from fpl_intel.paths import silver_dir
from fpl_intel.transform.build import build_silver
from fpl_intel.transform.context import BuildContext
from fpl_intel.transform.schemas import SilverValidationError, table_spec, validate
from fpl_intel.transform.silver import entry_squad, players
from fpl_intel.transform.silver._entry import rules

from .bronze_entry import API, load, write_extra_run

TRANSFERS = "entry/312597/transfers.json"
HIST = "entry/312597/history.json"
PICKS13 = "entry/312597/picks/13.json"
SPEC = table_spec("entry_squad", entry_squad)


def hand_built_player_gw() -> pl.DataFrame:
    rows = []
    for path in sorted((API / "element-summary").glob("*.json")):
        body = json.loads(path.read_text(encoding="utf-8"))
        for h in body["history"]:
            rows.append(
                {
                    "player_id": h["element"],
                    "fixture_id": h["fixture"],
                    "gw": h["round"],
                    "value": h["value"],
                }
            )
    schema = {"player_id": pl.Int32, "fixture_id": pl.Int32, "gw": pl.Int32, "value": pl.Int32}
    return pl.DataFrame(rows, schema=schema)


def make_ctx(player_gw: pl.DataFrame | None = None) -> BuildContext:
    ctx = BuildContext()
    ctx.tables["players"] = players.build(BuildContext())
    ctx.tables["player_gw"] = hand_built_player_gw() if player_gw is None else player_gw
    return ctx


def squad(ctx: BuildContext | None = None) -> pl.DataFrame:
    return entry_squad.build(ctx or make_ctx())


def row(df: pl.DataFrame, pid: int) -> dict:
    return df.filter(pl.col("player_id") == pid).row(0, named=True)


# --- sell price --------------------------------------------------------------
@pytest.mark.parametrize(
    ("purchase", "now", "expected"),
    [(50, 53, 51), (50, 54, 52), (50, 55, 52), (50, 48, 48), (50, 50, 50), (50, 51, 50)],
)
def test_sell_price_table(purchase: int, now: int, expected: int) -> None:
    share = rules()["prices"]["sell_profit_share"]
    assert share == 0.5  # the table below is for half the rise; the code reads it from rules.yaml
    assert entry_squad.sell_price(now, purchase, share) == expected


def test_sell_price_share_is_read_from_rules(bronze, monkeypatch) -> None:
    base = squad()
    patched = copy.deepcopy(rules())
    patched["prices"]["sell_profit_share"] = 1.0
    monkeypatch.setattr(entry_squad, "rules", lambda: patched)
    full = squad()
    gained = base.filter(pl.col("now_cost") > pl.col("purchase_price"))
    assert gained.height > 0  # the recorded squad has risers
    for r in gained.iter_rows(named=True):
        assert row(full, r["player_id"])["sell_price"] == r["now_cost"]
        assert r["sell_price"] < r["now_cost"]


# --- recorded data ------------------------------------------------------------
def test_recorded_squad(bronze) -> None:
    df = squad()
    validate(SPEC, df.sort("player_id"), {})
    assert df.columns == list(entry_squad.COLS)
    assert df.height == 15 and set(df["gw"]) == {13} and set(df["team_id"]) == {312597}
    assert sorted(df["slot"]) == list(range(1, 16))
    assert df.schema["purchase_price"] == pl.Int32 and df.schema["is_captain"] == pl.Boolean
    assert df.group_by("purchase_source").len().sort("purchase_source").rows() == [
        ("initial", 1),
        ("transfer", 14),
    ]
    initial = row(df, 411)
    assert initial["purchase_source"] == "initial" and initial["purchase_gw"] == 1
    assert initial["purchase_price"] == 155  # player_gw value at gw 1
    bought = row(df, 362)  # transferred in at gw 13 for 52
    assert (bought["purchase_source"], bought["purchase_gw"], bought["purchase_price"]) == (
        "transfer",
        13,
        52,
    )
    for r in df.iter_rows(named=True):
        assert r["sell_price"] == entry_squad.sell_price(r["now_cost"], r["purchase_price"], 0.5)


def test_position_and_club_come_from_players(bronze) -> None:
    ctx = make_ctx()
    df = squad(ctx)
    pl_row = (
        ctx.tables["players"]
        .select("player_id", "team_id", "position", "now_cost")
        .filter(pl.col("player_id") == 411)
        .row(0, named=True)
    )
    r = row(df, 411)
    assert (r["position"], r["club_id"], r["now_cost"]) == (
        pl_row["position"],
        pl_row["team_id"],
        pl_row["now_cost"],
    )


def test_sums_are_logged_not_asserted(bronze, caplog) -> None:
    with caplog.at_level(logging.INFO, logger="fpl_intel.silver"):
        squad()
    assert any("sum(now_cost)" in m and "bank=39" in m for m in caplog.messages)


# --- purchase price rules ---------------------------------------------------------
def test_latest_transfer_in_wins(bronze) -> None:
    transfers = load(TRANSFERS)
    transfers.append(
        {
            "element_in": 362,
            "element_in_cost": 49,
            "element_out": 5,
            "element_out_cost": 49,
            "entry": 312597,
            "event": 9,
            "time": "2026-10-31T12:00:00Z",  # older than the gw 13 transfer in for 362
        }
    )
    write_extra_run("20261203T070000Z", {TRANSFERS: transfers})
    assert row(squad(), 362)["purchase_price"] == 52  # still the gw 13 move
    transfers.append(
        {
            "element_in": 362,
            "element_in_cost": 55,
            "element_out": 5,
            "element_out_cost": 55,
            "entry": 312597,
            "event": 13,
            "time": "2026-12-02T12:00:00Z",  # later
        }
    )
    write_extra_run("20261204T070000Z", {TRANSFERS: transfers})
    assert row(squad(), 362)["purchase_price"] == 55


def test_transfer_after_picks_gw_is_ignored(bronze) -> None:
    transfers = load(TRANSFERS)
    transfers.append(
        {
            "element_in": 411,
            "element_in_cost": 70,
            "element_out": 5,
            "element_out_cost": 70,
            "entry": 312597,
            "event": 14,
            "time": "2026-12-05T12:00:00Z",
        }
    )
    write_extra_run("20261204T070000Z", {TRANSFERS: transfers})
    assert row(squad(), 411)["purchase_source"] == "initial"


def free_hit_transfer() -> dict:
    return {
        "element_in": 411,
        "element_in_cost": 99,
        "element_out": 5,
        "element_out_cost": 99,
        "entry": 312597,
        "event": 9,
        "time": "2026-12-01T20:00:00Z",  # the latest transfer in for player 411
    }


def test_free_hit_transfers_are_excluded(bronze) -> None:
    transfers = load(TRANSFERS) + [free_hit_transfer()]
    write_extra_run("20261204T070000Z", {TRANSFERS: transfers})
    assert row(squad(), 411)["purchase_price"] == 99  # no Free Hit known: it counts

    hist = load(HIST)
    hist["chips"].append({"name": "freehit", "time": "2026-10-31T10:00:00Z", "event": 9})
    write_extra_run("20261205T070000Z", {HIST: hist})
    r = row(squad(), 411)
    assert (r["purchase_source"], r["purchase_gw"]) == ("initial", 1)  # reverted to initial price
    assert r["purchase_price"] == 155  # the player_gw value at gw 1


def test_free_hit_in_picks_marks_the_gw_too(bronze) -> None:
    picks9 = load("entry/312597/event/9/picks.json")
    picks9["active_chip"] = "freehit"
    write_extra_run("20261204T070000Z", {TRANSFERS: load(TRANSFERS) + [free_hit_transfer()]})
    write_extra_run("20261205T070000Z", {"entry/312597/picks/9.json": picks9})
    assert row(squad(), 411)["purchase_source"] == "initial"


def test_initial_price_uses_earliest_row_from_started_event(bronze) -> None:
    pgw = hand_built_player_gw()
    pgw = pgw.filter(~((pl.col("player_id") == 411) & (pl.col("gw") == 1)))
    first = pgw.filter(pl.col("player_id") == 411).sort("gw").row(0, named=True)
    assert row(squad(make_ctx(pgw)), 411)["purchase_price"] == first["value"]


def test_initial_player_without_player_gw_row_fails(bronze) -> None:
    pgw = hand_built_player_gw().filter(pl.col("player_id") != 411)
    with pytest.raises(SilverValidationError, match="initial-squad"):
        squad(make_ctx(pgw))


# --- free hit as the latest picks gw -------------------------------------------------
def test_latest_free_hit_gw_uses_previous_squad(bronze) -> None:
    fh = load("entry/312597/event/13/picks.json")
    fh["active_chip"] = "freehit"
    fh["picks"][0]["element"] = 623  # a different squad during the Free Hit
    fh["entry_history"]["event"] = 14
    write_extra_run("20261204T070000Z", {"entry/312597/picks/14.json": fh}, gw=14)
    df = squad()
    assert set(df["gw"]) == {13}
    assert 1 in df["player_id"].to_list()  # the pre-Free-Hit squad


def test_free_hit_gw_marked_in_history_only(bronze) -> None:
    nxt = load("entry/312597/event/13/picks.json")
    nxt["picks"][0]["element"] = 623
    hist = load(HIST)
    hist["chips"].append({"name": "freehit", "time": "2026-12-04T10:00:00Z", "event": 14})
    write_extra_run("20261204T070000Z", {"entry/312597/picks/14.json": nxt, HIST: hist}, gw=14)
    assert set(squad()["gw"]) == {13}


def test_only_free_hit_picks_fails(bronze) -> None:
    only = load("entry/312597/event/13/picks.json")
    only["active_chip"] = "freehit"
    # every gw is a Free Hit
    files = {f"entry/312597/picks/{gw}.json": only for gw in range(1, 14)}
    write_extra_run("20261204T070000Z", files)
    with pytest.raises(SilverValidationError, match="no non-Free-Hit"):
        squad()


def test_latest_picks_gw_is_used(bronze) -> None:
    nxt = load("entry/312597/event/13/picks.json")
    nxt["entry_history"]["event"] = 14
    write_extra_run("20261204T070000Z", {"entry/312597/picks/14.json": nxt}, gw=14)
    assert set(squad()["gw"]) == {14}


# --- checks ---------------------------------------------------------------------------
@pytest.fixture
def good(bronze) -> pl.DataFrame:
    return squad().sort("player_id")


def test_checks_pass(good) -> None:
    validate(SPEC, good, {})


def test_check_fifteen_rows(good) -> None:
    with pytest.raises(SilverValidationError, match="squad must have 15"):
        validate(SPEC, good.head(14), {})


def test_check_positions(good) -> None:
    bad = good.with_columns(
        pl.when(pl.col("position") == "DEF")
        .then(pl.lit("MID"))
        .otherwise("position")
        .alias("position")
    )
    with pytest.raises(SilverValidationError, match="positions must be"):
        validate(SPEC, bad, {})


def test_check_max_per_club(good) -> None:
    ids = good["player_id"].to_list()[:4]
    bad = good.with_columns(
        pl.when(pl.col("player_id").is_in(ids))
        .then(1)
        .otherwise("club_id")
        .cast(pl.Int32)
        .alias("club_id")
    )
    with pytest.raises(SilverValidationError, match="from one club"):
        validate(SPEC, bad, {})


def test_check_one_captain(good) -> None:
    caps = good.with_columns(pl.col("slot").is_in([1, 2]).alias("is_captain"))
    with pytest.raises(SilverValidationError, match="one captain"):
        validate(SPEC, caps, {})
    none = good.with_columns(pl.lit(False).alias("is_captain"))
    with pytest.raises(SilverValidationError, match="one captain"):
        validate(SPEC, none, {})


def test_check_one_vice(good) -> None:
    vices = good.with_columns(pl.col("slot").is_in([1, 2]).alias("is_vice_captain"))
    with pytest.raises(SilverValidationError, match="one captain and one vice"):
        validate(SPEC, vices, {})


def test_check_sell_price_bounds(good) -> None:
    hi = good.with_columns((pl.col("now_cost") + pl.col("purchase_price") + 1).alias("sell_price"))
    with pytest.raises(SilverValidationError, match="sell_price outside"):
        validate(SPEC, hi.with_columns(pl.col("sell_price").cast(pl.Int32)), {})
    lo = good.with_columns(pl.lit(1, dtype=pl.Int32).alias("sell_price"))
    with pytest.raises(SilverValidationError, match="sell_price outside"):
        validate(SPEC, lo, {})


def test_duplicate_player_fails(good) -> None:
    dup = pl.concat([good.head(14), good.head(1)]).sort("player_id")
    with pytest.raises(SilverValidationError, match="not unique"):
        validate(SPEC, dup, {})


def test_missing_picks_key_fails(bronze) -> None:
    p = load("entry/312597/event/13/picks.json")
    del p["picks"][3]["multiplier"]
    write_extra_run("20261204T070000Z", {PICKS13: p})
    with pytest.raises(SilverValidationError, match="missing required API field"):
        squad()


def test_picked_player_not_in_players_fails(bronze) -> None:
    p = load("entry/312597/event/13/picks.json")
    p["picks"][3]["element"] = 99999
    write_extra_run("20261204T070000Z", {PICKS13: p})
    with pytest.raises(SilverValidationError, match="not in players"):
        squad()


# --- dependency guard and build integration -----------------------------------------------
def test_needs_player_gw_guard(bronze) -> None:
    with pytest.raises(NotImplementedError, match="needs player_gw"):
        entry_squad.build(BuildContext())
    ctx = BuildContext()
    ctx.tables["player_gw"] = hand_built_player_gw()
    with pytest.raises(NotImplementedError, match="needs players"):
        entry_squad.build(ctx)


def test_full_build_skips_entry_squad_while_player_gw_is_a_stub(bronze) -> None:
    from fpl_intel.transform.build import SILVER_TABLES

    if SILVER_TABLES["player_gw"].COLS:  # T4 merged: the real table is built, so is entry_squad
        pytest.skip("player_gw is implemented on this branch")
    prints = build_silver()
    assert "entry_squad" not in prints
    assert not (silver_dir() / "entry_squad.parquet").exists()
    assert {"entry_gw", "top100_picks"} <= set(prints)


def test_deterministic(bronze) -> None:
    a, b = squad(), squad()
    assert a.write_csv() == b.write_csv()


# --- combined build with the real player_gw --------------------------------------------
def test_combined_build_with_real_player_gw(bronze) -> None:
    from .test_schema_registry import CORE_FINGERPRINTS

    first = build_silver()
    assert set(first) == {
        "teams", "gameweeks", "players", "fixtures", "prices_daily", "player_gw",
        "team_gw", "entry_gw", "entry_squad", "entries", "top100_picks",
    }  # fmt: skip
    assert {k: (v.rows, v.sha256) for k, v in first.items() if k in CORE_FINGERPRINTS} == (
        CORE_FINGERPRINTS
    )
    df = pl.read_parquet(silver_dir() / "entry_squad.parquet")
    assert df.height == 15
    validate(SPEC, df, {})
    r = row(df, 411)
    assert (r["purchase_source"], r["purchase_price"], r["sell_price"]) == ("initial", 155, 156)
    # the real player_gw prices the squad exactly like the hand-built one
    hand = squad().sort("player_id")
    assert df.drop("bronze_run_ts").equals(hand.drop("bronze_run_ts"))
    assert build_silver() == first  # determinism, all ten tables


def test_combined_build_value_check(bronze) -> None:
    build_silver()
    squad_df = pl.read_parquet(silver_dir() / "entry_squad.parquet")
    entry = pl.read_parquet(silver_dir() / "entry_gw.parquet").filter(pl.col("gw") == 13)
    bank, value = entry["bank"][0], entry["value"][0]
    # reported, not a contract check: on the recorded data FPL's value includes the bank
    assert squad_df["now_cost"].sum() + bank == value == 1029
