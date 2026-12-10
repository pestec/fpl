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
`diff = model - reference`; `mc_se` = the Monte Carlo standard error of the model value (player
rows: per-sim points SD / sqrt(n_sims) for the mean, binomial for haul/blank; null for the
deterministic fixture rates and for the XI). The phase-2 gate is `gate_verdict` (see there).

**Repro profile** (`REPRO_OVERRIDES`, docs/decisions/0002-bonus-in-live-projections.md): the GW13
reference has no bonus in its means, so the reproduction runs the champion params with
``bonus.scale: 0`` applied in memory; live projections keep the champion's full bonus (params v2).
`reference_check(profile=None)` runs the params as given (the hold-out does, so each variant is
scored on its own bonus scale).

**Report only:** the harness never tunes or writes params. A `params_override`
(``{"bonus.scale": 0.25}``, existing keys only) is applied on top of the profile, to an in-memory
copy, for what-if reporting.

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

import numpy as np
import polars as pl
import yaml

from fpl_intel.models import player_points
from fpl_intel.models.config import load_params, load_rules
from fpl_intel.models.console import utf8_stdout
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
TOLERANCE = 0.05  # "within ~5 %" (docs/phases.md); the gate itself is `gate_verdict` below
# The GW13 reproduction profile (ADR 0002): the reference means carry no bonus. Applied in memory
# on top of the champion params by `reference_check` / `make repro`, never written to params.yaml.
REPRO_OVERRIDES: dict[str, Any] = {"bonus.scale": 0}

TABLE_SCHEMA: dict[str, pl.DataType] = {
    "item": pl.Utf8,
    "kind": pl.Utf8,
    "metric": pl.Utf8,
    "model": pl.Float64,
    "reference": pl.Float64,
    "diff": pl.Float64,
    "pct_error": pl.Float64,
    "mc_se": pl.Float64,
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
    mean_se: dict[int, float]  # player_id -> Monte Carlo standard error of the sim mean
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
    mean_se = {s.player_id: mc_standard_error(s) for s in sims}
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
    if team_id is not None and "entry_squad" in silver:
        squad = silver["entry_squad"].filter(pl.col("team_id") == team_id)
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
        mean_se=mean_se,
        checked_matches=checked,
        seconds=time.perf_counter() - started,
    )


def mc_standard_error(sim: PlayerSim) -> float:
    """Standard error of the simulated mean over the whole window: SD of the per-sim points
    (event points + expected bonus, as `summary.summarise`'s mean) / sqrt(n_sims). Draws are
    independent across sims, so this is the seed-to-seed SD of the mean."""
    total = sim.points.sum(axis=0).astype(np.float64)
    if sim.bonus is not None:
        total = total + sim.bonus.sum(axis=0)
    n = total.shape[0]
    return float(total.std(ddof=1) / np.sqrt(n)) if n > 1 else float("nan")


# --- the comparison --------------------------------------------------------------------------


def _row(
    item: str, kind: str, metric: str, model: float | None, ref: float, se: float | None = None
) -> dict:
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
        "mc_se": se,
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
        pid = int(p["player_id"])
        got = stats.get(pid)
        for metric in PLAYER_METRICS:
            model = se = None
            if got is not None:
                model = float(got[metric])
                if metric == "mean":
                    se = run.mean_se.get(pid)
                else:  # a share of sims: binomial standard error
                    se = float(np.sqrt(model * (1.0 - model) / int(got["n_sims"])))
            rows.append(_row(str(p["name"]), "player", metric, model, p[metric], se))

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
    profile: Mapping[str, Any] | None = REPRO_OVERRIDES,
) -> tuple[pl.DataFrame, ModelRun]:
    """(model-vs-reference table, the model run) for the reference's target GW.

    `silver`: a table mapping or a directory (its `game_config.json`, if any, feeds the
    game-config check unless `game_config` is given). `params` / `rules` default to the champion
    files; `seed` to `config/team.yaml: sim.seed`. `profile` (default `REPRO_OVERRIDES`, the
    GW13 reproduction definition; None = the params as given) and then `params_override` are
    applied to an in-memory copy only.
    """
    if isinstance(silver, str | Path):
        game_config = game_config if game_config is not None else load_game_config(Path(silver))
        silver = load_silver_dir(Path(silver))
    reference = load_reference() if reference is None else reference
    params = load_params() if params is None else params
    params = apply_override(apply_override(params, profile), params_override)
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


# --- the phase-2 gate ------------------------------------------------------------------------

FIXTURE_TOL = 0.05  # each fixture goal rate, relative (deterministic: no Monte Carlo noise)
PLAYER_MAPE_TOL = 0.05  # mean |% error| over the reference players' means
PLAYER_TARGET = 0.05  # per-player target before the Monte Carlo allowance
NOISE_Z = 2.0  # allowance in standard errors of the model-minus-reference difference
XI_TOL = 0.05  # team XI expected points (`xi_mean`), relative
GATE_MIN_SIMS = DEFAULT_N_SIMS  # the gate is defined at the reference's 6,000 runs
REF_ROUNDING_PP = 0.005  # reference haul/blank are whole percents: +/- 0.5 pp
REF_MEAN_ROUNDING = 0.005  # reference means are printed to 2 decimals: +/- 0.005 pts


@dataclass(frozen=True)
class GateVerdict:
    """`passed` and why: `reasons` lists every failed check, `notes` the non-gating ones."""

    passed: bool
    reasons: tuple[str, ...]
    notes: tuple[str, ...]

    def lines(self) -> list[str]:
        head = "GATE: PASS" if self.passed else "GATE: FAIL"
        return (
            [head] + [f"  fail: {r}" for r in self.reasons] + [f"  note: {n}" for n in self.notes]
        )


def player_cap(reference: float, mc_se: float) -> float:
    """Per-player limit on |% error| of the mean:
    `PLAYER_TARGET` + (`NOISE_Z` x sqrt(2) x se + `REF_MEAN_ROUNDING`) / |reference|.

    sqrt(2) x se is the standard error of (model - reference): the reference is itself a 6,000-run
    simulation of the same kind of per-sim points distribution, so its own Monte Carlo variance
    is taken equal to the model's and the two add. The rounding term is a hard bound (the
    reference is printed to 0.01 pts), so it is added, not combined in quadrature."""
    noise = NOISE_Z * np.sqrt(2.0) * mc_se + REF_MEAN_ROUNDING
    return float(PLAYER_TARGET + noise / abs(reference))


def gate_verdict(table: pl.DataFrame, *, n_sims: int = DEFAULT_N_SIMS) -> GateVerdict:
    """The phase-2 gate ("reproduce GW13 within ~5 %", docs/phases.md) on a `compare` table.

    Pass only if every check holds (all at >= `GATE_MIN_SIMS` sims):

    1. **Fixture rates**: every side within 5 % (`FIXTURE_TOL`). They are deterministic, so no
       allowance.
    2. **Player means, on average**: mean |% error| over the 15 players <= 5 %
       (`PLAYER_MAPE_TOL`), the phases.md target read as the average over the reference's
       players.
    3. **Player means, each**: |% error| <= `player_cap` =
       5 % + (2 x sqrt(2) x se + 0.005) / reference, with `se` the model mean's Monte Carlo
       standard error (the table's `mc_se`), sqrt(2) x se the standard error of
       (model - reference) when the reference's own 6,000-run noise is as large as ours, and
       0.005 pts the reference's rounding. This reads "within 5 % unless sampling noise and
       rounding can explain the excess": a player whose true error is exactly 5 % fails by noise
       alone with probability ~2.3 % (one-sided z = 2). The cap follows only from the 5 % target,
       the sampling noise and the rounding; it is not fitted to any player's error.
    4. **XI**: `xi_mean` within 5 % (`XI_TOL`) of the ~58 (57.7) reference. No allowance: the
       XI mean's seed SD is ~0.15 pts (0.3 %), negligible against 5 % (2.9 pts).

    Haul / blank % are **not gated**: phases.md gates the averages, and the reference prints
    them as whole percents, so a relative error near 0 % is meaningless (Raya haul 0 %, Egan
    1 %). They are reported in percentage points, with a note counting the players outside
    2 x sqrt(2) x binomial se + 0.5 pp (reference rounding), so a shape mismatch stays visible.

    Noise measured (T6b, params v1 = the repro profile, extract, 6,000 sims, seeds 13 and 1-4):
    the analytic `se` of a player's mean is 0.029-0.055 pts = 0.77-1.43 % of the reference, and the
    5-seed SD of the mean agrees (0.016-0.098 pts; a 5-sample SD is itself ~35 % uncertain). So
    the per-player cap is 7.3-9.2 % (Egan, the lowest mean, is the widest). Across the 5 seeds
    the 15-player mean |% error| is 3.91-4.22 % and the XI mean 56.61-56.96. The verdict is
    taken at the champion seed (`config/team.yaml`), so it is deterministic.
    """
    reasons: list[str] = []
    notes: list[str] = []
    if n_sims < GATE_MIN_SIMS:
        reasons.append(f"{n_sims} sims: the gate is defined at >= {GATE_MIN_SIMS}")

    missing = table.filter(pl.col("model").is_null())
    for r in missing.iter_rows(named=True):
        reasons.append(f"{r['item']} {r['metric']}: no model value")

    fx = table.filter((pl.col("kind") == "fixture") & pl.col("model").is_not_null())
    for r in fx.iter_rows(named=True):
        if abs(r["pct_error"]) > FIXTURE_TOL:
            reasons.append(
                f"fixture {r['item']}: {100 * r['pct_error']:+.2f} % "
                f"(limit {100 * FIXTURE_TOL:.0f} %)"
            )

    means = table.filter(
        (pl.col("kind") == "player") & (pl.col("metric") == "mean") & pl.col("model").is_not_null()
    )
    if means.height:
        mape = float(means["pct_error"].abs().mean())
        if mape > PLAYER_MAPE_TOL:
            reasons.append(
                f"player means: mean abs % error {100 * mape:.2f} % "
                f"(limit {100 * PLAYER_MAPE_TOL:.0f} %)"
            )
    for r in means.iter_rows(named=True):
        if r["mc_se"] is None:
            reasons.append(f"{r['item']} mean: no Monte Carlo standard error")
            continue
        cap = player_cap(r["reference"], r["mc_se"])
        if abs(r["pct_error"]) > cap:
            reasons.append(
                f"{r['item']} mean: {r['model']:.2f} v {r['reference']:.2f}, "
                f"{100 * r['pct_error']:+.2f} % (cap {100 * cap:.2f} %)"
            )

    xi = table.filter((pl.col("kind") == "xi") & (pl.col("metric") == "xi_mean"))
    for r in xi.filter(pl.col("model").is_not_null()).iter_rows(named=True):
        if abs(r["pct_error"]) > XI_TOL:
            reasons.append(
                f"{r['item']}: {r['model']:.2f} v {r['reference']:.1f}, "
                f"{100 * r['pct_error']:+.2f} % (limit {100 * XI_TOL:.0f} %)"
            )

    dist = table.filter(
        (pl.col("kind") == "player")
        & pl.col("metric").is_in(["haul_pct", "blank_pct"])
        & pl.col("model").is_not_null()
    )
    for metric in ("haul_pct", "blank_pct"):
        rows = dist.filter(pl.col("metric") == metric)
        if not rows.height:
            continue
        band = NOISE_Z * np.sqrt(2.0) * rows["mc_se"].fill_null(0.0) + REF_ROUNDING_PP
        outside = rows.filter(rows["diff"].abs() > band)
        worst = rows.row(int(rows["diff"].abs().arg_max()), named=True)
        notes.append(
            f"{metric} (pp, not gated): mean abs diff {100 * rows['diff'].abs().mean():.1f} pp, "
            f"max {100 * worst['diff']:+.1f} pp ({worst['item']}); "
            f"{outside.height}/{rows.height} outside the noise band "
            f"(2 x sqrt(2) x binomial se + 0.5 pp rounding)"
        )
    return GateVerdict(passed=not reasons, reasons=tuple(reasons), notes=tuple(notes))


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
    utf8_stdout()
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
        help="in-memory params override for what-if reporting, e.g. bonus.scale=0.25 "
        "(applied on top of the repro profile)",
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
        f"params v{load_params()['version']} + repro profile {REPRO_OVERRIDES} | "
        f"override {override or 'none'} | "
        f"{run.checked_matches} player-matches pass the scoring check | {run.seconds:.1f} s"
    )
    for line in summary_lines(table):
        print(line)
    print()
    for line in gate_verdict(table, n_sims=args.sims).lines():
        print(line)
    return 0


if __name__ == "__main__":
    sys.exit(main())
