import importlib.util
import unittest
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
                {"market": "Over 1.5 goals", "probability": 82, "qualifies": True},
                {"market": "Both teams to score", "probability": 61, "qualifies": False},
            ],
        }]
        settlements = {"fixtures": {"10": {
            "settlement_status": "settled", "home_goals": 2, "away_goals": 0,
            "outcomes": {"Over 1.5 goals": True, "Both teams to score": False},
        }}}
        result = bh.build_history(records, settlements, "now")
        row = result["records"][0]
        self.assertEqual(row["selections"][0]["result"], "won")
        self.assertEqual(row["selections"][1]["result"], "lost")
        self.assertEqual((row["home_goals"], row["away_goals"]), (2, 0))
        self.assertEqual(result["settled_count"], 1)

    def test_keeps_model_versions_separate_and_unmatched_pending(self):
        records = [
            {"fixture_id": 10, "model_version": "v1", "selections": []},
            {"fixture_id": 10, "model_version": "v2", "selections": []},
            {"fixture_id": 11, "model_version": "v1", "selections": []},
        ]
        result = bh.build_history(records, {"fixtures": {"10": {"settlement_status": "pending"}}}, "now")
        self.assertEqual(result["record_count"], 3)
        self.assertEqual(result["pending_count"], 2)
        self.assertEqual({row["model_version"] for row in result["records"]}, {"v1", "v2"})

    def test_void_and_manual_review_are_not_mislabelled_as_losses(self):
        records = [{"fixture_id": 12, "selections": [
            {"market": "Over 1.5 goals", "probability": 90, "qualifies": True}
        ]}]
        settlements = {"fixtures": {"12": {"settlement_status": "void"}}}
        result = bh.build_history(records, settlements, "now")
        self.assertEqual(result["records"][0]["selections"][0]["result"], None)
        self.assertEqual(result["void_count"], 1)


if __name__ == "__main__":
    unittest.main()
