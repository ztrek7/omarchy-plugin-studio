"""Real Git histories exercise evidence without executing incoming files."""
import json
from pathlib import Path
import subprocess
import tempfile
import unittest
from unittest.mock import patch

import backend
import security_scan
from update_evidence import collect, describe_commit


class Evidence(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.path = Path(temporary.name)
        self.git("init", "-b", "main")
        self.git("config", "user.email", "test@example.invalid")
        self.git("config", "user.name", "Test")
        self.write("manifest.json", json.dumps({"version": "1.0", "entryPoints": {"panel": "Panel.qml"}}))
        self.write("Panel.qml", "Item {}")
        self.commit("Initial")
        self.before = self.git("rev-parse", "HEAD")

    def git(self, *args):
        return subprocess.check_output(["git", "-C", str(self.path), *args], stderr=subprocess.DEVNULL, text=True).strip()

    def write(self, name, text):
        target = self.path / name
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(text)

    def commit(self, subject):
        self.git("add", ".")
        self.git("commit", "--allow-empty", "-m", subject)

    def evidence(self):
        return collect(backend.git, self.path, self.before, self.git("rev-parse", "HEAD"))

    def test_only_explicit_author_categories_are_classified(self):
        self.commit("Fix the panel maybe")
        self.commit("feat(panel)!: Add hourly forecast")
        self.commit("fix: Refresh after reconnecting")
        result = self.evidence()
        self.assertEqual([c["kind"] for c in result["commits"]], ["Fix", "Feature", "Change"])
        self.assertTrue(result["commits"][1]["breaking"])
        self.assertIn("author descriptions", result["source"])
        self.assertEqual(result["facts"], [])  # Unchanged version is not a fabricated version bump.
        self.assertEqual(result["baseRevision"], self.before)

    def test_metadata_changes_are_facts_not_feature_guesses(self):
        self.write("manifest.json", json.dumps({"version": "1.1", "entryPoints": {"panel": "New.qml"}}))
        self.write("Cargo.lock", "uninterpreted")
        self.write("engine/release.pin", "uninterpreted")
        self.commit("Update files")
        result = self.evidence()
        self.assertIn("Version 1.0 → 1.1", result["facts"])
        self.assertTrue(any("entry points changed" in fact for fact in result["facts"]))
        self.assertTrue(any("Cargo.lock" in fact and "not assessed" in fact for fact in result["facts"]))

    def test_missing_malformed_oversized_and_linked_manifest(self):
        for value in ("[]", "broken", " " * (65536 + 1)):
            self.write("manifest.json", value)
            self.commit("Update metadata")
            self.assertTrue(self.evidence()["limitations"])
        (self.path / "manifest.json").unlink()
        (self.path / "manifest.json").symlink_to("/etc/passwd")
        self.commit("Link metadata")
        result = self.evidence()
        self.assertIn("not a regular file", result["limitations"][0])
        self.assertNotIn("root:", json.dumps(result))
        (self.path / "manifest.json").unlink()
        self.commit("Remove metadata")
        self.assertEqual(self.evidence()["facts"], [])
        self.assertTrue(any("manifest missing" in note for note in self.evidence()["limitations"]))

    def test_history_limit_is_explicit_and_subjects_remain_data(self):
        for i in range(14):
            self.commit("change " + str(i))
        result = self.evidence()
        self.assertEqual((result["commitCount"], len(result["commits"]), result["omittedCommits"]), (14, 12, 2))
        subject = describe_commit("a" * 40, "fix: <b>do not execute $(touch marker)</b>" + "x" * 1100 + "\u202e")
        self.assertTrue(subject["truncated"])
        self.assertNotIn("\u202e", subject["subject"])
        self.assertIn("$(touch marker)", subject["description"])
        self.assertFalse((self.path / "marker").exists())

    def test_description_failure_does_not_skip_security_scan(self):
        self.commit("Update")
        after = self.git("rev-parse", "HEAD")
        self.git("fetch", ".", "HEAD")
        real_git = backend.git
        def git(path, *args, **kwargs):
            if args[0] == "fetch":
                return ""
            if args == ("rev-parse", "HEAD"):
                return self.before
            return real_git(path, *args, **kwargs)
        with patch.object(backend, "clean_repo", return_value=self.path), patch.object(backend, "git", side_effect=git), patch.object(backend, "collect_update_evidence", side_effect=ValueError("Malformed description")), patch.object(backend, "scan", return_value={"verdict": "malicious"}) as scanner:
            result = backend.check_one({"id": "test.plugin"})
        scanner.assert_called_once()
        self.assertEqual(result["state"], "available")
        self.assertEqual(result["security"]["verdict"], "malicious")
        self.assertIn("unavailable", result["evidence"]["limitations"][0])

    def test_honest_labels_preserve_machine_verdicts(self):
        self.assertEqual(security_scan.verdict([]), {"verdict": "safe", "label": "No warning patterns found", "reasons": []})
        failed = security_scan.failed_report("a", "b", "timeout")
        self.assertEqual(failed["verdict"], "risky")
        self.assertEqual(failed["label"], "Check incomplete")
        self.assertFalse(failed["complete"])


if __name__ == "__main__":
    unittest.main()
