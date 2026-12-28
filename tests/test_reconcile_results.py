import importlib.util, unittest
from unittest import mock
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
        rows[0]["selection_rule"]=rr.SELECTION_RULE
        settlement={"1":{"settlement_status":"settled","outcomes":{"Over 1.5 goals":True}}}
        block=rr.build_analytics(rows,settlement)["models"]["v-test"]["Over 1.5 goals"]
        self.assertEqual(block["all_predictions"]["sample_size"],1)
        self.assertEqual(block["qualifying_picks"]["sample_size"],1)
        self.assertEqual(block["all_predictions"]["brier_score"],0.04)

class FetchWindowTests(unittest.TestCase):
    def setUp(self):
        self.today=datetime(2027,1,20,tzinfo=timezone.utc).date()

    def test_windows_cover_dates_without_exceeding_ten_days(self):
        days=[self.today-timedelta(days=n) for n in range(40)]
        windows=rr.date_windows(days)
        self.assertTrue(all((end-start).days<=10 for start,end in windows))
        self.assertTrue(all(any(start<=day<end for start,end in windows) for day in days))

    def test_old_unsettled_is_checked_but_old_settled_is_not(self):
        rows=[record(1,"2026-12-01 12:00:00"),record(2,"2026-12-01 12:00:00"),record(3,"2027-02-01 12:00:00")]
        settled={"2":{"settlement_status":"settled"}}
        self.assertEqual([r["fixture_id"] for r in rr.records_to_check(rows,settled,self.today)],[1])

    def test_recent_settled_results_are_rechecked_for_corrections(self):
        row=record(1,"2027-01-19 12:00:00")
        self.assertEqual(rr.records_to_check([row],{"1":{"settlement_status":"settled"}},self.today),[row])

    def test_rescheduled_fixture_is_looked_up_by_id(self):
        paths=[]
        def fake(token,path):
            paths.append(path)
            return {"matches":[]} if "?" in path else match("POSTPONED")
        with mock.patch.object(rr,"request_json",fake), mock.patch.object(rr.time,"sleep"):
            out=rr.fetch_results("x",[record(1,"2026-12-27 12:00:00")],{},self.today)
        self.assertEqual(paths,["matches?dateFrom=2026-12-27&dateTo=2026-12-28","matches/1"])
        self.assertEqual(out[0]["status"],"POSTPONED")

class FirstHalfAndRuleTests(unittest.TestCase):
    def test_half_time_markets_settle_only_with_a_half_time_score(self):
        now=datetime(2026,12,28,tzinfo=timezone.utc)
        full={"fullTime":{"home":2,"away":1}}
        without=rr.reconcile([record()],[match("FINISHED",full)],now=now)["1"]["outcomes"]
        self.assertNotIn("1H Draw",without)
        score={**full,"halfTime":{"home":0,"away":0}}
        out=rr.reconcile([record()],[match("FINISHED",score)],now=now)["1"]["outcomes"]
        self.assertTrue(out["1H Draw"]); self.assertFalse(out["1H Over 0.5 goals"])

    def test_picks_from_an_older_rule_are_not_counted(self):
        settlement={"1":{"settlement_status":"settled","outcomes":{"Over 1.5 goals":True}}}
        block=rr.build_analytics([record()],settlement)["models"]["v-test"]["Over 1.5 goals"]
        self.assertEqual(block["all_predictions"]["sample_size"],1)
        self.assertEqual(block["qualifying_picks"]["sample_size"],0)

class NoDowngradeTests(unittest.TestCase):
    def test_settled_result_survives_a_stale_response(self):
        done=rr.reconcile([record()],[match("FINISHED",{"fullTime":{"home":2,"away":0}})])
        again=rr.reconcile([record()],[match("TIMED")],done)
        self.assertEqual(again["1"],done["1"])

    def test_cancellation_still_overrides(self):
        done=rr.reconcile([record()],[match("FINISHED",{"fullTime":{"home":2,"away":0}})])
        again=rr.reconcile([record()],[match("CANCELLED")],done)
        self.assertEqual(again["1"]["settlement_status"],"void")

if __name__=="__main__": unittest.main()
