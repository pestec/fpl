# FPL Intelligence Platform — Build Plan

Dec 1, 2026 · @Cosmin Peste

## Goal and principles

> **Direction update 2026-12-10 (owner):** fpl-intel is a **public platform for all FPL managers**, not a
> weekly run for one team. Benchmark: fplcopilot.com, "similar but much better". The product
> direction, architecture changes, risks and open decisions are in **`docs/PRODUCT.md`**, and the
> re-sequenced phases are in `docs/phases.md`. The modelling sections below still describe the engine.

Build a public web platform where any FPL manager enters a team id and gets an evidence-based answer to **transfer or hold, which transfers, and which XI** (plus captain and chips). The engine projects every player, simulates the gameweeks, optimises transfers over several weeks, logs every prediction before the deadline, grades it afterwards, and adjusts itself only on evidence.

**Scope (v1):** the decision engine plus a public web MVP for any team id (default and test team 312597), every gameweek of the season. Shared data (players, fixtures, projections, simulations) is computed once per refresh for everyone. Per-team data is fetched on demand and cached (see `docs/design/multi-team-plan.md` and `docs/PRODUCT.md` §5). GW13 and GW19 appear in this plan as reference points (the recorded test week and the first chip-set expiry), not limits. Accounts, mini-league tools and any paid tier come later, after a terms review. No automatic transfers: the platform recommends and the manager clicks.

**Principles**

- **Data first, opinions second.** Every recommendation traces back to stored inputs, a model version and a simulation run.
- **Medallion layout.** Bronze raw API dumps, silver cleaned player-gameweek tables, gold features, projections and decisions. Every run is reproducible from bronze.
- **Probabilities, not point estimates.** Projections come with distributions (haul %, blank %, P10/P90) from Monte Carlo, because one week is mostly luck.
- **Learns from its own misses.** Every prediction is logged before the deadline and graded after the gameweek. Parameters and model weights move only on evidence over a rolling window.
- **Claude Code as the operator, not the oracle.** Claude Code builds and runs the pipeline and reads the news. The numbers come from code and tests, not from the LLM's memory.

## What the current model uses

This is the full list of inputs and methods behind the GW10–13 recommendations. v1 of the platform must reproduce all of it before adding anything new.

| Area | Inputs | Method |
| --- | --- | --- |
| Team strength | Per-fixture team xG and xGC, summed from player match histories | Attack and defence index vs league average, 60% season / 40% last 5 GWs; home factor 1.07, away 0.93 (measured from data) |
| Fixture goals | Both teams' indices | Poisson rate for each side per fixture; clean-sheet probability = e^−(goals conceded rate) |
| Player attack | xG/90, xA/90 (season + last 6, blended 50/50) | Share of team goals by xG × expected minutes; assists by xA share |
| Minutes | Last 6 GWs | P(60+ mins), P(1–59 mins), expected minutes |
| Other points | Bonus/90, saves/90, defensive contribution hit rate (DEF 10+, MID/FWD 12+) | Added per expected minute |
| Availability | FPL status, chance of playing, news | Scales each fixture's points |
| Yellow cards | Cards per appearance, 5-card ban before club's 19th game | Booking simulated per match; ban removes the next match |
| Prices and money | Now cost, purchase price, sell price (50% of rise), bank | Budget checks; 3-per-club rule |
| Projections | All of the above | Expected points per player per GW, GW12–19 |
| Monte Carlo | Fixture rates, player shares, minutes, cards | 3,000–5,000 simulated seasons; mean, P10/P90, haul %, blank %, beat-hold % |
| Lineup and captain | Projections | Best XI over 8 formations; captain = highest mean or best haul/blank balance |
| Transfers | Projections, budget, free transfers (bank up to 5) | Single, double (-4) and multi-week beam search over transfer paths |
| Free Hit | Projections, squad value | Best 15 under budget per GW vs your XI; gain per GW |
| Template / effective ownership | Top 100 overall: picks, captains, chips, last 3 GWs of transfers | Ownership %, captaincy %, moves in/out, hits taken |
| External cross-checks | FPL Joe team goals and clean sheet %, FBref shots and shots on target, FPL `ep_next`, creativity and threat | Sanity check and tiebreak, not model inputs yet |
| News | Fantasy Football Scout, The False 9, club press conferences | Read manually; flags injuries and roles |

## Architecture

The platform is a medallion pipeline you already know from Databricks, run locally on DuckDB and Parquet so it costs nothing and runs on your laptop.

&#91;embedded content: data flow · sources to bronze, silver, gold, outputs, with the weekly learning loop\]

Gold writes predictions into the learning loop, silver supplies the actual points, and the loop sends re-tuned parameters back into gold for the next gameweek.

- **Local stack:** Python 3.12, `uv` for packages, DuckDB + Parquet, Polars for transforms, Pydantic for schemas, pytest.
- **Optimisation:** PuLP or OR-Tools (integer programming) for lineups, Free Hit squads and transfer plans. This replaces the greedy and beam search used so far.
- **Learning:** scikit-learn, LightGBM and Optuna for tuning; MLflow (local) to track model versions and scores.
- **UI:** Streamlit dashboard plus a Markdown weekly report.
- **Optional Databricks path:** the same bronze/silver/gold tables as Delta in Unity Catalog, with a Workflow per gameweek. Start local and move only if you want scheduling in the cloud.

## Data sources and ingestion

The FPL API is the backbone and needs no login for everything except your own pending transfers. Pull it twice per gameweek: after the last match (actuals) and on deadline day (prices, flags).

| Source | What it gives | Endpoint or page | When |
| --- | --- | --- | --- |
| FPL bootstrap | All players, teams, prices, status, news, chance of playing, set-piece order, yellow cards, `ep_next`, ICT | `/api/bootstrap-static/` | Daily, and 2 hours before the deadline |
| FPL fixtures | Every fixture, kickoff, FDR, results | `/api/fixtures/` | Daily |
| FPL player history | Per-match minutes, goals, assists, xG, xA, xGC, bonus, BPS, saves, defensive contribution, cards | `/api/element-summary/{id}/` (about 460 calls) | After each gameweek |
| FPL live gameweek | Live points per player | `/api/event/{gw}/live/` | During and after the gameweek |
| Your team (any team id; default 312597) | Picks, bank, value, transfers, chips, rank history | `/api/entry/{team_id}/...` (`event/{gw}/picks`, `transfers`, `history`) | After each deadline and gameweek |
| Top 100 | Overall standings, then each manager's picks, captain, chips, transfers | `/api/leagues-classic/314/standings/` + entry endpoints | After each deadline (transfers show only then) |
| FPL Joe | Betting-market team goals and clean sheet % per fixture | fpljoe.com (rendered page) | Deadline day |
| FBref | Shots and shots on target per 90 | fbref.com shooting table | Weekly |
| Understat | xG, npxG, xA, key passes, xGChain | understat.com league page (when it is up) | Weekly |
| News | Injuries, press conference quotes, lineups | Fantasy Football Scout, The False 9, club sites | Daily in the 48 hours before a deadline |

**Ingestion rules**

- Throttle to about 2 requests a second with retries and back-off; cache every response in bronze with a timestamp.
- FPL Joe and FBref render with JavaScript or hide tables in comments: use Playwright to load the page, then parse. Check each site's terms before scraping, and keep their data for personal use only.
- Validate each silver table with Pydantic or pandera (row counts, no null player ids, 20 teams, 10 fixtures per GW).
- Prices change overnight (around 01:30 UK): snapshot `bootstrap-static` daily so price trends and transfer volumes become a feature.

## Modelling layer

Seven modules turn silver tables into decisions. Each has one job, its own tests and a version number written next to every output.

1. **Team ratings** (`models/team_strength.py`): attack and defence indices from team xG/xGC with recency weighting, home/away factors and shrinkage toward the mean early in the season. Optional: blend with FPL Joe's market goals once enough history exists.
2. **Player projection** (`models/player_points.py`): expected points per fixture from these components, each a separate function so it can be graded:
   - minutes (P60, P1–59), goals (xG share × team goals), assists (xA share), clean sheet, goals conceded, saves, defensive contribution, bonus
   - availability from status, chance of playing and news
   - set-piece and penalty roles as a multiplier on xG and xA
3. **Simulator** (`sim/montecarlo.py`): correlated match simulation. Score each fixture, assign goals and assists to players by share, roll minutes, cards and bans. Outputs points distributions per player and per squad, plus haul %, blank %, P10/P90.
4. **Lineup and captain** (`optimise/lineup.py`): integer program for the best XI and bench order; captain by expected value with a switch for a safer (low blank %) or bolder (high haul %) pick.
5. **Transfer planner** (`optimise/transfers.py`): multi-week integer program over GW+1 to GW+6 with free transfers (banking up to 5), hits, sell prices, 3-per-club and budget. Returns the top 5 paths, not one answer.
6. **Chips** (`optimise/chips.py`): Free Hit gain per gameweek, Wildcard squad, Bench Boost and Triple Captain value by week, plus the chip expiry rules (first set before GW19).
7. **Context** (`analysis/`): top-100 ownership and captaincy (effective ownership), price-change forecasts from transfer volumes, yellow-card ban risk.

Every run writes a `run_id`, model versions, inputs hash and all projections to `gold.predictions` before the deadline. That table is what the learning loop grades.

## How it gets smarter every week

It learns by grading its own logged predictions after every gameweek and changing only what the evidence supports. Six mechanisms, from simplest to most advanced:

1. **Prediction log and scorecard.** After each gameweek, join `gold.predictions` to actual points. Track per component and per position:
   - mean absolute error of points, minutes and goals
   - calibration of probabilities (Brier score for clean sheets, P60 and goal involvements; when it says 30%, does it happen about 30% of the time?)
   - decision quality: points from recommended transfers and captain vs the alternatives at the time
2. **Parameter tuning.** The model's knobs (season vs recent weighting, home factor, bonus scale, defensive-contribution rate, shrinkage) are re-fitted with Optuna on a rolling 6–8 gameweek window, optimising out-of-sample error. A new value is kept only if it beats the old one on held-out weeks.
3. **Machine-learning model.** Every graded player-gameweek becomes a training row (features: xG/xA rates, minutes history, team and opponent ratings, home/away, set pieces, price, ownership, form). Train LightGBM to predict points and minutes; it gets better as rows pile up (about 300 new rows a week).
4. **Ensemble with learned weights.** Final projection = weighted blend of the rules model, the ML model, FPL's `ep_next` and FPL Joe's market numbers. Weights are re-learned each week from which source has been most accurate recently.
5. **News intelligence with Claude.** A Claude Code skill reads press conferences and team-news pages and turns them into structured fields (player, status, minutes expectation, confidence, source link). Those adjust availability, and their accuracy is graded too, so trust in each news source is learned.
6. **Decision memory.** A `decisions` table records what was recommended, what you actually did, and the outcome. Monthly, Claude summarises patterns (for example "captaining against the top-100 template cost 6 points over 4 weeks") and proposes rule changes for you to approve.

**Guardrails on learning:** no change ships without a backtest; keep the last 5 model versions; roll back automatically if error rises two weeks running; early in a season, lean on last season's parameters as priors.

## Claude Code in VS Code

Claude Code runs inside VS Code through its extension and works from a `CLAUDE.md` in the repo root, so the project rules travel with the code.

**Setup**

1. Install the Claude Code extension in VS Code and sign in; open the repo folder.
2. Create the repo, then run `/init` so Claude Code drafts `CLAUDE.md`; replace it with the contents below.
3. Add a Python virtual environment with `uv`, plus `pytest` and `ruff`, so Claude Code can run tests and lint after each change.

**`CLAUDE.md` should state**

- The goal and the medallion layout (bronze is append-only; silver and gold are rebuilt from it).
- The default team id (312597; any team id can be passed with `TEAM=<id>`), the FPL rules that matter (3 per club, sell price = purchase + half the rise, free transfers bank to 5, 5 yellows before a club's 19th game = 1-match ban, first chip set expires after GW19).
- Commands: `make ingest`, `make build`, `make project`, `make sim`, `make report`, `make grade`.
- Never make transfers or log in to FPL; never hard-code a player's numbers; every model change comes with a backtest.

**Custom slash commands** (`.claude/commands/`)

| Command | Does |
| --- | --- |
| `/fpl-week` | Ingest, build, project, simulate, and write this week's report: transfer paths, captain, XI, bench, chip call |
| `/fpl-grade` | After a gameweek: pull actuals, grade predictions, update the scorecard, propose re-tuning |
| `/fpl-news` | Read the latest press conferences and team news and update availability with source links |
| `/fpl-compare <player> <player>` | Side-by-side projections, distributions and fixtures |
| `/fpl-what-if` | Simulate a given set of transfers and captain against holding |

**Also worth adding**

- A **skill** for news extraction (instructions + a JSON schema for each player's status), so the output format never drifts.
- A **hook** that runs `pytest` after every file edit in `models/` or `optimise/`, so a broken model never reaches a report.
- **MCP:** a filesystem or DuckDB MCP server lets Claude Code query your tables directly when you ask questions in chat.
- **Scheduling:** Windows Task Scheduler or cron runs `make ingest` daily and `make grade` after the Monday games; you run `/fpl-week` yourself on deadline day.

## Repo structure

One Python package, with data outside version control and every layer in its own folder.

```text
fpl-intel/
├── CLAUDE.md
├── Makefile
├── pyproject.toml
├── .claude/
│   ├── commands/        # fpl-week.md, fpl-grade.md, fpl-news.md, ...
│   ├── skills/news-extract/
│   └── settings.json    # hooks: run pytest after model edits
├── config/
│   ├── team.yaml        # default team id (312597), risk appetite
│   └── params.yaml      # tuned parameters, versioned
├── data/                # git-ignored
│   ├── bronze/{source}/{gw}/{timestamp}.json
│   ├── silver/*.parquet
│   ├── gold/*.parquet
│   └── fpl.duckdb
├── src/fpl_intel/
│   ├── ingest/          # fpl_api.py, fpljoe.py, fbref.py, understat.py, news.py
│   ├── transform/       # bronze -> silver, silver -> gold features
│   ├── models/          # team_strength.py, player_points.py, ml_points.py, ensemble.py
│   ├── sim/             # montecarlo.py
│   ├── optimise/        # lineup.py, transfers.py, chips.py
│   ├── analysis/        # template.py, prices.py, cards.py
│   ├── learn/           # grade.py, tune.py, backtest.py
│   └── report/          # weekly_report.py, templates/
├── app/                 # streamlit dashboard
├── notebooks/           # exploration only, never imported
└── tests/
```

## Build phases

About seven weeks of evenings gets you a working, self-grading platform before the GW19 chip deadline; phase 4 is the one that makes it "get smarter". GW19 is a target date for this season (the first chip set expires after it), not a limit: the platform runs every gameweek before and after it.

&#91;embedded content: roadmap · 5 phases, each with its acceptance gate\]

Each phase ends at its gate: don't start the next phase until the test or measurement on the right passes. Week counts are estimates for part-time work.

## First prompts for Claude Code

Paste these into Claude Code in VS Code one at a time, and review each result before the next. Start each in plan mode (Shift+Tab) so you approve the plan first.

1. **Scaffold.** "Create a Python project called fpl-intel using uv, with the folder structure in this plan, a Makefile, pytest and ruff. Write CLAUDE.md with the goal, FPL rules and commands from this plan. Don't write any model code yet."
2. **Ingest.** "Build `ingest/fpl_api.py`: fetch bootstrap-static, fixtures, every player's element-summary, and the picks, transfers and history of the team id given (default 312597). Throttle to 2 requests a second with retries. Save raw JSON to `data/bronze/fpl/{gw}/{timestamp}/`. Add `make ingest` and a test with a recorded sample."
3. **Silver.** "Build bronze-to-silver transforms into Parquet and DuckDB: players, teams, fixtures, player\_gw (one row per player per match), team\_gw, my\_squad (with purchase and sell prices), prices\_daily. Validate with pandera and test row counts."
4. **Team ratings and projections.** "Implement `team_strength.py` and `player_points.py` exactly as the 'What the current model uses' table describes, each points component a separate tested function. Output projections for the next 6 GWs to `gold.projections` with a model version."
5. **Simulator.** "Implement `sim/montecarlo.py`: per fixture Poisson goals, goals and assists assigned by xG/xA share, minutes and yellow cards rolled, 5-card bans applied. Return per-player points distributions; seed-controlled and vectorised with NumPy."
6. **Optimisers.** "Implement integer-programming lineup and multi-week transfer planning with PuLP: budget with sell prices, 3 per club, free transfers banking to 5, hits at -4. Return the top 5 transfer paths with expected points and P10/P90."
7. **Report.** "Create the `/fpl-week` slash command and a Markdown report: squad status, top transfer paths, captain table (mean, haul %, blank %), XI and bench order, Free Hit gain by GW, top-100 ownership for my players."
8. **Learning loop.** "Log every projection to `gold.predictions` with run\_id before the deadline. Build `/fpl-grade`: join to actual points, compute MAE by component and Brier scores, then tune `params.yaml` with Optuna on a rolling 6-GW window, keeping a change only if it wins on held-out weeks."

## Risks and guardrails

The biggest risk is a model that looks clever but has only been tested on 12 gameweeks of one season; small samples and luck dominate FPL.

| Risk | Guardrail |
| --- | --- |
| Overfitting to a few weeks | Tune only on rolling windows with held-out weeks; cap how far a parameter can move per week; keep last season's values as priors |
| Mistaking luck for skill | Judge the model on calibration and error over 6+ GWs, never on one week's rank |
| Site terms and blocking | Throttle requests, cache everything, respect robots.txt and each site's terms; personal use only, no redistribution |
| Source goes down (Understat this week) | Every external source is optional; the core model runs on the FPL API alone |
| FPL API changes shape | Pydantic schemas fail loudly at ingest; bronze keeps the raw response so you can re-parse |
| LLM invents news or numbers | The news skill must return a source link per claim; numbers come only from code and tables |
| Automation touching your account | No login, no transfers: the platform recommends, you act in the app |
| Rule changes between seasons | Rules live in `config/rules.yaml` and `CLAUDE.md`, checked at the start of each season |

## Agent roster and models

Use Opus where judgement and maths matter, Sonnet for most coding, and Haiku for routine scheduled jobs; that gets most of the quality for a fraction of an all-Opus cost.

| Agent | Job | Model | Why |
| --- | --- | --- | --- |
| `tech-lead` | Plans each phase, writes contracts and task specs, delegates, reviews diffs, merges | `opus` | Planning and review are where mistakes are most expensive |
| `quant-researcher` | Team ratings, projections, simulator, optimisers, backtests, new model experiments | `opus` | Statistical modelling and integer programming need the strongest reasoning |
| `backend-engineer` | Ingestion, bronze/silver/gold transforms, DuckDB, APIs, tests | `sonnet` | High volume of well-specified code; strong and much cheaper |
| `frontend-engineer` | Dashboard and weekly report | `sonnet` | UI work is well-specified against the data contracts |
| `qa-reviewer` | Reads every diff, runs tests and backtests, blocks merges that fail | `sonnet` | A second pair of eyes that didn't write the code |
| `data-scout` | Tries new data sources each week, checks they load and add signal | `sonnet` | Exploratory scraping and parsing |
| `ops-runner` | Scheduled jobs: ingest, grade, simulate, write the report | `haiku` | Runs fixed commands; cheapest and fast |

- **Fable** (the Mythos-tier model) is the most capable and the most expensive. Keep it for an occasional deep review, for example a monthly audit of the model, not day-to-day work.
- Set `effort: high` on `tech-lead` and `quant-researcher`, and leave the rest at the default.
- Set `maxTurns` on every agent (for example 40) so a stuck agent stops instead of burning tokens.
- For heavy weekly use, a Claude Max subscription is usually cheaper than paying per token through the API; check current plans on claude.ai before choosing.

## Step by step: from this chat to VS Code

About an hour of setup, then the agents take over phase by phase.

1. **Install the tools.** VS Code, Git, Python 3.12, `uv`, and the Claude Code extension for VS Code; sign in with your Claude account. Check the terminal: `claude --version` should answer.
2. **Create the repo.** Make a private GitHub repo called `fpl-intel`, clone it, and open the folder in VS Code.
3. **Bring the plan in.** Export this doc as Markdown (the doc's export menu) and save it as `docs/PLAN.md` in the repo.
4. **Bootstrap with one prompt.** In the VS Code terminal run `claude`, switch to plan mode (Shift+Tab), and paste:

```text
Read docs/PLAN.md. Set up this repo for an autonomous multi-agent build:
1. CLAUDE.md with the goal, medallion rules, FPL rules, commands and guardrails from the plan.
2. .claude/agents/ with tech-lead, quant-researcher, backend-engineer, frontend-engineer,
   qa-reviewer, data-scout and ops-runner, using the models in the 'Agent roster and models'
   table, maxTurns 40, isolation: worktree for the three that write code, and a tight
   description for each. tech-lead may only delegate to these agents and never edits source.
3. .claude/settings.json: allow uv, make, pytest, ruff, git status/diff/add/commit/worktree/merge;
   deny git push, reading .env, rm -rf; a PostToolUse hook that runs `make test-fast || exit 2`
   after Edit or Write.
4. .claude/commands/: fpl-week, fpl-grade, fpl-news, fpl-experiment, fpl-what-if.
5. The folder structure and Makefile from 'Repo structure'. No model code yet.
Show me the plan first.
```

5. **Review and approve** the plan, let it write the files, then commit: `git add -A && git commit -m "bootstrap agents"`.
6. **Start the tech lead.** Exit, then run `claude --agent tech-lead` and say: *"Start phase 1 of docs/PLAN.md. Write the task file and contracts, delegate, review, and stop at the phase 1 gate."*
7. **Check each gate yourself.** Read `docs/progress.md` and the diff, run `make test`, merge, push to GitHub, then tell it to start the next phase. Phases 1–5 take about seven weeks of evenings.
8. **Validate against this chat.** At the phase 2 gate, ask the lead to reproduce this week's GW13 numbers (GW13 is the reference week because its inputs are recorded; the platform itself runs every GW) (for example Haaland, Tavernier and Jacquet averages); within about 5% means the model was rebuilt correctly.

## Running on its own

Once phase 4 passes, a weekly schedule runs every job without you; you only read the report and approve model changes.

**Weekly schedule** (times are for a Saturday-to-Monday gameweek; shift for midweek rounds)

| When | Job | Agent | Output |
| --- | --- | --- | --- |
| Daily 07:00 | Ingest FPL API, prices, flags; snapshot to bronze | `ops-runner` | Fresh silver tables |
| Tuesday 08:00 | Grade last gameweek's predictions; update the scorecard | `ops-runner` | `docs/scorecard.md` |
| Tuesday 09:00 | Run 2–3 model experiments as challengers on a branch | `quant-researcher` | Backtest results per challenger |
| Wednesday 09:00 | Test one new data source (for example Understat, bookmaker odds, lineup leaks) | `data-scout` | Pass/fail note and a feature, if it adds signal |
| Wednesday 12:00 | Review challengers; open a pull request only for those that beat the champion | `qa-reviewer` | Pull request with the evidence |
| Deadline day, 6 hours before | News sweep, full simulation, transfer paths, captain, lineup, chips | `ops-runner` + `/fpl-news`, `/fpl-week` | Weekly report and phone notification |
| Deadline day, 2 hours before | Re-run with the latest flags and prices | `ops-runner` | Final report |

**How to schedule it**

- **Cloud (recommended, works with your PC off):** push the repo to GitHub, then create Claude scheduled tasks that open the repo in the cloud and run each job, for example "Run /fpl-grade, commit the scorecard and open a PR". I can set these up from this chat once the repo exists.
- **Local:** Windows Task Scheduler or cron runs headless Claude Code, for example `claude -p "Run /fpl-week and save the report" --permission-mode acceptEdits`. Only runs while your PC is on.

**How it keeps improving: champion and challenger**

1. The live model is the *champion*. Every change is a *challenger*: a new parameter value, feature, data source or model type.
2. Each challenger is backtested on the last 6–8 gameweeks it has never seen, plus the season so far.
3. A challenger replaces the champion only if it wins on points error, calibration and decision quality, by more than noise (for example a paired bootstrap at 90%).
4. It arrives as a pull request with the evidence; you approve the merge. Nothing changes the live model silently.
5. A monthly Fable-run audit reviews the scorecard and the decision log and proposes the next experiments.

**The platform**

- **v1, phase 3:** a Streamlit dashboard. It's fast to build in Python and runs locally with `make app`.
- **v2, phase 5:** a nicer web app (Next.js and Tailwind, reading from a small FastAPI over DuckDB) with pages for this week's plan, player explorer, simulations, scorecard and experiment history. Deploy it privately, or keep it local.

**Guardrails for autonomy**

- It never logs in to FPL or makes transfers; it recommends and notifies you.
- `git push` is denied for agents; scheduled cloud runs open pull requests instead of pushing to main.
- Every agent has `maxTurns`; a weekly cost check flags runs that grow unusually large.
- If the scorecard worsens two weeks running, the champion rolls back to the previous version automatically.
