#!/usr/bin/env python3
"""Collect post-match attacking-pressure data without changing GoalScope predictions.

The collector runs only when football-data.org is the fixture provider. This
avoids consuming the API-Football quota already reserved for the API-Football
fixture/standings fallback. It makes at most one date lookup and one batched
statistics request per refresh.
"""
import json
import os
import re
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

BASE_URL = "https://v3.football.api-sports.io"
PREDICTIONS = Path("data/predictions.json")
ARCHIVE = Path("data/attacking-pressure.json")
MAX_FIXTURES_PER_BATCH = 20
MAX_FIXTURES_PER_REFRESH = 20
MIN_REQUEST_INTERVAL = 6.5
RETENTION_DAYS = 30
TEAM_SUFFIXES = {"fc", "afc", "cf", "sc", "club", "football", "women", "wfc"}

def utc_now():
    return datetime.now(timezone.utc)

def parse_datetime(value):
    if not value:
        return None
    try:
        parsed = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
        return parsed.replace(tzinfo=timezone.utc) if parsed.tzinfo is None else parsed.astimezone(timezone.utc)
    except (TypeError, ValueError):
        return None

def normalize_team_name(value):
    text = str(value or "").lower()
    tokens = re.findall(r"[a-z0-9]+", text)
    while tokens and tokens[-1] in TEAM_SUFFIXES:
        tokens.pop()
    if tokens and tokens[0] in {"fc", "afc", "cf", "sc"}:
        tokens.pop(0)
    return " ".join(tokens)

def api_get(api_key, endpoint, params):
    query = urllib.parse.urlencode(params)
    request = urllib.request.Request(
        f"{BASE_URL}/{endpoint}?{query}",
        headers={"x-apisports-key": api_key, "Accept": "application/json"},
    )
    try:
        with urllib.request.urlopen(request, timeout=35) as response:
            payload = json.loads(response.read().decode("utf-8"))
            remaining = response.headers.get("x-ratelimit-requests-remaining")
    except urllib.error.HTTPError as exc:
        raise RuntimeError(f"API_FOOTBALL_HTTP_{exc.code}") from exc
    except urllib.error.URLError as exc:
        raise RuntimeError("API_FOOTBALL_NETWORK_ERROR") from exc
    if payload.get("errors"):
        raise RuntimeError("API_FOOTBALL_RESPONSE_ERROR")
    return payload.get("response") or [], remaining

def short_error_code(exc):
    message = str(exc)
    if message.startswith("API_FOOTBALL_HTTP_"):
        return message
    if message in {"API_FOOTBALL_NETWORK_ERROR", "API_FOOTBALL_RESPONSE_ERROR"}:
        return message
    if isinstance(exc, TimeoutError):
        return "TIMEOUT"
    return "PROVIDER_REQUEST_FAILED"

def load_json(path, default):
    if not path.exists():
        return default
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except json.JSONDecodeError as exc:
        raise RuntimeError(f"Invalid JSON in {path}") from exc

def save_json(path, payload):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(payload, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")

def is_finished(fixture):
    return fixture.get("match_status") == "finished" or fixture.get("status") in {
        "FINISHED", "FT", "AET", "PEN"
    }

def match_provider_fixtures(fixtures, provider_fixtures, target_date):
    """Map by exact normalized home/away names and a kickoff within 2 hours.

    Ambiguous or fuzzy name matches are deliberately rejected.
    """
    candidates = []
    for fixture in fixtures:
        kickoff = parse_datetime(fixture.get("kickoff_utc"))
        if not is_finished(fixture) or not kickoff or kickoff.date() != target_date:
            continue
        home = normalize_team_name(fixture.get("home_team"))
        away = normalize_team_name(fixture.get("away_team"))
        if home and away:
            candidates.append((fixture, kickoff, home, away))
    mapped = {}
    used_provider_ids = set()
    for fixture, kickoff, home, away in candidates:
        matches = []
        for provider_item in provider_fixtures:
            provider_fixture = provider_item.get("fixture") or {}
            provider_date = parse_datetime(provider_fixture.get("date"))
            provider_teams = provider_item.get("teams") or {}
            provider_home = normalize_team_name((provider_teams.get("home") or {}).get("name"))
            provider_away = normalize_team_name((provider_teams.get("away") or {}).get("name"))
            provider_id = provider_fixture.get("id")
            if not provider_id or provider_id in used_provider_ids or not provider_date:
                continue
            if provider_date.date() != target_date:
                continue
            if home != provider_home or away != provider_away:
                continue
            delta = abs((provider_date - kickoff).total_seconds())
            if delta <= 2 * 60 * 60:
                matches.append((delta, provider_item))
        matches.sort(key=lambda pair: pair[0])
        if not matches:
            continue
        if len(matches) > 1 and matches[1][0] - matches[0][0] < 5 * 60:
            continue
        chosen = matches[0][1]
        provider_id = (chosen.get("fixture") or {}).get("id")
        mapped[str(fixture.get("id"))] = chosen
        used_provider_ids.add(provider_id)
    return mapped

def numeric_value(value):
    if value is None or value == "":
        return None
    if isinstance(value, str):
        value = value.strip().replace("%", "")
    try:
        result = float(value)
    except (TypeError, ValueError):
        return None
    if result < 0:
        return None
    return result

def integer_value(value):
    number = numeric_value(value)
    return int(number) if number is not None and number.is_integer() else number

def extract_pressure_record(feed_fixture, provider_item, captured_at):
    """Normalize API-Football embedded team and player statistics."""
    provider_fixture = provider_item.get("fixture") or {}
    provider_teams = provider_item.get("teams") or {}
    home_id = (provider_teams.get("home") or {}).get("id")
    away_id = (provider_teams.get("away") or {}).get("id")
    teams = {
        "home": {"shots_total": None, "shots_on_target": None, "corners": None,
                 "crosses": None, "possession_pct": None, "dangerous_attacks": None,
                 "final_third_entries": None},
        "away": {"shots_total": None, "shots_on_target": None, "corners": None,
                 "crosses": None, "possession_pct": None, "dangerous_attacks": None,
                 "final_third_entries": None},
    }
    metric_names = {
        "Total Shots": "shots_total",
        "Shots on Goal": "shots_on_target",
        "Shots on Target": "shots_on_target",
        "Corner Kicks": "corners",
        "Crosses": "crosses",
        "Ball Possession": "possession_pct",
    }
    available = 0
    for block in provider_item.get("statistics") or []:
        team_id = (block.get("team") or {}).get("id")
        side = "home" if team_id == home_id else "away" if team_id == away_id else None
        if not side:
            continue
        for stat in block.get("statistics") or []:
            key = metric_names.get(stat.get("type"))
            if not key:
                continue
            value = numeric_value(stat.get("value"))
            if key == "possession_pct" and value is not None and value > 100:
                value = None
            teams[side][key] = integer_value(value) if key != "possession_pct" else value
            if value is not None:
                available += 1

    players = []
    for block in provider_item.get("players") or []:
        team_id = (block.get("team") or {}).get("id")
        side = "home" if team_id == home_id else "away" if team_id == away_id else None
        if not side:
            continue
        for player_block in block.get("players") or []:
            player = player_block.get("player") or {}
            stats_list = player_block.get("statistics") or []
            stat = stats_list[0] if stats_list else {}
            shots = stat.get("shots") or {}
            total = integer_value(shots.get("total"))
            on_target = integer_value(shots.get("on"))
            if total is None and on_target is None:
                continue
            if total is not None and on_target is not None and on_target > total:
                on_target = None
            players.append({
                "team_side": side,
                "player_id": player.get("id"),
                "player_name": player.get("name") or "Unknown player",
                "minutes": integer_value((stat.get("games") or {}).get("minutes")),
                "shots_total": total,
                "shots_on_target": on_target,
            })

    if not available and not players:
        return None
    all_values_present = all(
        teams[side][key] is not None
        for side in ("home", "away")
        for key in ("shots_total", "shots_on_target", "corners", "crosses", "possession_pct", "dangerous_attacks", "final_third_entries")
    )
    return {
        "schema_version": "goalscope-attacking-pressure-v1",
        "status": "available" if all_values_present else "partial",
        "provider": "API-Football",
        "captured_at_utc": captured_at,
        "source_fixture_id": provider_fixture.get("id"),
        "source_match_status": (provider_fixture.get("status") or {}).get("short"),
        "teams": teams,
        "players": players,
    }

def trim_archive(archive, now):
    cutoff = now - timedelta(days=RETENTION_DAYS)
    retained = {}
    for key, record in (archive.get("fixtures") or {}).items():
        kickoff = parse_datetime(record.get("kickoff_utc"))
        if kickoff and kickoff >= cutoff:
            retained[str(key)] = record
    archive["fixtures"] = retained

def attach_archive(data, archive):
    records = archive.get("fixtures") or {}
    for fixture in data.get("fixtures") or []:
        record = records.get(str(fixture.get("id")))
        if record:
            fixture["attacking_pressure"] = record

def collect(data, archive, api_key, now=None, request_fn=None, sleep_fn=None):
    now = now or utc_now()
    request_fn = request_fn or api_get
    sleep_fn = sleep_fn or time.sleep
    archive.setdefault("schema_version", "goalscope-attacking-pressure-archive-v1")
    archive.setdefault("fixtures", {})
    trim_archive(archive, now)
    metadata = {
        "provider": "API-Football",
        "last_attempt_utc": now.isoformat(timespec="seconds"),
        "status": "skipped",
        "new_records": 0,
    }
    if data.get("provider") != "football-data.org":
        metadata["reason"] = "quota_protection_primary_provider_is_api_football"
        attach_archive(data, archive)
        data["attacking_pressure_collection"] = metadata
        return data, archive
    if not api_key:
        metadata["reason"] = "api_football_key_not_configured"
        attach_archive(data, archive)
        data["attacking_pressure_collection"] = metadata
        return data, archive

    today = now.date()
    eligible = []
    for fixture in data.get("fixtures") or []:
        kickoff = parse_datetime(fixture.get("kickoff_utc"))
        if (is_finished(fixture) and kickoff and kickoff.date() == today
                and str(fixture.get("id")) not in archive["fixtures"]):
            eligible.append(fixture)
    if not eligible:
        metadata["reason"] = "no_uncollected_finished_fixtures_today"
        attach_archive(data, archive)
        data["attacking_pressure_collection"] = metadata
        return data, archive

    try:
        provider_fixtures, remaining = request_fn(api_key, "fixtures", {
            "date": today.isoformat(), "timezone": "UTC"
        })
        metadata["requests_remaining_after_lookup"] = remaining
        mapped = match_provider_fixtures(eligible, provider_fixtures, today)
        if not mapped:
            metadata["reason"] = "no_exact_provider_fixture_matches"
            attach_archive(data, archive)
            data["attacking_pressure_collection"] = metadata
            return data, archive

        # The provider supports up to 20 fixture IDs in one batched lookup.
        chosen_ids = list(mapped.keys())[:MAX_FIXTURES_PER_REFRESH]
        provider_ids = [
            str((mapped[key].get("fixture") or {}).get("id"))
            for key in chosen_ids
        ]
        sleep_fn(MIN_REQUEST_INTERVAL)
        stats_items, remaining = request_fn(api_key, "fixtures", {
            "ids": "-".join(provider_ids)
        })
        metadata["requests_remaining_after_stats"] = remaining
        captured = now.isoformat(timespec="seconds")
        response_by_id = {
            str((item.get("fixture") or {}).get("id")): item
            for item in stats_items
        }
        for feed_id in chosen_ids:
            provider_item = mapped[feed_id]
            provider_id = str((provider_item.get("fixture") or {}).get("id"))
            full_item = response_by_id.get(provider_id, provider_item)
            feed_fixture = next((f for f in eligible if str(f.get("id")) == feed_id), {})
            record = extract_pressure_record(feed_fixture, full_item, captured)
            if record:
                record["fixture_id"] = feed_fixture.get("id")
                record["kickoff_utc"] = feed_fixture.get("kickoff_utc")
                record["home_team"] = feed_fixture.get("home_team")
                record["away_team"] = feed_fixture.get("away_team")
                archive["fixtures"][feed_id] = record
                metadata["new_records"] += 1
        metadata["status"] = "updated" if metadata["new_records"] else "partial"
        if not metadata["new_records"]:
            metadata["reason"] = "provider_returned_no_event_statistics"
    except Exception as exc:  # Keep the fixture/results pipeline healthy if stats are unavailable.
        metadata["status"] = "error"
        metadata["error_code"] = short_error_code(exc)

    archive["generated_at"] = now.isoformat(timespec="seconds")
    attach_archive(data, archive)
    data["attacking_pressure_collection"] = metadata
    return data, archive

def main():
    if not PREDICTIONS.exists():
        print("Missing data/predictions.json; nothing to collect.")
        return 0
    data = load_json(PREDICTIONS, {})
    archive = load_json(ARCHIVE, {
        "schema_version": "goalscope-attacking-pressure-archive-v1",
        "fixtures": {},
    })
    updated, archive = collect(
        data, archive, os.environ.get("API_FOOTBALL_KEY", "").strip()
    )
    save_json(ARCHIVE, archive)
    save_json(PREDICTIONS, updated)
    metadata = updated.get("attacking_pressure_collection") or {}
    print(
        "Attacking pressure:", metadata.get("status"),
        "| records:", metadata.get("new_records", 0),
        "| reason:", metadata.get("reason") or metadata.get("error_code") or "none",
    )
    return 0

if __name__ == "__main__":
    sys.exit(main())
