import importlib.util
import unittest
from datetime import date
from pathlib import Path

SCRIPT = Path(__file__).resolve().parents[1] / "scripts" / "build_history.py"
spec = importlib.util.spec_from_file_location("bh", SCRIPT)
bh = importlib.util.module_from_spec(spec)
spec.loader.exec_module(bh)


class HistoryBuildTests(unittest.TestCase):
    def test_enriches_settled_won_and_lost_markets(self):
        records = [{
            "fixture_id": 10, "kickoff_utc": "2026-12-27 15:00:00",
            "home_team": "A", "away_team": "B", "model_version": "v1",
            "selections": [
                {"market": "Over 1.5 goals", "probability": 82, "baseline_probability": 64, "qualifies": True},
                {"market": "Both teams to score", "probability": 61, "qualifies": False},
            ],
        }]
        settlements = {"fixtures": {"10": {
            "settlement_status": "settled", "home_goals": 2, "away_goals": 0,
            "outcomes": {"Over 1.5 goals": True, "Both teams to score": False},
        }}}
        result = bh.build_history(records, settlements, "now", as_of=date(2026, 12, 28))
        row = result["records"][0]
        self.assertEqual(row["selections"][0]["result"], "won")
        self.assertEqual(row["selections"][1]["result"], "lost")
        self.assertEqual((row["home_goals"], row["away_goals"]), (2, 0))
        self.assertEqual(result["settled_count"], 1)
        self.assertEqual(result["archive_record_count"], 1)

    def test_keeps_model_versions_separate_and_unmatched_pending(self):
        records = [
            {"fixture_id": 10, "kickoff_utc": "2026-12-27 15:00:00", "model_version": "v1", "selections": []},
            {"fixture_id": 10, "kickoff_utc": "2026-12-27 15:00:00", "model_version": "v2", "selections": []},
            {"fixture_id": 11, "kickoff_utc": "2026-12-26 15:00:00", "model_version": "v1", "selections": []},
        ]
        result = bh.build_history(records, {"fixtures": {"10": {"settlement_status": "pending"}}}, "now", as_of=date(2026, 12, 28))
        self.assertEqual(result["record_count"], 3)
        self.assertEqual(result["pending_count"], 2)
        self.assertEqual({row["model_version"] for row in result["records"]}, {"v1", "v2"})

    def test_seven_day_window_excludes_older_and_future_fixtures(self):
        records = [
            {"fixture_id": 1, "kickoff_utc": "2026-12-21 12:00:00", "selections": []},
            {"fixture_id": 2, "kickoff_utc": "2026-12-22 12:00:00", "selections": []},
            {"fixture_id": 3, "kickoff_utc": "2026-12-29 12:00:00", "selections": []},
        ]
        result = bh.build_history(records, {"fixtures": {}}, "now", as_of=date(2026, 12, 28))
        self.assertEqual([row["fixture_id"] for row in result["records"]], [2])
        self.assertEqual(result["window_days"], 7)
        self.assertEqual(result["archive_record_count"], 3)

    def test_void_and_manual_review_are_not_mislabelled_as_losses(self):
        records = [{
            "fixture_id": 12, "kickoff_utc": "2026-12-27 15:00:00",
            "selections": [{"market": "Over 1.5 goals", "probability": 90, "qualifies": True}]
        }]
        settlements = {"fixtures": {"12": {"settlement_status": "void"}}}
        result = bh.build_history(records, settlements, "now", as_of=date(2026, 12, 28))
        self.assertIsNone(result["records"][0]["selections"][0]["result"])
        self.assertEqual(result["void_count"], 1)

    def test_evaluation_dataset_is_flat_and_contains_only_settled_known_markets(self):
        records = [{
            "fixture_id": 20, "kickoff_utc": "2026-12-27 15:00:00",
            "competition": "League", "home_team": "A", "away_team": "B",
            "model_version": "v1", "selection_rule": "p80-lift5-v1",
            "home_expected_goals": 1.2, "away_expected_goals": 0.8,
            "feature_snapshot": {"schema_version": "goalscope-features-v1", "feature_family": "full_time_goals"},
            "selections": [
                {"market": "Over 1.5 goals", "probability": 82, "baseline_probability": 64, "qualifies": True},
                {"market": "BTTS", "probability": 61, "qualifies": False},
            ],
        }, {
            "fixture_id": 21, "kickoff_utc": "2026-12-27 16:00:00",
            "selections": [{"market": "Over 1.5 goals", "probability": 80, "qualifies": True}],
        }]
        settlements = {"fixtures": {
            "20": {"settlement_status": "settled", "settled_at": "2026-12-28T00:00:00Z",
                   "outcomes": {"Over 1.5 goals": True}},
            "21": {"settlement_status": "pending"},
        }}
        rows = bh.build_evaluation_rows(records, settlements)
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0]["predicted_probability"], 0.82)
        self.assertEqual(rows[0]["baseline_probability"], 0.64)
        self.assertIs(rows[0]["actual_outcome"], True)
        self.assertEqual(rows[0]["selection_rule"], "p80-lift5-v1")
        self.assertEqual(rows[0]["feature_snapshot"]["schema_version"], "goalscope-features-v1")

    def test_missing_or_invalid_baseline_is_recorded_as_unavailable(self):
        records = [{
            "fixture_id": 22, "model_version": "v1",
            "selections": [
                {"market": "Over 1.5 goals", "probability": 82, "qualifies": True},
                {"market": "BTTS", "probability": 60, "baseline_probability": 140, "qualifies": False},
            ],
        }]
        settlements = {"fixtures": {"22": {
            "settlement_status": "settled",
            "outcomes": {"Over 1.5 goals": True, "BTTS": False},
        }}}
        rows = bh.build_evaluation_rows(records, settlements)
        self.assertIsNone(rows[0]["baseline_probability"])
        self.assertIsNone(rows[1]["baseline_probability"])


if __name__ == "__main__":
    unittest.main()
