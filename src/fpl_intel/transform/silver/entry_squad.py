"""silver.entry_squad: the 15-man squad of the latest picks gw with purchase and sell prices.

Contract: docs/contracts/silver.md v1.1. The public API does not expose FPL's own selling prices,
so `sell_price` is derived: `now_cost` if it has not risen above the purchase price, else the
purchase price plus `rules.yaml prices.sell_profit_share` of the rise, in integer tenths (floor).
Needs silver `player_gw` (initial-squad purchase prices) and `players`.
"""

from __future__ import annotations

import logging
import math
import re
from fractions import Fraction

import polars as pl

from fpl_intel.ingest.bronze import latest_files_glob
from fpl_intel.transform.context import BuildContext, extract, read_json
from fpl_intel.transform.schemas import BOOL, I32, POSITIONS, UTF8, col, fail
from fpl_intel.transform.silver._entry import req, rules

T = "entry_squad"
log = logging.getLogger("fpl_intel.silver")
FREE_HIT = "freehit"

COLS = {
    "team_id": col(I32, src=None),
    "gw": col(I32, src=None),
    "slot": col(I32, src=None),
    "player_id": col(I32, src=None),
    "position": col(UTF8, src=None),
    "club_id": col(I32, src=None),
    "is_captain": col(BOOL, src=None),
    "is_vice_captain": col(BOOL, src=None),
    "multiplier": col(I32, src=None),
    "purchase_price": col(I32, src=None),
    "purchase_gw": col(I32, src=None),
    "purchase_source": col(UTF8, src=None),
    "now_cost": col(I32, src=None),
    "sell_price": col(I32, src=None),
    "bronze_run_ts": col(UTF8, src=None),
}
PK = ["team_id", "player_id"]
_ALL = list(COLS)


def sell_price(now_cost: int, purchase_price: int, share: float | str) -> int:
    """Sell price in tenths of GBPm: no profit on falls, `share` of a rise, rounded down."""
    if now_cost <= purchase_price:
        return now_cost
    return purchase_price + math.floor((now_cost - purchase_price) * Fraction(str(share)))


def _check_one_squad(df: pl.DataFrame, who: str) -> None:
    sq = rules()["squad"]
    if df.height != sq["size"]:
        fail(T, f"squad must have {sq['size']} rows", f"{who}{df.height}")
    counts = {p: int((df["position"] == p).sum()) for p in POSITIONS}
    if counts != {p: sq["positions"][p] for p in POSITIONS}:
        fail(T, f"positions must be {sq['positions']}", f"{who}{counts}")
    clubs = df.group_by("club_id").len().filter(pl.col("len") > sq["max_per_club"])
    if clubs.height:
        fail(T, f"more than {sq['max_per_club']} players from one club", f"{who}{clubs.rows()}")
    if int(df["is_captain"].sum()) != 1 or int(df["is_vice_captain"].sum()) != 1:
        fail(T, "exactly one captain and one vice-captain required", who.rstrip(": "))
    bad = df.filter(
        (pl.col("sell_price") > pl.max_horizontal("now_cost", "purchase_price"))
        | (pl.col("sell_price") < pl.min_horizontal("now_cost", "purchase_price"))
    )
    if bad.height:
        fail(
            T,
            "sell_price outside [min, max] of now_cost and purchase_price",
            f"{who}{bad.rows()[:3]}",
        )


def _check_squad(df: pl.DataFrame, tables: dict) -> None:
    """Every rule is checked per team (silver contract v1.2)."""
    if df.height == 0:
        fail(T, "must not be empty")
    for tid in df["team_id"].unique(maintain_order=True).to_list():
        _check_one_squad(df.filter(pl.col("team_id") == tid), f"team {tid}: ")


CHECKS = [_check_squad]


def _squad_picks(ctx: BuildContext, tid: int, fh_gws: set[int]) -> tuple[int, object, dict]:
    """(gw, run, picks body) of the latest picks gw that is not a Free Hit."""
    found = latest_files_glob(f"entry/{tid}/picks/*.json")
    by_gw = {}
    for rel, (run, path) in found.items():
        m = re.fullmatch(rf"entry/{tid}/picks/(\d+)\.json", rel)
        if m:
            by_gw[int(m.group(1))] = (run, path)
    if not by_gw:
        fail(T, "bronze input missing", f"entry/{tid}/picks/*.json")
    bodies = {gw: read_json(path) for gw, (_, path) in by_gw.items()}
    for gw, body in bodies.items():
        if req(T, body, "active_chip", f"picks {gw}") == FREE_HIT:
            fh_gws.add(gw)
    for gw in sorted(by_gw, reverse=True):
        if gw not in fh_gws:
            return gw, by_gw[gw][0], bodies[gw]
    fail(T, "no non-Free-Hit picks gw found")
    raise AssertionError  # unreachable


def _initial_price(player_gw: pl.DataFrame, pid: int, started: int) -> int:
    rows = player_gw.filter((pl.col("player_id") == pid) & (pl.col("gw") >= started))
    if rows.height == 0:
        fail(T, "no player_gw row to price an initial-squad player", f"player {pid}")
    order = ["gw"] + (["fixture_id"] if "fixture_id" in rows.columns else [])
    return int(rows.sort(order)["value"][0])


def build(ctx: BuildContext) -> pl.DataFrame:
    if "player_gw" not in ctx.tables:
        raise NotImplementedError("silver.entry_squad needs player_gw")
    if "players" not in ctx.tables:
        raise NotImplementedError("silver.entry_squad needs players")
    return pl.concat([_team_squad(ctx, tid) for tid in ctx.team_ids()])


def _team_squad(ctx: BuildContext, tid: int) -> pl.DataFrame:
    """One team's squad, from that team's own picks, transfers, chips and history only."""
    share = rules()["prices"]["sell_profit_share"]
    _, entry = ctx.latest_json(T, f"entry/{tid}/entry.json")
    started = req(T, entry, "started_event", "entry.json")
    _, hist = ctx.latest_json(T, f"entry/{tid}/history.json")
    fh_gws = {
        req(T, c, "event", "history.chips")
        for c in req(T, hist, "chips", "history.json")
        if req(T, c, "name", "history.chips") == FREE_HIT
    }
    gw, run, body = _squad_picks(ctx, tid, fh_gws)
    _, transfers = ctx.latest_json(T, f"entry/{tid}/transfers.json")
    latest_in: dict[int, tuple[str, int, int]] = {}  # player -> (time, event, cost)
    for tr in transfers:
        ev = req(T, tr, "event", "transfers.json")
        if ev > gw or ev in fh_gws:
            continue
        key = (req(T, tr, "time", "transfers.json"), ev, req(T, tr, "element_in_cost", "transfers"))
        pid = req(T, tr, "element_in", "transfers.json")
        if pid not in latest_in or key[:2] > latest_in[pid][:2]:
            latest_in[pid] = key

    players = ctx.tables["players"].select("player_id", "position", "team_id", "now_cost")
    info = {r["player_id"]: r for r in players.iter_rows(named=True)}
    records = []
    for pick in req(T, body, "picks", f"picks {gw}"):
        pid = req(T, pick, "element", f"picks {gw}")
        if pid not in info:
            fail(T, "picked player not in players", f"player {pid}")
        if pid in latest_in:
            _, p_gw, price = latest_in[pid]
            source = "transfer"
        else:
            p_gw, price, source = (
                started,
                _initial_price(ctx.tables["player_gw"], pid, started),
                "initial",
            )
        now = info[pid]["now_cost"]
        records.append(
            {
                "team_id": tid,
                "gw": gw,
                "slot": req(T, pick, "position", f"picks {gw}"),
                "player_id": pid,
                "position": info[pid]["position"],
                "club_id": info[pid]["team_id"],
                "is_captain": req(T, pick, "is_captain", f"picks {gw}"),
                "is_vice_captain": req(T, pick, "is_vice_captain", f"picks {gw}"),
                "multiplier": req(T, pick, "multiplier", f"picks {gw}"),
                "purchase_price": price,
                "purchase_gw": p_gw,
                "purchase_source": source,
                "now_cost": now,
                "sell_price": sell_price(now, price, share),
                "bronze_run_ts": run.run_ts,
            }
        )
    computed = {name: (lambda rec, n=name: rec[n]) for name in _ALL}
    df = extract(T, COLS, records, computed)
    eh = req(T, body, "entry_history", f"picks {gw}")
    log.info(
        "silver.%s: gw %d sum(now_cost)=%d sum(sell_price)=%d bank=%d fpl value=%d",
        T,
        gw,
        df["now_cost"].sum(),
        df["sell_price"].sum(),
        req(T, eh, "bank"),
        req(T, eh, "value"),
    )
    return df
