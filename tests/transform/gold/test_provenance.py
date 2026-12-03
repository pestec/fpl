"""inputs_hash and run_id (gold contract section 1)."""

from __future__ import annotations

import copy
import re
from datetime import UTC, datetime, timedelta, timezone

import pytest

from fpl_intel.transform.gold import provenance as pv

BASE = {
    "silver": {"teams": "a" * 64, "player_gw": "b" * 64},
    "params": {"version": 0, "sim": {"haul_min_pts": 10}, "updated": datetime(2026, 12, 2).date()},
    "rules": {"season": "2026-27", "squad": {"size": 15}},
    "team": {"team_id": 312597, "team_id_max": 100000000, "horizon_gws": 6, "sim": {"seed": 13}},
    "as_of_gw": 12,
    "target_gw": 13,
    "n_sims": 5000,
    "seed": 13,
    "team_id": None,
}


def h(**override) -> str:
    return pv.inputs_hash(**{**copy.deepcopy(BASE), **override})


def test_same_inputs_same_hash() -> None:
    assert h() == h()
    assert re.fullmatch(r"[0-9a-f]{64}", h())


def test_key_order_does_not_matter() -> None:
    assert h(rules={"x": {"b": 1, "a": 2}}) == h(rules={"x": {"a": 2, "b": 1}})


@pytest.mark.parametrize(
    "override",
    [
        {"silver": {"teams": "c" * 64, "player_gw": "b" * 64}},
        {"silver": {"teams": "a" * 64}},
        {"params": {"version": 0, "sim": {"haul_min_pts": 11}, "updated": "x"}},
        {"rules": {"season": "2026-27", "squad": {"size": 16}}},
        {"seed": 14},
        {"n_sims": 5001},
        {"as_of_gw": 11},
        {"target_gw": 14},
        {"team_id": 312597},
        {"team": {"horizon_gws": 7, "sim": {"seed": 13}}},
    ],
)
def test_any_input_change_changes_hash(override) -> None:
    assert h(**override) != h()


def test_team_id_keys_in_team_config_are_ignored() -> None:
    other = {**BASE["team"], "team_id": 1, "team_id_max": 5}
    assert h(team=other) == h()
    without = {k: v for k, v in BASE["team"].items() if k not in ("team_id", "team_id_max")}
    assert h(team=without) == h()


def test_run_id_format() -> None:
    now = datetime(2026, 12, 3, 12, 0, 0, tzinfo=UTC)
    assert pv.new_run_id("projection", 13, now=now) == "20261203T120000Z-projection-gw13"
    assert (
        pv.new_run_id("decision", 3, team_id=312597, now=now)
        == "20261203T120000Z-decision-gw03-t312597"
    )


def test_run_id_converts_to_utc_and_validates() -> None:
    tz = timezone(timedelta(hours=2))
    stamp = pv.new_run_id("projection", 1, now=datetime(2026, 12, 3, 14, 0, tzinfo=tz))
    assert stamp.startswith("20261203T120000Z")
    with pytest.raises(ValueError):
        pv.new_run_id("bogus", 1)
    with pytest.raises(ValueError):
        pv.new_run_id("projection", 1, now=datetime(2026, 12, 3, 12, 0))
    assert pv.new_run_id("projection", 1).endswith("-projection-gw01")
    assert datetime.now(UTC).strftime("%Y") in pv.new_run_id("projection", 1)


def test_git_commit_best_effort(monkeypatch) -> None:
    sha = pv.git_commit()
    assert sha is None or re.fullmatch(r"[0-9a-f]{40}", sha)

    def boom(*a, **k):
        raise FileNotFoundError("git")

    monkeypatch.setattr(pv.subprocess, "run", boom)
    assert pv.git_commit() is None
