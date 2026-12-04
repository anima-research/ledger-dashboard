import json
import os
import pathlib
import tempfile
import unittest
import warnings
from datetime import datetime, timezone
from unittest import mock

import agent_ledger
import dashboard

REPO_ROOT = pathlib.Path(__file__).resolve().parent.parent
CONTRACT_ROW_KEYS = {"ts", "label", "in", "read", "w5", "w1h", "out", "cost", "dur_s", "stop"}
CONTRACT_LABELS = {"turn", "tool-loop", "aux"}


class AgentLedgerTests(unittest.TestCase):
    def test_parse_iso_utc_mixed_formats(self):
        t_z = agent_ledger.parse_iso_utc("2026-07-31T15:00:00Z")
        t_plus = agent_ledger.parse_iso_utc("2026-07-31T15:00:00+00:00")
        t_offset = agent_ledger.parse_iso_utc("2026-07-31T17:00:00+02:00")
        t_neg = agent_ledger.parse_iso_utc("2026-07-31T10:00:00-05:00")
        t_frac = agent_ledger.parse_iso_utc("2026-07-31T15:00:00.500Z")
        self.assertEqual(t_z, t_plus)
        self.assertEqual(t_z, t_offset)
        self.assertEqual(t_z, t_neg)
        self.assertGreater(t_frac, t_z)
        self.assertIsNone(agent_ledger.parse_iso_utc(""))
        self.assertIsNone(agent_ledger.parse_iso_utc("not-a-timestamp"))

    def test_rows_since_iso_accuracy_no_fd_leak_and_contract_schema(self):
        # Reference "now": 2026-07-31T16:00:00.500000+00:00 -> 1h cutoff is 15:00:00.500000 UTC.
        # Under the old lexicographic string comparison:
        #   "2026-07-31T15:00:00Z" > "2026-07-31T15:00:00.500000+00:00" ('Z' > '.' in ASCII!) -> WRONG INCLUDE
        #   "2026-07-31T14:59:59-02:00" (= 16:59:59Z) < "2026-07-31T15:00:00.500000+00:00" -> WRONG EXCLUDE
        now = datetime(2026, 7, 31, 16, 0, 0, 500000, tzinfo=timezone.utc)
        records = [
            # 0.5s BEFORE cutoff (must be excluded even though 'Z' > '.' lexicographically!)
            {
                "type": "call",
                "timestamp": "2026-07-31T15:00:00Z",
                "rawResponse": {"usage": {"input_tokens": 100, "output_tokens": 10}, "stop_reason": "end_turn"},
            },
            # Exactly at / after cutoff with +00:00 fractional seconds (anthropic-adapter)
            {
                "type": "call",
                "timestamp": "2026-07-31T15:00:00.500000+00:00",
                "durationMs": 1250,
                "requestSummary": {"messageCount": 50, "lastMessagePreview": "[tool_result]"},
                "rawResponse": {
                    "usage": {
                        "input_tokens": 1000,
                        "cache_read_input_tokens": 2000,
                        "cache_creation": {"ephemeral_5m_input_tokens": 500, "ephemeral_1h_input_tokens": 100},
                        "output_tokens": 250,
                    },
                    "stop_reason": "tool_use",
                },
            },
            # Non-UTC offset: 14:30-01:00 == 15:30Z (AFTER cutoff; lexicographically < "15:00"!)
            {
                "type": "call",
                "timestamp": "2026-07-31T14:30:00-01:00",
                "durationMs": 400,
                "response": {"usage": {"inputTokens": 300, "outputTokens": 50}, "stopReason": "end_turn"},
            },
            # Error entry after cutoff with Z suffix
            {
                "type": "error",
                "timestamp": "2026-07-31T15:45:00.123Z",
                "durationMs": 100,
                "rawRequest": {"messages": [{"role": "user", "content": "SECRET PROMPT MUST NOT LEAK"}] * 45},
            },
            # Malformed timestamp must be skipped cleanly
            {
                "type": "call",
                "timestamp": "garbage",
                "rawResponse": {"usage": {"input_tokens": 1, "output_tokens": 1}},
            },
        ]

        with tempfile.TemporaryDirectory() as tmp:
            log_path = os.path.join(tmp, "llm-calls.2026-07-31.jsonl")
            with open(log_path, "w", encoding="utf-8") as fh:
                for rec in records:
                    fh.write(json.dumps(rec) + "\n")
            os.utime(log_path, (now.timestamp(), now.timestamp()))

            with mock.patch.object(agent_ledger, "DATA", tmp):
                with warnings.catch_warnings():
                    warnings.simplefilter("error", ResourceWarning)
                    rows = agent_ledger.rows_since(1, now=now)

        self.assertEqual(len(rows), 3)
        self.assertEqual(
            [r["ts"] for r in rows],
            [
                "2026-07-31T15:00:00.500000+00:00",
                "2026-07-31T14:30:00-01:00",
                "2026-07-31T15:45:00.123Z",
            ],
        )
        # Validate CONTRACT.md schema and no content leakage
        for row in rows:
            self.assertEqual(set(row.keys()), CONTRACT_ROW_KEYS)
            self.assertIn(row["label"], CONTRACT_LABELS)
            self.assertNotIn("SECRET PROMPT", json.dumps(row))
        self.assertEqual(rows[0]["label"], "tool-loop")
        self.assertEqual(rows[0]["w5"], 500)
        self.assertEqual(rows[0]["w1h"], 100)
        self.assertEqual(rows[1]["label"], "aux")
        self.assertEqual(rows[1]["in"], 300)
        self.assertEqual(rows[1]["out"], 50)
        self.assertEqual(rows[2]["label"], "turn")
        self.assertEqual(rows[2]["stop"], "ERROR")

    def test_sample_house_matches_contract_schema(self):
        with open(REPO_ROOT / "sample_house.json", encoding="utf-8") as fh:
            house = json.load(fh)
        self.assertIsInstance(house, list)
        self.assertGreater(len(house), 0)
        for entry in house:
            self.assertIn("agent", entry)
            self.assertIn("model", entry)
            self.assertIn("rows", entry)
            for row in entry["rows"]:
                self.assertTrue(CONTRACT_ROW_KEYS.issubset(row.keys()))
                self.assertIn(row["label"], CONTRACT_LABELS)
                self.assertIsNotNone(agent_ledger.parse_iso_utc(row["ts"]))


class DashboardStalenessTests(unittest.TestCase):
    def setUp(self):
        with dashboard._CACHE_LOCK:
            self._saved = dict(dashboard._CACHE)
            dashboard._CACHE.update({
                "body": b"<html><body>initial</body></html>",
                "last_success_ts": None,
                "last_error": None,
                "last_error_ts": None,
                "consecutive_errors": 0,
            })

    def tearDown(self):
        with dashboard._CACHE_LOCK:
            dashboard._CACHE.clear()
            dashboard._CACHE.update(self._saved)

    def test_demo_page_renders_sample_data(self):
        with mock.patch.dict(os.environ, {"DASH_DEMO": "1"}):
            html_out = dashboard.page()
        self.assertIn("ledger dashboard", html_out)
        self.assertIn("99% from cache", html_out)
        self.assertIn("rewrite:expired", html_out)

    def test_refresh_once_tracks_success_error_staleness_and_recovery(self):
        # Initially warming up -> stale
        st0 = dashboard.cache_status(now=1000.0)
        self.assertFalse(st0["ok"])
        self.assertTrue(st0["stale"])
        self.assertIsNone(st0["last_success_ts"])

        # Successful refresh against sample_data.json
        with mock.patch.dict(os.environ, {"DASH_DEMO": "1"}):
            ok = dashboard.refresh_once(now_fn=lambda: 1000.0)
        self.assertTrue(ok)
        st1 = dashboard.cache_status(now=1015.5)
        self.assertTrue(st1["ok"])
        self.assertFalse(st1["stale"])
        self.assertEqual(st1["last_success_ts"], 1000.0)
        self.assertEqual(st1["age_s"], 15.5)
        self.assertIsNone(st1["last_error"])
        self.assertEqual(st1["consecutive_errors"], 0)
        self.assertNotIn(b"stale-banner", dashboard._render_cached_html())

        # Failing refresh records last_error, preserves last good body, and renders stale banner
        def boom():
            raise RuntimeError("ssh timed out")

        ok2 = dashboard.refresh_once(page_fn=boom, now_fn=lambda: 1060.0)
        self.assertFalse(ok2)
        st2 = dashboard.cache_status(now=1070.0)
        self.assertFalse(st2["ok"])
        self.assertTrue(st2["stale"])
        self.assertEqual(st2["last_success_ts"], 1000.0)
        self.assertEqual(st2["age_s"], 70.0)
        self.assertEqual(st2["last_error"], "RuntimeError: ssh timed out")
        self.assertEqual(st2["last_error_ts"], 1060.0)
        self.assertEqual(st2["consecutive_errors"], 1)

        rendered = dashboard._render_cached_html()
        self.assertIn(b"stale-banner", rendered)
        self.assertIn(b"RuntimeError: ssh timed out", rendered)
        self.assertIn(b"99% from cache", rendered)

        # Recovery clears error metadata and staleness
        ok3 = dashboard.refresh_once(page_fn=lambda: "<html><body>fresh</body></html>", now_fn=lambda: 1120.0)
        self.assertTrue(ok3)
        st3 = dashboard.cache_status(now=1121.0)
        self.assertTrue(st3["ok"])
        self.assertFalse(st3["stale"])
        self.assertIsNone(st3["last_error"])
        self.assertEqual(st3["consecutive_errors"], 0)
        self.assertEqual(st3["last_success_ts"], 1120.0)
        self.assertEqual(dashboard._render_cached_html(), b"<html><body>fresh</body></html>")


if __name__ == "__main__":
    unittest.main()
