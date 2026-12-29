import unittest

from scripts.audit_stats_coverage import build_report, coverage_flags, normalize_name, season_for_date


class StatsCoverageAuditTests(unittest.TestCase):
    def test_normalize_name(self):
        self.assertEqual(normalize_name("Premier League"), "premier league")
        self.assertEqual(normalize_name("  Côte-d'Ivoire "), "c te d ivoire")

    def test_season_selected_by_date(self):
        seasons = [
            {"year": 2025, "start": "2025-08-01", "end": "2026-05-31"},
            {"year": 2026, "start": "2026-08-01", "end": "2027-05-31"},
        ]
        self.assertEqual(season_for_date(seasons, "2026-12-29")["year"], 2026)
        self.assertEqual(season_for_date(seasons, "2026-03-01")["year"], 2025)

    def test_coverage_preserves_unknown_values(self):
        flags = coverage_flags({"fixtures": {"statistics_fixtures": True}})
        self.assertIs(flags["team_match_statistics"], True)
        self.assertIsNone(flags["player_match_statistics"])
        self.assertIsNone(flags["injuries"])

    def test_report_matches_exact_competition_and_season(self):
        feed = {
            "generated_at": "2026-12-29T04:00:00Z",
            "provider": "football-data.org",
            "fixtures": [{
                "competition": "Premier League",
                "country": "England",
                "kickoff_utc": "2026-12-30 20:00:00",
            }],
        }
        candidates = [{
            "league": {"id": 39, "name": "Premier League"},
            "country": {"name": "England"},
            "seasons": [{
                "year": 2026, "start": "2026-08-01", "end": "2027-05-31",
                "coverage": {"fixtures": {
                    "statistics_fixtures": True, "statistics_players": True,
                    "events": True, "lineups": True,
                }, "players": True, "injuries": False, "standings": True},
            }],
        }]
        report = build_report(feed, {("Premier League", "England"): candidates}, "2026-12-29T00:00:00Z")
        self.assertEqual(report["unique_competition_date_targets"], 1)
        row = report["competitions"][0]
        self.assertEqual(row["status"], "matched")
        self.assertEqual(row["provider_league_id"], 39)
        self.assertTrue(row["team_match_statistics_available"])
        self.assertTrue(row["player_match_statistics_available"])
        self.assertFalse(row["coverage"]["injuries"])

    def test_unmatched_competition_is_not_guessed(self):
        feed = {"fixtures": [{
            "competition": "Unknown Cup", "country": "Nowhere",
            "kickoff_utc": "2026-12-30 12:00:00",
        }]}
        report = build_report(feed, {("Unknown Cup", "Nowhere"): []})
        self.assertEqual(report["competitions"][0]["status"], "unmatched")
        self.assertNotIn("provider_league_id", report["competitions"][0])


if __name__ == "__main__":
    unittest.main()
