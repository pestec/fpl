"""Availability: P(player is available for a GW) from FPL status + chance of playing.

docs/PLAN.md "Availability" row: FPL status and chance of playing scale each fixture's points.
Contract `docs/contracts/gold-phase2.md` §0 (as-of rule) and §5 (`p_available`).

As-of snapshot (§0)
-------------------
Status and chance come from silver `prices_daily` at the **last snapshot taken before the
target GW's deadline** (`snapshot_ts < gameweeks.deadline_time`). A live run before the deadline
therefore uses the latest snapshot. If no snapshot precedes the deadline (a reproduction run after
the fact), the earliest snapshot is used and `after_deadline` is set, which the run records as
`gold.runs.availability_note = 'after_deadline'`. Caveat for that case: after a deadline FPL's
`chance_of_playing_next_round` already refers to the GW after the target, and `prices_daily` has
no `chance_of_playing_this_round`, so the value is an approximation.

Rule (params `availability`)
----------------------------
Next GW (``gw == target_gw``)::

    p0 = chance_of_playing_next_round / 100   if FPL gives a chance
       = status_prob[status]                  otherwise (a=1, d=0.5, i/s/u/n=0)

Later GWs, ``k = gw - target_gw >= 1`` GWs after the next one (FPL gives no chance for them),
with ``R = recovery_gws[status]`` (one value per status)::

    p(k) = p0 + (1 - p0) * min(1, k / R)    # linear recovery to 1.0
    p(k) = p0                               # status in no_recovery (u: left the club)

So a doubtful 75 % player (R = 3) is 0.75 next GW and fully available 3 GWs later; an injured
0 % player comes back linearly; a suspended player (``s``, R = 1: FPL's usual one-match ban) is 0
next GW and 1.0 the GW after; a player who left stays at 0. ``R = 0`` means "next-GW flag only".
A longer ban (3-match red, 10 yellows) cannot be told apart from the status alone. News-based
return dates (`news`) are not parsed: the `news-extract` skill is the place for that, with a
source link.
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from datetime import date
from typing import Any

import polars as pl

from fpl_intel.models.player_points._common import positive_int, section

SNAPSHOT_COLS = ["player_id", "team_id", "status", "chance_of_playing_next_round", "now_cost"]


@dataclass(frozen=True)
class AvailabilitySnapshot:
    """`prices_daily` rows of the as-of snapshot plus where they came from."""

    players: pl.DataFrame  # SNAPSHOT_COLS, one row per player
    snapshot_date: date
    after_deadline: bool

    @property
    def note(self) -> str | None:
        """Value for `gold.runs.availability_note`."""
        return "after_deadline" if self.after_deadline else None


def availability_params(params: Mapping[str, Any] | None = None) -> dict[str, Any]:
    """Validated `availability` section of params (loads `config/params.yaml` when None)."""
    p = section(params, "availability")
    status_prob = {str(k): float(v) for k, v in dict(p["status_prob"]).items()}
    bad = {k: v for k, v in status_prob.items() if not 0.0 <= v <= 1.0}
    if bad:
        raise ValueError(f"availability.status_prob values must be in [0, 1], got {bad}")
    no_recovery = [str(s) for s in p["no_recovery"]]
    unknown = sorted(set(no_recovery) - set(status_prob))
    if unknown:
        raise ValueError(f"availability.no_recovery has statuses not in status_prob: {unknown}")
    if not isinstance(p["recovery_gws"], Mapping):
        raise ValueError(
            f"availability.recovery_gws must map status -> GWs, got {p['recovery_gws']!r}"
        )
    recovery = {
        str(k): positive_int(v, f"availability.recovery_gws.{k}", minimum=0)
        for k, v in p["recovery_gws"].items()
    }
    need = set(status_prob) - set(no_recovery)
    if set(recovery) != need:
        raise ValueError(
            "availability.recovery_gws needs exactly the statuses of status_prob not in "
            f"no_recovery {sorted(need)}, got {sorted(recovery)}"
        )
    return {"status_prob": status_prob, "recovery_gws": recovery, "no_recovery": no_recovery}


def availability_snapshot(
    prices_daily: pl.DataFrame, gameweeks: pl.DataFrame, target_gw: int
) -> AvailabilitySnapshot:
    """The `prices_daily` snapshot to use for a projection whose next GW is `target_gw` (§0)."""
    if prices_daily.height == 0:
        raise ValueError("prices_daily is empty: no availability snapshot")
    deadline = gameweeks.filter(pl.col("gw") == target_gw)["deadline_time"]
    if deadline.len() != 1 or deadline[0] is None:
        raise ValueError(f"no deadline_time for target_gw {target_gw} in gameweeks")
    snaps = prices_daily.group_by("snapshot_date").agg(pl.col("snapshot_ts").max())
    before = snaps.filter(pl.col("snapshot_ts") < deadline[0])
    if before.height:
        chosen, after = before.sort("snapshot_ts")["snapshot_date"][-1], False
    else:
        chosen, after = snaps.sort("snapshot_ts")["snapshot_date"][0], True
    rows = (
        prices_daily.filter(pl.col("snapshot_date") == chosen)
        .select(SNAPSHOT_COLS)
        .with_columns(pl.col("player_id").cast(pl.Int32), pl.col("team_id").cast(pl.Int32))
        .sort("player_id")
    )
    return AvailabilitySnapshot(players=rows, snapshot_date=chosen, after_deadline=after)


def next_gw_prob(status: pl.Expr, chance: pl.Expr, status_prob: Mapping[str, float]) -> pl.Expr:
    """`chance / 100` when given, else the status value."""
    return (
        pl.when(chance.is_not_null())
        .then(chance.cast(pl.Float64) / 100.0)
        .otherwise(status.replace_strict(status_prob, return_dtype=pl.Float64))
    )


def recovered_prob(p0: pl.Expr, gws_after_next: int, recovery_gws: int) -> pl.Expr:
    """Linear recovery from `p0` (next GW) to 1.0 over `recovery_gws` GWs."""
    if gws_after_next < 0:
        raise ValueError(f"gws_after_next must be >= 0, got {gws_after_next}")
    if gws_after_next == 0:
        return p0
    frac = 1.0 if recovery_gws == 0 else min(1.0, gws_after_next / recovery_gws)
    return p0 + (1.0 - p0) * frac


def p_available(
    players_snapshot: pl.DataFrame,
    gw: int,
    target_gw: int,
    params: Mapping[str, Any] | None = None,
) -> pl.DataFrame:
    """P(available) for every player of the snapshot in `gw` (>= `target_gw`, the next GW).

    `players_snapshot` needs `player_id`, `status`, `chance_of_playing_next_round` (e.g.
    `AvailabilitySnapshot.players`). Returns `player_id Int32, gw Int32, p_available Float64`
    sorted by `player_id`. Unknown statuses and chances outside 0..100 raise.
    """
    if gw < target_gw:
        raise ValueError(f"gw {gw} is before target_gw {target_gw}")
    p = availability_params(params)
    unknown = sorted(
        set(players_snapshot["status"].drop_nulls().unique().to_list()) - set(p["status_prob"])
    )
    if unknown or players_snapshot["status"].null_count():
        raise ValueError(f"unknown or null player status(es) {unknown}; add them to status_prob")
    chance = players_snapshot["chance_of_playing_next_round"].drop_nulls()
    if chance.len() and (chance.min() < 0 or chance.max() > 100):
        raise ValueError("chance_of_playing_next_round must be within 0..100")

    p0 = next_gw_prob(
        pl.col("status"), pl.col("chance_of_playing_next_round"), p["status_prob"]
    ).alias("p0")
    # no_recovery statuses keep p0; every other status recovers over its own number of GWs
    later = pl.col("p0")
    for status, gws in sorted(p["recovery_gws"].items()):
        later = (
            pl.when(pl.col("status") == status)
            .then(recovered_prob(pl.col("p0"), gw - target_gw, gws))
            .otherwise(later)
        )
    return (
        players_snapshot.select(pl.col("player_id").cast(pl.Int32), "status", p0)
        .with_columns(
            later.clip(0.0, 1.0).alias("p_available"),
            pl.lit(gw, dtype=pl.Int32).alias("gw"),
        )
        .select("player_id", "gw", "p_available")
        .sort("player_id")
    )
