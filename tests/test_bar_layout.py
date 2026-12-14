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

    def existing(self, raw=None):
        self.original = json.dumps(self.defaults).encode() if raw is None else raw
        self.file.write_bytes(self.original)
        return self.draft()

    def displaced(self):
        slot, = (self.file.parent / bar.storage.RECOVERY).glob("shell-*.json")
        return slot

    def pre_save(self):
        saved, = Path(os.environ["XDG_STATE_HOME"]).glob("plugin-studio/bar-backups/shell-*.json")
        return saved

    def at_exchange(self, before=lambda: None, after=lambda: None):
        exchange = bar.storage.exchange
        def interleaved(*args):
            before()
            exchange(*args)
            after()
        return patch.object(bar.storage, "exchange", interleaved)

    def test_late_in_place_edit_retained_after_final_check(self):
        draft = self.existing()
        late = self.original.replace(b"bottom", b"middle")
        timestamps = self.file.stat()
        def edit():
            self.file.write_bytes(late)
            # Even matching inode, length and mtime are insufficient.
            os.utime(self.file, ns=(timestamps.st_atime_ns, timestamps.st_mtime_ns))
        with self.at_exchange(before=edit), self.assertRaisesRegex(ValueError, "Save conflict") as err:
            bar.handle(draft, self.ipc)
        self.assertIn(str(self.displaced()), str(err.exception))
        self.assertEqual(self.displaced().read_bytes(), late)
        self.assertEqual(self.pre_save().read_bytes(), self.original)

    def test_late_replacement_then_another_save_both_survive(self):
        draft = self.existing()
        late, later = b"concurrent replacement\n", b"subsequent save\n"
        temp = self.file.with_name("external")
        def write(content):
            temp.write_bytes(content)
            temp.replace(self.file)
        with self.at_exchange(before=lambda: write(late), after=lambda: write(later)), self.assertRaisesRegex(ValueError, "conflict"):
            bar.handle(draft, self.ipc)
        self.assertEqual(self.file.read_bytes(), later)
        self.assertEqual(self.displaced().read_bytes(), late)
        self.assertEqual(self.pre_save().read_bytes(), self.original)

    def test_same_bytes_in_a_replacement_are_a_conflict(self):
        draft = self.existing()
        temp = self.file.with_name("replacement")
        temp.write_bytes(self.original)
        inode = temp.stat().st_ino
        with self.at_exchange(before=lambda: temp.replace(self.file)), self.assertRaisesRegex(ValueError, "conflict"):
            bar.handle(draft, self.ipc)
        self.assertEqual(self.displaced().stat().st_ino, inode)

    def test_late_removal_stays_removed(self):
        draft = self.existing()
        with self.at_exchange(before=self.file.unlink), self.assertRaisesRegex(ValueError, "exchange"):
            bar.handle(draft, self.ipc)
        self.assertFalse(self.file.exists())
        self.assertEqual(self.pre_save().read_bytes(), self.original)

    def test_open_editor_descriptor_retained_even_after_success(self):
        draft = self.existing()
        with self.file.open("r+b", buffering=0) as writer:
            bar.handle(draft, self.ipc)
            writer.seek(0)
            writer.write(b"last save")
            writer.truncate()
        self.assertEqual(self.displaced().read_bytes(), b"last save")
        self.assertEqual(self.pre_save().read_bytes(), self.original)
        self.assertEqual(json.loads(self.file.read_bytes())["bar"]["layout"]["left"], ["clock"])

    def test_displaced_write_during_shell_confirmation_reported(self):
        draft = self.existing()
        count = 0
        with self.file.open("r+b", buffering=0) as writer:
            def ipc(*args, **kwargs):
                nonlocal count
                count += 1
                if count == 3:
                    writer.write(b"while acknowledging")
                    writer.truncate()
                return self.ipc(*args, **kwargs)
            with self.assertRaisesRegex(ValueError, "conflict"):
                bar.handle(draft, ipc)
        self.assertEqual(self.displaced().read_bytes(), b"while acknowledging")

    def test_unsupported_exchange_leaves_original_and_backup(self):
        import errno
        draft = self.existing()
        inode = self.file.stat().st_ino
        with patch.object(bar.storage, "exchange", side_effect=OSError(errno.EOPNOTSUPP, "not supported")), self.assertRaisesRegex(ValueError, "not supported"):
            bar.handle(draft, self.ipc)
        self.assertEqual(self.file.read_bytes(), self.original)
        self.assertEqual(self.file.stat().st_ino, inode)
        self.assertEqual(self.pre_save().read_bytes(), self.original)

    def test_late_symlink_is_retained_without_following_it(self):
        draft = self.existing()
        target = self.file.with_name("other")
        target.write_bytes(b"private")
        def link():
            self.file.unlink()
            self.file.symlink_to(target)
        with self.at_exchange(before=link), self.assertRaisesRegex(ValueError, "conflict"):
            bar.handle(draft, self.ipc)
        self.assertEqual(self.displaced().readlink(), target)
        self.assertEqual(target.read_bytes(), b"private")

    def test_linked_inputs_or_insecure_recovery_directory_refused(self):
        draft = self.existing()
        other = self.file.with_name("other")
        os.link(self.file, other)
        with self.assertRaises(ValueError):
            bar.handle(draft, self.ipc)
        other.unlink()
        self.file.rename(other)
        self.file.symlink_to(other)
        with self.assertRaises(ValueError):
            bar.handle(draft, self.ipc)
        self.file.unlink()
        other.rename(self.file)
        folder = self.file.parent / bar.storage.RECOVERY
        elsewhere = self.file.with_name("elsewhere")
        elsewhere.mkdir()
        folder.symlink_to(elsewhere)
        with self.assertRaises((OSError, ValueError)):
            bar.handle(self.draft(), self.ipc)
        self.assertFalse(list(elsewhere.iterdir()))
        folder.unlink()
        folder.mkdir(mode=0o700)
        folder.chmod(0o755)
        with self.assertRaisesRegex(ValueError, "permissions"):
            bar.handle(self.draft(), self.ipc)
        self.assertEqual(self.file.read_bytes(), self.original)

    def test_empty_existing_override_and_noop(self):
        self.file.touch()
        def ipc(command, **kw):
            return self.file.read_text() or json.dumps(self.defaults)
        read = bar.handle({"action":"bar_read"}, ipc)
        order = {z:[e["key"] for e in rows] for z, rows in read["groups"].items()}
        draft = {"action":"bar_apply","order":order,"token":read["token"]}
        bar.handle(draft, ipc)
        self.assertFalse((self.file.parent / bar.storage.RECOVERY).exists())
        self.assertEqual(self.file.read_bytes(), b"")
        order["centerEnd"].append(order["left"].pop())
        bar.handle(draft, ipc)
        self.assertEqual(self.displaced().read_bytes(), b"")
        self.assertEqual(self.pre_save().read_bytes(), b"")
        self.assertEqual(self.file.stat().st_mode & 0o777, 0o600)
        self.assertEqual(self.displaced().parent.stat().st_mode & 0o777, 0o700)

    def test_late_creation_while_inherited_wins(self):
        draft = self.draft()
        link = os.link
        def create(*args, **kwargs):
            if args[1] == self.file.name:
                self.file.write_bytes(b"external override")
            return link(*args, **kwargs)
        with patch.object(os, "link", create), self.assertRaisesRegex(ValueError, "exclusive creation"):
            bar.handle(draft, self.ipc)
        self.assertEqual(self.file.read_bytes(), b"external override")

    def test_backup_error_prevents_exchange(self):
        draft = self.existing()
        with patch.object(os, "fsync", side_effect=OSError("disk full")), patch.object(bar.storage, "exchange") as exchange:
            with self.assertRaises(OSError):
                bar.handle(draft, self.ipc)
        exchange.assert_not_called()
        self.assertEqual(self.file.read_bytes(), self.original)

    def test_directory_sync_error_after_exchange_keeps_actual_displaced_file(self):
        import errno
        draft = self.existing()
        late = b"later than backup"
        def fail_sync():
            self.enterContext(patch.object(os, "fsync", side_effect=OSError(errno.EIO, "sync error")))
        with self.at_exchange(before=lambda: self.file.write_bytes(late), after=fail_sync), self.assertRaisesRegex(ValueError, "sync error") as err:
            bar.handle(draft, self.ipc)
        self.assertIn(str(self.displaced()), str(err.exception))
        self.assertEqual(self.displaced().read_bytes(), late)
        self.assertEqual(self.pre_save().read_bytes(), self.original)

    def test_process_exit_immediately_after_exchange_keeps_both_versions(self):
        draft = self.existing()
        child = os.fork()
        if child == 0:
            try:
                with self.at_exchange(before=lambda: self.file.write_bytes(b"late bytes"), after=lambda: os._exit(42)):
                    bar.handle(draft, self.ipc)
            finally:
                os._exit(1)
        _, status = os.waitpid(child, 0)
        self.assertEqual(os.waitstatus_to_exitcode(status), 42)
        self.assertEqual(self.displaced().read_bytes(), b"late bytes")
        self.assertEqual(self.pre_save().read_bytes(), self.original)
        self.assertEqual(json.loads(self.file.read_bytes())["bar"]["layout"]["left"], ["clock"])

    def test_unavailable_libc_symbol_leaves_file_in_place(self):
        draft = self.existing()
        with patch.object(bar.storage.ctypes, "CDLL", return_value=object()), self.assertRaisesRegex(ValueError, "unavailable"):
            bar.handle(draft, self.ipc)
        self.assertEqual(self.file.read_bytes(), self.original)

    def test_recovery_read_failure_and_further_save_leave_both_entries(self):
        draft = self.existing()
        read = bar.storage.read_path
        def refuse(path, expected=None):
            if expected is not None:
                self.file.write_bytes(b"third edit")
                raise PermissionError("fixture read failure")
            return read(path)
        with self.at_exchange(before=lambda: self.file.write_bytes(b"second edit")), patch.object(bar.storage, "read_path", refuse):
            with self.assertRaisesRegex(ValueError, "Save conflict") as err:
                bar.handle(draft, self.ipc)
        self.assertIn(str(self.displaced()), str(err.exception))
        self.assertEqual(self.file.read_bytes(), b"third edit")
        self.assertEqual(self.displaced().read_bytes(), b"second edit")
        self.assertEqual(self.pre_save().read_bytes(), self.original)

    def test_shell_acknowledgment_cannot_hide_another_disk_save(self):
        draft = self.existing()
        count = 0
        def ipc(*args, **kw):
            nonlocal count
            count += 1
            result = self.ipc(*args, **kw)
            if count == 3:
                self.file.write_bytes(b"third-party save")
            return result
        with self.assertRaisesRegex(ValueError, "did not confirm") as err:
            bar.handle(draft, ipc)
        self.assertIn(str(self.displaced()), str(err.exception))
        self.assertEqual(self.file.read_bytes(), b"third-party save")
        self.assertEqual(self.displaced().read_bytes(), self.original)

    def test_linked_config_directory_and_backup_directory_refused(self):
        draft = self.existing()
        parent = self.file.parent
        moved = parent.with_name("elsewhere")
        parent.rename(moved)
        parent.symlink_to(moved, target_is_directory=True)
        with self.assertRaises(OSError):
            bar.handle(draft, self.ipc)
        parent.unlink()
        moved.rename(parent)
        state = Path(os.environ["XDG_STATE_HOME"])
        state.mkdir()
        (state / "plugin-studio").symlink_to(parent, target_is_directory=True)
        with self.assertRaises(OSError):
            bar.handle(draft, self.ipc)
        self.assertFalse((parent / "bar-backups").exists())
        self.assertEqual(self.file.read_bytes(), self.original)

    def test_writable_by_others_or_fifo_refused(self):
        draft = self.existing()
        self.file.chmod(0o666)
        with self.assertRaisesRegex(ValueError, "other accounts"):
            bar.handle(draft, self.ipc)
        self.file.unlink()
        os.mkfifo(self.file)
        with self.assertRaisesRegex(ValueError, "regular"):
            bar.handle(draft, self.ipc)
