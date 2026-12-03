"""GW13 reproduction harness (T5): offline on the checked-in extract, seeded.

The extract `tests/fixtures/gw13/` is written by `tests/fixtures/make_gw13_extract.py` from live
silver; on it the harness reproduces the live-silver table exactly (T5 report). The player-mean
5 % check is `xfail(strict=False)` until the owner sets the tolerance (docs/tasks/phase-2.md).
"""

from __future__ import annotations

import copy
import re
from pathlib import Path

import polars as pl
import pytest

from fpl_intel.models.config import load_params, load_rules
from fpl_intel.models.reference_check import (
    DEFAULT_REFERENCE,
    DEFAULT_SILVER,
    PLAYER_METRICS,
    TABLE_SCHEMA,
    XI_METRICS,
    apply_override,
    load_reference,
    main,
    parse_override,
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
    table, _ = reference_check(DEFAULT_SILVER, seed=SEED, n_sims=FAST_SIMS)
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
    assert total < 2_000_000
    names = {f.name for f in files}
    for t in ("teams", "team_gw", "fixtures", "players", "player_gw", "prices_daily", "gameweeks"):
        assert f"{t}.parquet" in names
    assert {"my_squad.parquet", "game_config.json", "_extract.json"} <= names


def test_extract_holds_every_reference_player_and_the_squad(reference):
    players = pl.read_parquet(DEFAULT_SILVER / "players.parquet")["player_id"].to_list()
    snapshot = pl.read_parquet(DEFAULT_SILVER / "prices_daily.parquet")
    assert snapshot["snapshot_date"].n_unique() == 1
    squad = pl.read_parquet(DEFAULT_SILVER / "my_squad.parquet")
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


def test_bonus_override_is_in_memory_only():
    params_text = (REPO_ROOT / "config" / "params.yaml").read_text(encoding="utf-8")
    # champion params have bonus.scale 0 (T6b); the what-if adds full bonus back in memory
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
    assert "fixture rates: mean abs % error" in out


@pytest.mark.xfail(strict=False, reason="tolerance pending owner decision, docs/tasks/phase-2.md")
def test_player_means_within_5_percent(fast_table):
    err = fast_table.filter((pl.col("kind") == "player") & (pl.col("metric") == "mean"))
    assert err["pct_error"].abs().max() <= TOL


# --- the reference run (6,000 sims) ------------------------------------------------------------


@pytest.fixture(scope="module")
def full_table() -> pl.DataFrame:
    table, _ = reference_check(DEFAULT_SILVER, seed=SEED)  # n_sims default = 6,000
    return table


@pytest.mark.slow
def test_reference_run_6000_sims(full_table):
    assert full_table.height == 20 + 15 * len(PLAYER_METRICS) + len(XI_METRICS)
    assert full_table.filter(pl.col("kind") == "fixture")["pct_error"].abs().max() <= TOL
    xi = full_table.filter((pl.col("kind") == "xi") & (pl.col("metric") == "xi_mean"))
    assert xi["model"].item() > 0


@pytest.mark.slow
@pytest.mark.xfail(strict=False, reason="tolerance pending owner decision, docs/tasks/phase-2.md")
def test_reference_run_player_means_within_5_percent(full_table):
    err = full_table.filter((pl.col("kind") == "player") & (pl.col("metric") == "mean"))
    assert err["pct_error"].abs().max() <= TOL


def test_default_paths_exist():
    assert Path(DEFAULT_SILVER).is_dir()
    assert Path(DEFAULT_REFERENCE).is_file()
