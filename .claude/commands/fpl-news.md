---
description: Read the latest press conferences and team news, then write structured player availability with a source link for every claim.
argument-hint: "[team or player filter]"
---

Sweep team news for the upcoming gameweek. Optional filter: `$ARGUMENTS`.

1. Use the **news-extract** skill (`.claude/skills/news-extract/`). Its JSON schema is mandatory.
2. Focus on players in team 312597's squad, likely transfer targets from the latest gold projections,
   and anyone flagged in FPL `status`/`news`. Prefer primary sources (club press conferences, club
   sites), then Fantasy Football Scout and The False 9.
3. Write the records to `data/bronze/news/{gw}/{timestamp}.json` (append-only; create the folder if needed).
4. Summarise in chat: one line per player with a status change versus the FPL API flag, its
   confidence and the source link.

Every claim needs a `source_url` and a verbatim `quote`; drop any claim without them. Don't fill gaps from
memory; mark unknowns as `unknown`. Read-only browsing, throttled, personal use.
