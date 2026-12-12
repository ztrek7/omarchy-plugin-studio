import contextlib
import io
import json
import threading
import unittest
from unittest.mock import patch

import backend


class OperationProgress(unittest.TestCase):
    def test_checks_report_completion_before_slow_first_plugin(self):
        release = threading.Event()
        items = [{"id": ident, "managed": True} for ident in ("slow", "fast")]
        events = []

        def check(item):
            if item["id"] == "slow":
                self.assertTrue(release.wait(3), "fast result was not streamed")
            return {"id": item["id"], "state": "current", "message": "Up to date"}

        def progress(event):
            events.append(event)
            if event.get("check", {}).get("id") == "fast":
                release.set()

        with patch.object(backend, "inventory", return_value=items), patch.object(backend, "check_one", side_effect=check):
            result = backend.perform({"action": "check"}, progress)
        completed = [e for e in events if "check" in e]
        self.assertEqual([e["check"]["id"] for e in completed], ["fast", "slow"])
        self.assertEqual([(e["completed"], e["total"]) for e in completed], [(1, 2), (2, 2)])
        self.assertEqual([c["id"] for c in result["checks"]], ["slow", "fast"])
        self.assertTrue(all(c["checkedAt"].endswith("+00:00") for c in result["checks"]))
        self.assertGreaterEqual(result["checks"][0]["checkedAt"], result["checks"][1]["checkedAt"])

    def test_batch_update_counts_failures_and_continues(self):
        items = [{"id": "one"}, {"id": "two"}]
        events = []
        with patch.object(backend, "inventory", return_value=items), \
                patch.object(backend, "update_reviewed", side_effect=[backend.OperationError("offline"), "Updated"]):
            result = backend.perform({"action": "update", "ids": ["one", "two"]}, events.append)
        completed = [e for e in events if "result" in e]
        self.assertEqual([(e["completed"], e["total"]) for e in completed], [(1, 2), (2, 2)])
        self.assertEqual([e["result"]["ok"] for e in completed], [False, True])
        self.assertEqual([e["result"] for e in completed], result["results"])

    def test_cli_stream_is_opt_in_and_always_ends_with_result(self):
        for stream in (False, True):
            for fail in (False, True):
                with self.subTest(stream=stream, fail=fail):
                    def perform(request, progress=None):
                        if progress:
                            progress({"event": "progress", "action": "list", "message": "Reading…"})
                        if fail:
                            raise backend.OperationError("offline")
                        return {"plugins": []}
                    output = io.StringIO()
                    with patch.object(backend, "perform", side_effect=perform), \
                            patch.object(backend.sys, "argv", ["backend.py", json.dumps({"action": "list", "stream": stream})]), \
                            contextlib.redirect_stdout(output):
                        code = backend.main()
                    messages = [json.loads(line) for line in output.getvalue().splitlines()]
                    self.assertEqual(len(messages), 2 if stream else 1)
                    self.assertEqual(messages[-1]["ok"], not fail)
                    self.assertEqual(code, 1 if fail else 0)
