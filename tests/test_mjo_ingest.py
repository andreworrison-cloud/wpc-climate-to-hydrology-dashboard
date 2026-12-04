import json
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import refresh_dashboard
import update_climate_data as climate


CHECKED = "2026-12-03T18:10:00Z"
OLD = "2024 02 24 0.0 0.13 7 0.13"
SAVED = "2026 12 01 -0.87 -1.27 2 1.54\n2026 12 02 -0.91 -1.45 2 1.71"
NEW = "2026 12 03 -0.99 -1.58 2 1.86"


class MjoIngestTests(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.path = Path(directory.name) / "mjo_history.json"
        self.current = {"indicators": [{"id": "mjo_rmm", "valid_time": "2026-12-02"}]}
        self.status = {"datasets": [{"name": "MJO / RMM", "status": "live"}]}
        self.start_patch("MJO_HISTORY", self.path)
        self.start_patch("CLIMATE", self.path.with_name("climate_current.json"))
        self.start_patch("STATUS", self.path.with_name("data_status.json"))
        self.path.write_text(json.dumps({"values": climate.parse_mjo(SAVED), "data_url": climate.MJO_URL}))

    def start_patch(self, attribute, value):
        setting = patch.object(climate, attribute, value)
        setting.start()
        self.addCleanup(setting.stop)

    def test_stale_fallback_keeps_history_and_reports_failed_refresh(self):
        original = self.path.read_bytes()
        climate.CLIMATE.write_text(json.dumps(self.current))
        climate.STATUS.write_text(json.dumps(self.status))
        with (patch.object(climate, "fetch_text", side_effect=[OSError("unavailable"), OLD]),
              patch.object(climate, "utc_now", return_value=CHECKED),
              patch.object(climate, "update_roni"), patch.object(climate, "update_pna"),
              patch.object(climate, "update_nao")):
            refresh_dashboard.refresh_observed()
        self.assertEqual(self.path.read_bytes(), original)
        self.assertEqual(json.loads(climate.CLIMATE.read_text())["indicators"], self.current["indicators"])
        status = json.loads(climate.STATUS.read_text())
        self.assertEqual(status["overall_status"], "degraded")
        self.assertEqual(status["datasets"][0]["status"], "fetch_error")
        self.assertIn("2024-02-24", status["datasets"][0]["message"])
        self.assertIn("2026-12-02", status["datasets"][0]["message"])

    def test_same_date_accepts_revision(self):
        revised = SAVED.replace("-0.87", "-0.88")
        with patch.object(climate, "fetch_text", return_value=revised) as fetch:
            climate.update_mjo(self.current, self.status, CHECKED)
        fetch.assert_called_once()
        self.assertEqual(json.loads(self.path.read_text())["values"], climate.parse_mjo(revised))
        self.assertEqual(self.current["indicators"][0]["valid_time"], "2026-12-02")

    def test_future_primary_tries_current_fallback(self):
        with patch.object(climate, "fetch_text", side_effect=[NEW.replace("12 03", "12 04"), NEW+"\n"+SAVED]):
            climate.update_mjo(self.current, self.status, CHECKED)
        accepted = self.current["indicators"][0]
        self.assertEqual(accepted["valid_time"], "2026-12-03")
        self.assertEqual(accepted["data_url"], climate.MJO_FALLBACK_URL)
        self.assertEqual(len(json.loads(self.path.read_text())["values"]), 3)

    def test_history_guards_against_rollback_after_an_error(self):
        self.current["indicators"][0]["valid_time"] = None
        self.status["datasets"][0]["status"] = "fetch_error"
        original = self.path.read_bytes()
        with patch.object(climate, "fetch_text", return_value=OLD), self.assertRaisesRegex(ValueError, "2026-12-02"):
            climate.update_mjo(self.current, self.status, CHECKED)
        self.assertEqual(self.path.read_bytes(), original)

    def test_invalid_primary_and_obsolete_fallback_without_cache(self):
        self.current["indicators"][0]["valid_time"] = None
        self.path.unlink()
        with (patch.object(climate, "fetch_text", side_effect=[OLD.replace("02 24", "02 31"), OLD]),
              self.assertRaisesRegex(ValueError, "freshness window")):
            climate.update_mjo(self.current, self.status, CHECKED)
        self.assertFalse(self.path.exists())


if __name__ == "__main__":
    unittest.main()
