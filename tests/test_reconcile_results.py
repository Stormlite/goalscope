import importlib.util, unittest
from datetime import datetime, timezone, timedelta
from pathlib import Path
SCRIPT=Path(__file__).resolve().parents[1]/"scripts"/"reconcile_results.py"
spec=importlib.util.spec_from_file_location("rr",SCRIPT); rr=importlib.util.module_from_spec(spec); spec.loader.exec_module(rr)

def record(fid=1, kickoff="2026-12-27 12:00:00", selections=None):
    return {"fixture_id":fid,"kickoff_utc":kickoff,"model_version":"v-test","selections":selections or [
      {"market":"Over 1.5 goals","probability":80.0,"qualifies":True},
      {"market":"Both teams to score","probability":60.0,"qualifies":False}]}

def match(status, score=None, fid=1):
    return {"id":fid,"status":status,"score":score or {}}

class SettlementTests(unittest.TestCase):
    def test_finished_uses_regular_time_and_computes_markets(self):
        m=match("FINISHED",{"regularTime":{"home":1,"away":1},"fullTime":{"home":3,"away":2}})
        out=rr.reconcile([record()],[m],now=datetime(2026,12,28,tzinfo=timezone.utc))["1"]
        self.assertEqual((out["home_goals"],out["away_goals"]),(1,1))
        self.assertTrue(out["outcomes"]["Over 1.5 goals"])
        self.assertTrue(out["outcomes"]["Both teams to score"])
    def test_missing_score_requires_review(self):
        out=rr.reconcile([record()],[match("FINISHED")],now=datetime(2026,12,28,tzinfo=timezone.utc))["1"]
        self.assertEqual(out["settlement_status"],"pending_review")
    def test_cancelled_void_awarded_review(self):
        now=datetime(2026,12,28,tzinfo=timezone.utc)
        self.assertEqual(rr.reconcile([record()],[match("CANCELLED")],now=now)["1"]["settlement_status"],"void")
        self.assertEqual(rr.reconcile([record()],[match("AWARDED")],now=now)["1"]["settlement_status"],"manual_review")
    def test_postponed_retention_then_void(self):
        now=datetime(2026,12,28,tzinfo=timezone.utc)
        r=record(kickoff="2026-12-27 12:00:00")
        self.assertEqual(rr.reconcile([r],[match("POSTPONED")],now=now)["1"]["settlement_status"],"pending")
        old=record(kickoff="2026-12-01 12:00:00")
        self.assertEqual(rr.reconcile([old],[match("POSTPONED")],now=now)["1"]["settlement_status"],"void")
    def test_suspended_pending_and_no_match_unchanged(self):
        now=datetime(2026,12,28,tzinfo=timezone.utc)
        self.assertEqual(rr.reconcile([record()],[match("SUSPENDED")],now=now)["1"]["settlement_status"],"pending")
        self.assertEqual(rr.reconcile([record()],[],now=now),{})
    def test_result_correction_updates_and_counts(self):
        now=datetime(2026,12,28,tzinfo=timezone.utc)
        old={"1":{"home_goals":1,"away_goals":0,"settlement_status":"settled","settled_at":"yesterday","correction_count":0}}
        out=rr.reconcile([record()],[match("FINISHED",{"fullTime":{"home":2,"away":1}})],old,now)["1"]
        self.assertEqual(out["correction_count"],1)
        self.assertEqual(out["settled_at"],"yesterday")
    def test_unmatched_predictions_are_counted_as_pending(self):
        data=rr.build_analytics([record(1),record(2)],{})
        self.assertEqual(data["pending_fixtures"],2)
    def test_metrics_all_and_qualifying_separate(self):
        rows=[record(selections=[{"market":"Over 1.5 goals","probability":80,"qualifies":True}])]
        settlement={"1":{"settlement_status":"settled","outcomes":{"Over 1.5 goals":True}}}
        block=rr.build_analytics(rows,settlement)["models"]["v-test"]["Over 1.5 goals"]
        self.assertEqual(block["all_predictions"]["sample_size"],1)
        self.assertEqual(block["qualifying_picks"]["sample_size"],1)
        self.assertEqual(block["all_predictions"]["brier_score"],0.04)

if __name__=="__main__": unittest.main()
