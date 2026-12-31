# GoalScope attacking-pressure research data contract

This is an optional, pre-match or match-event research payload. It is not a prediction model and must not alter the existing goal model, publication threshold, Top Picks, or settlement rules.

## Fixture field

A fixture may include an `attacking_pressure` object:

```json
{
  "schema_version": "goalscope-attacking-pressure-v1",
  "status": "available",
  "provider": "verified-provider-name",
  "captured_at_utc": "2026-12-31T12:00:00Z",
  "teams": {
    "home": {
      "shots_total": 14,
      "shots_on_target": 6,
      "corners": 8,
      "crosses": 21,
      "possession_pct": 61.5,
      "dangerous_attacks": 42,
      "final_third_entries": 55
    },
    "away": {
      "shots_total": 7,
      "shots_on_target": 2,
      "corners": 3,
      "crosses": 10,
      "possession_pct": 38.5,
      "dangerous_attacks": 19,
      "final_third_entries": 27
    }
  },
  "players": [
    {
      "team_side": "home",
      "player_id": "provider-player-id",
      "player_name": "Example Player",
      "minutes": 75,
      "shots_total": 5,
      "shots_on_target": 3
    }
  ]
}
```

## Rules

- Omit unavailable values or use `null`; never substitute zero for missing data.
- Keep team statistics separate for home and away.
- Player rows use `team_side` of `home` or `away`; retain provider player IDs where available.
- Store the provider and capture timestamp. Do not present stale or post-kickoff statistics as pre-match features.
- Distinguish pre-match historical averages from in-match live totals; they are not the same feature.
- Shots on target must not exceed total shots; possession must be between 0 and 100.
- Corners, shots, crosses, possession, dangerous attacks and final-third entries are correlated but distinct indicators.
- Do not calculate or publish a combined danger score until its formula is specified, backtested and validated.
- Do not derive corner, shot or player-shot probabilities from goal scores.
- This schema is display-ready only. Provider ingestion must be separately reviewed against coverage, licensing, freshness and API request limits before activation.
