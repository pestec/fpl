"""Silver build: bronze -> validated silver Parquet + DuckDB `silver.*` tables.

`uv run python -m fpl_intel.transform.build` (= `make build`). See docs/contracts/silver.md.
The whole silver layer is rebuilt on every run; builders read bronze only (via ingest/bronze.py).
"""

from __future__ import annotations

import hashlib
import json
import logging
import os
from contextlib import contextmanager
from dataclasses import asdict, dataclass
from datetime import UTC, datetime
from pathlib import Path
from types import ModuleType

import duckdb
import polars as pl

from fpl_intel.paths import data_dir, duckdb_path, silver_dir
from fpl_intel.transform.context import BuildContext
from fpl_intel.transform.schemas import SilverValidationError, table_spec, validate
from fpl_intel.transform.silver import (
    fixtures,
    gameweeks,
    my_entry_gw,
    my_squad,
    player_gw,
    players,
    prices_daily,
    team_gw,
    teams,
    top100_picks,
)

log = logging.getLogger("fpl_intel.silver")

MANIFEST_NAME = "_manifest.json"

# Build order matters: builders read earlier tables from ctx.tables. This is the only per-table
# thing in this file; columns, keys and checks live in each module (COLS / PK / CHECKS).
# Unimplemented builders raise NotImplementedError and are skipped, so T4/T5 only fill in their
# own modules.
SILVER_TABLES: dict[str, ModuleType] = {
    "teams": teams,
    "gameweeks": gameweeks,
    "players": players,
    "fixtures": fixtures,
    "prices_daily": prices_daily,
    "player_gw": player_gw,
    "team_gw": team_gw,
    "my_entry_gw": my_entry_gw,
    "my_squad": my_squad,
    "top100_picks": top100_picks,
}


@dataclass(frozen=True)
class TableFingerprint:
    rows: int
    sha256: str
    columns: list[str]


def fingerprint(df: pl.DataFrame) -> TableFingerprint:
    digest = hashlib.sha256(df.write_csv().encode("utf-8")).hexdigest()
    return TableFingerprint(rows=df.height, sha256=digest, columns=df.columns)


@contextmanager
def _data_dir_override(path: Path | str | None):
    if path is None:
        yield
        return
    previous = os.environ.get("FPL_DATA_DIR")
    os.environ["FPL_DATA_DIR"] = str(path)
    try:
        yield
    finally:
        if previous is None:
            os.environ.pop("FPL_DATA_DIR", None)
        else:
            os.environ["FPL_DATA_DIR"] = previous


def build_silver(data_dir: Path | str | None = None) -> dict[str, TableFingerprint]:
    """Rebuild every implemented silver table from bronze. Raises SilverValidationError on failure.

    Nothing is written unless every implemented table validates.
    """
    with _data_dir_override(data_dir):
        ctx = BuildContext()
        for name, module in SILVER_TABLES.items():
            spec = table_spec(name, module)  # fails loudly if COLS / PK are missing
            try:
                df = module.build(ctx)
            except NotImplementedError:
                log.info("silver.%s: not implemented yet, skipped", name)
                continue
            if not spec.cols or not spec.pk:
                raise SilverValidationError(
                    name, f"module {module.__name__} built a table but COLS or PK is empty"
                )
            df = df.sort(spec.pk)
            ctx.tables[name] = validate(spec, df, ctx.tables)
            log.info("silver.%s: %d rows", name, df.height)
        return _write(ctx.tables)


def _write(tables: dict[str, pl.DataFrame]) -> dict[str, TableFingerprint]:
    out_dir = silver_dir()
    out_dir.mkdir(parents=True, exist_ok=True)
    prints = {name: fingerprint(df) for name, df in tables.items()}
    for name, df in tables.items():
        df.write_parquet(out_dir / f"{name}.parquet")
    con = duckdb.connect(str(duckdb_path()))
    try:
        con.execute("CREATE SCHEMA IF NOT EXISTS silver")
        for name in tables:
            parquet = (out_dir / f"{name}.parquet").as_posix().replace("'", "''")
            con.execute(
                f"CREATE OR REPLACE TABLE silver.{name} AS SELECT * FROM read_parquet('{parquet}')"
            )
    finally:
        con.close()
    manifest = {
        "built_at": datetime.now(UTC).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "tables": {name: asdict(fp) for name, fp in prints.items()},
    }
    (out_dir / MANIFEST_NAME).write_text(json.dumps(manifest, indent=2), encoding="utf-8")
    return prints


def main() -> int:
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(message)s")
    try:
        prints = build_silver()
    except SilverValidationError as exc:
        log.error("silver build failed: %s", exc)
        return 1
    for name, fp in prints.items():
        print(f"silver.{name}: {fp.rows} rows  sha256={fp.sha256[:12]}")
    print(f"data dir: {data_dir()}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
