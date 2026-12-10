"""gold.price_watch: transfer-market pressure per player (contract phase 3 section 7).

Pure function over silver `players`. **No rise/fall call**: the table only measures pressure.

- `net_transfers_event` = `transfers_in_event - transfers_out_event` (the current GW, from the
  latest bootstrap snapshot).
- owners estimate = `selected_by_percent / 100 * total_players`. `total_players` (all FPL
  managers) is a top-level field of bootstrap-static that silver does not keep; the run step reads
  it from the latest bronze bootstrap-static snapshot and passes it in. Nothing is hard-coded.
- `net_transfer_ratio` = `net_transfers_event / owners estimate`; 0.0 when nobody owns the player
  (a null would break the non-null schema).
- `rank_rise` 1 = the strongest buying pressure: ratio descending, then net transfers descending,
  then `player_id` ascending. `rank_fall` 1 = the strongest selling pressure: ratio ascending, net
  ascending, `player_id` ascending. Ranks run 1..N without ties, so they are deterministic.
"""

from __future__ import annotations

import polars as pl

I32 = pl.Int32
_KEYS = ["net_transfer_ratio", "net_transfers_event", "player_id"]


def price_watch(players: pl.DataFrame, total_players: int) -> pl.DataFrame:
    if total_players < 1:
        raise ValueError(f"total_players must be positive, got {total_players!r}")
    p = players.select(
        pl.col("player_id").cast(I32),
        pl.col("now_cost").cast(I32),
        pl.col("cost_change_event").cast(I32),
        (
            pl.col("transfers_in_event").cast(pl.Int64)
            - pl.col("transfers_out_event").cast(pl.Int64)
        ).alias("net_transfers_event"),
        (pl.col("selected_by_percent") / 100.0 * total_players).alias("_owners"),
    ).with_columns(
        pl.when(pl.col("_owners") > 0)
        .then(pl.col("net_transfers_event") / pl.col("_owners"))
        .otherwise(0.0)
        .alias("net_transfer_ratio")
    )
    rise = p.sort(_KEYS, descending=[True, True, False]).with_row_index("rank_rise", offset=1)
    fall = p.sort(_KEYS, descending=[False, False, False]).with_row_index("rank_fall", offset=1)
    return (
        rise.join(fall.select("player_id", "rank_fall"), on="player_id")
        .select(
            "player_id",
            "now_cost",
            "cost_change_event",
            "net_transfers_event",
            "net_transfer_ratio",
            pl.col("rank_rise").cast(I32),
            pl.col("rank_fall").cast(I32),
        )
        .sort("player_id")
    )
