import unittest
from datetime import date

from scripts.build_history import build_history


class HistoryCrestTests(unittest.TestCase):
    def test_history_preserves_team_crest_urls(self):
        records = [{
            "fixture_id": 42,
            "kickoff_utc": "2026-12-30 18:00:00",
            "recorded_at": "2026-12-30T10:00:00+00:00",
            "competition": "Example League",
            "home_team": "Home FC",
            "away_team": "Away FC",
            "home_team_logo": "https://example.com/home.png",
            "away_team_logo": "https://example.com/away.png",
            "selections": [],
        }]
        report = build_history(records, {"fixtures": {}}, as_of=date(2026, 12, 31))
        self.assertEqual(report["records"][0]["home_team_logo"], "https://example.com/home.png")
        self.assertEqual(report["records"][0]["away_team_logo"], "https://example.com/away.png")

    def test_history_accepts_legacy_logo_field_names(self):
        records = [{
            "fixture_id": 43,
            "kickoff_utc": "2026-12-30 18:00:00",
            "home_team": "Home FC",
            "away_team": "Away FC",
            "home_logo": "https://example.com/legacy-home.png",
            "away_logo": "https://example.com/legacy-away.png",
            "selections": [],
        }]
        report = build_history(records, {"fixtures": {}}, as_of=date(2026, 12, 31))
        self.assertEqual(report["records"][0]["home_team_logo"], "https://example.com/legacy-home.png")
        self.assertEqual(report["records"][0]["away_team_logo"], "https://example.com/legacy-away.png")


if __name__ == "__main__":
    unittest.main()
