import importlib.util
import json
import os
from pathlib import Path
import subprocess
import tempfile
import unittest
from unittest.mock import patch

spec = importlib.util.spec_from_file_location("backend", Path(__file__).parents[1] / "backend.py")
backend = importlib.util.module_from_spec(spec)
spec.loader.exec_module(backend)


def git(path, *args):
    return subprocess.check_output(["git", "-C", str(path), *args], stderr=subprocess.DEVNULL, text=True).strip()


class GitUpdates(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        root = Path(self.temp.name)
        self.remote = root / "upstream"
        self.remote.mkdir()
        git(self.remote, "init", "-b", "main")
        git(self.remote, "config", "user.email", "test@example.invalid")
        git(self.remote, "config", "user.name", "Test")
        (self.remote / "Widget.qml").write_text("initial\n")
        git(self.remote, "add", ".")
        git(self.remote, "commit", "-m", "Initial plugin")
        self.plugins = root / "plugins"
        self.plugins.mkdir()
        self.checkout = self.plugins / "test.plugin"
        git(self.plugins, "clone", str(self.remote), str(self.checkout))
        self.item = {"id": "test.plugin", "managed": True, "firstParty": False, "enabled": True, "canDisable": True}
        patcher = patch.object(backend, "PLUGINS", self.plugins)
        patcher.start()
        self.addCleanup(patcher.stop)

    def advance(self):
        (self.remote / "Widget.qml").write_text("updated\n")
        git(self.remote, "commit", "-am", "Improve widget")

    def test_current(self):
        self.assertEqual(backend.check_one(self.item)["state"], "current")

    def test_check_reports_changes_without_changing_installed_files(self):
        before = git(self.checkout, "rev-parse", "HEAD")
        self.advance()
        result = backend.check_one(self.item)
        self.assertEqual(result["state"], "available")
        self.assertEqual(result["evidence"]["commits"][0]["description"], "Improve widget")
        self.assertEqual(git(self.checkout, "rev-parse", "HEAD"), before)
        self.assertEqual((self.checkout / "Widget.qml").read_text(), "initial\n")
        self.assertEqual(result["revision"], git(self.remote, "rev-parse", "HEAD"))

    def test_dirty_and_untracked_files_block_updates(self):
        for filename in ("Widget.qml", "personal-notes.txt"):
            with self.subTest(filename=filename):
                (self.checkout / filename).write_text("my work")
                self.assertEqual(backend.check_one(self.item)["state"], "error")

    def test_diverged_history_is_not_an_available_update(self):
        self.advance()
        git(self.checkout, "config", "user.email", "test@example.invalid")
        git(self.checkout, "config", "user.name", "Test")
        (self.checkout / "other.txt").write_text("local work")
        git(self.checkout, "add", ".")
        git(self.checkout, "commit", "-m", "Local change")
        result = backend.check_one(self.item)
        self.assertEqual(result["state"], "error")
        self.assertIn("diverged", result["message"])

    def test_missing_remote_is_reported_per_plugin(self):
        git(self.checkout, "remote", "remove", "origin")
        self.assertEqual(backend.check_one(self.item)["state"], "error")

    def test_dirty_removal_never_invokes_omarchy(self):
        (self.checkout / "Widget.qml").write_text("unsaved work")
        with patch.object(backend, "inventory", return_value=[self.item]):
            with self.assertRaisesRegex(backend.OperationError, "Local changes"):
                backend.perform({"action": "remove", "id": "test.plugin"})
        self.assertTrue(self.checkout.exists())

    def test_unpublished_commits_block_removal(self):
        git(self.checkout, "config", "user.email", "test@example.invalid")
        git(self.checkout, "config", "user.name", "Test")
        (self.checkout / "personal.txt").write_text("my work")
        git(self.checkout, "add", ".")
        git(self.checkout, "commit", "-m", "Unpublished work")
        with patch.object(backend, "inventory", return_value=[self.item]):
            with self.assertRaisesRegex(backend.OperationError, "Unpublished commits"):
                backend.perform({"action": "remove", "id": "test.plugin"})

    def test_published_update_with_stale_tracking_ref_can_be_removed(self):
        self.advance()
        # Omarchy updates from FETCH_HEAD; origin/main can remain at clone time.
        git(self.checkout, "fetch", "origin", "HEAD")
        git(self.checkout, "merge", "--ff-only", "FETCH_HEAD")
        self.assertTrue(git(self.checkout, "rev-list", "--branches", "HEAD", "--not", "--remotes"))
        original_run = backend.run
        removed = []

        def run(args, **kwargs):
            if args[:3] == ["omarchy", "plugin", "remove"]:
                removed.append(args)
                return "Removed"
            return original_run(args, **kwargs)

        with patch.object(backend, "inventory", return_value=[self.item]), patch.object(backend, "run", side_effect=run):
            backend.perform({"action": "remove", "id": "test.plugin"})
        self.assertEqual(removed, [["omarchy", "plugin", "remove", "test.plugin", "--yes"]])

    def test_removal_still_protects_work_on_another_local_branch(self):
        git(self.checkout, "checkout", "-b", "personal")
        git(self.checkout, "config", "user.email", "test@example.invalid")
        git(self.checkout, "config", "user.name", "Test")
        (self.checkout / "personal.txt").write_text("keep this work")
        git(self.checkout, "add", ".")
        git(self.checkout, "commit", "-m", "Personal work")
        git(self.checkout, "checkout", "main")
        self.advance()
        git(self.checkout, "fetch", "origin", "HEAD")
        git(self.checkout, "merge", "--ff-only", "FETCH_HEAD")
        with patch.object(backend, "inventory", return_value=[self.item]):
            with self.assertRaisesRegex(backend.OperationError, "Unpublished commits"):
                backend.perform({"action": "remove", "id": "test.plugin"})
        self.assertTrue(git(self.checkout, "rev-parse", "personal"))

    def test_removal_cannot_claim_unpublished_work_when_remote_is_unavailable(self):
        self.advance()
        git(self.checkout, "fetch", "origin", "HEAD")
        git(self.checkout, "merge", "--ff-only", "FETCH_HEAD")
        git(self.checkout, "remote", "set-url", "origin", str(Path(self.temp.name) / "missing"))
        with patch.object(backend, "inventory", return_value=[self.item]):
            with self.assertRaisesRegex(backend.OperationError, "Could not verify.*Nothing was removed"):
                backend.perform({"action": "remove", "id": "test.plugin"})
        self.assertTrue(self.checkout.exists())
        self.assertTrue(self.checkout.exists())

    def test_batch_update_continues_after_failure(self):
        other = {**self.item, "id": "test.other"}
        with patch.object(backend, "inventory", return_value=[self.item, other]), \
                patch.object(backend, "clean_repo"), \
                patch.object(backend, "run", side_effect=[backend.OperationError("offline"), "Updated test.other."]):
            result = backend.perform({"action": "update", "ids": ["test.plugin", "test.other"]})
        self.assertEqual([r["ok"] for r in result["results"]], [False, True])

    def update_with_checked_revision(self, revision):
        calls = []
        original_run = backend.run
        def run(args, **kwargs):
            if args[:3] == ["omarchy", "plugin", "update"]:
                calls.append(args)
                return "Updated"
            return original_run(args, **kwargs)
        with patch.object(backend, "inventory", return_value=[self.item]), patch.object(backend, "run", side_effect=run):
            result = backend.perform({"action": "update", "ids": ["test.plugin"], "revisions": {"test.plugin": revision}})
        return result["results"][0], calls

    def test_update_stops_when_remote_moved_after_the_check(self):
        self.advance()
        checked = backend.check_one(self.item)["revision"]
        (self.remote / "Widget.qml").write_text("swapped after check\n")
        git(self.remote, "commit", "-am", "Different code")
        result, calls = self.update_with_checked_revision(checked)
        self.assertFalse(result["ok"])
        self.assertIn("no longer matches the reviewed commit", result["message"])
        self.assertEqual(calls, [])

    def test_update_proceeds_when_remote_matches_the_check(self):
        self.advance()
        checked = backend.check_one(self.item)["revision"]
        result, calls = self.update_with_checked_revision(checked)
        self.assertEqual(len(calls), 1)
        # The fake updater didn't move HEAD, so the mismatch is reported.
        self.assertIn("differs from the reviewed one", result["message"])

    def test_marketplace_install_stops_when_repository_moved_after_the_check(self):
        with patch.object(backend, "remote_head", return_value="b" * 40), patch.object(backend, "run") as run:
            with self.assertRaisesRegex(backend.OperationError, "no longer matches the reviewed commit"):
                backend.perform({"action": "install", "url": "https://host/plugin.git", "revision": "a" * 40})
            run.assert_not_called()

    @unittest.skipUnless(Path("/usr/share/omarchy/bin/omarchy-plugin-update").exists(), "Omarchy not installed")
    def test_native_updater_on_isolated_plugin(self):
        """Exercise the actual installed updater and manifest validator in a temp HOME."""
        manifest = {"schemaVersion": 1, "id": "test.plugin", "name": "Test", "version": "1.0.0",
                    "kinds": ["bar-widget"], "entryPoints": {"barWidget": "Widget.qml"}}
        (self.remote / "manifest.json").write_text(json.dumps(manifest))
        git(self.remote, "add", ".")
        git(self.remote, "commit", "-m", "Add manifest")
        root = Path(self.temp.name)
        home = root / "home"
        installed = home / ".config/omarchy/plugins"
        installed.mkdir(parents=True)
        self.checkout.rename(installed / "test.plugin")
        fakebin = root / "bin"
        fakebin.mkdir()
        # Rescan is the only desktop IPC needed by the real updater.
        shim = fakebin / "omarchy-shell"
        shim.write_text('#!/bin/sh\n[ "$1 $2" = "shell rescanPlugins" ]\n')
        shim.chmod(0o755)
        env = dict(os.environ, HOME=str(home), PATH=f"{fakebin}:/usr/share/omarchy/bin:" + os.environ["PATH"])
        result = subprocess.run(["/usr/share/omarchy/bin/omarchy-plugin-update", "test.plugin", "--yes"],
                                env=env, capture_output=True, text=True, timeout=20)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(git(installed / "test.plugin", "rev-parse", "HEAD"), git(self.remote, "rev-parse", "HEAD"))


class Boundaries(unittest.TestCase):
    def test_rejects_git_helpers_options_credentials_and_non_https_urls(self):
        for url in ["--upload-pack=evil", "ext::touch /tmp/bad", "file:///tmp/repo", "http://host/repo",
                    "https://user:secret@host/repo", "https://host/repo\n--evil", "https://host/repo?x=1"]:
            with self.subTest(url=url), self.assertRaises(backend.OperationError):
                backend.repository_url(url)

    def test_accepts_https_repository(self):
        url = "https://github.com/example/plugin.git"
        self.assertEqual(backend.repository_url(url), url)

    def test_rejects_path_traversal_and_options_as_plugin_id(self):
        for ident in ["../clock", "local..clock", "-rf", "a/b", "", None]:
            with self.subTest(ident=ident), self.assertRaises(backend.OperationError):
                backend.valid_id(ident)

    def test_install_stays_disabled_and_uses_argv(self):
        with patch.object(backend, "run", return_value="Added plugin") as run:
            backend.perform({"action": "install", "url": "https://host/plugin.git"})
            self.assertEqual(run.call_args.args[0], ["omarchy", "plugin", "add", "https://host/plugin.git", "--yes"])

    def test_builtin_removal_and_active_bar_disable_are_rejected(self):
        plugin = {"id": "omarchy.bar", "firstParty": True, "canDisable": False}
        with patch.object(backend, "inventory", return_value=[plugin]), patch.object(backend, "run") as run:
            for action in ("remove", "disable"):
                with self.assertRaises(backend.OperationError):
                    backend.perform({"action": action, "id": plugin["id"]})
            run.assert_not_called()

    def test_unusual_inventory_ids_do_not_break_the_list(self):
        live = json.dumps([{"id": "../odd", "firstParty": False, "enabled": False}, {"id": "ok.plugin", "enabled": True}])
        with patch.object(backend, "run", side_effect=[live, "[]"]):
            items = backend.inventory()
        self.assertEqual([(p["id"], p["managed"], p["firstParty"]) for p in items], [("../odd", False, False), ("ok.plugin", False, False)])

    def test_missing_plugin_is_not_mutated(self):
        with patch.object(backend, "inventory", return_value=[]), patch.object(backend, "run") as run:
            with self.assertRaises(backend.OperationError):
                backend.perform({"action": "enable", "id": "test.gone"})
            run.assert_not_called()


if __name__ == "__main__":
    unittest.main()
