"""entry_state: FT derivation, override, chip halves. Offline (recorded fixtures + synthetic)."""

from __future__ import annotations

import json
import logging

import polars as pl
import pytest

from fpl_intel.analysis import entry_state as es
from fpl_intel.models.config import load_rules
from fpl_intel.paths import load_team_config, silver_dir
from fpl_intel.transform.build import build_silver
from fpl_intel.transform.gold.schemas import ALL_TABLES, validate
from tests.transform.test_multi_team_silver import write_team

RULES = load_rules()
TEAM = {"free_transfers_override": {}}
I32 = pl.Int32
PROV = {"run_id": pl.lit("r"), "model_version": pl.lit("v"), "inputs_hash": pl.lit("h")}


def hist(rows: list[tuple], team: int = 1) -> pl.DataFrame:
    """rows: (gw, event_transfers, cost, chip, bank)."""
    return pl.DataFrame(
        {
            "team_id": [team] * len(rows),
            "gw": [r[0] for r in rows],
            "event_transfers": [r[1] for r in rows],
            "event_transfers_cost": [r[2] for r in rows],
            "chip": [r[3] for r in rows],
            "bank": [r[4] for r in rows],
        },
        schema={
            "team_id": I32, "gw": I32, "event_transfers": I32, "event_transfers_cost": I32,
            "chip": pl.Utf8, "bank": I32,
        },
    )  # fmt: skip


def run(rows, target, team_cfg=TEAM, started=1):
    squad = pl.DataFrame(
        {"team_id": [1, 1], "sell_price": [50, 45]}, schema={"team_id": I32, "sell_price": I32}
    )
    ent = pl.DataFrame(
        {"team_id": [1], "started_event": [started], "last_picks_gw": [len(rows)]},
        schema={"team_id": I32, "started_event": I32, "last_picks_gw": I32},
    )
    return es.entry_state(
        1,
        target,
        my_entry_gw=hist(rows),
        my_squad=squad,
        entries=ent,
        rules=RULES,
        team_cfg=team_cfg,
    )


def plain(gws: range, special: dict | None = None) -> list[tuple]:
    """Plain weeks with 0 transfers, overridden by gw -> (transfers, cost, chip)."""
    special = special or {}
    return [(g, *special.get(g, (0, 0, None)), 10) for g in gws]


def ft(rows, target, **kw) -> int:
    return run(rows, target, **kw)["free_transfers"][0]


def test_rules_and_team_config_have_new_keys() -> None:
    assert RULES["transfers"]["chips_keep_banked"] == ["wildcard", "freehit"]
    assert load_team_config()["free_transfers_override"] == {}


def test_banking_and_cap_at_five() -> None:
    assert ft(plain(range(1, 2)), 2) == 1  # GW1 has no count
    assert ft(plain(range(1, 3)), 3) == 2
    assert ft(plain(range(1, 5)), 5) == 4
    assert ft(plain(range(1, 20)), 20) == 5  # capped


def test_hit_floors_at_one_and_free_use() -> None:
    # gw2: 3 transfers, 2 paid (-8): free_used 1 -> ft 1-1+1 = 1
    assert ft(plain(range(1, 3), {2: (3, 8, None)}), 3) == 1
    # bank 3 FTs then use 4 transfers (1 paid): 3-3+1 = 1
    assert ft(plain(range(1, 5), {4: (4, 4, None)}), 5) == 1
    # a big hit never goes below 1
    assert ft(plain(range(1, 3), {2: (6, 20, None)}), 3) == 1


def test_one_free_transfer_used_keeps_one() -> None:
    assert ft(plain(range(1, 4), {2: (1, 0, None), 3: (1, 0, None)}), 4) == 1


@pytest.mark.parametrize("chip", ["wildcard", "freehit"])
def test_wc_fh_week_keeps_banked(chip) -> None:
    rows = plain(range(1, 5), {4: (15, 0, chip)})  # banked 3 before gw4
    assert ft(rows, 5) == 3  # unchanged, not reset
    assert ft(plain(range(1, 5), {4: (15, 0, "bboost")}), 5) == 1  # other chips: normal week


def test_cost_not_multiple_of_hit_fails() -> None:
    with pytest.raises(es.EntryStateError, match="multiple"):
        ft(plain(range(1, 3), {2: (2, 3, None)}), 3)


def test_target_without_history_fails() -> None:
    with pytest.raises(es.EntryStateError, match="history reaches gw 3"):
        ft(plain(range(1, 4)), 6)
    with pytest.raises(es.EntryStateError, match="target_gw 1"):
        ft(plain(range(1, 2)), 1)


def test_history_after_target_is_ignored() -> None:
    rows = plain(range(1, 8), {6: (3, 0, None)})
    assert ft(rows, 6) == ft(rows[:5], 6)


def test_override_applies_only_to_its_gw(caplog) -> None:
    cfg = {"free_transfers_override": {1: {"gw": 5, "ft": 4}}}
    rows = plain(range(1, 5))
    out = run(rows, 5, cfg)
    assert (out["free_transfers"][0], out["ft_source"][0]) == (4, "override")
    with caplog.at_level(logging.WARNING, logger="fpl_intel.entry_state"):
        stale = run(plain(range(1, 6)), 6, cfg)
    assert (stale["free_transfers"][0], stale["ft_source"][0]) == (5, "derived")
    assert "stale" in caplog.text and "gw 5" in caplog.text
    other = run(rows, 5, {"free_transfers_override": {2: {"gw": 5, "ft": 4}}})
    assert other["ft_source"][0] == "derived"


def test_override_out_of_range_fails() -> None:
    with pytest.raises(es.EntryStateError, match=r"\[1, 5\]"):
        run(plain(range(1, 5)), 5, {"free_transfers_override": {1: {"gw": 5, "ft": 6}}})


def chips(out: pl.DataFrame) -> dict:
    return json.loads(out["chips_json"][0])


def test_chips_first_half_and_canonical_json() -> None:
    rows = plain(range(1, 8), {1: (0, 0, "bboost"), 3: (0, 0, "3xc"), 6: (15, 0, "wildcard")})
    out = run(rows, 8)
    c = chips(out)
    assert {k for k, v in c.items() if v["available"]} == {"freehit"}
    assert c["wildcard"] == {"available": False, "expires_after_gw": 19, "used_gw": 6}
    assert c["freehit"] == {"available": True, "expires_after_gw": 19, "used_gw": None}
    assert out["chips_json"][0] == json.dumps(c, sort_keys=True, separators=(",", ":"))


def test_chips_second_half_reset() -> None:
    rows = plain(range(1, 24), {3: (0, 0, "3xc"), 6: (15, 0, "wildcard"), 21: (0, 0, "bboost")})
    first = chips(run(rows[:19], 19))
    assert first["freehit"]["available"] and not first["wildcard"]["available"]
    c = chips(run(rows, 24))
    assert c["wildcard"] == {"available": True, "expires_after_gw": None, "used_gw": None}
    assert c["bboost"] == {"available": False, "expires_after_gw": None, "used_gw": 21}
    assert c["3xc"]["available"] and c["freehit"]["available"]
    assert chips(run(rows[:19], 20))["wildcard"]["available"]  # GW20 target: new half


def test_output_shape_and_gold_schema() -> None:
    out = run(plain(range(1, 8)), 8)
    assert out.columns == list(es.COLUMNS)
    assert out["bank"][0] == 10 and out["squad_sell_value"][0] == 95 and out["picks_gw"][0] == 7
    validate(ALL_TABLES["entry_state"], out.with_columns(**PROV))


# --- recorded fixtures: 312597 and the synthetic second team -------------------------------------

# gw, event_transfers, cost, chip, ft_after (hand-checked from fixtures/entry/312597/history.json)
TRACE_312597 = [
    (2, 0, 0, None, 2), (3, 0, 0, "3xc", 3), (4, 3, 0, None, 1), (5, 1, 0, None, 1),
    (6, 0, 0, "wildcard", 1), (7, 0, 0, None, 2), (8, 2, 0, None, 1), (9, 1, 0, None, 1),
    (10, 1, 0, None, 1), (11, 1, 0, None, 1), (12, 1, 0, None, 1), (13, 1, 0, None, 1),
]  # fmt: skip


@pytest.fixture
def built(bronze):  # noqa: F811
    write_team("20261202T080000Z", 99000001)
    build_silver()
    return pl.read_parquet(silver_dir() / "my_entry_gw.parquet")


def test_team_312597_recorded(built) -> None:
    out = es.entry_state(312597, 14)
    assert out["free_transfers"][0] == 1 and out["ft_source"][0] == "derived"
    assert out["picks_gw"][0] == 13 and out["bank"][0] == 39
    assert out["squad_sell_value"][0] > 0
    trace = es.ft_trace(built.filter(pl.col("team_id") == 312597), 14, 1, RULES)
    got = [(t["gw"], t["event_transfers"], t["cost"], t["chip"], t["ft_after"]) for t in trace]
    assert got == TRACE_312597
    c = chips(out)
    assert {k for k, v in c.items() if v["available"]} == {"freehit"}
    assert c["freehit"]["expires_after_gw"] == 19
    validate(ALL_TABLES["entry_state"], out.with_columns(**PROV))


def test_second_team_recorded(built) -> None:
    out = es.entry_state(99000001, 14)
    # banks to 4 by GW4, the GW5 wildcard keeps them, GW6 reaches the cap of 5; one free transfer
    # a week (GW9) leaves it at 5 (5 - 1 + 1), and idle weeks stay capped
    assert out["team_id"][0] == 99000001 and out["free_transfers"][0] == 5
    c = chips(out)
    assert not c["wildcard"]["available"] and c["wildcard"]["used_gw"] == 5
    assert c["freehit"]["available"] and c["bboost"]["available"] and c["3xc"]["available"]
    assert es.entry_state(312597, 14)["team_id"][0] == 312597  # no leakage between teams
