"""Gold runs: `start_run` / `RunContext`, run-partitioned Parquet, `read_gold`, DuckDB views.

Layout (gold contract phase 2, section 0):
`data/gold/{table}/run_id={run_id}/part.parquet`, one partition per run, never rewritten once the
run is `complete`; `data/gold/runs/run_id={run_id}/part.parquet` is the run's own `gold.runs` row.
In-flight partitions live under `data/gold/_tmp/{run_id}/` and are moved into place by `finish()`.
"""

from __future__ import annotations

import contextlib
import json
import logging
import os
import shutil
import time
from collections.abc import Callable, Iterable, Mapping
from datetime import UTC, date, datetime
from pathlib import Path
from types import TracebackType
from typing import Any, Self

import duckdb
import polars as pl

from fpl_intel.paths import data_dir, duckdb_path, silver_dir
from fpl_intel.transform.gold import provenance
from fpl_intel.transform.gold.schemas import (
    GOLD_TABLES,
    LOG_TABLES,
    MODEL_MODULE,
    RUNS,
    GoldValidationError,
    table_spec,
    validate,
)

log = logging.getLogger("fpl_intel.gold")

MANIFEST_NAME = "_manifest.json"  # silver/_manifest.json
LAST_GW = 38
CAPTAIN_BASIS = "player"  # owner Q2
AVAILABILITY_NOTES = ("after_deadline",)
# Tables with one set of rows per FPL entry (decision runs): `read_gold` needs a team for them.
PER_TEAM_TABLES = (
    "sim_squad",
    "entry_state",
    "plans",
    "plan_moves",
    "lineup",
    "captain",
    "chip_values",
)
# Tables fed by both run kinds (player rows from projection runs, squad rows from decision runs).
MIXED_TABLES = ("sim_hist",)

# run ids that are `running` in this process (their `_tmp` dirs must survive the stale sweep)
_ACTIVE_RUNS: set[str] = set()


class GoldError(RuntimeError):
    """A gold run could not start, write or finish."""


class GoldNotFound(LookupError):
    """No (complete) run / partition matches the request."""


def gold_dir() -> Path:
    return data_dir() / "gold"


def partition_path(table: str, run_id: str) -> Path:
    return gold_dir() / table / f"run_id={run_id}" / "part.parquet"


def _tmp_dir(run_id: str) -> Path:
    return gold_dir() / "_tmp" / run_id


def _retry_fs(action: Callable[[], Any], attempts: int = 5) -> Any:
    """Windows can refuse a rename/delete briefly while an indexer holds a handle."""
    for attempt in range(attempts):
        try:
            return action()
        except PermissionError:
            if attempt == attempts - 1:
                raise
            time.sleep(0.1 * (attempt + 1))


def _write_parquet_atomic(df: pl.DataFrame, path: Path) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + ".tmp")
    df.write_parquet(tmp)
    _retry_fs(lambda: os.replace(tmp, path))


# --- silver metadata ------------------------------------------------------------------------


def read_silver_meta(tables: Iterable[str] | None = None) -> tuple[dict[str, str], datetime, str]:
    """(fingerprints {table: sha256}, built_at, bootstrap bronze run_ts) from `data/silver/`.

    `tables` limits which silver tables count as run inputs (default: every table in the
    manifest). A name missing from the manifest fails loudly.
    """
    manifest_path = silver_dir() / MANIFEST_NAME
    if not manifest_path.is_file():
        raise GoldError(f"silver manifest not found: {manifest_path} (run `make build` first)")
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    available = {name: fp["sha256"] for name, fp in manifest["tables"].items()}
    wanted = sorted(available) if tables is None else sorted(set(tables))
    missing = [t for t in wanted if t not in available]
    if missing:
        raise GoldError(f"silver tables not in {MANIFEST_NAME}: {missing}")
    built_at = datetime.strptime(manifest["built_at"], "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=UTC)
    teams = silver_dir() / "teams.parquet"
    if not teams.is_file():
        raise GoldError(f"silver teams table not found: {teams}")
    # silver.teams is built from the latest bootstrap, so its bronze_run_ts names that run
    bootstrap_ts = pl.read_parquet(teams, columns=["bronze_run_ts"])["bronze_run_ts"].max()
    return {t: available[t] for t in wanted}, built_at, str(bootstrap_ts)


# --- the run --------------------------------------------------------------------------------


class RunContext:
    """One gold run. Use as a context manager (`with start_run(...) as run:`)."""

    def __init__(self, row: dict[str, Any], model_versions: Mapping[str, str]) -> None:
        self._row = row
        self.model_versions = dict(model_versions)
        self._tables: dict[str, Path] = {}
        self._state = "running"  # running -> complete | failed
        _ACTIVE_RUNS.add(row["run_id"])

    # read-only views of the run's identity
    @property
    def run_id(self) -> str:
        return self._row["run_id"]

    @property
    def inputs_hash(self) -> str:
        return self._row["inputs_hash"]

    @property
    def kind(self) -> str:
        return self._row["run_kind"]

    @property
    def team_id(self) -> int | None:
        return self._row["team_id"]

    @property
    def as_of_gw(self) -> int:
        return self._row["as_of_gw"]

    @property
    def target_gw(self) -> int:
        return self._row["target_gw"]

    @property
    def gw_from(self) -> int:
        return self._row["gw_from"]

    @property
    def gw_to(self) -> int:
        return self._row["gw_to"]

    @property
    def n_sims(self) -> int:
        return self._row["n_sims"]

    @property
    def seed(self) -> int:
        return self._row["seed"]

    @property
    def haul_min_pts(self) -> int:
        return self._row["haul_min_pts"]

    @property
    def blank_max_pts(self) -> int:
        return self._row["blank_max_pts"]

    @property
    def projection_run_id(self) -> str | None:
        return self._row["projection_run_id"]

    @property
    def status(self) -> str:
        return self._state

    def row(self) -> dict[str, Any]:
        """The `gold.runs` row as it stands (status reflects the current state)."""
        return {**self._row, "status": self._state}

    def set_availability(self, snapshot: date, note: str | None = None) -> None:
        """Record the `prices_daily` date the run's availability came from (contract section 0).

        `note` is None, or `after_deadline` when no snapshot before the deadline existed.
        """
        if self._state != "running":
            raise GoldError(f"run {self.run_id} is {self._state}; cannot set availability")
        if note is not None and note not in AVAILABILITY_NOTES:
            raise ValueError(f"availability_note must be None or one of {AVAILABILITY_NOTES}")
        self._row["availability_snapshot"] = snapshot
        self._row["availability_note"] = note

    def write(self, table: str, df: pl.DataFrame) -> None:
        """Validate `df` against the contract, add provenance, sort by PK, stage the partition."""
        if self._state != "running":
            raise GoldError(f"run {self.run_id} is {self._state}; cannot write {table}")
        if table == "runs" or table not in GOLD_TABLES:
            raise GoldValidationError(
                table, "not a table a run can write", f"allowed: {sorted(GOLD_TABLES)}"
            )
        if table in self._tables:
            raise GoldError(f"gold.{table} already written in run {self.run_id}")
        spec = GOLD_TABLES[table]
        df = self._with_provenance(spec.name, df)
        df = validate(spec, df).sort(spec.sort_key)
        target = _tmp_dir(self.run_id) / f"{table}.parquet"
        target.parent.mkdir(parents=True, exist_ok=True)
        df.write_parquet(target)
        self._tables[table] = target

    def _with_provenance(self, table: str, df: pl.DataFrame) -> pl.DataFrame:
        adds: list[pl.Expr] = []
        for name, value in (("run_id", self.run_id), ("inputs_hash", self.inputs_hash)):
            if name in df.columns:
                bad = df.filter(pl.col(name) != value).height if df.height else 0
                if bad or df[name].null_count():
                    raise GoldValidationError(table, f"{name} does not match the run", value)
            else:
                adds.append(pl.lit(value, dtype=pl.Utf8).alias(name))
        if "model_version" not in df.columns:
            module = MODEL_MODULE[table]
            if module not in self.model_versions:
                raise GoldValidationError(
                    table,
                    "model_version missing",
                    f"not in the frame and run model_versions has no {module!r}",
                )
            adds.append(
                pl.lit(str(self.model_versions[module]), dtype=pl.Utf8).alias("model_version")
            )
        return df.with_columns(adds) if adds else df

    # --- lifecycle -------------------------------------------------------------------------

    def finish(self) -> None:
        """Move the staged partitions into place and mark the run `complete`."""
        if self._state != "running":
            raise GoldError(f"run {self.run_id} is already {self._state}")
        moved: list[Path] = []
        try:
            for table, staged in self._tables.items():
                final = partition_path(table, self.run_id)
                if final.exists():
                    raise GoldError(f"partition already exists, never rewritten: {final}")
                final.parent.mkdir(parents=True, exist_ok=True)
                _retry_fs(lambda s=staged, f=final: os.replace(s, f))
                moved.append(final)
            self._write_row("complete")
        except BaseException:
            for final in moved:
                shutil.rmtree(final.parent, ignore_errors=True)
            raise
        self._state = "complete"
        _ACTIVE_RUNS.discard(self.run_id)
        self._cleanup_tmp()
        refresh_views()

    def fail(self) -> None:
        """Mark the run `failed` and drop everything staged (no partition under the final path)."""
        if self._state != "running":
            return
        self._cleanup_tmp()
        self._state = "failed"
        _ACTIVE_RUNS.discard(self.run_id)
        try:
            self._write_row("failed")
        finally:
            refresh_views()

    def _write_row(self, status: str) -> None:
        row = {**self._row, "status": status}
        df = pl.DataFrame([row], schema=RUNS.schema)
        df = validate(RUNS, df)
        _write_parquet_atomic(df, partition_path("runs", self.run_id))

    def _cleanup_tmp(self) -> None:
        shutil.rmtree(_tmp_dir(self.run_id), ignore_errors=True)
        tmp_root = gold_dir() / "_tmp"
        with contextlib.suppress(OSError):
            tmp_root.rmdir()  # only when empty

    def __enter__(self) -> Self:
        return self

    def __exit__(
        self,
        exc_type: type[BaseException] | None,
        exc: BaseException | None,
        tb: TracebackType | None,
    ) -> bool:
        if exc_type is not None:
            log.error("gold run %s failed: %r", self.run_id, exc)
            self.fail()
            return False
        try:
            self.finish()
        except BaseException:
            self.fail()
            raise
        return False


def start_run(
    kind: str,
    target_gw: int,
    as_of_gw: int,
    team_id: int | None = None,
    projection_run_id: str | None = None,
    model_role: str = "champion",
    model_versions: Mapping[str, str] | None = None,
    *,
    n_sims: int | None = None,
    seed: int | None = None,
    silver_tables: Iterable[str] | None = None,
    availability_snapshot: date | None = None,
    availability_note: str | None = None,
    now: datetime | None = None,
) -> RunContext:
    """Open a run: compute the inputs hash, claim the run id, write a `running` row.

    `n_sims` / `seed` default to `config/team.yaml: sim` (pass `n_sims=0` for a run with no sim).
    A `projection` run has no team; a `decision` run needs one and a `projection_run_id` that is
    a complete projection run for the same `target_gw`. Stale `_tmp` dirs are swept first.
    `availability_snapshot` / `availability_note` can also be set later with
    `RunContext.set_availability`. Horizon = `team.yaml:
    horizon_gws` from `target_gw`, capped at GW38.
    """
    if kind not in provenance.RUN_KINDS:
        raise ValueError(f"run kind must be one of {provenance.RUN_KINDS}, got {kind!r}")
    if kind == "projection" and (team_id is not None or projection_run_id is not None):
        raise ValueError("a projection run has no team_id / projection_run_id")
    if kind == "decision" and team_id is None:
        raise ValueError("a decision run needs a team_id")
    if kind == "decision" and projection_run_id is None:
        raise ValueError("a decision run needs a projection_run_id")
    if availability_note is not None and availability_note not in AVAILABILITY_NOTES:
        raise ValueError(f"availability_note must be None or one of {AVAILABILITY_NOTES}")
    if not 1 <= target_gw <= LAST_GW or not 0 <= as_of_gw <= LAST_GW:
        raise ValueError(f"gameweeks out of range: target_gw={target_gw}, as_of_gw={as_of_gw}")
    versions = {str(k): str(v) for k, v in (model_versions or {}).items()}
    if projection_run_id is not None:
        _check_projection_link(projection_run_id, target_gw)

    moment = (now if now is not None else datetime.now(UTC)).astimezone(UTC).replace(microsecond=0)
    params = provenance.load_params()
    rules = provenance.load_rules()
    team_cfg = provenance.load_team()
    sim_cfg = team_cfg.get("sim", {})
    n_sims = int(sim_cfg["n_sims"]) if n_sims is None else int(n_sims)
    seed = int(sim_cfg["seed"]) if seed is None else int(seed)
    horizon = int(team_cfg["horizon_gws"])
    fingerprints, built_at, bootstrap_ts = read_silver_meta(silver_tables)
    sim_params = params["sim"]  # KeyError = params.yaml lacks sim.haul_min_pts etc: fail loudly

    run_id = provenance.new_run_id(kind, target_gw, team_id, moment)
    sweep_stale_tmp()
    ihash = provenance.inputs_hash(
        silver=fingerprints,
        params=params,
        rules=rules,
        team=team_cfg,
        as_of_gw=as_of_gw,
        target_gw=target_gw,
        n_sims=n_sims,
        seed=seed,
        team_id=team_id,
    )
    row: dict[str, Any] = {
        "run_id": run_id,
        "run_kind": kind,
        "team_id": team_id,
        "projection_run_id": projection_run_id,
        "as_of_gw": as_of_gw,
        "target_gw": target_gw,
        "gw_from": target_gw,
        "gw_to": min(LAST_GW, target_gw + horizon - 1),
        "status": "running",
        "created_at": moment,
        "model_versions": json.dumps(versions, sort_keys=True, separators=(",", ":")),
        "model_role": model_role,
        "params_version": str(params["version"]),
        "rules_season": str(rules["season"]),
        "inputs_hash": ihash,
        "silver_built_at": built_at,
        "silver_bootstrap_run_ts": bootstrap_ts,
        "availability_snapshot": availability_snapshot,
        "availability_note": availability_note,
        "n_sims": n_sims,
        "seed": seed,
        "haul_min_pts": int(sim_params["haul_min_pts"]),
        "blank_max_pts": int(sim_params["blank_max_pts"]),
        "captain_threshold_basis": CAPTAIN_BASIS,
        "git_commit": provenance.git_commit(),
        "logged_at": None,
    }
    _claim_run(run_id)
    run = RunContext(row, versions)
    try:
        run._write_row("running")
    except BaseException:
        _ACTIVE_RUNS.discard(run_id)
        _release_claim(run_id)
        raise
    return run


def _claim_run(run_id: str) -> None:
    """Exclusively create `runs/run_id=.../`: of two writers racing for one id, one wins."""
    claim = partition_path("runs", run_id).parent
    claim.parent.mkdir(parents=True, exist_ok=True)
    try:
        claim.mkdir()
    except FileExistsError:
        raise GoldError(f"run id collision, refusing to reuse {run_id}") from None


def _release_claim(run_id: str) -> None:
    shutil.rmtree(partition_path("runs", run_id).parent, ignore_errors=True)


def _check_projection_link(projection_run_id: str, target_gw: int) -> None:
    runs = read_runs().filter(pl.col("run_id") == projection_run_id)
    if runs.height == 0:
        raise GoldError(f"projection run {projection_run_id} not found")
    row = runs.row(0, named=True)
    if row["run_kind"] != "projection" or row["status"] != "complete":
        raise GoldError(
            f"run {projection_run_id} is a {row['status']} {row['run_kind']} run; "
            "a decision run needs a complete projection run"
        )
    if row["target_gw"] != target_gw:
        raise GoldError(
            f"projection run {projection_run_id} targets GW{row['target_gw']}, "
            f"but this decision run targets GW{target_gw}"
        )


def sweep_stale_tmp() -> list[str]:
    """Remove `_tmp/{run_id}` dirs whose run is not `running` in this process; return the ids.

    A run killed mid-flight leaves its staged files behind; nothing else would ever delete them.
    """
    root = gold_dir() / "_tmp"
    removed: list[str] = []
    if not root.is_dir():
        return removed
    for child in sorted(root.iterdir()):
        if child.name in _ACTIVE_RUNS:
            continue
        shutil.rmtree(child, ignore_errors=True)
        removed.append(child.name)
        log.warning("removed stale staging dir for run %s", child.name)
    with contextlib.suppress(OSError):
        root.rmdir()
    return removed


# --- reading --------------------------------------------------------------------------------


def read_runs() -> pl.DataFrame:
    """Every `gold.runs` row (all statuses), sorted by run_id (= chronological)."""
    files = sorted((gold_dir() / "runs").glob("run_id=*/part.parquet"))
    if not files:
        return pl.DataFrame(schema=RUNS.schema)
    return pl.concat([pl.read_parquet(f) for f in files]).sort("run_id")


def latest_complete_run(
    table: str | None = None, kind: str | None = None, team_id: int | None = None
) -> str | None:
    """Newest complete run id (writing `table`, of `kind`, for `team_id`, when given), or None."""
    runs = read_runs().filter(pl.col("status") == "complete")
    if kind is not None:
        runs = runs.filter(pl.col("run_kind") == kind)
    if team_id is not None:
        runs = runs.filter(pl.col("team_id") == team_id)
    for run_id in reversed(runs["run_id"].to_list()):
        if table is None or table == "runs" or partition_path(table, run_id).is_file():
            return run_id
    return None


def read_gold(
    table: str,
    run_id: str | None = None,
    team_id: int | None = None,
    kind: str | None = None,
) -> pl.DataFrame:
    """Rows of `gold.{table}` of one complete run.

    With `run_id`: that run (it must be complete; `gold.runs` rows of any status can be read by
    id). Without: the latest complete run that wrote the table, restricted to `kind`
    (`projection` / `decision`) and `team_id` when given. Per-team tables (`sim_squad`) need a
    `team_id` when `run_id` is omitted, and so does `sim_hist` unless `kind` is given (it holds
    player rows from projection runs and squad rows from decision runs): otherwise raises
    `GoldError` rather than return another team's rows. `team_id` also filters rows of tables
    that have a `team_id` column.
    """
    spec = table_spec(table)  # unknown table fails loudly
    if kind is not None and kind not in provenance.RUN_KINDS:
        raise ValueError(f"kind must be one of {provenance.RUN_KINDS}, got {kind!r}")
    if run_id is None:
        if table in PER_TEAM_TABLES and team_id is None:
            raise GoldError(f"gold.{table} is per team: pass team_id (or run_id)")
        if table in MIXED_TABLES and team_id is None and kind is None:
            raise GoldError(f"gold.{table} mixes run kinds: pass team_id, kind or run_id")
        run_id = latest_complete_run(table, kind=kind, team_id=team_id)
        if run_id is None:
            raise GoldNotFound(
                f"no complete run has written gold.{table}"
                + (f" (kind={kind}, team_id={team_id})" if kind or team_id else "")
            )
    elif table != "runs":
        row = read_runs().filter(pl.col("run_id") == run_id)
        if row.height == 0 or row["status"][0] != "complete":
            raise GoldNotFound(f"run {run_id} is not a complete run")
        if team_id is not None and row["team_id"][0] != team_id:
            raise GoldNotFound(f"run {run_id} is not a run for team {team_id}")
        if kind is not None and row["run_kind"][0] != kind:
            raise GoldNotFound(f"run {run_id} is not a {kind} run")
    path = partition_path(table, run_id)
    if not path.is_file():
        raise GoldNotFound(f"gold.{table} has no partition for run {run_id}")
    df = pl.read_parquet(path)
    if team_id is not None and "team_id" in spec.names:
        df = df.filter(pl.col("team_id") == team_id)
    return df


# --- DuckDB views ---------------------------------------------------------------------------


def _sql_glob(root: Path) -> str:
    return (root / "run_id=*" / "part.parquet").as_posix().replace("'", "''")


def refresh_views() -> list[str]:
    """(Re)create `gold.{table}` views over the partitions of `complete` runs. Returns view names.

    `gold.runs` lists every run, whatever its status; the data views hide partitions of runs
    that are `running` or `failed` (e.g. a process killed mid-finish).

    Best effort: the Parquet partitions are the source of truth, so a locked DuckDB file only
    logs a warning (call again later).
    """
    names: list[str] = []
    try:
        con = duckdb.connect(str(duckdb_path()))
    except duckdb.Error as exc:
        log.warning("gold views not refreshed (DuckDB unavailable): %s", exc)
        return names
    try:
        con.execute("CREATE SCHEMA IF NOT EXISTS gold")
        for table in ("runs", *GOLD_TABLES, *LOG_TABLES):
            root = gold_dir() / table
            if not any(root.glob("run_id=*/part.parquet")):
                continue
            glob = _sql_glob(root)
            where = ""
            if table != "runs":  # only runs that finished: a killed run may leave partitions
                runs_glob = _sql_glob(gold_dir() / "runs")
                where = (
                    " WHERE run_id IN (SELECT run_id FROM read_parquet("
                    f"'{runs_glob}', hive_partitioning=true, union_by_name=true) "
                    "WHERE status = 'complete')"
                )
            con.execute(
                f"CREATE OR REPLACE VIEW gold.{table} AS "
                f"SELECT * FROM read_parquet('{glob}', hive_partitioning=true, union_by_name=true)"
                f"{where}"
            )
            names.append(f"gold.{table}")
    finally:
        con.close()
    return names
