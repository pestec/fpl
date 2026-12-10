"""gold.template: what the top-N managers own (contract phase 3 section 7). Pure function.

Input is silver `top100_picks` (one row per gw, entry, player; the 15 squad slots, `multiplier`
0 for the bench, 2 for the captain, 3 for a triple captain; the picks table is a snapshot of the
managers that were in the top N at that GW).

Definitions, for the latest GW `g` of picks with `g <= as_of_gw`, `n_entries` = distinct entries
that have picks in `g`:

- `owned_pct`   = entries with the player in any of their 15 slots / `n_entries`.
- `captain_pct` = entries whose captain (`is_captain`) is the player / `n_entries`.
- `eo`          = sum of `multiplier` over the player's picks / `n_entries` (effective ownership:
  captain counts x2, triple captain x3, bench x0; it can exceed 1).
- `moves_in_3gw`, `moves_out_3gw`: the window is the (up to) 3 latest GWs of picks <= `as_of_gw`,
  `w_first .. g`. Only entries that have picks in **both** `w_first` and `g` are compared, so a
  manager entering or leaving the top N is not a transfer. `delta` = (owners of the player in `g`)
  - (owners in `w_first`) among those entries; `moves_in_3gw = max(delta, 0)` and
  `moves_out_3gw = max(-delta, 0)`: a net count of owners gained or lost over the window, never
  both positive. With one GW of picks the window is just `g` and both are 0. Gaps in the GW
  numbers (a GW that was not ingested) are not filled: "3 GWs" means 3 GWs that have data.
- A player owned in `w_first` but not in `g` appears with owned_pct = captain_pct = eo = 0.
"""

from __future__ import annotations

import polars as pl

I32 = pl.Int32
WINDOW_GWS = 3  # structural: the table is "moves over the last 3 GWs"

SCHEMA = {
    "player_id": I32,
    "n_entries": I32,
    "owned_pct": pl.Float64,
    "captain_pct": pl.Float64,
    "eo": pl.Float64,
    "moves_in_3gw": I32,
    "moves_out_3gw": I32,
}


def template(top100_picks: pl.DataFrame, as_of_gw: int) -> pl.DataFrame:
    """One row per player seen in the window, sorted by player_id; see the module docstring."""
    picks = top100_picks.filter(pl.col("gw") <= as_of_gw)
    if picks.height == 0:
        return pl.DataFrame(schema=SCHEMA)
    gws = sorted(picks["gw"].unique().to_list())
    window = gws[-WINDOW_GWS:]
    latest, first = window[-1], window[0]

    cur = picks.filter(pl.col("gw") == latest)
    n_entries = cur["entry_id"].n_unique()
    now = cur.group_by("player_id").agg(
        pl.col("entry_id").n_unique().cast(pl.Int64).alias("owners"),
        pl.col("is_captain").sum().alias("captains"),
        pl.col("multiplier").sum().alias("mult"),
    )

    both = sorted(
        set(cur["entry_id"].to_list())
        & set(picks.filter(pl.col("gw") == first)["entry_id"].to_list())
    )

    def owners(gw: int) -> pl.DataFrame:
        sel = picks.filter(pl.col("gw") == gw, pl.col("entry_id").is_in(both))
        return sel.group_by("player_id").agg(
            pl.col("entry_id").n_unique().cast(pl.Int64).alias("n")
        )

    delta = (
        owners(latest)
        .join(owners(first), on="player_id", how="full", coalesce=True, suffix="_first")
        .select(
            "player_id",
            (pl.col("n").fill_null(0) - pl.col("n_first").fill_null(0)).alias("delta"),
        )
    )
    out = now.join(delta, on="player_id", how="full", coalesce=True).with_columns(
        pl.col("owners", "captains", "mult", "delta").fill_null(0)
    )
    return (
        out.select(
            pl.col("player_id").cast(I32),
            pl.lit(n_entries).cast(I32).alias("n_entries"),
            (pl.col("owners") / n_entries).alias("owned_pct"),
            (pl.col("captains") / n_entries).alias("captain_pct"),
            (pl.col("mult") / n_entries).alias("eo"),
            pl.col("delta").clip(lower_bound=0).cast(I32).alias("moves_in_3gw"),
            (-pl.col("delta")).clip(lower_bound=0).cast(I32).alias("moves_out_3gw"),
        )
        .sort("player_id")
        .cast(SCHEMA)
    )
