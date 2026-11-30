"""Regression checks for revision/install races and malformed inventory metadata."""

import json
from pathlib import Path
import subprocess
import tempfile
import unittest
from unittest.mock import patch

import backend


class RevisionVerification(unittest.TestCase):
    url = "https://example.invalid/plugin.git"

    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name)
        self.plugins = self.root / "plugins"
        self.plugins.mkdir()
        self.source = self.root / "source"
        self.source.mkdir()
        self.git(self.source, "init", "-b", "main")
        self.git(self.source, "config", "user.email", "test@example.invalid")
        self.git(self.source, "config", "user.name", "Test")
        (self.source / "Widget.qml").write_text("initial\n")
        self.git(self.source, "add", ".")
        self.git(self.source, "commit", "-m", "Initial")
        self.reviewed = self.git(self.source, "rev-parse", "HEAD")
        patcher = patch.object(backend, "PLUGINS", self.plugins)
        patcher.start()
        self.addCleanup(patcher.stop)

    def git(self, path, *args):
        return subprocess.check_output(["git", "-C", str(path), *args],
                                       stderr=subprocess.DEVNULL, text=True).strip()

    def clone(self, name):
        path = self.plugins / name
        self.git(self.plugins, "clone", str(self.source), str(path))
        self.git(path, "remote", "set-url", "origin", self.url)
        return path

    def advance(self):
        (self.source / "Widget.qml").write_text("changed after review\n")
        self.git(self.source, "commit", "-am", "Changed")

    def install(self, add):
        original_run = backend.run
        commands = []

        def run(args, **kwargs):
            if args[0] == "omarchy":
                commands.append(args)
                self.assertEqual(args, ["omarchy", "plugin", "add", self.url, "--yes"])
                add()
                return "Added plugin"
            return original_run(args, **kwargs)

        with patch.object(backend, "remote_head", return_value=self.reviewed), \
                patch.object(backend, "run", side_effect=run):
            try:
                return backend.perform({"action": "install", "url": self.url, "revision": self.reviewed})
            finally:
                self.assertEqual(len(commands), 1)

    def test_install_verifies_new_matching_checkout(self):
        self.assertEqual(self.install(lambda: self.clone("test.new")), {"message": "Added plugin"})

    def test_install_matches_stored_origin_with_a_transport_rewrite(self):
        def add():
            path = self.clone("test.new")
            self.git(path, "config", "url.ssh://git@example.invalid/.insteadOf", "https://example.invalid/")
            self.assertNotEqual(self.git(path, "remote", "get-url", "origin"), self.url)
            item = {"id": path.name}
            backend.git_details(item)
            self.assertEqual(item["remote"], self.url)

        self.assertEqual(self.install(add), {"message": "Added plugin"})

    def test_install_mismatch_reports_failure_and_preserves_new_and_existing_plugins(self):
        existing = self.clone("test.existing")
        self.advance()
        with self.assertRaisesRegex(backend.OperationError, "was added.*differs from the reviewed one"):
            self.install(lambda: self.clone("test.new"))
        self.assertEqual(self.git(existing, "rev-parse", "HEAD"), self.reviewed)
        self.assertTrue((self.plugins / "test.new").is_dir())

    def test_existing_matching_repository_cannot_count_as_new_install(self):
        self.clone("test.existing")
        with self.assertRaisesRegex(backend.OperationError, "add command completed.*could not be verified"):
            self.install(lambda: None)

    def test_install_does_not_verify_unrelated_new_checkout(self):
        def add():
            path = self.clone("test.other")
            self.git(path, "remote", "set-url", "origin", "https://example.invalid/other.git")

        with self.assertRaisesRegex(backend.OperationError, "could not be verified"):
            self.install(add)

    def test_install_with_unreadable_head_reports_completed_add(self):
        def add():
            path = self.clone("test.new")
            (path / ".git/refs/heads/main").unlink()

        with self.assertRaisesRegex(backend.OperationError, "add command completed.*could not be verified"):
            self.install(add)

    def update(self, revision):
        path = self.clone("test.plugin")
        item = {"id": "test.plugin", "managed": True}
        with patch.object(backend, "inventory", return_value=[item]), \
                patch.object(backend, "clean_repo", return_value=path), \
                patch.object(backend, "remote_head", return_value=revision), \
                patch.object(backend, "run", return_value="Updated"), \
                patch.object(backend, "git", return_value=self.reviewed):
            return backend.perform({"action": "update", "ids": [item["id"]],
                                    "revisions": {item["id"]: revision}})["results"][0]

    def test_update_matching_reviewed_commit_succeeds(self):
        self.assertTrue(self.update(self.reviewed)["ok"])

    def test_update_mismatch_is_failed_activity_with_already_updated_warning(self):
        result = self.update("f" * 40)
        self.assertFalse(result["ok"])
        self.assertIn("already updated", result["message"])
        self.assertIn("differs from the reviewed one", result["message"])


class ManifestInventory(unittest.TestCase):
    def test_non_object_manifests_fall_back_to_empty_metadata(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            manifest = root / "manifest.json"
            live = json.dumps([{"id": "test.plugin"}])
            catalog = json.dumps([{"id": "test.plugin", "manifestPath": str(manifest)}])
            for value in ({}, [], None, "invalid", 1):
                with self.subTest(value=value):
                    manifest.write_text(json.dumps(value))
                    with patch.object(backend, "PLUGINS", root / "plugins"), \
                            patch.object(backend, "run", side_effect=[live, catalog]):
                        item, = backend.inventory()
                    self.assertEqual(item["description"], "")
                    self.assertEqual(item["version"], "—")
                    self.assertEqual(item["author"], "Unknown")


if __name__ == "__main__":
    unittest.main()
