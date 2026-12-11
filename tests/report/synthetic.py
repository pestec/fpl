"""A small synthetic decision run for the report tests; every gold frame validates (T1 schemas)."""

from __future__ import annotations

import json
from datetime import UTC, date, datetime

import polars as pl

from fpl_intel.report.weekly_report import ReportInputs
from fpl_intel.transform.gold.schemas import ALL_TABLES, validate

I32 = pl.Int32
PROV = {"model_version": "1", "inputs_hash": "abc123"}
GW = 14
GWS = (14, 15)
# (id, web_name, club, position, price tenths)
PLAYERS = [
    (1, "Alpha", 1, "GKP", 50), (2, "Bravo", 2, "GKP", 40),
    (3, "Charlie", 1, "DEF", 55), (4, "Delta", 2, "DEF", 50), (5, "Echo", 3, "DEF", 45),
    (6, "Foxtrot", 4, "DEF", 45), (7, "Golf", 5, "DEF", 40),
    (8, "Hotel", 1, "MID", 100), (9, "India", 2, "MID", 80), (10, "Juliet", 3, "MID", 65),
    (11, "Kilo", 4, "MID", 55), (12, "Lima", 5, "MID", 50),
    (13, "Mike", 2, "FWD", 90), (14, "Nov|ember", 3, "FWD", 70), (15, "Oscar", 4, "FWD", 45),
    (16, "Papa", 5, "MID", 66),
]  # fmt: skip
SQUAD = list(range(1, 16))
XI = [1, 3, 4, 5, 6, 8, 9, 10, 11, 13, 14]
BENCH = [2, 12, 7, 15]  # GK first, then outfield


def _df(rows: list[dict], table: str) -> pl.DataFrame:
    return validate(ALL_TABLES[table], pl.DataFrame(rows, schema=ALL_TABLES[table].schema))


def _xpts(pid: int) -> float:
    return round(2.0 + (pid * 37 % 50) / 10, 2)


def _runs(dec: str, proj: str, team: int) -> pl.DataFrame:
    base = {
        "as_of_gw": GW - 1, "target_gw": GW, "gw_from": GW, "gw_to": GW + 1, "status": "complete",
        "created_at": datetime(2026, 12, 10, 9, 0, tzinfo=UTC),
        "model_role": "champion", "params_version": "2", "rules_season": "2026-27",
        "silver_built_at": datetime(2026, 12, 10, 8, 0, tzinfo=UTC),
        "silver_bootstrap_run_ts": "20261210T080000Z",
        "availability_snapshot": date(2026, 12, 10), "availability_note": None,
        "n_sims": 5000, "seed": 13, "haul_min_pts": 10, "blank_max_pts": 2,
        "captain_threshold_basis": "player", "git_commit": None, "logged_at": None,
    }  # fmt: skip
    rows = [
        {**base, "run_id": proj, "run_kind": "projection", "team_id": None,
         "projection_run_id": None, "inputs_hash": "p",
         "model_versions": json.dumps({"player_points": "3", "sim": "2", "team_strength": "1"})},
        {**base, "run_id": dec, "run_kind": "decision", "team_id": team,
         "projection_run_id": proj, "inputs_hash": "d",
         "model_versions": json.dumps({"entry_state": "1", "optimise": "1", "analysis": "1"})},
    ]  # fmt: skip
    return validate(ALL_TABLES["runs"], pl.DataFrame(rows, schema=ALL_TABLES["runs"].schema))


def make_inputs(team_id: int = 312597, risk_appetite: str = "balanced") -> ReportInputs:
    dec, proj = f"20261210T090000Z-d{team_id}", "20261210T085000Z-proj"
    run = {"run_id": dec, "team_id": team_id, **PROV}
    chips = {
        "freehit": {"available": True, "expires_after_gw": 19, "used_gw": None},
        "wildcard": {"available": False, "expires_after_gw": 19, "used_gw": 8},
        "bboost": {"available": True, "expires_after_gw": 19, "used_gw": None},
        "3xc": {"available": True, "expires_after_gw": 19, "used_gw": None},
    }
    entry = _df(
        [{**run, "target_gw": GW, "bank": 15, "squad_sell_value": 980, "free_transfers": 2,
          "ft_source": "derived", "picks_gw": GW - 1, "chips_json": json.dumps(chips)}],
        "entry_state",
    )  # fmt: skip

    plan_rows, move_rows = [], []
    for pid, rank, n, hit in (("hold", 0, 0, 0), ("p1", 1, 1, 0), ("p2", 2, 3, 4)):
        for gw in GWS:
            first = gw == GW
            plan_rows.append(
                {**run, "gw": gw, "plan_id": pid, "plan_rank": rank,
                 "n_transfers": n if first else 0, "free_used": min(n, 2) if first else 0,
                 "paid_transfers": (1 if hit else 0) if first else 0,
                 "hit_cost": hit if first else 0, "ft_before": 2, "ft_after": 1,
                 "bank_after": 15, "xi_xpts": 60.0 + rank + gw / 100,
                 "net_xpts": 60.0 + rank + gw / 100 - (hit if first else 0),
                 "objective": 120.5 + rank,
                 "solver_status": "time_limit" if pid == "p2" else "optimal",
                 "solver_gap": 0.012 if pid == "p2" else None}
            )  # fmt: skip
    for pid, outs, ins in (("p1", [10], [16]), ("p2", [7, 12, 15], [16, 10, 3])):
        for d, ids in (("out", outs), ("in", ins)):
            for p in ids:
                row = next(x for x in PLAYERS if x[0] == p)
                move_rows.append(
                    {**run, "gw": GW, "plan_id": pid, "direction": d, "player_id": p,
                     "position": row[3], "club_id": row[2], "price": row[4]}
                )  # fmt: skip
    plans, moves = _df(plan_rows, "plans"), _df(move_rows, "plan_moves")

    lu = []
    for pid in ("hold", "p1"):
        for gw in GWS:
            for p in SQUAD:
                is_xi = p in XI
                lu.append(
                    {**run, "plan_id": pid, "gw": gw, "player_id": p,
                     "role": "xi" if is_xi else "bench",
                     "bench_order": None if is_xi else BENCH.index(p) + 1,
                     "is_captain": p == 8, "is_vice": p == 9, "xpts": _xpts(p),
                     "formation": "4-4-2" if pid == "hold" else "3-5-2"}
                )  # fmt: skip
    lineup = _df(lu, "lineup")

    cap_rows = []
    for i, (p, mean, haul, blank) in enumerate(
        [(8, 7.1, 0.21, 0.10), (13, 6.4, 0.25, 0.15), (9, 5.9, 0.14, 0.05)], start=1
    ):
        cap_rows.append(
            {**run, "plan_id": "p1", "player_id": p, "rank": i, "mean": mean, "haul_pct": haul,
             "blank_pct": blank, "p10": 1.0, "p90": 12.0, "pick_safe": p == 9,
             "pick_balanced": p == 8, "pick_bold": p == 13}
        )  # fmt: skip
    captain = _df(cap_rows, "captain")

    sq = [
        {**run, "horizon": 2, "plan_id": "hold", "gw_from": GW, "gw_to": GW + 1, "xi_mean": 119.8,
         "xi_p10": 100.0, "xi_p50": 119.5, "xi_p90": 140.0, "delta_vs_hold_mean": None,
         "beats_hold_pct": None, "worse_than_hold_pct": None, "hit_cost": 0,
         "net_after_hits_mean": 119.8},
        {**run, "horizon": 2, "plan_id": "p1", "gw_from": GW, "gw_to": GW + 1, "xi_mean": 121.35,
         "xi_p10": 101.5, "xi_p50": 121.0, "xi_p90": 142.25, "delta_vs_hold_mean": 1.55,
         "beats_hold_pct": 0.583, "worse_than_hold_pct": 0.417, "hit_cost": 0,
         "net_after_hits_mean": 121.35},
        {**run, "horizon": 2, "plan_id": "p2", "gw_from": GW, "gw_to": GW + 1, "xi_mean": 123.0,
         "xi_p10": 100.0, "xi_p50": 122.0, "xi_p90": 146.0, "delta_vs_hold_mean": 3.2,
         "beats_hold_pct": 0.55, "worse_than_hold_pct": 0.45, "hit_cost": 4,
         "net_after_hits_mean": 119.0},
    ]  # fmt: skip
    sim_squad = _df(sq, "sim_squad")

    cv = []
    gains = {
        "freehit": [3.456, 9.1],
        "wildcard": [0.0, 0.0],
        "bboost": [4.2, 6.0],
        "3xc": [5.0, 2.5],
    }
    for chip, g in gains.items():
        avail = chip != "wildcard"
        for gw, gain in zip(GWS, g, strict=True):
            if not avail:
                rec = "unavailable"
            else:
                rec = "play" if chip == "freehit" and gain == max(g) else "hold"
            cv.append(
                {**run, "chip": chip, "gw": gw, "available": avail, "expires_after_gw": 19,
                 "baseline_xpts": 60.0, "chip_xpts": 60.0 + gain, "gain_xpts": gain,
                 "recommend": rec}
            )  # fmt: skip
    chip_values = _df(cv, "chip_values")

    pr = {"run_id": proj, **PROV}
    template = _df(
        [{**pr, "player_id": p, "n_entries": 100, "owned_pct": o, "captain_pct": c, "eo": e,
          "moves_in_3gw": i, "moves_out_3gw": 3}
         for p, o, c, e, i in ((8, 0.9, 0.5, 1.4, 12), (13, 0.4, 0.1, 0.5, 5),
                               (9, 0.6, 0.2, 0.8, 0),
                               (1, 0.2, 0.0, 0.2, 1), (10, 0.3, 0.0, 0.3, 2))],
        "template",
    )  # fmt: skip
    card_risk = _df(
        [{**pr, "player_id": p, "yellow_cards_season": y, "club_games_played": 13, "threshold": 5,
          "deadline_game": 19, "yellows_to_ban": 5 - y, "p_ban_next_gw": pb,
          "banned_next_gw": y >= 5}
         for p, y, pb in ((3, 4, 0.12), (4, 5, 1.0), (8, 1, 0.0))],
        "card_risk",
    )  # fmt: skip
    price_watch = _df(
        [{**pr, "player_id": p, "now_cost": c, "cost_change_event": ch, "net_transfers_event": n,
          "net_transfer_ratio": 0.01, "rank_rise": 3, "rank_fall": 40}
         for p, c, ch, n in ((8, 100, 1, 52000), (9, 80, 0, -1200))],
        "price_watch",
    )  # fmt: skip
    sim_player = _df(
        [{**pr, "player_id": p, "gw_from": GW, "gw_to": GW, "mean": _xpts(p), "p10": 0.0,
          "p50": 2.0, "p90": 9.0, "haul_pct": 0.1, "blank_pct": 0.2, "p_appear": 0.9,
          "n_sims": 5000}
         for p in SQUAD],
        "sim_player",
    )  # fmt: skip

    players = pl.DataFrame(
        [
            {"player_id": p, "web_name": n, "team_id": c, "position": pos, "now_cost": cost,
             "status": "d" if p == 4 else "a",
             "chance_of_playing_next_round": 75 if p == 4 else None,
             "news": "Knock - 75% chance of playing" if p == 4 else ""}
            for p, n, c, pos, cost in PLAYERS
        ],
        schema_overrides={"chance_of_playing_next_round": I32},
    )  # fmt: skip
    teams = pl.DataFrame(
        {"team_id": [1, 2, 3, 4, 5], "short_name": ["ARS", "BOU", "CHE", "EVE", "LIV"]},
        schema={"team_id": I32, "short_name": pl.Utf8},
    )
    gameweeks = pl.DataFrame(
        {"gw": [GW], "deadline_time": [datetime(2026, 12, 12, 11, 0, tzinfo=UTC)]},
        schema={"gw": I32, "deadline_time": pl.Datetime("us", "UTC")},
    )
    entry_squad = pl.DataFrame(
        [{"player_id": p, "sell_price": next(x for x in PLAYERS if x[0] == p)[4] - (p % 3)}
         for p in SQUAD]
    )  # fmt: skip
    return ReportInputs(
        runs=_runs(dec, proj, team_id), decision_run_id=dec, team_id=team_id,
        risk_appetite=risk_appetite, entry_state=entry, plans=plans, plan_moves=moves,
        lineup=lineup, captain=captain, sim_squad=sim_squad, chip_values=chip_values,
        template=template, card_risk=card_risk, price_watch=price_watch, sim_player=sim_player,
        players=players, teams=teams, gameweeks=gameweeks, entry_squad=entry_squad,
    )  # fmt: skip
