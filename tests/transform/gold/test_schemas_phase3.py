"""Phase-3 gold specs: one valid frame passes, one violating frame per invariant fails."""

from __future__ import annotations

import polars as pl
import pytest

from fpl_intel.models.config import load_rules
from fpl_intel.transform.gold import runs
from fpl_intel.transform.gold.schemas import (
    ALL_TABLES,
    CHIPS,
    GOLD_TABLES,
    MODEL_MODULE,
    GoldValidationError,
    validate,
)

PROV = {"run_id": "r", "model_version": "v", "inputs_hash": "h"}

VALID: dict[str, dict] = {
    "entry_state": dict(
        team_id=1, target_gw=14, bank=39, squad_sell_value=999, free_transfers=1,
        ft_source="derived", picks_gw=13, chips_json="{}",
    ),
    "plans": dict(
        team_id=1, gw=14, plan_id="p1", plan_rank=1, n_transfers=1, free_used=1, paid_transfers=0,
        hit_cost=0, ft_before=1, ft_after=1, bank_after=5, xi_xpts=60.5, net_xpts=60.5,
        objective=300.0, solver_status="optimal", solver_gap=None,
    ),
    "plan_moves": dict(
        team_id=1, gw=14, plan_id="p1", direction="in", player_id=7, position="MID", club_id=3,
        price=75,
    ),
    "lineup": dict(
        team_id=1, plan_id="p1", gw=14, player_id=7, role="xi", bench_order=None,
        is_captain=True, is_vice=False, xpts=7.5, formation="3-4-3",
    ),
    "captain": dict(
        team_id=1, plan_id="p1", player_id=7, rank=1, mean=7.5, haul_pct=0.3, blank_pct=0.2,
        p10=2.0, p90=13.0, pick_safe=False, pick_balanced=True, pick_bold=False,
    ),
    "chip_values": dict(
        team_id=1, chip="freehit", gw=14, available=True, expires_after_gw=19, baseline_xpts=60.0,
        chip_xpts=66.0, gain_xpts=6.0, recommend="play",
    ),
    "template": dict(
        player_id=7, n_entries=100, owned_pct=0.5, captain_pct=0.2, eo=0.7, moves_in_3gw=4,
        moves_out_3gw=2,
    ),
    "card_risk": dict(
        player_id=7, yellow_cards_season=4, club_games_played=12, threshold=5, deadline_game=19,
        yellows_to_ban=1, p_ban_next_gw=0.1, banned_next_gw=False,
    ),
    "price_watch": dict(
        player_id=7, now_cost=75, cost_change_event=1, net_transfers_event=12345,
        net_transfer_ratio=0.01, rank_rise=3, rank_fall=200,
    ),
}  # fmt: skip


def frame(table: str, **override) -> pl.DataFrame:
    spec = ALL_TABLES[table]
    row = {**VALID[table], **override, **PROV}
    return pl.DataFrame({c.name: [row[c.name]] for c in spec.cols}, schema=spec.schema)


@pytest.mark.parametrize("table", sorted(VALID))
def test_valid_frame_passes_and_is_registered(table) -> None:
    out = validate(ALL_TABLES[table], frame(table))
    assert out.columns == ALL_TABLES[table].names
    assert table in GOLD_TABLES and table in MODEL_MODULE


def test_every_phase3_table_is_covered() -> None:
    assert set(VALID) <= set(GOLD_TABLES)
    assert set(VALID) == set(GOLD_TABLES) - {
        "team_strength", "fixture_rates", "projections", "sim_player", "sim_hist", "sim_squad"
    }  # fmt: skip


def test_chip_choices_match_rules() -> None:
    assert list(CHIPS) == load_rules()["chips"]["names"]


def test_per_team_tables_registered_in_the_reader() -> None:
    for t in ("entry_state", "plans", "plan_moves", "lineup", "captain", "chip_values"):
        assert t in runs.PER_TEAM_TABLES
        assert "team_id" in ALL_TABLES[t].names
    for t in ("template", "card_risk", "price_watch"):
        assert "team_id" not in ALL_TABLES[t].names


BAD = [
    # (table, override, text expected in the error)
    ("entry_state", dict(free_transfers=0), "free_transfers"),
    ("entry_state", dict(ft_source="guess"), "ft_source"),
    ("entry_state", dict(bank=-1), "bank"),
    ("plans", dict(hit_cost=-4), "hit_cost"),
    ("plans", dict(bank_after=-1), "bank_after"),
    ("plans", dict(solver_status="infeasible"), "solver_status"),
    ("plans", dict(solver_gap=-0.1), "solver_gap"),
    ("plans", dict(plan_id="hold", plan_rank=1), "hold"),  # hold must be rank 0
    ("plans", dict(plan_id="p1", plan_rank=0), "hold"),
    ("plans", dict(plan_id="hold", plan_rank=0, n_transfers=1), "hold"),
    ("plan_moves", dict(direction="swap"), "direction"),
    ("plan_moves", dict(position="XXX"), "position"),
    ("plan_moves", dict(plan_id="hold"), "hold"),
    ("lineup", dict(role="reserve"), "role"),
    ("lineup", dict(role="bench", bench_order=5), "bench_order"),
    ("lineup", dict(role="bench", bench_order=0), "bench_order"),
    ("lineup", dict(role="bench", bench_order=None), "bench_order"),
    ("lineup", dict(role="xi", bench_order=2), "bench_order"),
    ("lineup", dict(is_vice=True), "captain and vice"),
    ("lineup", dict(role="bench", bench_order=1, is_vice=True, is_captain=False), "XI"),
    ("captain", dict(haul_pct=1.2), "haul_pct"),
    ("captain", dict(blank_pct=-0.1), "blank_pct"),
    ("captain", dict(p10=14.0), "p10"),
    ("captain", dict(rank=0), "rank"),
    ("chip_values", dict(chip="superchip"), "chip"),
    ("chip_values", dict(recommend="maybe"), "recommend"),
    ("chip_values", dict(gain_xpts=9.0), "gain_xpts"),
    ("chip_values", dict(available=False), "unavailable"),
    ("chip_values", dict(recommend="unavailable"), "unavailable"),
    ("chip_values", dict(recommend="play", gain_xpts=-1.0, chip_xpts=59.0), "positive gain"),
    ("template", dict(owned_pct=1.5), "owned_pct"),
    ("template", dict(captain_pct=0.9), "captain_pct"),
    ("template", dict(eo=-0.1), "eo"),
    ("template", dict(n_entries=-1), "n_entries"),
    ("card_risk", dict(p_ban_next_gw=1.1), "p_ban_next_gw"),
    ("card_risk", dict(yellows_to_ban=-1), "yellows_to_ban"),
    ("price_watch", dict(now_cost=0), "now_cost"),
    ("price_watch", dict(rank_rise=0), "rank_rise"),
]


@pytest.mark.parametrize(("table", "override", "text"), BAD, ids=[f"{t}-{o}" for t, o, _ in BAD])
def test_invariant_violation_fails(table, override, text) -> None:
    with pytest.raises(GoldValidationError, match=text):
        validate(ALL_TABLES[table], frame(table, **override))


def test_fractions_accept_the_boundaries_and_above_one_eo() -> None:
    validate(ALL_TABLES["template"], frame("template", owned_pct=1.0, captain_pct=0.0, eo=2.4))
    validate(ALL_TABLES["captain"], frame("captain", haul_pct=0.0, blank_pct=1.0))


def test_bench_rows_and_hold_plan_valid() -> None:
    validate(
        ALL_TABLES["lineup"],
        frame("lineup", role="bench", bench_order=4, is_captain=False, is_vice=False),
    )
    validate(ALL_TABLES["plans"], frame("plans", plan_id="hold", plan_rank=0, n_transfers=0))
    validate(
        ALL_TABLES["chip_values"],
        frame("chip_values", available=False, recommend="unavailable", gain_xpts=6.0),
    )


@pytest.mark.parametrize("table", sorted(VALID))
def test_duplicate_pk_and_null_fail(table) -> None:
    spec = ALL_TABLES[table]
    one = frame(table)
    with pytest.raises(GoldValidationError, match="duplicate primary key"):
        validate(spec, pl.concat([one, one]))
    key = next(k for k in spec.sort_key)
    with pytest.raises(GoldValidationError, match="null in non-nullable"):
        validate(spec, one.with_columns(pl.lit(None).cast(spec.schema[key]).alias(key)))
