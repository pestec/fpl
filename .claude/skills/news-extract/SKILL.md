---
name: news-extract
description: Turns FPL team news (press conferences, club sites, Fantasy Football Scout, The False 9) into structured per-player availability records that validate against schema.json, with a source link and quote per claim. Use for /fpl-news or any team-news extraction.
---

# News extraction

Output **only** records that validate against `schema.json` in this folder: one record per player
claim, wrapped in the envelope object.

## Steps
1. Collect pages: club press-conference reports first, then Fantasy Football Scout team news, then
   The False 9. Fetch slowly (one page at a time) and only public pages.
2. For each player mentioned, extract:
   - `status`: `available | doubtful | injured | suspended | unknown`
   - `expected_minutes`: `start | likely_start | bench | out | unknown`
   - `return_estimate` if given (a date or GW), otherwise null
   - `confidence` from 0 to 1, from wording: "will play"/"trained fully" ≈ 0.9; "touch and go" ≈ 0.5;
     "we'll assess" ≈ 0.3; secondhand or journalist speculation caps at 0.6
   - `source_url`, `source_type`, `quote` (verbatim, at most 300 characters), `published_at`
3. Map names to FPL `player_id` using the silver `players` table (web name + team). If the match isn't
   certain, set `player_id` to null and fill `player_name`/`team`.
4. Validate against the schema before writing. Drop any record without `source_url` and `quote`.

## Never
- Invent or infer a status that no source states. Use `unknown`.
- Use memory of earlier news. Only the pages fetched in this run count.
- Log in, get past paywalls, or redistribute content. The data is for personal use.
