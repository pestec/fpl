"""Bronze builders for silver tests: write runs with BronzeRun from the recorded API fixtures."""

from __future__ import annotations

import importlib.util
import json
from collections.abc import Callable
from pathlib import Path

import httpx
import pytest

from fpl_intel.ingest.bronze import BronzeRun

FIXTURE_API = Path(__file__).resolve().parents[1] / "fixtures" / "fpl" / "api"
BASE = "https://fantasy.premierleague.com/api"
DEFAULT_TS = "20261202T070000Z"

# Extension point: every `bronze_*.py` in this directory that defines `write(run: BronzeRun)` is
# called by `write_run` inside each bronze run, so a task that needs more bronze files (element
# summaries, entry picks, ...) adds its own `bronze_<name>.py` and never edits this file.
# Helpers are loaded by file path, so use absolute imports (`from tests.transform.conftest import
# ...`), not relative ones.
BRONZE_HELPER_DIR = Path(__file__).resolve().parent


def _bronze_helpers() -> list:
    helpers = []
    for path in sorted(BRONZE_HELPER_DIR.glob("bronze_*.py")):
        spec = importlib.util.spec_from_file_location(f"_bronze_helper_{path.stem}", path)
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        if hasattr(module, "write"):
            helpers.append(module.write)
    return helpers


def load_bootstrap() -> dict:
    return json.loads((FIXTURE_API / "bootstrap-static.json").read_text(encoding="utf-8"))


def load_fixtures() -> list[dict]:
    return json.loads((FIXTURE_API / "fixtures.json").read_text(encoding="utf-8"))


def _resp(url: str, obj) -> httpx.Response:
    return httpx.Response(
        200,
        content=json.dumps(obj).encode("utf-8"),
        request=httpx.Request("GET", url),
    )


def write_run(
    run_ts: str = DEFAULT_TS,
    *,
    gw: int = 13,
    bootstrap: dict | None = None,
    fixtures: list[dict] | None = None,
    mode: str = "daily",
) -> None:
    """Write one bronze run of bootstrap-static.json + fixtures.json (recorded unless given)."""
    boot = load_bootstrap() if bootstrap is None else bootstrap
    fx = load_fixtures() if fixtures is None else fixtures
    with BronzeRun("fpl", gw, run_ts, mode, 312597) as run:
        run.write("bootstrap-static.json", _resp(f"{BASE}/bootstrap-static/", boot))
        run.write("fixtures.json", _resp(f"{BASE}/fixtures/", fx))
        for helper in _bronze_helpers():
            helper(run)


@pytest.fixture
def bronze(data_dir) -> Callable[..., None]:
    """Writes the recorded bootstrap + fixtures as one run; returns `write_run` for extra runs."""
    write_run()
    return write_run


@pytest.fixture
def two_price_snapshots(data_dir) -> Callable[[str, str], dict]:
    """Write two bootstrap snapshots at the given run_ts; the later one has +1 on every price.

    Returns the base bootstrap for reference.
    """

    def _write(first_ts: str, second_ts: str) -> dict:
        boot = load_bootstrap()
        write_run(first_ts, bootstrap=boot)
        later = load_bootstrap()
        for el in later["elements"]:
            el["now_cost"] += 1
        write_run(second_ts, bootstrap=later)
        return boot

    return _write
