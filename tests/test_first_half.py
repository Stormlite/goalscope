import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import backtest_goals as bt
import reconcile_results as rr
import update_fixtures as uf

FIXTURE = {"league_id": "T", "season": "2026", "home_id": 1, "away_id": 2}


def match(i, home, away, full=(2, 1), half=(1, 0)):
    score = {"fullTime": {"home": full[0], "away": full[1]}}
    if half is not None:
        score["halfTime"] = {"home": half[0], "away": half[1]}
    return {"id": i, "utcDate": f"2026-08-{i:02d}T12:00:00Z", "status": "FINISHED",
            "homeTeam": {"id": home}, "awayTeam": {"id": away}, "score": score}


def season(half=(1, 0)):
    return [match(i, 1, 10 + i, half=half) for i in range(1, 8)] + \
           [match(i, 20 + i, 2, half=half) for i in range(8, 15)]


class PickRuleTests(unittest.TestCase):
    def test_needs_both_probability_and_lift(self):
        rates = {"m": 0.80}
        self.assertFalse(uf.is_pick("m", 84.9, rates))
        self.assertTrue(uf.is_pick("m", 85.0, rates))
        self.assertFalse(uf.is_pick("m", 79.0, {"m": 0.10}))
        self.assertFalse(uf.is_pick("m", 99.0, {}))

    def test_rule_names_match(self):
        self.assertEqual(uf.SELECTION_RULE, rr.SELECTION_RULE)

    def test_outcomes_agree_with_settlement(self):
        for home in range(5):
            for away in range(5):
                self.assertEqual(uf.market_outcomes(home, away), rr.outcomes(home, away))


class FirstHalfTests(unittest.TestCase):
    def test_uses_half_time_scores(self):
        model = uf.football_data_league_model_from_matches({"matches": season()}, period="half")
        self.assertAlmostEqual(model["home_avg"], 1.0)
        self.assertAlmostEqual(model["away_avg"], 0.0)

    def test_estimate_is_consistent(self):
        model = uf.football_data_league_model_from_matches({"matches": season((1, 1))}, period="half")
        estimate, reason = uf.estimate_first_half(FIXTURE, {("T", "2026"): model})
        self.assertIsNone(reason)
        p = {s["market"]: s["probability"] for s in estimate["selections"]}
        self.assertAlmostEqual(p["1H Home win"] + p["1H Draw"] + p["1H Away win"], 100, delta=0.2)
        self.assertGreater(p["1H Over 0.5 goals"], p["1H Over 1.5 goals"])

    def test_withheld_without_half_time_scores(self):
        model = uf.football_data_league_model_from_matches({"matches": season(None)}, period="half")
        estimate, reason = uf.estimate_first_half(FIXTURE, {("T", "2026"): model} if model else {})
        self.assertIsNone(estimate)
        self.assertEqual(reason, "No half-time score history")

    def test_backtest_scores_model_and_baseline_on_same_fixtures(self):
        out = bt.evaluate_competition("T", "2026", season((1, 1)) + [match(28, 1, 2)])
        block = out[bt.FIRST_HALF_BACKTEST]
        self.assertEqual(block["evaluated_fixtures"], 1)
        for stats in block["markets"].values():
            self.assertEqual(stats["baseline"]["sample_size"], stats["all_predictions"]["sample_size"])


class BacktestLabelTests(unittest.TestCase):
    def test_every_backtest_version_has_a_friendly_label(self):
        app = (Path(__file__).resolve().parents[1] / "assets" / "app.js").read_text(encoding="utf-8")
        for version, _ in bt.all_versions():
            self.assertIn(f"'{version}':", app)


if __name__ == "__main__":
    unittest.main()
