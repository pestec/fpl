# Build phases and gates

Drafted from `docs/PLAN.md`. The original roadmap diagram did not export, so this list comes from the
"First prompts", "Modelling layer", "How it gets smarter" and "Running on its own" sections.
**Rule:** don't start a phase until the previous phase's gate passes and the owner (you) has
merged it. tech-lead stops at each gate and writes the evidence to `docs/progress.md`.

Week counts are estimates for part-time work.

**Re-sequenced 2026-12-10** (owner answers, `docs/strategy/2026-12-10-owner-answers-for-tech-lead.md`,
ADRs 0003–0005). Build and run everything **locally first**; move to **Azure** (UK South, £30/month,
domain TBD) only when phases 3–5 pass. **Exception to the one-phase rule, set by the owner:** phases 4
(local platform, front end) and 5 (accuracy bar, research) run **in parallel** with phase 3. Their
gates still close in order 3 → 4 → 5 → 6. Order of work and dates: `docs/tasks/roadmap.md`.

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
  (multi-week IP, FT banking to 5, hits, sell prices, 3/club, top 5 paths), `optimise/chips.py`
  (FH, WC, BB, TC; **both chip sets**: first set expires after GW19, the second set from GW20), plan
  simulation vs hold.
- **Plan horizons 3, 6 and 9 GWs** (ADR 0003): one projection `run_id` and one sim seed for all three;
  the headline verdict from the 6-GW plan; per-plan hold rule (a −4 needs ≥ +6 xPts over the plan and
  beats hold in ≥ 65 % of sims); the 9-GW plan labelled "long range: least certain".
- `analysis/`: top-100 effective ownership, price watch, card-ban risk.
- `optimise/whatif.py`: evaluate user-chosen transfers and captain against hold (one code path for
  the CLI, `/fpl-what-if`, the API and saved-plan re-scoring).
- **`recommend(team_id, gw, mode)`**: one library entry point returning, for each of the 3/6/9-GW
  plans, the verdict (hold or transfer, gain, beats-hold %, P10/P90), XI, captain, alternatives and
  chips. **Fast mode** (XI, captain, 1-GW moves) and **full mode** (plans + sims).
- Markdown report (`make report`) and Streamlit (`make app`) as developer/QA tools; `/fpl-week TEAM=<id>`.
- Reports list the Barnes/Rogers attack-rate under-projection as a known limitation until RB-001 closes.

**Owners:** quant-researcher (optimisers), backend-engineer (analysis, wiring), frontend-engineer
(report + app), qa-reviewer.

**Gate**
- `/fpl-week` produces a full report from a clean `make build`, for 312597 and a second team.
- Constraint tests pass (budget with sell prices, 3/club, formations, FT banking, both chip sets).
- On past GWs, the IP lineup/transfer plan scores ≥ the old greedy/beam search on expected points; the
  actual points of the top projected captain are reported.
- `recommend()` returns 3/6/9-GW plans sharing one `run_id` and seed; hold-rule tests pass.
- **Latency measured** on the laptop for 20 real team ids: fast mode p95 ≤ 3 s, full mode p95 ≤ 30 s
  (9-GW full mode as an async job if over).

## Phase 4 — Local platform: API, web front end, accounts (starts now, runs locally)
**Scope**
- **Prediction logging from GW15:** a projection run before every deadline, kept as the track record;
  `gold.predictions` and `learn/grade.py` minimal grading (error, bias, calibration, decision quality).
- Scheduler as a separate process: shared ingest (daily + pre-deadline), shared projection/sim refresh;
  on-demand per-team fetch, cached per team per GW, behind the global FPL throttle (about 2 req/s).
- `src/fpl_intel/api/` (FastAPI): team import by id, verdict (fast), plan job (async, cached), what-if,
  saved plans, track record; read-only on shared data; rate limits per client.
- `web/` (Next.js + Tailwind, designs in `docs/design/`): team-id entry, verdict, 3/6/9-GW plans and
  alternatives, XI and captain, chips, sandbox, saved plans, trust page; mobile-first; "beta" and
  "not affiliated" labels, privacy notice. Built against recorded API fixtures until `recommend()` lands.
- **Optional accounts** (ADR 0004): our own login (email or social), never FPL credentials; saved plans
  stored with moves, horizon, `run_id`, `params_version` and gain at save; re-scored on view with
  `whatif` (valid / weaker / invalid); never edited; account and data deletion.
- **Cloud-ready:** settings and secrets from environment variables, no Windows-only paths in API/web,
  database and storage behind one access layer.

**Owners:** backend-engineer (API, scheduler, accounts), frontend-engineer (web), quant-researcher
(grading), ops-runner (pre-deadline runs), qa-reviewer.

**Gate**
- Runs locally end to end for 20+ real team ids: import, verdict, 3/6/9-GW plans, XI and captain,
  chips, sandbox, accounts with saved plans, trust page.
- Latency targets met; FPL request rate never above the throttle (measured).
- Track record shows every GW logged since GW15, reproducible (same scorecard twice).
- Privacy: notice, minimal data, retention limit, deletion implemented; no FPL credentials ever requested.

## Phase 5 — Launch accuracy bar and the research loop (runs in parallel)
**Scope**
- `make scoreboard` (RB-004): champion vs baselines B1 form, B2 points-per-game × minutes, B3 FPL
  `ep_next` (from GW15), on every finished GW, walk-forward with the leakage guard; reused by the
  trust page.
- Feature parity: expected points per player for each of the next 9 GWs with components, P10/P90 and
  haul/blank %.
- Challengers from `docs/research/backlog.md` (RB-001 attack rate, RB-002 step 2 BPS bonus, RB-003
  horizon/decay/hit rule, minutes, odds), each through champion/challenger and an owner-approved PR.

**Owners:** quant-researcher, data-scout, qa-reviewer.

**Gate** (ADR 0005, thresholds approved by the owner)
- Beats B1 and B2 (and B3 once ≥ 4 GWs exist) on squared error, paired bootstrap 90 %, all players
  and expected starters.
- Calibrated: |bias| ≤ 0.15 (all) and ≤ 0.30 (expected starters); slope 0.85–1.15; deciles within ±0.5.
- Top-20 and captain decisions at least as good as the baselines.
- Confirmed on 4 locked GWs never used while iterating.

## Phase 6 — Move to Azure and open beta
**Scope**
- Owner decisions first: the domain (no FPL or Premier League marks), and the terms review — either
  done, or the risk accepted by the owner for a free, non-commercial beta. Recorded here.
- Cost estimate against £30/month (compute for API and solver jobs, storage, database, bandwidth) and
  an Azure budget alert below the cap; options to the owner if over.
- Deploy in UK South: secrets in Key Vault, TLS, monitoring, backups.
- Open beta for the rest of the season: free, "beta" and "not affiliated" on every page.

**Owners:** backend-engineer, ops-runner, data-scout (terms facts), qa-reviewer.

**Gate**
- Phases 3–5 gates passed; domain and terms decision recorded; cost estimate ≤ £30/month approved.
- The deployed site passes the phase 4 checks again (20+ team ids, latency, throttle, privacy).

## Phase 7 — Continuous learning and next season
**Scope**
- `learn/tune.py` (Optuna, rolling 6–8 GW window, capped moves), `learn/backtest.py`, `make backtest`,
  `/fpl-experiment`, auto-rollback; `models/ml_points.py`, `models/ensemble.py`.
- Mini-league and rival views, notifications.
- **Paid subscriptions next season:** a lawyer's review of FPL T&Cs 28(b), 28(d), 29 and Premier League
  consent where needed, before any billing code; never paid mini-league features (13, 28(g)).

**Owners:** quant-researcher, backend-engineer, frontend-engineer, data-scout, qa-reviewer.

**Gate**
- Tuning keeps a change only when it wins on held-out weeks; rollback triggers in a test.
- Legal sign-off recorded before any paid feature launches.
