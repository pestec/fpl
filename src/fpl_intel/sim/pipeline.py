"""Gold steps of the simulator (registry: `transform/gold/registry.py`).

- `sim_players(run)`: projection run, after `project`. Reads the run's own `projections`,
  `fixture_rates` and `team_strength` and writes `gold.sim_player` and the player/captain rows of
  `gold.sim_hist`.
- `sim_squad(run)`: decision run (one per FPL entry) linked to a complete projection run. Squad =
  silver `my_squad` for `run.team_id`; per-player draws are regenerated with
  `simulate_players(..., player_ids=squad)` from the projection run's tables and seed. Keyed
  streams make them the very draws behind that run's `gold.sim_player`. Writes `gold.sim_squad`
  (plan `hold`) and the squad rows of `gold.sim_hist` (see `fpl_intel.sim.squad`).

**Reading the run's own tables.** `read_gold` only serves complete runs, and `sim_players` runs
inside the still-open projection run, so the inputs are read from the partitions the run has
staged (`RunContext._tables`, table -> staged parquet path). There is no public accessor yet; see
`staged_table`. Open follow-up for T3: a public `RunContext.read(table)`.

**Assist rate.** Measured from silver `player_gw` / `team_gw` up to the run's `as_of_gw` with
`models.player_points.attack.assist_rate`, the function the projections' `exp_assists` use, so the
simulated assist mean matches the projection (no separate param).
"""

from __future__ import annotations

import logging
import time

import numpy as np
import polars as pl

from fpl_intel.models.player_points.attack import assist_rate
from fpl_intel.paths import silver_dir
from fpl_intel.sim.montecarlo import MODEL_VERSION, PlayerSim, sim_config, simulate_players
from fpl_intel.sim.squad import Formation, SquadSim, simulate_squad, summarise_squad
from fpl_intel.sim.summary import captain_multiplier, hist_totals_ok, integer_points, summarise
from fpl_intel.transform.gold import provenance
from fpl_intel.transform.gold.runs import GoldError, RunContext, read_gold, read_runs

log = logging.getLogger("fpl_intel.sim")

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
    rules = provenance.load_rules()
    cfg = sim_config(
        run.n_sims,
        run.seed,
        silver_assist_rate(run.as_of_gw),
        rules,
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
        sims,
        run.gw_from,
        run.gw_to,
        cfg.n_sims,
        run.haul_min_pts,
        run.blank_max_pts,
        captain_mult=captain_multiplier(rules),
    )
    if not hist_totals_ok(sim_hist, cfg.n_sims):
        raise GoldError(f"sim_hist counts do not sum to n_sims={cfg.n_sims}")
    run.write("sim_player", sim_player)
    run.write("sim_hist", sim_hist)


def read_squad(team_id: int) -> pl.DataFrame:
    """Silver `my_squad` rows of one FPL entry."""
    path = silver_dir() / "my_squad.parquet"
    if not path.exists():
        raise GoldError(f"silver my_squad not found: {path} (run `make build` first)")
    squad = pl.read_parquet(path).filter(pl.col("team_id") == team_id)
    if squad.height == 0:
        raise GoldError(f"silver my_squad has no squad for team {team_id}")
    return squad


def projection_run_row(run: RunContext) -> dict:
    """The `gold.runs` row of the decision run's projection run (complete, with matching sims)."""
    rows = read_runs().filter(pl.col("run_id") == run.projection_run_id)
    if rows.height == 0:
        raise GoldError(f"projection run {run.projection_run_id} not found")
    row = rows.row(0, named=True)
    if row["status"] != "complete" or row["run_kind"] != "projection":
        raise GoldError(f"run {run.projection_run_id} is not a complete projection run")
    if row["n_sims"] < 1:
        raise GoldError(f"projection run {run.projection_run_id} has no sims (n_sims = 0)")
    if (row["n_sims"], row["seed"]) != (run.n_sims, run.seed):
        raise GoldError(
            f"decision run n_sims/seed {run.n_sims}/{run.seed} differ from projection run "
            f"{run.projection_run_id} ({row['n_sims']}/{row['seed']}): the draws would not match"
        )
    if not row["gw_from"] <= run.gw_from <= run.gw_to <= row["gw_to"]:
        raise GoldError(
            f"decision horizon GW{run.gw_from}-{run.gw_to} is outside the projection run's "
            f"GW{row['gw_from']}-{row['gw_to']}"
        )
    return row


def squad_player_sims(
    projection_run_id: str,
    player_ids: list[int],
    gw_from: int,
    gw_to: int,
    n_sims: int,
    seed: int,
) -> tuple[list[PlayerSim], pl.DataFrame]:
    """Regenerate the squad players' draws from a complete projection run's tables.

    Same inputs, window filter, config and keyed streams as `sim_players`, so every array equals
    the one behind that run's `gold.sim_player`. Returns (sims, the window's projection rows).
    """
    runs = read_runs().filter(pl.col("run_id") == projection_run_id)
    as_of_gw = int(runs["as_of_gw"][0])
    projections = read_gold("projections", run_id=projection_run_id)
    rates = read_gold("fixture_rates", run_id=projection_run_id)
    strength = read_gold("team_strength", run_id=projection_run_id)
    cfg = sim_config(
        n_sims,
        seed,
        silver_assist_rate(as_of_gw),
        provenance.load_rules(),
        provenance.load_params(),
    )
    in_window = (pl.col("gw") >= gw_from) & (pl.col("gw") <= gw_to)
    proj = projections.filter(in_window)
    sims = list(
        simulate_players(
            proj, rates.filter(in_window), club_games_played(strength), cfg, player_ids
        )
    )
    return sims, proj


def player_names() -> dict[int, str]:
    """`player_id -> web_name` from silver `players` (for the log only; empty if unavailable)."""
    path = silver_dir() / "players.parquet"
    if not path.exists():
        return {}
    df = pl.read_parquet(path)
    if "web_name" not in df.columns:
        return {}
    return dict(zip(df["player_id"].to_list(), df["web_name"].to_list(), strict=True))


def log_first_gw(result: SquadSim, team_id: int, names: dict[int, str]) -> None:
    """The first GW's XI, armband and XI means with / without autosubs (T5 compares with ~58)."""
    gw = result.gws[0]
    lu = gw.lineup

    def name(i: int) -> str:
        pid = gw.player_ids[i]
        return f"{names.get(pid, pid)}({pid}) {gw.xpts[i]:.2f}"

    q = np.quantile(integer_points(gw.points), (0.10, 0.90), method="inverted_cdf")
    log.info(
        "team %s GW%d XI: %s | bench: %s | captain %s | vice %s",
        team_id,
        gw.gw,
        ", ".join(name(i) for i in lu.xi),
        ", ".join(name(i) for i in lu.bench),
        name(lu.captain),
        name(lu.vice),
    )
    log.info(
        "team %s GW%d XI mean %.2f with autosubs, %.2f without; xpts XI + captain %.2f; "
        "p10 %d, p90 %d",
        team_id,
        gw.gw,
        gw.points.mean(),
        gw.points_no_autosubs.mean(),
        float(gw.xpts[list(lu.xi)].sum() + gw.xpts[lu.captain]),
        int(q[0]),
        int(q[1]),
    )


def sim_squad(run: RunContext) -> SquadSim:
    """Hold plan of `run.team_id` over the horizon: writes `sim_squad` and squad `sim_hist`."""
    if run.kind != "decision":
        raise GoldError(f"sim_squad runs in a decision run, not a {run.kind} run")
    started = time.perf_counter()
    projection_run_row(run)
    squad = read_squad(run.team_id)
    ids = sorted(int(p) for p in squad["player_id"])
    sims, proj = squad_player_sims(
        run.projection_run_id, ids, run.gw_from, run.gw_to, run.n_sims, run.seed
    )
    result = simulate_squad(
        squad.select("player_id", "position"),
        proj.select("player_id", "gw", "xpts"),
        sims,
        run.gw_from,
        run.gw_to,
        run.n_sims,
        Formation.from_rules(provenance.load_rules()),
    )
    squad_rows, hist_rows = summarise_squad(result, run.team_id, run.n_sims)
    if not hist_totals_ok(hist_rows, run.n_sims):
        raise GoldError(f"squad sim_hist counts do not sum to n_sims={run.n_sims}")
    run.write("sim_squad", squad_rows)
    run.write("sim_hist", hist_rows)
    log_first_gw(result, run.team_id, player_names())
    log.info(
        "team %s: squad of %d (picks GW%s), %d sims, GW%d-%d in %.1fs",
        run.team_id,
        squad.height,
        squad["gw"].max(),
        run.n_sims,
        run.gw_from,
        run.gw_to,
        time.perf_counter() - started,
    )
    return result
