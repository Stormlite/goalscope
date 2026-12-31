import unittest
from datetime import datetime, timezone, date
from unittest.mock import Mock

from scripts.update_attacking_pressure import (
    collect, extract_pressure_record, match_provider_fixtures,
    normalize_team_name, trim_archive,
)

class AttackingPressureProviderTests(unittest.TestCase):
    def setUp(self):
        self.now = datetime(2026, 12, 31, 23, 0, tzinfo=timezone.utc)
        self.feed_fixture = {
            "id": 101, "kickoff_utc": "2026-12-31 18:00:00",
            "home_team": "Example United FC", "away_team": "City Athletic",
            "status": "FINISHED", "match_status": "finished",
        }
        self.provider_fixture = {
            "fixture": {"id": 9001, "date": "2026-12-31T18:00:00+00:00",
                        "status": {"short": "FT"}},
            "teams": {"home": {"id": 1, "name": "Example United"},
                      "away": {"id": 2, "name": "City Athletic"}},
            "statistics": [
                {"team": {"id": 1}, "statistics": [
                    {"type": "Total Shots", "value": 14},
                    {"type": "Shots on Goal", "value": 6},
                    {"type": "Corner Kicks", "value": 8},
                    {"type": "Ball Possession", "value": "61%"},
                ]},
                {"team": {"id": 2}, "statistics": [
                    {"type": "Total Shots", "value": 7},
                    {"type": "Shots on Goal", "value": 2},
                    {"type": "Corner Kicks", "value": 3},
                    {"type": "Ball Possession", "value": "39%"},
                ]},
            ],
            "players": [
                {"team": {"id": 1}, "players": [
                    {"player": {"id": 11, "name": "Home Striker"},
                     "statistics": [{"games": {"minutes": 90}, "shots": {"total": 5, "on": 3}}]}
                ]},
                {"team": {"id": 2}, "players": [
                    {"player": {"id": 22, "name": "Away Forward"},
                     "statistics": [{"games": {"minutes": 75}, "shots": {"total": 2, "on": 1}}]}
                ]},
            ],
        }

    def test_team_names_only_normalize_safe_club_suffixes(self):
        self.assertEqual(normalize_team_name("Example United FC"), "example united")
        self.assertEqual(normalize_team_name("City Athletic"), "city athletic")

    def test_matches_exact_names_and_kickoff(self):
        mapped = match_provider_fixtures(
            [self.feed_fixture], [self.provider_fixture], date(2026, 12, 31)
        )
        self.assertEqual((mapped["101"]["fixture"]["id"]), 9001)

    def test_does_not_fuzzy_match_or_match_wrong_date(self):
        wrong = dict(self.provider_fixture)
        wrong["teams"] = {"home": {"id": 1, "name": "Example Utd"},
                          "away": {"id": 2, "name": "City Athletic"}}
        self.assertEqual(match_provider_fixtures(
            [self.feed_fixture], [wrong], date(2026, 12, 31)), {})
        self.assertEqual(match_provider_fixtures(
            [self.feed_fixture], [self.provider_fixture], date(2027, 1, 1)), {})

    def test_extracts_team_and_player_statistics(self):
        row = extract_pressure_record(
            self.feed_fixture, self.provider_fixture, "2026-12-31T23:00:00+00:00"
        )
        self.assertEqual(row["teams"]["home"]["shots_total"], 14)
        self.assertEqual(row["teams"]["away"]["shots_on_target"], 2)
        self.assertEqual(row["teams"]["home"]["corners"], 8)
        self.assertEqual(row["teams"]["home"]["possession_pct"], 61)
        self.assertEqual(row["status"], "partial")  # cross/danger/entries aren't supplied
        self.assertEqual(row["players"][0]["player_name"], "Home Striker")
        self.assertEqual(row["players"][0]["shots_on_target"], 3)

    def test_missing_stats_are_none_not_zero(self):
        item = {"fixture": {"id": 9001, "status": {"short": "FT"}},
                "teams": {"home": {"id": 1}, "away": {"id": 2}},
                "statistics": [], "players": []}
        self.assertIsNone(extract_pressure_record(
            self.feed_fixture, item, "2026-12-31T23:00:00+00:00"
        ))

    def test_collection_uses_two_calls_and_attaches_archive(self):
        calls = []
        def request_fn(key, endpoint, params):
            calls.append((endpoint, params))
            if len(calls) == 1:
                return [self.provider_fixture], "95"
            return [self.provider_fixture], "94"
        data = {"provider": "football-data.org", "fixtures": [self.feed_fixture]}
        updated, archive = collect(
            data, {"fixtures": {}}, "test-key", self.now, request_fn, lambda _: None
        )
        self.assertEqual(len(calls), 2)
        self.assertEqual(calls[1][1]["ids"], "9001")
        self.assertEqual(updated["fixtures"][0]["attacking_pressure"]["fixture_id"], 101)
        self.assertEqual(updated["attacking_pressure_collection"]["status"], "updated")
        self.assertIn("101", archive["fixtures"])

    def test_skips_api_football_primary_provider_to_protect_quota(self):
        request_fn = Mock()
        data = {"provider": "API-Football", "fixtures": [self.feed_fixture]}
        updated, _ = collect(data, {"fixtures": {}}, "test-key", self.now, request_fn, lambda _: None)
        request_fn.assert_not_called()
        self.assertEqual(updated["attacking_pressure_collection"]["status"], "skipped")
        self.assertEqual(updated["attacking_pressure_collection"]["reason"],
                         "quota_protection_primary_provider_is_api_football")

    def test_skips_without_key(self):
        request_fn = Mock()
        data = {"provider": "football-data.org", "fixtures": [self.feed_fixture]}
        updated, _ = collect(data, {"fixtures": {}}, "", self.now, request_fn, lambda _: None)
        request_fn.assert_not_called()
        self.assertEqual(updated["attacking_pressure_collection"]["reason"],
                         "api_football_key_not_configured")

    def test_caps_to_one_twenty_fixture_batch(self):
        fixtures = []
        provider = []
        for i in range(25):
            feed = dict(self.feed_fixture, id=100+i,
                        home_team=f"Home {i}", away_team=f"Away {i}")
            api = {
                "fixture": {"id": 9000+i, "date": "2026-12-31T18:00:00+00:00",
                            "status": {"short": "FT"}},
                "teams": {"home": {"id": 2*i+1, "name": f"Home {i}"},
                          "away": {"id": 2*i+2, "name": f"Away {i}"}},
                "statistics": [
                    {"team": {"id": 2*i+1}, "statistics": [{"type": "Total Shots", "value": 1}]},
                    {"team": {"id": 2*i+2}, "statistics": [{"type": "Total Shots", "value": 1}]},
                ],
            }
            fixtures.append(feed)
            provider.append(api)
        calls = []
        def request_fn(key, endpoint, params):
            calls.append(params)
            return (provider, "98") if len(calls) == 1 else (provider[:20], "97")
        data = {"provider": "football-data.org", "fixtures": fixtures}
        updated, archive = collect(data, {"fixtures": {}}, "test-key", self.now, request_fn, lambda _: None)
        self.assertEqual(len(calls), 2)
        self.assertEqual(len(calls[1]["ids"].split("-")), 20)
        self.assertEqual(len(archive["fixtures"]), 20)

if __name__ == "__main__":
    unittest.main()
