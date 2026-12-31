#!/usr/bin/env python3
"""Build a seven-day browser history and a compact, permanent evaluation dataset."""
import json
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

HISTORY = Path("data/prediction-history.jsonl")
SETTLEMENTS = Path("data/prediction-settlements.json")
OUTPUT = Path("data/history.json")
EVALUATION_OUTPUT = Path("data/model-evaluation.jsonl")
HISTORY_WINDOW_DAYS = 7


def parse_day(value):
    if not isinstance(value, str) or not value.strip():
        return None
    try:
        parsed = datetime.fromisoformat(value.replace(" ", "T").replace("Z", "+00:00"))
        if parsed.tzinfo is None:
            parsed = parsed.replace(tzinfo=timezone.utc)
        return parsed.astimezone(timezone.utc).date()
    except (ValueError, TypeError):
        return None


def build_evaluation_rows(records, settlements):
    """Flatten settled prediction probabilities into one compact row per market estimate."""
    fixtures = settlements.get("fixtures", settlements)
    rows = []
    for record in records:
        settlement = fixtures.get(str(record.get("fixture_id")), {})
        if settlement.get("settlement_status") != "settled":
            continue
        outcomes = settlement.get("outcomes") or {}
        for selection in record.get("selections", []):
            market = selection.get("market")
            if market not in outcomes:
                continue
            try:
                probability = float(selection["probability"])
            except (KeyError, TypeError, ValueError):
                continue
            if not 0 <= probability <= 100:
                continue
            rows.append({
                "fixture_id": record.get("fixture_id"),
                "kickoff_utc": record.get("kickoff_utc"),
                "competition": record.get("competition"),
                "home_team": record.get("home_team"),
                "away_team": record.get("away_team"),
                "model_version": record.get("model_version", "unknown"),
                "selection_rule": record.get("selection_rule"),
                "experimental": record.get("experimental", True),
                "home_expected_goals": record.get("home_expected_goals"),
                "away_expected_goals": record.get("away_expected_goals"),
                "feature_snapshot": record.get("feature_snapshot"),
                "market": market,
                "predicted_probability": round(probability / 100, 6),
                "baseline_probability": (
                    round(float(selection["baseline_probability"]) / 100, 6)
                    if isinstance(selection.get("baseline_probability"), (int, float))
                    and 0 <= float(selection["baseline_probability"]) <= 100 else None
                ),
                "actual_outcome": bool(outcomes[market]),
                "qualifies": bool(selection.get("qualifies")),
                "settled_at": settlement.get("settled_at"),
            })
    rows.sort(key=lambda row: (
        row.get("kickoff_utc") or "", str(row.get("fixture_id")),
        row.get("model_version") or "", row.get("market") or ""
    ))
    return rows


def build_history(records, settlements, generated_at=None, as_of=None):
    fixtures = settlements.get("fixtures", settlements)
    now = as_of or datetime.now(timezone.utc)
    if isinstance(now, date) and not isinstance(now, datetime):
        today = now
    else:
        if now.tzinfo is None:
            now = now.replace(tzinfo=timezone.utc)
        today = now.astimezone(timezone.utc).date()
    first_day = today - timedelta(days=HISTORY_WINDOW_DAYS - 1)
    rows = []
    for record in records:
        kickoff_day = parse_day(record.get("kickoff_utc"))
        if kickoff_day is None or not first_day <= kickoff_day <= today:
            continue
        fixture_id = str(record.get("fixture_id"))
        settlement = fixtures.get(fixture_id, {})
        status = settlement.get("settlement_status", "pending")
        outcomes = settlement.get("outcomes") or {}
        selections = []
        for selection in record.get("selections", []):
            market = selection.get("market")
            actual = outcomes.get(market)
            result = None if status != "settled" or actual is None else ("won" if actual else "lost")
            selections.append({**selection, "result": result})
        rows.append({
            "fixture_id": record.get("fixture_id"),
            "kickoff_utc": record.get("kickoff_utc"),
            "recorded_at": record.get("recorded_at"),
            "competition": record.get("competition"),
            "home_team": record.get("home_team"),
            "away_team": record.get("away_team"),
            "home_team_logo": record.get("home_team_logo") or record.get("home_logo"),
            "away_team_logo": record.get("away_team_logo") or record.get("away_logo"),
            "model_version": record.get("model_version", "unknown"),
            "experimental": record.get("experimental", True),
            "home_expected_goals": record.get("home_expected_goals"),
            "away_expected_goals": record.get("away_expected_goals"),
            "feature_snapshot": record.get("feature_snapshot"),
            "settlement_status": status,
            "settlement_reason": settlement.get("reason"),
            "home_goals": settlement.get("home_goals") if status == "settled" else None,
            "away_goals": settlement.get("away_goals") if status == "settled" else None,
            "selections": selections,
        })
    rows.sort(key=lambda row: (row.get("kickoff_utc") or "", str(row.get("fixture_id"))), reverse=True)
    by_fixture = {}
    for row in rows:
        state = row["settlement_status"]
        current = by_fixture.get(str(row.get("fixture_id")))
        if current is None or state in {"settled", "void"}:
            by_fixture[str(row.get("fixture_id"))] = state
    fixture_states = list(by_fixture.values())
    return {
        "generated_at": generated_at or datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "window_days": HISTORY_WINDOW_DAYS,
        "window_start_utc": first_day.isoformat(),
        "window_end_utc": today.isoformat(),
        "record_count": len(rows),
        "archive_record_count": len(records),
        "settled_count": sum(1 for state in fixture_states if state == "settled"),
        "pending_count": sum(1 for state in fixture_states if state in {"pending", "pending_review", "manual_review", "unknown"}),
        "void_count": sum(1 for state in fixture_states if state == "void"),
        "records": rows,
    }


def main():
    records = []
    if HISTORY.exists():
        for number, line in enumerate(HISTORY.read_text(encoding="utf-8").splitlines(), 1):
            if not line.strip():
                continue
            try:
                record = json.loads(line)
            except json.JSONDecodeError as exc:
                raise RuntimeError(f"Invalid prediction history line {number}: {exc}") from exc
            if not isinstance(record, dict) or record.get("fixture_id") is None:
                raise RuntimeError(f"Invalid prediction history record on line {number}")
            records.append(record)
    settlements = json.loads(SETTLEMENTS.read_text(encoding="utf-8")) if SETTLEMENTS.exists() else {"fixtures": {}}
    data = build_history(records, settlements)
    evaluation_rows = build_evaluation_rows(records, settlements)
    OUTPUT.parent.mkdir(parents=True, exist_ok=True)
    OUTPUT.write_text(json.dumps(data, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    EVALUATION_OUTPUT.write_text(
        "".join(json.dumps(row, ensure_ascii=False, separators=(",", ":")) + "\n" for row in evaluation_rows),
        encoding="utf-8",
    )
    print(
        f"History window: {data['record_count']} of {data['archive_record_count']} records "
        f"({HISTORY_WINDOW_DAYS} days) | evaluation rows: {len(evaluation_rows)} | "
        f"settled fixtures in window: {data['settled_count']}"
    )


if __name__ == "__main__":
    main()
