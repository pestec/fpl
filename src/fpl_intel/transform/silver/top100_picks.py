"""silver.top100_picks - not implemented yet (T5). The registry skips this table until it is."""

from __future__ import annotations

import polars as pl

from fpl_intel.transform.context import BuildContext


def build(ctx: BuildContext) -> pl.DataFrame:
    raise NotImplementedError("silver.top100_picks")
