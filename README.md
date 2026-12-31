# goalscope

## GoalScope implementation status

The site now has a live fixture feed, Today/Tomorrow controls, experimental goals estimates where current-season data is sufficient, a market roadmap, transparency notes, and GitHub Pages deployment. Only the goals baseline is implemented at present; the other market families remain planned and must not be represented as active predictions. No fixture or probability data is fabricated.

To publish, open **Settings → Pages** and select **GitHub Actions** as the build and deployment source if needed. Then inspect the **Actions** tab for the Pages deployment.


## Experimental goals baseline (v0.3)

The fixture refresh job now:
- Fetches upcoming fixtures for today, tomorrow and the day after tomorrow in UTC.
- Requests finished current-season match history only for competitions identified by the API as LEAGUE; derives home/away goal rates directly from the v4 full-time score fields (`score.regularTime.home` / `.away` when present, otherwise `score.fullTime.home` / `.away`) rather than assuming the standings endpoint returns split tables.
- Builds a simple independent home/away Poisson estimate for Over 0.5, 1.5, 2.5, 3.5 and BTTS Yes. Under markets and BTTS No are not currently produced.
- Requires at least six home matches for the home team and six away matches for the away team; otherwise it withholds the estimate.
- Uses an 80% publication threshold; the website displays only qualifying selections and clearly labels all outputs experimental and uncalibrated.
- Logs the first pre-match estimate for each fixture/model version in `data/prediction-history.jsonl` for later evaluation.

The baseline is not a validated betting system. League-table aggregates are a limited feature set and do not account for injuries, lineups, recent form, schedule congestion or market prices. No long-run hit rate is claimed. Historical evaluation and calibration are required before describing it as reliable.

The scheduled fixture refreshes run at 11:13 and 23:13 UTC. Each refresh includes three UTC calendar dates to avoid an empty Tomorrow tab immediately after midnight.

**Provider request limits are different:**
- **API-Football Free:** 100 requests per day and 10 requests per minute. The fallback path uses three fixture requests plus at most 45 standings requests per run (48 maximum); two scheduled runs use at most 96 requests/day. Requests are spaced by 6.5 seconds. Manual runs count toward the same daily quota, so avoid unnecessary reruns.
- **football-data.org Free:** 10 requests per minute and coverage of 12 competitions; its published Free plan does not list a 100-request daily quota. This path uses one fixtures request plus at most one finished-match-history request per eligible league competition (up to 12), for at most 13 requests per run / 26 across the two scheduled runs. Requests are spaced by 6.5 seconds.

These are upper bounds, not targets. Actual calls depend on the number of competitions in the fixture feed. Provider limits and coverage can change; see the official [API-Football pricing](https://www.api-football.com/pricing), [API-Football rate-limit guidance](https://www.api-football.com/news/post/how-ratelimit-works), and [football-data.org pricing](https://www.football-data.org/pricing) / [request-throttling policy](https://docs.football-data.org/general/v4/policies.html).

## Current-season data source option

The API-Football free plan is limited to 100 requests/day and 10 requests/minute, and currently restricts access to some current-season data (the 2026 standings request returned a provider restriction in our test). The refresh script now supports football-data.org as an alternate current-season source when the `FOOTBALL_DATA_API_KEY` Actions secret is configured. Its free tier covers 12 competitions, current-season fixtures/results and league tables, with delayed scores and a 10-requests-per-minute limit. The model derives home/away scoring splits from finished match records, using v4 `score.regularTime.home/away` when present and otherwise `score.fullTime.home/away`, and only estimates when each side meets the minimum sample requirement. The current model version is v0.3: it applies a 90-day half-life recency weight to finished current-season home/away scoring records and uses the weighted effective sample size for shrinkage toward league scoring averages. The earlier v0.2 and v0.1 history rows are retained and must be evaluated separately. Recency weighting is a modelling hypothesis, not evidence of improved accuracy; it remains experimental until tested with a chronological out-of-sample backtest and sufficient settled predictions. Other competitions remain unavailable on this source and are not assigned fabricated estimates.

To enable it, create a free token at https://www.football-data.org/client/register and save it in GitHub Actions secrets as `FOOTBALL_DATA_API_KEY`. Keep it secret; do not put it in website code. If the secret is absent, the workflow falls back to the API-Football fixture and standings feed. The free plan's season restrictions may prevent current-season estimates; in that case the model withholds them rather than substituting old-season data.


## Corrective reliability work

- football-data.org v4 score parsing uses `home` / `away`, preferring `regularTime` when available.
- Prediction JSON and JSONL history are written with real newline characters; malformed history stops the run instead of being silently skipped.
- The refresh workflow runs unit tests and validates both generated data files before committing.
- GitHub Pages deploys after a successful fixture-refresh workflow, including bot-generated feed commits.
- Today/Tomorrow are calculated at page-view time in the Africa/Accra timezone, and only upcoming fixtures are shown.
- Only selections meeting the 80% publication threshold are shown as picks; below-threshold probabilities are not displayed as published selections.
- The feed covers three UTC dates so the Tomorrow view does not remain empty after midnight.


## Prediction reconciliation and analytics

The refresh workflow runs `scripts/reconcile_results.py` after publishing the latest fixture feed. It matches immutable archived predictions to football-data.org fixture IDs, settles only `FINISHED` fixtures using `score.regularTime` when available or `score.fullTime` otherwise, voids `CANCELLED`, keeps `POSTPONED` / `SUSPENDED` pending for up to 14 days, and flags `AWARDED` or invalid scores for manual review. Settlements are stored separately in `data/prediction-settlements.json`; original probability records are never rewritten. If a provider later corrects a finished score, the settlement is updated and the correction is counted.

`data/analytics.json` reports accuracy, Brier score, log loss and probability calibration bands for all archived estimates, plus separate performance for selections that qualified at 80% or above. Results are separated by model version and market. ROI is intentionally omitted until odds are captured before kickoff. These metrics are descriptive and require substantial samples before drawing conclusions.


## Prediction history

The refresh workflow builds `data/history.json` from the immutable JSONL prediction archive and separate settlement records. The History section on the website supports searching by team/competition/model, filtering by settlement status and market, and distinguishes won, lost, pending, void and manual-review states. All archived probabilities are retained in the history view, including estimates below the publication threshold; only qualifying selections are marked as 80%+ picks. Different model versions are displayed separately.

The workflow commits all changed files under `data/`, including settlements and analytics even when the fixture feed itself has not changed. This prevents result-only updates from being left unpublished.


## Chronological walk-forward model comparison

Every successful fixture refresh also builds `data/backtest.json` from the same free-tier competition match-history responses; this adds no extra provider requests. For each completed fixture, both the equal-weight v0.2 baseline and 90-day recency-weighted v0.3 model are reconstructed using only timestamped, finished results strictly before that fixture's kickoff. Matches without a reliable kickoff timestamp are excluded from training. Both versions are evaluated on the same available fixture sample.

The report includes sample sizes, accuracy, Brier score, log loss and separate 80%+ pick metrics for Over 0.5/1.5/2.5/3.5 and BTTS. It is a retrospective current-season test over only the competitions available through the configured free provider; it is not global coverage, not a fully independent season holdout, and not proof of future performance. Fixtures with fewer than six prior home/away split matches are withheld. The model remains experimental until it has broader historical validation and substantially larger samples. Do not select a model based on small differences in this initial report.


## Reconciliation reliability and model baseline

Result reconciliation now checks all past-due unsettled predictions, rather than dropping them after the 14-day postponed-fixture retention period. Recent settled and void results are rechecked for three days to detect provider corrections. Historical date queries are split into end-exclusive windows no longer than ten days; missing or rescheduled fixtures receive a limited, rotating number of ID lookups per run, with API calls paced to respect the free provider's request rate.

A reconciliation failure no longer blocks publication of a successfully refreshed fixture feed. The workflow records a visible warning in `data/predictions.json`; settlement and analytics may remain stale until reconciliation succeeds. The warning is cleared by the next clean fixture refresh.

The chronological backtest now compares each model estimate against a Laplace-smoothed league market-frequency baseline calculated strictly from earlier matches and scored on the same fixtures. Lower Brier and log-loss values are better. The baseline is a diagnostic comparator, not a deployable prediction model, and small samples remain inconclusive. Over 0.5 estimates remain archived and evaluated but are not designated as qualifying picks, because that market's near-universal threshold pass does not provide a useful selection filter.

The service worker now requests the network first for pages and assets, then updates the offline cache. It registers cache writes within the fetch event lifetime and falls back to cached content only when the network is unavailable. A Node test covers update delivery and offline fallback.


## Expanded scoreline markets (v0.4)

The current Poisson scoreline distribution now publishes experimental probabilities for 1X2, double chance, total goals Over/Under 0.5–3.5, BTTS Yes/No, and home/away team totals Over/Under 0.5–3.5. These are mathematically derived from the same joint home/away goal distribution; they are not independent data-driven models. The chronological backtest and result-settlement outcome map cover the expanded markets, so each can be evaluated against its own earlier-match league-frequency baseline and later settled results.

Markets that need separate event data are not generated: corners and cards require reliable event-statistics coverage. They remain withheld until a suitable no-cost provider is verified. No full-time score is used to invent a first-half, corner or card estimate.


## Attacking pressure and player shooting research

The match centre can display verified team shots, shots on target, corners, crosses and possession, plus individual player shots and shots on target. The collector is deliberately separate from the goal model: it does not change goal probabilities, qualification thresholds, Top Picks, prediction history or settlements.

The scheduled collector runs only when football-data.org is the primary fixture source and `API_FOOTBALL_KEY` is configured. It maps same-day finished fixtures using exact normalized home/away names and kickoff times, then retrieves up to 20 matches in one `/fixtures?ids=` request. It makes at most two API-Football requests per refresh (one same-day fixture lookup and one batched statistics request); it does not poll live matches. When API-Football is the primary fixture/standings source, collection is skipped to protect the existing 100-request/day free-tier budget. The provider supports batching up to 20 fixture IDs per request; see its [quota optimisation guidance](https://www.api-football.com/news/post/how-to-optimize-api-sports-calls-and-quota-usage) and [API documentation](https://www.api-football.com/documentation_v3).

Collected records are cached in `data/attacking-pressure.json` for 30 days and attached to matching current feed fixtures. Provider IDs, capture timestamps and source match status are retained. Exact team-name/kickoff mapping is required; uncertain matches are left unlinked. Missing values remain null/unavailable, never zero. API-Football does not provide every requested indicator consistently: dangerous attacks and final-third entries are not inferred, and crosses remain unavailable unless returned by the provider. The display therefore reports partial coverage where appropriate.

The provider request runs after fixture refresh and is non-blocking. A provider or cache failure must not prevent fixture, result or settlement publication. Individual player statistics are collected from the same batched fixture response when supplied; no separate per-player requests are made. This is post-match research data, not a pre-match feature and not evidence for new corner/shot probabilities. A future model integration requires a separately versioned feature set, historical data and out-of-sample validation.


## Pick rule p80-lift5-v1

A qualifying pick needs a probability of at least 80% and at least 5 points above that league's earlier rate for the market. The 5-point margin is a chosen starting value. Keep it fixed while collecting evidence. Over 0.5 markets are never picks. Without a league rate (API-Football fallback), nothing qualifies.

## First-half model v0.1

Uses `score.halfTime` only, with stronger shrinkage than the full-time model. Publishes over 0.5, over 1.5 and the half-time result. It is withheld when a team has fewer than six usable matches in its home or away split.

## Promotion rule (set before seeing results)

Promote a challenger for a market only with at least 300 settled fixtures, lower Brier score and log loss than both the current model and the baseline on the same fixtures, and a 95% bootstrap interval for the improvement that stays above zero.

## Seven-day history and permanent evaluation archive

The browser History page is intentionally limited to the most recent seven UTC calendar days. This is a display window only: it does not delete or age out source predictions, settlements, or model evidence. The page caches its small seven-day JSON response on the current device for six hours and can show that saved copy when offline. This cache is local to that browser/device and is not the model's shared database.

The canonical prediction archive remains append-only in `data/prediction-history.jsonl`; settlement outcomes remain separate in `data/prediction-settlements.json`. The refresh job generates `data/model-evaluation.jsonl`, a compact one-row-per-settled-market dataset containing the model version, league, fixture, market, predicted probability, actual outcome, selection rule, and available expected-goal inputs. Analytics and walk-forward evaluation continue to use the full archive, not the seven-day browser window.

Important distinction: GitHub Pages is static hosting. The browser downloads published JSON files; it does not call the football data provider for each market or selection. Provider requests run in scheduled GitHub Actions jobs (twice daily), and their results are committed as static data. The local browser cache reduces repeat downloads and supports offline viewing; it does not reduce provider API calls. Do not use browser-local data as the only model dataset because it is device-specific and unavailable to scheduled model jobs.

The compact evaluation dataset is suitable for ongoing statistical evaluation and calibration. It is not, by itself, a complete feature-training dataset: richer training requires preserving the pre-match input features available at prediction time (for example, team form, effective sample sizes, league rates and rest days) alongside the prediction. No historical feature should be reconstructed using information that became available after kickoff.


## Baseline evidence readiness

The Model Research Centre reports current-feed baseline coverage separately from permanently archived baseline predictions. It counts unique archived fixture/model/market estimates, matched settled comparisons, rows awaiting settlement, void or review rows, and settled rows not yet represented in the comparison archive. Current-feed estimates are not counted as historical evidence until their first immutable archive record is created. The counters do not infer missing historical baselines or treat multiple markets from one fixture as independent fixtures.

## Same-fixture live baseline evaluation

For new predictions built from the football-data.org finished-match history, each full-time and first-half market selection stores the pre-match league outcome rate as `baseline_probability`. The permanent settled-market evaluation archive carries that probability alongside the model estimate and result. The Performance scoreboard compares model and league baseline Brier score, log loss and accuracy only on the exact same settled fixture-market rows where both probabilities were recorded. Historical rows without a captured baseline, and provider paths that do not expose match-level historical outcomes, are excluded rather than backfilled. Baseline rates are captured at prediction time and never reconstructed from later results. These comparisons remain descriptive and are not evidence of a profitable betting edge by themselves.


## Baseline evidence cohort lifecycle

The Research Centre tracks baseline-backed estimates from the current feed into the permanent prediction archive and through settlement. Current-feed coverage is reported separately from archived evidence: existing archive rows are never rewritten to add later baseline values. The cohort tracker counts unique archived fixtures at each lifecycle stage (awaiting results, settled with a matched comparison, void, review, or settled but unmatched) and separately counts market-estimate rows. A comparison is ready only when the evaluation row has valid model and baseline probabilities, a known outcome, and a matching archived fixture/model/market key. Multiple markets from one fixture are related observations, not independent fixtures.

The Performance summary labels unsettled fixtures **Awaiting results**; this includes fixtures that have not yet been played and should not be described as pending review.
