"""Gold table specs (gold contracts phase 2 s2-8 and phase 3 s2-7) as data, plus the validator.

One place for columns, dtypes and keys. The validator fails loudly (`GoldValidationError`) on
missing/extra columns, wrong dtypes, nulls in non-nullable columns, duplicate keys and
probabilities outside [0, 1].
"""

from __future__ import annotations

from dataclasses import dataclass, field

import polars as pl

I32, I64, F64, UTF8, BOOL = pl.Int32, pl.Int64, pl.Float64, pl.Utf8, pl.Boolean
TS = pl.Datetime("us", "UTC")
POSITIONS = ("GKP", "DEF", "MID", "FWD")


class GoldValidationError(Exception):
    def __init__(self, table: str, message: str, detail: str = "") -> None:
        self.table = table
        self.message = message
        self.detail = detail
        text = f"gold.{table}: {message}"
        super().__init__(f"{text} ({detail})" if detail else text)


@dataclass(frozen=True)
class Col:
    name: str
    dtype: pl.DataType
    nullable: bool = False
    prob: bool = False  # Float64 in [0, 1]
    choices: tuple[str, ...] | None = None
    min_value: float | None = None  # inclusive lower bound (counts >= 0)


@dataclass(frozen=True)
class TableSpec:
    name: str
    cols: tuple[Col, ...]
    pk: tuple[str, ...]  # includes run_id (contract)
    # (label, expression true where the row is OK); a null result counts as OK
    checks: tuple[tuple[str, pl.Expr], ...] = field(default=(), compare=False)
    by_name: dict[str, Col] = field(init=False, compare=False, repr=False)

    def __post_init__(self) -> None:
        object.__setattr__(self, "by_name", {c.name: c for c in self.cols})
        names = [c.name for c in self.cols]
        if len(set(names)) != len(names):
            raise ValueError(f"spec {self.name}: duplicate column names")
        missing = [k for k in self.pk if k not in names]
        if missing:
            raise ValueError(f"spec {self.name}: pk columns not in spec: {missing}")

    @property
    def names(self) -> list[str]:
        return [c.name for c in self.cols]

    @property
    def schema(self) -> dict[str, pl.DataType]:
        return {c.name: c.dtype for c in self.cols}

    @property
    def sort_key(self) -> list[str]:
        return [k for k in self.pk if k != "run_id"]


def _c(name: str, dtype: pl.DataType, **kw) -> Col:
    return Col(name, dtype, **kw)


def _ids(*names: str) -> list[Col]:
    return [_c(n, I32) for n in names]


def _floats(*names: str) -> list[Col]:
    return [_c(n, F64) for n in names]


def _ordered(label: str, *names: str) -> tuple[str, pl.Expr]:
    """Row check `names[0] <= names[1] <= ...` (nulls pass)."""
    expr = pl.all_horizontal(
        *(pl.col(a) <= pl.col(b) for a, b in zip(names, names[1:], strict=False))
    )
    return label, expr


_PROV = [_c("model_version", UTF8), _c("inputs_hash", UTF8)]

RUNS = TableSpec(
    "runs",
    (
        _c("run_id", UTF8),
        _c("run_kind", UTF8, choices=("projection", "decision")),
        _c("team_id", I32, nullable=True),
        _c("projection_run_id", UTF8, nullable=True),
        *_ids("as_of_gw", "target_gw", "gw_from", "gw_to"),
        _c("status", UTF8, choices=("running", "complete", "failed")),
        _c("created_at", TS),
        _c("model_versions", UTF8),
        _c("model_role", UTF8, choices=("champion", "challenger")),
        _c("params_version", UTF8),
        _c("rules_season", UTF8),
        _c("inputs_hash", UTF8),
        _c("silver_built_at", TS),
        _c("silver_bootstrap_run_ts", UTF8),
        _c("availability_snapshot", pl.Date, nullable=True),
        _c("availability_note", UTF8, nullable=True, choices=("after_deadline",)),
        _c("n_sims", I32),
        _c("seed", I64),
        *_ids("haul_min_pts", "blank_max_pts"),
        _c("captain_threshold_basis", UTF8),
        _c("git_commit", UTF8, nullable=True),
        _c("logged_at", TS, nullable=True),
    ),
    ("run_id",),
    checks=(_ordered("gw_from <= gw_to", "gw_from", "gw_to"),),
)

TEAM_STRENGTH = TableSpec(
    "team_strength",
    (
        _c("run_id", UTF8),
        *_ids("club_id", "as_of_gw"),
        *_floats(
            "xg_for_season",
            "xg_against_season",
            "xg_for_recent",
            "xg_against_recent",
            "attack_index",
            "defence_index",
            "league_avg_goals",
        ),
        *_ids("matches_season", "matches_recent"),
        *_PROV,
    ),
    ("run_id", "club_id"),
)

FIXTURE_RATES = TableSpec(
    "fixture_rates",
    (
        _c("run_id", UTF8),
        *_ids("fixture_id", "gw", "club_id", "opponent_id"),
        _c("is_home", BOOL),
        _c("goals_for_rate", F64),
        _c("goals_against_rate", F64),
        _c("cs_prob", F64, prob=True),
        *_PROV,
    ),
    ("run_id", "fixture_id", "club_id"),
)

PROJECTIONS = TableSpec(
    "projections",
    (
        _c("run_id", UTF8),
        *_ids("player_id", "fixture_id", "gw", "club_id", "opponent_id"),
        _c("position", UTF8, choices=POSITIONS),
        _c("is_home", BOOL),
        _c("p_available", F64, prob=True),
        _c("p60", F64, prob=True),
        _c("p1_59", F64, prob=True),
        *_floats(
            "xmins",
            "xg_per90",
            "xa_per90",
            "xg_share",
            "xa_share",
            "exp_goals",
            "exp_assists",
            "saves_per90",
            "bonus_per90",
            "dc_prob",
            "yellow_prob",
            "red_prob",
            "pts_appearance",
            "pts_goals",
            "pts_assists",
            "pts_clean_sheet",
            "pts_goals_conceded",
            "pts_saves",
            "pts_dc",
            "pts_bonus",
            "pts_cards",
            "xpts",
            "set_piece_mult",
        ),
        _c("yellow_cards_season", I32),
        *_PROV,
    ),
    ("run_id", "player_id", "fixture_id"),
)

SIM_PLAYER = TableSpec(
    "sim_player",
    (
        _c("run_id", UTF8),
        *_ids("player_id", "gw_from", "gw_to"),
        *_floats("mean", "p10", "p50", "p90"),
        _c("haul_pct", F64, prob=True),
        _c("blank_pct", F64, prob=True),
        _c("p_appear", F64, prob=True),
        _c("n_sims", I32),
        *_PROV,
    ),
    ("run_id", "player_id", "gw_from", "gw_to"),
    checks=(_ordered("p10 <= p50 <= p90", "p10", "p50", "p90"),),
)

_HIST_GROUP = ("run_id", "subject_type", "subject_id", "basis", "gw_from", "gw_to")
_HIST_SUM = pl.col("count").sum().over(_HIST_GROUP)

SIM_HIST = TableSpec(
    "sim_hist",
    (
        _c("run_id", UTF8),
        _c("subject_type", UTF8, choices=("player", "squad")),
        _c("subject_id", UTF8),
        _c("basis", UTF8, choices=("player", "captain", "xi")),
        *_ids("gw_from", "gw_to", "bin"),
        *_floats("lo", "hi"),
        _c("count", I32, min_value=0),
        *_PROV,
    ),
    ("run_id", "subject_type", "subject_id", "basis", "gw_from", "gw_to", "bin"),
    checks=(
        ("hi > lo", pl.col("hi") > pl.col("lo")),
        # bins are half-open [bin, bin + 1) (contract section 7, checks added by T4)
        ("lo == bin", pl.col("lo") == pl.col("bin").cast(F64)),
        ("hi == bin + 1", pl.col("hi") == pl.col("bin").cast(F64) + 1.0),
        # every (subject, basis, window) histogram holds the same number of sims; the producer
        # checks that number against the run's n_sims (the validator does not know it)
        ("count sums equal per (subject, basis, gw_from, gw_to)", _HIST_SUM.max() == _HIST_SUM),
    ),
)

SIM_SQUAD = TableSpec(
    "sim_squad",
    (
        _c("run_id", UTF8),
        _c("team_id", I32),
        _c("horizon", I32, min_value=1),  # phase-3 v0.5: plans per horizon (T5)
        _c("plan_id", UTF8),
        *_ids("gw_from", "gw_to"),
        *_floats("xi_mean", "xi_p10", "xi_p50", "xi_p90"),
        _c("delta_vs_hold_mean", F64, nullable=True),
        _c("beats_hold_pct", F64, nullable=True, prob=True),
        _c("worse_than_hold_pct", F64, nullable=True, prob=True),
        _c("hit_cost", I32),
        _c("net_after_hits_mean", F64),
        *_PROV,
    ),
    ("run_id", "team_id", "horizon", "plan_id", "gw_from", "gw_to"),
    checks=(
        _ordered("xi_p10 <= xi_p50 <= xi_p90", "xi_p10", "xi_p50", "xi_p90"),
        ("window inside the horizon", pl.col("gw_to") - pl.col("gw_from") < pl.col("horizon")),
        (
            "delta_vs_hold_mean is null exactly for hold",
            (pl.col("plan_id") == "hold") == pl.col("delta_vs_hold_mean").is_null(),
        ),
    ),
)


# --- phase 3 (docs/contracts/gold-phase3.md): decision-run tables carry team_id ------------------

CHIPS = ("freehit", "wildcard", "bboost", "3xc")  # == rules.yaml chips.names (checked by a test)


def _count(name: str, **kw) -> Col:
    """Non-negative Int32."""
    return _c(name, I32, min_value=0, **kw)


ENTRY_STATE = TableSpec(
    "entry_state",
    (
        _c("run_id", UTF8),
        *_ids("team_id", "target_gw"),
        _c("bank", I32, min_value=0),
        _c("squad_sell_value", I32, min_value=0),
        _c("free_transfers", I32, min_value=1),
        _c("ft_source", UTF8, choices=("derived", "override")),
        *_ids("picks_gw"),
        _c("chips_json", UTF8),
        *_PROV,
    ),
    ("run_id", "team_id"),
)

PLANS = TableSpec(
    "plans",
    (
        _c("run_id", UTF8),
        *_ids("team_id", "gw"),
        _c("plan_id", UTF8),
        _count("plan_rank"),
        _count("n_transfers"),
        _count("free_used"),
        _count("paid_transfers"),
        _count("hit_cost"),
        _c("ft_before", I32, min_value=1),
        _c("ft_after", I32, min_value=1),
        _c("bank_after", I32, min_value=0),
        *_floats("xi_xpts", "net_xpts", "objective"),
        _c("solver_status", UTF8, choices=("optimal", "time_limit")),
        _c("solver_gap", F64, nullable=True, min_value=0.0),
        *_PROV,
    ),
    ("run_id", "team_id", "plan_id", "gw"),
    checks=(
        (
            "plan_rank == 0 exactly for hold",
            (pl.col("plan_rank") == 0) == (pl.col("plan_id") == "hold"),
        ),
        ("hold has no transfers", (pl.col("plan_id") != "hold") | (pl.col("n_transfers") == 0)),
    ),
)

PLAN_MOVES = TableSpec(
    "plan_moves",
    (
        _c("run_id", UTF8),
        *_ids("team_id", "gw"),
        _c("plan_id", UTF8),
        _c("direction", UTF8, choices=("in", "out")),
        _c("player_id", I32),
        _c("position", UTF8, choices=POSITIONS),
        _c("club_id", I32),
        _c("price", I32, min_value=0),
        *_PROV,
    ),
    ("run_id", "team_id", "plan_id", "gw", "direction", "player_id"),
    checks=(("hold has no moves", pl.col("plan_id") != "hold"),),
)

LINEUP = TableSpec(
    "lineup",
    (
        _c("run_id", UTF8),
        *_ids("team_id"),
        _c("plan_id", UTF8),
        _c("gw", I32),
        _c("player_id", I32),
        _c("role", UTF8, choices=("xi", "bench")),
        _c("bench_order", I32, nullable=True),
        _c("is_captain", BOOL),
        _c("is_vice", BOOL),
        _c("xpts", F64),
        _c("formation", UTF8),
        *_PROV,
    ),
    ("run_id", "team_id", "plan_id", "gw", "player_id"),
    checks=(
        ("bench_order in 1..4 or null", pl.col("bench_order").is_between(1, 4)),
        (
            "bench_order set exactly for the bench",
            (pl.col("role") == "bench") == pl.col("bench_order").is_not_null(),
        ),
        ("captain and vice are different players", ~(pl.col("is_captain") & pl.col("is_vice"))),
        (
            "captain and vice play in the XI",
            (pl.col("role") == "xi") | ~(pl.col("is_captain") | pl.col("is_vice")),
        ),
    ),
)

CAPTAIN = TableSpec(
    "captain",
    (
        _c("run_id", UTF8),
        *_ids("team_id"),
        _c("plan_id", UTF8),
        _c("player_id", I32),
        _c("rank", I32, min_value=1),
        _c("mean", F64),
        _c("haul_pct", F64, prob=True),
        _c("blank_pct", F64, prob=True),
        _c("p10", F64),
        _c("p90", F64),
        _c("pick_safe", BOOL),
        _c("pick_balanced", BOOL),
        _c("pick_bold", BOOL),
        *_PROV,
    ),
    ("run_id", "team_id", "plan_id", "player_id"),
    checks=(_ordered("p10 <= p90", "p10", "p90"),),
)

CHIP_VALUES = TableSpec(
    "chip_values",
    (
        _c("run_id", UTF8),
        _c("team_id", I32),
        _c("chip", UTF8, choices=CHIPS),
        _c("gw", I32),
        _c("available", BOOL),
        _c("expires_after_gw", I32, nullable=True),
        *_floats("baseline_xpts", "chip_xpts", "gain_xpts"),
        _c("recommend", UTF8, choices=("play", "hold", "unavailable")),
        *_PROV,
    ),
    ("run_id", "team_id", "chip", "gw"),
    checks=(
        (
            "gain_xpts == chip_xpts - baseline_xpts",
            (pl.col("gain_xpts") - (pl.col("chip_xpts") - pl.col("baseline_xpts"))).abs() < 1e-6,
        ),
        (
            "unavailable exactly when not available",
            pl.col("available") == (pl.col("recommend") != "unavailable"),
        ),
        (
            "play only with a positive gain",
            (pl.col("recommend") != "play") | (pl.col("gain_xpts") > 0),
        ),
    ),
)

# projection-run tables (team-agnostic): contract s7
TEMPLATE = TableSpec(
    "template",
    (
        _c("run_id", UTF8),
        _c("player_id", I32),
        _count("n_entries"),
        _c("owned_pct", F64, prob=True),
        _c("captain_pct", F64, prob=True),
        _c("eo", F64, min_value=0.0),  # sum(multiplier) / n_entries: can exceed 1
        _c("moves_in_3gw", I32),
        _c("moves_out_3gw", I32),
        *_PROV,
    ),
    ("run_id", "player_id"),
    checks=(("captain_pct <= owned_pct", pl.col("captain_pct") <= pl.col("owned_pct") + 1e-9),),
)

CARD_RISK = TableSpec(
    "card_risk",
    (
        _c("run_id", UTF8),
        _c("player_id", I32),
        _count("yellow_cards_season"),
        _count("club_games_played"),
        _count("threshold"),
        _count("deadline_game"),
        _count("yellows_to_ban"),
        _c("p_ban_next_gw", F64, prob=True),
        _c("banned_next_gw", BOOL),
        *_PROV,
    ),
    ("run_id", "player_id"),
)

PRICE_WATCH = TableSpec(
    "price_watch",
    (
        _c("run_id", UTF8),
        _c("player_id", I32),
        _c("now_cost", I32, min_value=1),
        _c("cost_change_event", I32),
        _c("net_transfers_event", I64),
        _c("net_transfer_ratio", F64),
        _c("rank_rise", I32, min_value=1),
        _c("rank_fall", I32, min_value=1),
        *_PROV,
    ),
    ("run_id", "player_id"),
)

PHASE3_TABLES = (
    ENTRY_STATE, PLANS, PLAN_MOVES, LINEUP, CAPTAIN, CHIP_VALUES, TEMPLATE, CARD_RISK, PRICE_WATCH,
)  # fmt: skip

# --- phase 4 (docs/contracts/predictions.md): the prediction log (learn/predlog.py) -------------
# Not a table a run writes: it is derived from a complete projection run after the fact.
PREDICTIONS = TableSpec(
    "predictions",
    (
        _c("run_id", UTF8),
        *_ids("player_id", "gw", "club_id"),
        _c("position", UTF8, choices=POSITIONS),
        *_ids("target_gw", "lead"),
        _c("n_fixtures", I32, min_value=1),
        *_floats(
            "xpts",
            "pts_appearance",
            "pts_goals",
            "pts_assists",
            "pts_clean_sheet",
            "pts_goals_conceded",
            "pts_saves",
            "pts_dc",
            "pts_bonus",
            "pts_cards",
            "xmins",
        ),
        _c("p_available", F64, prob=True),
        _c("p60_any", F64, prob=True),
        *(_c(n, F64, nullable=True) for n in ("sim_mean", "sim_p10", "sim_p50", "sim_p90")),
        *(_c(n, F64, nullable=True, prob=True) for n in ("haul_pct", "blank_pct", "p_appear")),
        _c("logged_at", TS),
        _c("deadline_time", TS),
        *_PROV,
        _c("params_version", UTF8),
    ),
    ("run_id", "player_id", "gw"),
    checks=(
        ("lead == gw - target_gw", pl.col("lead") == pl.col("gw") - pl.col("target_gw")),
        ("logged_at < deadline_time", pl.col("logged_at") < pl.col("deadline_time")),
    ),
)
LOG_TABLES: dict[str, TableSpec] = {PREDICTIONS.name: PREDICTIONS}

# Tables a run may write with RunContext.write (gold.runs is written by the run itself).
GOLD_TABLES: dict[str, TableSpec] = {
    s.name: s
    for s in (
        TEAM_STRENGTH,
        FIXTURE_RATES,
        PROJECTIONS,
        SIM_PLAYER,
        SIM_HIST,
        SIM_SQUAD,
        *PHASE3_TABLES,
    )
}
ALL_TABLES: dict[str, TableSpec] = {"runs": RUNS, **GOLD_TABLES, **LOG_TABLES}

# Which module's version fills `model_version` when the producer leaves the column out.
MODEL_MODULE = {
    "team_strength": "team_strength",
    "fixture_rates": "team_strength",
    "projections": "player_points",
    "sim_player": "sim",
    "sim_hist": "sim",
    "sim_squad": "sim",
    # phase 3: the decision-run steps and analysis tables register these module versions (T6/T7)
    "entry_state": "entry_state",
    "plans": "optimise",
    "plan_moves": "optimise",
    "lineup": "optimise",
    "captain": "optimise",
    "chip_values": "optimise",
    "template": "analysis",
    "card_risk": "analysis",
    "price_watch": "analysis",
}


def table_spec(table: str) -> TableSpec:
    try:
        return ALL_TABLES[table]
    except KeyError:
        raise GoldValidationError(
            table, "unknown gold table", f"known: {sorted(ALL_TABLES)}"
        ) from None


def validate(spec: TableSpec, df: pl.DataFrame) -> pl.DataFrame:
    """Check `df` against `spec`; return it with columns in spec order. Raises on any violation."""
    t = spec.name
    have, want = set(df.columns), set(spec.names)
    if len(have) != len(df.columns):
        raise GoldValidationError(t, "duplicate column names")
    if have - want:
        raise GoldValidationError(t, "unexpected columns", str(sorted(have - want)))
    if want - have:
        raise GoldValidationError(t, "missing columns", str(sorted(want - have)))
    for col in spec.cols:
        actual = df.schema[col.name]
        if actual != col.dtype:
            raise GoldValidationError(
                t, "wrong dtype", f"{col.name}: expected {col.dtype}, got {actual}"
            )
    df = df.select(spec.names)
    for col in spec.cols:
        s = df[col.name]
        if not col.nullable and s.null_count():
            raise GoldValidationError(t, "null in non-nullable column", col.name)
        if col.dtype == F64 and (s.is_nan().any() or s.is_infinite().any()):
            raise GoldValidationError(t, "NaN or infinite value", col.name)
        if col.prob and s.drop_nulls().len():
            lo, hi = s.min(), s.max()
            if lo < 0.0 or hi > 1.0:
                raise GoldValidationError(
                    t, "probability outside [0, 1]", f"{col.name}: min {lo}, max {hi}"
                )
        if col.min_value is not None and s.drop_nulls().len() and s.min() < col.min_value:
            raise GoldValidationError(
                t, f"value below {col.min_value:g}", f"{col.name}: min {s.min()}"
            )
        if col.choices is not None:
            vals = s.drop_nulls()
            bad = vals.filter(~vals.is_in(list(col.choices)))
            if bad.len():
                raise GoldValidationError(
                    t, "value not allowed", f"{col.name}: {sorted(set(bad.to_list()))[:5]}"
                )
    for label, ok in spec.checks:
        if df.height and df.filter(~ok.fill_null(True)).height:
            raise GoldValidationError(t, "row check failed", label)
    if df.height and df.select(list(spec.pk)).is_duplicated().any():
        raise GoldValidationError(t, "duplicate primary key", str(list(spec.pk)))
    return df
