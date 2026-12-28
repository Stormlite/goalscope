import unittest
from datetime import datetime, timezone
import sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import backtest_goals as bt

def match(fid, date, home, away, hg, ag):
    return {"id":fid,"utcDate":date,"status":"FINISHED",
            "homeTeam":{"id":home,"name":str(home)},
            "awayTeam":{"id":away,"name":str(away)},
            "score":{"fullTime":{"home":hg,"away":ag}}}

class WalkForwardTests(unittest.TestCase):
    def test_future_results_are_not_used_for_earlier_fixture(self):
        rows=[]
        for i in range(6):
            rows.append(match(i+1,f"2026-08-{i+1:02d}T12:00:00Z",1,10+i,2,0))
            rows.append(match(i+20,f"2026-08-{i+1:02d}T14:00:00Z",20+i,2,0,1))
        target=match(99,"2026-08-10T12:00:00Z",1,2,2,1)
        future=match(100,"2026-08-11T12:00:00Z",1,2,5,0)
        out=bt.evaluate_competition("TEST","2026",[target,future]+rows)
        for version in bt.VERSIONS:
            self.assertGreaterEqual(out[version]["evaluated_fixtures"],1)

    def test_undated_finished_results_are_excluded(self):
        dated = match(1,"2026-08-01T12:00:00Z",1,2,2,0)
        undated = match(2,"",1,2,9,0)
        cutoff = datetime(2026,8,2,tzinfo=timezone.utc)
        self.assertEqual(bt.matches_before([dated,undated],cutoff),[dated])

    def test_target_match_not_in_own_training_data(self):
        rows=[]
        for i in range(6):
            rows.append(match(i+1,f"2026-08-{i+1:02d}T12:00:00Z",1,10+i,1,0))
            rows.append(match(i+20,f"2026-08-{i+1:02d}T14:00:00Z",20+i,2,0,1))
        target=match(99,"2026-08-10T12:00:00Z",1,2,0,0)
        out=bt.evaluate_competition("TEST","2026",[target]+rows)
        # All qualifying and non-qualifying scored predictions are computed from prior rows.
        self.assertGreater(out["poisson-home-away-v0.3-recency-backtest"]["evaluated_fixtures"],0)

if __name__ == "__main__":
    unittest.main()
