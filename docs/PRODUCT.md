# fpl-intel: product direction (public platform)

- Date: 2026-12-10 · Author: tech-lead, from the owner's direction of 2026-12-10
- Status: **direction set by the owner; the decisions in §9 are open.** This document replaces "a weekly
  run for one team" as the goal. `docs/PLAN.md` and `docs/phases.md` follow it.
- Competitor and terms research (data-scout, 2026-12-10) is folded into §4 and §8; full notes in `docs/research/market/`.

## 1. What we are building
A public web platform where **any FPL manager enters their team id** and, within seconds, gets an
evidence-based answer to the three questions they face every gameweek:
1. **Transfer or hold?** Is a transfer worth it this week, given free transfers, banking and hits,
   over the next 1–6 GWs?
2. **Which transfers?** The best moves (1 FT, 2 FT, a −4), each with its expected gain over holding,
   its risk, and the reasoning.
3. **Which XI?** The best starting eleven, bench order, captain and vice, plus chip timing.

Benchmark: **fplcopilot.com**. The bar is "similar, but much better".

**What stays fixed:**
- **It recommends; the manager clicks.** No FPL login and no account actions, ever. We read only
  public data.
- **Every number traces to stored data, a model version and a run.** Nothing comes from an LLM's memory.

## 2. Users and core flow
- **User:** any FPL manager, on mobile or desktop, from casual to top-10k chasers. MVP needs no sign-up:
  a team id is enough. Accounts come later (§7).
- **Flow:** enter a team id (or search by manager name later) → we fetch the public team (picks, bank,
  transfers, chips) → the **verdict page**:
  - **Headline:** "Hold" or "Make N transfer(s)", the expected points gained over the horizon, the
    probability that it beats holding, the hit cost, and the free transfers after the move.
  - **Best XI:** bench order, captain (safe / balanced / bold), and each player's expected points and range.
  - **Top alternatives:** hold, best 1-FT, best 2-FT, best with a hit, each with the moves, sell and buy
    prices, and the gain.
  - **Why:** the drivers of each move (fixtures, minutes risk, form vs underlying xG/xA, price, injury
    news with a source link).
  - **Chips:** the value by GW, a "use or lose by GW19" warning, and a recommended GW.
- **Sandbox:** try your own transfers and captain and see the effect against holding at once (the
  what-if engine).
- **Plan ahead:** a 6-GW path with FT banking, and alternative paths.
- **Trust page:** our public track record. Predicted vs actual, calibration and decision quality every GW.

## 3. What makes it "much better" (hypotheses until §4 research confirms)
1. **Honest probabilities.** Every recommendation shows its uncertainty (P10/P90, beats-hold %), not
   one point estimate. Common random numbers make the comparisons fair.
2. **True multi-week optimisation.** An integer program over 6 GWs that handles FT banking to 5, hits,
   sell prices and 3 per club, rather than one-week greedy swaps.
3. **"Hold" is a first-class answer.** We say when a move isn't worth it, and by how much.
4. **Transparent track record.** We publish our own calibration and error every GW, and the model only
   changes on held-out evidence (champion/challenger). Few competitors show this.
5. **Explanations.** We give the reason for each move, not just the move.
6. **Risk modes.** Safe, balanced or bold for captain and transfers, plus a rank-aware mode later
   (template vs differential, using effective ownership).
7. **Speed and mobile-first UX.** The verdict appears within seconds of entering a team id.

## 4. Competitive landscape
Source: `docs/research/market/competitors-2026-12-10.md` (data-scout, 2026-12-10). Every claim there has
a link. Vendor claims are marked as such.
- **fplcopilot.com:**
  - Team ID only.
  - Free tier: solver (1 run per GW), xPts table, Rate My Team (0–100), FDR, price changes, compare,
    predicted line-ups.
  - Pro: unlimited runs, a 10-GW horizon, "players that would raise your score"; price not visible.
  - Model: per-component xPts. Accuracy evidence is vendor-stated only ("beat the previous model on 18
    of 20 evaluation sets"), with **no published error, calibration or live track record**.
  - "Autopilot" acts on the user's FPL account with stored credentials: a trust and terms risk.
  - Its pages contradict each other on horizon (8 vs 10 GW).
- **Others:**
  - FPL Review: odds-based projections and a multi-period solver.
  - Fantasy Football Hub: Trustpilot 4.5 from 1.3k reviews; some complaints that AI transfers alone are
    not good.
  - Fantasy Football Fix: £6.95–7.95 a month.
  - Fantasy Football Scout: £10 a month or £50 a year.
  - fpl.team: resells fplcopilot projections.
  - Official FPL Companion: no predicted points.
- **Gaps we can win on (the research's 10 points, adopted as product requirements):**
  1. **Public graded track record** every GW (error, bias, calibration); competitors publish none.
  2. **Intervals and calibration plots** for xPts, minutes and captain outcomes.
  3. **Explicit HOLD verdict** with gain vs holding, P(beats hold) and the −4 break-even.
  4. **Top-3 plans with ranges** and a risk-appetite toggle, not one answer.
  5. **Multi-week planning** with FT banking to 5, price effects and chip windows (GW19 expiry).
  6. **Reproducible "why" panels** from code (per-component xPts and fixture drivers), not an LLM.
  7. **Speed:** precomputed shared projections; any Team ID in seconds; no run caps on the core.
  8. **Team ID only, never credentials, no autopilot:** a trust and terms advantage.
  9. **"What would change my mind" triggers:** team news, flags, price locks, re-run alerts.
  10. **Decision-quality benchmarks vs baselines** (hold, template, naive form) and a public model changelog.
- **Not yet verified:** user sentiment on Reddit and X (the search tool indexes them poorly), LiveFPL
  and FPL Review pricing, FPL Form.

## 5. Architecture changes
The engine we have built stays (bronze/silver/gold, projections, sims, optimisers). What changes is
how and when it runs:

| | Before (personal tool) | Now (public platform) |
|---|---|---|
| Shared data (bootstrap, fixtures, player histories) | `make ingest` by hand | **Scheduled** ingest (daily plus pre-deadline), throttled, cached |
| Projections + player sims | `make sim` by hand | **One shared projection run per GW**, refreshed on news and price changes, used by every user |
| Per-team data | Bronze per configured team | **Fetched on demand** when a user enters a team id (about 4 requests), cached per team per GW |
| Decision (transfers, XI, chips) | Batch decision run | **On-demand decision service.** Fast path (XI, captain, 1-GW transfers) in under 2–3 s; full 6-GW plan and sims as an async job (target under 30 s) with a cache keyed on (squad hash, bank, FT, projection run_id) |
| Front end | Markdown report + Streamlit (local) | **Public web app** (Next.js + FastAPI, designs in `docs/design/`), hosted, mobile-first |
| Storage | Local Parquet + DuckDB | Parquet/DuckDB for shared tables (read-only in the API) + a small DB for job state, cache and (later) accounts |

**Non-functional targets (proposed):**
- **Latency:** verdict first paint ≤ 3 s at p95; full plan ≤ 30 s.
- **Upstream load:** we never call FPL more than about 2 req/s in total, so per-team fetches are cached
  and queued.
- **Cost:** shared compute once per refresh; per-team compute is the IP solve (8–27 s at 700 players
  × 6 GWs today), so the fast path must not run the full IP synchronously.
- **Availability:** degrade to "last projection run" with a freshness label if FPL or a refresh fails.

## 6. What changes in the build (summary; details in `docs/phases.md`, order in `docs/tasks/roadmap.md`)
- **Local first, Azure later** (owner, Q-S7): the whole platform (engine, API, web, accounts, saved
  plans) is built and run locally, cloud-ready. Move to Azure (UK South, £30/month, domain TBD) only
  when phases 3–5 pass. Open beta starts after the move.
- **Phase 3** is the decision engine, with **3/6/9-GW plans** (ADR 0003) and both chip sets.
- **Phase 4** (local platform: API, web front end, optional accounts with saved plans, prediction
  logging and grading) **starts now**, in parallel with phase 3.
- **Phase 5** is the **launch accuracy bar** (ADR 0005) and the research loop, also in parallel.
- **Phase 6** is the Azure move and open beta; **phase 7** continuous learning and paid next season.

## 7. Non-goals (for now)
- Automatic transfers or any FPL account action.
- Live in-game scoring (maybe later).
- Paid tiers this season. Paid subscriptions next season only after a lawyer's review (§8, roadmap track G).
- Data sources other than the FPL API until they beat the champion in a backtest (they stay optional).

## 8. Risks
1. **FPL terms of use.** Facts are in `docs/research/market/fpl-terms-2026-12-10.md`; they are not legal advice.
   - The 2026/27 FPL T&Cs para 28(d) bar players from "use automated systems to access the Game and
     extract information"; it is unclear whether this binds anonymous use of the public API.
   - 28(b) bars commercial exploitation of information obtained through the Game.
   - 29 says the Premier League owns the marks and "any Game data", and requires prior written consent.
   - 13 and 28(g) ban paid or subscription-gated mini-league entry.
   - The premierleague.com terms add database rights and a "no endorsement implied" rule.
   - No rate limit is published. `bootstrap-static` is cached (max-age 300).
   - Paid competitors (fplcopilot, Fantasy Football Fix, Fantasy Football Scout) operate with
     "not affiliated" notices, but that is not evidence of permission.
   - **Consequences for us:** stay free and non-commercial until a lawyer reviews 28(b), 28(d) and 29;
     don't use "FPL" or Premier League marks in the product name or logo without advice; never ask
     for credentials; keep a global throttle and cache; no paid mini-league features ever.
2. **Rate limits and blocking.** On-demand per-team fetches multiply requests. Mitigations: caching,
   queueing, a global throttle, and the option to compute from the user's picks submitted in the browser.
3. **Privacy (UK/EU GDPR).** Team ids link to named managers. Store as little as possible, set
   retention limits, publish a privacy notice and honour deletion.
4. **Compute and cost.** Per-team IP solves scale with users. Mitigations: cache, a fast path, async
   jobs, and shared work across identical squads.
5. **Model accountability.** Public recommendations raise the stakes. That is why the track record,
   calibration and champion/challenger process are visible features, not internal ones.

## 9. Owner decisions (answered 2026-12-10; Q-S3–Q-S9, ADRs 0003–0005)
1. **Hosting:** build and run locally first; then **Azure, UK South, £30/month** cap with a budget
   alert. **Domain: open** (no FPL or Premier League marks).
2. **Launch:** **open beta** for the rest of this season, after the Azure move, labelled "beta".
3. **Pricing:** **free** this season; **paid subscriptions next season**, after a lawyer's review.
4. **Accounts:** **optional** this season, to save transfer plans (ADR 0004). Team import needs no
   sign-up. Never FPL credentials.
5. **Defaults:** **3, 6 and 9-GW plans** for every user, balanced risk, FT banking to 5; the 6-GW plan
   gives the headline; hold rule −4 ⇒ ≥ +6 xPts and ≥ 65 % beats hold (ADR 0003).
6. **Order of work:** **front end starts now**; quant-researcher stays on the engine.
7. **Overridden:** localhost-only (Q-N7), "no web build before phase 5" (Q-N1). M1 yes, M2 only teams
   users request, M3 rename to `entry_gw`/`entry_squad`.
8. **Launch condition:** ADR 0005 accuracy bar on 4 locked GWs; the full learning loop continues after.
9. **Still open:** the domain; the terms-review decision (done, or risk accepted for a free
   non-commercial beta) before the move; the CLAUDE.md edits below.

## Appendix: proposed CLAUDE.md edits (re-drafted 2026-12-10, not applied; owner to approve)
1. **Goal**, replace the first paragraph with: "A platform that helps any FPL manager decide, each
   GW, whether to transfer or hold, which transfers, which XI, captain and chip. A user enters a team
   id; the platform returns 3, 6 and 9-GW plans. It logs every prediction before the deadline, grades
   it after the GW and changes the model only on evidence. 312597 is the default and test team.
   **The platform recommends; the human clicks.** No automatic transfers, ever."
2. **Scope**, replace "v1 scope: team 312597 only…" with: "This season: engine + web app built and run
   **locally**, then moved to **Azure (UK South, ≤ £30/month)** for a free **open beta** once the
   launch accuracy bar (ADR 0005) passes. Paid subscriptions next season only after a legal review."
3. **Stack**, add: "FastAPI (`src/fpl_intel/api/`), Next.js + Tailwind (`web/`), Azure later. Settings
   and secrets from environment variables; no Windows-only paths in API or web."
4. **Medallion rules**, add: "Per-team data is fetched only for team ids users request, cached per
   team per GW, through the global throttle. No crawling of other teams." Replace table names
   `my_entry_gw`/`my_squad` with `entry_gw`/`entry_squad` (after M3 merges).
5. **FPL rules**: "5 yellow cards before a club's 19th game" → "5 yellow cards up to and including a
   club's 19th league game". "First chip set expires after GW19" → add "; a second set is available
   from GW20".
6. **Guardrails, scraping**: "personal use only" → "free and non-commercial this season; 'beta' and
   'not affiliated' labels on every public page; no FPL or Premier League marks in the name or domain".
7. **Guardrails, new**: "Privacy (UK GDPR): optional accounts store an email, team ids and saved plans
   only; retention limit; deletion on request. Never ask for or store FPL credentials." and "No cloud
   resources, deployment, DNS or spend until the owner says to move."
8. **Layout**: add `src/fpl_intel/api/` and `web/`.
9. **Commands**: add `make scoreboard` (launch scoreboard, RB-004) once it merges.
