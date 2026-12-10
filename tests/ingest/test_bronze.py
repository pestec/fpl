"""Bronze writer/reader, data root and recorded-fixture checks. Offline."""

from __future__ import annotations

import hashlib
import json
from pathlib import Path

import httpx
import pytest

from fpl_intel.ingest.bronze import (
    BronzeRun,
    all_files,
    latest_file,
    latest_files_glob,
    list_runs,
)
from fpl_intel.ingest.http import ThrottledClient
from fpl_intel.paths import data_dir

FIXTURE_API = Path(__file__).resolve().parents[1] / "fixtures" / "fpl" / "api"
URL = "https://fantasy.premierleague.com/api/bootstrap-static/"


def resp(content: bytes = b'{"a": 1,  "b": [2]}\n', url: str = URL, status: int = 200):
    request = httpx.Request("GET", url)
    return httpx.Response(status, content=content, request=request)


def make_run(gw=13, ts="20261202T070000Z", mode="full", files=()):
    with BronzeRun("fpl", gw, ts, mode, 312597) as run:
        for rel in files:
            run.write(rel, resp(rel.encode()))
    return run


def test_data_dir_honours_env(monkeypatch, tmp_path) -> None:
    monkeypatch.setenv("FPL_DATA_DIR", str(tmp_path))
    assert data_dir() == tmp_path
    monkeypatch.delenv("FPL_DATA_DIR")
    assert data_dir().name == "data"


def test_writes_exact_bytes_and_layout(data_dir) -> None:
    raw = b'{"z":1,\n   "a" : [1,2]}'  # deliberately not canonical JSON
    with BronzeRun("fpl", 3, "20261202T070000Z", "daily", 1) as run:
        run.write("entry/1/entry.json", resp(raw))
    expected = data_dir / "bronze" / "fpl" / "03" / "20261202T070000Z" / "entry" / "1"
    expected = expected / "entry.json"
    assert expected.read_bytes() == raw
    assert (run.path / "manifest.json").exists()


def test_manifest_contents_and_sha256(data_dir) -> None:
    raw = b'{"x": 1}'
    with BronzeRun("fpl", 13, "20261202T070000Z", "full", 312597) as run:
        run.write("bootstrap-static.json", resp(raw))
    manifest = json.loads((run.path / "manifest.json").read_text())
    assert manifest["schema_version"] == 2
    assert manifest["complete"] is True
    assert manifest["gw"] == 13 and manifest["team_id"] == 312597 and manifest["mode"] == "full"
    assert manifest["team_ids"] == [312597]  # a bare team_id (v1 call style) is team_ids=[id]
    assert manifest["started_at"] == "2026-12-02T07:00:00Z"
    entry = manifest["files"][0]
    assert entry["path"] == "bootstrap-static.json"
    assert entry["url"] == URL and entry["status"] == 200 and entry["bytes"] == len(raw)
    assert entry["sha256"] == hashlib.sha256(raw).hexdigest()
    assert entry["sha256"] == hashlib.sha256((run.path / entry["path"]).read_bytes()).hexdigest()
    assert manifest["errors"] == []


def test_refuses_overwrite(data_dir) -> None:
    with BronzeRun("fpl", 1, "20261202T070000Z", "full", 1) as run:
        run.write("fixtures.json", resp(b"[]"))
        with pytest.raises(FileExistsError):
            run.write("fixtures.json", resp(b"[1]"))
        assert (run.path / "fixtures.json").read_bytes() == b"[]"


def test_same_run_dir_cannot_be_reused(data_dir) -> None:
    make_run(files=["a.json"])
    with pytest.raises(FileExistsError), BronzeRun("fpl", 13, "20261202T070000Z", "full", 1):
        pass


@pytest.mark.parametrize("bad", ["../x.json", "/abs.json", ""])
def test_rejects_paths_outside_run(data_dir, bad) -> None:
    with BronzeRun("fpl", 1, "20261202T070000Z", "full", 1) as run, pytest.raises(ValueError):
        run.write(bad, resp())


def test_exception_writes_incomplete_manifest_and_reraises(data_dir) -> None:
    with (
        pytest.raises(RuntimeError, match="boom"),
        BronzeRun("fpl", 13, "20261202T070000Z", "full", 1) as run,
    ):
        run.write("bootstrap-static.json", resp())
        raise RuntimeError("boom")
    manifest = json.loads((run.path / "manifest.json").read_text())
    assert manifest["complete"] is False
    assert manifest["errors"][-1] == {"url": "", "error": "RuntimeError: boom", "attempts": 0}
    assert [f["path"] for f in manifest["files"]] == ["bootstrap-static.json"]


def test_manifest_write_failure_does_not_mask_original_exception(data_dir, monkeypatch) -> None:
    def broken(self) -> None:
        raise OSError("disk full")

    monkeypatch.setattr(BronzeRun, "_write_manifest", broken)
    with (
        pytest.raises(RuntimeError, match="boom") as info,
        BronzeRun("fpl", 13, "20261202T070000Z", "full", 1),
    ):
        raise RuntimeError("boom")
    assert any("disk full" in n for n in info.value.__notes__)


def test_manifest_write_failure_without_exception_raises(data_dir, monkeypatch) -> None:
    def broken(self) -> None:
        raise OSError("disk full")

    monkeypatch.setattr(BronzeRun, "_write_manifest", broken)
    with (
        pytest.raises(OSError, match="disk full"),
        BronzeRun("fpl", 13, "20261202T070000Z", "full", 1),
    ):
        pass


def test_record_error_makes_run_incomplete(data_dir) -> None:
    with BronzeRun("fpl", 13, "20261202T070000Z", "full", 1) as run:
        run.record_error("https://x/y/", "HTTP 404", 1)
    manifest = json.loads((run.path / "manifest.json").read_text())
    assert manifest["complete"] is False
    assert manifest["errors"] == [{"url": "https://x/y/", "error": "HTTP 404", "attempts": 1}]
    assert list_runs()[0].complete is False


def test_readers_ignore_manifestless_runs_and_order_by_run_ts(data_dir) -> None:
    make_run(ts="20261203T070000Z", files=["bootstrap-static.json"])
    make_run(ts="20261201T070000Z", gw=12, files=["bootstrap-static.json", "fixtures.json"])
    crashed = data_dir / "bronze" / "fpl" / "13" / "20261204T070000Z"
    crashed.mkdir(parents=True)
    (crashed / "bootstrap-static.json").write_bytes(b"{}")

    runs = list_runs()
    assert [r.run_ts for r in runs] == ["20261201T070000Z", "20261203T070000Z"]
    assert runs[0].gw == 12 and runs[0].mode == "full" and runs[0].complete is True
    assert runs[0].files == {"bootstrap-static.json", "fixtures.json"}
    assert isinstance(runs[0].path, Path)

    info, path = latest_file("bootstrap-static.json")
    assert info.run_ts == "20261203T070000Z"
    assert path == info.path / "bootstrap-static.json"
    assert [r.run_ts for r, _ in all_files("bootstrap-static.json")] == [
        "20261201T070000Z",
        "20261203T070000Z",
    ]
    assert latest_file("fixtures.json")[0].run_ts == "20261201T070000Z"
    assert latest_file("nope.json") is None
    assert all_files("nope.json") == []


def test_list_runs_empty_when_no_bronze(data_dir) -> None:
    assert list_runs() == []
    assert list_runs("other") == []


def test_latest_files_glob_newest_copy_per_path(data_dir) -> None:
    make_run(ts="20261201T070000Z", files=["element-summary/1.json", "element-summary/2.json"])
    make_run(ts="20261202T070000Z", files=["element-summary/2.json", "element-summary/3.json"])
    make_run(ts="20261203T070000Z", files=["fixtures.json"])
    found = latest_files_glob("element-summary/*.json")
    assert list(found) == [
        "element-summary/1.json",
        "element-summary/2.json",
        "element-summary/3.json",
    ]
    assert found["element-summary/1.json"][0].run_ts == "20261201T070000Z"
    assert found["element-summary/2.json"][0].run_ts == "20261202T070000Z"
    assert found["element-summary/3.json"][1].read_bytes() == b"element-summary/3.json"


# --- recorded fixtures and mock transport -------------------------------------------------------


def client_for(transport) -> ThrottledClient:
    return ThrottledClient(transport=transport, sleep=lambda s: None, clock=lambda: 0.0)


def test_mock_transport_serves_fixtures_by_url(fpl_mock_transport) -> None:
    client = client_for(fpl_mock_transport)
    boot = client.get("bootstrap-static/")
    assert boot.status_code == 200
    assert boot.content == (FIXTURE_API / "bootstrap-static.json").read_bytes()
    assert len(boot.json()["teams"]) == 20
    assert client.get("entry/312597/").json()["id"] == 312597
    assert client.get("entry/312597/history/").status_code == 200
    assert client.get("entry/312597/transfers/").status_code == 200
    assert client.get("event/13/live/").status_code == 200
    page = client.get("leagues-classic/314/standings/?page_standings=1").json()
    assert page["standings"]["has_next"] is False
    assert len(page["standings"]["results"]) == 3
    el = boot.json()["elements"][0]["id"]
    assert client.get(f"element-summary/{el}/").status_code == 200


def test_mock_transport_404s_unknown_paths(fpl_mock_transport) -> None:
    client = client_for(fpl_mock_transport)
    assert client.get("element-summary/99999/").status_code == 404
    assert client.get("nonsense/").status_code == 404
    assert client.get("leagues-classic/314/standings/?page_standings=2").status_code == 404
    assert client.get("bootstrap-static/?foo=1").status_code == 404


def test_fixtures_are_trimmed_consistently() -> None:
    boot = json.loads((FIXTURE_API / "bootstrap-static.json").read_text(encoding="utf-8"))
    ids = {e["id"] for e in boot["elements"]}
    assert {e["team"] for e in boot["elements"]} == {t["id"] for t in boot["teams"]}
    summaries = {int(p.stem) for p in (FIXTURE_API / "element-summary").glob("*.json")}
    assert summaries == ids
    gw = next(e["id"] for e in boot["events"] if e["is_current"])
    live = json.loads((FIXTURE_API / f"event/{gw}/live.json").read_text(encoding="utf-8"))
    assert {e["id"] for e in live["elements"]} <= ids
    squad = json.loads(
        (FIXTURE_API / f"entry/312597/event/{gw}/picks.json").read_text(encoding="utf-8")
    )
    assert {p["element"] for p in squad["picks"]} <= ids
    fixtures = json.loads((FIXTURE_API / "fixtures.json").read_text(encoding="utf-8"))
    assert len(fixtures) == 380


def _walk(node):
    if isinstance(node, dict):
        for k, v in node.items():
            yield k, v
            yield from _walk(v)
    elif isinstance(node, list):
        for v in node:
            yield from _walk(v)


def test_scrubbed_keys_hold_redacted_in_committed_fixtures() -> None:
    scrub_keys = {"player_name", "player_first_name", "player_last_name", "entry_name"}
    seen = 0
    for path in FIXTURE_API.rglob("*.json"):
        for key, value in _walk(json.loads(path.read_text(encoding="utf-8"))):
            if key in scrub_keys:
                seen += 1
                assert value == "REDACTED", f"{path}: {key}={value!r}"
    assert seen > 0
    entry = json.loads((FIXTURE_API / "entry/312597/entry.json").read_text(encoding="utf-8"))
    assert entry["name"] == "REDACTED"
    for key in (
        "player_region_name",
        "player_region_iso_code_short",
        "player_region_iso_code_long",
    ):
        assert entry[key] == "REDACTED"
    assert entry["player_region_id"] == 0


def test_private_leagues_scrubbed_in_entry_fixture() -> None:
    entry = json.loads((FIXTURE_API / "entry/312597/entry.json").read_text(encoding="utf-8"))
    leagues = [lg for group in entry["leagues"].values() if isinstance(group, list) for lg in group]
    assert leagues
    private = [lg for lg in leagues if lg.get("league_type") == "x"]
    assert private
    for lg in private:
        assert lg["admin_entry"] == 0
        assert lg["name"] == "REDACTED"
        assert lg.get("short_name") in (None, "REDACTED")
    for lg in leagues:
        if lg.get("league_type") == "s":
            assert lg["name"] != "REDACTED"


def test_bootstrap_club_and_event_names_not_scrubbed() -> None:
    boot = json.loads((FIXTURE_API / "bootstrap-static.json").read_text(encoding="utf-8"))
    assert all(t["name"] != "REDACTED" for t in boot["teams"])
    assert all(e["name"] != "REDACTED" for e in boot["events"])
