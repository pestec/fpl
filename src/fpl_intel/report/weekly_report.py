"""Weekly Markdown report (contract `docs/contracts/gold-phase3.md` section 8).

`render_report(inputs)` turns gold/silver frames into Markdown. It formats and joins; it computes
no model numbers. The only arithmetic is summing a plan's per-GW `hit_cost` / `paid_transfers` /
`net_xpts` rows into one line (see the contract gap noted in `_plan_totals`). Every section
degrades to a "not available in this run" line when its table is missing.

The report is a recommendation: nothing here, or anywhere in the platform, acts on the FPL account.
"""

from __future__ import annotations

import json
import os
from dataclasses import dataclass
from pathlib import Path

import polars as pl

from fpl_intel.paths import data_dir, load_team_config
from fpl_intel.transform.gold.runs import GoldNotFound, latest_complete_run, read_gold

NA = "_Not available in this run._"
POS_ORDER = {"GKP": 0, "DEF": 1, "MID": 2, "FWD": 3}
STATUS_WORDS = {
    "a": "Available",
    "d": "Doubtful",
    "i": "Injured",
    "s": "Suspended",
    "u": "Unavailable",
    "n": "Not available",
}
CHIP_LABELS = {
    "freehit": "Free Hit",
    "wildcard": "Wildcard",
    "bboost": "Bench Boost",
    "3xc": "Triple Captain",
}
ADR_0001 = "docs/decisions/0001-phase2-gate-attack-rate-misses.md"


@dataclass
class ReportInputs:
    """Frames the report reads. `None` (or an empty frame) means the table is missing."""

    runs: pl.DataFrame | None = None  # gold.runs rows: the decision run and its projection run
    decision_run_id: str | None = None
    team_id: int | None = None
    risk_appetite: str = "balanced"
    entry_state: pl.DataFrame | None = None
    plans: pl.DataFrame | None = None
    plan_moves: pl.DataFrame | None = None
    lineup: pl.DataFrame | None = None
    captain: pl.DataFrame | None = None
    sim_squad: pl.DataFrame | None = None
    chip_values: pl.DataFrame | None = None
    template: pl.DataFrame | None = None
    card_risk: pl.DataFrame | None = None
    price_watch: pl.DataFrame | None = None
    sim_player: pl.DataFrame | None = None
    players: pl.DataFrame | None = None  # silver
    teams: pl.DataFrame | None = None  # silver
    fixtures: pl.DataFrame | None = None  # silver (kept for fixture look-ups)
    gameweeks: pl.DataFrame | None = None  # silver
    entry_squad: pl.DataFrame | None = None  # silver, the squad behind entry_state.picks_gw


# --- formatting ----------------------------------------------------------------------------
def fmt_pts(x: float | None) -> str:
    return "-" if x is None else f"{x:.2f}"


def fmt_signed(x: float | None) -> str:
    return "-" if x is None else f"{x:+.2f}"


def fmt_pct(p: float | None) -> str:
    return "-" if p is None else f"{p * 100:.1f}%"


def fmt_money(tenths: int | None) -> str:
    """Tenths of GBP m to `£x.xm` (`£5.0m`, `-£0.1m`)."""
    if tenths is None:
        return "-"
    sign = "-" if tenths < 0 else ""
    whole, frac = divmod(abs(int(tenths)), 10)
    return f"{sign}£{whole}.{frac}m"


def fmt_money_signed(tenths: int | None) -> str:
    if tenths is None:
        return "-"
    return ("+" if tenths > 0 else "") + fmt_money(tenths)


def _cell(text: object) -> str:
    return str(text).replace("|", "\\|").replace("\n", " ")


def _table(headers: list[str], rows: list[list[str]]) -> list[str]:
    out = ["| " + " | ".join(headers) + " |", "|" + "|".join("---" for _ in headers) + "|"]
    out += ["| " + " | ".join(_cell(c) for c in r) + " |" for r in rows]
    return out


def _has(df: pl.DataFrame | None) -> bool:
    return df is not None and df.height > 0


# --- lookups -------------------------------------------------------------------------------
class _Names:
    def __init__(self, inp: ReportInputs) -> None:
        self.player: dict[int, dict] = {}
        if _has(inp.players):
            self.player = {r["player_id"]: r for r in inp.players.iter_rows(named=True)}
        self.club: dict[int, str] = {}
        if _has(inp.teams):
            self.club = dict(zip(inp.teams["team_id"], inp.teams["short_name"], strict=True))

    def name(self, pid: int) -> str:
        p = self.player.get(pid)
        return p["web_name"] if p else f"#{pid}"

    def pos(self, pid: int) -> str:
        p = self.player.get(pid)
        return p["position"] if p else "?"

    def club_of(self, pid: int) -> str:
        p = self.player.get(pid)
        return self.club.get(p["team_id"], "?") if p else "?"

    def sort_key(self, pid: int) -> tuple:
        return (POS_ORDER.get(self.pos(pid), 9), pid)


def _run_row(inp: ReportInputs, kind: str) -> dict | None:
    if not _has(inp.runs):
        return None
    rows = inp.runs.filter(pl.col("run_kind") == kind)
    if kind == "decision" and inp.decision_run_id is not None:
        rows = rows.filter(pl.col("run_id") == inp.decision_run_id)
    return rows.row(0, named=True) if rows.height else None


def _plan_order(plans: pl.DataFrame) -> list[str]:
    ranks = plans.group_by("plan_id").agg(pl.col("plan_rank").min()).sort("plan_rank", "plan_id")
    return ranks["plan_id"].to_list()


# --- sections ------------------------------------------------------------------------------
def _header(inp: ReportInputs, dec: dict | None, proj: dict | None, names: _Names) -> list[str]:
    team = inp.team_id if inp.team_id is not None else (dec or {}).get("team_id")
    gw = (dec or {}).get("target_gw")
    out = [f"# FPL weekly recommendation: team {team}, GW{gw if gw is not None else '?'}", ""]
    out.append(
        "_This report is a recommendation. The platform never makes transfers or changes "
        "anything on your FPL account; you decide and make any change yourself._"
    )
    out.append("")
    if dec is None:
        return [*out, "Run details: " + NA, ""]
    deadline = "-"
    if _has(inp.gameweeks):
        g = inp.gameweeks.filter(pl.col("gw") == gw)
        if g.height and g["deadline_time"][0] is not None:
            deadline = g["deadline_time"][0].strftime("%Y-%m-%d %H:%M UTC")
    versions = json.loads(dec["model_versions"]) if dec.get("model_versions") else {}
    if proj is not None and proj.get("model_versions"):
        versions = {**json.loads(proj["model_versions"]), **versions}
    ver = ", ".join(f"{k} {v}" for k, v in sorted(versions.items())) or "-"
    avail = "-"
    if dec.get("availability_snapshot") is not None:
        avail = str(dec["availability_snapshot"])
        if dec.get("availability_note"):
            avail += f" ({dec['availability_note'].replace('_', ' ')})"
    horizon = f"GW{dec['gw_from']} to GW{dec['gw_to']}"
    rows = [
        ["Team", str(team)],
        ["Target gameweek", f"GW{gw}"],
        ["Deadline", deadline],
        ["Horizon", horizon],
        ["Decision run_id", f"`{dec['run_id']}`"],
        ["Projection run_id", f"`{dec['projection_run_id']}`" if dec["projection_run_id"] else "-"],
        ["Model versions", ver],
        ["params_version", str(dec["params_version"])],
        ["Season rules", str(dec["rules_season"])],
        ["Availability snapshot", avail],
        ["Simulations", f"{dec['n_sims']} (seed {dec['seed']})"],
    ]
    return [*out, *_table(["Item", "Value"], rows), ""]


def _availability_text(p: dict | None) -> str:
    if p is None:
        return "-"
    status = p.get("status")
    chance = p.get("chance_of_playing_next_round")
    news = p.get("news") or ""
    if status in (None, "a") and (chance is None or chance >= 100) and not news:
        return "Available"
    text = STATUS_WORDS.get(status, str(status))
    if chance is not None:
        text += f" ({chance}%)"
    return f"{text}: {news}" if news else text


def _squad_section(inp: ReportInputs, names: _Names) -> list[str]:
    out = ["## Squad status and flags", ""]
    es = inp.entry_state.row(0, named=True) if _has(inp.entry_state) else None
    if es:
        out.append(
            f"Bank {fmt_money(es['bank'])} · squad sell value {fmt_money(es['squad_sell_value'])} "
            f"· free transfers {es['free_transfers']} ({es['ft_source']}) "
            f"· picks from GW{es['picks_gw']}"
        )
        out.append("")
    if not _has(inp.entry_squad):
        return [*out, NA, ""]
    cards = (
        {r["player_id"]: r for r in inp.card_risk.iter_rows(named=True)}
        if _has(inp.card_risk)
        else {}
    )
    prices = (
        {r["player_id"]: r for r in inp.price_watch.iter_rows(named=True)}
        if _has(inp.price_watch)
        else {}
    )
    squad = sorted(
        inp.entry_squad.iter_rows(named=True), key=lambda r: names.sort_key(r["player_id"])
    )
    rows = []
    for r in squad:
        pid = r["player_id"]
        c = cards.get(pid)
        if not _has(inp.card_risk):
            card = "n/a"
        elif c is None:
            card = "-"
        elif c["banned_next_gw"]:
            card = f"BANNED next GW ({c['yellow_cards_season']} yellows)"
        else:
            card = (
                f"{c['yellow_cards_season']} yellows, {c['yellows_to_ban']} to ban, "
                f"P(ban) {fmt_pct(c['p_ban_next_gw'])}"
            )
        w = prices.get(pid)
        if not _has(inp.price_watch):
            price = "n/a"
        elif w is None:
            price = "-"
        else:
            price = (
                f"{fmt_money(w['now_cost'])} ({fmt_money_signed(w['cost_change_event'])} this GW), "
                f"net transfers {w['net_transfers_event']:+d}, "
                f"rise rank {w['rank_rise']}, fall rank {w['rank_fall']}"
            )
        rows.append(
            [
                names.pos(pid),
                names.name(pid),
                names.club_of(pid),
                fmt_money(r.get("sell_price")),
                _availability_text(names.player.get(pid)),
                card,
                price,
            ]
        )
    out += _table(
        ["Pos", "Player", "Club", "Sell", "Availability", "Card risk", "Price watch"], rows
    )
    notes = []
    if not _has(inp.card_risk):
        notes.append("Card risk: " + NA)
    if not _has(inp.price_watch):
        notes.append("Price watch: " + NA)
    notes.append("Price watch is information only: no rise or fall call is made.")
    return [*out, "", *[f"- {n}" for n in notes], ""]


def _plan_totals(plans: pl.DataFrame, plan_id: str) -> dict:
    """Sum of the plan's per-GW rows. Contract gap: `plans` has no horizon-total columns."""
    p = plans.filter(pl.col("plan_id") == plan_id)
    return {
        "n_transfers": int(p["n_transfers"].sum()),
        "paid": int(p["paid_transfers"].sum()),
        "hit": int(p["hit_cost"].sum()),
        "net": float(p["net_xpts"].sum()),
        "status": p["solver_status"][0],
        "gap": p["solver_gap"][0],
        "rank": int(p["plan_rank"][0]),
    }


def _moves_text(inp: ReportInputs, names: _Names, plan_id: str) -> str:
    if plan_id == "hold":
        return "No transfers"
    if not _has(inp.plan_moves):
        return "n/a"
    m = inp.plan_moves.filter(pl.col("plan_id") == plan_id)
    if m.height == 0:
        return "No moves: roll the transfer"
    parts = []
    for gw in sorted(m["gw"].unique().to_list()):
        g = m.filter(pl.col("gw") == gw)

        def side(direction: str, g: pl.DataFrame = g) -> str:
            rows = sorted(
                g.filter(pl.col("direction") == direction).iter_rows(named=True),
                key=lambda r: names.sort_key(r["player_id"]),
            )
            return ", ".join(
                f"{names.name(r['player_id'])} ({fmt_money(r['price'])})" for r in rows
            )

        parts.append(f"GW{gw}: out {side('out')}; in {side('in')}")
    return "<br>".join(parts)


def _sim_row(inp: ReportInputs, plan_id: str) -> dict | None:
    if not _has(inp.sim_squad):
        return None
    s = inp.sim_squad.filter(pl.col("plan_id") == plan_id)
    if s.height == 0:
        return None
    s = s.with_columns((pl.col("gw_to") - pl.col("gw_from")).alias("_w")).sort(
        "_w", descending=True
    )
    return s.row(0, named=True)


def _paths_section(inp: ReportInputs, names: _Names) -> list[str]:
    out = ["## Transfer paths", ""]
    if not _has(inp.plans):
        return [*out, NA, ""]
    rows = []
    for pid in _plan_order(inp.plans):
        t = _plan_totals(inp.plans, pid)
        sim = _sim_row(inp, pid)
        hits = f"-{t['hit']} ({t['paid']} paid)" if t["paid"] else "none"
        rows.append(
            [
                pid,
                _moves_text(inp, names, pid),
                hits,
                fmt_pts(t["net"]),
                fmt_pts(sim["xi_mean"]) if sim else "-",
                fmt_pts(sim["net_after_hits_mean"]) if sim else "-",
                fmt_pts(sim["xi_p10"]) if sim else "-",
                fmt_pts(sim["xi_p90"]) if sim else "-",
                fmt_pct(sim["beats_hold_pct"]) if sim else "-",
            ]
        )
    out += _table(
        ["Plan", "Moves", "Hits", "Net xPts", "Sim mean", "Sim net", "P10", "P90", "Beats hold"],
        rows,
    )
    out += [
        "",
        "Net xPts is the plan's expected points over the horizon after hits. Sim mean, P10 and "
        "P90 are the simulated horizon XI total (captain doubled) before hits; Sim net is the "
        "mean after hits.",
        "",
    ]
    flags = []
    for pid in _plan_order(inp.plans):
        t = _plan_totals(inp.plans, pid)
        if t["status"] == "time_limit":
            gap = "" if t["gap"] is None else f", gap {fmt_pct(t['gap'])}"
            flags.append(f"- {pid}: solver hit its time limit (feasible, not proven optimal{gap}).")
    if not _has(inp.sim_squad):
        flags.append("- Simulation columns: " + NA)
    if "p1" in set(inp.plans["plan_id"].to_list()):
        p1 = inp.plans.filter(pl.col("plan_id") == "p1")
        moved = _has(inp.plan_moves) and inp.plan_moves.filter(pl.col("plan_id") == "p1").height
        if p1["n_transfers"].sum() == 0 and not moved:
            flags.append("- p1 makes no transfers: roll the transfer.")
    return [*out, *flags, ""] if flags else out


def _captain_section(inp: ReportInputs, names: _Names) -> list[str]:
    out = ["## Captain", ""]
    if not _has(inp.captain):
        return [*out, NA, ""]
    plan_ids = set(inp.captain["plan_id"].to_list())
    plan = "p1" if "p1" in plan_ids else sorted(plan_ids)[0]
    cap = inp.captain.filter(pl.col("plan_id") == plan).sort("rank")
    appetite = inp.risk_appetite
    pick_col = {"safe": "pick_safe", "balanced": "pick_balanced", "bold": "pick_bold"}.get(appetite)
    rows = []
    for r in cap.iter_rows(named=True):
        marks = [
            label
            for label, col in (
                ("safe", "pick_safe"),
                ("balanced", "pick_balanced"),
                ("bold", "pick_bold"),
            )
            if r[col]
        ]
        name = names.name(r["player_id"])
        chosen = pick_col is not None and r[pick_col]
        rows.append(
            [
                str(r["rank"]),
                f"**{name}**" if chosen else name,
                names.club_of(r["player_id"]),
                fmt_pts(r["mean"]),
                fmt_pct(r["haul_pct"]),
                fmt_pct(r["blank_pct"]),
                f"{fmt_pts(r['p10'])} / {fmt_pts(r['p90'])}",
                ", ".join(marks) or "-",
            ]
        )
    out.append(
        f"Candidates from plan {plan}, target gameweek. Your risk appetite is **{appetite}**: "
        "that pick is in bold."
    )
    out.append("")
    return [
        *out,
        *_table(["#", "Player", "Club", "Mean", "Haul %", "Blank %", "P10 / P90", "Pick"], rows),
        "",
    ]


def _lineup_block(inp: ReportInputs, names: _Names, plan_id: str, gw: int) -> list[str]:
    lu = inp.lineup.filter((pl.col("plan_id") == plan_id) & (pl.col("gw") == gw))
    if lu.height == 0:
        return [f"### {plan_id}", "", NA, ""]
    sims = {}
    if _has(inp.sim_player):
        s = inp.sim_player.filter((pl.col("gw_from") == gw) & (pl.col("gw_to") == gw))
        sims = {r["player_id"]: r for r in s.iter_rows(named=True)}
    formation = lu["formation"][0]

    def row(r: dict) -> list[str]:
        pid = r["player_id"]
        tag = " (C)" if r["is_captain"] else " (V)" if r["is_vice"] else ""
        s = sims.get(pid)
        rng = f"{fmt_pts(s['p10'])} / {fmt_pts(s['p90'])}" if s else "-"
        return [names.pos(pid), names.name(pid) + tag, names.club_of(pid), fmt_pts(r["xpts"]), rng]

    xi = sorted(
        lu.filter(pl.col("role") == "xi").iter_rows(named=True),
        key=lambda r: names.sort_key(r["player_id"]),
    )
    bench = sorted(
        lu.filter(pl.col("role") == "bench").iter_rows(named=True), key=lambda r: r["bench_order"]
    )
    out = [f"### {plan_id} (formation {formation})", ""]
    out += _table(["Pos", "XI", "Club", "xPts", "P10 / P90"], [row(r) for r in xi])
    out += ["", "Bench order:", ""]
    out += _table(
        ["Order", "Player", "Pos", "Club", "xPts"],
        [
            [
                str(r["bench_order"]),
                names.name(r["player_id"]),
                names.pos(r["player_id"]),
                names.club_of(r["player_id"]),
                fmt_pts(r["xpts"]),
            ]
            for r in bench
        ],
    )
    return [*out, ""]


def _lineup_section(inp: ReportInputs, names: _Names, gw: int | None) -> list[str]:
    out = ["## XI and bench", ""]
    if not _has(inp.lineup) or gw is None:
        return [*out, NA, ""]
    present = set(inp.lineup["plan_id"].to_list())
    for plan in ("p1", "hold"):
        if plan in present:
            out += _lineup_block(inp, names, plan, gw)
    return out


def _chip_section(inp: ReportInputs) -> list[str]:
    out = ["## Chip call", ""]
    if not _has(inp.chip_values):
        return [*out, NA, ""]
    cv = inp.chip_values
    gws = sorted(cv["gw"].unique().to_list())
    used: dict[str, int | None] = {}
    if _has(inp.entry_state):
        chips = json.loads(inp.entry_state["chips_json"][0])
        used = {k: v.get("used_gw") for k, v in chips.items()}
    rows, warnings = [], []
    for chip in ("freehit", "wildcard", "bboost", "3xc"):
        c = cv.filter(pl.col("chip") == chip)
        if c.height == 0:
            continue
        by_gw = {r["gw"]: r for r in c.iter_rows(named=True)}
        cells = []
        for gw in gws:
            r = by_gw.get(gw)
            if r is None or not r["available"]:
                cells.append("-")
            else:
                text = fmt_signed(r["gain_xpts"])
                cells.append(f"**{text}**" if r["recommend"] == "play" else text)
        any_row = c.row(0, named=True)
        play = c.filter(pl.col("recommend") == "play").sort("gw")
        if not any_row["available"]:
            when = f" (used GW{used[chip]})" if used.get(chip) else ""
            call = f"Unavailable{when}"
        elif play.height:
            call = "Play in GW" + ", GW".join(str(g) for g in play["gw"].to_list())
        else:
            call = "Hold"
        expiry = any_row["expires_after_gw"]
        if any_row["available"] and expiry is not None and expiry <= max(gws) and not play.height:
            warnings.append(
                f"- **{CHIP_LABELS[chip]}: use or lose by GW{expiry}.** "
                "No horizon GW is recommended yet; decide before the first chip set expires."
            )
        elif any_row["available"] and expiry is not None and play.height:
            call += f" (use or lose by GW{expiry})"
        rows.append([CHIP_LABELS[chip], call, *cells])
    out += _table(["Chip", "Call", *[f"GW{g}" for g in gws]], rows)
    out += [
        "",
        "Cells are expected-points gain versus the best plan with no chip. "
        "Free Hit gain by GW is the first row. A chip is only ever a suggestion.",
        "",
    ]
    return [*out, *warnings, ""] if warnings else out


def _eo_section(inp: ReportInputs, names: _Names) -> list[str]:
    out = ["## Top-100 ownership", ""]
    if not _has(inp.template):
        return [*out, NA, ""]
    tpl = {r["player_id"]: r for r in inp.template.iter_rows(named=True)}
    owned = (
        [r["player_id"] for r in inp.entry_squad.iter_rows(named=True)]
        if _has(inp.entry_squad)
        else []
    )
    cands = inp.captain["player_id"].unique().to_list() if _has(inp.captain) else []

    def rows_for(ids: list[int]) -> list[list[str]]:
        rows = []
        for pid in sorted(set(ids), key=names.sort_key):
            t = tpl.get(pid)
            rows.append(
                [
                    names.name(pid),
                    names.pos(pid),
                    fmt_pct(t["owned_pct"]) if t else "-",
                    fmt_pct(t["captain_pct"]) if t else "-",
                    fmt_pct(t["eo"]) if t else "-",
                    f"{t['moves_in_3gw']:+d} / -{t['moves_out_3gw']}" if t else "-",
                ]
            )
        return rows

    head = ["Player", "Pos", "Owned", "Captain", "EO", "Moves in / out (3 GW)"]
    n = inp.template["n_entries"][0]
    out += [f"Top {n} managers' picks. EO counts captain as double.", ""]
    out += ["### Owned players", ""]
    out += _table(head, rows_for(owned)) if owned else [NA]
    out += ["", "### Captain candidates", ""]
    out += _table(head, rows_for(cands)) if cands else [NA]
    return [*out, ""]


def _limitations() -> list[str]:
    return [
        "## Known limitations",
        "",
        "- Players who consistently beat their xG may be under-projected (Barnes and Rogers on "
        f"GW13 are the documented cases); see `{ADR_0001}` (ADR 0001). The attack rate is being "
        "tested as a challenger against actual points.",
        "- No price rise or fall call is made: the data is too short to validate one.",
        "- Chips are valued one at a time; the plans never stack a chip.",
        "- Probabilities and ranges come from a simulation, not a guarantee.",
        "",
    ]


# --- public API ----------------------------------------------------------------------------
def render_report(inputs: ReportInputs) -> str:
    """Render the weekly report. Deterministic: the same inputs give the same text."""
    names = _Names(inputs)
    dec = _run_row(inputs, "decision")
    proj = _run_row(inputs, "projection")
    gw = dec["target_gw"] if dec else None
    lines = [
        *_header(inputs, dec, proj, names),
        *_squad_section(inputs, names),
        *_paths_section(inputs, names),
        *_captain_section(inputs, names),
        *_lineup_section(inputs, names, gw),
        *_chip_section(inputs),
        *_eo_section(inputs, names),
        *_limitations(),
    ]
    return "\n".join(lines).rstrip("\n") + "\n"


def _try(table: str, **kw) -> pl.DataFrame | None:
    try:
        return read_gold(table, **kw)
    except GoldNotFound:
        return None


def load_report_inputs(team_id: int, decision_run_id: str | None = None) -> ReportInputs:
    """Read the frames for one team's decision run (default: its latest complete run with plans)."""
    from fpl_intel.report import data_access as da

    run_id = decision_run_id
    if run_id is None:
        run_id = latest_complete_run("plans", kind="decision", team_id=team_id)
    if run_id is None:
        run_id = latest_complete_run(kind="decision", team_id=team_id)
    if run_id is None:
        raise GoldNotFound(f"no complete decision run for team {team_id}: run `make report` first")
    dec = read_gold("runs", run_id=run_id)
    proj_id = dec["projection_run_id"][0]
    runs = dec
    if proj_id:
        runs = pl.concat([dec, read_gold("runs", run_id=proj_id)])
    team_kw = {"run_id": run_id, "team_id": team_id}
    proj_kw = {"run_id": proj_id} if proj_id else None

    def silver(fn, *args):
        try:
            return fn(*args)
        except (FileNotFoundError, LookupError):
            return None

    return ReportInputs(
        runs=runs,
        decision_run_id=run_id,
        team_id=team_id,
        risk_appetite=str(load_team_config().get("risk_appetite", "balanced")),
        entry_state=_try("entry_state", **team_kw),
        plans=_try("plans", **team_kw),
        plan_moves=_try("plan_moves", **team_kw),
        lineup=_try("lineup", **team_kw),
        captain=_try("captain", **team_kw),
        sim_squad=_try("sim_squad", **team_kw),
        chip_values=_try("chip_values", **team_kw),
        template=_try("template", **proj_kw) if proj_kw else None,
        card_risk=_try("card_risk", **proj_kw) if proj_kw else None,
        price_watch=_try("price_watch", **proj_kw) if proj_kw else None,
        sim_player=_try("sim_player", **proj_kw) if proj_kw else None,
        players=silver(da.players),
        teams=silver(da.teams),
        fixtures=silver(da.fixtures),
        gameweeks=silver(da.gameweeks),
        entry_squad=silver(da.entry_squad, team_id),
    )


def _atomic_write(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + ".tmp")
    tmp.write_text(text, encoding="utf-8", newline="\n")
    os.replace(tmp, path)


def write_report(md: str, season: str, target_gw: int, team_id: int, run_id: str) -> Path:
    """Write `reports/{season}/gw{NN}/t{team_id}/{run_id}.md` and `latest.md`; return the first."""
    folder = data_dir() / "reports" / season / f"gw{target_gw:02d}" / f"t{team_id}"
    path = folder / f"{run_id}.md"
    _atomic_write(path, md)
    _atomic_write(folder / "latest.md", md)
    return path


__all__ = ["ReportInputs", "load_report_inputs", "render_report", "write_report"]
