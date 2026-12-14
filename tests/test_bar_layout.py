import json
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

import bar_layout as bar


class Layout(unittest.TestCase):
    def setUp(self):
        root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.enterContext(patch.dict(os.environ, HOME=str(root), XDG_STATE_HOME=str(root / "state")))
        self.file = root / ".config/omarchy/shell.json"
        self.file.parent.mkdir(parents=True)
        self.defaults = {"version": 1, "idle": {"lock": 81}, "bar": {"position": "bottom", "layout": {
            "left": ["clock", {"id": "clock", "instance": "second", "settings": {"format": ["date", 24]}}],
            "right": [None, {"id": "omarchy.tray"}], "future-section": [{"metadata": [1]}]}}, "plugins": ["keep"]}

    def ipc(self, command, **kwargs):
        if command == ["omarchy-plugin-catalog"]:
            return "[]"
        self.assertEqual(command, ["omarchy-shell", "shell", "listShellConfig"])
        return self.file.read_text() if self.file.exists() else json.dumps(self.defaults)

    def draft(self):
        read = bar.handle({"action": "bar_read"}, self.ipc)
        order = {z: [e["key"] for e in rows] for z, rows in read["groups"].items()}
        order["centerEnd"].append(order["left"].pop())
        return {"action": "bar_apply", "token": read["token"], "order": order}

    def test_explicit_and_inherited_preserve_raw_entries_and_metadata(self):
        for inherited in (True, False):
            original = json.dumps(self.defaults, separators=(",", ":"))
            if not inherited:
                self.file.write_text(original)
            self.assertIn("Layout applied", bar.handle(self.draft(), self.ipc)["message"])
            actual = json.loads(self.file.read_text())
            entry = actual["bar"]["layout"]["centerEnd"].pop()
            del actual["bar"]["layout"]["centerEnd"]
            actual["bar"]["layout"]["left"].append(entry)
            self.assertEqual(actual, self.defaults)
            prefix = "inherited-" if inherited else "shell-"
            saved, = self.file.parents[2].glob("state/plugin-studio/bar-backups/" + prefix + "*.json")
            self.assertEqual(saved.stat().st_mode & 0o777, 0o600)
            self.assertEqual(json.loads(saved.read_bytes()), self.defaults)
            if not inherited:
                self.assertEqual(saved.read_text(), original)

    def test_reject_concurrent_edit_or_missing_entry(self):
        draft = self.draft()
        draft["order"]["right"].pop()
        with self.assertRaisesRegex(ValueError, "exactly once"):
            bar.handle(draft, self.ipc)
        draft = self.draft()
        self.file.write_text(json.dumps(dict(self.defaults, another=True)))
        with self.assertRaisesRegex(ValueError, "changed"):
            bar.handle(draft, self.ipc)
        self.assertTrue(json.loads(self.file.read_bytes())["another"])

    def test_refuse_invalid_override_and_tray_recursion(self):
        draft = self.draft()
        draft["order"]["tray"].append(draft["order"]["right"].pop())
        with self.assertRaisesRegex(ValueError, "own drawer"):
            bar.handle(draft, self.ipc)
        self.file.write_text('{"version":1,"version":1}')
        with self.assertRaisesRegex(ValueError, "Repeated"):
            self.draft()

    def test_external_write_after_second_read_wins(self):
        self.file.write_text(json.dumps(self.defaults))
        draft = self.draft()
        count = 0
        def race(command, **kwargs):
            nonlocal count
            value = self.ipc(command, **kwargs)
            count += 1
            if count == 2:
                self.file.write_text(json.dumps(dict(self.defaults, external=True)))
            return value
        with self.assertRaisesRegex(ValueError, "inspect the backup"):
            bar.handle(draft, race)
        self.assertTrue(json.loads(self.file.read_text())["external"])

    def test_unacknowledged_write_reports_backup(self):
        draft = self.draft()
        def disconnected(command, **kwargs):
            if self.file.exists():
                raise ConnectionError("shell left")
            return self.ipc(command, **kwargs)
        with self.assertRaisesRegex(ValueError, "Recovery copy: .*inherited-"):
            bar.handle(draft, disconnected)
        self.assertEqual(json.loads(self.file.read_text())["bar"]["layout"]["centerEnd"][0]["instance"], "second")
