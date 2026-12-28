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
    def test_reads_v4_score_keys(self):
        model = uf.football_data_league_model_from_matches(
            {"matches": [finished({"fullTime": {"home": 3, "away": 1}})]})
        self.assertEqual((model["home_avg"], model["away_avg"]), (3, 1))

    def test_prefers_90_minute_score(self):
        score = {"fullTime": {"home": 7, "away": 6}, "regularTime": {"home": 1, "away": 1}}
        model = uf.football_data_league_model_from_matches({"matches": [finished(score)]})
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


class PipelineTests(unittest.TestCase):
    def test_writes_valid_files_and_records_once(self):
        kickoff = (datetime.now(timezone.utc) + timedelta(hours=2)).strftime("%Y-%m-%dT%H:%M:%SZ")
        upcoming = {"matches": [{
            "id": 99, "status": "TIMED", "utcDate": kickoff,
            "competition": {"code": "PL", "type": "LEAGUE", "name": "PL"},
            "season": {"startDate": "2026-08-01"},
            "homeTeam": {"id": 1}, "awayTeam": {"id": 2}}]}
        history_payload = {"matches": [
            finished({"fullTime": {"home": 2, "away": 1}}, home_id=1, away_id=10+i)
            for i in range(6)
        ] + [
            finished({"fullTime": {"home": 1, "away": 2}}, home_id=20+i, away_id=2)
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
