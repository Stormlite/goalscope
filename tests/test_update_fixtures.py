import importlib.util
import json
import os
import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest import mock

SCRIPT = Path(__file__).resolve().parents[1] / "scripts" / "update_fixtures.py"
spec = importlib.util.spec_from_file_location("uf", SCRIPT)
uf = importlib.util.module_from_spec(spec)
spec.loader.exec_module(uf)


def finished(score, home_id=1, away_id=2, utc_date=None):
    row = {"status": "FINISHED", "score": score,
           "homeTeam": {"id": home_id}, "awayTeam": {"id": away_id}}
    if utc_date:
        row["utcDate"] = utc_date
    return row


class ParserTests(unittest.TestCase):
    def test_crest_urls_must_use_https(self):
        self.assertEqual(uf.safe_crest_url("https://crests.example/team.png"), "https://crests.example/team.png")
        self.assertIsNone(uf.safe_crest_url("http://crests.example/team.png"))
        self.assertIsNone(uf.safe_crest_url("javascript:alert(1)"))
        self.assertIsNone(uf.safe_crest_url("https://crests.football-data.org/404.png"))
        self.assertIsNone(uf.safe_crest_url("https://example.com/assets/404.PNG"))
        self.assertIsNone(uf.safe_crest_url(None))

    def test_team_crest_prefers_crest_field(self):
        team = {"crest": "https://crests.example/crest.png", "logo": "https://crests.example/logo.png"}
        self.assertEqual(uf.team_crest_url(team), "https://crests.example/crest.png")

    def test_team_crest_falls_back_to_valid_logo(self):
        team = {"crest": "https://crests.football-data.org/404.png", "logo": "https://crests.example/logo.png"}
        self.assertEqual(uf.team_crest_url(team), "https://crests.example/logo.png")

    def test_team_crest_returns_none_when_both_fields_invalid(self):
        team = {"crest": "http://crests.example/crest.png", "logo": "https://crests.football-data.org/404.png"}
        self.assertIsNone(uf.team_crest_url(team))

    def test_reads_v4_score_keys(self):
        model = uf.football_data_league_model_from_matches(
            {"matches": [finished({"fullTime": {"home": 3, "away": 1}}, utc_date="2026-12-27T12:00:00Z")]})
        self.assertAlmostEqual(model["home_avg"], 3)
        self.assertAlmostEqual(model["away_avg"], 1)

    def test_prefers_90_minute_score(self):
        score = {"fullTime": {"home": 7, "away": 6}, "regularTime": {"home": 1, "away": 1}}
        model = uf.football_data_league_model_from_matches({"matches": [finished(score, utc_date="2026-12-27T12:00:00Z")]})
        self.assertEqual((model["home_avg"], model["away_avg"]), (1, 1))

    def test_recency_weights_recent_results_more_heavily(self):
        now = datetime(2026, 12, 28, tzinfo=timezone.utc)
        matches = [
            finished({"fullTime": {"home": 0, "away": 0}}, 1, 2, "2026-06-01T12:00:00Z"),
            finished({"fullTime": {"home": 3, "away": 0}}, 1, 3, "2026-12-27T12:00:00Z"),
        ]
        model = uf.football_data_league_model_from_matches({"matches": matches}, as_of=now)
        self.assertGreater(model["home_avg"], 2.5)

    def test_excludes_results_after_as_of_date(self):
        now = datetime(2026, 12, 28, tzinfo=timezone.utc)
        matches = [
            finished({"fullTime": {"home": 1, "away": 0}}, 1, 2, "2026-12-27T12:00:00Z"),
            finished({"fullTime": {"home": 5, "away": 0}}, 1, 3, "2026-12-29T12:00:00Z"),
        ]
        model = uf.football_data_league_model_from_matches({"matches": matches}, as_of=now)
        self.assertEqual(model["home_avg"], 1)

    def test_excludes_finished_results_without_reliable_timestamps(self):
        now = datetime(2026, 12, 28, tzinfo=timezone.utc)
        matches = [
            finished({"fullTime": {"home": 1, "away": 0}}, 1, 2, "2026-12-27T12:00:00Z"),
            finished({"fullTime": {"home": 9, "away": 0}}, 1, 3),
            finished({"fullTime": {"home": 8, "away": 0}}, 1, 4, "not-a-date"),
        ]
        model = uf.football_data_league_model_from_matches({"matches": matches}, as_of=now)
        self.assertEqual(model["home_avg"], 1)
        self.assertEqual(model["teams"][1]["home_played"], 1)

    def test_first_half_features_also_exclude_undated_results(self):
        now = datetime(2026, 12, 28, tzinfo=timezone.utc)
        matches = [
            finished({"halfTime": {"home": 1, "away": 0}}, 1, 2, "2026-12-27T12:00:00Z"),
            finished({"halfTime": {"home": 4, "away": 0}}, 1, 3),
        ]
        model = uf.football_data_league_model_from_matches(
            {"matches": matches}, as_of=now, period="half")
        self.assertEqual(model["home_avg"], 1)
        self.assertEqual(model["teams"][1]["home_played"], 1)


class PipelineTests(unittest.TestCase):
    def test_writes_valid_files_and_records_once(self):
        kickoff = (datetime.now(timezone.utc) + timedelta(hours=2)).strftime("%Y-%m-%dT%H:%M:%SZ")
        recent = (datetime.now(timezone.utc) - timedelta(days=1)).strftime("%Y-%m-%dT%H:%M:%SZ")
        upcoming = {"matches": [{
            "id": 99, "status": "TIMED", "utcDate": kickoff,
            "competition": {"code": "PL", "type": "LEAGUE", "name": "PL"},
            "season": {"startDate": "2026-08-01"},
            "homeTeam": {"id": 1, "name": "Home FC", "crest": "https://crests.example/home.png"}, "awayTeam": {"id": 2, "name": "Away FC", "crest": "https://crests.example/away.png"}}]}
        history_payload = {"matches": [
            finished({"fullTime": {"home": 2, "away": 1}}, home_id=1, away_id=10+i, utc_date=recent)
            for i in range(6)
        ] + [
            finished({"fullTime": {"home": 1, "away": 2}}, home_id=20+i, away_id=2, utc_date=recent)
            for i in range(6)
        ]}
        def fake_get(token, path, params=None):
            return upcoming if path == "matches" else history_payload
        old = os.getcwd()
        with tempfile.TemporaryDirectory() as tmp:
            os.chdir(tmp)
            try:
                with mock.patch.object(uf, "football_data_get", fake_get), mock.patch.object(uf.time, "sleep"):
                    uf.main_football_data("x")
                    uf.main_football_data("x")
                data = json.loads(uf.OUTPUT.read_text(encoding="utf-8"))
                lines = uf.HISTORY.read_text(encoding="utf-8").splitlines()
                for line in lines:
                    json.loads(line)
            finally:
                os.chdir(old)
        self.assertEqual(data["modeled_fixture_count"], 1)
        self.assertEqual(data["fixtures"][0]["home_team_logo"], "https://crests.example/home.png")
        self.assertEqual(data["fixtures"][0]["away_team_logo"], "https://crests.example/away.png")
        self.assertEqual(len(lines), 1)

    def test_over_05_is_not_marked_as_a_qualifying_pick(self):
        markets=uf.model_markets(2.0,2.0)
        fixture={"league_id":"T","season":"2026","home_id":1,"away_id":2}
        team={"home_played":6,"home_weight":6,"home_for_weighted":12,"home_against_weighted":6,
              "away_played":6,"away_weight":6,"away_for_weighted":12,"away_against_weighted":6}
        model={"teams":{1:team,2:team},"home_avg":2,"away_avg":1}
        estimate,_=uf.estimate_fixture(fixture,{("T","2026"):model})
        over05=next(x for x in estimate["selections"] if x["market"]=="Over 0.5 goals")
        self.assertFalse(over05["qualifies"])

    def test_full_time_estimate_captures_exact_pre_match_features(self):
        fixture = {"league_id": "T", "season": "2026", "home_id": 1, "away_id": 2}
        team = {"home_played": 8, "home_weight": 7.5, "home_for_weighted": 12.0,
                "home_against_weighted": 6.0, "away_played": 8, "away_weight": 7.5,
                "away_for_weighted": 9.0, "away_against_weighted": 7.5}
        model = {"teams": {1: team, 2: team}, "home_avg": 1.5, "away_avg": 1.2,
                 "base_rates": {"Under 2.5 goals": 0.52}, "provider": "test-provider",
                 "as_of_utc": "2026-12-28T12:00:00+00:00"}
        estimate, reason = uf.estimate_fixture(fixture, {("T", "2026"): model})
        self.assertIsNone(reason)
        snapshot = estimate["feature_snapshot"]
        self.assertEqual(snapshot["schema_version"], "goalscope-features-v1")
        self.assertEqual(snapshot["provider"], "test-provider")
        self.assertEqual(snapshot["as_of_utc"], "2026-12-28T12:00:00+00:00")
        self.assertEqual(snapshot["home_team"]["home_matches"], 8)
        self.assertEqual(snapshot["home_team"]["effective_matches"], 7.5)
        self.assertIn("expected_goals", snapshot)
        self.assertEqual(snapshot["league_market_rates"]["Under 2.5 goals"], 0.52)
        selection = next(x for x in estimate["selections"] if x["market"] == "Under 2.5 goals")
        self.assertEqual(selection["baseline_probability"], 52.0)
    def test_first_half_estimate_captures_market_baseline_probability(self):
        fixture = {"league_id": "T", "season": "2026", "home_id": 1, "away_id": 2}
        team = {"home_played": 8, "home_weight": 7.5, "home_for_weighted": 8.0,
                "home_against_weighted": 5.0, "away_played": 8, "away_weight": 7.5,
                "away_for_weighted": 6.0, "away_against_weighted": 7.0}
        model = {"teams": {1: team, 2: team}, "home_avg": 0.8, "away_avg": 0.6,
                 "base_rates": {"1H Over 0.5 goals": 0.71}}
        estimate, reason = uf.estimate_first_half(fixture, {("T", "2026"): model})
        self.assertIsNone(reason)
        selection = next(x for x in estimate["selections"] if x["market"] == "1H Over 0.5 goals")
        self.assertEqual(selection["baseline_probability"], 71.0)
    def test_corrupt_history_fails_loudly(self):
        old = os.getcwd()
        with tempfile.TemporaryDirectory() as tmp:
            os.chdir(tmp)
            try:
                Path("data").mkdir()
                Path("data/prediction-history.jsonl").write_text("{bad json}\n", encoding="utf-8")
                with mock.patch.object(uf, "football_data_get", return_value={"matches": []}), mock.patch.object(uf.time, "sleep"):
                    with self.assertRaisesRegex(RuntimeError, "Corrupt line"):
                        uf.main_football_data("x")
            finally:
                os.chdir(old)


if __name__ == "__main__":
    unittest.main()


import unittest
import sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import update_fixtures as uf

class ScorelineMarketTests(unittest.TestCase):
    def test_1x2_and_double_chance_probabilities_sum_consistently(self):
        probs=uf.model_markets(1.6,1.1)
        self.assertAlmostEqual(probs["Home win"]+probs["Draw"]+probs["Away win"],100,places=6)
        self.assertAlmostEqual(probs["Home or draw"],probs["Home win"]+probs["Draw"],places=6)
        self.assertAlmostEqual(probs["Home or away"],100-probs["Draw"],places=6)

    def test_over_under_and_team_total_complements(self):
        probs=uf.model_markets(1.6,1.1)
        for line in (0.5,1.5,2.5,3.5):
            self.assertAlmostEqual(probs[f"Over {line} goals"]+probs[f"Under {line} goals"],100,places=6)
            self.assertAlmostEqual(probs[f"Home over {line} goals"]+probs[f"Home under {line} goals"],100,places=6)
            self.assertAlmostEqual(probs[f"Away over {line} goals"]+probs[f"Away under {line} goals"],100,places=6)

    def test_btts_yes_and_no_are_complements(self):
        probs=uf.model_markets(1.6,1.1)
        self.assertAlmostEqual(probs["Both teams to score"]+probs["Both teams not to score"],100,places=6)

if __name__ == "__main__":
    unittest.main()
