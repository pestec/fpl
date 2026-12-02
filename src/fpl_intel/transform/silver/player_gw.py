"""silver.player_gw - not implemented yet (T4). The registry skips this table until it is.

TEMPLATE for every silver table module (docs/contracts/silver.md v1.1; machinery in
`transform/schemas.py`). A table module declares everything about its table and nothing outside it
is edited when a table is added (the table is already in the `build.py` registry order):

    from fpl_intel.transform.context import BuildContext, extract
    from fpl_intel.transform.schemas import F64, I32, UTF8, col, fail

    COLS = {                                   # name -> Col, in OUTPUT order
        "player_id": col(I32, src="element"),  # src = API key (default: same as the name)
        "gw": col(I32, src="round"),
        "xg": col(F64, nullable=True),
        "bronze_run_ts": col(UTF8, src=None),  # src=None: computed, passed to extract(computed=)
    }
    PK = ["player_id", "fixture_id"]           # sort keys; uniqueness is enforced for you

    def _check_something(df, tables):          # optional; `tables` = silver tables built so far
        if df.height == 0:
            fail("player_gw", "must not be empty")

    CHECKS = [_check_something]                # optional

    def build(ctx: BuildContext) -> pl.DataFrame:
        run, payload = ctx.latest_json("player_gw", "...")      # read bronze via ctx
        return extract("player_gw", COLS, records, {"bronze_run_ts": lambda _: run.run_ts})

Depending on another table: start `build` with
`if "x" not in ctx.tables: raise NotImplementedError("silver.<me> needs x")` so the table is
skipped cleanly while `x` is a stub (a KeyError would crash the build). Tests inject `ctx.tables`
by hand. Extra bronze files for tests: add `tests/transform/bronze_<name>.py` with `write(run)`.

While `build` raises NotImplementedError the table is skipped. A module with no `COLS` or `PK`
fails the build, naming the module. The placeholders below are replaced by T4.
"""

from __future__ import annotations

import polars as pl

from fpl_intel.transform.context import BuildContext

COLS: dict = {}  # T4: declare the columns (see the template above)
PK: list[str] = []  # T4: declare the key


def build(ctx: BuildContext) -> pl.DataFrame:
    raise NotImplementedError("silver.player_gw")
