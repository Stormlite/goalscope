# goalscope

## GoalScope implementation status

The initial website shell is committed: a responsive dashboard, Today/Tomorrow controls, market categories, transparency notes, and a GitHub Pages deployment workflow. The fixture feed remains empty until a licensed data provider and market-specific prediction pipeline are configured. No fixture or probability data is fabricated.

To publish, open **Settings → Pages** and select **GitHub Actions** as the build and deployment source if needed. Then inspect the **Actions** tab for the Pages deployment.


## Experimental goals baseline (v0.1)

The fixture refresh job now:
- Fetches upcoming fixtures for today and tomorrow in UTC.
- Requests finished current-season match history only for competitions identified by the API as LEAGUE; derives home/away goal rates directly from match scores rather than assuming the standings endpoint returns split tables.
- Builds a simple independent home/away Poisson estimate for Over 0.5, 1.5, 2.5, 3.5 and BTTS.
- Requires at least six home matches for the home team and six away matches for the away team; otherwise it withholds the estimate.
- Uses an 80% display filter, but clearly labels all outputs experimental and uncalibrated.
- Logs the first pre-match estimate for each fixture/model version in `data/prediction-history.jsonl` for later evaluation.

The baseline is not a validated betting system. League-table aggregates are a limited feature set and do not account for injuries, lineups, recent form, schedule congestion or market prices. No long-run hit rate is claimed. Historical evaluation and calibration are required before describing it as reliable.

The scheduled fixture refreshes run at 11:13 and 23:13 UTC. Each run makes one fixtures request plus at most one finished-match-history request per eligible league competition (up to 12 in the Free-plan coverage), for a maximum of 13 requests per run / 26 per day across the two scheduled runs. History requests are spaced 6.5 seconds apart, including a delay after the fixtures request, to stay below the documented 10-requests-per-minute Free-plan limit. Manual runs consume additional requests; avoid repeated manual runs while debugging. The registered Free-plan documentation does not specify a 100-request daily cap.


## Current-season data source option

The API-Football free plan currently limits season access to 2022–2024, so its current 2026 standings requests are rejected. The refresh script now supports football-data.org as an alternate current-season source when the `FOOTBALL_DATA_API_KEY` Actions secret is configured. Its free tier covers 12 competitions, current-season fixtures/results and league tables, with delayed scores and a 10-requests-per-minute limit. The model only estimates fixtures where the provider supplies home and away tables and each side meets the minimum sample requirement. Other competitions remain unavailable on this source and are not assigned fabricated estimates.

To enable it, create a free token at https://www.football-data.org/client/register and save it in GitHub Actions secrets as `FOOTBALL_DATA_API_KEY`. Keep it secret; do not put it in website code. If the secret is absent, the workflow falls back to the API-Football fixture feed, but current-season model estimates will remain unavailable on the free API-Football plan.
