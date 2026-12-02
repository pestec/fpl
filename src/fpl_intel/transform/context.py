"""Build context and the generic JSON-records -> typed polars frame extractor."""

from __future__ import annotations

import json
from collections.abc import Callable, Iterable
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import polars as pl

from fpl_intel.ingest.bronze import RunInfo, latest_file
from fpl_intel.transform.schemas import TABLE_COLS, Col, SilverValidationError


@dataclass
class BuildContext:
    """Passed to every builder. `tables` holds silver tables built earlier in the same run."""

    tables: dict[str, pl.DataFrame] = field(default_factory=dict)
    _json_cache: dict[str, tuple[RunInfo, Any]] = field(default_factory=dict)

    def latest_json(self, table: str, rel_path: str, source: str = "fpl") -> tuple[RunInfo, Any]:
        """Parsed latest bronze copy of `rel_path` (read through the bronze reader)."""
        if rel_path not in self._json_cache:
            found = latest_file(rel_path, source)
            if found is None:
                raise SilverValidationError(table, "bronze input missing", rel_path)
            run, path = found
            self._json_cache[rel_path] = (run, read_json(path))
        return self._json_cache[rel_path]


def read_json(path: Path) -> Any:
    return json.loads(path.read_text(encoding="utf-8"))


def parse_ts(value: str) -> datetime:
    return datetime.fromisoformat(value.replace("Z", "+00:00")).astimezone(UTC)


def run_ts_to_datetime(run_ts: str) -> datetime:
    return datetime.strptime(run_ts, "%Y%m%dT%H%M%SZ").replace(tzinfo=UTC)


def _convert(dtype: Any, value: Any) -> Any:
    if value is None:
        return None
    if dtype == pl.Int32:
        if isinstance(value, bool):
            raise TypeError("bool where an integer was expected")
        return int(value)
    if dtype == pl.Float64:
        return float(value)
    if dtype == pl.Boolean:
        if not isinstance(value, bool):
            raise TypeError("expected a boolean")
        return value
    if dtype == pl.Utf8:
        if not isinstance(value, str):
            raise TypeError("expected a string")
        return value
    if dtype == pl.Date:
        return value
    if isinstance(value, datetime):
        return value
    return parse_ts(value)  # Datetime UTC


def extract(
    table: str,
    records: Iterable[dict],
    computed: dict[str, Callable[[dict], Any]] | None = None,
) -> pl.DataFrame:
    """Build the typed frame for `table` from API records using `TABLE_COLS[table]`.

    A missing source key in any record raises (schema drift fails loudly); extra keys are ignored.
    `computed` supplies the columns whose `src` is None (called with the record).
    """
    computed = computed or {}
    cols: list[Col] = TABLE_COLS[table]
    data: dict[str, list] = {c.name: [] for c in cols}
    for i, rec in enumerate(records):
        for c in cols:
            key = c.source_key
            try:
                if key is None:
                    if c.name not in computed:
                        raise SilverValidationError(table, f"no builder for column {c.name!r}")
                    raw = computed[c.name](rec)
                else:
                    if key not in rec:
                        raise SilverValidationError(
                            table, "missing required API field", f"{key!r} (record #{i})"
                        )
                    raw = rec[key]
                data[c.name].append(_convert(c.dtype, raw))
            except SilverValidationError:
                raise
            except (TypeError, ValueError, KeyError) as exc:
                raise SilverValidationError(
                    table, "bad value", f"column {c.name!r} (record #{i}): {exc}"
                ) from exc
    return pl.DataFrame(data, schema={c.name: c.dtype for c in cols})
