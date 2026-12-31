#!/usr/bin/env python3
"""Audit API-Football statistics coverage for competitions in GoalScope's current feed.

This is a deliberately low-volume, read-only audit. It makes one /leagues lookup
per distinct competition, stores no credentials, and does not alter predictions.
"""
import json
import os
import re
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from datetime import datetime, timezone
from pathlib import Path

BASE_URL = "https://v3.football.api-sports.io"
FEED_PATH = Path("data/predictions.json")
OUTPUT_PATH = Path("data/stats-coverage.json")
REQUEST_INTERVAL_SECONDS = 6.5

STAT_FIELDS = {
    "team_match": [
        "Shots on Goal", "Shots off Goal", "Total Shots", "Blocked Shots",
        "Shots insidebox", "Shots outsidebox", "Corner Kicks", "Ball Possession",
        "Goalkeeper Saves", "Total passes", "Passes accurate", "Passes %",
        "Fouls", "Offsides", "Yellow Cards", "Red Cards",
    ],
    "player_match": [
        "shots.total", "shots.on", "goals.total", "goals.assists",
        "passes.key", "games.minutes",
    ],
    "not_confirmed_by_standard_fixture_statistics": [
        "Crosses", "Attacking-third entries", "Time in attacking third",
        "Big chances", "Expected goals (xG) as a consistently covered field",
    ],
}


def normalize_name(value):
    """Normalise names conservatively for matching provider competition labels."""
    value = (value or "").casefold()
    value = re.sub(r"[^a-z0-9]+", " ", value)
    return " ".join(value.split())


def api_get(api_key, endpoint, params):
    query = urllib.parse.urlencode(params)
    request = urllib.request.Request(
        f"{BASE_URL}/{endpoint}?{query}",
        headers={"x-apisports-key": api_key, "Accept": "application/json"},
    )
    try:
        with urllib.request.urlopen(request, timeout=35) as response:
            payload = json.loads(response.read().decode("utf-8"))
    except urllib.error.HTTPError as exc:
        # Do not retry 429s: retries spend quota and can extend throttling.
        raise RuntimeError(f"API_FOOTBALL_HTTP_{exc.code}") from exc
    except (urllib.error.URLError, TimeoutError) as exc:
        raise RuntimeError("API_FOOTBALL_NETWORK_ERROR") from exc
    if payload.get("errors"):
        raise RuntimeError("API_FOOTBALL_RESPONSE_ERROR")
    return payload.get("response") or []


def season_for_date(seasons, kickoff_date):
    """Choose the provider season whose published date range contains kickoff."""
    matches = []
    for season in seasons or []:
        start, end = season.get("start"), season.get("end")
        if start and end and start <= kickoff_date <= end:
            matches.append(season)
    if matches:
        return max(matches, key=lambda item: item.get("year", 0))
    current = [item for item in (seasons or []) if item.get("current") is True]
    return max(current, key=lambda item: item.get("year", 0)) if current else None


def coverage_flags(coverage):
    coverage = coverage or {}
    fixtures = coverage.get("fixtures") or {}
    return {
        "fixture_events": fixtures.get("events"),
        "fixture_lineups": fixtures.get("lineups"),
        "team_match_statistics": fixtures.get("statistics_fixtures"),
        "player_match_statistics": fixtures.get("statistics_players"),
        "season_player_statistics": coverage.get("players"),
        "injuries": coverage.get("injuries"),
        "standings": coverage.get("standings"),
    }


def build_report(feed, league_responses, audited_at=None):
    """Pure report builder; league_responses is keyed by (name, country)."""
    targets = {}
    for fixture in feed.get("fixtures") or []:
        kickoff = (fixture.get("kickoff_utc") or "")[:10]
        name = fixture.get("competition") or ""
        country = fixture.get("country") or ""
        if not kickoff or not name:
            continue
        key = (normalize_name(name), normalize_name(country), kickoff)
        targets[key] = {"competition": name, "country": country, "kickoff_date": kickoff}

    competitions = []
    for key, target in sorted(targets.items()):
        lookup_key = (target["competition"], target["country"])
        candidates = league_responses.get(lookup_key, [])
        target_name = normalize_name(target["competition"])
        target_country = normalize_name(target["country"])
        exact = [
            item for item in candidates
            if normalize_name((item.get("league") or {}).get("name")) == target_name
            and normalize_name((item.get("country") or {}).get("name")) == target_country
        ]
        if not exact:
            competitions.append({
                **target, "status": "unmatched",
                "note": "No exact competition-name and country match returned by API-Football.",
            })
            continue
        candidates_with_season = []
        for item in exact:
            league = item.get("league") or {}
            season = season_for_date(item.get("seasons"), target["kickoff_date"])
            if season:
                candidates_with_season.append((item, season))
        if not candidates_with_season:
            competitions.append({
                **target, "status": "matched_season_unavailable",
                "provider_league_id": (exact[0].get("league") or {}).get("id"),
                "note": "Competition matched, but no season date range covers the fixture date.",
            })
            continue
        item, season = max(candidates_with_season, key=lambda pair: pair[1].get("year", 0))
        league = item.get("league") or {}
        flags = coverage_flags(season.get("coverage"))
        competitions.append({
            **target,
            "status": "matched",
            "provider_league_id": league.get("id"),
            "provider_league_name": league.get("name"),
            "provider_country": (item.get("country") or {}).get("name"),
            "season": season.get("year"),
            "season_start": season.get("start"),
            "season_end": season.get("end"),
            "coverage": flags,
            "team_match_statistics_available": flags["team_match_statistics"] is True,
            "player_match_statistics_available": flags["player_match_statistics"] is True,
        })

    return {
        "schema_version": "goalscope-stats-coverage-v1",
        "audited_at_utc": audited_at or datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "fixture_feed_generated_at": feed.get("generated_at"),
        "fixture_feed_provider": feed.get("provider"),
        "statistics_provider": "API-Football",
        "audit_type": "competition-season coverage metadata; not a guarantee of per-fixture field completeness",
        "unique_competition_date_targets": len(targets),
        "competitions": competitions,
        "field_catalogue": STAT_FIELDS,
        "interpretation": [
            "Coverage flags describe competition-season support and can change.",
            "A true flag does not guarantee every fixture has complete statistics.",
            "Missing or null statistics must remain unknown, never be converted to zero.",
            "No predictions or model probabilities are generated by this audit.",
        ],
    }


def main():
    api_key = os.environ.get("API_FOOTBALL_KEY", "").strip()
    if not api_key:
        print("Missing API_FOOTBALL_KEY Actions secret.", file=sys.stderr)
        return 2
    if not FEED_PATH.exists():
        print("Missing data/predictions.json.", file=sys.stderr)
        return 2

    feed = json.loads(FEED_PATH.read_text(encoding="utf-8"))
    targets = {}
    for fixture in feed.get("fixtures") or []:
        name, country = fixture.get("competition"), fixture.get("country")
        if name and country:
            targets[(name, country)] = True

    responses = {}
    for index, (name, country) in enumerate(sorted(targets)):
        if index:
            time.sleep(REQUEST_INTERVAL_SECONDS)
        responses[(name, country)] = api_get(
            api_key, "leagues", {"name": name, "country": country}
        )

    report = build_report(feed, responses)
    OUTPUT_PATH.parent.mkdir(parents=True, exist_ok=True)
    OUTPUT_PATH.write_text(json.dumps(report, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    matched = sum(row["status"] == "matched" for row in report["competitions"])
    team = sum(row.get("team_match_statistics_available") is True for row in report["competitions"])
    player = sum(row.get("player_match_statistics_available") is True for row in report["competitions"])
    print(
        f"Statistics coverage audit: {matched}/{len(report['competitions'])} matched; "
        f"team match stats covered: {team}; player match stats covered: {player}; "
        f"provider requests: {len(targets)}"
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())
