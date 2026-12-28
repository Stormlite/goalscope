import io
import json
import os
import sys
import tempfile
import unittest
import urllib.error
from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import update_fixtures as uf
import reconcile_results as rr


def server_error():
    return urllib.error.HTTPError("u", 500, "x", {}, io.BytesIO(b"fault"))


class ProviderFaultTests(unittest.TestCase):
    def test_provider_errors_are_reduced_to_safe_codes(self):
        self.assertEqual(uf.short_error_code(RuntimeError("raw token or provider response")), "PROVIDER_REQUEST_FAILED")
        self.assertEqual(uf.short_error_code(server_error()), "HTTP_500")

    def test_server_error_is_retried(self):
        responses = [server_error(), io.BytesIO(b'{"ok": 1}')]
        with mock.patch.object(uf.urllib.request, "urlopen", side_effect=responses), \
                mock.patch.object(uf.time, "sleep"):
            self.assertEqual(uf.football_data_get("t", "matches"), {"ok": 1})

    def test_result_reconciliation_retries_server_errors(self):
        responses = [server_error(), io.BytesIO(b'{"ok": 1}') ]
        with mock.patch.object(rr.urllib.request, "urlopen", side_effect=responses), \
                mock.patch.object(rr.time, "sleep"):
            self.assertEqual(rr.request_json("t", "matches"), {"ok": 1})

    def test_result_reconciliation_does_not_retry_client_errors_or_expose_body(self):
        error = urllib.error.HTTPError("u", 400, "bad request", {}, io.BytesIO(b"private provider detail"))
        with mock.patch.object(rr.urllib.request, "urlopen", side_effect=error) as mocked, \
                mock.patch.object(rr.time, "sleep"):
            with self.assertRaisesRegex(RuntimeError, "RESULT_RECONCILIATION_HTTP_400"):
                rr.request_json("t", "matches")
        self.assertEqual(mocked.call_count, 1)

    def test_failed_league_keeps_the_previous_backtest(self):
        kickoff = (datetime.now(timezone.utc) + timedelta(hours=2)).strftime("%Y-%m-%dT%H:%M:%SZ")
        upcoming = {"matches": [{"id": 1, "status": "TIMED", "utcDate": kickoff,
                                 "competition": {"code": "PL", "type": "LEAGUE", "name": "PL"},
                                 "season": {"startDate": "2026-08-01"},
                                 "homeTeam": {"id": 1}, "awayTeam": {"id": 2}}]}

        def fake_get(token, path, params=None):
            if path == "matches":
                return upcoming
            raise RuntimeError("HTTP 500")

        old = os.getcwd()
        with tempfile.TemporaryDirectory() as tmp:
            os.chdir(tmp)
            try:
                Path("data").mkdir()
                Path("data/backtest.json").write_text('{"previous": true}')
                with mock.patch.object(uf, "football_data_get", fake_get), \
                        mock.patch.object(uf.time, "sleep"):
                    uf.main_football_data("t")
                kept = json.loads(Path("data/backtest.json").read_text())
            finally:
                os.chdir(old)
        self.assertEqual(kept, {"previous": True})


if __name__ == "__main__":
    unittest.main()
