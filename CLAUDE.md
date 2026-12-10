# fpl-intel — FPL Intelligence Platform

Full plan: `docs/PLAN.md`. Phases and gates: `docs/phases.md`. Progress log: `docs/progress.md`.

## Goal
A platform that helps any FPL manager decide, each GW, whether to transfer or hold, which transfers,
which XI, captain and chip. A user enters a team id; the platform returns 3, 6 and 9-GW plans. It
logs every prediction before the deadline, grades it after the GW and changes the model only on
evidence. 312597 is the default and test team.
**The platform recommends; the human clicks.** No automatic transfers, ever.

This season: engine + web app built and run **locally**, then moved to **Azure (UK South, ≤ £30/month)**
for a free **open beta** once the launch accuracy bar (ADR 0005) passes. Paid subscriptions next
season only after a legal review.

## Stack
Python 3.12 · `uv` · DuckDB + Parquet · Polars · Pydantic/pandera · pytest · ruff.
Later phases: PuLP/OR-Tools (IP), scikit-learn, LightGBM, Optuna, MLflow (local), Streamlit.
Add a dependency only in the phase that needs it (`uv add <pkg>`).
FastAPI (`src/fpl_intel/api/`), Next.js + Tailwind (`web/`), Azure later. Settings and secrets from
environment variables; no Windows-only paths in API or web.

## Medallion rules
- **Bronze is append-only.** Raw responses go to `data/bronze/{source}/{gw}/{timestamp}.json`, never
  edited or deleted. Snapshot `bootstrap-static` daily (prices change around 01:30 UK).
- **Silver and gold are derived.** They are rebuilt only from bronze (silver) and silver (gold), in
  `src/fpl_intel/transform/`. Every run must be reproducible from bronze alone.
- **Silver is validated** (pandera/Pydantic): no null player ids, 20 teams, 10 fixtures per GW, one
  row per player per match. Schemas fail loudly when the API changes shape.
- **Every gold output carries** `run_id`, model version(s) and inputs hash. Projections are logged to
  `gold.predictions` **before** the deadline; that table is what grading uses.
- Per-team data is fetched only for team ids users request, cached per team per GW, through the
  global throttle. No crawling of other teams.
- `data/` is git-ignored. Never commit data or the DuckDB file.

## FPL rules (source of truth: `config/rules.yaml`)
- Squad of 15 (2 GKP, 5 DEF, 5 MID, 3 FWD); **max 3 players per club**; valid XI formations only.
- **Sell price = purchase price + half the rise**, rounded down to £0.1m; no profit on falls.
- **1 free transfer per GW, banking up to 5**; each extra transfer costs **−4**.
- **5 yellow cards up to and including a club's 19th league game = 1-match ban.**
- **First chip set expires after GW19** (Free Hit, Wildcard, Bench Boost, Triple Captain); a second set is available from GW20.
- Code reads rules from `config/rules.yaml`. Don't hard-code them, and check them at the start of each season.

## Config
- `config/team.yaml`: team id, horizon, risk appetite, sim defaults.
- `config/params.yaml`: tunable parameters, **versioned**. Bump `version` on every change and link the
  backtest that justified it.
- `config/rules.yaml`: game rules.

## Commands
| Command | Does |
|---|---|
| `make setup` | `uv sync` |
| `make test` / `make test-fast` | full pytest / not-slow, stop at first failure (runs after every edit) |
| `make lint` / `make fmt` | ruff check + format |
| `make ingest` | pull sources into bronze |
| `make build` | bronze → silver → gold features |
| `make project` | team ratings + player projections |
| `make sim` | Monte Carlo |
| `make report` | optimisers + weekly Markdown report |
| `make grade` | grade last GW, update `docs/scorecard.md` |
| `make backtest` | champion vs challenger |
| `make app` | Streamlit dashboard |

Pipeline targets fail with "not implemented yet - phase N" until their phase lands.
Slash commands: `/fpl-week`, `/fpl-grade`, `/fpl-news`, `/fpl-experiment`, `/fpl-what-if`.

## Layout
`src/fpl_intel/{ingest,transform,models,sim,optimise,analysis,learn,report,api}` (`api/` = FastAPI) ·
`tests/` mirrors it · `app/` dashboard · `web/` Next.js app · `notebooks/` exploration only (**never imported**) · `.claude/` agents, commands, skills.

## How work is done (multi-agent)
- `tech-lead` plans each phase, writes task specs and contracts under `docs/tasks/` and
  `docs/contracts/`, delegates, reviews and merges. It **never edits source**.
- Code-writing agents (`quant-researcher`, `backend-engineer`, `frontend-engineer`) work in their own
  git worktree branch, with tests for every change, and finish with `make test` and `make lint` green.
- `qa-reviewer` reviews every branch before merge and can block it.
- **Every task branches from `main`.** Once `qa-reviewer` approves a task, merge it into `main`
  before starting the next task. Never stack a task branch on another unmerged branch.
- **Remove a task's worktree as soon as it is merged:** `git worktree remove <path>` then
  `git branch -d <branch>` (never `-D`, never `--force`). Only remove a worktree whose task is merged
  and whose agent has finished: a fresh branch with no commits yet also shows as "merged" in
  `git branch --merged`, so check it holds commits that are now in `main`.
- Stop at each phase gate (`docs/phases.md`) and record the evidence in `docs/progress.md`.
- **Champion/challenger:** the live model is the champion. Any change (parameter, feature, source,
  model) is a challenger, backtested on 6–8 GWs it hasn't seen plus the season so far. It replaces
  the champion only if it wins on points error, calibration and decision quality by more than noise
  (paired bootstrap at 90%), and only through a PR the owner approves.

## Guardrails
- **Never log in to FPL, never make transfers or any account action.** Read-only public endpoints only.
- **Never hard-code a player's numbers.** Every number comes from stored inputs via code. The LLM's
  memory is never a data source.
- **Every model change comes with a backtest.** No parameter moves without held-out evidence. Cap
  per-week moves; keep the last 5 model versions; roll back if error rises two weeks running.
- **News claims need a source link.** The `news-extract` skill's JSON schema is mandatory.
- **Scraping:** throttle to about 2 req/s with retries and back-off; cache everything in bronze;
  respect robots.txt and site terms; free and non-commercial this season; 'beta' and
  'not affiliated' labels on every public page; no FPL or Premier League marks in the name or domain.
- **External sources are optional.** The core model must run on the FPL API alone.
- Judge the model on calibration and error over 6+ GWs, never on one week's rank.
- **No `git push`.** Work on branches; QA-approved task branches merge into `main` locally (see
  "How work is done"); the owner pushes. Scheduled runs open PRs.
- **Privacy (UK GDPR):** optional accounts store an email, team ids and saved plans only; retention
  limit; deletion on request. Never ask for or store FPL credentials.
- **No cloud resources, deployment, DNS or spend** until the owner says to move.
- Don't read `.env` or commit secrets.
- Tests: pytest, offline (recorded fixtures under `tests/fixtures/`), seeded randomness; mark
  long-running ones `@pytest.mark.slow`.
