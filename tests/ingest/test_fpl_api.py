"""fpl_api.ingest against recorded fixtures. Offline: MockTransport, no sleeping."""

from __future__ import annotations

import hashlib
import json
import random
from datetime import UTC, datetime

import httpx
import pytest
from tests.conftest import FIXTURE_API, _serve, bronze_from_fixtures

from fpl_intel.ingest import fpl_api
from fpl_intel.ingest.bronze import list_runs
from fpl_intel.ingest.fpl_api import IngestAborted, ingest
from fpl_intel.ingest.http import ThrottledClient
from fpl_intel.paths import load_source_settings

NOW = datetime(2026, 12, 2, 7, 0, 0, tzinfo=UTC)
TEAM = 312597


def make_client(handler=_serve, **overrides) -> tuple[ThrottledClient, list[httpx.Request]]:
    seen: list[httpx.Request] = []

    def wrapped(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        return handler(request)

    settings = {**load_source_settings("fpl"), "top_n": 3, **overrides}
    client = ThrottledClient(
        settings,
        transport=httpx.MockTransport(wrapped),
        sleep=lambda _s: None,
        rng=random.Random(0),
    )
    return client, seen


def manifest_of(run_dir) -> dict:
    return json.loads((run_dir / "manifest.json").read_text(encoding="utf-8"))


def fixture_json(rel: str) -> dict:
    return json.loads((FIXTURE_API / rel).read_text(encoding="utf-8"))


def test_full_layout(data_dir) -> None:
    client, _ = make_client()
    run_dir = ingest("full", client=client, now=NOW)
    bootstrap = fixture_json("bootstrap-static.json")
    gw = next(e["id"] for e in bootstrap["events"] if e["is_current"])
    assert gw == 13
    assert run_dir == data_dir / "bronze" / "fpl" / "13" / "20261202T070000Z"

    manifest = manifest_of(run_dir)
    assert manifest["complete"] is True and manifest["errors"] == []
    assert manifest["mode"] == "full" and manifest["gw"] == 13 and manifest["team_id"] == TEAM
    assert manifest["run_ts"] == "20261202T070000Z"
    paths = {f["path"] for f in manifest["files"]}

    expected = {
        "bootstrap-static.json",
        "fixtures.json",
        f"entry/{TEAM}/entry.json",
        f"entry/{TEAM}/history.json",
        f"entry/{TEAM}/transfers.json",
        f"event-live/{gw}.json",
        "top100/standings/1.json",
    }
    expected |= {f"element-summary/{e['id']}.json" for e in bootstrap["elements"]}
    history = fixture_json(f"entry/{TEAM}/history.json")
    expected |= {f"entry/{TEAM}/picks/{r['event']}.json" for r in history["current"]}
    standings = fixture_json("leagues-classic/314/standings/page-1.json")
    top = [r["entry"] for r in standings["standings"]["results"]]
    assert len(top) == 3
    expected |= {f"top100/picks/{e}.json" for e in top}
    expected |= {f"top100/transfers/{e}.json" for e in top}
    assert paths == expected
    assert len([p for p in paths if p.startswith(f"entry/{TEAM}/picks/")]) == 13
    for rel in paths:
        assert (run_dir / rel).is_file()


def test_files_hold_exact_bytes_and_manifest_hashes(data_dir) -> None:
    client, _ = make_client()
    run_dir = ingest("full", client=client, now=NOW)
    for f in manifest_of(run_dir)["files"]:
        data = (run_dir / f["path"]).read_bytes()
        assert f["sha256"] == hashlib.sha256(data).hexdigest() and f["bytes"] == len(data)
    assert (run_dir / "bootstrap-static.json").read_bytes() == (
        FIXTURE_API / "bootstrap-static.json"
    ).read_bytes()
    assert (run_dir / f"entry/{TEAM}/picks/7.json").read_bytes() == (
        FIXTURE_API / f"entry/{TEAM}/event/7/picks.json"
    ).read_bytes()


def test_only_get_to_listed_public_endpoints(data_dir) -> None:
    client, seen = make_client()
    ingest("full", client=client, now=NOW)
    assert {r.method for r in seen} == {"GET"}
    assert all("authorization" not in r.headers and "cookie" not in r.headers for r in seen)
    assert all(r.url.host == "fantasy.premierleague.com" for r in seen)
    assert not any("login" in r.url.path for r in seen)


def test_daily_writes_only_bootstrap_and_fixtures(data_dir) -> None:
    client, seen = make_client()
    run_dir = ingest("daily", client=client, now=NOW)
    manifest = manifest_of(run_dir)
    assert manifest["mode"] == "daily" and manifest["complete"] is True
    assert {f["path"] for f in manifest["files"]} == {"bootstrap-static.json", "fixtures.json"}
    assert sorted(p.name for p in run_dir.iterdir()) == [
        "bootstrap-static.json",
        "fixtures.json",
        "manifest.json",
    ]
    assert len(seen) == 2


def test_second_run_new_dir_first_untouched(data_dir) -> None:
    client, _ = make_client()
    first = ingest("full", client=client, now=NOW)
    snapshot = {p: p.read_bytes() for p in first.rglob("*") if p.is_file()}
    later = datetime(2026, 12, 3, 7, 0, 5, tzinfo=UTC)
    second = ingest("full", client=client, now=later)
    assert second != first and second.name == "20261203T070005Z"
    assert {p: p.read_bytes() for p in first.rglob("*") if p.is_file()} == snapshot
    assert [r.run_ts for r in list_runs()] == ["20261202T070000Z", "20261203T070005Z"]


def test_same_second_run_refuses_to_reuse_directory(data_dir) -> None:
    client, _ = make_client()
    ingest("daily", client=client, now=NOW)
    with pytest.raises(FileExistsError):
        ingest("daily", client=client, now=NOW)


def test_gw_zero_before_season_start(data_dir) -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        resp = _serve(request)
        if request.url.path.endswith("/bootstrap-static/"):
            data = json.loads(resp.content)
            for e in data["events"]:
                e["is_current"] = False
            return httpx.Response(200, content=json.dumps(data).encode())
        return resp

    client, seen = make_client(handler)
    run_dir = ingest("full", client=client, now=NOW)
    assert run_dir.parent.name == "00"
    paths = {f["path"] for f in manifest_of(run_dir)["files"]}
    assert not any(p.startswith(("event-live/", "top100/picks/")) for p in paths)
    assert not any("/live/" in str(r.url) for r in seen)


def test_one_element_summary_404_recorded_rest_written(data_dir) -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path.endswith("/element-summary/4/"):
            return httpx.Response(404, content=b'{"detail":"Not found."}')
        return _serve(request)

    client, _ = make_client(handler)
    run_dir = ingest("full", client=client, now=NOW)
    manifest = manifest_of(run_dir)
    assert manifest["complete"] is False
    assert len(manifest["errors"]) == 1
    err = manifest["errors"][0]
    assert err["url"].endswith("/element-summary/4/") and err["error"] == "HTTP 404"
    assert not (run_dir / "element-summary" / "4.json").exists()
    paths = {f["path"] for f in manifest["files"]}
    assert "element-summary/4.json" not in paths
    n_elements = len(fixture_json("bootstrap-static.json")["elements"])
    assert len([p for p in paths if p.startswith("element-summary/")]) == n_elements - 1
    assert "top100/transfers/5333454.json" in paths


def test_element_summary_retry_exhaustion_recorded_and_run_continues(data_dir) -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path.endswith("/element-summary/4/"):
            return httpx.Response(503)
        return _serve(request)

    client, seen = make_client(handler)
    run_dir = ingest("full", client=client, now=NOW)
    manifest = manifest_of(run_dir)
    assert manifest["complete"] is False
    assert [e["attempts"] for e in manifest["errors"]] == [5]
    assert len([r for r in seen if r.url.path.endswith("/element-summary/4/")]) == 5
    assert "element-summary/8.json" in {f["path"] for f in manifest["files"]}


@pytest.mark.parametrize("failing", ["http404", "fetcherror"])
def test_bootstrap_failure_aborts_with_incomplete_manifest(data_dir, failing) -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path.endswith("/bootstrap-static/"):
            return httpx.Response(404 if failing == "http404" else 500)
        return _serve(request)

    client, seen = make_client(handler)
    with pytest.raises(IngestAborted):
        ingest("full", client=client, now=NOW)
    runs = list_runs()
    assert len(runs) == 1 and runs[0].complete is False and runs[0].files == set()
    manifest = manifest_of(runs[0].path)
    assert manifest["complete"] is False and len(manifest["errors"]) == 1
    assert manifest["errors"][0]["url"].endswith("/bootstrap-static/")
    assert manifest["errors"][0]["error"] == ("HTTP 404" if failing == "http404" else "HTTP 500")
    assert not any("/fixtures/" in str(r.url) or "/entry/" in str(r.url) for r in seen)


def test_fixtures_failure_aborts_after_bootstrap(data_dir) -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path.endswith("/fixtures/"):
            return httpx.Response(404)
        return _serve(request)

    client, seen = make_client(handler)
    with pytest.raises(IngestAborted):
        ingest("full", client=client, now=NOW)
    (run,) = list_runs()
    assert run.complete is False and run.files == {"bootstrap-static.json"}
    assert not any("/entry/" in str(r.url) for r in seen)


def test_config_driven_ids(data_dir, monkeypatch) -> None:
    monkeypatch.setattr(fpl_api, "load_team_id", lambda: 54837)

    def handler(request: httpx.Request) -> httpx.Response:
        return _serve(request)

    client, seen = make_client(handler, top100_league_id=314, top_n=2)
    run_dir = ingest("full", client=client, now=NOW)
    manifest = manifest_of(run_dir)
    assert manifest["team_id"] == 54837
    urls = [r.url.path for r in seen]
    assert "/api/entry/54837/" in urls
    assert not any(f"/entry/{TEAM}/" in u for u in urls)
    assert "/api/leagues-classic/314/standings/" in urls
    paths = {f["path"] for f in manifest["files"]}
    assert len([p for p in paths if p.startswith("top100/picks/")]) == 2  # top_n=2


def test_team_id_read_from_team_yaml() -> None:
    assert fpl_api.load_team_id() == TEAM


def test_standings_paginate_until_top_n_or_no_next(data_dir) -> None:
    page1 = fixture_json("leagues-classic/314/standings/page-1.json")
    rows = page1["standings"]["results"]
    pages = {
        1: {**page1, "standings": {"has_next": True, "page": 1, "results": rows[:2]}},
        2: {**page1, "standings": {"has_next": True, "page": 2, "results": rows[2:]}},
        3: {**page1, "standings": {"has_next": False, "page": 3, "results": rows[:1]}},
    }

    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path.endswith("/standings/"):
            n = int(request.url.params["page_standings"])
            return httpx.Response(200, content=json.dumps(pages[n]).encode())
        return _serve(request)

    # top_n=3: pages 1 and 2 suffice, page 3 is never requested
    client, seen = make_client(handler, top_n=3)
    run_dir = ingest("full", client=client, now=NOW)
    asked = [r.url.params["page_standings"] for r in seen if r.url.path.endswith("/standings/")]
    assert asked == ["1", "2"]
    paths = {f["path"] for f in manifest_of(run_dir)["files"]}
    assert {"top100/standings/1.json", "top100/standings/2.json"} <= paths
    assert "top100/standings/3.json" not in paths

    # top_n=10: stops at the first page with has_next false
    client, seen = make_client(handler, top_n=10)
    ingest("full", client=client, now=datetime(2026, 12, 4, tzinfo=UTC))
    asked = [r.url.params["page_standings"] for r in seen if r.url.path.endswith("/standings/")]
    assert asked == ["1", "2", "3"]


def test_standings_failure_is_recorded_and_run_continues(data_dir) -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        if "/standings/" in request.url.path:
            return httpx.Response(404)
        return _serve(request)

    client, _ = make_client(handler)
    run_dir = ingest("full", client=client, now=NOW)
    manifest = manifest_of(run_dir)
    assert manifest["complete"] is False and len(manifest["errors"]) == 1
    assert "element-summary/4.json" in {f["path"] for f in manifest["files"]}


def test_bronze_from_fixtures_helper(tmp_path) -> None:
    run_dir = bronze_from_fixtures(tmp_path)
    assert run_dir.is_relative_to(tmp_path / "bronze")
    manifest = manifest_of(run_dir)
    assert manifest["complete"] is True and manifest["mode"] == "full"
    assert len([f for f in manifest["files"] if f["path"].startswith("top100/picks/")]) == 3


def test_cli_modes(data_dir, monkeypatch, capsys) -> None:
    calls = []

    def fake_ingest(mode, client=None, now=None):
        calls.append(mode)
        client, _ = make_client()
        return real(mode, client=client, now=NOW)

    real = fpl_api.ingest
    monkeypatch.setattr(fpl_api, "ingest", fake_ingest)
    assert fpl_api.main(["--mode", "daily"]) == 0
    assert calls == ["daily"]
    assert "complete=True" in capsys.readouterr().out


def test_invalid_mode_rejected(data_dir) -> None:
    with pytest.raises(ValueError):
        ingest("weekly", client=make_client()[0])  # type: ignore[arg-type]
