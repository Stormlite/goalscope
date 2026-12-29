import unittest
from datetime import datetime, timezone, date

from scripts.build_daily_results import build_report, normalize_fixture, yesterday_in_accra


class DailyResultsTests(unittest.TestCase):
    def test_yesterday_uses_accra_calendar_date(self):
        now = datetime(2026, 12, 29, 23, 30, tzinfo=timezone.utc)
        self.assertEqual(yesterday_in_accra(now), date(2026, 12, 28))

    def test_normalizes_finished_fixture(self):
        row = normalize_fixture({
            "fixture": {"id": 10, "date": "2026-12-28T18:00:00+00:00",
                        "timestamp": 1798480800, "status": {"short": "FT", "long": "Match Finished", "elapsed": 90}},
            "teams": {"home": {"name": "Home", "logo": "https://example.com/h.png"},
                      "away": {"name": "Away", "logo": "https://example.com/a.png"}},
            "goals": {"home": 2, "away": 1},
            "league": {"name": "Example League", "country": "Example"},
        })
        self.assertTrue(row["is_final"])
        self.assertEqual((row["home_goals"], row["away_goals"]), (2, 1))
        self.assertEqual(row["status_code"], "FT")

    def test_non_final_and_missing_score_are_preserved(self):
        row = normalize_fixture({
            "fixture": {"id": 11, "status": {"short": "PST", "long": "Postponed"}},
            "teams": {"home": {"name": "Home"}, "away": {"name": "Away"}},
            "goals": {"home": None, "away": None},
        })
        self.assertFalse(row["is_final"])
        self.assertIsNone(row["home_goals"])

    def test_report_sorts_and_counts_fixtures(self):
        report = build_report([
            {"fixture": {"id": 2, "timestamp": 200, "status": {"short": "FT"}}, "teams": {}, "goals": {}},
            {"fixture": {"id": 1, "timestamp": 100, "status": {"short": "NS"}}, "teams": {}, "goals": {}},
        ], date(2026, 12, 28), "2026-12-29T00:00:00+00:00")
        self.assertEqual(report["fixture_count"], 2)
        self.assertEqual([row["id"] for row in report["fixtures"]], [1, 2])


if __name__ == "__main__":
    unittest.main()
