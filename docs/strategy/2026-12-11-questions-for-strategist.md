# Questions for fpl-strategist (2026-12-11)

- From: tech-lead, at the owner's request (2026-12-11).
- To: `fpl-strategist`.
- **The owner's instruction:**
  - Answer **every** question below. None may be skipped or deferred without an answer.
  - Use the competitors to understand what functionality must be built, but design it so it **wins
    customers**: better than the competitor version, not a copy.
- Where your protocol says "escalate to the user" (risk appetite, style), still give a firm
  recommendation and mark it `OWNER SIGN-OFF`.

## Inputs (read first)
- Competitors, with sources: `docs/research/market/competitors-2026-12-10.md` and `docs/PRODUCT.md` §4,
  including the "10 gaps we can win on".
- Terms facts: `docs/research/market/fpl-terms-2026-12-10.md`. Facts only; a lawyer decides before any
  paid launch.
- Decisions already made: `docs/decisions/0001`–`0005`, `docs/decisions/open-questions.md`,
  `docs/strategy/2026-12-10-owner-answers-for-tech-lead.md`.
- Current state:
  - `docs/progress.md` (top entries), `docs/tasks/phase-3.md` (T3c spec) and `docs/tasks/roadmap.md`.
  - Scoreboard result: champion GW6–14 passes 10/17 bar checks and fails calibration (starter bias
    +0.42, slope 0.81/0.53). See `docs/research/results/RB-004*`.
- If you need web research beyond the competitor file, cite a link for every claim. Treat vendor
  claims as claims.

## Answer format
- One section per question:
  - decision (one line);
  - options considered;
  - evidence (with links);
  - how it beats the competitors;
  - testable acceptance criteria;
  - `OWNER SIGN-OFF` yes/no.
- New ADRs in `docs/decisions/` where a decision is lasting.
- Write the answers to `docs/strategy/2026-12-11-strategist-answers.md`.
- Don't edit code, tests, config or `.claude/`.

## Questions

### S1. Hold rule: exact definition (blocks T3c)
- ADR 0003 says "a −4 needs ≥ +6 xPts over the plan's horizon and beats hold in ≥ 65 % of sims".
- The tech-lead's interpretation, in the T3c spec:
  - **(a)** the +6 is the gain over hold **after** the −4 is taken off;
  - **(b)** it scales per paid transfer (−8 needs +12, −12 needs +18);
  - **(c)** a free-transfer-only plan needs gain > 0 and has no beats-hold threshold.
- Confirm or correct each of (a), (b) and (c).
- Does the threshold change by horizon (3 vs 6 vs 9 GWs), or stay the same, as ADR 0003 says?
- How do competitors express hit break-evens? How should ours be shown so it wins trust (gap 3)?

### S2. Captain inside the plan-vs-hold comparison
- The sims can use the captain picked by the user's `risk_appetite` (safe/balanced/bold), or the
  max-xpts captain.
- Which captain do the hold baseline and each plan use when we compute gain and beats-hold %?
- Must both sides always use the same captain rule?
- Does the verdict change when the user toggles risk appetite?

### S3. The 9-GW plan
- Show it at launch with the "long range: least certain" label, hide it behind a toggle, or drop it
  until RB-003 shows it is useful?
- fplcopilot Pro sells a 10-GW horizon. How do we compete without claiming accuracy we can't show?
- How is a disagreement between the 3/6/9-GW verdicts shown?

### S4. Chips
- Q-P3-2 (owner, 2026-12-10): chips are valued separately and never stacked inside a transfer plan.
  Is that still right for launch, given FPL Review's multi-period solver and chip planners?
- If not, what minimal chip-planning feature wins users (for example a "chip calendar" over both halves
  with WC → BB paths), and in which phase?

### S5. Player photos and club badges (backlog BL-017, BL-018)
- Do photos and badges matter for winning users? Check how the competitors present players.
- Given the terms facts and the "no FPL/PL marks" guardrail, what do we show instead? Options include
  kit colours, short club codes, or our own neutral icons.
- Or do we wait for the phase 6/7 terms review? Decide.

### S6. Press conferences and team news (backlog BL-019)
- Is a press-conference/team-news source worth building for minutes and availability (gap 9, "what
  would change my mind")?
- Which sources are allowed by their terms?
- How is the signal measured: minutes error and starter bias in RB-004?
- Write a research brief if yes. data-scout checks the terms and signal first; the core model must
  still run on the FPL API alone.

### S7. Research priority for the launch bar (ADR 0005)
- Calibration fails: starter bias +0.42 and slope 0.81/0.53.
- Rank the next challengers to reach the bar by about 2027-01-22. Candidates:
  - RB-001 shrinkage and finishing;
  - RB-002 step 2 BPS bonus;
  - RB-003 horizon, decay and hit rule;
  - a minutes model;
  - odds.
- Update `docs/research/backlog.md` and write the briefs for the top two.

### S8. Web MVP: what to build to win users (phase 4)
- Using the competitor feature lists, rank the user-facing features for the phase-4 MVP: must-have at
  beta, next, and not yet.
- For each must-have, say how ours beats the competitor version. Use the 10 gaps: track record,
  intervals, hold verdict, top-3 plans, "why" panels, speed, no credentials.
- Free-tier limits: fplcopilot limits the solver to 1 run per GW free. What do we give free in the
  beta, and what would justify a paid tier next season (subject to the legal review)?
- Also list what we deliberately **won't** copy (for example autopilot and stored credentials) and why.

### S9. Paused v2 design work (D2)
- The worktree `.claude/worktrees/agent-ac33ff574b150c91c` holds a v2 migration/API plan and a
  motion-designer agent, not merged. It blocks W2 (web skeleton).
- Resume it, or park it and start W2 from the merged D1 designs?
- Give a product recommendation (`OWNER SIGN-OFF`).

### S10. Your own brief vs current decisions
- Your agent definition says:
  - "one FPL manager (team 312597)";
  - a default decay of 1.0, 0.9 … 0.5.
- Current decisions say:
  - a public multi-team platform (`docs/PRODUCT.md`);
  - `gw_decay: 1.0` until RB-003 (ADR 0003).
- Confirm which governs.
- List any other conflicts between your definition and `docs/decisions/` for the owner to fix in
  `.claude/agents/fpl-strategist.md`. The tech-lead doesn't edit `.claude/`.
