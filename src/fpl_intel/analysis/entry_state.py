"""Entry state for a decision run: bank, squad value, free transfers, chips (gold contract p3 s2).

Pure function of silver `entry_gw`, `entry_squad`, `entries` plus `rules.yaml` and `team.yaml`.
Frames are injectable for tests; by default they are read from the silver Parquet files.
No network, no writes.
"""

from __future__ import annotations

import json
import logging
from collections.abc import Mapping
from typing import Any

import polars as pl

from fpl_intel.models.config import load_rules
from fpl_intel.paths import load_team_config, silver_dir

log = logging.getLogger("fpl_intel.entry_state")

FT_SOURCES = ("derived", "override")
COLUMNS = (
    "team_id",
    "target_gw",
    "bank",
    "squad_sell_value",
    "free_transfers",
    "ft_source",
    "picks_gw",
    "chips_json",
)
LAST_GW = 38


class EntryStateError(ValueError):
    """The silver inputs cannot give a trustworthy entry state."""


def _read(table: str) -> pl.DataFrame:
    path = silver_dir() / f"{table}.parquet"
    if not path.is_file():
        raise EntryStateError(f"silver.{table} not found at {path}: run `make build`")
    return pl.read_parquet(path)


def ft_trace(
    history: pl.DataFrame, target_gw: int, first_gw: int, rules: Mapping[str, Any]
) -> list[dict[str, Any]]:
    """Per finished GW before `target_gw`: transfers, cost, chip and the FTs left for the next GW.

    `first_gw` is the entry's first gameweek: it has no FT count (unlimited changes), so counting
    starts after it with one FT. Rows: gw, event_transfers, cost, chip, ft_after.
    """
    tr = rules["transfers"]
    keep = set(tr.get("chips_keep_banked", []))
    cap, hit = int(tr["max_banked_free"]), int(tr["hit_cost"])
    ft = int(tr["free_per_gw"])
    rows = history.filter((pl.col("gw") > first_gw) & (pl.col("gw") < target_gw)).sort("gw")
    out = []
    for r in rows.iter_rows(named=True):
        chip = r["chip"]
        if chip not in keep:
            cost = int(r["event_transfers_cost"])
            if cost % hit:
                raise EntryStateError(
                    f"gw {r['gw']}: transfer cost {cost} is not a multiple of {hit}"
                )
            paid = cost // hit
            free_used = int(r["event_transfers"]) - paid
            ft = min(max(ft - free_used + 1, 1), cap)
        out.append(
            {
                "gw": int(r["gw"]),
                "event_transfers": int(r["event_transfers"]),
                "cost": int(r["event_transfers_cost"]),
                "chip": chip,
                "ft_after": ft,
            }
        )
    return out


def _override(team_cfg: Mapping[str, Any], team_id: int, target_gw: int, cap: int) -> int | None:
    table = team_cfg.get("free_transfers_override") or {}
    entry = next((v for k, v in table.items() if str(k) == str(team_id)), None)
    if not entry:
        return None
    gw, ft = int(entry["gw"]), int(entry["ft"])
    if gw != target_gw:
        log.warning(
            "free_transfers_override for team %s is for gw %s, target is gw %s: ignored (stale)",
            team_id,
            gw,
            target_gw,
        )
        return None
    if not 1 <= ft <= cap:
        raise EntryStateError(f"free_transfers_override ft={ft} must be in [1, {cap}]")
    return ft


def chips_state(history: pl.DataFrame, target_gw: int, rules: Mapping[str, Any]) -> dict:
    """Chips of the half containing `target_gw`: available / expires_after_gw / used_gw.

    First half is GW1..first_set_expires_after_gw (expiry = that GW), second half is the rest of
    the season (expiry null: it runs to the end of the season).
    """
    split = int(rules["chips"]["first_set_expires_after_gw"])
    first = target_gw <= split
    lo, hi = (1, split) if first else (split + 1, LAST_GW)
    used = {
        r["chip"]: int(r["gw"])
        for r in history.filter(
            pl.col("chip").is_not_null() & (pl.col("gw") >= lo) & (pl.col("gw") <= hi)
        )
        .sort("gw")
        .iter_rows(named=True)
        if r["gw"] < target_gw  # a chip played in the target GW itself is still a pending choice
    }
    return {
        name: {
            "available": name not in used,
            "expires_after_gw": split if first else None,
            "used_gw": used.get(name),
        }
        for name in rules["chips"]["names"]
    }


def entry_state(
    team_id: int,
    target_gw: int,
    *,
    entry_gw: pl.DataFrame | None = None,
    entry_squad: pl.DataFrame | None = None,
    entries: pl.DataFrame | None = None,
    rules: Mapping[str, Any] | None = None,
    team_cfg: Mapping[str, Any] | None = None,
) -> pl.DataFrame:
    """One-row `gold.entry_state` frame (no run_id/provenance columns) for a team and target GW."""
    rules = load_rules() if rules is None else rules
    team_cfg = load_team_config() if team_cfg is None else team_cfg
    hist = (entry_gw if entry_gw is not None else _read("entry_gw")).filter(
        pl.col("team_id") == team_id
    )
    squad = (entry_squad if entry_squad is not None else _read("entry_squad")).filter(
        pl.col("team_id") == team_id
    )
    ent = (entries if entries is not None else _read("entries")).filter(
        pl.col("team_id") == team_id
    )
    for name, df in (("entry_gw", hist), ("entry_squad", squad), ("entries", ent)):
        if df.height == 0:
            raise EntryStateError(f"silver.{name} has no rows for team {team_id}")
    if target_gw < 2:
        raise EntryStateError("target_gw 1 has no free-transfer count (pre-season changes)")
    past = hist.filter(pl.col("gw") < target_gw)
    if past.height == 0 or past["gw"].max() < target_gw - 1:
        have = hist["gw"].max()
        raise EntryStateError(
            f"team {team_id}: history reaches gw {have}, need gw {target_gw - 1}: "
            "run `make ingest && make build`"
        )
    first_gw = int(ent["started_event"][0])
    cap = int(rules["transfers"]["max_banked_free"])

    ft = _override(team_cfg, team_id, target_gw, cap)
    source = "override" if ft is not None else "derived"
    if ft is None:
        trace = ft_trace(hist, target_gw, first_gw, rules)
        ft = trace[-1]["ft_after"] if trace else int(rules["transfers"]["free_per_gw"])
    bank_row = past.sort("gw").tail(1)
    chips = chips_state(hist, target_gw, rules)
    return pl.DataFrame(
        {
            "team_id": [team_id],
            "target_gw": [target_gw],
            "bank": [int(bank_row["bank"][0])],
            "squad_sell_value": [int(squad["sell_price"].sum())],
            "free_transfers": [ft],
            "ft_source": [source],
            "picks_gw": [int(ent["last_picks_gw"][0])],
            "chips_json": [json.dumps(chips, sort_keys=True, separators=(",", ":"))],
        },
        schema={
            "team_id": pl.Int32,
            "target_gw": pl.Int32,
            "bank": pl.Int32,
            "squad_sell_value": pl.Int32,
            "free_transfers": pl.Int32,
            "ft_source": pl.Utf8,
            "picks_gw": pl.Int32,
            "chips_json": pl.Utf8,
        },
    )
