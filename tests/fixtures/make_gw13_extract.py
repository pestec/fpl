"""Write the GW13 reproduction extract (manual; NOT run by pytest).

    uv run python tests/fixtures/make_gw13_extract.py [--silver PATH] [--bronze PATH] [--out PATH]

Reads live silver (default `<repo>/data/silver`) **read-only** and writes a
minimal silver extract as of GW12 to `tests/fixtures/gw13/` for `fpl_intel.models.reference_check`
(T5, docs/tasks/phase-2.md; extract scope approved by the owner 2026-12-03). Nothing is written
under the live data directory.

What is kept, and why (only the columns the model and the scoring check read):

- `teams`: all 20 clubs (team strength is relative to the league mean).
- `team_gw`: every club-match with `gw <= AS_OF_GW` (team strength, club xG/xA per match for the
  shares, league goals for the assist rate).
- `fixtures`: the target GW's fixtures only (fixture rates for GW13).
- `gameweeks`: the target GW (deadline for the as-of availability snapshot).
- `players`: the kept players (below) plus every player in the assist rows (positions for the
  scoring check).
- `player_gw` (`gw <= AS_OF_GW`): every row of the kept players, plus every **other** player's
  finished match with an assist. The assist rate is league assists / league goals; the other
  players' rows without an assist add nothing to it and nothing else in the model reads them
  (all other player rates are per player).
- `prices_daily`: only the snapshot the model picks for the target GW
  (`availability.availability_snapshot`), kept players only.
- `entry_squad`: the team's squad (the XI reference).
- `game_config.json`: `game_config.scoring` of the bronze bootstrap silver was built from
  (`teams.bronze_run_ts`), for `scoring.check_game_config`; the points themselves still come from
  `config/rules.yaml`.
- `_extract.json`: provenance (source silver manifest hashes, row counts, file sizes).

Kept players = the reference players (`tests/fixtures/reference/gw13.yaml`) + the team's squad.
Deterministic: the same live silver gives byte-identical files.
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

import polars as pl
import yaml

from fpl_intel.models.player_points.availability import availability_snapshot
from fpl_intel.paths import REPO_ROOT

HERE = Path(__file__).resolve().parent
DEFAULT_SILVER = REPO_ROOT / "data" / "silver"
DEFAULT_OUT = HERE / "gw13"
REFERENCE = HERE / "reference" / "gw13.yaml"
BOOTSTRAP_FILE = "bootstrap-static.json"

COLUMNS: dict[str, list[str]] = {
    "teams": ["team_id", "short_name", "bronze_run_ts"],
    "team_gw": ["team_id", "fixture_id", "gw", "goals_for", "xg", "xgc", "xa"],
    "fixtures": ["fixture_id", "gw", "team_h", "team_a"],
    "gameweeks": ["gw", "deadline_time"],
    "players": ["player_id", "web_name", "team_id", "position"],
    "player_gw": [
        "player_id",
        "fixture_id",
        "gw",
        "team_id",
        "fixture_finished",
        "minutes",
        "total_points",
        "goals_scored",
        "assists",
        "clean_sheets",
        "goals_conceded",
        "own_goals",
        "penalties_saved",
        "penalties_missed",
        "yellow_cards",
        "red_cards",
        "saves",
        "bonus",
        "defensive_contribution",
        "expected_goals",
        "expected_assists",
    ],
    "prices_daily": [
        "snapshot_date",
        "snapshot_ts",
        "player_id",
        "team_id",
        "now_cost",
        "status",
        "chance_of_playing_next_round",
    ],
    "entry_squad": ["team_id", "gw", "player_id", "position"],
}


def read(silver: Path, name: str) -> pl.DataFrame:
    path = silver / f"{name}.parquet"
    if not path.is_file():
        raise SystemExit(f"silver table not found: {path}")
    return pl.read_parquet(path)


def bootstrap_game_config(bronze: Path, run_ts: str) -> tuple[dict, str]:
    """`game_config.scoring` of the bronze bootstrap with this `run_ts` (+ its relative path)."""
    hits = sorted(bronze.glob(f"fpl/*/{run_ts}/{BOOTSTRAP_FILE}"))
    if not hits:
        raise SystemExit(f"no bronze {BOOTSTRAP_FILE} for run {run_ts} under {bronze}")
    data = json.loads(hits[0].read_text(encoding="utf-8"))
    return {"scoring": data["game_config"]["scoring"]}, hits[0].relative_to(bronze).as_posix()


def build_extract(silver: Path, reference: dict) -> dict[str, pl.DataFrame]:
    """The extract tables (in memory) from live silver."""
    as_of, target, team = reference["as_of_gw"], reference["target_gw"], reference["team_id"]
    squad = read(silver, "entry_squad").filter(pl.col("team_id") == team)
    if squad.height == 0:
        raise SystemExit(f"silver entry_squad has no squad for team {team}")
    kept = sorted({p["player_id"] for p in reference["players"]} | set(squad["player_id"]))

    player_gw = read(silver, "player_gw").filter(
        pl.col("gw").is_not_null() & (pl.col("gw") <= as_of)
    )
    assist_rows = player_gw.filter(
        ~pl.col("player_id").is_in(kept) & pl.col("fixture_finished") & (pl.col("assists") > 0)
    )
    player_gw = pl.concat([player_gw.filter(pl.col("player_id").is_in(kept)), assist_rows])
    player_ids = sorted(set(player_gw["player_id"]) | set(kept))

    gameweeks = read(silver, "gameweeks").filter(pl.col("gw") == target)
    prices = read(silver, "prices_daily")
    snap = availability_snapshot(prices, gameweeks, target)
    prices = prices.filter(
        (pl.col("snapshot_date") == snap.snapshot_date) & pl.col("player_id").is_in(kept)
    )

    out = {
        "teams": read(silver, "teams"),
        "team_gw": read(silver, "team_gw").filter(
            pl.col("gw").is_not_null() & (pl.col("gw") <= as_of)
        ),
        "fixtures": read(silver, "fixtures").filter(pl.col("gw") == target),
        "gameweeks": gameweeks,
        "players": read(silver, "players").filter(pl.col("player_id").is_in(player_ids)),
        "player_gw": player_gw,
        "prices_daily": prices,
        "entry_squad": squad,
    }
    sort_keys = {
        "teams": ["team_id"],
        "team_gw": ["team_id", "fixture_id"],
        "fixtures": ["fixture_id"],
        "gameweeks": ["gw"],
        "players": ["player_id"],
        "player_gw": ["player_id", "fixture_id"],
        "prices_daily": ["snapshot_date", "player_id"],
        "entry_squad": ["team_id", "player_id"],
    }
    return {name: df.select(COLUMNS[name]).sort(sort_keys[name]) for name, df in out.items()}


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--silver", type=Path, default=DEFAULT_SILVER, help="live silver dir (read)")
    ap.add_argument("--bronze", type=Path, default=None, help="bronze dir (default: ../bronze)")
    ap.add_argument("--out", type=Path, default=DEFAULT_OUT, help="extract dir (written)")
    args = ap.parse_args(argv)
    silver = args.silver.resolve()
    bronze = (args.bronze or silver.parent / "bronze").resolve()
    out = args.out.resolve()
    if out == silver or silver in out.parents:
        raise SystemExit("refusing to write inside the live silver directory")

    reference = yaml.safe_load(REFERENCE.read_text(encoding="utf-8"))
    tables = build_extract(silver, reference)
    stamps = tables["teams"]["bronze_run_ts"].unique().to_list()
    if len(stamps) != 1:
        raise SystemExit(f"silver teams must name one bootstrap run, got {stamps}")
    game_config, bootstrap_rel = bootstrap_game_config(bronze, stamps[0])

    out.mkdir(parents=True, exist_ok=True)
    for stale in out.glob("*.parquet"):
        stale.unlink()
    sizes: dict[str, int] = {}
    for name, df in tables.items():
        path = out / f"{name}.parquet"
        df.write_parquet(path, compression="zstd", statistics=False)
        sizes[path.name] = path.stat().st_size
    gc_path = out / "game_config.json"
    gc_path.write_text(json.dumps(game_config, indent=1, sort_keys=True) + "\n", encoding="utf-8")
    sizes[gc_path.name] = gc_path.stat().st_size

    manifest_path = silver / "_manifest.json"
    source_manifest = (
        json.loads(manifest_path.read_text(encoding="utf-8")) if manifest_path.is_file() else {}
    )
    meta = {
        "generated_by": "tests/fixtures/make_gw13_extract.py",
        "reference": "tests/fixtures/reference/gw13.yaml",
        "as_of_gw": reference["as_of_gw"],
        "target_gw": reference["target_gw"],
        "team_id": reference["team_id"],
        "source_silver_built_at": source_manifest.get("built_at"),
        "source_silver_tables": {
            name: (source_manifest.get("tables", {}).get(name) or {}).get("sha256")
            for name in tables
        },
        "bootstrap": bootstrap_rel,
        "rows": {name: df.height for name, df in tables.items()},
        "bytes": sizes,
        "total_bytes": sum(sizes.values()),
    }
    (out / "_extract.json").write_text(
        json.dumps(meta, indent=1, sort_keys=True, default=str) + "\n", encoding="utf-8"
    )
    print(json.dumps({"rows": meta["rows"], "total_bytes": meta["total_bytes"]}, indent=1))
    return 0


if __name__ == "__main__":
    sys.exit(main())
