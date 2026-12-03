"""Gold steps of the simulator (registry: `transform/gold/registry.py`).

- `sim_players(run)`: projection run, after `project`. Reads the run's own `projections`,
  `fixture_rates` and `team_strength` and writes `gold.sim_player` and the player/captain rows of
  `gold.sim_hist`.
- `sim_squad(run)`: decision run (phase 2 T4b).

**Reading the run's own tables.** `read_gold` only serves complete runs, and `sim_players` runs
inside the still-open projection run, so the inputs are read from the partitions the run has
staged (`RunContext._tables`, table -> staged parquet path). There is no public accessor yet; see
`staged_table`. Open follow-up for T3: a public `RunContext.read(table)`.

**Assist rate.** Measured from silver `player_gw` / `team_gw` up to the run's `as_of_gw` with
`models.player_points.attack.assist_rate`, the function the projections' `exp_assists` use, so the
simulated assist mean matches the projection (no separate param).
"""

from __future__ import annotations

import polars as pl

from fpl_intel.models.player_points.attack import assist_rate
from fpl_intel.paths import silver_dir
from fpl_intel.sim.montecarlo import MODEL_VERSION, sim_config, simulate_players
from fpl_intel.sim.summary import hist_totals_ok, summarise
from fpl_intel.transform.gold import provenance
from fpl_intel.transform.gold.runs import GoldError, RunContext

MODEL_VERSIONS = {"sim": MODEL_VERSION}


def staged_table(run: RunContext, table: str) -> pl.DataFrame:
    """A table this (running) run has already written, read from its staging file."""
    staged = getattr(run, "_tables", {}).get(table)
    if staged is None:
        raise GoldError(f"gold.{table} has not been written in run {run.run_id} yet")
    return pl.read_parquet(staged)


def silver_assist_rate(as_of_gw: int) -> float:
    """League assists / team goals up to `as_of_gw` from the silver `player_gw` and `team_gw`."""
    tables = {}
    for name in ("player_gw", "team_gw"):
        path = silver_dir() / f"{name}.parquet"
        if not path.exists():
            raise GoldError(f"silver {name} not found: {path} (run `make build` first)")
        tables[name] = pl.read_parquet(path)
    return assist_rate(tables["player_gw"], tables["team_gw"], as_of_gw)


def club_games_played(team_strength: pl.DataFrame) -> dict[int, int]:
    """League games each club played up to the run's as_of_gw (`team_strength.matches_season`)."""
    return dict(
        zip(
            team_strength["club_id"].to_list(),
            team_strength["matches_season"].to_list(),
            strict=True,
        )
    )


def sim_players(run: RunContext) -> None:
    """Simulate every projected player (n_sims, seed from the run) and write the summaries."""
    if run.kind != "projection":
        raise GoldError(f"sim_players runs in a projection run, not a {run.kind} run")
    if run.n_sims < 1:
        raise GoldError(f"run {run.run_id} has n_sims = {run.n_sims}; nothing to simulate")
    projections = staged_table(run, "projections")
    rates = staged_table(run, "fixture_rates")
    strength = staged_table(run, "team_strength")
    cfg = sim_config(
        run.n_sims,
        run.seed,
        silver_assist_rate(run.as_of_gw),
        provenance.load_rules(),
        provenance.load_params(),
    )

    in_window = (pl.col("gw") >= run.gw_from) & (pl.col("gw") <= run.gw_to)
    sims = simulate_players(
        projections.filter(in_window),
        rates.filter(in_window),
        club_games_played(strength),
        cfg,
    )
    sim_player, sim_hist = summarise(
        sims, run.gw_from, run.gw_to, cfg.n_sims, run.haul_min_pts, run.blank_max_pts
    )
    if not hist_totals_ok(sim_hist, cfg.n_sims):
        raise GoldError(f"sim_hist counts do not sum to n_sims={cfg.n_sims}")
    run.write("sim_player", sim_player)
    run.write("sim_hist", sim_hist)


def sim_squad(run: RunContext) -> None:
    raise NotImplementedError("phase 2 T4b")
