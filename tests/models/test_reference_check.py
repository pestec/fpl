"""GW13 reproduction harness (T5): offline on the checked-in extract, seeded.

The extract `tests/fixtures/gw13/` is written by `tests/fixtures/make_gw13_extract.py` from live
silver; on it the harness reproduces the live-silver table exactly (T5 report). The phase-2 gate
is `reference_check.gate_verdict` (tolerance definition in its docstring, T6b): unit-tested here
on synthetic tables, and asserted on the real 6,000-sim run as `xfail(strict=True)` while Barnes
and Rogers miss (T6b report: input differences, not noise).

Every GW13 reference run uses the repro profile `REPRO_OVERRIDES` (bonus.scale 0, ADR 0002) on top
of the champion params, which carry full bonus since params v2.
"""

from __future__ import annotations

import copy
import io
import re
import sys
from pathlib import Path

import polars as pl
import pytest

from fpl_intel.models.config import load_params, load_rules
from fpl_intel.models.reference_check import (
    DEFAULT_REFERENCE,
    DEFAULT_SILVER,
    GATE_MIN_SIMS,
    PLAYER_METRICS,
    REPRO_OVERRIDES,
    TABLE_SCHEMA,
    XI_METRICS,
    apply_override,
    gate_verdict,
    load_reference,
    main,
    parse_override,
    player_cap,
    reference_check,
    summary_lines,
)
from fpl_intel.models.scoring import ScoringMismatch
from fpl_intel.paths import REPO_ROOT

FAST_SIMS = 400
SEED = 13
TOL = 0.05
REFERENCE_MD = REPO_ROOT / "docs" / "reference" / "gw13.md"


@pytest.fixture(scope="module")
def reference() -> dict:
    return load_reference()


@pytest.fixture(scope="module")
def fast_table() -> pl.DataFrame:
    table, _ = reference_check(DEFAULT_SILVER, seed=SEED, n_sims=FAST_SIMS, profile=REPRO_OVERRIDES)
    return table


# --- inputs ------------------------------------------------------------------------------------


def test_reference_yaml_matches_markdown(reference):
    """Every number in the YAML copy is the one in docs/reference/gw13.md."""
    md = REFERENCE_MD.read_text(encoding="utf-8")
    assert reference["source"] == "docs/reference/gw13.md"
    model_rates = md.split("## GW13 fixture goal rates")[1].split("##")[0]
    pairs = re.findall(r"([A-Z]{3}) (\d\.\d\d)-(\d\.\d\d) ([A-Z]{3})", model_rates)
    assert len(pairs) == 10
    got = [
        (f["home"], f"{f['home_rate']:.2f}", f"{f['away_rate']:.2f}", f["away"])
        for f in reference["fixtures"]
    ]
    assert got == pairs

    sims = md.split("## GW13 player simulation")[1].split("##")[0]
    rows = re.findall(r"([A-Z][\w. ]+?) (\d\.\d\d)/(\d+)/(\d+)", sims)
    assert len(rows) == 15
    got_players = [
        (
            p["name"],
            f"{p['mean']:.2f}",
            str(round(100 * p["haul_pct"])),
            str(round(100 * p["blank_pct"])),
        )
        for p in reference["players"]
    ]
    assert got_players == [(n.strip(), m, h, b) for n, m, h, b in rows]
    assert reference["xi"]["xi_mean_ref"] == 57.7
    assert "57.7" in md and "~58" in md


def test_extract_is_small_and_has_the_model_tables():
    files = list(DEFAULT_SILVER.iterdir())
    total = sum(f.stat().st_size for f in files)
    assert total < 100_000
    names = {f.name for f in files}
    for t in ("teams", "team_gw", "fixtures", "players", "player_gw", "prices_daily", "gameweeks"):
        assert f"{t}.parquet" in names
    assert {"entry_squad.parquet", "game_config.json", "_extract.json"} <= names


def test_extract_holds_every_reference_player_and_the_squad(reference):
    players = pl.read_parquet(DEFAULT_SILVER / "players.parquet")["player_id"].to_list()
    snapshot = pl.read_parquet(DEFAULT_SILVER / "prices_daily.parquet")
    assert snapshot["snapshot_date"].n_unique() == 1
    squad = pl.read_parquet(DEFAULT_SILVER / "entry_squad.parquet")
    assert squad.height == 15 and set(squad["team_id"]) == {reference["team_id"]}
    for p in reference["players"]:
        assert p["player_id"] in players
        assert p["player_id"] in snapshot["player_id"].to_list()


# --- overrides ---------------------------------------------------------------------------------


def test_parse_override_reads_yaml_scalars():
    assert parse_override(["bonus.scale=0.25", "sim.haul_min_pts=9"]) == {
        "bonus.scale": 0.25,
        "sim.haul_min_pts": 9,
    }
    with pytest.raises(ValueError, match="key=value"):
        parse_override(["bonus.scale"])


def test_apply_override_copies_and_rejects_unknown_keys():
    params = load_params()
    before = copy.deepcopy(params)
    out = apply_override(params, {"bonus.scale": 0.0})
    assert out["bonus"]["scale"] == 0.0
    assert params == before  # the input (and so the champion file) is untouched
    with pytest.raises(KeyError, match="bonus.scal"):
        apply_override(params, {"bonus.scal": 0.0})
    with pytest.raises(KeyError, match="nope.scale"):
        apply_override(params, {"nope.scale": 0.0})


# --- the table ---------------------------------------------------------------------------------


def test_table_has_the_expected_rows(fast_table, reference):
    assert dict(fast_table.schema) == TABLE_SCHEMA
    fixtures = fast_table.filter(pl.col("kind") == "fixture")
    players = fast_table.filter(pl.col("kind") == "player")
    xi = fast_table.filter(pl.col("kind") == "xi")
    assert fixtures.height == 20 and fixtures["item"].n_unique() == 20
    assert players.height == 15 * len(PLAYER_METRICS)
    assert players["item"].unique(maintain_order=True).to_list() == [
        p["name"] for p in reference["players"]
    ]
    assert xi["metric"].to_list() == list(XI_METRICS)
    assert fast_table.height == 20 + 15 * len(PLAYER_METRICS) + len(XI_METRICS)
    # every reference item got a model number; pct_error is null only where the reference is 0
    assert fast_table["model"].null_count() == 0
    zero_ref = fast_table.filter(pl.col("reference") == 0)
    assert fast_table["pct_error"].null_count() == zero_ref.height
    ok = fast_table.filter(pl.col("reference") != 0)
    assert (ok["diff"] - (ok["model"] - ok["reference"])).abs().max() < 1e-12


def test_fixture_rates_each_within_5_percent(fast_table):
    """Champion params reproduce every GW13 side (live: MAE 2.08 %, max 4.5 %)."""
    err = fast_table.filter(pl.col("kind") == "fixture")["pct_error"].abs()
    assert err.max() <= TOL
    assert err.mean() == pytest.approx(0.0208, abs=0.0005)


def test_same_seed_gives_identical_table(fast_table):
    again, _ = reference_check(DEFAULT_SILVER, seed=SEED, n_sims=FAST_SIMS)
    assert again.equals(fast_table)
    other, _ = reference_check(DEFAULT_SILVER, seed=SEED + 1, n_sims=FAST_SIMS)
    sim_rows = pl.col("kind") != "fixture"
    assert not other.filter(sim_rows).equals(fast_table.filter(sim_rows))
    assert other.filter(~sim_rows).equals(fast_table.filter(~sim_rows))


def test_silver_mapping_and_directory_agree(fast_table):
    silver = {p.stem: pl.read_parquet(p) for p in DEFAULT_SILVER.glob("*.parquet")}
    table, run = reference_check(silver, seed=SEED, n_sims=FAST_SIMS)
    assert table.equals(fast_table)
    assert run.checked_matches == pl.read_parquet(DEFAULT_SILVER / "player_gw.parquet").height


# --- the repro profile (ADR 0002) ---------------------------------------------------------------


def test_repro_profile_is_bonus_zero_and_the_champion_is_full_bonus():
    assert REPRO_OVERRIDES == {"bonus.scale": 0}
    champion = load_params()
    assert champion["bonus"]["scale"] == 1  # params v2: live projections carry full bonus
    assert apply_override(champion, REPRO_OVERRIDES)["bonus"]["scale"] == 0


def test_reference_check_applies_the_repro_profile_by_default(fast_table):
    """The default run is the champion params with bonus.scale 0 applied in code: equal to an
    explicit scale-0 copy, and different from the champion as it stands (profile=None)."""
    explicit, run = reference_check(
        DEFAULT_SILVER,
        params=apply_override(load_params(), {"bonus.scale": 0}),
        seed=SEED,
        n_sims=FAST_SIMS,
        profile=None,
    )
    assert explicit.equals(fast_table)
    assert (run.projections["pts_bonus"] == 0).all()
    default, _ = reference_check(DEFAULT_SILVER, seed=SEED, n_sims=FAST_SIMS)
    assert default.equals(fast_table)
    champion, champ_run = reference_check(DEFAULT_SILVER, seed=SEED, n_sims=FAST_SIMS, profile=None)
    assert (champ_run.projections["pts_bonus"] > 0).any()
    means = pl.col("metric") == "mean"
    assert champion.filter(means)["model"].sum() > fast_table.filter(means)["model"].sum()


def test_bonus_override_is_in_memory_only():
    params_text = (REPO_ROOT / "config" / "params.yaml").read_text(encoding="utf-8")
    # the repro profile has bonus.scale 0 (ADR 0002); the what-if adds full bonus back in memory
    no_bonus, _ = reference_check(DEFAULT_SILVER, seed=SEED, n_sims=FAST_SIMS)
    base, _ = reference_check(
        DEFAULT_SILVER, seed=SEED, n_sims=FAST_SIMS, params_override={"bonus.scale": 1.0}
    )
    assert (REPO_ROOT / "config" / "params.yaml").read_text(encoding="utf-8") == params_text
    means = pl.col("metric") == "mean"
    assert (no_bonus.filter(means)["model"] <= base.filter(means)["model"] + 1e-12).all()
    assert no_bonus.filter(means)["model"].sum() < base.filter(means)["model"].sum()
    # bonus only enters the mean: haul / blank (event points) are unchanged
    dist = pl.col("metric").is_in(["haul_pct", "blank_pct"])
    assert no_bonus.filter(dist).equals(base.filter(dist))


def test_game_config_mismatch_fails_loudly():
    rules = load_rules()
    bad = copy.deepcopy(rules)
    key = next(iter(bad["scoring"]))
    bad["scoring"][key] = "changed"
    with pytest.raises(ScoringMismatch):
        reference_check(DEFAULT_SILVER, rules=bad, seed=SEED, n_sims=10)


def test_summary_lines_cover_fixtures_players_and_xi(fast_table):
    lines = summary_lines(fast_table)
    assert lines[0].startswith("fixture rates: mean abs % error")
    assert "20/20 within 5 %" in lines[0]
    assert lines[1].startswith("player means:") and "/15 within 5 %" in lines[1]
    assert lines[2].startswith("XI mean:")


def test_cli_prints_table_and_summary(capsys):
    assert main(["--sims", "50", "--seed", str(SEED), "--set", "bonus.scale=0.25"]) == 0
    out = capsys.readouterr().out
    assert "Haaland" in out and "xi_mean" in out
    assert "override {'bonus.scale': 0.25}" in out
    assert f"params v{load_params()['version']} + repro profile {{'bonus.scale': 0}}" in out
    assert "fixture rates: mean abs % error" in out
    assert "GATE: FAIL" in out  # 50 sims: below the gate's 6,000
    assert f"50 sims: the gate is defined at >= {GATE_MIN_SIMS}" in out


def test_cli_survives_a_cp1252_console(monkeypatch):
    """`make repro` on a cp1252 Windows console prints in UTF-8 instead of raising."""
    raw = io.BytesIO()
    console = io.TextIOWrapper(raw, encoding="cp1252", errors="strict")
    monkeypatch.setattr(sys, "stdout", console)
    assert main(["--sims", "50", "--seed", str(SEED)]) == 0
    console.flush()
    assert console.encoding == "utf-8"
    assert "fixture rates: mean abs % error" in raw.getvalue().decode("utf-8")


# --- the gate on synthetic tables --------------------------------------------------------------

SE = 0.04  # a typical 6,000-sim standard error of a player's mean (T6b sweep: 0.029-0.055)


def _rows(kind: str, metric: str, items: list[tuple[str, float, float, float | None]]) -> list:
    return [
        {
            "item": item,
            "kind": kind,
            "metric": metric,
            "model": model,
            "reference": ref,
            "diff": model - ref,
            "pct_error": (model - ref) / ref if ref else None,
            "mc_se": se,
        }
        for item, model, ref, se in items
    ]


def synthetic_table(
    fixture_model: float = 1.52,
    player_models: tuple[float, ...] = (4.1, 3.9, 4.0),
    xi_model: float = 57.0,
) -> pl.DataFrame:
    """2 fixture sides (ref 1.50), 3 players (ref mean 4.0, haul 10 %, blank 50 %), the XI."""
    rows = _rows("fixture", "goals_for_rate", [("AAA (H)", fixture_model, 1.50, None)])
    rows += _rows("fixture", "goals_for_rate", [("BBB (A)", 1.00, 1.00, None)])
    for i, m in enumerate(player_models):
        name = f"P{i}"
        rows += _rows("player", "mean", [(name, m, 4.0, SE)])
        rows += _rows("player", "haul_pct", [(name, 0.10, 0.10, 0.004)])
        rows += _rows("player", "blank_pct", [(name, 0.50, 0.50, 0.006)])
    rows += _rows("xi", "xi_mean", [("XI", xi_model, 57.7, None)])
    rows += _rows("xi", "xi_xpts", [("XI", 40.0, 57.7, None)])  # not gated
    return pl.DataFrame(rows, schema=TABLE_SCHEMA)


def test_gate_passes_within_every_tolerance():
    verdict = gate_verdict(synthetic_table())
    assert verdict.passed and verdict.reasons == ()
    assert verdict.lines()[0] == "GATE: PASS"
    assert len(verdict.notes) == 2  # haul / blank, never gating
    assert all("0/3 outside" in n for n in verdict.notes)


def test_gate_fails_on_one_fixture_side_beyond_5_percent():
    ok = gate_verdict(synthetic_table(fixture_model=1.50 * 1.049))
    assert ok.passed
    verdict = gate_verdict(synthetic_table(fixture_model=1.50 * 1.051))
    assert not verdict.passed
    assert len(verdict.reasons) == 1 and verdict.reasons[0].startswith("fixture AAA (H): +5.10 %")


def test_gate_fails_on_mean_abs_error_over_5_percent():
    # each player inside its cap (5 % + (2 sqrt2 x 0.04 + 0.005) / 4 = 7.95 %), average 6 %
    verdict = gate_verdict(synthetic_table(player_models=(4.24, 3.76, 4.24)))
    assert not verdict.passed
    assert verdict.reasons == ("player means: mean abs % error 6.00 % (limit 5 %)",)


def test_gate_fails_on_one_player_beyond_noise_cap():
    cap = player_cap(4.0, SE)
    assert cap == pytest.approx(0.05 + (2 * 2**0.5 * SE + 0.005) / 4.0)
    inside = gate_verdict(synthetic_table(player_models=(4.0 * (1 - cap + 1e-4), 4.0, 4.0)))
    assert inside.passed  # beyond 5 % but explained by noise; average 2.6 %
    verdict = gate_verdict(synthetic_table(player_models=(4.0 * (1 - cap - 1e-3), 4.0, 4.0)))
    assert not verdict.passed
    assert len(verdict.reasons) == 1 and verdict.reasons[0].startswith("P0 mean: 3.68 v 4.00")


def test_gate_fails_on_xi_beyond_5_percent():
    assert gate_verdict(synthetic_table(xi_model=57.7 * 0.951)).passed
    verdict = gate_verdict(synthetic_table(xi_model=57.7 * 0.949))
    assert not verdict.passed
    assert len(verdict.reasons) == 1 and verdict.reasons[0].startswith("XI: 54.76 v 57.7")


def test_gate_fails_below_6000_sims_and_on_missing_values():
    verdict = gate_verdict(synthetic_table(), n_sims=GATE_MIN_SIMS - 1)
    assert verdict.reasons == (f"{GATE_MIN_SIMS - 1} sims: the gate is defined at >= 6000",)
    table = synthetic_table().with_columns(
        pl.when(pl.col("item") == "P1").then(None).otherwise(pl.col("model")).alias("model")
    )
    reasons = gate_verdict(table).reasons
    assert "P1 mean: no model value" in reasons and not gate_verdict(table).passed


def test_haul_and_blank_are_notes_not_gates():
    table = (
        synthetic_table()
        .with_columns(
            pl.when(pl.col("metric") == "blank_pct")
            .then(pl.col("model") + 0.20)
            .otherwise(pl.col("model"))
            .alias("model")
        )
        .with_columns((pl.col("model") - pl.col("reference")).alias("diff"))
    )
    verdict = gate_verdict(table)
    assert verdict.passed
    assert any(n.startswith("blank_pct") and "3/3 outside" in n for n in verdict.notes)


# --- the reference run (6,000 sims) ------------------------------------------------------------


@pytest.fixture(scope="module")
def full_table() -> pl.DataFrame:
    # n_sims default = 6,000; bonus.scale 0 through the repro profile, not the champion params
    table, _ = reference_check(DEFAULT_SILVER, seed=SEED, profile=REPRO_OVERRIDES)
    return table


@pytest.mark.slow
def test_reference_run_6000_sims(full_table):
    assert full_table.height == 20 + 15 * len(PLAYER_METRICS) + len(XI_METRICS)
    assert full_table.filter(pl.col("kind") == "fixture")["pct_error"].abs().max() <= TOL
    xi = full_table.filter((pl.col("kind") == "xi") & (pl.col("metric") == "xi_mean"))
    assert xi["model"].item() > 0


MISSES = (
    "Barnes mean -10.0 % (cap 7.6 %) and Rogers mean -10.0 % (cap 7.7 %) at seed 13 x 6,000 "
    "sims: the gap is >= 5 standard errors of (model - reference) and about 4 beyond the 5 % "
    "target (cap allows 2): input differences, not noise (T6b report; T6c recheck)"
)


@pytest.mark.slow
@pytest.mark.xfail(strict=True, reason=MISSES)
def test_reference_run_passes_the_gate(full_table):
    assert gate_verdict(full_table).passed


@pytest.mark.slow
def test_reference_run_fails_only_on_barnes_and_rogers(full_table):
    """Pins the current verdict: any new miss (or a fix) shows up here, not silently."""
    reasons = gate_verdict(full_table).reasons
    assert [r.split(" mean:")[0] for r in reasons] == ["Barnes", "Rogers"]
    means = full_table.filter((pl.col("kind") == "player") & (pl.col("metric") == "mean"))
    assert means["pct_error"].abs().mean() <= TOL  # the average check passes (4.01 %)


def test_default_paths_exist():
    assert Path(DEFAULT_SILVER).is_dir()
    assert Path(DEFAULT_REFERENCE).is_file()
