# goalscope

## GoalScope implementation status

The initial website shell is committed: a responsive dashboard, Today/Tomorrow controls, market categories, transparency notes, and a GitHub Pages deployment workflow. The fixture feed remains empty until a licensed data provider and market-specific prediction pipeline are configured. No fixture or probability data is fabricated.

To publish, open **Settings → Pages** and select **GitHub Actions** as the build and deployment source if needed. Then inspect the **Actions** tab for the Pages deployment.


## Experimental goals baseline (v0.1)

The fixture refresh job now:
- Fetches upcoming fixtures for today and tomorrow in UTC.
- Requests league standings for up to 45 competitions per run, keeping within the provider's free daily request allowance by running twice daily.
- Builds a simple independent home/away Poisson estimate for Over 0.5, 1.5, 2.5, 3.5 and BTTS.
- Requires at least six home matches for the home team and six away matches for the away team; otherwise it withholds the estimate.
- Uses an 80% display filter, but clearly labels all outputs experimental and uncalibrated.
- Logs the first pre-match estimate for each fixture/model version in `data/prediction-history.jsonl` for later evaluation.

The baseline is not a validated betting system. League-table aggregates are a limited feature set and do not account for injuries, lineups, recent form, schedule congestion or market prices. No long-run hit rate is claimed. Historical evaluation and calibration are required before describing it as reliable.

The scheduled fixture refreshes run at 11:13 and 23:13 UTC to capture next-day fixtures before midnight while keeping request use within the free tier's approximate 100-request daily allowance. Manual runs can consume additional requests.
