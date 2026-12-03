"""Monte Carlo player simulator (contract `docs/contracts/gold-phase2.md` §9).

Reproduces docs/PLAN.md "What the current model uses" (Monte Carlo row): per-fixture Poisson team
goals, goals and assists assigned by xG / xA share, minutes and yellow cards rolled per match, the
5-yellow ban removing the next match. Input = contract §5 projection rows and §4 fixture rates.

Method, per player and fixture (vectorised over sims; the only Python loops are over players and a
player's fixtures):

- **Team goals** ``N_for ~ Poisson(goals_for_rate)`` per side, from the fixture's own stream, so
  ``N_against`` of a side is the opponent's ``N_for``.
- **Availability** is drawn once per GW (a double is missed entirely): ``U < p_available``.
- **Minutes**: available -> 60+ with ``p60``, 1-59 with ``p1_59``, else 0 (an unused sub). The
  minutes inside each bucket are chosen so the expected minutes equal the projection's ``xmins``
  (``bucket_minutes``).
- **Goals**: each team goal is the player's with probability ``w = xg_share * minutes / xmins``
  (``xg_share`` is the unconditional share, so ``E[w] = xg_share``; the rest of the club keeps
  ``1 - sum w``). Drawn as ``Binomial(N_for, w)`` from the player's own stream, so the marginal is
  exactly ``Poisson(goals_for_rate * w)`` and the own team total stays ``Poisson(goals_for_rate)``.
  Teammates are conditionally independent given ``N_for`` (not a multinomial split): that is what
  keeps one player's draws independent of which other players are simulated (keyed streams).
- **Assists** likewise with ``xa_share * assist_rate``; the rate is league assists / team goals
  measured from silver (``fpl_intel.models.player_points.attack.assist_rate``, the same value the
  projections' ``exp_assists`` use).
- **Clean sheet** = ``N_against == 0`` with ``scoring_thresholds.clean_sheet_minutes``+ minutes;
  **goals conceded** = each goal against counts with probability ``minutes / 90``.
- **Saves** ``~ Poisson(saves_per90 * minutes / 90)``; **DC** ``~ Bernoulli(min(dc_prob * minutes /
  90, 1))``; **expected bonus** = ``bonus_per90 * minutes / 90`` (expected value per minute,
  PLAN; ``bonus_per90`` already carries params ``bonus.scale``).
- **Cards** per appearance: ``Bernoulli(yellow_prob)``, ``Bernoulli(red_prob)``. A yellow in a club
  game numbered below ``rules.cards.yellow_ban_before_club_game`` that takes the season count to
  ``yellow_ban_threshold`` bans the player for the club's next ``yellow_ban_matches`` matches. Reds
  only score (no red ban in rules.yaml).

Points per event and the thresholds come from `config/rules.yaml` (`scoring`, verbatim FPL
``game_config.scoring``, and `scoring_thresholds`) read by
``fpl_intel.models.scoring.load_scoring``, the loader the projections use, so the simulator and
``gold.projections`` score with one table. The 60+ minutes bucket is ``long_play_minutes``.
**Event points and expected bonus are kept apart** (0.2.0). ``PlayerSim.points`` holds only whole
event points (appearance, goals, assists, CS, conceded, saves, DC, cards), so every distribution
statistic (quantiles, haul / blank, histograms) is read off points a player can actually score.
Bonus is not simulated as an event: ``PlayerSim.bonus`` holds its expected value for the simulated
minutes, per GW and sim, and only enters means (``mean = mean(points) + mean(bonus)``, see
``fpl_intel.sim.summary`` and ``fpl_intel.sim.squad``). Adding a fractional constant to every sim
and flooring would shift the whole distribution: with ``bonus_per90 >= 1`` a 90-minute player
could never score below 3, i.e. never blank.

Random streams (§9 keyed streams): ``SeedSequence`` treats trailing zero words as absent
(``[s, f] == [s, f, 0]``), so every key is ``[seed, domain, ...]`` with a fixed length per domain:
team goals ``[seed, 1, fixture_id]``, player draws ``[seed, 2, fixture_id, player_id]`` (one spawned
child per component), availability ``[seed, 3, gw, player_id]``. Adding or removing a player never
changes another player's draws.
"""

from __future__ import annotations

import logging
import math
from collections.abc import Iterable, Iterator, Mapping
from dataclasses import dataclass, field
from typing import Any

import numpy as np
import polars as pl

from fpl_intel.models.scoring import Scoring, load_scoring

log = logging.getLogger("fpl_intel.sim")

# 0.1.1 (T2d): scoring read from rules.yaml `scoring` + `scoring_thresholds` (same numbers)
# 0.2.0 (T2f): expected bonus kept out of the per-sim points (distributions use event points only)
MODEL_VERSION = "0.2.0"

MATCH_MINUTES = 90.0  # length of a match: the per-90 rates' unit
POSITIONS = ("GKP", "DEF", "MID", "FWD")

_TEAM, _PLAYER, _AVAIL = 1, 2, 3  # stream domains
PLAYER_COMPONENTS = ("minutes", "goals", "assists", "saves", "dc", "yellow", "red", "conceded")
EVENTS = (
    "appearances",
    "goals",
    "assists",
    "clean_sheets",
    "conceded",
    "saves",
    "dc",
    "yellow",
    "red",
    "banned",
)

PROJECTION_COLUMNS = (
    "player_id",
    "fixture_id",
    "gw",
    "club_id",
    "position",
    "p_available",
    "p60",
    "p1_59",
    "xmins",
    "xg_share",
    "xa_share",
    "saves_per90",
    "bonus_per90",
    "dc_prob",
    "yellow_prob",
    "red_prob",
    "yellow_cards_season",
)
RATES_COLUMNS = ("fixture_id", "gw", "club_id", "is_home", "goals_for_rate", "goals_against_rate")


# --- configuration ---------------------------------------------------------------------------


@dataclass(frozen=True)
class PositionScoring:
    """Points per event and thresholds for one position (names as in `rules.yaml: scoring`)."""

    long_play_minutes: int
    clean_sheet_minutes: int
    long_play: float
    short_play: float
    goals_scored: float
    assists: float
    clean_sheets: float
    goals_conceded_per_point: int
    goals_conceded: float
    saves_per_point: int
    saves: float
    defensive_contribution: float
    yellow_cards: float
    red_cards: float


def position_scoring(scoring: Scoring, position: str) -> PositionScoring:
    """The points table for `position` from `models.scoring.load_scoring(rules, params)`."""
    if position not in POSITIONS:
        raise ValueError(f"unknown position {position!r}")
    for name, minutes in (
        ("long_play_minutes", scoring.long_play_minutes),
        ("clean_sheet_minutes", scoring.clean_sheet_minutes),
    ):
        if not 1 < minutes <= MATCH_MINUTES:
            raise ValueError(f"scoring_thresholds.{name} must be in (1, 90], got {minutes}")
    table = PositionScoring(
        long_play_minutes=scoring.long_play_minutes,
        clean_sheet_minutes=scoring.clean_sheet_minutes,
        long_play=scoring.long_play,
        short_play=scoring.short_play,
        goals_scored=scoring.goals_scored[position],
        assists=scoring.assists,
        clean_sheets=scoring.clean_sheets[position],
        goals_conceded_per_point=scoring.goals_conceded_per_point,
        goals_conceded=scoring.goals_conceded[position],
        saves_per_point=scoring.saves_per_point,
        saves=scoring.saves,
        defensive_contribution=scoring.defensive_contribution[position],
        yellow_cards=scoring.yellow_cards,
        red_cards=scoring.red_cards,
    )
    fractional = [
        name
        for name, value in vars(table).items()
        if isinstance(value, float) and not float(value).is_integer()
    ]
    if fractional:
        raise ValueError(f"{position}: event points must be whole numbers, not {fractional}")
    return table


@dataclass(frozen=True)
class CardRules:
    """`config/rules.yaml: cards`."""

    yellow_ban_threshold: int
    yellow_ban_before_club_game: int
    yellow_ban_matches: int

    @classmethod
    def from_rules(cls, rules: Mapping[str, Any]) -> CardRules:
        cards = rules["cards"]
        return cls(
            yellow_ban_threshold=int(cards["yellow_ban_threshold"]),
            yellow_ban_before_club_game=int(cards["yellow_ban_before_club_game"]),
            yellow_ban_matches=int(cards["yellow_ban_matches"]),
        )


@dataclass(frozen=True)
class SimConfig:
    n_sims: int
    seed: int
    assist_rate: float
    scoring: Scoring
    cards: CardRules
    _by_position: dict[str, PositionScoring] = field(init=False, repr=False, compare=False)

    def __post_init__(self) -> None:
        if self.n_sims < 1:
            raise ValueError(f"n_sims must be >= 1, got {self.n_sims}")
        if self.seed < 0:
            raise ValueError(f"seed must be >= 0, got {self.seed}")
        if not 0.0 <= self.assist_rate <= 1.0:
            raise ValueError(f"assist_rate must be in [0, 1], got {self.assist_rate}")
        tables = {p: position_scoring(self.scoring, p) for p in POSITIONS}
        object.__setattr__(self, "_by_position", tables)

    def points(self, position: str) -> PositionScoring:
        return self._by_position[position]


def sim_config(
    n_sims: int,
    seed: int,
    assist_rate: float,
    rules: Mapping[str, Any],
    params: Mapping[str, Any] | None = None,
    scoring: Scoring | None = None,
) -> SimConfig:
    """`SimConfig` from the measured assist rate, rules (`cards`, `scoring`,
    `scoring_thresholds`) and params (`defensive_contribution`, via `load_scoring`).

    `assist_rate` = `fpl_intel.models.player_points.attack.assist_rate` on the run's silver.
    `scoring` overrides the table loaded from `rules`; a rules mapping without `scoring` /
    `scoring_thresholds` raises `KeyError` (no default points). `params=None` loads
    `config/params.yaml`.
    """
    if scoring is None:
        scoring = load_scoring(rules, params)
    return SimConfig(
        n_sims=int(n_sims),
        seed=int(seed),
        assist_rate=float(assist_rate),
        scoring=scoring,
        cards=CardRules.from_rules(rules),
    )


# --- keyed random streams --------------------------------------------------------------------


def team_rng(seed: int, fixture_id: int) -> np.random.Generator:
    """The fixture's stream (both sides' goals)."""
    return np.random.default_rng([seed, _TEAM, fixture_id])


def player_rngs(seed: int, fixture_id: int, player_id: int) -> dict[str, np.random.Generator]:
    """One independent generator per component for a player in a fixture."""
    children = np.random.SeedSequence([seed, _PLAYER, fixture_id, player_id]).spawn(
        len(PLAYER_COMPONENTS)
    )
    return {
        name: np.random.Generator(np.random.PCG64(child))
        for name, child in zip(PLAYER_COMPONENTS, children, strict=True)
    }


def availability_rng(seed: int, gw: int, player_id: int) -> np.random.Generator:
    """The player's availability stream for one GW."""
    return np.random.default_rng([seed, _AVAIL, gw, player_id])


# --- team goals ------------------------------------------------------------------------------

TeamGoals = dict[tuple[int, int], tuple[np.ndarray, np.ndarray]]


def simulate_team_goals(fixture_rates: pl.DataFrame, seed: int, n_sims: int) -> TeamGoals:
    """`{(fixture_id, club_id): (goals_for, goals_against)}`, each an int array of `n_sims`.

    Per fixture: ``[home, away] ~ Poisson([rate_home, rate_away])`` from `team_rng`. Raises if a
    fixture lacks exactly one home and one away row, or the two rows' rates disagree.
    """
    _require(fixture_rates, RATES_COLUMNS, "fixture_rates")
    out: TeamGoals = {}
    rows = fixture_rates.sort(["fixture_id", "is_home"], descending=[False, True])
    for (fixture_id,), side in rows.group_by(["fixture_id"], maintain_order=True):
        if side.height != 2 or side["is_home"].to_list() != [True, False]:
            raise ValueError(f"fixture {fixture_id}: need one home and one away row")
        home, away = side.row(0, named=True), side.row(1, named=True)
        lam_h, lam_a = float(home["goals_for_rate"]), float(away["goals_for_rate"])
        if not (
            math.isclose(home["goals_against_rate"], lam_a, rel_tol=1e-9, abs_tol=1e-12)
            and math.isclose(away["goals_against_rate"], lam_h, rel_tol=1e-9, abs_tol=1e-12)
        ):
            raise ValueError(f"fixture {fixture_id}: goals_against_rate != opponent's goals_for")
        if lam_h < 0 or lam_a < 0 or not math.isfinite(lam_h + lam_a):
            raise ValueError(f"fixture {fixture_id}: goal rates must be finite and >= 0")
        goals = team_rng(seed, int(fixture_id)).poisson(
            np.array([[lam_h], [lam_a]]), size=(2, n_sims)
        )
        out[(int(fixture_id), int(home["club_id"]))] = (goals[0], goals[1])
        out[(int(fixture_id), int(away["club_id"]))] = (goals[1], goals[0])
    return out


def club_game_numbers(
    fixture_rates: pl.DataFrame, club_games_played: Mapping[int, int]
) -> dict[tuple[int, int], int]:
    """`{(fixture_id, club_id): n}`: the fixture is the club's n-th league game of the season.

    n = games the club played before the horizon + rank of the fixture among the club's horizon
    fixtures ordered by (gw, fixture_id).
    """
    out: dict[tuple[int, int], int] = {}
    rows = fixture_rates.select("club_id", "gw", "fixture_id").sort(["club_id", "gw", "fixture_id"])
    for (club_id,), club in rows.group_by(["club_id"], maintain_order=True):
        if int(club_id) not in club_games_played:
            raise KeyError(f"no games-played count for club {club_id}")
        played = int(club_games_played[int(club_id)])
        for rank, fixture_id in enumerate(club["fixture_id"].to_list(), start=1):
            out[(int(fixture_id), int(club_id))] = played + rank
    return out


# --- component draws (pure given their generator) --------------------------------------------


def bucket_minutes(
    cond_mean: float, p60: float, p1_59: float, threshold: int
) -> tuple[float, float]:
    """(minutes when 60+, minutes when 1-59) whose mix reproduces `cond_mean`.

    `cond_mean` = E[minutes | available] = xmins / p_available. Both bucket values move together
    across their ranges, [threshold, 90] and [1, threshold - 1], by the same fraction t chosen so
    ``p60 * long + p1_59 * short == cond_mean``; t is clipped to [0, 1] when the projection's
    minutes cannot be met inside the buckets.
    """
    lo_long, span_long = float(threshold), MATCH_MINUTES - threshold
    lo_short, span_short = 1.0, float(threshold - 2)
    denom = p60 * span_long + p1_59 * span_short
    if denom <= 0:
        t = 1.0 if p60 > 0 else 0.0
    else:
        t = (cond_mean - p60 * lo_long - p1_59 * lo_short) / denom
    t = min(1.0, max(0.0, t))
    return lo_long + span_long * t, lo_short + span_short * t


def draw_minutes(
    u: np.ndarray,
    available: np.ndarray,
    p60: float,
    p1_59: float,
    minutes_long: float,
    minutes_short: float,
) -> np.ndarray:
    """Minutes per sim from one uniform: 60+ if u < p60, 1-59 if u < p60 + p1_59, else 0."""
    long = available & (u < p60)
    short = available & ~long & (u < p60 + p1_59)
    return np.where(long, minutes_long, np.where(short, minutes_short, 0.0))


def draw_share_events(
    rng: np.random.Generator, team_goals: np.ndarray, weight: np.ndarray
) -> np.ndarray:
    """Per sim: how many of the team's goals the player gets, ``Binomial(team_goals, weight)``."""
    return rng.binomial(team_goals, np.clip(weight, 0.0, 1.0))


def draw_conceded(
    rng: np.random.Generator, goals_against: np.ndarray, minutes: np.ndarray
) -> np.ndarray:
    """Goals conceded while on the pitch: each goal against counts with probability min/90."""
    return rng.binomial(goals_against, np.clip(minutes / MATCH_MINUTES, 0.0, 1.0))


def draw_saves(rng: np.random.Generator, saves_per90: float, minutes: np.ndarray) -> np.ndarray:
    return rng.poisson(saves_per90 * minutes / MATCH_MINUTES)


def draw_dc(rng: np.random.Generator, dc_prob: float, minutes: np.ndarray) -> np.ndarray:
    """Defensive-contribution threshold hit: ``Bernoulli(min(dc_prob * minutes / 90, 1))``."""
    p = np.minimum(dc_prob * minutes / MATCH_MINUTES, 1.0)
    return rng.random(minutes.shape[0]) < p


def draw_card(rng: np.random.Generator, prob: float, minutes: np.ndarray) -> np.ndarray:
    """A card per appearance: ``Bernoulli(prob)`` when the player is on the pitch."""
    return (rng.random(minutes.shape[0]) < prob) & (minutes > 0)


def yellow_ban(
    count: np.ndarray, yellow: np.ndarray, game_number: int, cards: CardRules
) -> tuple[np.ndarray, np.ndarray]:
    """(new season yellow count, matches of ban triggered) after one match.

    Only yellows in club games numbered below `yellow_ban_before_club_game` count; a ban is
    triggered when such a yellow takes the count from below the threshold to the threshold.
    """
    if game_number >= cards.yellow_ban_before_club_game:
        return count, np.zeros_like(count)
    new = count + yellow.astype(count.dtype)
    hit = (count < cards.yellow_ban_threshold) & (new >= cards.yellow_ban_threshold)
    return new, hit.astype(count.dtype) * cards.yellow_ban_matches


# --- points per component (pure) -------------------------------------------------------------


def appearance_points(minutes: np.ndarray, pts: PositionScoring) -> np.ndarray:
    return np.where(
        minutes >= pts.long_play_minutes,
        pts.long_play,
        np.where(minutes > 0, pts.short_play, 0.0),
    )


def goal_points(goals: np.ndarray, pts: PositionScoring) -> np.ndarray:
    return goals * pts.goals_scored


def assist_points(assists: np.ndarray, pts: PositionScoring) -> np.ndarray:
    return assists * pts.assists


def clean_sheet(minutes: np.ndarray, goals_against: np.ndarray, threshold: int) -> np.ndarray:
    """Clean sheet: the team conceded none and the player played `threshold`+ minutes."""
    return (minutes >= threshold) & (goals_against == 0)


def clean_sheet_points(cs: np.ndarray, pts: PositionScoring) -> np.ndarray:
    return cs * pts.clean_sheets


def goals_conceded_points(conceded: np.ndarray, pts: PositionScoring) -> np.ndarray:
    return (conceded // pts.goals_conceded_per_point) * pts.goals_conceded


def saves_points(saves: np.ndarray, pts: PositionScoring) -> np.ndarray:
    return (saves // pts.saves_per_point) * pts.saves


def dc_points(hit: np.ndarray, pts: PositionScoring) -> np.ndarray:
    return hit * pts.defensive_contribution


def bonus_points(minutes: np.ndarray, bonus_per90: float) -> np.ndarray:
    """Expected bonus for the minutes played (PLAN: bonus/90 added per minute); fractional."""
    return bonus_per90 * minutes / MATCH_MINUTES


def card_points(yellow: np.ndarray, red: np.ndarray, pts: PositionScoring) -> np.ndarray:
    return yellow * pts.yellow_cards + red * pts.red_cards


# --- per player ------------------------------------------------------------------------------


@dataclass
class PlayerSim:
    """One player's simulated GWs. Arrays are (len(gws), n_sims); a double GW sums its fixtures.

    `points` are whole event points only (int64; no bonus). `bonus` is the expected bonus for the
    simulated minutes (float); it enters means, never distributions. `bonus=None` means none.
    """

    player_id: int
    position: str
    gws: tuple[int, ...]
    points: np.ndarray  # int64: whole event points (no bonus)
    minutes: np.ndarray
    events: dict[str, np.ndarray]  # EVENTS -> counts per GW
    bonus: np.ndarray | None = None  # float: expected bonus for the simulated minutes

    def __post_init__(self) -> None:
        if self.bonus is None:
            self.bonus = np.zeros(np.shape(self.points))
        if np.shape(self.bonus) != np.shape(self.points):
            raise ValueError(f"player {self.player_id}: bonus and points shapes differ")

    @property
    def mean_points(self) -> np.ndarray:
        """Expected points per GW row: event points' mean + expected bonus' mean."""
        return self.points.mean(axis=1) + self.bonus.mean(axis=1)


def _require(df: pl.DataFrame, cols: Iterable[str], name: str) -> None:
    missing = [c for c in cols if c not in df.columns]
    if missing:
        raise KeyError(f"{name} is missing columns {missing}")


def simulate_player(
    rows: list[dict[str, Any]],
    team_goals: TeamGoals,
    game_numbers: Mapping[tuple[int, int], int],
    cfg: SimConfig,
) -> PlayerSim:
    """Simulate one player's fixtures (`rows`: that player's projection rows)."""
    rows = sorted(rows, key=lambda r: (r["gw"], r["fixture_id"]))
    n, seed = cfg.n_sims, cfg.seed
    player_id, position = int(rows[0]["player_id"]), str(rows[0]["position"])
    pts = cfg.points(position)
    gws = tuple(sorted({int(r["gw"]) for r in rows}))
    gw_index = {gw: i for i, gw in enumerate(gws)}

    # availability once per GW, from the GW's first fixture row
    available: dict[int, np.ndarray] = {}
    for r in rows:
        gw = int(r["gw"])
        if gw not in available:
            u = availability_rng(seed, gw, player_id).random(n)
            available[gw] = u < float(r["p_available"])

    points = np.zeros((len(gws), n), dtype=np.int64)
    bonus = np.zeros((len(gws), n))
    minutes_gw = np.zeros((len(gws), n))
    events = {name: np.zeros((len(gws), n), dtype=np.int64) for name in EVENTS}
    yellows = np.full(n, int(rows[0]["yellow_cards_season"]), dtype=np.int64)
    ban_left = np.zeros(n, dtype=np.int64)

    for r in rows:
        fixture_id, club_id, gw = int(r["fixture_id"]), int(r["club_id"]), int(r["gw"])
        key = (fixture_id, club_id)
        if key not in team_goals:
            raise KeyError(f"player {player_id}: no fixture rate for fixture/club {key}")
        goals_for, goals_against = team_goals[key]
        rng = player_rngs(seed, fixture_id, player_id)

        p_avail, p60, p1_59 = float(r["p_available"]), float(r["p60"]), float(r["p1_59"])
        xmins = float(r["xmins"])
        cond_mean = xmins / p_avail if p_avail > 0 else 0.0
        m_long, m_short = bucket_minutes(cond_mean, p60, p1_59, pts.long_play_minutes)
        u = rng["minutes"].random(n)
        banned = ban_left > 0
        ban_left = ban_left - banned
        minutes = draw_minutes(u, available[gw] & ~banned, p60, p1_59, m_long, m_short)

        scale = minutes / xmins if xmins > 0 else np.zeros(n)
        goals = draw_share_events(rng["goals"], goals_for, float(r["xg_share"]) * scale)
        assists = draw_share_events(
            rng["assists"], goals_for, float(r["xa_share"]) * cfg.assist_rate * scale
        )
        saves = draw_saves(rng["saves"], float(r["saves_per90"]), minutes)
        dc = draw_dc(rng["dc"], float(r["dc_prob"]), minutes)
        yellow = draw_card(rng["yellow"], float(r["yellow_prob"]), minutes)
        red = draw_card(rng["red"], float(r["red_prob"]), minutes)
        conceded = draw_conceded(rng["conceded"], goals_against, minutes)
        cs = clean_sheet(minutes, goals_against, pts.clean_sheet_minutes)

        yellows, ban = yellow_ban(yellows, yellow, game_numbers[key], cfg.cards)
        ban_left = ban_left + ban

        fixture_points = (
            appearance_points(minutes, pts)
            + goal_points(goals, pts)
            + assist_points(assists, pts)
            + clean_sheet_points(cs, pts)
            + goals_conceded_points(conceded, pts)
            + saves_points(saves, pts)
            + dc_points(dc, pts)
            + card_points(yellow, red, pts)
        )
        i = gw_index[gw]
        points[i] += np.rint(fixture_points).astype(np.int64)  # whole: scoring is integer
        bonus[i] += bonus_points(minutes, float(r["bonus_per90"]))
        minutes_gw[i] += minutes
        for name, value in (
            ("appearances", minutes > 0),
            ("goals", goals),
            ("assists", assists),
            ("clean_sheets", cs),
            ("conceded", conceded),
            ("saves", saves),
            ("dc", dc),
            ("yellow", yellow),
            ("red", red),
            ("banned", banned),
        ):
            events[name][i] += value
    return PlayerSim(player_id, position, gws, points, minutes_gw, events, bonus)


def simulate_players(
    projections: pl.DataFrame,
    fixture_rates: pl.DataFrame,
    club_games_played: Mapping[int, int],
    cfg: SimConfig,
    player_ids: Iterable[int] | None = None,
) -> Iterator[PlayerSim]:
    """Yield a `PlayerSim` per player (ascending id) with a projection row and p_available > 0.

    `projections`: contract §5 rows; `fixture_rates`: contract §4 rows covering every projected
    fixture; `club_games_played`: league games each club played before the horizon (for the
    yellow-card ban window). `player_ids` restricts the players simulated; because streams are
    keyed, a player's results do not depend on which other players are simulated.
    """
    _require(projections, PROJECTION_COLUMNS, "projections")
    team_goals = simulate_team_goals(fixture_rates, cfg.seed, cfg.n_sims)
    game_numbers = club_game_numbers(fixture_rates, club_games_played)
    proj = projections.select(PROJECTION_COLUMNS)
    if player_ids is not None:
        proj = proj.filter(pl.col("player_id").is_in(list(player_ids)))
    if proj.select(pl.any_horizontal(pl.all().is_null()).any()).item():
        raise ValueError("projections have nulls in columns the simulator needs")
    differing = (
        proj.group_by("player_id", "gw")
        .agg(pl.col("p_available").n_unique().alias("n"))
        .filter(pl.col("n") > 1)
    )
    if differing.height:
        log.warning(
            "%d player-GWs have different p_available across a double; the GW's first fixture "
            "row is used",
            differing.height,
        )
    keep = proj.group_by("player_id").agg(pl.col("p_available").max().alias("p_max"))
    keep = keep.filter(pl.col("p_max") > 0)["player_id"]
    proj = proj.filter(pl.col("player_id").is_in(keep.to_list())).sort(
        ["player_id", "gw", "fixture_id"]
    )
    for _, group in proj.group_by(["player_id"], maintain_order=True):
        yield simulate_player(group.to_dicts(), team_goals, game_numbers, cfg)
