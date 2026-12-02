"""silver.player_gw - not implemented yet (T4). The registry skips this table until it is."""

from __future__ import annotations

import polars as pl

from fpl_intel.transform.context import BuildContext


def build(ctx: BuildContext) -> pl.DataFrame:
    raise NotImplementedError("silver.player_gw")
