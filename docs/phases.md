# Build phases and gates

Drafted from `docs/PLAN.md`. The original roadmap diagram did not export, so this list comes from the
"First prompts", "Modelling layer", "How it gets smarter" and "Running on its own" sections.
**Rule:** don't start a phase until the previous phase's gate passes and the owner (you) has
merged it. tech-lead stops at each gate and writes the evidence to `docs/progress.md`.

Week counts are estimates for part-time work. Phases 1–4 should land before the GW19 chip deadline.

---

## Phase 1 — Data foundations (≈ weeks 1–2)
**Scope**
- `ingest/fpl_api.py`: bootstrap-static, fixtures, every element-summary, event live, team 312597
  (picks, transfers, history), top-100 standings + picks. Throttle ~2 req/s, retries with back-off.
- Bronze: raw JSON at `data/bronze/{source}/{gw}/{timestamp}.json`, append-only. Daily
  bootstrap snapshot for price trends.
- Silver (Parquet + `data/fpl.duckdb`): players, teams, fixtures, player_gw, team_gw, my_squad
  (purchase and sell prices), prices_daily, top100_picks. Validated with pandera/Pydantic.
- `make ingest`, `make build`.

**Owners:** backend-engineer (code), qa-reviewer (review).

**Gate**
- `make ingest && make build` runs end-to-end; a test replays recorded sample responses offline.
- Validation passes: 20 teams, 10 fixtures per GW (a blank/double GW passes only if no team plays
  more than twice, and is logged `BLANK/DOUBLE`: owner-approved rule in `docs/contracts/silver.md`),
  no null player ids, one row per player per match.
- Rebuilding silver from bronze twice gives identical tables (row counts + hash).

## Phase 2 — Rules model and simulator (≈ weeks 2–4)
**Scope**
- `models/team_strength.py`, `models/player_points.py` exactly as the "What the current model
  uses" table; every points component a separate tested function.
- `sim/montecarlo.py`: Poisson goals per fixture, goals/assists by xG/xA share, minutes, cards,
  5-yellow bans. Seeded and vectorised (NumPy).
- `gold.projections` for the next 6 GWs with `model_version`; `make project`, `make sim`.

**Owners:** quant-researcher (code), qa-reviewer.

**Gate**
- Reproduce the GW13 numbers from the planning chat (for example Haaland, Tavernier, Jacquet
  averages) within ~5%. The owner supplies the reference numbers in `docs/reference/gw13.md`.
- Same seed gives identical output; 5,000 sims run in a reasonable time on the laptop.

## Phase 3 — Decisions, report and dashboard (≈ weeks 4–5)
**Scope**
- `optimise/lineup.py` (best XI + bench order, captain safe/balanced/bold), `optimise/transfers.py`
  (multi-week IP, GW+1..GW+6, FT banking to 5, hits, sell prices, 3/club, top 5 paths),
  `optimise/chips.py` (FH gain per GW, WC, BB, TC, chip expiry).
- `analysis/`: top-100 effective ownership, price-change forecast, card-ban risk.
- Weekly Markdown report (`make report`), Streamlit dashboard (`make app`), `/fpl-week` working.

**Owners:** quant-researcher (optimisers), frontend-engineer (report + app), backend-engineer
(analysis tables), qa-reviewer.

**Gate**
- `/fpl-week` produces a full report from a clean `make build`.
- Constraint tests pass (budget with sell prices, 3/club, formations, FT banking).
- On past GWs, the IP lineup/transfer plan scores ≥ the old greedy/beam search on expected points.

## Phase 4 — Learning loop (≈ weeks 5–7)
**Scope**
- Every run logs to `gold.predictions` (`run_id`, model versions, inputs hash) before the deadline.
- `learn/grade.py`: MAE by component and position, Brier/calibration, decision quality;
  `docs/scorecard.md`; `make grade`, `/fpl-grade`.
- `learn/tune.py` (Optuna, rolling 6–8 GW window, capped moves per week) and `learn/backtest.py`
  (champion vs challenger, paired bootstrap); `make backtest`, `/fpl-experiment`.
- `decisions` table, news-extract skill wired into availability, auto-rollback rule.

**Owners:** quant-researcher, backend-engineer, qa-reviewer.

**Gate**
- Past GWs re-grade reproducibly (same scorecard twice).
- Tuning keeps a parameter change only when it wins on held-out weeks; the backtest harness shows
  that for at least one real tuning run.
- Rollback triggers in a test when error rises two weeks running.

## Phase 5 — ML, ensemble and v2 platform (after GW19)
**Scope**
- `models/ml_points.py` (LightGBM points + minutes), `models/ensemble.py` (weights re-learned weekly
  over rules model, ML, `ep_next`, FPL Joe).
- Optional external sources via data-scout (FPL Joe, FBref, Understat) as features once they add signal.
- v2 app: FastAPI over DuckDB + Next.js/Tailwind; weekly schedule running unattended.

**Owners:** quant-researcher, data-scout, backend-engineer, frontend-engineer, ops-runner, qa-reviewer.

**Gate**
- The ensemble challenger beats the rules champion on held-out GWs (points error, calibration,
  decision quality) in a paired bootstrap at 90%, and the owner merges the PR.
