"""Scoring rules: rules.yaml vs the API's game_config, and FPL points rebuilt from match stats."""

from __future__ import annotations

import copy
from pathlib import Path

import polars as pl
import pytest

from fpl_intel.models import scoring as sc
from fpl_intel.models.config import load_params, load_rules

BOOTSTRAP = Path(__file__).parents[1] / "fixtures" / "fpl" / "api" / "bootstrap-static.json"


@pytest.fixture(scope="module")
def rules() -> dict:
    return load_rules()


@pytest.fixture(scope="module")
def scoring(rules) -> sc.Scoring:
    return sc.load_scoring(rules, load_params())


# --- check_game_config ---------------------------------------------------------------------


def test_recorded_bootstrap_matches_rules_yaml(rules) -> None:
    sc.check_game_config(sc.bootstrap_scoring(BOOTSTRAP), rules)


def test_changed_value_fails_loudly(rules) -> None:
    live = copy.deepcopy(rules["scoring"])
    live["goals_scored"]["MID"] = 6
    with pytest.raises(sc.ScoringMismatch, match=r"goals_scored\.MID: API 6 != rules.yaml 5"):
        sc.check_game_config(live, rules)
    live = copy.deepcopy(rules["scoring"])
    live["saves"] = 2
    with pytest.raises(sc.ScoringMismatch, match="saves: API 2"):
        sc.check_game_config(live, rules)


def test_new_or_removed_scored_key_fails(rules) -> None:
    live = {**copy.deepcopy(rules["scoring"]), "shots_on_target": 1}
    with pytest.raises(sc.ScoringMismatch, match="shots_on_target: in the API"):
        sc.check_game_config(live, rules)
    live = copy.deepcopy(rules["scoring"])
    del live["bonus"]
    with pytest.raises(sc.ScoringMismatch, match="bonus: in rules.yaml"):
        sc.check_game_config(live, rules)
    live = copy.deepcopy(rules["scoring"])
    live["clean_sheets"]["AM"] = 3  # a new position
    with pytest.raises(sc.ScoringMismatch, match=r"clean_sheets\.AM"):
        sc.check_game_config(live, rules)


def test_bootstrap_without_game_config_fails(tmp_path) -> None:
    p = tmp_path / "b.json"
    p.write_text('{"events": []}', encoding="utf-8")
    with pytest.raises(sc.ScoringMismatch, match="no game_config.scoring"):
        sc.bootstrap_scoring(p)


# --- load_scoring --------------------------------------------------------------------------


def test_load_scoring_reads_rules_and_params(scoring) -> None:
    assert (scoring.long_play, scoring.short_play, scoring.saves) == (2.0, 1.0, 1.0)
    assert scoring.goals_scored == {"GKP": 10.0, "DEF": 6.0, "MID": 5.0, "FWD": 4.0}
    assert scoring.dc_threshold == {"DEF": 10, "MID": 12, "FWD": 12}
    assert (scoring.saves_per_point, scoring.goals_conceded_per_point) == (3, 2)
    custom = sc.load_scoring(
        load_rules(), {"defensive_contribution": {"threshold_def": 7, "threshold_mid_fwd": 9}}
    )
    assert custom.dc_threshold == {"DEF": 7, "MID": 9, "FWD": 9}


def test_load_scoring_guards(rules) -> None:
    p = load_params()
    with pytest.raises(KeyError, match="scoring_thresholds"):
        sc.load_scoring({"scoring": rules["scoring"]}, p)
    bad = copy.deepcopy(rules)
    del bad["scoring"]["goals_scored"]["FWD"]
    with pytest.raises(ValueError, match="scoring.goals_scored must have exactly"):
        sc.load_scoring(bad, p)
    bad = copy.deepcopy(rules)
    bad["scoring"]["defensive_contribution"]["GKP"] = 2  # GKP scored but no GKP threshold
    with pytest.raises(ValueError, match=r"DC points for \['GKP'\]"):
        sc.load_scoring(bad, p)
    bad = copy.deepcopy(rules)
    bad["scoring_thresholds"]["saves_per_point"] = 0
    with pytest.raises(ValueError, match="saves_per_point"):
        sc.load_scoring(bad, p)


# --- rebuilt points / check_history ---------------------------------------------------------

STAT_COLS = (
    "minutes",
    "goals_scored",
    "assists",
    "clean_sheets",
    "goals_conceded",
    "saves",
    "penalties_saved",
    "penalties_missed",
    "yellow_cards",
    "red_cards",
    "own_goals",
    "bonus",
    "defensive_contribution",
)


def match(player_id: int, total_points: int, finished: bool = True, **stats) -> dict:
    row = {c: 0 for c in STAT_COLS}
    row.update(stats)
    return {
        "player_id": player_id,
        "gw": 1,
        "fixture_finished": finished,
        "total_points": total_points,
        **row,
    }


PLAYERS = pl.DataFrame(
    {"player_id": [1, 2, 3, 4], "position": ["GKP", "DEF", "MID", "FWD"]},
    schema={"player_id": pl.Int32, "position": pl.Utf8},
)


def frame(rows: list[dict]) -> pl.DataFrame:
    schema = {"player_id": pl.Int32, "gw": pl.Int32, "fixture_finished": pl.Boolean}
    schema |= {c: pl.Int32 for c in ("total_points", *STAT_COLS)}
    return pl.DataFrame(rows, schema=schema)


# Hand-scored player-matches (2026-27 rules, DC thresholds DEF 10 / MID-FWD 12):
CORRECT = [
    # GKP 90 min: appearance 2, CS 4, 7 saves -> 2 (per 3), pen save 5, bonus 1
    match(1, 2 + 4 + 2 + 5 + 1, minutes=90, clean_sheets=1, saves=7, penalties_saved=1, bonus=1),
    # DEF 90 min, 5 conceded (-2), goal 6, DC 10 (2), yellow -1
    match(
        2,
        2 - 2 + 6 + 2 - 1,
        minutes=90,
        goals_conceded=5,
        goals_scored=1,
        defensive_contribution=10,
        yellow_cards=1,
    ),  # fmt: skip
    # MID 59 min (short), CS flag 0, assist 3, DC 11 (< 12: 0), 1 conceded (MID: 0)
    match(3, 1 + 3, minutes=59, assists=1, defensive_contribution=11, goals_conceded=1),
    # FWD 70 min, 2 goals 8, missed pen -2, red -3, own goal -2, DC 12 (2)
    match(
        4,
        2 + 8 - 2 - 3 - 2 + 2,
        minutes=70,
        goals_scored=2,
        penalties_missed=1,
        red_cards=1,
        own_goals=1,
        defensive_contribution=12,
    ),  # fmt: skip
    # DEF who did not play
    match(2, 0),
]


def test_rebuilt_points_hand_values(scoring) -> None:
    rebuilt = (
        frame(CORRECT)
        .join(PLAYERS, on="player_id")
        .select(sc.rebuilt_points(scoring).alias("r"))["r"]
    )
    assert rebuilt.to_list() == [14.0, 7.0, 4.0, 5.0, 0.0]


def test_check_history_passes_on_correct_matches(scoring) -> None:
    assert sc.check_history(frame(CORRECT), PLAYERS, scoring) == len(CORRECT)


def test_check_history_fails_on_a_wrong_match(scoring) -> None:
    wrong = [*CORRECT, match(1, 3, minutes=90, saves=3)]  # 2 + 1 save point = 3: ok
    assert sc.check_history(frame(wrong), PLAYERS, scoring) == len(wrong)
    wrong = [*CORRECT, match(1, 4, minutes=90, saves=5)]  # 5 saves -> 1 point, not 2
    with pytest.raises(sc.ScoringMismatch, match=r"1 player-match\(es\)"):
        sc.check_history(frame(wrong), PLAYERS, scoring)


def test_unfinished_matches_are_ignored_and_short_clean_sheet_is_flagged(scoring) -> None:
    rows = [*CORRECT, match(3, 99, finished=False, minutes=90)]
    assert sc.check_history(frame(rows), PLAYERS, scoring) == len(CORRECT)
    # FPL never awards a clean sheet under 60 minutes; points that "match" still fail
    short_cs = match(2, 1 + 4, minutes=45, clean_sheets=1)
    bad = sc.history_mismatches(frame([short_cs]), PLAYERS, scoring)
    assert bad.height == 1


def test_check_history_unknown_player_fails(scoring) -> None:
    with pytest.raises(sc.ScoringMismatch, match="missing from silver players"):
        sc.check_history(frame([match(9, 0)]), PLAYERS, scoring)
