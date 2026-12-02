"""Smoke tests: the package imports and the config files load with the rules CLAUDE.md states."""

from pathlib import Path

import yaml

import fpl_intel

CONFIG = Path(__file__).resolve().parents[1] / "config"


def load(name: str) -> dict:
    return yaml.safe_load((CONFIG / name).read_text(encoding="utf-8"))


def test_package_imports() -> None:
    assert fpl_intel.__version__


def test_team_config() -> None:
    assert load("team.yaml")["team_id"] == 312597


def test_rules_config() -> None:
    rules = load("rules.yaml")
    assert rules["squad"]["max_per_club"] == 3
    assert rules["transfers"]["max_banked_free"] == 5
    assert rules["transfers"]["hit_cost"] == 4
    assert rules["prices"]["sell_profit_share"] == 0.5
    assert rules["cards"]["yellow_ban_threshold"] == 5
    assert rules["cards"]["yellow_ban_before_club_game"] == 19
    assert rules["chips"]["first_set_expires_after_gw"] == 19


def test_params_config() -> None:
    params = load("params.yaml")
    ts = params["team_strength"]
    assert isinstance(params["version"], int)
    assert ts["season_weight"] + ts["recent_weight"] == 1.0
