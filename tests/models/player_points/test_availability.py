"""Availability: as-of snapshot choice and P(available) by status / chance / GW."""

from __future__ import annotations

import polars as pl
import pytest

from fpl_intel.models.config import load_params
from fpl_intel.models.player_points import availability as av
from tests.models.player_points.synth import gameweeks, params, prices_daily, snapshot_date, ts

# ---------------------------------------------------------------- snapshot choice

SNAPS = prices_daily(
    {
        ts(1, 10): [(1, 1, "a", None)],
        ts(2, 9): [(1, 1, "d", 50)],
        ts(3, 12): [(1, 2, "i", 0)],
    }
)


def test_snapshot_is_last_before_target_deadline() -> None:
    gws = gameweeks({2: ts(2, 18)})
    snap = av.availability_snapshot(SNAPS, gws, target_gw=2)
    assert snap.snapshot_date == snapshot_date(2)
    assert snap.after_deadline is False
    assert snap.note is None
    assert snap.players.rows() == [(1, 1, "d", 50, 50)]


def test_snapshot_at_the_deadline_is_not_before_it() -> None:
    snap = av.availability_snapshot(SNAPS, gameweeks({2: ts(2, 9)}), target_gw=2)
    assert snap.snapshot_date == snapshot_date(1)


def test_no_snapshot_before_deadline_uses_earliest_and_flags_it() -> None:
    snap = av.availability_snapshot(SNAPS, gameweeks({1: ts(1, 9)}), target_gw=1)
    assert snap.snapshot_date == snapshot_date(1)
    assert snap.after_deadline is True
    assert snap.note == "after_deadline"


def test_live_run_before_deadline_uses_latest_snapshot() -> None:
    snap = av.availability_snapshot(SNAPS, gameweeks({5: ts(20, 11)}), target_gw=5)
    assert snap.snapshot_date == snapshot_date(3)
    assert snap.players["team_id"].to_list() == [2]


def test_snapshot_errors() -> None:
    with pytest.raises(ValueError, match="no deadline_time"):
        av.availability_snapshot(SNAPS, gameweeks({1: ts(1, 9)}), target_gw=7)
    with pytest.raises(ValueError, match="empty"):
        av.availability_snapshot(SNAPS.head(0), gameweeks({1: ts(1, 9)}), target_gw=1)


# ---------------------------------------------------------------- p_available

STATUS_ROWS = [
    # (player_id, club, status, chance)
    (1, 1, "a", None),
    (2, 1, "a", 100),
    (3, 1, "d", 25),
    (4, 1, "d", 50),
    (5, 1, "d", 75),
    (6, 1, "d", None),  # no chance given -> status_prob d = 0.4 (synthetic params)
    (7, 1, "i", 0),
    (8, 1, "s", 0),
    (9, 1, "u", 0),
    (10, 1, "n", 0),
    (11, 1, "i", None),
]


def snapshot(rows=STATUS_ROWS) -> pl.DataFrame:
    return prices_daily({ts(1, 10): rows}).select(av.SNAPSHOT_COLS)


def probs(gw: int, target_gw: int = 5, p=None) -> dict[int, float]:
    out = av.p_available(snapshot(), gw, target_gw, p or params())
    assert out.columns == ["player_id", "gw", "p_available"]
    assert out["gw"].unique().to_list() == [gw]
    return dict(zip(out["player_id"].to_list(), out["p_available"].to_list(), strict=True))


def test_next_gw_uses_chance_then_status() -> None:
    assert probs(5) == pytest.approx(
        {1: 1.0, 2: 1.0, 3: 0.25, 4: 0.5, 5: 0.75, 6: 0.4, 7: 0, 8: 0, 9: 0, 10: 0, 11: 0}
    )


def test_later_gws_recover_linearly_except_no_recovery_statuses() -> None:
    # recovery_gws 2 (a, d, i, n): one GW after the next is halfway back, two GWs after is fully
    # back; s (suspended) has recovery 1: a one-match ban is 0 next GW and 1.0 the GW after.
    assert probs(6) == pytest.approx(
        {
            1: 1.0,
            2: 1.0,
            3: 0.625,
            4: 0.75,
            5: 0.875,
            6: 0.7,
            7: 0.5,
            8: 1.0,
            9: 0.0,
            10: 0.5,
            11: 0.5,
        }
    )
    later = probs(7)
    assert later == probs(9)
    assert later[9] == 0.0  # u (left the club) never comes back
    assert all(v == pytest.approx(1.0) for k, v in later.items() if k != 9)


def test_one_match_ban_with_config_params() -> None:
    cfg = load_params()
    assert cfg["availability"]["recovery_gws"]["s"] == 1
    assert probs(5, p=cfg)[8] == 0.0
    assert probs(6, p=cfg)[8] == pytest.approx(1.0)
    assert probs(6, p=cfg)[7] == pytest.approx(1 / 3)  # injured: back over 3 GWs (config)


def recovery(**over) -> dict:
    return {"a": 2, "d": 2, "i": 2, "s": 1, "n": 2, **over}


def test_recovery_constant_comes_from_params() -> None:
    slow = params(availability={"recovery_gws": recovery(i=4)})
    assert probs(6, p=slow)[7] == pytest.approx(0.25)
    assert probs(8, p=slow)[7] == pytest.approx(0.75)
    assert probs(6, p=slow)[11] == pytest.approx(0.25)  # i with no chance given
    assert probs(6, p=slow)[10] == pytest.approx(0.5)  # n keeps its own value
    instant = params(availability={"recovery_gws": recovery(i=0)})
    assert probs(6, p=instant)[7] == pytest.approx(1.0)
    assert probs(5, p=instant)[7] == 0.0
    long_ban = params(availability={"recovery_gws": recovery(s=3)})
    assert probs(6, p=long_ban)[8] == pytest.approx(1 / 3)
    stuck = params(
        availability={"no_recovery": ["u", "i"], "recovery_gws": {"a": 2, "d": 2, "s": 1, "n": 2}}
    )
    assert probs(9, p=stuck)[7] == 0.0
    assert probs(9, p=stuck)[8] == pytest.approx(1.0)


def test_p_available_rejects_bad_inputs() -> None:
    with pytest.raises(ValueError, match="before target_gw"):
        av.p_available(snapshot(), 4, 5, params())
    with pytest.raises(ValueError, match="status"):
        av.p_available(snapshot([(1, 1, "x", None)]), 5, 5, params())
    with pytest.raises(ValueError, match="0..100"):
        av.p_available(snapshot([(1, 1, "d", 120)]), 5, 5, params())


@pytest.mark.parametrize(
    "over",
    [
        {"recovery_gws": 2},  # one value for every status: no longer accepted
        {"recovery_gws": recovery(i=-1)},
        {"recovery_gws": recovery(i=1.5)},
        {"recovery_gws": {"a": 2, "d": 2, "i": 2, "s": 1}},  # n missing
        {"recovery_gws": recovery(u=1)},  # u is in no_recovery
        {"no_recovery": ["z"]},
        {"status_prob": {"a": 1.2, "d": 0.5, "i": 0, "s": 0, "u": 0, "n": 0}},
    ],
)
def test_bad_availability_params_fail_loudly(over) -> None:
    with pytest.raises(ValueError):
        av.p_available(snapshot(), 5, 5, params(availability=over))


def test_default_params_come_from_config_file() -> None:
    cfg = load_params()
    assert av.p_available(snapshot(), 6, 5).equals(av.p_available(snapshot(), 6, 5, cfg))
    assert set(cfg["availability"]["status_prob"]) >= {"a", "d", "i", "s", "u", "n"}
