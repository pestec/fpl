"""`player_attack.window` (RB-001): season / recent / decay per 90, and the default is the blend."""

from __future__ import annotations

import pytest

from fpl_intel.models import player_points
from fpl_intel.models.config import load_params, load_rules
from fpl_intel.models.player_points import attack as at
from fpl_intel.models.reference_check import DEFAULT_SILVER, load_silver_dir
from tests.models.player_points.synth import params
from tests.models.player_points.test_attack import PG


def rates(window: str, as_of_gw: int = 2, **extra) -> dict[int, tuple]:
    p = params(player_attack={"window": window, **extra})
    out = at.player_attack_rates(PG, as_of_gw, p)
    assert dict(out.schema) == at.PLAYER_ATTACK_COLS
    return {r[0]: r[1:] for r in out.rows()}


def test_missing_window_key_is_the_blend() -> None:
    default = at.player_attack_rates(PG, 2, params())
    explicit = at.player_attack_rates(PG, 2, params(player_attack={"window": "blend"}))
    assert default.equals(explicit)
    assert at.attack_params(params())["window"] == at.DEFAULT_WINDOW == "blend"


def test_season_window_hand_values() -> None:
    r = rates("season")
    # player 1: xG 0.9 / 135' -> 0.6 per 90; xA 0.1 / 135' -> 1/15
    assert r[1] == (135, 45, pytest.approx(0.6), pytest.approx(1 / 15))
    assert r[2][2:] == (pytest.approx(0.45), pytest.approx(0.3))
    assert r[3][2:] == (0.0, 0.0)


def test_recent_window_hand_values_and_fallback() -> None:
    r = rates("recent")
    # player 1: GW2 only (window 1): xG 0.6 / 45' -> 1.2; xA 0
    assert r[1][2:] == (pytest.approx(1.2), pytest.approx(0.0))
    assert r[2][2:] == (pytest.approx(0.45), pytest.approx(0.3))  # no recent minutes -> season


def test_decay_window_hand_values() -> None:
    r = rates("decay", half_life_gws=1)
    # as_of 2, half-life 1: weights GW1 0.5, GW2 1.
    # player 1: minutes 45 + 45 = 90, xG 0.15 + 0.6 = 0.75, xA 0.05 -> per 90 0.75, 0.05
    assert r[1] == (135, 45, pytest.approx(0.75), pytest.approx(0.05))
    # player 2: GW2 has 0 minutes, so the decay rate equals his GW1 rate
    assert r[2][2:] == (pytest.approx(0.45), pytest.approx(0.3))
    assert r[3][2:] == (0.0, 0.0)
    # a very long half-life tends to the season rate
    long = rates("decay", half_life_gws=1e9)
    assert long[1][2:] == (pytest.approx(0.6), pytest.approx(1 / 15))


def test_window_validation() -> None:
    with pytest.raises(ValueError, match="window"):
        rates("weekly")
    with pytest.raises(ValueError, match="half_life_gws"):
        rates("decay")
    for bad in (0, -1, True, "4"):
        with pytest.raises(ValueError, match="half_life_gws"):
            rates("decay", half_life_gws=bad)


def test_config_params_have_no_window_key_and_projection_is_unchanged() -> None:
    """The champion runs the blend: `config/params.yaml` has no window key, and an explicit
    ``blend`` gives the identical GW13 projection frame on the extract."""
    champion = load_params()
    assert "window" not in champion["player_attack"]
    extract = load_silver_dir(DEFAULT_SILVER)
    rules = load_rules()
    base = player_points.projections(extract, 12, 13, 13, params=champion, rules=rules).frame
    blend = {**champion, "player_attack": {**champion["player_attack"], "window": "blend"}}
    same = player_points.projections(extract, 12, 13, 13, params=blend, rules=rules).frame
    assert same.equals(base)
    season = {**champion, "player_attack": {**champion["player_attack"], "window": "season"}}
    other = player_points.projections(extract, 12, 13, 13, params=season, rules=rules).frame
    assert not other["exp_goals"].equals(base["exp_goals"])
