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

> **Re-sequenced 2026-12-10** after the owner's direction change to a public platform (`docs/PRODUCT.md`).
> Phases 1–2 are unchanged and done. Phase 3 keeps its scope and adds an on-demand `recommend()` entry
> point and a latency budget. The web MVP moves up to phase 4 (it was part of phase 5). The open
> decisions in `docs/PRODUCT.md` §9 may change phases 4–6.

## Phase 3 — Decision engine (in progress)
**Scope**
- `optimise/lineup.py` (best XI + bench order, captain safe/balanced/bold), `optimise/transfers.py`
  (multi-week IP, GW+1..GW+6, FT banking to 5, hits, sell prices, 3/club, top 5 paths),
  `optimise/chips.py` (FH gain per GW, WC, BB, TC, chip expiry), plan simulation vs hold.
- `analysis/`: top-100 effective ownership, price watch, card-ban risk.
- `optimise/whatif.py`: evaluate user-chosen transfers and captain against hold (one code path for
  the CLI, `/fpl-what-if` and the future API).
- **`recommend(team_id, gw, mode)`**: one library entry point that loads a team's public state and
  returns the verdict (hold or transfer, gain, beats-hold %), XI, captain, alternatives and chips. It
  has a **fast mode** (XI, captain, 1-GW moves) and a **full mode** (6-GW plan + sims).
- Markdown report (`make report`) and Streamlit (`make app`) as developer/QA tools; `/fpl-week TEAM=<id>`.

**Owners:** quant-researcher (optimisers), backend-engineer (analysis, wiring), frontend-engineer
(report + app), qa-reviewer.

**Gate**
- `/fpl-week` produces a full report from a clean `make build`, for 312597 and a second team.
- Constraint tests pass (budget with sell prices, 3/club, formations, FT banking).
- On past GWs, the IP lineup/transfer plan scores ≥ the old greedy/beam search on expected points.
- **Latency measured** on the laptop for 20 real team ids: fast mode p95 ≤ 3 s, full mode p95 ≤ 30 s
  (or a documented plan to reach it).

## Phase 4 — Public web MVP
**Scope**
- Prediction logging from day one: every shared projection run writes `gold.predictions` before the
  deadline; `learn/grade.py` minimal grading (error, calibration, decision quality) → public track record.
- Scheduler: shared ingest (daily + pre-deadline), shared projection/sim refresh; on-demand per-team
  fetch with cache and a global FPL throttle.
- `src/fpl_intel/api/` (FastAPI): team lookup, verdict (fast), plan job (async, cached), what-if,
  track record; read-only on shared data; rate limits per client.
- `web/` (Next.js + Tailwind, designs in `docs/design/`): team-id entry, verdict page, transfers and
  alternatives, XI and captain, chips, sandbox, plan ahead, trust page; mobile-first; "not affiliated" notice,
  privacy notice.
- Hosting, TLS, secrets, monitoring, backups (`docs/PRODUCT.md` §9 decides where).

**Owners:** backend-engineer (API, scheduler, hosting), frontend-engineer (web), quant-researcher
(grading), ops-runner (deploy/runs), data-scout (terms), qa-reviewer.

**Gate**
- Terms review done (data-scout facts + owner/lawyer decision) before anything is public.
- Private beta: 20+ real team ids end to end; latency targets met; FPL request rate never above the throttle;
  load test at the target concurrency.
- Track record page shows at least the GWs graded since logging started, reproducible (same scorecard twice).
- Privacy: retention and deletion implemented; no FPL credentials ever requested.

## Phase 5 — Learning loop and better models
**Scope**
- `learn/tune.py` (Optuna, rolling 6–8 GW window, capped moves per week) and `learn/backtest.py`
  (champion vs challenger, paired bootstrap); `make backtest`, `/fpl-experiment`; auto-rollback rule.
- Research backlog challengers (`docs/research/backlog.md`): bonus shrinkage/BPS, attack-rate shrinkage,
  minutes model, odds blend, horizon/decay/hit threshold, captain EV vs EO.
- `models/ml_points.py` (LightGBM points + minutes), `models/ensemble.py`; optional external
  sources via data-scout once they add signal.
- `decisions` table (what users were told, aggregated outcomes), news extraction wired into availability.

**Owners:** quant-researcher, data-scout, backend-engineer, qa-reviewer.

**Gate**
- Tuning keeps a change only when it wins on held-out weeks; the backtest harness shows it for at least one real run.
- Rollback triggers in a test when error rises two weeks running.
- Any promoted model (incl. the ensemble) beats the champion on points error, calibration and decision
  quality (paired bootstrap 90 %) and the owner merges the PR.

## Phase 6 — Accounts and growth (after the terms review)
**Scope** (to be planned)
- Optional accounts and saved teams.
- Mini-league and rival views; rank-aware (effective-ownership) mode.
- Deadline notifications; multi-team comparison.
- Any paid tier (never paid mini-league entry: FPL T&Cs 13, 28(g)).

**Gate**
- Owner and legal sign-off on terms, privacy and pricing before any paid feature launches.
