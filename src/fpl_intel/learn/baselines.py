"""Naive baselines and pick loaders for the launch scoreboard (RB-004, ADR 0005 parts 2-4).

Every baseline is computed as of GW k-1 from the **cut** silver (`learn/holdout.cut_silver`), so it
sees exactly what the champion sees. The look-back window is the ``n`` GWs before the target,
``max(1, k-n) .. k-1``; early in the season it is shorter, and the averages divide by the GWs the
window holds (5 for GW6 with ``n = 6``).

- **B1 form:** mean FPL points per GW over the window, zeros included (a GW with no finished
  match or no minutes counts 0; a double GW counts its sum).
- **B2 points per game x minutes:** season points per appearance (matches with minutes > 0, up
  to k-1) x the share of window GWs in which he played (minutes > 0).
- **B3 FPL `ep_next`:** from the latest stored `bootstrap-static` snapshot taken **before** the
  target deadline whose next event is the target GW; None when no such snapshot exists.
- **Rate baselines** (ADR 0005 part 3): P(60+) = share of window GWs with a 60+ minute match;
  clean sheet = the club's clean-sheet share over its finished window fixtures (a club with none
  gets the window's league share).

Picks for the captain metric: public teams from the silver table named by `PUBLIC_PICKS_TABLE`,
the own team from its bronze `entry/{id}/picks/{gw}.json` files (silver keeps only the latest GW
of the own squad). Both are read-only.
"""

from __future__ import annotations

import json
from collections.abc import Mapping, Sequence
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import polars as pl

# The one place the public picks table is named (a silver rename is a one-line change here).
PUBLIC_PICKS_TABLE = "top100_picks"
BRONZE_SOURCE = "fpl"  # data/bronze/{source}/{gw}/{timestamp}/...
SNAPSHOT_TS_FORMAT = "%Y%m%dT%H%M%SZ"
PICK_COLS = ("group", "entry_id", "gw", "slot", "player_id", "is_captain")


def window(gw: int, n: int) -> list[int]:
    """The look-back GWs for target `gw`: ``max(1, gw-n) .. gw-1``."""
    return list(range(max(1, gw - n), gw))


def _pid() -> pl.Expr:
    return pl.col("player_id").cast(pl.Int32)


def gw_totals(player_gw: pl.DataFrame, gws: Sequence[int]) -> pl.DataFrame:
    """`player_id, gw, points, minutes, max_minutes` per player per GW in `gws` (finished
    matches only, doubles summed; `max_minutes` is his longest single match)."""
    return (
        player_gw.filter(pl.col("gw").is_in(list(gws)) & pl.col("fixture_finished"))
        .group_by(_pid(), pl.col("gw").cast(pl.Int32))
        .agg(
            pl.col("total_points").sum().cast(pl.Float64).alias("points"),
            pl.col("minutes").sum().cast(pl.Int64).alias("minutes"),
            pl.col("minutes").max().cast(pl.Int64).alias("max_minutes"),
        )
        .sort("player_id", "gw")
    )


def b1_form(player_gw: pl.DataFrame, gw: int, n: int) -> pl.DataFrame:
    """`player_id, b1`: mean points per GW over the window (zeros included)."""
    w = window(gw, n)
    t = gw_totals(player_gw, w)
    return (
        t.group_by("player_id")
        .agg((pl.col("points").sum() / max(len(w), 1)).alias("b1"))
        .sort("player_id")
    )


def b2_ppg_minutes(player_gw: pl.DataFrame, gw: int, n: int) -> pl.DataFrame:
    """`player_id, b2`: season points per appearance x share of window GWs played."""
    w = window(gw, n)
    season = (
        player_gw.filter(pl.col("gw").is_not_null() & (pl.col("gw") < gw))
        .filter(pl.col("fixture_finished"))
        .group_by(_pid())
        .agg(
            pl.col("total_points").sum().cast(pl.Float64).alias("pts"),
            (pl.col("minutes") > 0).sum().cast(pl.Float64).alias("apps"),
        )
    )
    share = (
        gw_totals(player_gw, w)
        .group_by("player_id")
        .agg(((pl.col("minutes") > 0).sum() / max(len(w), 1)).alias("share"))
    )
    return (
        season.join(share, on="player_id", how="left")
        .select(
            "player_id",
            pl.when(pl.col("apps") > 0)
            .then(pl.col("pts") / pl.col("apps") * pl.col("share").fill_null(0.0))
            .otherwise(0.0)
            .alias("b2"),
        )
        .sort("player_id")
    )


def p60_rate(player_gw: pl.DataFrame, gw: int, n: int, long_play: int) -> pl.DataFrame:
    """`player_id, p60_rate`: share of window GWs with a match of `long_play`+ minutes."""
    w = window(gw, n)
    return (
        gw_totals(player_gw, w)
        .group_by("player_id")
        .agg(((pl.col("max_minutes") >= long_play).sum() / max(len(w), 1)).alias("p60_rate"))
        .sort("player_id")
    )


def with_goals_against(team_gw: pl.DataFrame) -> pl.DataFrame:
    """`team_gw` with ``goals_against``; when absent (older extracts) it is the other club's
    ``goals_for`` in the same fixture."""
    if "goals_against" in team_gw.columns:
        return team_gw
    opp = team_gw.select(
        "fixture_id",
        pl.col("team_id").alias("_opp"),
        pl.col("goals_for").alias("goals_against"),
    )
    return (
        team_gw.join(opp, on="fixture_id", how="left")
        .filter(pl.col("_opp") != pl.col("team_id"))
        .drop("_opp")
    )


def cs_rate(team_gw: pl.DataFrame, gw: int, n: int) -> pl.DataFrame:
    """`club_id, cs_rate`: the club's clean-sheet share over its finished window fixtures."""
    w = window(gw, n)
    team_gw = with_goals_against(team_gw)
    fin = team_gw.filter(pl.col("gw").is_in(w) & pl.col("goals_against").is_not_null())
    league = float((fin["goals_against"] == 0).mean()) if fin.height else 0.0
    clubs = team_gw.select(pl.col("team_id").cast(pl.Int32).alias("club_id")).unique()
    rate = fin.group_by(pl.col("team_id").cast(pl.Int32).alias("club_id")).agg(
        (pl.col("goals_against") == 0).mean().alias("cs_rate")
    )
    return (
        clubs.join(rate, on="club_id", how="left")
        .with_columns(pl.col("cs_rate").fill_null(league))
        .sort("club_id")
    )


# --- B3: FPL ep_next from stored bootstrap-static snapshots -----------------------------------


def snapshot_ts(path: Path) -> datetime:
    """The UTC timestamp of a bronze snapshot, from its directory name."""
    return datetime.strptime(Path(path).parent.name, SNAPSHOT_TS_FORMAT).replace(tzinfo=UTC)


def bootstrap_snapshots(bronze: Path | None) -> list[tuple[datetime, Path]]:
    """Every stored `bootstrap-static.json` under `bronze`, oldest first (empty if none)."""
    if bronze is None or not Path(bronze).exists():
        return []
    paths = Path(bronze).glob(f"{BRONZE_SOURCE}/*/*/bootstrap-static.json")
    return sorted((snapshot_ts(p), p) for p in paths)


def ep_next_frame(doc: Mapping[str, Any]) -> tuple[int | None, pl.DataFrame]:
    """`(next_gw, player_id/ep_next frame)` from one bootstrap-static document."""
    nxt = [e["id"] for e in doc.get("events", []) if e.get("is_next")]
    ids, eps = [], []
    for el in doc.get("elements", []):
        if el.get("ep_next") is not None:
            ids.append(int(el["id"]))
            eps.append(float(el["ep_next"]))
    frame = pl.DataFrame(
        {"player_id": ids, "b3": eps}, schema={"player_id": pl.Int32, "b3": pl.Float64}
    )
    return (int(nxt[0]) if nxt else None), frame


def b3_ep_next(
    snapshots: Sequence[tuple[datetime, Path | Mapping[str, Any]]], gw: int, deadline: datetime
) -> pl.DataFrame | None:
    """`player_id, b3` from the latest snapshot taken before `deadline` (a path or a parsed
    document); None if there is none or its next event is not `gw`."""
    before = [(ts, src) for ts, src in snapshots if ts < deadline]
    if not before:
        return None
    _, src = max(before, key=lambda s: s[0])
    doc = json.loads(Path(src).read_text(encoding="utf-8")) if isinstance(src, Path) else src
    nxt, frame = ep_next_frame(doc)
    return frame if nxt == gw else None


# --- picks for the captain metric ---------------------------------------------------------------


def _picks_frame(rows: list[dict[str, Any]]) -> pl.DataFrame:
    schema = {
        "group": pl.Utf8,
        "entry_id": pl.Int32,
        "gw": pl.Int32,
        "slot": pl.Int32,
        "player_id": pl.Int32,
        "is_captain": pl.Boolean,
    }
    return pl.DataFrame(rows, schema=schema, orient="row") if rows else pl.DataFrame(schema=schema)


def public_picks(silver: Mapping[str, pl.DataFrame]) -> pl.DataFrame:
    """`PICK_COLS` for the public teams in silver `PUBLIC_PICKS_TABLE` (group ``public``)."""
    if PUBLIC_PICKS_TABLE not in silver:
        return _picks_frame([])
    t = silver[PUBLIC_PICKS_TABLE]
    return t.select(
        pl.lit("public").alias("group"),
        pl.col("entry_id").cast(pl.Int32),
        pl.col("gw").cast(pl.Int32),
        pl.col("slot").cast(pl.Int32),
        pl.col("player_id").cast(pl.Int32),
        pl.col("is_captain").cast(pl.Boolean),
    )


def own_picks(bronze: Path | None, team_id: int) -> pl.DataFrame:
    """`PICK_COLS` for `team_id` from its bronze picks files (latest snapshot per GW)."""
    if bronze is None or not Path(bronze).exists():
        return _picks_frame([])
    latest: dict[int, tuple[str, Path]] = {}
    for p in Path(bronze).glob(f"{BRONZE_SOURCE}/*/*/entry/{team_id}/picks/*.json"):
        if not p.stem.isdigit():
            continue
        stamp = p.parents[3].name  # {timestamp}/entry/{id}/picks/{gw}.json
        gw = int(p.stem)
        if gw not in latest or stamp > latest[gw][0]:
            latest[gw] = (stamp, p)
    rows = []
    for gw in sorted(latest):
        doc = json.loads(latest[gw][1].read_text(encoding="utf-8"))
        for pick in doc.get("picks", []):
            rows.append(
                {
                    "group": str(team_id),
                    "entry_id": team_id,
                    "gw": gw,
                    "slot": int(pick["position"]),
                    "player_id": int(pick["element"]),
                    "is_captain": bool(pick.get("is_captain", False)),
                }
            )
    return _picks_frame(rows)


def team_picks(
    silver: Mapping[str, pl.DataFrame], bronze: Path | None, team_id: int
) -> pl.DataFrame:
    """Own-team picks (bronze) and public picks (silver), own team removed from the public set."""
    own = own_picks(bronze, team_id)
    pub = public_picks(silver).filter(pl.col("entry_id") != team_id)
    return pl.concat([own, pub]).select(PICK_COLS)
