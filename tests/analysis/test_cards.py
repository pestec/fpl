"""gold.card_risk: yellow-card ban risk. Offline, synthetic frames."""

from __future__ import annotations

import polars as pl
import pytest

from fpl_intel.analysis.cards import card_risk, p_at_least

RULES = {"cards": {"yellow_ban_threshold": 5, "yellow_ban_before_club_game": 19}}
CLUB = 1


def fixtures(played: int, target_gw: int, double: bool = False, rival: int = 2) -> pl.DataFrame:
    """Club 1 has finished fixtures in GW1..played, then one (or two) fixtures in `target_gw`."""
    rows = []
    fid = 0
    for gw in range(1, played + 1):
        fid += 1
        rows.append((fid, gw, CLUB, rival, True, f"2026-09-{gw:02d}T14:00:00"))
    for k in range(2 if double else 1):
        fid += 1
        rows.append((fid, target_gw, CLUB, rival, False, f"2026-12-0{k + 1}T14:00:00"))
    return pl.DataFrame(
        rows,
        schema={
            "fixture_id": pl.Int32, "gw": pl.Int32, "team_h": pl.Int32, "team_a": pl.Int32,
            "finished": pl.Boolean, "kickoff_time": pl.Utf8,
        },
        orient="row",
    )  # fmt: skip


def players(*rows: tuple[int, int]) -> pl.DataFrame:
    """rows: (player_id, yellow_cards)."""
    return pl.DataFrame(
        [(pid, CLUB, y) for pid, y in rows],
        schema={"player_id": pl.Int32, "team_id": pl.Int32, "yellow_cards": pl.Int32},
        orient="row",
    )


def projections(fx: pl.DataFrame, target_gw: int, pids, yp: float = 0.2, **kw) -> pl.DataFrame:
    rows = []
    for pid in pids:
        for fid in fx.filter(pl.col("gw") == target_gw)["fixture_id"]:
            rows.append(
                (pid, fid, target_gw, kw.get("p_available", 1.0), kw.get("p60", 1.0), 0.0, yp)
            )
    return pl.DataFrame(
        rows,
        schema={
            "player_id": pl.Int32, "fixture_id": pl.Int32, "gw": pl.Int32,
            "p_available": pl.Float64, "p60": pl.Float64, "p1_59": pl.Float64,
            "yellow_prob": pl.Float64,
        },
        orient="row",
    )  # fmt: skip


def early(*rows: tuple[int, int]) -> pl.DataFrame:
    """History with each (player_id, yellows) total booked in GW1 (never the latest GW)."""
    return pgw([(pid, 1, y) for pid, y in rows])


def run(played, yellows, *, target_gw=None, double=False, yp=0.2, player_gw=None, **kw):
    target_gw = target_gw or played + 1
    if player_gw is None:
        player_gw = early((10, yellows))
    fx = fixtures(played, target_gw, double)
    proj = projections(fx, target_gw, [10], yp, **kw)
    out = card_risk(
        players((10, yellows)), fx, proj, target_gw - 1, target_gw, RULES, player_gw=player_gw
    )
    return out.to_dicts()[0]


def test_p_at_least() -> None:
    assert p_at_least([0.5], 1) == 0.5
    assert p_at_least([0.5, 0.5], 2) == 0.25
    assert p_at_least([0.5, 0.5], 1) == 0.75
    assert p_at_least([0.5], 2) == 0.0 and p_at_least([], 0) == 1.0


def test_four_yellows_before_deadline_game_uses_yellow_prob() -> None:
    r = run(played=10, yellows=4, yp=0.2)
    assert r["p_ban_next_gw"] == pytest.approx(0.2) and not r["banned_next_gw"]
    got = (r["yellows_to_ban"], r["club_games_played"], r["threshold"], r["deadline_game"])
    assert got == (1, 10, 5, 19)


def test_appearance_probability_scales_it() -> None:
    r = run(played=10, yellows=4, yp=0.2, p_available=0.5)
    assert r["p_ban_next_gw"] == pytest.approx(0.1)


def test_fifth_yellow_means_banned() -> None:
    r = run(played=10, yellows=5, player_gw=pgw([(10, 10, 5)]))  # all in the latest GW
    assert r["banned_next_gw"] and r["p_ban_next_gw"] == 1.0 and r["yellows_to_ban"] == 0


def test_two_short_needs_two_matches_in_a_double() -> None:
    assert run(10, 3)["p_ban_next_gw"] == 0.0  # one match cannot give two yellows
    assert run(10, 3, double=True, yp=0.2)["p_ban_next_gw"] == pytest.approx(0.04)
    assert run(10, 4, double=True, yp=0.2)["p_ban_next_gw"] == pytest.approx(1 - 0.8**2)


def test_deadline_game_boundary() -> None:
    assert run(18, 4)["p_ban_next_gw"] == pytest.approx(0.2)  # next = game 19: still counts
    r = run(19, 4)  # next = game 20: past the deadline game
    assert r["p_ban_next_gw"] == 0.0 and not r["banned_next_gw"]
    # double GW straddling the deadline: only game 19 counts
    assert run(18, 4, double=True, yp=0.2)["p_ban_next_gw"] == pytest.approx(0.2)
    assert run(30, 5)["banned_next_gw"] is False  # booked long ago, ban served


def test_blank_gw_and_missing_projection() -> None:
    fx = fixtures(10, 20)  # the club's next fixture is in GW20; target GW 12 is a blank
    out = card_risk(
        players((10, 4), (11, 4)), fx, projections(fx, 20, [10]), 11, 12, RULES,
        early((10, 4), (11, 4)),
    )  # fmt: skip
    assert out["p_ban_next_gw"].to_list() == [0.0, 0.0]
    fx = fixtures(10, 11)  # player 11 has no projection rows
    out = card_risk(
        players((10, 4), (11, 4)), fx, projections(fx, 11, [10]), 10, 11, RULES,
        early((10, 4), (11, 4)),
    )  # fmt: skip
    assert out["p_ban_next_gw"].to_list() == [pytest.approx(0.2), 0.0]


def pgw(rows: list[tuple]) -> pl.DataFrame:
    return pl.DataFrame(
        rows,
        schema={"player_id": pl.Int32, "gw": pl.Int32, "yellow_cards": pl.Int32},
        orient="row",
    )


def test_served_ban_is_not_reported_with_history() -> None:
    # 5th yellow in GW5: the ban fell in GW6, so at as_of 10 he is free again
    hist = pgw([(10, g, 1) for g in range(1, 6)])
    r = run(10, 5, player_gw=hist)
    assert not r["banned_next_gw"] and r["p_ban_next_gw"] == 0.0
    # 5th yellow in the club's latest played GW (10): ban still to be served
    hist = pgw([(10, g, 1) for g in (2, 4, 6, 8, 10)])
    r = run(10, 5, player_gw=hist)
    assert r["banned_next_gw"] and r["p_ban_next_gw"] == 1.0
    # latest GW but after the deadline game: no ban
    hist = pgw([(10, g, 1) for g in (2, 4, 6, 8, 25)])
    fx = fixtures(25, 26)
    out = card_risk(players((10, 5)), fx, projections(fx, 26, [10]), 25, 26, RULES, player_gw=hist)
    assert not out["banned_next_gw"][0]


def test_every_player_gets_a_row_sorted_by_id() -> None:
    fx = fixtures(10, 11)
    out = card_risk(
        players((12, 4), (10, 0), (11, 2)), fx, projections(fx, 11, [10]), 10, 11, RULES,
        early((12, 4), (11, 2)),
    )  # fmt: skip
    assert out["yellow_cards_season"].to_list() == [0, 2, 4]  # no history rows -> 0
    assert out["player_id"].to_list() == [10, 11, 12]
    assert out.schema["p_ban_next_gw"] == pl.Float64 and out.schema["banned_next_gw"] == pl.Boolean


def test_as_of_gw_ignores_later_yellows() -> None:
    # 4 yellows by GW8, the 5th only in GW10; players.yellow_cards (latest build) says 5
    hist = pgw([(10, g, 1) for g in (2, 4, 6, 8, 10)])
    fx = fixtures(10, 11)
    proj = projections(fx, 11, [10])
    out = card_risk(players((10, 5)), fx, proj, 10, 11, RULES, hist).to_dicts()[0]
    assert out["yellow_cards_season"] == 5 and out["banned_next_gw"]
    # replay at as_of 9: club played 9 finished GWs; the GW10 yellow does not exist yet
    fx9 = fixtures(9, 10)
    proj9 = projections(fx9, 10, [10], yp=0.2)
    out = card_risk(players((10, 5)), fx9, proj9, 9, 10, RULES, hist).to_dicts()[0]
    assert out["yellow_cards_season"] == 4 and not out["banned_next_gw"]
    assert out["yellows_to_ban"] == 1 and out["p_ban_next_gw"] == pytest.approx(0.2)
