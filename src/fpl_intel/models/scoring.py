"""FPL scoring rules from `config/rules.yaml` (`scoring`, `scoring_thresholds`) and their checks.

`scoring` is a verbatim copy of the FPL API `bootstrap-static` `game_config.scoring`; the API
publishes no thresholds, so `scoring_thresholds` (minutes for `long_play` and a clean sheet, saves
and goals conceded per point) live next to it, and the defensive-contribution thresholds are the
params `defensive_contribution` ones (DEF 10, MID/FWD 12; GKP score no DC points).

Two checks fail loudly when the rules drift:

- `check_game_config`: the bootstrap's `game_config.scoring` must equal `rules.yaml scoring`
  (every key and value, so a new or changed event is caught at the start of a season).
- `check_history`: silver `player_gw` points rebuilt from the per-match stats with these rules
  must equal FPL's `total_points` on every finished player-match (this is what verifies the
  thresholds, which the API does not publish).
"""

from __future__ import annotations

import json
from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import polars as pl

from fpl_intel.models.config import section

POSITIONS = ("GKP", "DEF", "MID", "FWD")
_PER_POSITION = ("goals_scored", "clean_sheets", "goals_conceded", "defensive_contribution")
_FLAT = (
    "long_play",
    "short_play",
    "assists",
    "saves",
    "bonus",
    "yellow_cards",
    "red_cards",
    "own_goals",
    "penalties_saved",
    "penalties_missed",
)
_THRESHOLDS = (
    "long_play_minutes",
    "clean_sheet_minutes",
    "saves_per_point",
    "goals_conceded_per_point",
)


class ScoringMismatch(ValueError):
    """The live FPL scoring or the match history disagrees with `config/rules.yaml`."""


@dataclass(frozen=True)
class Scoring:
    """Points per event (flat or by position) and the thresholds the model needs."""

    long_play: float
    short_play: float
    assists: float
    saves: float
    bonus: float
    yellow_cards: float
    red_cards: float
    own_goals: float
    penalties_saved: float
    penalties_missed: float
    goals_scored: dict[str, float]
    clean_sheets: dict[str, float]
    goals_conceded: dict[str, float]
    defensive_contribution: dict[str, float]
    long_play_minutes: int
    clean_sheet_minutes: int
    saves_per_point: int
    goals_conceded_per_point: int
    dc_threshold: dict[str, int]  # positions that can score DC points -> threshold

    def by_position(self, name: str, position: pl.Expr) -> pl.Expr:
        """Per-position points of event `name` for a `position` expression (unknown -> raises)."""
        return position.replace_strict(getattr(self, name), return_dtype=pl.Float64)


def _int(value: Any, name: str, minimum: int = 1) -> int:
    if isinstance(value, bool) or not isinstance(value, int) or value < minimum:
        raise ValueError(f"{name} must be an int >= {minimum}, got {value!r}")
    return value


def load_scoring(
    rules: Mapping[str, Any], params: Mapping[str, Any] | None = None
) -> Scoring:
    """`Scoring` from parsed rules.yaml and params (`defensive_contribution` thresholds)."""
    if "scoring" not in rules or "scoring_thresholds" not in rules:
        raise KeyError("rules.yaml needs `scoring` and `scoring_thresholds` sections")
    s, t = rules["scoring"], rules["scoring_thresholds"]
    per_pos: dict[str, dict[str, float]] = {}
    for name in _PER_POSITION:
        values = dict(s[name])
        if set(values) != set(POSITIONS):
            raise ValueError(f"scoring.{name} must have exactly {POSITIONS}, got {sorted(values)}")
        per_pos[name] = {k: float(v) for k, v in values.items()}
    dc = section(params, "defensive_contribution")
    dc_threshold = {
        "DEF": _int(dc["threshold_def"], "defensive_contribution.threshold_def"),
        "MID": _int(dc["threshold_mid_fwd"], "defensive_contribution.threshold_mid_fwd"),
        "FWD": _int(dc["threshold_mid_fwd"], "defensive_contribution.threshold_mid_fwd"),
    }
    no_threshold = [p for p in POSITIONS if p not in dc_threshold]
    scored = [p for p in no_threshold if per_pos["defensive_contribution"][p] != 0]
    if scored:
        raise ValueError(f"DC points for {scored} but no DC threshold in params")
    return Scoring(
        **{name: float(s[name]) for name in _FLAT},
        **per_pos,
        **{name: _int(t[name], f"scoring_thresholds.{name}") for name in _THRESHOLDS},
        dc_threshold=dc_threshold,
    )


# --- checks -------------------------------------------------------------------------------


def _diff(live: Any, expected: Any, path: str = "") -> list[str]:
    if isinstance(live, Mapping) and isinstance(expected, Mapping):
        out: list[str] = []
        for key in sorted(set(live) | set(expected)):
            sub = f"{path}.{key}" if path else str(key)
            if key not in expected:
                out.append(f"{sub}: in the API ({live[key]!r}) but not in rules.yaml")
            elif key not in live:
                out.append(f"{sub}: in rules.yaml ({expected[key]!r}) but not in the API")
            else:
                out.extend(_diff(live[key], expected[key], sub))
        return out
    return [] if live == expected else [f"{path}: API {live!r} != rules.yaml {expected!r}"]


def check_game_config(live_scoring: Mapping[str, Any], rules: Mapping[str, Any]) -> None:
    """Raise `ScoringMismatch` unless `game_config.scoring` equals `rules.yaml scoring`."""
    problems = _diff(live_scoring, rules.get("scoring", {}))
    if problems:
        raise ScoringMismatch(
            "FPL game_config.scoring differs from config/rules.yaml scoring (rule change? update "
            "rules.yaml for the season and re-check the model): " + "; ".join(problems)
        )


def bootstrap_scoring(path: Path) -> dict[str, Any]:
    """`game_config.scoring` of a stored bootstrap-static response."""
    data = json.loads(path.read_text(encoding="utf-8"))
    try:
        return data["game_config"]["scoring"]
    except (KeyError, TypeError):
        raise ScoringMismatch(f"{path} has no game_config.scoring") from None


def rebuilt_points(s: Scoring) -> pl.Expr:
    """FPL points of a player-match from its stats (silver `player_gw` columns + `position`)."""
    mins, pos = pl.col("minutes"), pl.col("position")
    dc_threshold = pos.replace_strict(s.dc_threshold, default=None, return_dtype=pl.Int64)
    dc_hit = dc_threshold.is_not_null() & (pl.col("defensive_contribution") >= dc_threshold)
    return (
        pl.when(mins >= s.long_play_minutes)
        .then(s.long_play)
        .when(mins > 0)
        .then(s.short_play)
        .otherwise(0.0)
        + pl.col("goals_scored") * s.by_position("goals_scored", pos)
        + pl.col("assists") * s.assists
        + pl.col("clean_sheets") * s.by_position("clean_sheets", pos)
        + (pl.col("goals_conceded") // s.goals_conceded_per_point)
        * s.by_position("goals_conceded", pos)
        + (pl.col("saves") // s.saves_per_point) * s.saves
        + pl.col("penalties_saved") * s.penalties_saved
        + pl.col("penalties_missed") * s.penalties_missed
        + pl.col("yellow_cards") * s.yellow_cards
        + pl.col("red_cards") * s.red_cards
        + pl.col("own_goals") * s.own_goals
        + pl.col("bonus") * s.bonus
        + pl.when(dc_hit).then(s.by_position("defensive_contribution", pos)).otherwise(0.0)
    )


def history_mismatches(
    player_gw: pl.DataFrame, players: pl.DataFrame, s: Scoring
) -> pl.DataFrame:
    """Finished player-matches whose rebuilt points differ from `total_points` (empty = ok).

    Clean sheets are FPL's own per-match flag (FPL awards it only from `clean_sheet_minutes`; a
    clean sheet with fewer minutes is reported as a mismatch too).
    """
    pos = players.select(pl.col("player_id").cast(pl.Int32), "position")
    m = player_gw.filter(pl.col("fixture_finished")).join(pos, on="player_id", how="left")
    if m["position"].null_count():
        raise ScoringMismatch("player_gw has players missing from silver players")
    short_cs = (pl.col("clean_sheets") > 0) & (pl.col("minutes") < s.clean_sheet_minutes)
    return m.with_columns(rebuilt_points(s).alias("rebuilt")).filter(
        (pl.col("rebuilt") != pl.col("total_points").cast(pl.Float64)) | short_cs
    )


def check_history(player_gw: pl.DataFrame, players: pl.DataFrame, s: Scoring) -> int:
    """Raise `ScoringMismatch` on any mismatch; return the number of player-matches checked."""
    bad = history_mismatches(player_gw, players, s)
    if bad.height:
        sample = bad.select(
            "player_id", "gw", "position", "minutes", "total_points", "rebuilt"
        ).head(10)
        raise ScoringMismatch(
            f"{bad.height} player-match(es) where points rebuilt from rules.yaml scoring differ "
            f"from FPL total_points (threshold or rule change?): {sample.rows()}"
        )
    return player_gw.filter(pl.col("fixture_finished")).height
