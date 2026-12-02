"""Shared fixtures: a temp data root and a mock FPL API served from recorded fixtures."""

from __future__ import annotations

import random
import re
from pathlib import Path

import httpx
import pytest

FIXTURE_API = Path(__file__).resolve().parent / "fixtures" / "fpl" / "api"
_ENTRY_ROOT = re.compile(r"^entry/(\d+)$")
_STANDINGS = re.compile(r"^(leagues-classic/\d+/standings)$")


def fixture_file_for(url: httpx.URL) -> Path | None:
    """Map a request URL to its fixture file (bronze contract section 7), or None."""
    path = url.path
    if "/api/" not in path:
        return None
    rel = path.split("/api/", 1)[1].strip("/")
    query = url.query.decode() if url.query else ""
    if _STANDINGS.match(rel):
        m = re.fullmatch(r"page_standings=(\d+)", query)
        if not m:
            return None
        rel = f"{rel}/page-{m.group(1)}"
    elif query:
        return None
    elif _ENTRY_ROOT.match(rel):
        rel = f"{rel}/entry"
    target = FIXTURE_API / f"{rel}.json"
    return target if target.is_file() else None


def _serve(request: httpx.Request) -> httpx.Response:
    if request.method != "GET":
        return httpx.Response(405)
    target = fixture_file_for(request.url)
    if target is None:
        return httpx.Response(404, content=b'{"detail":"Not found."}')
    return httpx.Response(
        200, content=target.read_bytes(), headers={"Content-Type": "application/json"}
    )


@pytest.fixture
def fpl_mock_transport() -> httpx.MockTransport:
    """Serves tests/fixtures/fpl/api/ by URL path; 404 for anything unknown."""
    return httpx.MockTransport(_serve)


@pytest.fixture
def data_dir(tmp_path, monkeypatch) -> Path:
    """Point FPL_DATA_DIR at a fresh temp directory."""
    monkeypatch.setenv("FPL_DATA_DIR", str(tmp_path))
    return tmp_path


def bronze_from_fixtures(tmp_path: Path, monkeypatch: pytest.MonkeyPatch | None = None) -> Path:
    """Build a full bronze run under FPL_DATA_DIR=tmp_path from the recorded fixtures.

    Runs `ingest("full")` with the mock transport and top_n=3. Returns the run directory.
    Pass `monkeypatch` (or use the `data_dir` fixture) to keep FPL_DATA_DIR pointed at tmp_path
    afterwards; otherwise it is restored on return.
    """
    from fpl_intel.ingest.fpl_api import ingest
    from fpl_intel.ingest.http import ThrottledClient
    from fpl_intel.paths import load_source_settings

    def run() -> Path:
        settings = {**load_source_settings("fpl"), "top_n": 3}
        client = ThrottledClient(
            settings,
            transport=httpx.MockTransport(_serve),
            sleep=lambda _s: None,
            rng=random.Random(0),
        )
        return ingest("full", client=client)

    if monkeypatch is not None:
        monkeypatch.setenv("FPL_DATA_DIR", str(tmp_path))
        return run()
    with pytest.MonkeyPatch.context() as mp:
        mp.setenv("FPL_DATA_DIR", str(tmp_path))
        return run()
