import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import Mock, patch

import update_schedule as schedule


class Schedule(unittest.TestCase):
    def setUp(self):
        root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.enterContext(patch.dict(os.environ, XDG_CONFIG_HOME=str(root / "config"), XDG_STATE_HOME=str(root / "state")))
        self.perform = Mock(return_value={"checks": [{"id": "plugin", "state": "error", "message": "Offline"}]})
        self.now = 100000
    def check(self, action="scheduled", **fields):
        return schedule.check(dict(fields, action=action), self.perform, now=lambda: self.now)

    def test_default_disabled_and_intervals(self):
        self.check()
        self.perform.assert_not_called()
        self.assertFalse(schedule.location("update-state").exists())
        for hours in schedule.HOURS:
            schedule.configure({"enabled": True, "hours": hours})
            self.assertEqual(schedule.read("schedule")["hours"], hours)
        for invalid in (0, 2, 6.5, True):
            with self.assertRaises(ValueError):
                schedule.configure({"enabled": True, "hours": invalid})

    def test_manual_and_automatic_share_results_deadline_and_failure_backoff(self):
        schedule.configure({"enabled": True, "hours": 6})
        self.check("check")
        self.check()
        self.assertEqual(self.perform.call_count, 1)
        self.now += 6 * 3600
        self.check()
        state = schedule.read("update-state")
        self.assertEqual((state["source"], state["status"], state["checks"]["plugin"]["message"]), ("Automatic", "error", "Offline"))
        self.check()
        self.assertEqual(self.perform.call_count, 2)
        self.assertEqual(schedule.location("update-state").stat().st_mode & 0o777, 0o600)
        schedule.configure({"enabled": False, "hours": 1})
        self.now += 2 * 86400
        self.check()
        self.assertEqual(self.perform.call_count, 2)

    def test_interrupted_job_and_private_storage(self):
        schedule.configure({"enabled": True, "hours": 1})
        schedule.save("update-state", {"status": "running", "lastAll": self.now})
        self.check()
        self.assertIn("interrupted", schedule.read("update-state")["message"])
        self.perform.assert_not_called()
        schedule.location("schedule").chmod(0o644)
        with self.assertRaisesRegex(ValueError, "permissions"):
            self.check()

    def test_malformed_interval_cannot_opt_in(self):
        schedule.save("schedule", {"enabled": True, "hours": True})
        self.check()
        self.perform.assert_not_called()
