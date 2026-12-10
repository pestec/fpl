# fpl-intel: product direction (public platform)

- Date: 2026-12-10 · Author: tech-lead, from the owner's direction of 2026-12-10
- Status: **direction set by the owner; the decisions in §9 are open.** This document replaces "a weekly
  run for one team" as the goal. `docs/PLAN.md` and `docs/phases.md` follow it.
- Competitor and terms research (data-scout) is in progress and will be folded into §4 and §8.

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
_To be filled from data-scout's review (fplcopilot.com in depth; FPL Review, Fantasy Football Hub,
LiveFPL, Fantasy Football Fix and others): features, pricing, model claims, weaknesses, and the gaps
we can win on._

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

## 6. What changes in the build (summary; details in `docs/phases.md`)
- **Phase 3 (in progress) is still valid.** It becomes the **decision engine**: lineup, captain,
  transfer IP, top paths, chips, what-if and analysis, all callable per team id as a library function
  (`recommend(team_id, gw, mode)`). The Markdown report stays as a developer and QA tool.
- **The web app moves from phase 5 to phase 4.** This reverses the 2026-12-03 "build waits for phase 5"
  and "localhost only" decisions.
- **Prediction logging and the public track record come with the MVP.** Tuning and ML follow.
- **Accounts, mini-league and rival tools, notifications and monetisation come last.** They are gated
  on the terms review (§8).

## 7. Non-goals (for now)
- Automatic transfers or any FPL account action.
- Live in-game scoring (maybe later).
- Paid tiers before the terms review and a lawyer's sign-off.
- Data sources other than the FPL API until they beat the champion in a backtest (they stay optional).

## 8. Risks
1. **FPL terms of use.** A public (and later commercial) service built on the FPL API may conflict
   with FPL or Premier League terms and trademarks. data-scout is collecting the clauses, and **a lawyer
   should confirm before a public launch**. We use a "not affiliated with the Premier League or FPL"
   notice like other third-party sites.
2. **Rate limits and blocking.** On-demand per-team fetches multiply requests. Mitigations: caching,
   queueing, a global throttle, and the option to compute from the user's picks submitted in the browser.
3. **Privacy (UK/EU GDPR).** Team ids link to named managers. Store as little as possible, set
   retention limits, publish a privacy notice and honour deletion.
4. **Compute and cost.** Per-team IP solves scale with users. Mitigations: cache, a fast path, async
   jobs, and shared work across identical squads.
5. **Model accountability.** Public recommendations raise the stakes. That is why the track record,
   calibration and champion/challenger process are visible features, not internal ones.

## 9. Decisions needed from the owner
1. **Hosting:** where and what budget (for example a small VPS vs a managed platform), and the domain.
2. **Launch gate:** private beta (invite or friends) before public? Recommended: yes, with the trust
   page live.
3. **Free vs paid:** free at launch? Recommended: free until the terms review is done.
4. **Accounts:** none for the MVP (team id only)? Recommended: yes, none.
5. **Horizon and defaults for users:** 6 GWs, balanced risk, FT banking on. Is that OK?
6. **Order of work:** finish phase 3 (engine) before starting the web MVP, or start the web MVP in
   parallel on the existing designs? Recommended: in parallel from T6, since the designs and API plan
   already exist.
7. **Previous decisions this overrides:** localhost-only (Q-N7), "no v2 build before phase 5" (Q-N1),
   M1 (yes: the platform fetches a team on demand), M2 (only teams users request, cached).
8. **CLAUDE.md edits** in the appendix: approve and apply (tech-lead cannot edit CLAUDE.md).

## Appendix: proposed CLAUDE.md edits (not applied)
- **Goal:** replace "for team 312597" with "for any FPL manager who enters a team id (public web
  platform; 312597 is the default and test team)".
- **Scope:** replace "v1 scope: team 312597 only, GW by GW, from ingestion to a recommendation report"
  with "v1: engine + public web MVP (verdict, transfers, XI, captain, chips, what-if, track record)".
- **Guardrails, scraping:** "personal use only" becomes "public, non-commercial until the terms review
  is signed off; a 'not affiliated' notice on every page".
- **Guardrails, new privacy line:** "store the minimum per-team data, with retention limits and
  deletion on request; never store FPL credentials (we never ask for them)".
- **FPL rules:** "5 yellow cards before a club's 19th game" becomes "5 yellow cards up to and including
  a club's 19th league game".
- **Layout:** add `src/fpl_intel/api/` (FastAPI) and `web/` (Next.js), per `docs/design/migration-plan.md`.
