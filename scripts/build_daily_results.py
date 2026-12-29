#!/usr/bin/env python3
"""Publish yesterday's complete API-Football fixture slate for the GoalScope results view."""
import json
import os
import sys
import urllib.error
import urllib.parse
import urllib.request
from datetime import datetime, timedelta, timezone
from pathlib import Path
from zoneinfo import ZoneInfo

OUTPUT = Path("data/daily-results.json")
BASE_URL = "https://v3.football.api-sports.io"
TZ = ZoneInfo("Africa/Accra")
FINAL_STATUSES = {"FT", "AET", "PEN"}


def yesterday_in_accra(now=None):
    now = now or datetime.now(timezone.utc)
    if now.tzinfo is None:
        now = now.replace(tzinfo=timezone.utc)
    return now.astimezone(TZ).date() - timedelta(days=1)


def normalize_fixture(item):
    fixture = item.get("fixture") or {}
    teams = item.get("teams") or {}
    goals = item.get("goals") or {}
    league = item.get("league") or {}
    status = fixture.get("status") or {}
    return {
        "id": fixture.get("id"),
        "kickoff": fixture.get("date"),
        "timestamp": fixture.get("timestamp"),
        "competition": league.get("name"),
        "country": league.get("country"),
        "home_team": (teams.get("home") or {}).get("name"),
        "away_team": (teams.get("away") or {}).get("name"),
        "home_logo": (teams.get("home") or {}).get("logo"),
        "away_logo": (teams.get("away") or {}).get("logo"),
        "home_goals": goals.get("home"),
        "away_goals": goals.get("away"),
        "status_code": status.get("short") or "UNK",
        "status": status.get("long") or "Status unavailable",
        "elapsed": status.get("elapsed"),
        "is_final": (status.get("short") or "") in FINAL_STATUSES,
    }


def build_report(response, target_date, generated_at=None):
    fixtures = [normalize_fixture(item) for item in response]
    fixtures = [item for item in fixtures if item["id"] is not None]
    fixtures.sort(key=lambda item: (item.get("timestamp") or 0, str(item["id"])))
    return {
        "schema_version": "goalscope-daily-results-v1",
        "generated_at": generated_at or datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "date": target_date.isoformat(),
        "timezone": "Africa/Accra",
        "provider": "API-Football",
        "fixture_count": len(fixtures),
        "fixtures": fixtures,
        "note": "Includes fixtures returned by API-Football for this date and the competitions available to the account; provider coverage may not include every global competition.",
    }


def fetch(api_key, target_date):
    fixtures = []
    page = 1
    total_pages = 1
    while page <= total_pages:
        query = urllib.parse.urlencode({"date": target_date.isoformat(), "timezone": "Africa/Accra", "page": page})
        request = urllib.request.Request(
            f"{BASE_URL}/fixtures?{query}",
            headers={"x-apisports-key": api_key, "Accept": "application/json"},
        )
        try:
            with urllib.request.urlopen(request, timeout=45) as response:
                payload = json.loads(response.read().decode("utf-8"))
        except urllib.error.HTTPError as exc:
            raise RuntimeError(f"API_FOOTBALL_HTTP_{exc.code}") from exc
        except (urllib.error.URLError, TimeoutError) as exc:
            raise RuntimeError("API_FOOTBALL_NETWORK_ERROR") from exc
        if payload.get("errors"):
            raise RuntimeError("API_FOOTBALL_RESPONSE_ERROR")
        fixtures.extend(payload.get("response") or [])
        paging = payload.get("paging") or {}
        total_pages = max(1, int(paging.get("total") or 1))
        page += 1
        if page <= total_pages:
            import time
            time.sleep(6.5)
    return fixtures

def main():
    key = os.environ.get("API_FOOTBALL_KEY", "").strip()
    if not key:
        print("Missing API_FOOTBALL_KEY.", file=sys.stderr)
        return 2
    target = yesterday_in_accra()
    fixtures = fetch(key, target)
    report = build_report(fixtures, target)
    OUTPUT.parent.mkdir(parents=True, exist_ok=True)
    OUTPUT.write_text(json.dumps(report, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    final_count = sum(1 for row in report["fixtures"] if row["is_final"])
    print(f"Yesterday results: {report['fixture_count']} fixtures; {final_count} final; date={target}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
