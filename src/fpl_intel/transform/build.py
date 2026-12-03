"""Silver build: bronze -> validated silver Parquet + DuckDB `silver.*` tables.

`uv run python -m fpl_intel.transform.build [--team ID[,ID]]` (= `make build`). Builds every team
found in bronze; `--team` additionally asserts those teams are present. See docs/contracts/silver.md.
The whole silver layer is rebuilt on every run; builders read bronze only (via ingest/bronze.py).
"""

from __future__ import annotations

import argparse
import hashlib
import json
import logging
import os
import shutil
import time
from collections.abc import Sequence
from contextlib import contextmanager
from dataclasses import asdict, dataclass
from datetime import UTC, datetime
from pathlib import Path
from types import ModuleType

import duckdb
import polars as pl

from fpl_intel.paths import data_dir, duckdb_path, parse_team_ids, silver_dir
from fpl_intel.transform.context import BuildContext
from fpl_intel.transform.schemas import SilverValidationError, table_spec, validate
from fpl_intel.transform.silver import (
    entries,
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
KEEP_NAME = ".gitkeep"  # data/silver/.gitkeep is tracked in git; the atomic swap must keep it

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
    "entries": entries,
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


def build_silver(
    data_dir: Path | str | None = None, teams: Sequence[int] | None = None
) -> dict[str, TableFingerprint]:
    """Rebuild every implemented silver table from bronze. Raises SilverValidationError on failure.

    Nothing is written unless every implemented table validates. Per-team tables hold every team
    found in bronze; `teams` additionally requires those teams to be present (else it raises).
    """
    with _data_dir_override(data_dir):
        ctx = BuildContext(require_teams=tuple(teams or ()))
        ctx.team_ids()  # fail early on a requested team that cannot be built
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


def _retry_fs(action, attempts: int = 5):
    """Run a directory operation, retrying briefly: on Windows a rename/delete can fail while an
    indexer or virus scanner still holds a handle."""
    for attempt in range(attempts):
        try:
            return action()
        except PermissionError:
            if attempt == attempts - 1:
                raise
            time.sleep(0.1 * (attempt + 1))


def _recover_silver_dirs(parent: Path, live: Path) -> None:
    """Tidy after an interrupted build (silver contract v1.1 section 1).

    Leftover `silver.tmp-*` dirs are deleted. If `silver/` is missing but `silver.old-*` exists,
    the newest one is restored; any other `silver.old-*` is deleted.
    """
    for tmp in parent.glob(f"{live.name}.tmp-*"):
        shutil.rmtree(tmp, ignore_errors=True)
    olds = sorted(p for p in parent.glob(f"{live.name}.old-*") if p.is_dir())
    if olds and not live.exists():
        _retry_fs(lambda: olds[-1].rename(live))
        log.warning("silver/ was missing: restored %s", olds[-1].name)
        olds = olds[:-1]
    for old in olds:
        shutil.rmtree(old, ignore_errors=True)


def _replace_duckdb_tables(parquet_dir: Path, names: list[str]) -> None:
    """Replace every `silver.*` table and drop the ones no longer produced, in ONE transaction.

    CREATE TABLE AS copies the data, so no handle on the Parquet files survives the connection,
    which is closed before returning (Windows cannot rename a directory with open files).
    """
    con = duckdb.connect(str(duckdb_path()))
    try:
        con.execute("BEGIN TRANSACTION")
        try:
            con.execute("CREATE SCHEMA IF NOT EXISTS silver")
            for name in names:
                parquet = (parquet_dir / f"{name}.parquet").as_posix().replace("'", "''")
                con.execute(
                    f"CREATE OR REPLACE TABLE silver.{name} AS "
                    f"SELECT * FROM read_parquet('{parquet}')"
                )
            existing = con.execute(
                "SELECT table_name FROM information_schema.tables "
                "WHERE table_schema = 'silver' AND table_type = 'BASE TABLE'"
            ).fetchall()
            for (stale,) in existing:
                if stale not in names:
                    con.execute(f'DROP TABLE silver."{stale}"')
                    log.info("silver.%s: no longer produced, dropped", stale)
            con.execute("COMMIT")
        except BaseException:
            con.execute("ROLLBACK")
            raise
    finally:
        con.close()


def _write(tables: dict[str, pl.DataFrame]) -> dict[str, TableFingerprint]:
    """Atomic write (silver contract v1.1 section 1).

    Parquet + manifest go to `silver.tmp-{run}/`; DuckDB is updated in one transaction reading
    from there; only then is `silver/` swapped for the tmp dir. A failure before the swap leaves
    the previous `data/silver/` and the DuckDB tables untouched.
    """
    out_dir = silver_dir()
    parent = out_dir.parent
    parent.mkdir(parents=True, exist_ok=True)
    _recover_silver_dirs(parent, out_dir)

    run_id = f"{datetime.now(UTC):%Y%m%dT%H%M%S%f}-{os.getpid()}"
    tmp_dir = parent / f"{out_dir.name}.tmp-{run_id}"
    old_dir = parent / f"{out_dir.name}.old-{run_id}"
    prints = {name: fingerprint(df) for name, df in tables.items()}
    manifest = {
        "built_at": datetime.now(UTC).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "tables": {name: asdict(fp) for name, fp in prints.items()},
    }
    try:
        tmp_dir.mkdir()
        for name, df in tables.items():
            df.write_parquet(tmp_dir / f"{name}.parquet")
        (tmp_dir / MANIFEST_NAME).write_text(json.dumps(manifest, indent=2), encoding="utf-8")
        if (out_dir / KEEP_NAME).exists():  # the tracked placeholder must survive the swap
            (tmp_dir / KEEP_NAME).write_bytes((out_dir / KEEP_NAME).read_bytes())
        _replace_duckdb_tables(tmp_dir, list(tables))  # connection closed before the swap
        had_previous = out_dir.exists()
        if had_previous:
            _retry_fs(lambda: out_dir.rename(old_dir))
        try:
            _retry_fs(lambda: tmp_dir.rename(out_dir))
        except BaseException:
            if had_previous:
                old_dir.rename(out_dir)
            raise
    except BaseException:
        shutil.rmtree(tmp_dir, ignore_errors=True)
        raise
    shutil.rmtree(old_dir, ignore_errors=True)  # a leftover is cleaned by the next build
    return prints


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Build silver from bronze (every team in bronze).")
    parser.add_argument(
        "--team", default=None, help="comma-separated team ids that must be present in bronze"
    )
    args = parser.parse_args(argv)
    try:
        teams = parse_team_ids(args.team)
    except ValueError as exc:
        parser.error(str(exc))  # usage error: exit code 2
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(message)s")
    try:
        prints = build_silver(teams=teams)
    except SilverValidationError as exc:
        log.error("silver build failed: %s", exc)
        return 1
    for name, fp in prints.items():
        print(f"silver.{name}: {fp.rows} rows  sha256={fp.sha256[:12]}")
    print(f"data dir: {data_dir()}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
