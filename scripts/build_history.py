#!/usr/bin/env python3
"""Build a browser-friendly prediction history view from immutable archives."""
import json
from datetime import datetime, timezone
from pathlib import Path

HISTORY = Path("data/prediction-history.jsonl")
SETTLEMENTS = Path("data/prediction-settlements.json")
OUTPUT = Path("data/history.json")


def build_history(records, settlements, generated_at=None):
    fixtures = settlements.get("fixtures", settlements)
    rows = []
    for record in records:
        fixture_id = str(record.get("fixture_id"))
        settlement = fixtures.get(fixture_id, {})
        status = settlement.get("settlement_status", "pending")
        outcomes = settlement.get("outcomes") or {}
        selections = []
        for selection in record.get("selections", []):
            market = selection.get("market")
            actual = outcomes.get(market)
            result = None if status != "settled" or actual is None else ("won" if actual else "lost")
            selections.append({
                **selection,
                "result": result,
            })
        rows.append({
            "fixture_id": record.get("fixture_id"),
            "kickoff_utc": record.get("kickoff_utc"),
            "recorded_at": record.get("recorded_at"),
            "competition": record.get("competition"),
            "home_team": record.get("home_team"),
            "away_team": record.get("away_team"),
            "model_version": record.get("model_version", "unknown"),
            "experimental": record.get("experimental", True),
            "home_expected_goals": record.get("home_expected_goals"),
            "away_expected_goals": record.get("away_expected_goals"),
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
        # A fixture may have multiple model versions. Its fixture-level status
        # is settled/void if any matching record has that terminal state.
        if current is None or state in {"settled", "void"}:
            by_fixture[str(row.get("fixture_id"))] = state
    fixture_states = list(by_fixture.values())
    return {
        "generated_at": generated_at or datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "record_count": len(rows),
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
    OUTPUT.parent.mkdir(parents=True, exist_ok=True)
    OUTPUT.write_text(json.dumps(data, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    print(f"History view: {data['record_count']} records | settled {data['settled_count']} | pending {data['pending_count']} | void {data['void_count']}")


if __name__ == "__main__":
    main()
