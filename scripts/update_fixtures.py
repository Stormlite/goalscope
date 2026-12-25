#!/usr/bin/env python3
"""Fetch today's and tomorrow's fixtures from API-Football.

This stage publishes fixture metadata only. It deliberately does not create
probabilities; market models will be enabled only after sufficient licensed
historical/statistical inputs are available and validated.
"""
import json
import os
import sys
import urllib.error
import urllib.parse
import urllib.request
from datetime import datetime, timedelta, timezone
from pathlib import Path

API_URL = "https://v3.football.api-sports.io/fixtures"
OUTPUT = Path("data/predictions.json")

def fetch_fixtures(api_key: str, day):
    query = urllib.parse.urlencode({"date": day.isoformat(), "timezone": "UTC"})
    request = urllib.request.Request(
        f"{API_URL}?{query}",
        headers={"x-apisports-key": api_key, "Accept": "application/json"},
    )
    try:
        with urllib.request.urlopen(request, timeout=30) as response:
            payload = json.loads(response.read().decode("utf-8"))
    except urllib.error.HTTPError as exc:
        detail = exc.read().decode("utf-8", errors="replace")[:500]
        raise RuntimeError(f"API-Football returned HTTP {exc.code}: {detail}") from exc
    errors = payload.get("errors")
    if errors:
        raise RuntimeError(f"API-Football API error: {errors}")
    matches = []
    for item in payload.get("response", []):
        fixture = item.get("fixture") or {}
        teams = item.get("teams") or {}
        league = item.get("league") or {}
        kickoff = fixture.get("date") or ""
        matches.append({
            "id": fixture.get("id"),
            "day": "today" if day == today else "tomorrow",
            "competition": league.get("name") or "Competition unavailable",
            "country": league.get("country") or "",
            "home_team": (teams.get("home") or {}).get("name") or "Home team",
            "away_team": (teams.get("away") or {}).get("name") or "Away team",
            "kickoff_utc": kickoff.replace("T", " ").replace("+00:00", ""),
            "status": (fixture.get("status") or {}).get("short") or "NS",
            "selections": [],
        })
    return matches

def main():
    api_key = os.environ.get("API_FOOTBALL_KEY", "").strip()
    if not api_key:
        print("Missing API_FOOTBALL_KEY secret. Add it in GitHub Settings > Secrets and variables > Actions.")
        return 2
    global today
    today = datetime.now(timezone.utc).date()
    tomorrow = today + timedelta(days=1)
    fixtures = fetch_fixtures(api_key, today) + fetch_fixtures(api_key, tomorrow)
    fixtures.sort(key=lambda row: row["kickoff_utc"])
    data = {
        "generated_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "timezone": "UTC",
        "provider": "API-Football",
        "status": "fixtures_only",
        "fixtures": fixtures,
        "note": "Fixture metadata only. Probabilities are withheld until independently validated market models are available.",
    }
    OUTPUT.parent.mkdir(parents=True, exist_ok=True)
    OUTPUT.write_text(json.dumps(data, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    print(f"Saved {len(fixtures)} fixtures for {today} and {tomorrow}.")
    return 0

if __name__ == "__main__":
    sys.exit(main())
