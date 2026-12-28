#!/usr/bin/env python3
"""Chronological walk-forward evaluation for GoalScope's experimental goals models."""
import json
import math
from datetime import datetime, timedelta, timezone
from pathlib import Path

import update_fixtures as uf

OUTPUT = Path("data/backtest.json")
VERSIONS = {
    "poisson-home-away-v0.2-equal-weight-backtest": 0.0,
    "poisson-scoreline-v0.4.1-recency-backtest": uf.RECENCY_HALF_LIFE_DAYS,
}

def parse_date(value):
    if not value:
        return None
    try:
        dt = datetime.fromisoformat(value.replace("Z", "+00:00"))
        return dt if dt.tzinfo else dt.replace(tzinfo=timezone.utc)
    except (TypeError, ValueError):
        return None

def matches_before(matches, cutoff):
    """Return only timestamped, completed results strictly before a target kickoff."""
    eligible = []
    for match in matches:
        kickoff = parse_date(match.get("utcDate"))
        if match.get("status") == "FINISHED" and kickoff is not None and kickoff < cutoff:
            eligible.append(match)
    return eligible

def market_outcomes(home, away):
    total = home + away
    outcomes = {
        "Home win": home > away,
        "Draw": home == away,
        "Away win": away > home,
        "Home or draw": home >= away,
        "Draw or away": away >= home,
        "Home or away": home != away,
        "Both teams to score": home > 0 and away > 0,
        "Both teams not to score": home == 0 or away == 0,
    }
    for line in (0, 1, 2, 3):
        threshold = line + 1
        outcomes[f"Over {line + 0.5:g} goals"] = total >= threshold
        outcomes[f"Under {line + 0.5:g} goals"] = total < threshold
        outcomes[f"Home over {line + 0.5:g} goals"] = home >= threshold
        outcomes[f"Home under {line + 0.5:g} goals"] = home < threshold
        outcomes[f"Away over {line + 0.5:g} goals"] = away >= threshold
        outcomes[f"Away under {line + 0.5:g} goals"] = away < threshold
    return outcomes

def score_90(match):
    score = match.get("score") or {}
    node = score.get("regularTime") or score.get("fullTime") or {}
    h, a = node.get("home"), node.get("away")
    if not isinstance(h, int) or not isinstance(a, int) or h < 0 or a < 0:
        return None
    return h, a

def metric(rows):
    n = len(rows)
    if not n:
        return {"sample_size": 0, "accuracy_percent": None, "brier_score": None, "log_loss": None}
    hits = sum(1 for p, y in rows if (p >= 0.5) == y)
    brier = sum((p-y)**2 for p, y in rows) / n
    eps = 1e-15
    logloss = -sum(y*math.log(max(eps,min(1-eps,p))) + (1-y)*math.log(max(eps,min(1-eps,1-p))) for p,y in rows) / n
    return {"sample_size": n, "accuracy_percent": round(hits/n*100,2),
            "brier_score": round(brier,5), "log_loss": round(logloss,5)}

def base_rates(prior_matches):
    """Laplace-smoothed league frequencies using only matches before the target kickoff."""
    results = [market_outcomes(*score_90(match)) for match in prior_matches
               if score_90(match) is not None]
    if not results:
        return {}
    return {name: (sum(row[name] for row in results) + 1) / (len(results) + 2)
            for name in results[0]}

def evaluate_competition(code, season, matches):
    finished = []
    for match in matches:
        if match.get("status") != "FINISHED" or score_90(match) is None:
            continue
        kickoff = parse_date(match.get("utcDate"))
        home_id = (match.get("homeTeam") or {}).get("id")
        away_id = (match.get("awayTeam") or {}).get("id")
        if kickoff is None or home_id is None or away_id is None:
            continue
        finished.append((kickoff, match, home_id, away_id))
    finished.sort(key=lambda item: item[0])
    output = {version: {"markets": {}, "evaluated_fixtures": 0, "withheld_fixtures": 0, "_rows": {}}
              for version in VERSIONS}
    for kickoff, target, home_id, away_id in finished:
        # Strictly earlier than kickoff: the target match cannot enter its own training sample.
        cutoff = kickoff - timedelta(microseconds=1)
        for version, half_life in VERSIONS.items():
            prior_matches = matches_before(matches, cutoff)
            model = uf.football_data_league_model_from_matches(
                {"matches": prior_matches}, as_of=cutoff, half_life_days=half_life
            )
            fixture = {"league_id": code, "season": season,
                       "home_id": home_id, "away_id": away_id}
            estimate, _reason = uf.estimate_fixture(fixture, {(code, season): model} if model else {})
            if not estimate:
                output[version]["withheld_fixtures"] += 1
                continue
            output[version]["evaluated_fixtures"] += 1
            goals = score_90(target)
            actual = market_outcomes(*goals)
            block = output[version]["markets"]
            baseline = base_rates(prior_matches)
            for selection in estimate["selections"]:
                name = selection["market"]
                item = block.setdefault(name, {"all": [], "qualifying": [], "baseline": []})
                row = {"p": selection["probability"] / 100.0, "y": actual[name]}
                item["all"].append(row)
                if selection["qualifies"]:
                    item["qualifying"].append(row)
                if name in baseline:
                    item["baseline"].append({"p": baseline[name], "y": actual[name]})
    for version, result in output.items():
        result["_rows"] = {
            market: {
                group: [(row["p"], row["y"]) for row in block[group]]
                for group in ("all", "qualifying", "baseline")
            }
            for market, block in result["markets"].items()
        }
        result["markets"] = {
            market: {
                "all_predictions": metric([(x["p"],x["y"]) for x in block["all"]]),
                "qualifying_picks": metric([(x["p"],x["y"]) for x in block["qualifying"]]),
                "baseline": metric([(x["p"],x["y"]) for x in block["baseline"]]),
            }
            for market, block in sorted(result["markets"].items())
        }
    return output

def build_backtest(competitions, generated_at=None):
    aggregate = {version: {"markets": {}, "evaluated_fixtures": 0, "withheld_fixtures": 0, "_rows": {}}
                 for version in VERSIONS}
    comp_results = []
    for comp in competitions:
        code, season = comp.get("code"), comp.get("season")
        result = evaluate_competition(code, season, comp.get("matches") or [])
        # Do not expose raw row arrays in the public per-competition report.
        public_result = {
            version: {key: value for key, value in values.items() if key != "_rows"}
            for version, values in result.items()
        }
        comp_results.append({"competition": comp.get("name") or code, "code": code,
                             "season": season, "result": public_result})
        for version, values in result.items():
            dest = aggregate[version]
            dest["evaluated_fixtures"] += values["evaluated_fixtures"]
            dest["withheld_fixtures"] += values["withheld_fixtures"]
            for market, groups in values["_rows"].items():
                target = dest["_rows"].setdefault(market, {"all": [], "qualifying": [], "baseline": []})
                target["all"].extend(groups["all"])
                target["qualifying"].extend(groups["qualifying"])
                target["baseline"].extend(groups["baseline"])
    for version, values in aggregate.items():
        values["markets"] = {
            market: {
                "all_predictions": metric(groups["all"]),
                "qualifying_picks": metric(groups["qualifying"]),
                "baseline": metric(groups["baseline"]),
            }
            for market, groups in sorted(values["_rows"].items())
        }
        del values["_rows"]
    return {
        "generated_at": generated_at or datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "method": "Chronological walk-forward; each fixture is predicted only from finished matches with kickoff strictly earlier than its own. 90-minute outcomes only.",
        "provider": "football-data.org",
        "coverage": "Only competitions and current-season match history returned by the configured free-tier provider; not global coverage.",
        "versions": aggregate,
        "competitions": comp_results,
        "limitations": [
            "This is a retrospective same-season walk-forward evaluation, not a guarantee of future performance.",
            "No lineups, injuries, suspensions, odds, schedule congestion or opponent-strength features are included.",
            "Historical coverage and competition availability are limited by the free data provider.",
            "Model versions are compared on the same available fixture sample; insufficient pre-match samples are withheld.",
            "Baseline: each league's prior market frequency, evaluated on the same fixtures as the model.",
            "A small sample cannot establish predictive skill; report sample sizes and uncertainty."
        ]
    }

def main():
    source = Path("data/backtest-input.json")
    if not source.exists():
        print("Missing data/backtest-input.json; no backtest inputs were produced.")
        return 2
    payload = json.loads(source.read_text(encoding="utf-8"))
    result = build_backtest(payload.get("competitions") or [])
    OUTPUT.parent.mkdir(parents=True, exist_ok=True)
    OUTPUT.write_text(json.dumps(result, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    print("Backtest competitions:", len(result["competitions"]))
    for version, block in result["versions"].items():
        print(version, "evaluated:", block["evaluated_fixtures"], "withheld:", block["withheld_fixtures"])
    return 0

if __name__ == "__main__":
    raise SystemExit(main())
