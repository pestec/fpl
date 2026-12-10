# Competitor research: fplcopilot.com and alternatives

All pages accessed 2026-12-10 (read-only; no logins, no forms). "Page summary" = a fetch tool summarised the page, so wording is paraphrase unless in quotes. The vendor's own claims are marked [vendor claim] and are unverified.

## 1. fplcopilot.com in depth

robots.txt ([link](https://fplcopilot.com/robots.txt)): allows `/`, disallows /api/, /profile/, /checkout/, /admin/, /login, /signup etc. Sitemap lists 129 URLs ([sitemap](https://fplcopilot.com/sitemap.xml)).

### Input
- Only an FPL Team ID: user pastes the Gameweek History URL and the tool extracts the number after `/entry/` ([home](https://fplcopilot.com/)). Page says the ID is public. Before GW1, Rate My Team also accepts a screenshot of 15 players ([rate-my-team](https://fplcopilot.com/rate-my-team)).
- Connecting an FPL account is optional; the terms say squad sync and "Autopilot" store the user's FPL login, encrypted at rest ([terms](https://fplcopilot.com/terms), sections 2/2a).

### Pages / features (from nav + sitemap)
| Page | What it does (source) |
|---|---|
| `/` and `/solver` | "Suggest Transfers": runs an optimiser over a squad loaded by Team ID. Shows GW, bank, free transfers, XI with xPts, C/V. Options: "2 Paths", horizon selector (8 GW free, 10 GW Pro), Advanced Settings, lock/ban players or clubs. Hit (-4) only if extra points exceed cost ([solver](https://fplcopilot.com/solver), [home](https://fplcopilot.com/)). |
| `/expected-points` | Free xPts table for every player, 10 GW ahead ([home](https://fplcopilot.com/)). |
| `/copilot`, `/ai` | Chat assistant ("Who should I captain?", "Rate my team", "Best picks under £7m"); also offered inside ChatGPT and Claude ([copilot](https://fplcopilot.com/copilot), [blog](https://fplcopilot.com/blog/ai-assistant-for-fpl)). |
| `/chip-strategies` | Chip timing guidance (page not read in detail). |
| `/rate-my-team` | "Copilot Score" 0-100: your squad vs best squad your budget could buy over next 5 GWs, nearer GWs weighted more; XI xPts, captain, bench order; short written take; free, unlimited, no sign-up. Pro adds "players that would raise your score" ([rate-my-team](https://fplcopilot.com/rate-my-team)). |
| `/minileagues` | Mini-league section; Product Hunt lists "mini-league win odds" ([PH](https://www.producthunt.com/products/fpl-copilot/reviews)). |
| `/price-changes` | Free price predictor; lists refresh every 5 min; uses "FPL's own progress figure" (>=100% = rise); calls itself "a guide, not a guarantee"; no hit rate published ([page](https://fplcopilot.com/price-changes)). |
| `/fdr`, `/tools/compare`, `/defcon`, `/penalty-takers/*`, `/predicted-lineups/*` | Fixture ticker, player compare, DEFCON stats, penalty takers and predicted lineups per club (sitemap). |
| Autopilot | "Manage your FPL team on autopilot" (PH tagline). Terms: "By enabling Autopilot you authorise FPL Copilot to act on your FPL account for those actions." ([terms](https://fplcopilot.com/terms)). |
| Blog | ~70 SEO-style posts (weekly GW tips, chip guides, "best planner"), including per-GW "transfers/captain/chips/team" posts (sitemap). |

### Model / data claims [vendor claims]
- Per-component xPts model: goals (xG, opponent strength, home/away), assists (xA, set pieces), clean sheets, saves/bonus, and projected minutes multiplying everything. "The breakdown adds up to their total, point by point." Minutes use team news and press reports, updated through the week ([model post](https://fplcopilot.com/blog/fpl-expected-points-model)).
- Evaluation: replay of historical seasons with knowledge frozen per GW; "beat the previous model on 18 of 20 evaluation sets"; "on average ahead of" bookmaker-implied expectations. No MAE, calibration, per-set numbers or definition of the 20 sets is published (same post; also [about](https://fplcopilot.com/about)). Founder: engineer "Spiros", model grew from a 2023 NTUA diploma thesis (about page).
- Horizon: projections 10 GW ahead, "update several times a week". Solver 8 GW free / 10 GW Pro (post says "up to ten", solver page says 8, home shows "8 GW": inconsistent).
- Chat: says answers come from "the same optimiser and current data" rather than a generic chatbot; underlying LLM not named ([blog](https://fplcopilot.com/blog/ai-assistant-for-fpl)).

### Pricing / sign-in
- Free: one planner run per GW, unlimited Rate My Team, xPts table, fixture ticker. Pro: unlimited runs, 10-GW horizon, "players that would raise your score", unlimited chat ([home](https://fplcopilot.com/), [rate-my-team](https://fplcopilot.com/rate-my-team)).
- Price of Pro is not stated on any page I fetched (/pricing returned 404). Terms: monthly or yearly via Stripe, free trial auto-converts, season money-back guarantee until end of 2026/27 ([terms s.5](https://fplcopilot.com/terms)).
- Chat allowance is described inconsistently: "free with no message limit" (home) vs "a free message allowance" and "Pro makes the chat unlimited" (blog FAQ).
- Sign-in: core free tools need none; checkout, profile, Autopilot need an account.

### Explanation style
- Chat is the explanation layer ("explains its picks so users can make their own call"). Per-player xPts breakdown is claimed in the blog; I could not verify how it is shown in the UI. Rate My Team gives a short written take.

### Speed / mobile
- Could not measure: fetch tool sees static HTML only. No mobile app found (web only, plus ChatGPT/Claude integrations). Treat UX as unknown.

### Visible weaknesses (evidence-based)
1. Accuracy evidence is self-reported and unquantified (18/20 sets, "ahead of bookmakers", no error metrics, no live track record). Source: model post above.
2. Inconsistent public statements (horizon 8 vs 10, chat limits free vs allowance).
3. Gated core: one solver run per GW for free; price of Pro hidden.
4. Autopilot and squad sync require storing FPL credentials, a trust and terms risk (see fpl-terms.md: PL terms para 27 and 28(d)).
5. Terms disclaim accuracy: "may contain errors, inaccuracies, or be out of date" ([terms s.6](https://fplcopilot.com/terms)).
6. Marketing comparisons are self-serving (e.g. says the official Companion gives "no predicted points").
7. Public user feedback: I found NONE. Product Hunt page shows no reviews, 1 follower ([PH](https://www.producthunt.com/products/fpl-copilot/reviews)); web searches found no Reddit/X threads (search tool does not index Reddit well, so this is absence of evidence, not evidence of absence). Needs a manual look at r/FantasyPL and X by the owner.
8. It is also the projections supplier for fpl.team ("expected points and expected minutes come from FPL Copilot", [fpl.team/pricing](https://fpl.team/pricing/)), so it has some distribution beyond its own site.

## 2. Alternatives (short)
| Tool | What it offers | Price (as seen) | Notes / source |
|---|---|---|---|
| Official FPL Companion (Microsoft Copilot) | Q&A in FPL site/app; compares targets using FPL data, knows your team/budget | Not stated; needs FPL login | "not an autopilot", "won't provide predicted points" ([PL](https://www.premierleague.com/en/news/4685134/how-the-fantasy-premier-league-companion-can-help-you-in-202627)) |
| FPL Review | Projections from bookmaker odds with editable xMins, planner, multi-period solver, sensitivity analysis, chip timing; free planner page | Not found | ([docs](https://docs.fplreview.com/getting-started/about-fplreview/), [free planner](https://fplreview.com/free-planner)). Its main site was not readable by the fetch tool. |
| Fantasy Football Hub | AI Team Rating (free, email), AI Transfers (paid Starter), Opta stats, predictions, live mode, price changes | Tier prices not on page; Trustpilot 4.5 from 1,312 reviews | ([FFH](https://www.fantasyfootballhub.co.uk/), [Trustpilot](https://www.trustpilot.com/review/fantasyfootballhub.co.uk)). Complaints: "Following ai transfers alone is not good", "Some transfers don't make sense and cost me points", refunds. |
| Fantasy Football Fix (FPL Fix) | AI transfer recs, Assistant Manager, future planner, rotation planner, projections, ChatFPL (credit-capped), browser extension | Premium £6.95 (£3.48/mo yearly); Premium Plus £7.95; Lifetime £295; £1 30-day trial | ([premium](https://www.fantasyfootballfix.com/premium/), [Trustpilot](https://nz.trustpilot.com/review/www.fantasyfootballfix.com) 4.4 / 155). Main complaint billing, not accuracy. |
| Fantasy Football Scout | Planner, RMT projections, Rate My Team, Opta stats, tickers, LiveFPL bundle | Chief Scout £10/mo, £50/yr, £27.99 rest-of-season; Mega £77.99 | ([pricing](https://www.fantasyfootballscout.co.uk/pricing)) Trustpilot 3.9 / 143. |
| LiveFPL | Live rank, bonus/autosub, price predictions, draft planner | Free with ads (per search snippets) | Fetch could not read the page; low confidence ([search](https://www.fantasyfootballscout.co.uk/2022/06/19/draft-your-2022-23-fpl-team-with-livefpls-price-predictions?hc_page=2)). |
| fpl.team | Transfer planner, predicted lineups, AI assistant | £2.49 / £4.99 per month; 7-day trial | ([pricing](https://fpl.team/pricing/)). Trustpilot 3.7 from 1 review (search snippet). |
| FPL Form, FPL Dave, PlanFPL, The AI Gaffer | FPL Dave free (projections blended with odds, planner); others not assessed | n/a | via [fplcopilot best-tools post](https://fplcopilot.com/blog/best-fpl-tools-2026-27) (vendor-written, not verified); [AlternativeTo](https://alternativeto.net/software/the-ai-gaffer/about) |

Not assessed (could not fetch usable content): FPL Form, Fantasy Football Fix "AI" internals, FPL Review pricing.

## 3. Feature -> fplcopilot / others / gap
| Feature | fplcopilot | Others | Gap we could win on |
|---|---|---|---|
| Hold vs transfer verdict | Solver output; hit logic stated | FFHub/Fix: AI transfers (paid) | Explicit HOLD verdict with expected-points delta and probability the move beats holding |
| Transfer suggestions | 8 GW (10 Pro), 1 free run/GW | FPL Review multi-period solver, Fix planner | Unlimited free runs; show top-N alternatives with ranges |
| Lineup / bench | XI with xPts, C/V | most | Probabilistic starts (minutes risk), bench-order EV |
| Captain | In solver and chat | FFScout RMT, Hub | Captain pick with P(top scorer) and effective-ownership view |
| Chips | `/chip-strategies`, blog | FPL Review chip timing | Chip call with GW19 expiry awareness and break-even stated |
| Explanations | Chat + per-component xPts (claimed) | Hub/Fix chat (credit-capped) | Deterministic "why" panel from the model, no LLM needed for core |
| Accuracy evidence | "18 of 20", no numbers | None found publicly | Public live track record: MAE, calibration, decision grading each GW |
| Uncertainty | Point estimates | FPL Review sensitivity (paid) | Intervals, scenario sims, risk appetite |
| Rate my team | Free, 0-100 score | FFScout, Hub free | Score tied to realised outcomes, back-tested |
| Price changes | Free, FPL progress figure | LiveFPL, Fix, FFScout | Logged hit-rate for predictions |
| Credentials | Optional login for autopilot | Companion needs FPL login | Team-ID-only, never ask for credentials |
| Mobile | Not found | Hub/Fix/FFScout apps | PWA-quality responsive UI |

## 4. Ten concrete ways to be clearly better
1. Public track record: publish every pre-deadline prediction and grade it (MAE, bias, calibration) on a page per GW. Competitors publish none.
2. Calibration plots and prediction intervals for xPts, minutes and captain outcomes, not just point estimates.
3. Explicit HOLD recommendation with "expected gain vs holding", probability of beating holding, and the break-even for a -4.
4. Show uncertainty-aware alternatives (top 3 plans with ranges) instead of one "answer"; risk-appetite toggle.
5. Multi-week planning with rolled free transfers (bank to 5), price rises, and chip windows (first set expires after GW19) in one plan.
6. Reproducible "why" panels: per-component xPts (goals, assists, CS, bonus, minutes) and fixture drivers, generated by code, not an LLM.
7. Speed: precomputed projections per GW so any Team ID returns in seconds; no queue or per-GW run cap.
8. Free core with no credential ask: Team ID only, no login, no Autopilot (the human clicks). Strong trust and terms advantage.
9. Honest "what would change my mind" triggers: late team news, injury flags, price locks, with re-run alerts before the deadline.
10. Decision-quality benchmarks vs baselines (hold, template/ownership, naive form) shown for each GW, plus a champion/challenger changelog so users see model versions and why they changed.
