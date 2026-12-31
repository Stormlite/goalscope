#!/usr/bin/env python3
"""GoalScope fixture ingestion and experimental Poisson goals model.

Uses football-data.org current-season competition match history when configured,
otherwise API-Football fixtures and standings. This is an experimental,
transparent baseline—not a calibrated betting model. It withholds estimates
when the underlying sample is insufficient.
"""
import json
import math
import os
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from datetime import datetime, timedelta, timezone
from pathlib import Path

BASE_URL = "https://v3.football.api-sports.io"
OUTPUT = Path("data/predictions.json")
HISTORY = Path("data/prediction-history.jsonl")
MIN_SPLIT_MATCHES = 6
MAX_STANDINGS_REQUESTS = 45
API_FOOTBALL_MIN_REQUEST_INTERVAL = 6.5
SELECTION_THRESHOLD = 80.0
PRIOR_MATCHES = 8.0
MODEL_VERSION = "poisson-scoreline-v0.4.1-recency-experimental"
RECENCY_HALF_LIFE_DAYS = 90.0
# The pick rule is versioned apart from the probability model.
SELECTION_RULE = "p80-lift5-v1"
MIN_LIFT_POINTS = 5.0
NEVER_PICK = {"Over 0.5 goals", "Home over 0.5 goals", "Away over 0.5 goals"}
FIRST_HALF_VERSION = "poisson-firsthalf-v0.1-experimental"
FIRST_HALF_PRIOR_MATCHES = 12.0  # half-time scores are sparser, so shrink harder
UPCOMING_STATUSES = {"NS", "TBD"}
ACTIVE_STATUSES = {"1H", "HT", "2H", "ET", "BT", "P", "LIVE"}
TERMINAL_STATUSES = {"FT", "AET", "PEN", "CANC", "PST", "ABD", "AWD", "WO"}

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
        raise RuntimeError(f"API_FOOTBALL_HTTP_{exc.code}") from exc
    errors = payload.get("errors")
    if errors:
        raise RuntimeError("API_FOOTBALL_RESPONSE_ERROR")
    return payload.get("response") or []

def poisson_probs(lam, max_goals=12):
    probs = [math.exp(-lam)]
    for k in range(1, max_goals + 1):
        probs.append(probs[-1] * lam / k)
    # Keep a final tail bucket so totals remain normalized.
    tail = max(0.0, 1.0 - sum(probs))
    probs[-1] += tail
    return probs

def model_markets(home_lambda, away_lambda):
    """Derive scoreline-based goal, team-total and 1X2 probabilities from one joint score matrix."""
    hp = poisson_probs(home_lambda)
    ap = poisson_probs(away_lambda)
    matrix = [[ph * pa for pa in ap] for ph in hp]
    home_win = sum(matrix[h][a] for h in range(len(hp)) for a in range(len(ap)) if h > a)
    draw = sum(matrix[h][a] for h in range(len(hp)) for a in range(len(ap)) if h == a)
    away_win = sum(matrix[h][a] for h in range(len(hp)) for a in range(len(ap)) if h < a)
    markets = {
        "Home win": home_win,
        "Draw": draw,
        "Away win": away_win,
        "Home or draw": home_win + draw,
        "Draw or away": draw + away_win,
        "Home or away": home_win + away_win,
        "Both teams to score": (1.0 - hp[0]) * (1.0 - ap[0]),
        "Both teams not to score": 1.0 - (1.0 - hp[0]) * (1.0 - ap[0]),
    }
    total = [sum(matrix[h][a] for h in range(len(hp)) for a in range(len(ap)) if h + a == goals)
             for goals in range(len(hp) + len(ap) - 1)]
    for line in (0, 1, 2, 3):
        under_total = sum(total[:line + 1])
        markets[f"Under {line + 0.5:g} goals"] = under_total
        markets[f"Over {line + 0.5:g} goals"] = 1.0 - under_total
        home_under = sum(hp[:line + 1])
        away_under = sum(ap[:line + 1])
        markets[f"Home under {line + 0.5:g} goals"] = home_under
        markets[f"Home over {line + 0.5:g} goals"] = 1.0 - home_under
        markets[f"Away under {line + 0.5:g} goals"] = away_under
        markets[f"Away over {line + 0.5:g} goals"] = 1.0 - away_under
    return {name: probability * 100 for name, probability in markets.items()}

def short_error_code(exc):
    """Return a stable, non-sensitive code for a published provider warning."""
    if isinstance(exc, urllib.error.HTTPError):
        return f"HTTP_{exc.code}"
    if isinstance(exc, urllib.error.URLError):
        return "NETWORK_ERROR"
    if isinstance(exc, TimeoutError):
        return "TIMEOUT"
    message = str(exc)
    if message.startswith(("API_FOOTBALL_HTTP_", "FOOTBALL_DATA_HTTP_", "API_FOOTBALL_RESPONSE_ERROR")):
        return message
    return "PROVIDER_REQUEST_FAILED"

def safe_crest_url(value):
    """Accept real absolute HTTPS team-crest URLs, excluding provider placeholders."""
    if not isinstance(value, str):
        return None
    cleaned = value.strip()
    parsed = urllib.parse.urlsplit(cleaned)
    if parsed.scheme != "https" or not parsed.netloc:
        return None
    # football-data.org uses this generic image when a team's crest is missing.
    if parsed.path.rsplit("/", 1)[-1].lower() == "404.png":
        return None
    return cleaned


def team_crest_url(team):
    """Prefer the provider crest, falling back to its legacy logo field."""
    if not isinstance(team, dict):
        return None
    return safe_crest_url(team.get("crest")) or safe_crest_url(team.get("logo"))


def number(value):
    try:
        return float(value)
    except (TypeError, ValueError):
        return 0.0

def build_league_model(standings_response):
    try:
        rows = standings_response[0]["league"]["standings"][0]
    except (IndexError, KeyError, TypeError):
        return None
    teams = {}
    home_played = away_played = home_goals = away_goals = 0.0
    for row in rows:
        team_id = (row.get("team") or {}).get("id")
        home = row.get("home") or {}
        away = row.get("away") or {}
        hgp = number(home.get("played"))
        agp = number(away.get("played"))
        hgf = number((home.get("goals") or {}).get("for"))
        hga = number((home.get("goals") or {}).get("against"))
        agf = number((away.get("goals") or {}).get("for"))
        aga = number((away.get("goals") or {}).get("against"))
        if team_id is None:
            continue
        teams[team_id] = {
            "home_played": hgp, "home_for": hgf, "home_against": hga,
            "home_weight": hgp, "home_for_weighted": hgf, "home_against_weighted": hga,
            "away_played": agp, "away_for": agf, "away_against": aga,
            "away_weight": agp, "away_for_weighted": agf, "away_against_weighted": aga,
        }
        home_played += hgp
        away_played += agp
        home_goals += hgf
        away_goals += agf
    if home_played <= 0 or away_played <= 0:
        return None
    return {
        "teams": teams,
        "home_avg": home_goals / home_played,
        "away_avg": away_goals / away_played,
    }

def shrink(rate, effective_matches, prior, prior_matches=PRIOR_MATCHES):
    # Empirical-Bayes style shrinkage toward the league average.
    return (rate * effective_matches + prior * prior_matches) / (effective_matches + prior_matches)

def market_outcomes(home, away):
    """Which full-time scoreline markets a final score satisfies."""
    total = home + away
    outcomes = {
        "Home win": home > away, "Draw": home == away, "Away win": away > home,
        "Home or draw": home >= away, "Draw or away": away >= home, "Home or away": home != away,
        "Both teams to score": home > 0 and away > 0,
        "Both teams not to score": home == 0 or away == 0,
    }
    for threshold in (1, 2, 3, 4):
        line = f"{threshold - 0.5:g}"
        for prefix, goals in (("", total), ("Home ", home), ("Away ", away)):
            over, under = ("Over", "Under") if not prefix else ("over", "under")
            outcomes[f"{prefix}{over} {line} goals"] = goals >= threshold
            outcomes[f"{prefix}{under} {line} goals"] = goals < threshold
    return outcomes

def first_half_outcomes(home, away):
    total = home + away
    return {"1H Over 0.5 goals": total >= 1, "1H Over 1.5 goals": total >= 2,
            "1H Home win": home > away, "1H Draw": home == away, "1H Away win": away > home}

def base_rates(scores, outcome_function):
    """Laplace-smoothed share of earlier league matches in which each market happened."""
    results = [outcome_function(int(h), int(a)) for h, a in scores]
    if not results:
        return {}
    return {name: (sum(row[name] for row in results) + 1) / (len(results) + 2) for name in results[0]}

def is_pick(name, probability, rates):
    """probability is 0-100; a pick must also beat the league's usual rate by a margin."""
    if name in NEVER_PICK or name not in rates:
        return False
    return (probability >= SELECTION_THRESHOLD
            and probability - rates[name] * 100 >= MIN_LIFT_POINTS)

def estimate_fixture(fixture, league_models):
    league_id = fixture.get("league_id")
    home_id = fixture.get("home_id")
    away_id = fixture.get("away_id")
    model = league_models.get((league_id, fixture.get("season")))
    if not model:
        return None, "No usable league standings"
    home = model["teams"].get(home_id)
    away = model["teams"].get(away_id)
    if not home or not away:
        return None, "Team missing from league standings"
    home_played = home.get("home_played", 0)
    away_played = away.get("away_played", 0)
    if min(home_played, away_played) < MIN_SPLIT_MATCHES:
        return None, f"Insufficient home/away sample (minimum {MIN_SPLIT_MATCHES} each)"
    h_avg, a_avg = model["home_avg"], model["away_avg"]
    if h_avg <= 0 or a_avg <= 0:
        return None, "Invalid league scoring baseline"
    # Recency-weighted rates use effective sample size for prior shrinkage.
    home_weight = home.get("home_weight", home_played)
    away_weight = away.get("away_weight", away_played)
    home_attack = shrink(home["home_for_weighted"] / home_weight, home_weight, h_avg)
    away_defence = shrink(away["away_against_weighted"] / away_weight, away_weight, h_avg)
    away_attack = shrink(away["away_for_weighted"] / away_weight, away_weight, a_avg)
    home_defence = shrink(home["home_against_weighted"] / home_weight, home_weight, a_avg)
    home_lambda = max(0.15, min(3.8, home_attack * away_defence / h_avg))
    away_lambda = max(0.15, min(3.8, away_attack * home_defence / a_avg))
    markets = model_markets(home_lambda, away_lambda)
    base_rates = model.get("base_rates", {})
    selections = [
        {"market": name, "probability": round(prob, 1),
         "baseline_probability": round(base_rates[name] * 100, 1) if name in base_rates else None,
         "qualifies": is_pick(name, prob, base_rates)}
        for name, prob in markets.items()
    ]
    feature_snapshot = {
        "schema_version": "goalscope-features-v1", "feature_family": "full_time_goals",
        "provider": model.get("provider", "API-Football standings"), "as_of_utc": model.get("as_of_utc"),
        "league_baseline": {"home_goals_per_match": round(h_avg, 6), "away_goals_per_match": round(a_avg, 6)},
        "home_team": {"home_matches": int(home_played), "effective_matches": round(home_weight, 6),
            "weighted_goals_for_per_match": round(home["home_for_weighted"] / home_weight, 6),
            "weighted_goals_against_per_match": round(home["home_against_weighted"] / home_weight, 6),
            "shrunk_attack_rate": round(home_attack, 6), "shrunk_defence_rate": round(home_defence, 6)},
        "away_team": {"away_matches": int(away_played), "effective_matches": round(away_weight, 6),
            "weighted_goals_for_per_match": round(away["away_for_weighted"] / away_weight, 6),
            "weighted_goals_against_per_match": round(away["away_against_weighted"] / away_weight, 6),
            "shrunk_attack_rate": round(away_attack, 6), "shrunk_defence_rate": round(away_defence, 6)},
        "shrinkage_prior_matches": PRIOR_MATCHES, "recency_half_life_days": RECENCY_HALF_LIFE_DAYS,
        "expected_goals": {"home": round(home_lambda, 6), "away": round(away_lambda, 6)},
        "league_market_rates": {name: round(rate, 6) for name, rate in model.get("base_rates", {}).items()},
    }
    return {
        "model": MODEL_VERSION,
        "experimental": True,
        "feature_snapshot": feature_snapshot,
        "home_expected_goals": round(home_lambda, 2),
        "away_expected_goals": round(away_lambda, 2),
        "selections": selections,
        "threshold": SELECTION_THRESHOLD,
        "sample": {
            "home_home_matches": int(home_played),
            "away_away_matches": int(away_played),
            "home_effective_matches": round(home_weight, 2),
            "away_effective_matches": round(away_weight, 2),
            "recency_half_life_days": RECENCY_HALF_LIFE_DAYS,
        },
    }, None


def estimate_first_half(fixture, half_models):
    """Poisson estimate from half-time scores only; never derived from full-time scores."""
    key = (fixture.get("league_id"), fixture.get("season"))
    model = half_models.get(key)
    if not model:
        return None, "No half-time score history"
    home = model["teams"].get(fixture.get("home_id"))
    away = model["teams"].get(fixture.get("away_id"))
    if (not home or not away or
            min(home.get("home_played", 0), away.get("away_played", 0)) < MIN_SPLIT_MATCHES):
        return None, f"Insufficient half-time sample (minimum {MIN_SPLIT_MATCHES} each)"
    h_avg, a_avg = model["home_avg"], model["away_avg"]
    if h_avg <= 0 or a_avg <= 0:
        return None, "Invalid half-time scoring baseline"
    hw, aw = home["home_weight"], away["away_weight"]
    prior = FIRST_HALF_PRIOR_MATCHES
    home_attack = shrink(home["home_for_weighted"] / hw, hw, h_avg, prior)
    away_defence = shrink(away["away_against_weighted"] / aw, aw, h_avg, prior)
    away_attack = shrink(away["away_for_weighted"] / aw, aw, a_avg, prior)
    home_defence = shrink(home["home_against_weighted"] / hw, hw, a_avg, prior)
    home_lambda = max(0.05, min(2.5, home_attack * away_defence / h_avg))
    away_lambda = max(0.05, min(2.5, away_attack * home_defence / a_avg))
    hp, ap = poisson_probs(home_lambda), poisson_probs(away_lambda)
    cells = [(h, a, ph * pa) for h, ph in enumerate(hp) for a, pa in enumerate(ap)]
    markets = {
        "1H Over 0.5 goals": sum(p for h, a, p in cells if h + a >= 1),
        "1H Over 1.5 goals": sum(p for h, a, p in cells if h + a >= 2),
        "1H Home win": sum(p for h, a, p in cells if h > a),
        "1H Draw": sum(p for h, a, p in cells if h == a),
        "1H Away win": sum(p for h, a, p in cells if h < a),
    }
    rates = model.get("base_rates", {})
    feature_snapshot = {
        "schema_version": "goalscope-features-v1", "feature_family": "first_half_goals",
        "provider": model.get("provider", "football-data.org match history"), "as_of_utc": model.get("as_of_utc"),
        "league_baseline": {"home_goals_per_match": round(h_avg, 6), "away_goals_per_match": round(a_avg, 6)},
        "home_team": {"home_matches": int(home.get("home_played", 0)), "effective_matches": round(hw, 6),
            "weighted_goals_for_per_match": round(home["home_for_weighted"] / hw, 6),
            "weighted_goals_against_per_match": round(home["home_against_weighted"] / hw, 6),
            "shrunk_attack_rate": round(home_attack, 6), "shrunk_defence_rate": round(home_defence, 6)},
        "away_team": {"away_matches": int(away.get("away_played", 0)), "effective_matches": round(aw, 6),
            "weighted_goals_for_per_match": round(away["away_for_weighted"] / aw, 6),
            "weighted_goals_against_per_match": round(away["away_against_weighted"] / aw, 6),
            "shrunk_attack_rate": round(away_attack, 6), "shrunk_defence_rate": round(away_defence, 6)},
        "shrinkage_prior_matches": FIRST_HALF_PRIOR_MATCHES,
        "recency_half_life_days": model.get("recency_half_life_days"),
        "expected_goals": {"home": round(home_lambda, 6), "away": round(away_lambda, 6)},
        "league_market_rates": {name: round(rate, 6) for name, rate in rates.items()},
    }
    return {
        "model": FIRST_HALF_VERSION,
        "feature_snapshot": feature_snapshot,
        "home_expected_goals": round(home_lambda, 2),
        "away_expected_goals": round(away_lambda, 2),
        "selections": [{"market": name, "probability": round(p * 100, 1),
                        "baseline_probability": round(rates[name] * 100, 1) if name in rates else None,
                        "qualifies": is_pick(name, p * 100, rates)} for name, p in markets.items()],
    }, None

def football_data_get(token, path, params=None):
    query = urllib.parse.urlencode(params or {})
    url = "https://api.football-data.org/v4/" + path.lstrip("/")
    if query:
        url += "?" + query
    request = urllib.request.Request(
        url, headers={"X-Auth-Token": token, "Accept": "application/json"}
    )
    try:
        for attempt in range(3):
            try:
                with urllib.request.urlopen(request, timeout=35) as response:
                    return json.loads(response.read().decode("utf-8"))
            except urllib.error.HTTPError as exc:
                if exc.code < 500 or attempt == 2:
                    raise
                time.sleep(10 * (attempt + 1))  # temporary provider fault
    except urllib.error.HTTPError as exc:
        raise RuntimeError(f"FOOTBALL_DATA_HTTP_{exc.code}") from exc

def football_data_league_model_from_matches(payload, as_of=None, half_life_days=RECENCY_HALF_LIFE_DAYS, period="full"):
    """Build recency-weighted home/away scoring rates from finished league matches."""
    as_of = as_of or datetime.now(timezone.utc)
    if as_of.tzinfo is None:
        as_of = as_of.replace(tzinfo=timezone.utc)
    teams = {}
    scores = []
    home_weight_total = away_weight_total = home_goals = away_goals = 0.0
    for match in payload.get("matches") or []:
        if match.get("status") != "FINISHED":
            continue
        # A finished score without a parseable UTC timestamp cannot be proven
        # to predate the prediction. Exclude it to prevent temporal leakage.
        if not match.get("utcDate"):
            continue
        try:
            match_date = datetime.fromisoformat(match["utcDate"].replace("Z", "+00:00"))
            if match_date.tzinfo is None:
                match_date = match_date.replace(tzinfo=timezone.utc)
        except (TypeError, ValueError):
            continue
        if match_date > as_of:
            continue
        age_days = max(0.0, (as_of - match_date).total_seconds() / 86400)
        weight = 0.5 ** (age_days / half_life_days) if half_life_days > 0 else 1.0
        score_node = match.get("score") or {}
        if period == "half":
            score = score_node.get("halfTime") or {}
        else:
            score = score_node.get("regularTime") or score_node.get("fullTime") or {}
        hg, ag = score.get("home"), score.get("away")
        home_id = (match.get("homeTeam") or {}).get("id")
        away_id = (match.get("awayTeam") or {}).get("id")
        if home_id is None or away_id is None or hg is None or ag is None:
            continue
        hg, ag = number(hg), number(ag)
        scores.append((hg, ag))
        home = teams.setdefault(home_id, {})
        away = teams.setdefault(away_id, {})
        home["home_played"] = home.get("home_played", 0.0) + 1
        home["home_weight"] = home.get("home_weight", 0.0) + weight
        home["home_for_weighted"] = home.get("home_for_weighted", 0.0) + hg * weight
        home["home_against_weighted"] = home.get("home_against_weighted", 0.0) + ag * weight
        away["away_played"] = away.get("away_played", 0.0) + 1
        away["away_weight"] = away.get("away_weight", 0.0) + weight
        away["away_for_weighted"] = away.get("away_for_weighted", 0.0) + ag * weight
        away["away_against_weighted"] = away.get("away_against_weighted", 0.0) + hg * weight
        home_weight_total += weight
        away_weight_total += weight
        home_goals += hg * weight
        away_goals += ag * weight
    if home_weight_total <= 0 or away_weight_total <= 0:
        return None
    return {
        "teams": teams,
        "home_avg": home_goals / home_weight_total,
        "away_avg": away_goals / away_weight_total,
        "recency_half_life_days": half_life_days,
        "base_rates": base_rates(scores, first_half_outcomes if period == "half" else market_outcomes),
        "provider": "football-data.org",
        "as_of_utc": as_of.astimezone(timezone.utc).isoformat(timespec="seconds"),
    }

def main_football_data(token):
    now = datetime.now(timezone.utc)
    today = now.date()
    tomorrow = today + timedelta(days=1)
    third_day_after_today = today + timedelta(days=3)
    # dateTo is exclusive: include today, tomorrow and the day after tomorrow.
    matches_payload = football_data_get(token, "matches", {
        "dateFrom": today.isoformat(), "dateTo": third_day_after_today.isoformat()
    })
    fixtures, competition_keys = [], []
    for item in matches_payload.get("matches", []):
        status = item.get("status")
        if status not in {"SCHEDULED", "TIMED", "IN_PLAY", "PAUSED", "FINISHED", "POSTPONED", "CANCELLED", "SUSPENDED"}:
            continue
        kickoff_text = item.get("utcDate") or ""
        try:
            kickoff = datetime.fromisoformat(kickoff_text.replace("Z", "+00:00"))
        except ValueError:
            continue
        if kickoff.date() not in {today, tomorrow, today + timedelta(days=2)}:
            continue
        comp = item.get("competition") or {}
        season = item.get("season") or {}
        home, away = item.get("homeTeam") or {}, item.get("awayTeam") or {}
        code = comp.get("code")
        season_key = (season.get("startDate") or str(today.year))[:4]
        row = {
            "id": item.get("id"),
            "day": ("today" if kickoff.date() == today else
                    "tomorrow" if kickoff.date() == tomorrow else "day_after_tomorrow"),
            "competition": comp.get("name") or "Competition unavailable",
            "country": (item.get("area") or {}).get("name", ""),
            "league_id": code,
            "season": season_key,
            "home_id": home.get("id"),
            "away_id": away.get("id"),
            "home_team": home.get("name") or "Home team",
            "away_team": away.get("name") or "Away team",
            "home_team_logo": team_crest_url(home),
            "away_team_logo": team_crest_url(away),
            "kickoff_utc": kickoff.astimezone(timezone.utc).strftime("%Y-%m-%d %H:%M:%S"),
            "status": status,
            "match_status": ("live" if status in {"IN_PLAY", "PAUSED"} else
                             "finished" if status == "FINISHED" else
                             "scheduled" if status in {"SCHEDULED", "TIMED"} else status.lower()),
            "elapsed_minute": None,
            "home_goals": ((item.get("score") or {}).get("fullTime") or {}).get("home"),
            "away_goals": ((item.get("score") or {}).get("fullTime") or {}).get("away"),
            "selections": [],
            "model_status": "pending",
        }
        fixtures.append(row)
        # Standings are meaningful for LEAGUE competitions. Cup formats may
        # return no standings or group-specific tables, so skip those requests.
        key = (code, season_key)
        if comp.get("type") == "LEAGUE" and code and key not in competition_keys:
            competition_keys.append(key)

    league_models, errors = {}, []
    half_models = {}
    backtest_competitions = []
    failed_histories = 0
    league_history_requests = 0
    for code, season_key in competition_keys:
        try:
            # The competition match subresource defaults to the current season.
            # Request completed results once, then derive home/away splits directly.
            time.sleep(6.5)
            history_payload = football_data_get(
                token, f"competitions/{code}/matches",
                {}
            )
            league_history_requests += 1
            backtest_competitions.append({
                "code": code, "season": season_key,
                "name": next((f["competition"] for f in fixtures if f.get("league_id") == code), code),
                "matches": history_payload.get("matches", []),
            })
            half_model = football_data_league_model_from_matches(history_payload, period="half")
            if half_model:
                half_models[(code, season_key)] = half_model
            model = football_data_league_model_from_matches(history_payload)
            if model:
                league_models[(code, season_key)] = model
            else:
                errors.append(f"{code}: no usable finished match scores in current-season history")
        except Exception as exc:
            failed_histories += 1
            errors.append(f"{code}: {short_error_code(exc)}")

    modeled = qualified = 0
    for fixture in fixtures:
        if fixture.get("status") not in {"SCHEDULED", "TIMED"} or datetime.strptime(fixture["kickoff_utc"], "%Y-%m-%d %H:%M:%S").replace(tzinfo=timezone.utc) <= now:
            fixture["model_status"] = "not_applicable_live_or_finished"
            continue
        estimate, reason = estimate_fixture(fixture, league_models)
        if estimate:
            fixture.update(estimate)
            fixture["model_status"] = "experimental_estimate"
            modeled += 1
            qualified += sum(1 for x in estimate["selections"] if x["qualifies"])
        else:
            fixture["model_status"] = "withheld"
            fixture["model_note"] = reason
            fixture["selections"] = []
        first_half, half_reason = estimate_first_half(fixture, half_models)
        if first_half:
            fixture["first_half"] = first_half
            qualified += sum(1 for x in first_half["selections"] if x["qualifies"])
        else:
            fixture["first_half_note"] = half_reason

    for fixture in fixtures:
        for key in ("league_id", "season", "home_id", "away_id"):
            fixture.pop(key, None)

    # Same-season chronological walk-forward comparison uses the already
    # fetched competition payloads, so it adds no provider requests.
    backtest_path = Path("data/backtest.json")
    if failed_histories and backtest_path.exists():
        errors.append("Backtest kept from the last complete run: a league history request failed")
    else:
        try:
            from backtest_goals import build_backtest
            backtest = build_backtest(backtest_competitions)
            backtest_path.parent.mkdir(parents=True, exist_ok=True)
            backtest_path.write_text(json.dumps(backtest, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
            print("Walk-forward backtest competitions:", len(backtest_competitions))
            for version, result in backtest["versions"].items():
                print(version, "evaluated:", result["evaluated_fixtures"], "withheld:", result["withheld_fixtures"])
        except Exception as exc:
            errors.append("Walk-forward backtest: BACKTEST_FAILED")

    generated = datetime.now(timezone.utc).isoformat(timespec="seconds")
    data = {
        "generated_at": generated,
        "timezone": "UTC",
        "provider": "football-data.org",
        "status": "experimental_model",
        "model_version": MODEL_VERSION + "-football-data",
        "selection_threshold_percent": SELECTION_THRESHOLD,
        "selection_rule": SELECTION_RULE,
        "fixture_count": len(fixtures),
        "modeled_fixture_count": modeled,
        "qualified_market_count": qualified,
        "league_match_history_requests": league_history_requests,
        "league_match_history_limit": len(competition_keys),
        "fixtures": fixtures,
        "provider_errors": errors[:10],
        "note": "Experimental Poisson estimates from finished current-season match scores in the free football-data.org coverage. Scores may be delayed. Estimates are not calibrated or guaranteed.",
    }
    HISTORY.parent.mkdir(parents=True, exist_ok=True)
    existing = set()
    if HISTORY.exists():
        for line in HISTORY.read_text(encoding="utf-8").splitlines():
            try:
                record = json.loads(line)
                existing.add((record.get("fixture_id"), record.get("model_version")))
            except json.JSONDecodeError as exc:
                raise RuntimeError(f"Corrupt line in {HISTORY}; repair it before appending") from exc
    new_records = []
    for fixture in fixtures:
        estimates = []
        if fixture.get("model_status") == "experimental_estimate":
            estimates.append((MODEL_VERSION + "-football-data", fixture))
        if fixture.get("first_half"):
            estimates.append((FIRST_HALF_VERSION + "-football-data", fixture["first_half"]))
        for version, estimate in estimates:
            if (fixture.get("id"), version) in existing:
                continue
            new_records.append({
                "fixture_id": fixture.get("id"),
                "kickoff_utc": fixture.get("kickoff_utc"),
                "competition": fixture.get("competition"),
                "home_team": fixture.get("home_team"),
                "away_team": fixture.get("away_team"),
                "home_team_logo": fixture.get("home_team_logo") or fixture.get("home_logo"),
                "away_team_logo": fixture.get("away_team_logo") or fixture.get("away_logo"),
                "recorded_at": generated,
                "model_version": version,
                "selection_rule": SELECTION_RULE,
                "experimental": True,
                "home_expected_goals": estimate.get("home_expected_goals"),
                "away_expected_goals": estimate.get("away_expected_goals"),
                "feature_snapshot": {**estimate.get("feature_snapshot", {}), "captured_at_utc": generated},
                "selections": estimate.get("selections", []),
            })
    if new_records:
        with HISTORY.open("a", encoding="utf-8") as handle:
            for record in new_records:
                handle.write(json.dumps(record, ensure_ascii=False) + "\n")
    data["history_records_added"] = len(new_records)
    OUTPUT.parent.mkdir(parents=True, exist_ok=True)
    OUTPUT.write_text(json.dumps(data, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    print(f"Provider: football-data.org | Fixtures: {len(fixtures)} | Modeled: {modeled} | Qualified markets: {qualified} | League histories loaded: {len(league_models)}")
    if errors:
        print("Provider warnings: " + " | ".join(errors[:3]))
    return 0

def main():
    football_data_token = os.environ.get("FOOTBALL_DATA_API_KEY", "").strip()
    if football_data_token:
        return main_football_data(football_data_token)
    api_key = os.environ.get("API_FOOTBALL_KEY", "").strip()
    if not api_key:
        print("Missing API_FOOTBALL_KEY Actions secret.")
        return 2
    now = datetime.now(timezone.utc)
    today = now.date()
    tomorrow = today + timedelta(days=1)
    day_after_tomorrow = today + timedelta(days=2)
    raw = []
    for index, fixture_date in enumerate((today, tomorrow, day_after_tomorrow)):
        if index:
            time.sleep(API_FOOTBALL_MIN_REQUEST_INTERVAL)
        raw.extend(api_get(api_key, "fixtures", {
            "date": fixture_date.isoformat(), "timezone": "UTC"
        }))
    fixtures = []
    league_keys = []
    for item in raw:
        fixture = item.get("fixture") or {}
        status = (fixture.get("status") or {}).get("short") or "NS"
        kickoff_text = fixture.get("date") or ""
        try:
            kickoff = datetime.fromisoformat(kickoff_text.replace("Z", "+00:00"))
        except ValueError:
            continue
        if status not in UPCOMING_STATUSES | ACTIVE_STATUSES | TERMINAL_STATUSES:
            continue
        if kickoff.date() not in {today, tomorrow, day_after_tomorrow}:
            continue
        teams = item.get("teams") or {}
        league = item.get("league") or {}
        home, away = teams.get("home") or {}, teams.get("away") or {}
        row = {
            "id": fixture.get("id"),
            "day": ("today" if kickoff.date() == today else
                    "tomorrow" if kickoff.date() == tomorrow else "day_after_tomorrow"),
            "competition": league.get("name") or "Competition unavailable",
            "country": league.get("country") or "",
            "league_id": league.get("id"),
            "season": league.get("season"),
            "home_id": home.get("id"),
            "away_id": away.get("id"),
            "home_team": home.get("name") or "Home team",
            "away_team": away.get("name") or "Away team",
            "kickoff_utc": kickoff.astimezone(timezone.utc).strftime("%Y-%m-%d %H:%M:%S"),
            "status": status,
            "match_status": ("live" if status in ACTIVE_STATUSES else
                             "finished" if status in {"FT", "AET", "PEN"} else
                             "scheduled" if status in UPCOMING_STATUSES else status.lower()),
            "elapsed_minute": (fixture.get("status") or {}).get("elapsed"),
            "home_goals": (item.get("goals") or {}).get("home"),
            "away_goals": (item.get("goals") or {}).get("away"),
            "selections": [],
            "model_status": "pending",
        }
        fixtures.append(row)
        key = (row["league_id"], row["season"])
        if key[0] and key[1] is not None and key not in league_keys:
            league_keys.append(key)

    league_models = {}
    errors = []
    for key in league_keys[:MAX_STANDINGS_REQUESTS]:
        try:
            time.sleep(API_FOOTBALL_MIN_REQUEST_INTERVAL)
            response = api_get(api_key, "standings", {"league": key[0], "season": key[1]})
            model = build_league_model(response)
            if model:
                league_models[key] = model
        except Exception as exc:
            errors.append(f"League {key[0]} season {key[1]}: {short_error_code(exc)}")
        

    modeled = 0
    qualified = 0
    for fixture in fixtures:
        if fixture.get("status") not in UPCOMING_STATUSES or datetime.strptime(fixture["kickoff_utc"], "%Y-%m-%d %H:%M:%S").replace(tzinfo=timezone.utc) <= now:
            fixture["model_status"] = "not_applicable_live_or_finished"
            continue
        estimate, reason = estimate_fixture(fixture, league_models)
        if estimate:
            fixture.update(estimate)
            fixture["model_status"] = "experimental_estimate"
            modeled += 1
            qualified += sum(1 for selection in estimate["selections"] if selection["qualifies"])
        else:
            fixture["model_status"] = "withheld"
            fixture["model_note"] = reason
            fixture["selections"] = []

    for fixture in fixtures:
        fixture.pop("league_id", None)
        fixture.pop("season", None)
        fixture.pop("home_id", None)
        fixture.pop("away_id", None)

    data = {
        "generated_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "timezone": "UTC",
        "provider": "API-Football",
        "status": "experimental_model",
        "model_version": MODEL_VERSION,
        "selection_threshold_percent": SELECTION_THRESHOLD,
        "selection_rule": SELECTION_RULE,
        "fixture_count": len(fixtures),
        "modeled_fixture_count": modeled,
        "qualified_market_count": qualified,
        "league_standings_requests": len(league_models),
        "league_standings_limit": MAX_STANDINGS_REQUESTS,
        "fixtures": fixtures,
        "provider_errors": errors[:10],
        "note": "Experimental Poisson estimates from current league home/away standings. Not calibrated or proven; no result is guaranteed. Selections are marked by the configured probability threshold.",
    }
    HISTORY.parent.mkdir(parents=True, exist_ok=True)
    existing = set()
    if HISTORY.exists():
        for line in HISTORY.read_text(encoding="utf-8").splitlines():
            try:
                record = json.loads(line)
                existing.add((record.get("fixture_id"), record.get("model_version")))
            except json.JSONDecodeError as exc:
                raise RuntimeError(f"Corrupt line in {HISTORY}; repair it before appending") from exc
    new_records = []
    for fixture in fixtures:
        if fixture.get("model_status") != "experimental_estimate":
            continue
        key = (fixture.get("id"), MODEL_VERSION)
        if key in existing:
            continue
        new_records.append({
            "fixture_id": fixture.get("id"),
            "kickoff_utc": fixture.get("kickoff_utc"),
            "competition": fixture.get("competition"),
            "home_team": fixture.get("home_team"),
            "away_team": fixture.get("away_team"),
            "home_team_logo": fixture.get("home_team_logo") or fixture.get("home_logo"),
            "away_team_logo": fixture.get("away_team_logo") or fixture.get("away_logo"),
            "recorded_at": data["generated_at"],
            "model_version": MODEL_VERSION,
            "selection_rule": SELECTION_RULE,
            "experimental": True,
            "home_expected_goals": fixture.get("home_expected_goals"),
            "away_expected_goals": fixture.get("away_expected_goals"),
            "feature_snapshot": {**fixture.get("feature_snapshot", {}), "captured_at_utc": data["generated_at"]},
            "selections": fixture.get("selections", []),
        })
    if new_records:
        with HISTORY.open("a", encoding="utf-8") as handle:
            for record in new_records:
                handle.write(json.dumps(record, ensure_ascii=False) + "\n")
    data["history_records_added"] = len(new_records)
    OUTPUT.parent.mkdir(parents=True, exist_ok=True)
    OUTPUT.write_text(json.dumps(data, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    print(f"Fixtures: {len(fixtures)} | Modeled: {modeled} | Threshold-qualified markets: {qualified} | History records added: {len(new_records)} | League histories loaded: {len(league_models)}")
    if errors:
        print("Provider warnings: " + " | ".join(errors[:3]))
    return 0

if __name__ == "__main__":
    sys.exit(main())
