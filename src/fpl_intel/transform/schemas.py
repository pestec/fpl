"""Shared silver validation machinery (pandera, polars backend). No per-table entries live here.

Each table module `transform/silver/{table}.py` declares its own schema next to `build(ctx)`
(docs/contracts/silver.md v1.1 section 0/1):

    COLS: dict[str, Col]    column name -> Col(dtype, nullable, src, checks), in OUTPUT ORDER.
                            Build one with `col(dtype, nullable=False, src=SAME, checks=())`:
                            `src` is the API key (default: the column name); `src=None` means the
                            builder computes the column (pass it to `extract(..., computed=...)`).
    PK: list[str]           key columns. The frame is sorted by them and must be unique on them
                            (enforced for every table by `validate`).
    CHECKS: list[Callable]  optional table-level checks `check(df, tables) -> None`, raising
                            `SilverValidationError` (use `fail`, `check_unique`). `tables` holds the
                            silver tables built earlier in the same run.

A builder that reads another silver table starts with
`if "x" not in ctx.tables: raise NotImplementedError("silver.<me> needs x")`, so it is skipped
cleanly while `x` is still a stub; its tests inject `ctx.tables` by hand.

`build.py` collects these from the modules in its registry (`table_spec`) and calls `validate`; a
module without `COLS` or `PK` fails the build with an error naming the module. Adding a table edits
only its own module (and its own tests): never this file or `build.py`. See
`transform/silver/player_gw.py` for the template.
"""

from __future__ import annotations

from collections.abc import Callable, Sequence
from dataclasses import dataclass, field
from typing import Any

import pandera.errors
import pandera.polars as pa
import polars as pl

I32 = pl.Int32
F64 = pl.Float64
UTF8 = pl.Utf8
BOOL = pl.Boolean
TS = pl.Datetime("us", "UTC")
DATE = pl.Date

POSITIONS = ("GKP", "DEF", "MID", "FWD")

SAME = "__same__"  # `src` default: the API key equals the column name

TableCheck = Callable[[pl.DataFrame, dict], None]


class SilverValidationError(Exception):
    """A silver table failed validation, or the API response drifted from the expected shape."""

    def __init__(self, table: str, check: str, detail: str = "") -> None:
        self.table = table
        self.check = check
        self.detail = detail
        super().__init__(f"silver.{table}: {check}" + (f" - {detail}" if detail else ""))


@dataclass(frozen=True)
class Col:
    """One silver column's spec. `src` is the API key (SAME = the column name); None = computed."""

    dtype: Any
    nullable: bool = False
    src: str | None = SAME
    checks: tuple = field(default=())


def col(dtype, nullable: bool = False, src: str | None = SAME, checks: Sequence = ()) -> Col:
    return Col(dtype, nullable, src, tuple(checks))


def source_key(name: str, spec: Col) -> str | None:
    return name if spec.src == SAME else spec.src


@dataclass(frozen=True)
class TableSpec:
    name: str
    cols: dict[str, Col]
    pk: list[str]
    checks: list[TableCheck]


def table_spec(name: str, module: Any) -> TableSpec:
    """Collect COLS / PK / CHECKS from a table module. Fails loudly, naming the module."""
    mod = getattr(module, "__name__", repr(module))
    for attr in ("COLS", "PK"):
        if not hasattr(module, attr):
            raise SilverValidationError(name, f"module {mod} must declare {attr}")
    cols, pk = module.COLS, list(module.PK)
    if not isinstance(cols, dict) or not all(isinstance(c, Col) for c in cols.values()):
        raise SilverValidationError(name, f"module {mod}: COLS must be a dict of name -> Col")
    missing = [k for k in pk if k not in cols]
    if missing and cols:
        raise SilverValidationError(name, f"module {mod}: PK columns not in COLS", f"{missing}")
    return TableSpec(name, cols, pk, list(getattr(module, "CHECKS", [])))


def pandera_schema(spec: TableSpec) -> pa.DataFrameSchema:
    return pa.DataFrameSchema(
        {
            n: pa.Column(c.dtype, checks=list(c.checks) or None, nullable=c.nullable)
            for n, c in spec.cols.items()
        },
        strict=True,
        ordered=True,
        name=f"silver.{spec.name}",
    )


# --- reusable check helpers --------------------------------------------------
def fail(table: str, check: str, detail: str = "") -> None:
    raise SilverValidationError(table, check, detail)


def check_unique(table: str, df: pl.DataFrame, cols: list[str]) -> None:
    dups = df.filter(df.select(cols).is_duplicated())
    if dups.height:
        fail(table, f"primary key {cols} is not unique", f"{dups.select(cols).head(5).rows()}")


def _failure_summary(exc: pandera.errors.SchemaErrors) -> str:
    """`column: check (failing value)` per failure, so messages name the column and the check."""
    cases = exc.failure_cases
    try:
        rows = cases.select("column", "check", "failure_case").unique(maintain_order=True).rows()
        return "; ".join(f"{c}: {chk} ({fc})" for c, chk, fc in rows[:10])[:800]
    except Exception:  # pragma: no cover - fall back to the raw table if pandera changes shape
        return str(cases)[:800]


def validate(spec: TableSpec, df: pl.DataFrame, tables: dict[str, pl.DataFrame]) -> pl.DataFrame:
    """Schema, PK uniqueness, then the module's CHECKS. Raises SilverValidationError."""
    table = spec.name
    try:
        pandera_schema(spec).validate(df, lazy=True)
    except pandera.errors.SchemaErrors as exc:
        raise SilverValidationError(table, "schema", _failure_summary(exc)) from exc
    except pandera.errors.SchemaError as exc:
        raise SilverValidationError(table, "schema", str(exc)[:800]) from exc
    check_unique(table, df, spec.pk)
    for check in spec.checks:
        check(df, tables)
    return df
