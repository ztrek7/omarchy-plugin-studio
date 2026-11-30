import gzip
import io
import unittest
from unittest.mock import patch
import marketplace


class MarketplaceDownload(unittest.TestCase):
    @staticmethod
    def response(data, headers=None):
        response = io.BytesIO(data)
        response.headers = headers or {}
        return response

    def test_catalog_larger_than_old_limit_loads(self):
        payload = b'{"plugins": []}' + b' ' * (16 * 1024 * 1024)
        with patch('marketplace.urlopen', return_value=self.response(payload)):
            self.assertEqual(marketplace.fetch_json(marketplace.CATALOG_URL), {'plugins': []})

    def test_compressed_catalog(self):
        response = self.response(gzip.compress(b'{"plugins": []}'), {'Content-Encoding': 'gzip'})
        with patch('marketplace.urlopen', return_value=response) as get:
            self.assertEqual(marketplace.fetch_json(marketplace.CATALOG_URL), {'plugins': []})
            self.assertEqual(get.call_args.args[0].get_header('Accept-encoding'), 'gzip')

    def test_decompressed_size_is_bounded(self):
        response = self.response(gzip.compress(b' ' * 1024), {'Content-Encoding': 'gzip'})
        with patch('marketplace.MAX_BYTES', 128), patch('marketplace.urlopen', return_value=response):
            with self.assertRaises(marketplace.CatalogSizeError):
                marketplace.fetch_json(marketplace.CATALOG_URL)

    def test_oversized_response_is_bounded_and_explained(self):
        response = self.response(b' ' * 1024)
        with patch('marketplace.MAX_BYTES', 128), patch('marketplace.urlopen', return_value=response):
            with self.assertRaises(marketplace.CatalogSizeError):
                marketplace.fetch_json(marketplace.CATALOG_URL)
        def fetch(url):
            if url == marketplace.CATALOG_URL:
                raise marketplace.CatalogSizeError('Marketplace response exceeds the 64 MiB download limit.')
            return {'plugins': {}}
        result = marketplace.load([], fetch=fetch)
        self.assertEqual(result['catalog'], [])
        self.assertIn('64 MiB download limit', result['message'])


class MarketplaceCounts(unittest.TestCase):
    def setUp(self):
        self.installed = [{'id': 'example.widget', 'remote': 'https://github.com/Example/widget.git'}]
        self.plugin = {'id': 'example.widget', 'repo': 'https://github.com/example/widget', 'stars': 12}
        self.catalog = {'plugins': [self.plugin]}

    def match(self, stats):
        return marketplace.match_plugins(self.installed, self.catalog, stats)

    def test_repo_identity_and_counts(self):
        result = self.match({'plugins': {'example.widget': {'hearts': 7}}})['example.widget']
        self.assertEqual((result['hearts'], result['stars']), (7, 12))
        self.assertEqual(result['remote'], self.installed[0]['remote'])
        self.assertEqual(result['url'], 'https://plugins.omarchy.org/plugin.html?id=example.widget')

    def test_same_id_from_different_repo_is_not_a_match(self):
        self.installed[0]['remote'] = 'https://github.com/other/widget'
        self.assertEqual(self.match({'plugins': {}}), {})

    def test_unknown_is_distinct_from_zero(self):
        self.assertEqual(self.match({'plugins': {}})['example.widget']['hearts'], 0)
        self.assertIsNone(self.match(None)['example.widget']['hearts'])
        self.plugin.pop('stars')
        self.assertIsNone(self.match(None)['example.widget']['stars'])

    def test_invalid_counts_are_not_displayed(self):
        for invalid in [True, -1, '42', 0.5, 2**54]:
            with self.subTest(invalid=invalid):
                self.plugin['stars'] = invalid
                result = self.match({'plugins': {'example.widget': {'hearts': invalid}}})['example.widget']
                self.assertIsNone(result['stars'])
                self.assertIsNone(result['hearts'])

    def test_ambiguous_monorepo_does_not_borrow_another_plugins_hearts(self):
        self.catalog['plugins'].append({**self.plugin, 'id': 'example.other'})
        self.installed[0]['id'] = 'example.unknown'
        self.assertEqual(self.match({'plugins': {}}), {})

    def test_ssh_remotes_match_without_contacting_them(self):
        self.installed[0]['remote'] = 'git@github.com:Example/widget.git'
        self.assertIn('example.widget', self.match({'plugins': {}}))
        self.assertIsNone(marketplace.repository_key('https://github.com.evil/other?repo=widget'))
        self.assertIsNone(marketplace.repository_key('https://user:password@github.com/example/widget'))

    def test_partial_outage_keeps_stars_and_does_not_send_inventory(self):
        urls = []
        def fetch(url):
            urls.append(url)
            if url == marketplace.STATS_URL:
                raise OSError('Offline')
            return self.catalog
        result = marketplace.load(self.installed, fetch=fetch)
        self.assertEqual(result['engagement']['example.widget']['stars'], 12)
        self.assertIsNone(result['engagement']['example.widget']['hearts'])
        self.assertIn('Heart counts unavailable', result['message'])
        self.assertCountEqual(urls, [marketplace.CATALOG_URL, marketplace.STATS_URL])

    def test_catalog_failure_is_optional(self):
        result = marketplace.load(self.installed, fetch=lambda url: {})
        self.assertFalse(result['engagement'])
        self.assertTrue(result['message'])

    def test_builtins_match_official_ids_without_a_git_remote(self):
        self.installed = [{'id': 'omarchy.clock', 'remote': '', 'firstParty': True}]
        self.catalog = {'plugins': [{'id': 'omarchy.clock', 'repo': 'https://github.com/omacom/omarchy',
                                    'builtIn': True, 'sourceType': 'builtin'}]}
        result = self.match({'plugins': {'omarchy.clock': {'hearts': 8}}})['omarchy.clock']
        self.assertEqual(result['hearts'], 8)
        self.assertIsNone(result['stars'])
        self.installed[0]['firstParty'] = False
        self.assertEqual(self.match({'plugins': {}}), {})

    def test_browse_verification_categories_and_images(self):
        self.plugin.update(name='Example', category='Appearance', tags=['system'], verificationStatus='verified',
                           verificationCommit='a' * 40, upstreamObservedCommit='b' * 40, installAvailable=True,
                           previewImage='assets/img/plugins/example.webp')
        entry = marketplace.listings(self.catalog, {'plugins': {}})[0]
        self.assertEqual(entry['url'], 'https://plugins.omarchy.org/plugin.html?id=example.widget')
        self.assertTrue(entry['verified'])
        self.assertTrue(entry['installAvailable'])
        self.assertEqual(entry['categories'], ['Appearance', 'System'])
        self.assertIn('newer code is not covered', entry['verification'])
        self.assertEqual(entry['image'], 'https://plugins.omarchy.org/assets/img/plugins/example.webp')
        self.assertEqual(entry['hearts'], 0)

    def test_unverified_suite_and_unsafe_preview_handling(self):
        self.plugin.update(repositoryLayout='suite', verificationStatus='verified', installAvailable=True,
                           previewImage='file:///etc/passwd', previewThumbnail='https://other.invalid/image.png')
        entry = marketplace.listings(self.catalog, None)[0]
        self.assertFalse(entry['verified'])
        self.assertFalse(entry['installAvailable'])
        self.assertEqual(entry['image'], '')
        self.assertEqual(entry['thumbnail'], '')
        self.assertIsNone(entry['hearts'])
        self.assertFalse(marketplace.image_url('https://plugins.omarchy.org/assets/img/payload.svg'))

    def test_browse_never_trusts_a_snapshot_flag_as_current_verification(self):
        self.plugin.update(verificationSnapshotStatus='verified', verificationStatus='unverified')
        self.assertFalse(marketplace.listings(self.catalog, None)[0]['verified'])


if __name__ == '__main__':
    unittest.main()
