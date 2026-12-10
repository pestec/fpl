"""gold.card_risk: yellow-card suspension risk per player (contract phase 3 section 7).

Rules (`config/rules.yaml` `cards`): `yellow_ban_threshold` (5) yellows, collected up to and
including the club's `yellow_ban_before_club_game` (19th) league game, give a ban of
`yellow_ban_matches` (1) match. `threshold`, `deadline_game` are copied from the rules.
**Reading of the deadline:** a yellow in a club game numbered <= `deadline_game` counts; the first
game that no longer counts is game `deadline_game + 1` ("after the deadline game"). If the owner
reads the rule as "games 1..18 only" this is a one-line change (open question in the T7 report).

Inputs: silver `players` (`yellow_cards`, `team_id`), silver `fixtures` (finished fixtures with
`gw <= as_of_gw` give the club's games played; postponed games that were not played do not count),
the run's `projections` (per player and fixture), and optionally silver `player_gw`.

Per player:
- `yellow_cards_season`: silver players.yellow_cards (the latest bootstrap snapshot).
- `club_games_played`: finished fixtures of the club with `gw <= as_of_gw`.
- `yellows_to_ban` = max(threshold - yellows, 0).
- `banned_next_gw`: the player's ban is still to be served: he reached the threshold within the
  window (club game number <= deadline_game) **in the club's most recent played GW** (so the ban
  falls on the club's next match). Without `player_gw` the history is unknown, so the fallback is
  "yellows >= threshold and club_games_played <= deadline_game", which also flags bans already
  served; the run step always passes `player_gw`. With `player_gw` the trigger GW is the first GW
  (<= as_of_gw) where the cumulative yellows reach the threshold. Second bans (10 yellows) are not
  modelled.
- `p_ban_next_gw`: 1.0 if `banned_next_gw`; else the probability that the player reaches the
  threshold in the matches of `target_gw` whose club game number (played + 1, +2 for a double GW,
  ordered by kickoff) is <= `deadline_game`. Each match: `q = p_available * (p60 + p1_59) *
  yellow_prob` (yellow_prob is per appearance; the appearance factor is the same one the cards
  points use), matches independent, so the answer is P(Poisson-binomial >= yellows_to_ban). A
  double GW therefore counts both matches (a player on 3 yellows needs both; on 4, either). It is
  0 when the club is past its deadline game, blanks in `target_gw`, or has no projection row
  (e.g. a player the projection does not cover).
"""

from __future__ import annotations

import polars as pl

I32 = pl.Int32

SCHEMA = {
    "player_id": I32,
    "yellow_cards_season": I32,
    "club_games_played": I32,
    "threshold": I32,
    "deadline_game": I32,
    "yellows_to_ban": I32,
    "p_ban_next_gw": pl.Float64,
    "banned_next_gw": pl.Boolean,
}


def p_at_least(probs: list[float], k: int) -> float:
    """P(at least k of the independent Bernoulli(probs) succeed)."""
    if k <= 0:
        return 1.0
    if k > len(probs):
        return 0.0
    dist = [1.0] + [0.0] * k  # dist[j] = P(exactly j successes so far), j = k absorbs
    for q in probs:
        nxt = [0.0] * (k + 1)
        for j, mass in enumerate(dist):
            if j == k:
                nxt[k] += mass
                continue
            nxt[j] += mass * (1.0 - q)
            nxt[j + 1] += mass * q
        dist = nxt
    return min(max(dist[k], 0.0), 1.0)


def _club_games(fixtures: pl.DataFrame, as_of_gw: int) -> pl.DataFrame:
    """(club_id, gw) rows, one per finished fixture of the club with gw <= as_of_gw."""
    done = fixtures.filter(pl.col("finished"), pl.col("gw") <= as_of_gw)
    return pl.concat(
        [
            done.select(pl.col("team_h").alias("club_id"), "gw"),
            done.select(pl.col("team_a").alias("club_id"), "gw"),
        ]
    )


def _trigger_gw(player_gw: pl.DataFrame, as_of_gw: int, threshold: int) -> dict[int, int]:
    """player_id -> first GW (<= as_of_gw) where the cumulative yellows reach `threshold`."""
    per_gw = (
        player_gw.filter(pl.col("gw") <= as_of_gw)
        .group_by("player_id", "gw")
        .agg(pl.col("yellow_cards").sum().alias("y"))
        .sort("player_id", "gw")
        .with_columns(pl.col("y").cum_sum().over("player_id").alias("cum"))
        .filter(pl.col("cum") >= threshold)
        .group_by("player_id")
        .agg(pl.col("gw").min())
    )
    return dict(zip(per_gw["player_id"].to_list(), per_gw["gw"].to_list(), strict=True))


def card_risk(
    players: pl.DataFrame,
    fixtures: pl.DataFrame,
    projections: pl.DataFrame,
    as_of_gw: int,
    target_gw: int,
    rules: dict,
    player_gw: pl.DataFrame | None = None,
) -> pl.DataFrame:
    """One row per player in `players`, sorted by player_id; see the module docstring."""
    cfg = rules["cards"]
    threshold = int(cfg["yellow_ban_threshold"])
    deadline = int(cfg["yellow_ban_before_club_game"])

    games = _club_games(fixtures, as_of_gw)
    played = dict(games.group_by("club_id").len().iter_rows())
    last_gw = dict(games.group_by("club_id").agg(pl.col("gw").max()).iter_rows())
    trigger = _trigger_gw(player_gw, as_of_gw, threshold) if player_gw is not None else {}

    def games_through(club: int, gw: int) -> int:
        return games.filter(pl.col("club_id") == club, pl.col("gw") <= gw).height

    # per player: yellow probability of each target_gw match, in kickoff order
    kick = fixtures.select("fixture_id", "kickoff_time")
    nxt = (
        projections.filter(pl.col("gw") == target_gw)
        .join(kick, on="fixture_id", how="left")
        .with_columns(
            (pl.col("p_available") * (pl.col("p60") + pl.col("p1_59")) * pl.col("yellow_prob"))
            .clip(0.0, 1.0)
            .alias("q")
        )
        .sort("player_id", "kickoff_time", "fixture_id", nulls_last=True)
        .group_by("player_id", maintain_order=True)
        .agg(pl.col("q"))
    )
    match_q = dict(zip(nxt["player_id"].to_list(), nxt["q"].to_list(), strict=True))

    rows = []
    for pid, club, yellows in (
        players.sort("player_id").select("player_id", "team_id", "yellow_cards").iter_rows()
    ):
        n_played = int(played.get(club, 0))
        if player_gw is None:
            banned = yellows >= threshold and n_played <= deadline
        else:
            t = trigger.get(pid)
            banned = t is not None and t == last_gw.get(club) and games_through(club, t) <= deadline
        to_ban = max(threshold - yellows, 0)
        if banned:
            p_ban = 1.0
        elif to_ban == 0:
            p_ban = 0.0
        else:
            qs = [
                q for i, q in enumerate(match_q.get(pid, []), start=1) if n_played + i <= deadline
            ]
            p_ban = p_at_least(qs, to_ban)
        rows.append((pid, yellows, n_played, threshold, deadline, to_ban, p_ban, bool(banned)))
    return pl.DataFrame(rows, schema=SCHEMA, orient="row")
