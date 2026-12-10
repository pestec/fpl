"""Team strength (attack/defence indices) and per-fixture Poisson goal rates.

Reproduces docs/PLAN.md "What the current model uses" (Team strength, Fixture goals rows) and
produces the frames of contract `docs/contracts/gold-phase2.md` §3 (`gold.team_strength`) and §4
(`gold.fixture_rates`) without `run_id`/`inputs_hash` (the gold writer adds those).

Method
------
For every club (silver `teams.team_id`, called `club_id` in gold) and only matches in silver
`team_gw` with ``gw <= as_of_gw`` (team_gw holds finished fixtures only):

- ``xg_for_season`` / ``xg_against_season``: mean xG / xGC per match over the season so far.
- ``xg_for_recent`` / ``xg_against_recent``: the same over the last ``recent_window_gws``
  **gameweeks** ``(as_of_gw - window, as_of_gw]``, so a double GW inside the window adds two
  matches and a blank adds none. A club with no match in that window falls back to its season
  values (``matches_recent = 0`` flags it).
- ``blend = season_weight * season + recent_weight * recent`` (weights must sum to 1).
- ``attack_index = blend_for / mean over clubs of blend_for``; ``defence_index`` likewise from xGC.
  1.0 is league average; ``defence_index > 1`` means the club concedes more than average.

Per fixture, side ``c`` against opponent ``o``::

    goals_for_rate(c) = league_avg_goals * attack_index(c) * defence_index(o) * venue_factor
    goals_against_rate(c) = goals_for_rate(o)
    cs_prob(c) = exp(-goals_against_rate(c))

with ``venue_factor = home_factor`` (1.07) at home and ``away_factor`` (0.93) away.

Definition choices (left open by PLAN; chosen to reproduce docs/reference/gw13.md)
----------------------------------------------------------------------------------
- **League average goals** = mean over clubs of the blended xG-for per match, i.e. the attack
  index denominator, so ``avg * attack_index(c) = blend_for(c)``. Alternatives tried on the live
  silver (as_of_gw=12 -> GW13, 20 sides): season xG per match (mean abs error 2.1 %, max 5.0 %),
  actual goals per match (4.9 %, max 7.4 %), actual goals as the strength input (much worse).
  The chosen definition gives 2.1 % mean / 4.5 % max, all 20 sides within 5 %.
- **Recent window in GWs, not matches** (param name ``recent_window_gws``; GW1-12 had no blank or
  double, so the reference cannot tell the two apart). 4 or 6 GWs reproduce much worse
  (max ~10-15 %).
- **Blend then normalise** (contract §3) rather than normalising season and recent separately and
  blending the indices; the two differ by < 0.1 pp on the reference.
- The residual is systematic: home sides come out ~1 % low and away sides ~3 % high. The reference
  behaves like venue-specific league averages (home vs away xG per match, blended 60/40) instead of
  one average times 1.07 / 0.93 (that variant: 1.0 % mean error, max 2.1 %). Since
  ``home_factor``/``away_factor`` are stored params, the code follows them; the venue-average
  variant is a challenger candidate that needs a backtest before it can replace this.

``shrinkage`` (params) is not implemented yet: a non-null value raises rather than being ignored.
"""

from __future__ import annotations

import math
from collections.abc import Callable, Mapping
from typing import Any

import polars as pl

from fpl_intel.models.config import section

MODEL_VERSION = "0.1.1"  # 0.1.1: league_avg_goals column (contract §3 v0.2), same numbers

SilverSource = Mapping[str, pl.DataFrame] | Callable[[str], pl.DataFrame]

STRENGTH_COLS: dict[str, pl.DataType] = {
    "club_id": pl.Int32,
    "as_of_gw": pl.Int32,
    "xg_for_season": pl.Float64,
    "xg_against_season": pl.Float64,
    "xg_for_recent": pl.Float64,
    "xg_against_recent": pl.Float64,
    "attack_index": pl.Float64,
    "defence_index": pl.Float64,
    "league_avg_goals": pl.Float64,
    "matches_season": pl.Int32,
    "matches_recent": pl.Int32,
    "model_version": pl.Utf8,
}
STRENGTH_PK = ["club_id"]

RATES_COLS: dict[str, pl.DataType] = {
    "fixture_id": pl.Int32,
    "gw": pl.Int32,
    "club_id": pl.Int32,
    "opponent_id": pl.Int32,
    "is_home": pl.Boolean,
    "goals_for_rate": pl.Float64,
    "goals_against_rate": pl.Float64,
    "cs_prob": pl.Float64,
    "model_version": pl.Utf8,
}
RATES_PK = ["fixture_id", "club_id"]

_WEIGHT_TOL = 1e-9


def strength_params(params: Mapping[str, Any] | None = None) -> dict[str, Any]:
    """Validated `team_strength` section of params (loads `config/params.yaml` when None)."""
    p = section(params, "team_strength")
    sw, rw = float(p["season_weight"]), float(p["recent_weight"])
    window = p["recent_window_gws"]
    home, away = float(p["home_factor"]), float(p["away_factor"])
    if sw < 0 or rw < 0 or not math.isclose(sw + rw, 1.0, abs_tol=_WEIGHT_TOL):
        raise ValueError(f"team_strength weights must be >= 0 and sum to 1, got {sw} + {rw}")
    if not isinstance(window, int) or isinstance(window, bool) or window < 1:
        raise ValueError(f"team_strength.recent_window_gws must be an int >= 1, got {window!r}")
    if home <= 0 or away <= 0:
        raise ValueError(f"team_strength home/away factors must be > 0, got {home}, {away}")
    if p.get("shrinkage") is not None:
        raise NotImplementedError("team_strength.shrinkage is not implemented yet (must be null)")
    return {
        "season_weight": sw,
        "recent_weight": rw,
        "recent_window_gws": window,
        "home_factor": home,
        "away_factor": away,
    }


def _table(silver: SilverSource, name: str) -> pl.DataFrame:
    if callable(silver):
        return silver(name)
    if name not in silver:
        raise KeyError(f"silver input is missing table '{name}'")
    return silver[name]


def _blend(p: Mapping[str, Any], season: str, recent: str) -> pl.Expr:
    return p["season_weight"] * pl.col(season) + p["recent_weight"] * pl.col(recent)


def team_strength(
    silver: SilverSource, as_of_gw: int, params: Mapping[str, Any] | None = None
) -> pl.DataFrame:
    """Attack/defence index per club from silver `team_gw` matches with `gw <= as_of_gw`.

    Also carries `league_avg_goals` (mean over clubs of the blended xG-for per match, the same on
    every row), which `fixture_rates` reads.

    `silver` is a mapping of silver table name -> frame or a loader `name -> frame`; it needs
    `teams` (the club list) and `team_gw`. Returns contract §3 columns sorted by `club_id`.
    Raises `ValueError` if a club has no match up to `as_of_gw`.
    """
    if as_of_gw < 1:
        raise ValueError(f"as_of_gw must be >= 1, got {as_of_gw}")
    p = strength_params(params)
    clubs = _table(silver, "teams").select(pl.col("team_id").cast(pl.Int32).alias("club_id"))
    played = (
        _table(silver, "team_gw")
        .filter(pl.col("gw").is_not_null() & (pl.col("gw") <= as_of_gw))
        .select(pl.col("team_id").cast(pl.Int32).alias("club_id"), "gw", "xg", "xgc")
    )

    def per_match(frame: pl.DataFrame, suffix: str) -> pl.DataFrame:
        return frame.group_by("club_id").agg(
            pl.col("xg").mean().alias(f"xg_for_{suffix}"),
            pl.col("xgc").mean().alias(f"xg_against_{suffix}"),
            pl.len().cast(pl.Int32).alias(f"matches_{suffix}"),
        )

    window_start = as_of_gw - p["recent_window_gws"]
    season = per_match(played, "season")
    recent = per_match(played.filter(pl.col("gw") > window_start), "recent")
    out = clubs.join(season, on="club_id", how="left").join(recent, on="club_id", how="left")

    missing = out.filter(pl.col("matches_season").is_null())["club_id"].to_list()
    if missing:
        raise ValueError(f"no finished match with gw <= {as_of_gw} for club(s) {sorted(missing)}")

    out = out.with_columns(
        pl.col("xg_for_recent").fill_null(pl.col("xg_for_season")),
        pl.col("xg_against_recent").fill_null(pl.col("xg_against_season")),
        pl.col("matches_recent").fill_null(0),
    )
    blend_for = _blend(p, "xg_for_season", "xg_for_recent")
    blend_against = _blend(p, "xg_against_season", "xg_against_recent")
    out = out.with_columns(
        (blend_for / blend_for.mean()).alias("attack_index"),
        (blend_against / blend_against.mean()).alias("defence_index"),
        blend_for.mean().alias("league_avg_goals"),
        pl.lit(as_of_gw, dtype=pl.Int32).alias("as_of_gw"),
        pl.lit(MODEL_VERSION, dtype=pl.Utf8).alias("model_version"),
    )
    return out.select([pl.col(c).cast(t) for c, t in STRENGTH_COLS.items()]).sort(STRENGTH_PK)


def league_avg_goals(strength: pl.DataFrame) -> float:
    """League average goals per team-match from a `team_strength` frame.

    = mean over clubs of the blended xG-for per match (the `league_avg_goals` column, which is
    the same on every row; contract §3 v0.2). Raises if the column is missing or not constant.
    """
    if "league_avg_goals" not in strength.columns:
        raise KeyError("strength frame has no 'league_avg_goals' column (team_strength >= 0.1.1)")
    values = strength["league_avg_goals"].unique().to_list()
    if len(values) != 1 or values[0] is None:
        raise ValueError(f"league_avg_goals must be one non-null value per frame, got {values}")
    return float(values[0])


def cs_prob(goals_against_rate: pl.Expr) -> pl.Expr:
    """Poisson P(0 conceded) = exp(-rate)."""
    return (-goals_against_rate).exp()


def fixture_rates(
    strength: pl.DataFrame,
    fixtures: pl.DataFrame,
    gw_from: int,
    gw_to: int,
    params: Mapping[str, Any] | None = None,
) -> pl.DataFrame:
    """Two rows (one per side) for every silver fixture with `gw_from <= gw <= gw_to`.

    `strength` is the output of `team_strength`; `gw_from` must be after its `as_of_gw` (no
    leakage). Doubles give a club two rows in a GW, blanks none; unscheduled fixtures (gw null)
    are skipped. Returns contract §4 columns sorted by `(fixture_id, club_id)`.
    """
    p = strength_params(params)
    if gw_from > gw_to:
        raise ValueError(f"gw_from {gw_from} > gw_to {gw_to}")
    as_of = strength["as_of_gw"].unique().to_list()
    if len(as_of) != 1:
        raise ValueError(f"strength must have exactly one as_of_gw, got {as_of}")
    if gw_from <= as_of[0]:
        raise ValueError(f"gw_from {gw_from} must be after the strength as_of_gw {as_of[0]}")

    avg = league_avg_goals(strength)
    idx = strength.select("club_id", "attack_index", "defence_index")
    fx = (
        fixtures.filter(
            pl.col("gw").is_not_null() & (pl.col("gw") >= gw_from) & (pl.col("gw") <= gw_to)
        )
        .select("fixture_id", "gw", "team_h", "team_a")
        .with_columns(pl.col("team_h").cast(pl.Int32), pl.col("team_a").cast(pl.Int32))
    )
    j = fx.join(
        idx.rename({"club_id": "team_h", "attack_index": "att_h", "defence_index": "def_h"}),
        on="team_h",
        how="left",
    ).join(
        idx.rename({"club_id": "team_a", "attack_index": "att_a", "defence_index": "def_a"}),
        on="team_a",
        how="left",
    )
    unknown = j.filter(pl.col("att_h").is_null() | pl.col("att_a").is_null())
    if unknown.height:
        clubs = sorted(
            set(unknown.filter(pl.col("att_h").is_null())["team_h"].to_list())
            | set(unknown.filter(pl.col("att_a").is_null())["team_a"].to_list())
        )
        raise ValueError(f"no strength row for club(s) {clubs}")

    j = j.with_columns(
        (avg * pl.col("att_h") * pl.col("def_a") * p["home_factor"]).alias("lam_h"),
        (avg * pl.col("att_a") * pl.col("def_h") * p["away_factor"]).alias("lam_a"),
    )
    home = j.select(
        "fixture_id",
        "gw",
        pl.col("team_h").alias("club_id"),
        pl.col("team_a").alias("opponent_id"),
        pl.lit(True).alias("is_home"),
        pl.col("lam_h").alias("goals_for_rate"),
        pl.col("lam_a").alias("goals_against_rate"),
    )
    away = j.select(
        "fixture_id",
        "gw",
        pl.col("team_a").alias("club_id"),
        pl.col("team_h").alias("opponent_id"),
        pl.lit(False).alias("is_home"),
        pl.col("lam_a").alias("goals_for_rate"),
        pl.col("lam_h").alias("goals_against_rate"),
    )
    out = pl.concat([home, away]).with_columns(
        cs_prob(pl.col("goals_against_rate")).alias("cs_prob"),
        pl.lit(MODEL_VERSION, dtype=pl.Utf8).alias("model_version"),
    )
    return out.select([pl.col(c).cast(t) for c, t in RATES_COLS.items()]).sort(RATES_PK)
