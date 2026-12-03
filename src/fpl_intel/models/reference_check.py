"""GW13 reproduction harness (T5, docs/tasks/phase-2.md; gate: docs/phases.md Phase 2).

Runs the existing model in memory on a silver directory (default: the checked-in extract
`tests/fixtures/gw13/`, as of GW12) and compares it with the chat model's reference numbers
(`tests/fixtures/reference/gw13.yaml`, a copy of `docs/reference/gw13.md`):

- ``fixture``: GW13 goal rate per side (20 rows), `gold.fixture_rates.goals_for_rate`;
- ``player``: mean / haul_pct / blank_pct of each reference player (`gold.sim_player`, GW13 row);
- ``xi``: team 312597's GW13 XI expected points (`SquadGW.mean` with autosubs, the no-autosubs
  mean, and the deterministic XI xpts + captain), each against the reference 57.7.

Steps are the pipeline's, without writing gold: the two scoring checks
(`scoring.check_game_config` against the extract's `game_config.json` when present,
`scoring.check_history` on `player_gw` up to `as_of_gw`), `player_points.projections`, then
`montecarlo.simulate_players` + `summary.summarise` (as `sim.pipeline.sim_players`) and
`squad.simulate_squad` (as `sim.pipeline.sim_squad`). Keyed streams make the draws equal to a gold
run with the same seed and n_sims.

`pct_error = (model - reference) / reference` as a fraction (null when the reference is 0);
`diff = model - reference`. **Report only:** the harness never tunes or writes params. A
`params_override` (``{"bonus.scale": 0.25}``, existing keys only) is applied to an in-memory
copy for what-if reporting.

CLI::

    python -m fpl_intel.models.reference_check [--silver PATH] [--sims N] [--seed S]
        [--set key=value ...]
"""

from __future__ import annotations

import argparse
import copy
import json
import sys
import time
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import polars as pl
import yaml

from fpl_intel.models import player_points
from fpl_intel.models.config import load_params, load_rules
from fpl_intel.models.scoring import check_game_config, check_history, load_scoring
from fpl_intel.paths import REPO_ROOT, load_team_config
from fpl_intel.sim.montecarlo import PlayerSim, sim_config, simulate_players
from fpl_intel.sim.pipeline import club_games_played
from fpl_intel.sim.squad import Formation, SquadGW, simulate_squad
from fpl_intel.sim.summary import captain_multiplier, summarise

DEFAULT_SILVER = REPO_ROOT / "tests" / "fixtures" / "gw13"
DEFAULT_REFERENCE = REPO_ROOT / "tests" / "fixtures" / "reference" / "gw13.yaml"
DEFAULT_N_SIMS = 6000  # the reference's "6,000 runs"
GAME_CONFIG_FILE = "game_config.json"
TOLERANCE = 0.05  # "within ~5 %" (docs/phases.md); per-player vs average pending the owner

TABLE_SCHEMA: dict[str, pl.DataType] = {
    "item": pl.Utf8,
    "kind": pl.Utf8,
    "metric": pl.Utf8,
    "model": pl.Float64,
    "reference": pl.Float64,
    "diff": pl.Float64,
    "pct_error": pl.Float64,
}
PLAYER_METRICS = ("mean", "haul_pct", "blank_pct")
XI_METRICS = ("xi_mean", "xi_mean_no_autosubs", "xi_xpts")


# --- inputs ----------------------------------------------------------------------------------


def load_reference(path: Path = DEFAULT_REFERENCE) -> dict[str, Any]:
    """The machine-readable reference (`tests/fixtures/reference/gw13.yaml`)."""
    return yaml.safe_load(Path(path).read_text(encoding="utf-8"))


def load_silver_dir(path: Path) -> dict[str, pl.DataFrame]:
    """Every `*.parquet` table of a silver directory (read-only)."""
    path = Path(path)
    tables = {p.stem: pl.read_parquet(p) for p in sorted(path.glob("*.parquet"))}
    if not tables:
        raise FileNotFoundError(f"no silver parquet tables in {path}")
    return tables


def load_game_config(path: Path) -> dict[str, Any] | None:
    """`game_config.scoring` stored beside the extract (None when the file is absent)."""
    f = Path(path) / GAME_CONFIG_FILE
    if not f.is_file():
        return None
    return json.loads(f.read_text(encoding="utf-8"))["scoring"]


def parse_override(items: Sequence[str]) -> dict[str, Any]:
    """`["bonus.scale=0.25"]` -> `{"bonus.scale": 0.25}` (values parsed as YAML scalars)."""
    out: dict[str, Any] = {}
    for item in items:
        key, sep, raw = item.partition("=")
        if not sep or not key.strip():
            raise ValueError(f"--set expects key=value, got {item!r}")
        out[key.strip()] = yaml.safe_load(raw)
    return out


def apply_override(params: Mapping[str, Any], override: Mapping[str, Any] | None) -> dict:
    """A deep copy of `params` with dotted keys replaced; an unknown key raises (typo guard)."""
    out = copy.deepcopy(dict(params))
    for dotted, value in (override or {}).items():
        node: Any = out
        parts = dotted.split(".")
        for part in parts[:-1]:
            if not isinstance(node, dict) or part not in node:
                raise KeyError(f"params has no key '{dotted}'")
            node = node[part]
        if not isinstance(node, dict) or parts[-1] not in node:
            raise KeyError(f"params has no key '{dotted}'")
        node[parts[-1]] = value
    return out


# --- the model run ---------------------------------------------------------------------------


@dataclass(frozen=True)
class ModelRun:
    """What the comparison needs from one in-memory projection + simulation."""

    fixture_rates: pl.DataFrame  # gold.fixture_rates columns for target_gw
    projections: pl.DataFrame  # gold.projections columns for target_gw
    sim_player: pl.DataFrame  # gold.sim_player columns (single-GW rows)
    squad_gw: SquadGW | None  # target GW of the hold plan (None: no squad in silver)
    checked_matches: int  # finished player-matches rebuilt by the scoring check
    seconds: float  # wall time of projection + simulation


def run_model(
    silver: Mapping[str, pl.DataFrame],
    params: Mapping[str, Any],
    rules: Mapping[str, Any],
    *,
    as_of_gw: int,
    target_gw: int,
    n_sims: int,
    seed: int,
    team_id: int | None = None,
    game_config: Mapping[str, Any] | None = None,
) -> ModelRun:
    """Scoring checks, projections and simulations for one GW (`target_gw`), in memory."""
    started = time.perf_counter()
    if game_config is not None:
        check_game_config(game_config, rules)
    history = silver["player_gw"].filter(pl.col("gw") <= as_of_gw)
    checked = check_history(history, silver["players"], load_scoring(rules, params))

    res = player_points.projections(
        silver, as_of_gw, target_gw, target_gw, params=params, rules=rules
    )
    cfg = sim_config(n_sims, seed, res.assist_rate, rules, params)
    sims: list[PlayerSim] = list(
        simulate_players(res.frame, res.fixture_rates, club_games_played(res.strength), cfg)
    )
    sim_params = params["sim"]
    sim_player, _ = summarise(
        sims,
        target_gw,
        target_gw,
        cfg.n_sims,
        int(sim_params["haul_min_pts"]),
        int(sim_params["blank_max_pts"]),
        captain_mult=captain_multiplier(rules),
    )

    squad_gw = None
    if team_id is not None and "my_squad" in silver:
        squad = silver["my_squad"].filter(pl.col("team_id") == team_id)
        if squad.height:
            ids = set(squad["player_id"].to_list())
            result = simulate_squad(
                squad.select("player_id", "position"),
                res.frame.select("player_id", "gw", "xpts"),
                [s for s in sims if s.player_id in ids],
                target_gw,
                target_gw,
                cfg.n_sims,
                Formation.from_rules(rules),
            )
            squad_gw = result.gws[0]
    return ModelRun(
        fixture_rates=res.fixture_rates,
        projections=res.frame,
        sim_player=sim_player,
        squad_gw=squad_gw,
        checked_matches=checked,
        seconds=time.perf_counter() - started,
    )


# --- the comparison --------------------------------------------------------------------------


def _row(item: str, kind: str, metric: str, model: float | None, ref: float) -> dict:
    diff = None if model is None else model - ref
    pct = None if model is None or ref == 0 else diff / ref
    return {
        "item": item,
        "kind": kind,
        "metric": metric,
        "model": model,
        "reference": float(ref),
        "diff": diff,
        "pct_error": pct,
    }


def compare(run: ModelRun, reference: Mapping[str, Any], teams: pl.DataFrame) -> pl.DataFrame:
    """Model vs reference rows (`TABLE_SCHEMA`), in reference order: fixtures, players, XI.

    A reference item the model has no number for (e.g. a player without a projection) keeps its
    row with a null model value, so a missing player is visible rather than dropped.
    """
    club_id = dict(zip(teams["short_name"].to_list(), teams["team_id"].to_list(), strict=True))
    rates = {
        int(r["club_id"]): float(r["goals_for_rate"])
        for r in run.fixture_rates.filter(pl.col("gw") == reference["target_gw"]).iter_rows(
            named=True
        )
    }
    rows: list[dict] = []
    for fx in reference["fixtures"]:
        for side, opp, venue in (("home", "away", "H"), ("away", "home", "A")):
            club = fx[side]
            rows.append(
                _row(
                    f"{club} ({venue}) v {fx[opp]}",
                    "fixture",
                    "goals_for_rate",
                    rates.get(club_id[club]),
                    fx[f"{side}_rate"],
                )
            )

    stats = {int(r["player_id"]): r for r in run.sim_player.iter_rows(named=True)}
    for p in reference["players"]:
        got = stats.get(int(p["player_id"]))
        for metric in PLAYER_METRICS:
            model = None if got is None else float(got[metric])
            rows.append(_row(str(p["name"]), "player", metric, model, p[metric]))

    xi_ref = reference["xi"]["xi_mean_ref"]
    item = f"team {reference['team_id']} XI GW{reference['target_gw']}"
    gw = run.squad_gw
    if gw is None:
        values: dict[str, float | None] = dict.fromkeys(XI_METRICS)
    else:
        lu = gw.lineup
        values = {
            "xi_mean": gw.mean,
            "xi_mean_no_autosubs": gw.mean_no_autosubs,
            "xi_xpts": float(gw.xpts[list(lu.xi)].sum() + gw.xpts[lu.captain]),
        }
    for metric in XI_METRICS:
        rows.append(_row(item, "xi", metric, values[metric], xi_ref))
    return pl.DataFrame(rows, schema=TABLE_SCHEMA)


def reference_check(
    silver: Mapping[str, pl.DataFrame] | Path | str = DEFAULT_SILVER,
    params: Mapping[str, Any] | None = None,
    rules: Mapping[str, Any] | None = None,
    seed: int | None = None,
    n_sims: int = DEFAULT_N_SIMS,
    params_override: Mapping[str, Any] | None = None,
    reference: Mapping[str, Any] | None = None,
    game_config: Mapping[str, Any] | None = None,
) -> tuple[pl.DataFrame, ModelRun]:
    """(model-vs-reference table, the model run) for the reference's target GW.

    `silver`: a table mapping or a directory (its `game_config.json`, if any, feeds the
    game-config check unless `game_config` is given). `params` / `rules` default to the champion
    files; `seed` to `config/team.yaml: sim.seed`. `params_override` is applied in memory only.
    """
    if isinstance(silver, str | Path):
        game_config = game_config if game_config is not None else load_game_config(Path(silver))
        silver = load_silver_dir(Path(silver))
    reference = load_reference() if reference is None else reference
    params = apply_override(load_params() if params is None else params, params_override)
    rules = load_rules() if rules is None else rules
    seed = int(load_team_config()["sim"]["seed"]) if seed is None else seed
    run = run_model(
        silver,
        params,
        rules,
        as_of_gw=int(reference["as_of_gw"]),
        target_gw=int(reference["target_gw"]),
        n_sims=n_sims,
        seed=seed,
        team_id=int(reference["team_id"]),
        game_config=game_config,
    )
    return compare(run, reference, silver["teams"]), run


# --- report ----------------------------------------------------------------------------------


def summary_lines(table: pl.DataFrame, tolerance: float = TOLERANCE) -> list[str]:
    """Mean abs % error and count within `tolerance` for fixture rates, player means and the XI."""
    groups = (
        ("fixture rates", (pl.col("kind") == "fixture")),
        ("player means", (pl.col("kind") == "player") & (pl.col("metric") == "mean")),
        ("XI mean", (pl.col("kind") == "xi") & (pl.col("metric") == "xi_mean")),
    )
    lines = []
    for label, cond in groups:
        err = table.filter(cond)["pct_error"]
        n, valid = err.len(), err.drop_nulls().abs()
        if valid.len() == 0:
            lines.append(f"{label}: no model values ({n} reference items)")
            continue
        within = int((valid <= tolerance).sum())
        lines.append(
            f"{label}: mean abs % error {100 * valid.mean():.2f} %, max {100 * valid.max():.2f} %, "
            f"{within}/{n} within {100 * tolerance:.0f} %"
        )
    for metric in ("haul_pct", "blank_pct"):
        d = table.filter((pl.col("kind") == "player") & (pl.col("metric") == metric))["diff"]
        d = d.drop_nulls().abs()
        if d.len():
            lines.append(f"player {metric}: mean abs diff {100 * d.mean():.1f} pp")
    return lines


def format_table(table: pl.DataFrame) -> str:
    """Plain-text table (percent columns as %) for the console."""
    header = (
        f"{'kind':<8} {'item':<26} {'metric':<20} {'model':>8} {'ref':>8} {'diff':>8} {'%err':>8}"
    )
    out = [header, "-" * len(header)]

    def num(v: float | None, pct: bool = False) -> str:
        if v is None:
            return "-"
        return f"{100 * v:.1f}" if pct else f"{v:.3f}"

    for r in table.iter_rows(named=True):
        pct = r["metric"].endswith("_pct")
        out.append(
            f"{r['kind']:<8} {r['item']:<26} {r['metric']:<20} {num(r['model'], pct):>8} "
            f"{num(r['reference'], pct):>8} {num(r['diff'], pct):>8} "
            f"{num(r['pct_error'], True) if r['pct_error'] is not None else '-':>8}"
        )
    return "\n".join(out)


def main(argv: Sequence[str] | None = None) -> int:
    ap = argparse.ArgumentParser(
        prog="python -m fpl_intel.models.reference_check",
        description="GW13 model vs reference table (report only; params are never written).",
    )
    ap.add_argument("--silver", type=Path, default=DEFAULT_SILVER, help="silver directory")
    ap.add_argument("--reference", type=Path, default=DEFAULT_REFERENCE)
    ap.add_argument("--sims", type=int, default=DEFAULT_N_SIMS, help="simulations")
    ap.add_argument("--seed", type=int, default=None, help="default: config/team.yaml sim.seed")
    ap.add_argument(
        "--set",
        dest="overrides",
        action="append",
        default=[],
        metavar="KEY=VALUE",
        help="in-memory params override for what-if reporting, e.g. bonus.scale=0.25",
    )
    args = ap.parse_args(argv)
    override = parse_override(args.overrides)
    table, run = reference_check(
        args.silver,
        seed=args.seed,
        n_sims=args.sims,
        params_override=override,
        reference=load_reference(args.reference),
    )
    seed = args.seed if args.seed is not None else load_team_config()["sim"]["seed"]
    with pl.Config(tbl_rows=-1):
        print(format_table(table))
    print()
    print(
        f"silver {args.silver} | n_sims {args.sims} | seed {seed} | "
        f"override {override or 'none (champion params)'} | "
        f"{run.checked_matches} player-matches pass the scoring check | {run.seconds:.1f} s"
    )
    for line in summary_lines(table):
        print(line)
    return 0


if __name__ == "__main__":
    sys.exit(main())
