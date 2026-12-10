"""Player attack: xG/xA per 90, share of club xG/xA, expected goals and assists per fixture.

docs/PLAN.md "Player attack" row (xG/90, xA/90 blended 50/50 season + last 6; share of team
goals by xG x expected minutes; assists by xA share); contract `docs/contracts/gold-phase2.md` §5.

Definitions (matches = finished silver `player_gw` / `team_gw` rows with `gw <= as_of_gw`)
------------------------------------------------------------------------------------------
- ``x*_per90`` (player, any club): ``90 * sum(x*) / sum(minutes)`` over the season and over the
  last ``player_attack.recent_window_gws`` GWs; blended ``season_weight`` / ``recent_weight``.
  No minutes in the recent window -> the season value; no minutes at all -> 0.
  ``player_attack.window`` (RB-001 option, read with the in-code default `DEFAULT_WINDOW`; not in
  `config/params.yaml`, so the champion is unchanged) picks the player side only:
  ``blend`` (the above, default), ``season`` (season per 90 only), ``recent`` (the recent-window
  per 90 only, season value when no recent minutes, as in the blend) or ``decay``: exponential
  weights by GW, ``w = 0.5 ** ((as_of_gw - gw) / half_life)`` with ``player_attack.half_life_gws``
  (required for ``decay``, > 0), ``x*_per90 = 90 * sum(w * x*) / sum(w * minutes)``.
  ``minutes_season`` / ``minutes_recent`` and the club side are the same for every window.
- ``club x* per match`` (club at the match, silver `team_gw.xg` / `xa`): mean per match over the
  season and the same recent window, blended with the same `player_attack` weights so both sides
  of the share cover the same matches. No match in the window -> season value.
  ``player_attack.share_denominator`` (T6a option; champion since T6b, params version 1:
  ``team_strength``): ``player_attack`` (the T2a definition above, also the in-code default
  `DEFAULT_SHARE_DENOMINATOR` used when a params mapping lacks the key, e.g. synthetic test
  params) or ``team_strength``: the same club means blended with the `team_strength` weights and
  window (60/40, last 5), so the xG denominator equals `team_strength`'s blended xG-for per match.
- ``x*_share = (x*_per90 * xmins / 90) / club x* per match`` for the player's club in that
  fixture (as-of current club for future fixtures). Not renormalised: what the club's players
  do not cover is the rest of the club.
- ``exp_goals = xg_share * goals_for_rate``
- ``exp_assists = xa_share * goals_for_rate * assist_rate`` where ``assist_rate`` = league
  assists / league goals (team `goals_for`, own goals included) up to `as_of_gw`, measured from
  silver, not a constant.
"""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any

import polars as pl

from fpl_intel.models import team_strength as ts
from fpl_intel.models.player_points._common import (
    blend_weights,
    check_as_of,
    finished_matches,
    in_window,
    positive_int,
    section,
)

PLAYER_ATTACK_COLS: dict[str, pl.DataType] = {
    "player_id": pl.Int32,
    "minutes_season": pl.Int32,
    "minutes_recent": pl.Int32,
    "xg_per90": pl.Float64,
    "xa_per90": pl.Float64,
}
CLUB_ATTACK_COLS: dict[str, pl.DataType] = {
    "club_id": pl.Int32,
    "club_xg_per_match": pl.Float64,
    "club_xa_per_match": pl.Float64,
}


WINDOWS = ("blend", "season", "recent", "decay")
DEFAULT_WINDOW = "blend"


def attack_params(params: Mapping[str, Any] | None = None) -> dict[str, Any]:
    p = section(params, "player_attack")
    sw, rw = blend_weights(p, "player_attack")
    window = positive_int(p["recent_window_gws"], "player_attack.recent_window_gws")
    mode = p.get("window", DEFAULT_WINDOW)
    if mode not in WINDOWS:
        raise ValueError(f"player_attack.window must be one of {WINDOWS}, got {mode!r}")
    half_life = None
    if mode == "decay":
        if "half_life_gws" not in p:
            raise ValueError("player_attack.window 'decay' needs player_attack.half_life_gws")
        half_life = p["half_life_gws"]
        if isinstance(half_life, bool) or not isinstance(half_life, int | float) or half_life <= 0:
            raise ValueError(f"player_attack.half_life_gws must be > 0, got {half_life!r}")
        half_life = float(half_life)
    return {
        "season_weight": sw,
        "recent_weight": rw,
        "recent_window_gws": window,
        "window": mode,
        "half_life_gws": half_life,
    }


SHARE_DENOMINATORS = ("player_attack", "team_strength")
DEFAULT_SHARE_DENOMINATOR = "player_attack"


def share_denominator(params: Mapping[str, Any] | None = None) -> str:
    """`player_attack.share_denominator` with the current behaviour as the default."""
    value = section(params, "player_attack").get("share_denominator", DEFAULT_SHARE_DENOMINATOR)
    if value not in SHARE_DENOMINATORS:
        raise ValueError(
            f"player_attack.share_denominator must be one of {SHARE_DENOMINATORS}, got {value!r}"
        )
    return value


def club_blend_params(params: Mapping[str, Any] | None = None) -> dict[str, Any]:
    """Blend weights and window for the club side of the share, per `share_denominator`."""
    if share_denominator(params) == "team_strength":
        p = ts.strength_params(params)
        return {k: p[k] for k in ("season_weight", "recent_weight", "recent_window_gws")}
    return attack_params(params)


def _blend(p: Mapping[str, Any], season: str, recent: str) -> pl.Expr:
    return p["season_weight"] * pl.col(season) + p["recent_weight"] * pl.col(recent)


def player_attack_rates(
    player_gw: pl.DataFrame, as_of_gw: int, params: Mapping[str, Any] | None = None
) -> pl.DataFrame:
    """Blended `xg_per90`, `xa_per90` per player with any finished match (`PLAYER_ATTACK_COLS`)."""
    p = attack_params(params)
    m = finished_matches(player_gw, as_of_gw).with_columns(
        in_window(as_of_gw, p["recent_window_gws"]).alias("_recent")
    )

    def sums(cond: pl.Expr, suffix: str) -> list[pl.Expr]:
        return [
            pl.col("minutes").filter(cond).sum().alias(f"min_{suffix}"),
            pl.col("expected_goals").filter(cond).sum().alias(f"xg_{suffix}"),
            pl.col("expected_assists").filter(cond).sum().alias(f"xa_{suffix}"),
        ]

    decay = []
    if p["window"] == "decay":
        w = pl.lit(0.5) ** ((as_of_gw - pl.col("gw")).cast(pl.Float64) / p["half_life_gws"])
        decay = [
            (w * pl.col("minutes")).sum().alias("min_d"),
            (w * pl.col("expected_goals")).sum().alias("xg_d"),
            (w * pl.col("expected_assists")).sum().alias("xa_d"),
        ]
    agg = m.group_by("player_id").agg(
        *sums(pl.lit(True), "s"), *sums(pl.col("_recent"), "r"), *decay
    )

    def per90(x: str, mins: str) -> pl.Expr:
        return pl.when(pl.col(mins) > 0).then(90.0 * pl.col(x) / pl.col(mins)).otherwise(0.0)

    agg = agg.with_columns(
        per90("xg_s", "min_s").alias("xg90_s"),
        per90("xa_s", "min_s").alias("xa90_s"),
    ).with_columns(
        pl.when(pl.col("min_r") > 0)
        .then(per90("xg_r", "min_r"))
        .otherwise("xg90_s")
        .alias("xg90_r"),
        pl.when(pl.col("min_r") > 0)
        .then(per90("xa_r", "min_r"))
        .otherwise("xa90_s")
        .alias("xa90_r"),
    )
    if p["window"] == "decay":
        xg90, xa90 = per90("xg_d", "min_d"), per90("xa_d", "min_d")
    elif p["window"] == "season":
        xg90, xa90 = pl.col("xg90_s"), pl.col("xa90_s")
    elif p["window"] == "recent":
        xg90, xa90 = pl.col("xg90_r"), pl.col("xa90_r")
    else:  # blend: the champion
        xg90, xa90 = _blend(p, "xg90_s", "xg90_r"), _blend(p, "xa90_s", "xa90_r")
    out = agg.select(
        "player_id",
        pl.col("min_s").alias("minutes_season"),
        pl.col("min_r").alias("minutes_recent"),
        xg90.alias("xg_per90"),
        xa90.alias("xa_per90"),
    )
    return out.select([pl.col(c).cast(t) for c, t in PLAYER_ATTACK_COLS.items()]).sort("player_id")


def club_attack_rates(
    team_gw: pl.DataFrame, as_of_gw: int, params: Mapping[str, Any] | None = None
) -> pl.DataFrame:
    """Blended club xG and xA per match (`CLUB_ATTACK_COLS`); a negative value raises.

    Weights and window follow `share_denominator` (`club_blend_params`).

    A club can be at 0 (e.g. partial recorded silver); `share` then gives 0 for players who add
    nothing and `player_fixture_frame` raises for anyone who would divide by it.
    """
    check_as_of(as_of_gw)
    p = club_blend_params(params)
    m = team_gw.filter(pl.col("gw").is_not_null() & (pl.col("gw") <= as_of_gw)).with_columns(
        in_window(as_of_gw, p["recent_window_gws"]).alias("_recent")
    )
    agg = m.group_by(pl.col("team_id").alias("club_id")).agg(
        pl.col("xg").mean().alias("xg_s"),
        pl.col("xa").mean().alias("xa_s"),
        pl.col("xg").filter(pl.col("_recent")).mean().alias("xg_r"),
        pl.col("xa").filter(pl.col("_recent")).mean().alias("xa_r"),
    )
    agg = agg.with_columns(
        pl.col("xg_r").fill_null(pl.col("xg_s")), pl.col("xa_r").fill_null(pl.col("xa_s"))
    )
    out = agg.select(
        "club_id",
        _blend(p, "xg_s", "xg_r").alias("club_xg_per_match"),
        _blend(p, "xa_s", "xa_r").alias("club_xa_per_match"),
    )
    bad = out.filter((pl.col("club_xg_per_match") < 0) | (pl.col("club_xa_per_match") < 0))
    if bad.height:
        raise ValueError(f"club xG/xA per match must be >= 0, got {bad.rows()}")
    return out.select([pl.col(c).cast(t) for c, t in CLUB_ATTACK_COLS.items()]).sort("club_id")


def assist_rate(player_gw: pl.DataFrame, team_gw: pl.DataFrame, as_of_gw: int) -> float:
    """League assists per goal up to `as_of_gw` (finished matches), from silver."""
    assists = finished_matches(player_gw, as_of_gw)["assists"].sum()
    goals = team_gw.filter(pl.col("gw").is_not_null() & (pl.col("gw") <= as_of_gw))[
        "goals_for"
    ].sum()
    if not goals:
        raise ValueError(f"no goals in silver team_gw up to gw {as_of_gw}: assist rate undefined")
    return float(assists) / float(goals)


def share(per90: pl.Expr, xmins: pl.Expr, club_per_match: pl.Expr) -> pl.Expr:
    """`(per90 * xmins / 90) / club per match`: the player's expected share of the club's x*.

    0 when the player contributes nothing (even if the club is at 0); null (not inf/NaN) when a
    positive contribution meets a club at 0, so callers can fail loudly.
    """
    own = per90 * xmins / 90.0
    return (
        pl.when(own == 0)
        .then(0.0)
        .when(club_per_match > 0)
        .then(own / club_per_match)
        .otherwise(None)
    )


def expected_goals(xg_share: pl.Expr, goals_for_rate: pl.Expr) -> pl.Expr:
    return xg_share * goals_for_rate


def expected_assists(xa_share: pl.Expr, goals_for_rate: pl.Expr, rate: float) -> pl.Expr:
    return xa_share * goals_for_rate * rate
