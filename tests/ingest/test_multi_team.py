"""Multi-team ingest over recorded fixtures (default team + synthetic 99000001). Offline."""

from __future__ import annotations

import json

import pytest
from tests.ingest.test_fpl_api import NOW, TEAM, make_client, manifest_of

from fpl_intel.ingest import fpl_api
from fpl_intel.ingest.bronze import list_runs, teams_in_bronze
from fpl_intel.ingest.fpl_api import ingest

SYN = 99000001
GHOST = 99000002


@pytest.fixture(autouse=True)
def _no_env(monkeypatch):
    monkeypatch.delenv("FPL_TEAM_ID", raising=False)


def test_full_with_second_team(data_dir) -> None:
    client, _ = make_client()
    run_dir = ingest("full", client=client, now=NOW, team_ids=[SYN])
    m = manifest_of(run_dir)
    assert m["schema_version"] == 2 and m["team_ids"] == [TEAM, SYN] and m["team_id"] == TEAM
    assert m["complete"] is True and m["errors"] == []
    paths = {f["path"] for f in m["files"]}
    for tid in (TEAM, SYN):
        assert {f"entry/{tid}/entry.json", f"entry/{tid}/history.json"} <= paths
        assert any(p.startswith(f"entry/{tid}/picks/") for p in paths)
    assert teams_in_bronze() == [TEAM, SYN]


def test_team_mode_fetches_only_bootstrap_and_entry(data_dir) -> None:
    client, seen = make_client()
    run_dir = ingest("team", client=client, now=NOW, team_ids=[SYN])
    urls = [r.url.path for r in seen]
    assert all(
        p.endswith("bootstrap-static/") or p.startswith(f"/api/entry/{SYN}/") for p in urls
    ), urls
    assert any(p.endswith("bootstrap-static/") for p in urls)
    m = manifest_of(run_dir)
    assert m["mode"] == "team" and m["team_ids"] == [SYN] and m["team_id"] == SYN
    assert "fixtures.json" not in {f["path"] for f in m["files"]}


def test_404_team_recorded_and_skipped(data_dir) -> None:
    client, seen = make_client()
    run_dir = ingest("full", client=client, now=NOW, team_ids=[GHOST])
    m = manifest_of(run_dir)
    assert m["complete"] is False
    assert len(m["errors"]) == 1 and m["errors"][0]["error"] == "HTTP 404"
    assert m["errors"][0]["url"].endswith(f"/entry/{GHOST}/")
    ghost_calls = [r.url.path for r in seen if f"/entry/{GHOST}/" in r.url.path]
    assert len(ghost_calls) == 1  # remaining endpoints skipped
    assert fpl_api.not_found_teams(m) == [GHOST]
    assert teams_in_bronze() == [TEAM]


def test_cli_exit_nonzero_naming_team(data_dir, monkeypatch, capsys) -> None:
    real = fpl_api.ingest

    def fake(mode, client=None, now=None, team_ids=None):
        client, _ = make_client()
        return real(mode, client=client, now=NOW, team_ids=team_ids)

    monkeypatch.setattr(fpl_api, "ingest", fake)
    assert fpl_api.main(["--mode", "team", "--team", str(GHOST)]) != 0
    assert str(GHOST) in capsys.readouterr().err


def test_cli_rejects_bad_team_before_requests(data_dir) -> None:
    with pytest.raises(SystemExit) as exc:
        fpl_api.main(["--mode", "full", "--team", "12,abc"])
    assert exc.value.code != 0
    with pytest.raises(SystemExit):
        fpl_api.main(["--mode", "daily", "--team", "12"])


def test_v1_manifest_still_reads(data_dir) -> None:
    run = data_dir / "bronze" / "fpl" / "13" / "20261201T070000Z"
    (run / "entry" / "555").mkdir(parents=True)
    (run / "entry" / "555" / "history.json").write_text("{}")
    manifest = {
        "schema_version": 1,
        "source": "fpl",
        "mode": "full",
        "run_ts": "20261201T070000Z",
        "gw": 13,
        "team_id": 555,
        "complete": True,
        "errors": [],
        "files": [{"path": "entry/555/history.json"}],
    }
    (run / "manifest.json").write_text(json.dumps(manifest))
    (info,) = list_runs()
    assert info.team_ids == [555]
    assert teams_in_bronze() == [555]
