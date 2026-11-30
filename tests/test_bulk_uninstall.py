import contextlib
import io
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

import backend


class BulkUninstall(unittest.TestCase):
    def setUp(self):
        self.items = [{'id': ident, 'firstParty': False, 'managed': True} for ident in ('one', 'two')]

    def test_all_ids_are_validated_before_any_removal(self):
        for ids in (None, [], 'one', ['one', '../bad'], ['one', 'missing'], ['one', 4]):
            with self.subTest(ids=ids), patch.object(backend, 'inventory', return_value=self.items), patch.object(backend, 'run') as run:
                with self.assertRaises(backend.OperationError):
                    backend.perform({'action': 'remove_many', 'ids': ids})
                run.assert_not_called()

    def test_builtin_in_batch_rejects_entire_request(self):
        self.items[1]['firstParty'] = True
        with patch.object(backend, 'inventory', return_value=self.items), patch.object(backend, 'run') as run:
            with self.assertRaisesRegex(backend.OperationError, 'Built-in'):
                backend.perform({'action': 'remove_many', 'ids': ['one', 'two']})
            run.assert_not_called()

    def test_local_changes_block_only_that_plugin_and_others_continue(self):
        with patch.object(backend, 'inventory', return_value=self.items), \
                patch.object(backend, 'check_removal', side_effect=[backend.OperationError('Local changes found'), None]) as check, \
                patch.object(backend, 'run', return_value='Removed') as run:
            result = backend.perform({'action': 'remove_many', 'ids': ['one', 'two', 'two']})
        self.assertEqual([r['ok'] for r in result['results']], [False, True])
        self.assertEqual(check.call_count, 2)
        run.assert_called_once_with(['omarchy', 'plugin', 'remove', 'two', '--yes'], timeout=90)

    def test_removal_failure_continues_and_inventory_is_revalidated(self):
        with patch.object(backend, 'inventory', side_effect=[self.items, self.items, self.items[:1]]), \
                patch.object(backend, 'check_removal'), patch.object(backend, 'run', side_effect=backend.OperationError('Native failure')) as run:
            result = backend.perform({'action': 'remove_many', 'ids': ['one', 'two']})
        self.assertEqual([r['ok'] for r in result['results']], [False, False])
        self.assertIn('no longer installed', result['results'][1]['message'])
        self.assertEqual(run.call_count, 1)

    def test_manager_is_removed_last_and_each_plugin_once(self):
        items = self.items + [{'id': backend.PLUGIN_ID, 'firstParty': False, 'managed': False}]
        with patch.object(backend, 'perform', return_value={'message': 'Removed'}) as perform:
            result = backend.remove_many({'ids': [backend.PLUGIN_ID, 'two', 'one', 'two']}, items)
        self.assertEqual([r['id'] for r in result['results']], ['two', 'one', backend.PLUGIN_ID])
        self.assertEqual(perform.call_count, 3)

    def test_malformed_inventory_preserves_results_and_continues(self):
        for source in ('live', 'catalog'):
            with self.subTest(source=source), tempfile.TemporaryDirectory() as temporary:
                installed = [{'id': ident} for ident in ('one', 'two', 'three')]
                reads = 0
                removed = []

                def run(args, **kwargs):
                    nonlocal reads
                    if args == ['omarchy', 'plugin', 'list', '--json']:
                        reads += 1
                        return '' if source == 'live' and reads == 3 else json.dumps(installed)
                    if args == ['omarchy-plugin-catalog']:
                        return '{' if source == 'catalog' and reads == 3 else '[]'
                    self.assertEqual(args[:3], ['omarchy', 'plugin', 'remove'])
                    self.assertEqual(args[4:], ['--yes'])
                    removed.append(args[3])
                    installed[:] = [item for item in installed if item['id'] != args[3]]
                    return 'Removed ' + args[3]

                with patch.object(backend, 'PLUGINS', Path(temporary)), patch.object(backend, 'run', side_effect=run):
                    result = backend.perform({'action': 'remove_many', 'ids': ['one', 'two', 'three']})
                self.assertEqual([(r['id'], r['ok']) for r in result['results']],
                                 [('one', True), ('two', False), ('three', True)])
                self.assertIn('invalid plugin inventory', result['results'][1]['message'])
                self.assertEqual(removed, ['one', 'three'])
                self.assertEqual(installed, [{'id': 'two'}])

    def test_non_git_plugin_uses_native_backup_path_without_git_check(self):
        self.items[0]['managed'] = False
        with patch.object(backend, 'inventory', return_value=self.items), patch.object(backend, 'check_removal') as check, \
                patch.object(backend, 'run', return_value='Backed up and removed') as run:
            result = backend.perform({'action': 'remove_many', 'ids': ['one']})
        check.assert_not_called()
        self.assertTrue(result['results'][0]['ok'])
        run.assert_called_once_with(['omarchy', 'plugin', 'remove', 'one', '--yes'], timeout=90)

    def test_opt_in_progress_is_compatible_with_operation_progress(self):
        output = io.StringIO()
        with patch.object(backend, 'perform', return_value={'message': 'Removed'}), contextlib.redirect_stdout(output):
            backend.remove_many({'ids': ['one', 'two'], 'stream': True}, self.items)
        events = [json.loads(line) for line in output.getvalue().splitlines()]
        self.assertEqual([(e['action'], e['completed'], e['total']) for e in events], [('remove_many', 0, 2), ('remove_many', 1, 2)])
