"""silver.top100_picks - not implemented yet (T5). The registry skips this table until it is.

Follow the template in player_gw.py: declare COLS and PK (and optional CHECKS) here.
"""

from __future__ import annotations

import polars as pl

from fpl_intel.transform.context import BuildContext

COLS: dict = {}  # T5: declare the columns
PK: list[str] = []  # T5: declare the key


def build(ctx: BuildContext) -> pl.DataFrame:
    raise NotImplementedError("silver.top100_picks")
