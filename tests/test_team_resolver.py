"""The one team-id resolver: CLI > env > config; invalid values fail loudly."""

from __future__ import annotations

import pytest

from fpl_intel.paths import load_team_config, parse_team_ids, team_id


@pytest.fixture(autouse=True)
def _no_env(monkeypatch):
    monkeypatch.delenv("FPL_TEAM_ID", raising=False)


def test_precedence(monkeypatch) -> None:
    assert team_id() == load_team_config()["team_id"] == 312597
    monkeypatch.setenv("FPL_TEAM_ID", "222")
    assert team_id() == 222
    assert team_id("333") == 333 and team_id(444) == 444


def test_blank_counts_as_unset(monkeypatch) -> None:
    monkeypatch.setenv("FPL_TEAM_ID", "  ")
    assert team_id("") == 312597


@pytest.mark.parametrize("bad", ["abc", "0", "-5", "1.5", "100000001", "1e3"])
def test_cli_invalid_fails(bad) -> None:
    with pytest.raises(ValueError):
        team_id(bad)


def test_invalid_env_does_not_fall_through(monkeypatch) -> None:
    monkeypatch.setenv("FPL_TEAM_ID", "nope")
    with pytest.raises(ValueError, match="FPL_TEAM_ID"):
        team_id()


def test_bool_rejected() -> None:
    with pytest.raises(ValueError):
        team_id(True)


def test_parse_team_ids() -> None:
    assert parse_team_ids("1, 2,1") == [1, 2]
    assert parse_team_ids(None) == [] and parse_team_ids("") == []
    with pytest.raises(ValueError):
        parse_team_ids("1,x")
