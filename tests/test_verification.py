from pathlib import Path
import py_compile
import subprocess
import tempfile
import unittest
from unittest.mock import patch

import backend
import marketplace


class InstalledVerification(unittest.TestCase):
    def setUp(self):
        self.item = {'id': 'test.plugin', 'remote': 'https://github.com/example/plugin.git', 'commit': 'a' * 40, 'dirty': False}
        self.listing = {'id': 'test.plugin', 'repo': 'https://github.com/example/plugin',
                        'verificationSnapshotStatus': 'verified', 'verificationStatus': 'verified',
                        'verificationCommit': 'a' * 40}
        self.catalog = {'plugins': [self.listing]}

    def badge(self, catalog=None):
        data = self.catalog if catalog is None else catalog
        result = marketplace.load([self.item], fetch=lambda url: data if url == marketplace.CATALOG_URL else {'plugins': {}})
        return result['verification'][self.item['id']]

    def test_exact_snapshot_match(self):
        self.assertEqual(self.badge()['state'], 'verified')
        self.assertIn('not a security audit', self.badge()['message'])
        self.assertEqual(self.badge()['commit'], self.item['commit'])

    def test_newer_upstream_does_not_invalidate_installed_verified_snapshot(self):
        self.listing.update(verificationStatus='unverified', verificationCoverage='update-unverified', upstreamObservedCommit='b' * 40)
        self.assertEqual(self.badge()['state'], 'verified')
        self.item['commit'] = 'b' * 40
        self.assertEqual(self.badge()['state'], 'different')

    def test_missing_or_abbreviated_installed_commit_is_not_verified(self):
        for commit in ('', 'a' * 7, None):
            self.item['commit'] = commit
            self.assertEqual(self.badge()['state'], 'unknown')

    def test_unverified_or_invalid_snapshot(self):
        for snapshot in ('', 'a' * 7, None, {}):
            self.listing['verificationCommit'] = snapshot
            self.assertEqual(self.badge()['state'], 'unverified')
            self.assertEqual(self.badge()['snapshotCommit'], '')
        self.listing.update(verificationCommit='a' * 40, verificationStatus='unverified', verificationSnapshotStatus='unverified')
        self.assertEqual(self.badge()['state'], 'unverified')
        self.assertEqual(self.badge()['snapshotCommit'], '')

    def test_same_id_in_unrelated_repository_is_not_verified(self):
        self.item['remote'] = 'https://github.com/other/plugin'
        self.assertEqual(self.badge()['state'], 'unlisted')

    def test_ambiguous_repository_and_suite_are_not_verified(self):
        self.catalog['plugins'].append({**self.listing, 'id': 'another.plugin'})
        self.item['id'] = 'unknown.plugin'
        self.assertEqual(self.badge()['state'], 'unlisted')
        self.item['id'] = 'test.plugin'
        self.assertEqual(self.badge()['state'], 'verified')
        self.listing['repositoryLayout'] = 'suite'
        self.assertEqual(self.badge()['state'], 'unverified')
        self.assertEqual(self.badge()['snapshotCommit'], '')

    def test_unknown_local_file_state_cannot_be_verified(self):
        for dirty in (None, '', 0, 'false'):
            self.item['dirty'] = dirty
            self.assertEqual(self.badge()['state'], 'unknown')
        del self.item['dirty']
        self.assertEqual(self.badge()['state'], 'unknown')

    def test_local_changes_are_not_covered_by_verified_snapshot(self):
        self.item['dirty'] = True
        badge = self.badge()
        self.assertEqual(badge['state'], 'modified')
        self.assertEqual(badge['label'], 'Local changes')
        self.assertTrue(badge['dirty'])
        self.assertEqual(badge['snapshotCommit'], self.listing['verificationCommit'])

    def test_outage_is_not_misreported_as_unlisted(self):
        self.assertEqual(self.badge({})['state'], 'unavailable')
        self.assertEqual(self.badge({'plugins': []})['state'], 'unlisted')
        self.item['remote'] = ''
        self.assertEqual(self.badge()['state'], 'unknown')

    def test_heart_outage_does_not_erase_verification(self):
        def fetch(url):
            if url == marketplace.STATS_URL:
                raise OSError('offline')
            return self.catalog
        result = marketplace.load([self.item], fetch=fetch)
        self.assertEqual(result['verification'][self.item['id']]['state'], 'verified')
        self.assertIsNone(result['engagement'][self.item['id']]['hearts'])

    def test_inventory_includes_full_commit(self):
        item = {'id': 'test.plugin'}
        with patch.object(backend, 'git', side_effect=[self.item['remote'], 'a' * 7, 'a' * 40]), \
                patch.object(backend, 'verification_dirty', return_value=False):
            backend.git_details(item)
        self.assertEqual(item['commit'], 'a' * 40)
        self.assertEqual(item['revision'], 'a' * 7)
        self.assertIs(item['dirty'], False)

    def test_file_status_failure_clears_previous_clean_state(self):
        item = dict(self.item)
        with patch.object(backend, 'git', side_effect=[self.item['remote'], 'a' * 7, 'a' * 40]), \
                patch.object(backend, 'verification_dirty', side_effect=backend.OperationError('Cannot read status')):
            backend.git_details(item)
        self.assertIsNone(item['dirty'])
        self.assertIn('Cannot read status', item['gitError'])
        self.item = item
        self.assertEqual(self.badge()['state'], 'unknown')


class CheckoutVerification(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        root = Path(temp.name)
        self.path = root / 'test.plugin'
        self.path.mkdir()
        self.git('init', '-b', 'main')
        self.git('config', 'user.email', 'test@example.invalid')
        self.git('config', 'user.name', 'Test')
        self.git('remote', 'add', 'origin', 'https://github.com/example/plugin')
        (self.path / 'Main.qml').write_text('original\n')
        (self.path / '.gitignore').write_text('ignored.qml\n')
        self.git('add', '.')
        self.git('commit', '-m', 'Initial plugin')
        self.commit = self.git('rev-parse', 'HEAD')
        patcher = patch.object(backend, 'PLUGINS', root)
        patcher.start()
        self.addCleanup(patcher.stop)

    def git(self, *args):
        return subprocess.check_output(['git', '-c', 'core.hooksPath=/dev/null', '-c', 'commit.gpgsign=false',
                                        '-C', str(self.path), *args], stderr=subprocess.DEVNULL, text=True).strip()

    def badge(self):
        item = {'id': 'test.plugin'}
        backend.git_details(item)
        catalog = {'plugins': [{'id': item['id'], 'repo': item['remote'],
                               'verificationSnapshotStatus': 'verified', 'verificationCommit': self.commit}]}
        result = marketplace.load([item], fetch=lambda url: catalog if url == marketplace.CATALOG_URL else {'plugins': {}})
        return result['verification'][item['id']]

    def test_edit_and_restore_at_same_commit(self):
        self.assertEqual(self.badge()['state'], 'verified')
        (self.path / 'Main.qml').write_text('local changes\n')
        self.assertEqual(self.badge()['state'], 'modified')
        self.assertEqual(self.badge()['commit'], self.commit)
        (self.path / 'Main.qml').write_text('original\n')
        self.assertEqual(self.badge()['state'], 'verified')

    def test_staged_changes(self):
        (self.path / 'Main.qml').write_text('staged changes\n')
        self.git('add', 'Main.qml')
        self.assertEqual(self.badge()['state'], 'modified')

    def test_hidden_index_changes_are_unknown_without_changing_index_flags(self):
        for flag in ('assume-unchanged', 'skip-worktree'):
            with self.subTest(flag=flag):
                self.git('update-index', '--' + flag, 'Main.qml')
                (self.path / 'Main.qml').write_text('modified\n')
                before = self.git('ls-files', '-v')
                self.assertEqual(self.badge()['state'], 'unknown')
                self.assertEqual(self.git('ls-files', '-v'), before)
                self.git('update-index', '--no-' + flag, 'Main.qml')
                self.assertEqual(self.badge()['state'], 'modified')
                (self.path / 'Main.qml').write_text('original\n')
                self.assertEqual(self.badge()['state'], 'verified')

    def test_filter_is_never_run_and_cannot_hide_changed_contents(self):
        marker = self.path / '.git/filter-executed'
        for driver in ('probe', 'unspecified', 'unset'):
            with self.subTest(driver=driver):
                self.git('config', f'filter.{driver}.clean', "touch .git/filter-executed; printf 'original\\n'")
                # An unused driver (including a global Git LFS installation) is harmless.
                self.assertEqual(self.badge()['state'], 'verified')
                (self.path / '.git/info/attributes').write_text(f'Main.qml filter={driver}\n')
                (self.path / 'Main.qml').write_text('modified\n')
                self.assertEqual(self.badge()['state'], 'unknown')
                self.assertFalse(marker.exists())
                (self.path / '.git/info/attributes').write_text('')
                (self.path / 'Main.qml').write_text('original\n')
        (self.path / 'Main.qml').write_text('modified\n')
        self.assertEqual(self.badge()['state'], 'modified')
        self.assertFalse(marker.exists())

    def test_submodules_cannot_claim_fully_inspected_contents(self):
        self.git('update-index', '--add', '--cacheinfo', '160000', self.commit, 'vendor')
        self.assertEqual(self.badge()['state'], 'unknown')

    def test_deleted_files(self):
        (self.path / 'Main.qml').unlink()
        self.assertEqual(self.badge()['state'], 'modified')

    def test_ignored_cache_must_match_tracked_source(self):
        source = self.path / 'example.py'
        source.write_text('raise RuntimeError("verification must never import this module")\n')
        self.git('add', 'example.py')
        self.git('commit', '-m', 'Add module')
        self.commit = self.git('rev-parse', 'HEAD')
        for rule in ('__pycache__/', '*.pyc'):
            (self.path / '.git/info/exclude').write_text(rule + '\n')
            for mode in py_compile.PycInvalidationMode:
                with self.subTest(rule=rule, mode=mode):
                    cache = Path(py_compile.compile(str(source), doraise=True, optimize=1,
                                                    invalidation_mode=mode))
                    original = cache.read_bytes()
                    self.assertEqual(self.badge()['state'], 'verified')
                    cache.write_bytes(original + b'extra')
                    self.assertEqual(self.badge()['state'], 'modified')
                    cache.write_bytes(original[:-1] + bytes([original[-1] ^ 1]))
                    self.assertEqual(self.badge()['state'], 'modified')
                    cache.write_bytes(original)
                    extra = cache.with_name('orphan.' + cache.name.split('.', 1)[1])
                    extra.write_bytes(original)
                    self.assertEqual(self.badge()['state'], 'modified')
                    extra.unlink()
                    cache.unlink()
                    cache.symlink_to(source)
                    self.assertEqual(self.badge()['state'], 'modified')
                    cache.unlink()
        py_compile.compile(str(source), doraise=True)
        source.write_text('value = 2\n')
        self.assertEqual(self.badge()['state'], 'modified')

    def test_extra_files_even_when_ignored_or_hidden_by_status_config(self):
        self.git('config', 'status.showUntrackedFiles', 'no')
        for name in ('untracked.qml', 'ignored.qml'):
            with self.subTest(name=name):
                path = self.path / name
                path.write_text('extra code\n')
                self.assertEqual(self.badge()['state'], 'modified')
                path.unlink()
                self.assertEqual(self.badge()['state'], 'verified')
