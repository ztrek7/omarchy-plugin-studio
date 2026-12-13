import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import time
import unittest
from unittest.mock import patch

import backend
import marketplace


class CatalogCache(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.cache = Path(temporary.name) / "cache/catalog.json"
        self.sha = "a" * 40
        self.row = dict(id="fixture.clock", name="Clock", repo="https://example.invalid/clock",
                        verificationStatus="verified", verificationCommit=self.sha,
                        upstreamObservedCommit=self.sha, installAvailable=True)
        self.calls = []

    def fetch(self, url):
        self.calls.append(url)
        return {"plugins": [self.row]} if url == marketplace.CATALOG_URL else {"plugins": {}}

    def offline(self, url):
        raise OSError("offline")

    def test_refresh_auto_local_and_offline(self):
        first = marketplace.load([], self.fetch, cache=self.cache)
        self.assertEqual(len(self.calls), 2)
        self.assertEqual(self.cache.stat().st_mode & 0o777, 0o600)
        cached = marketplace.load([], self.fetch, cache=self.cache, mode="auto")
        self.assertEqual(cached["catalog"], first["catalog"])
        local = marketplace.load([], self.fetch, cache=self.cache, mode="local")
        self.assertNotIn("catalog", local)
        self.assertEqual(len(self.calls), 2)
        fallback = marketplace.load([], self.offline, cache=self.cache)
        self.assertTrue(fallback["stale"])
        self.assertEqual(fallback["fetchedAt"], first["fetchedAt"])
        self.assertEqual(fallback["catalog"], first["catalog"])
        marketplace.load([], self.fetch, cache=self.cache, mode="refresh")
        self.assertEqual(len(self.calls), 4)

    def test_window_open_before_upgrade_can_still_read_marketplace(self):
        marketplace.load([], self.fetch, cache=self.cache)
        # v0.2.3 keeps its window open during a self-update and passes inventory
        # as its sole argument. A new window sends it on standard input.
        record = marketplace.read_cache(self.cache)
        env = dict(os.environ, XDG_CACHE_HOME=str(self.cache.parent))
        marketplace.write_cache(self.cache.parent / "plugin-studio/catalog-v1.json", record)
        offline_runner = ("import runpy, sys; from unittest.mock import patch; sys.argv = sys.argv[1:]; "
                          "patch('urllib.request.urlopen', side_effect=OSError('offline')).start(); "
                          "runpy.run_path(sys.argv[0], run_name='__main__')")
        for arguments, payload in [(["[]"], ""), (["auto"], "[]\n")]:
            with self.subTest(arguments=arguments):
                result = subprocess.run([sys.executable, "-B", "-c", offline_runner, marketplace.__file__, *arguments],
                                        env=env, input=payload, text=True, capture_output=True, timeout=5)
                self.assertEqual(result.returncode, 0, result.stderr)
                self.assertEqual(json.loads(result.stdout)["catalog"][0]["id"], self.row["id"])

    def test_broken_optional_preview_keeps_listing_available_offline(self):
        marketplace.load([], self.fetch, cache=self.cache)
        self.row.update(version="1.1", previewImage="https://[incomplete")
        refreshed = marketplace.load([], self.fetch, cache=self.cache)
        offline = marketplace.load([], self.offline, cache=self.cache)
        self.assertTrue(offline["stale"])
        self.assertEqual(offline["catalog"], refreshed["catalog"])
        row = offline["catalog"][0]
        self.assertEqual((row["version"], row["image"], row["thumbnail"]), ("1.1", "", ""))

    def test_revoked_selection_never_reaches_a_mutator(self):
        with patch.object(marketplace, "fetch_json", side_effect=self.offline), patch.object(backend, "run") as run:
            with self.assertRaisesRegex(ValueError, "confirm"):
                backend.perform(dict(action="install", listingId=self.row["id"], url=self.row["repo"],
                                     revision=self.sha, observedCommit=self.sha))
            run.assert_not_called()

    def test_invalid_expired_oversize_cache_is_ignored(self):
        marketplace.load([], self.fetch, cache=self.cache)
        record = json.loads(self.cache.read_text())
        for invalid in (None, {"schema": 0}, dict(record, fetched=time.time() - marketplace.MAX_AGE - 5),
                        dict(record, catalog={"plugins": [None]}), dict(record, fetched=time.time() + 50)):
            self.cache.write_text(json.dumps(invalid))
            self.assertIsNone(marketplace.read_cache(self.cache))
        with self.cache.open("wb") as f:
            f.truncate(marketplace.MAX_BYTES + 1)
        self.assertIsNone(marketplace.read_cache(self.cache))

    def test_private_cache_rejects_shared_file_or_linked_directory(self):
        marketplace.load([], self.fetch, cache=self.cache)
        self.cache.chmod(0o644)
        self.assertIsNone(marketplace.read_cache(self.cache))
        self.cache.chmod(0o600)
        alias = self.cache.parent.with_name("alias")
        alias.symlink_to(self.cache.parent, target_is_directory=True)
        self.assertIsNone(marketplace.read_cache(alias / self.cache.name))
        with self.assertRaises(ValueError):
            marketplace.write_cache(alias / self.cache.name, {})

    def test_fresh_authority_required_even_when_cache_is_verified(self):
        args = (self.row["id"], self.row["repo"], self.sha, self.sha)
        with patch.object(marketplace, "fetch_json", side_effect=self.fetch):
            self.assertEqual(marketplace.confirm_listing(*args), self.sha)
            for changes in (dict(installAvailable=False), dict(verificationStatus="unverified"),
                            dict(upstreamObservedCommit="b" * 40), dict(repo="https://other.invalid/clock")):
                with patch.dict(self.row, changes), self.assertRaises(ValueError):
                    marketplace.confirm_listing(*args)
        with patch.object(marketplace, "fetch_json", side_effect=self.offline), self.assertRaises(ValueError):
            marketplace.confirm_listing(*args)


class OperationLock(unittest.TestCase):
    def test_linked_lock_is_refused_and_file_contents_survive(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            saved = root / "saved"
            saved.write_text("keep")
            (root / "plugin-studio.lock").symlink_to(saved)
            result = subprocess.run([sys.executable, "-B", backend.__file__], input='{"action":"list"}\n',
                                    text=True, capture_output=True, env=dict(os.environ, XDG_RUNTIME_DIR=temp))
            self.assertNotEqual(result.returncode, 0)
            self.assertFalse(json.loads(result.stdout)["ok"])
            self.assertEqual(saved.read_text(), "keep")


@unittest.skipUnless(Path("/usr/share/omarchy/bin/omarchy-plugin-remove").is_file(), "Omarchy CLI required")
class ProtectedRemoval(unittest.TestCase):
    def test_non_git_folder_has_private_backup_and_backup_failure_blocks_removal(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            plugins = root / "plugins"
            path = plugins / "local.clock"
            path.mkdir(parents=True)
            (path / "pref").write_text("local user preference")
            item = dict(id=path.name, firstParty=False, managed=False)
            with patch.object(backend, "PLUGINS", plugins), patch.object(backend, "inventory", return_value=[item]):
                with patch.dict(os.environ, XDG_STATE_HOME=str(plugins)), patch.object(backend, "run") as run:
                    with self.assertRaises(backend.OperationError):
                        backend.perform(dict(action="remove", id=path.name))
                    run.assert_not_called()
                with patch.dict(os.environ, XDG_STATE_HOME=str(root / "state")), patch.object(backend, "run", return_value="Moved"):
                    result = backend.perform(dict(action="remove", id=path.name))
                backup = Path(result["message"].split("Recovery copy: ")[1])
                self.assertFalse(backup.is_relative_to(plugins))
                self.assertEqual((backup / "pref").read_text(), "local user preference")

    def test_mixed_batch_preserves_files_and_clean_checkout_backup(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            plugins = root / ".config/omarchy/plugins"
            plugins.mkdir(parents=True)
            env = dict(HOME=tmp, XDG_STATE_HOME=str(root / "state"), GIT_CONFIG_NOSYSTEM="1",
                       PATH=str(root / "bin") + ":" + os.environ["PATH"])
            (root / "bin").mkdir()
            shell = root / "bin/omarchy-shell"
            shell.write_text('#!/bin/sh\ncase "$*" in "shell listPlugins") echo "[]";; "shell rescanPlugins") exit 0;; *) exit 1;; esac\n')
            shell.chmod(0o700)
            def git(path, *args):
                return subprocess.check_output(["git", "-C", str(path), *args], stderr=subprocess.DEVNULL, text=True).strip()
            with patch.dict(os.environ, env), patch.object(backend, "PLUGINS", plugins):
                origin = root / "upstream"
                origin.mkdir()
                git(origin, "init", "-b", "main")
                git(origin, "config", "user.name", "Test")
                git(origin, "config", "user.email", "test@example.invalid")
                (origin / ".gitignore").write_text("personal.ini\n")
                (origin / "readme").write_text("public file\n")
                git(origin, "add", ".")
                git(origin, "commit", "-m", "Initial")
                names = ["ignored", "stash", "uncertain", "clean"]
                for name in names:
                    git(plugins, "clone", str(origin), name)
                (plugins / "ignored/personal.ini").write_text("fixture preference")
                stashed = plugins / "stash"
                (stashed / "readme").write_text("unfinished edit")
                git(stashed, "-c", "user.name=Test", "-c", "user.email=test@example.invalid", "stash")
                git(plugins / "uncertain", "remote", "set-url", "origin", str(root / "absent"))
                inventory = [dict(id=n, firstParty=False, managed=True) for n in names]
                with patch.object(backend, "inventory", return_value=inventory):
                    result = backend.perform(dict(action="remove_many", ids=names))["results"]
                self.assertEqual([r["ok"] for r in result], [False, False, False, True], result)
                self.assertEqual((plugins / "ignored/personal.ini").read_text(), "fixture preference")
                self.assertEqual(git(stashed, "show", "stash@{0}:readme"), "unfinished edit")
                self.assertTrue((plugins / "uncertain").is_dir())
                self.assertFalse((plugins / "clean").exists())
                backup = Path(result[-1]["message"].split("Recovery copy: ")[1])
                self.assertEqual(backup.parent.stat().st_mode & 0o777, 0o700)
                self.assertEqual(git(backup, "rev-parse", "HEAD"), git(origin, "rev-parse", "HEAD"))
                self.assertEqual((backup / "readme").read_text(), "public file\n")
