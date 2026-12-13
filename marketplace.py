"""Read public marketplace counts. Never send inventory or record engagement."""
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
import gzip
import io
import json
import re
import sys
import os
import stat
import tempfile
import time
from pathlib import Path
from urllib.parse import urlsplit, quote, urljoin
from urllib.request import Request, urlopen

CATALOG_URL = 'https://plugins.omarchy.org/catalog.json'
STATS_URL = 'https://api.omarchyplugins.com/v1/stats'
# The public catalog has grown beyond 16 MiB. Keep a bounded read with
# headroom for new listings and verification metadata.
MAX_BYTES = 64 * 1024 * 1024


class CatalogSizeError(ValueError):
    pass


def repository_key(value):
    if not isinstance(value, str):
        return None
    if value.startswith('git@github.com:'):
        value = 'https://github.com/' + value.removeprefix('git@github.com:')
    try:
        url = urlsplit(value)
        if url.scheme not in {'https', 'ssh'} or not url.hostname or url.query or url.fragment:
            return None
        if url.port or (url.scheme == 'https' and (url.username or url.password)):
            return None
        path = url.path.rstrip('/').removesuffix('.git')
        if not path or re.search(r'\s', path):
            return None
        host = url.hostname.lower()
        return host + (path.lower() if host == 'github.com' else path)
    except ValueError:
        return None


def count(value):
    return value if type(value) is int and 0 <= value <= 9007199254740991 else None


def image_url(value):
    """Only catalog-hosted raster previews; never local paths or arbitrary hosts."""
    if not isinstance(value, str):
        return ''
    try:
        url = urljoin('https://plugins.omarchy.org/', value)
        parsed = urlsplit(url)
    except ValueError:
        return ''
    if (parsed.netloc != 'plugins.omarchy.org' or parsed.scheme != 'https'
            or not parsed.path.startswith('/assets/img/')
            or not parsed.path.lower().endswith(('.png', '.jpg', '.jpeg', '.webp', '.gif'))):
        return ''
    return url


def listing_url(ident):
    return "https://plugins.omarchy.org/plugin.html?id=" + quote(ident, safe="")


def listings(catalog, stats):
    if not isinstance(catalog, dict) or not isinstance(catalog.get('plugins'), list):
        raise ValueError('Invalid public catalog')
    hearts = stats.get('plugins') if isinstance(stats, dict) else None
    categories = {'appearance', 'desktop', 'developer tools', 'hardware', 'other',
                  'productivity', 'system', 'widgets', 'ai', 'games', 'security', 'media'}
    result, seen = [], set()
    for plugin in catalog['plugins']:
        if not isinstance(plugin, dict) or plugin.get('builtIn'):
            continue
        ident, repo = plugin.get('id'), plugin.get('repo')
        repo_key = repository_key(repo)
        if (not isinstance(ident, str) or not re.fullmatch(r'[A-Za-z0-9][A-Za-z0-9._-]{0,127}', ident)
                or ident in seen or not repo_key or not repo.startswith('https://')):
            continue
        seen.add(ident)
        tags = [v[:80] for v in plugin.get('tags', []) if isinstance(v, str)] if isinstance(plugin.get('tags'), list) else []
        category = plugin.get('category', 'Other')
        groups = [category] if isinstance(category, str) and category else ['Other']
        groups += [t.title() if t.lower() != 'ai' else 'AI' for t in tags if t.lower() in categories]
        entry = hearts.get(ident, {'hearts': 0}) if isinstance(hearts, dict) else None
        verified = plugin.get('verificationStatus') == 'verified' and plugin.get('repositoryLayout') != 'suite'
        changed = (plugin.get('verificationCoverage') == 'update-unverified'
                   or bool(plugin.get('verificationCommit') and plugin.get('upstreamObservedCommit')
                           and plugin['verificationCommit'] != plugin['upstreamObservedCommit']))
        explanation = ('The marketplace verified the listed commit. This is not a security audit.' if verified else
                       'The marketplace has no current verification for this listing. This does not mean the plugin is harmful.')
        if changed:
            explanation += ' Current upstream differs from the verified snapshot; that newer code is not covered.'
        item = {k: str(plugin.get(k) or '')[:4000] for k in ('name', 'description', 'author', 'version', 'installNote')}
        item.update(id=ident, repo=repo, repoKey=repo_key, categories=sorted(set(groups)), tags=tags,
                    verified=verified, verification=explanation, verificationCommit=plugin.get('verificationCommit', ''),
                    observedCommit=plugin.get('upstreamObservedCommit') or '',
                    installAvailable=plugin.get('installAvailable') is True and plugin.get('repositoryLayout') != 'suite',
                    stars=count(plugin.get('stars')), hearts=count(entry.get('hearts')) if isinstance(entry, dict) else None,
                    image=image_url(plugin.get('previewImage')), thumbnail=image_url(plugin.get('previewThumbnail') or plugin.get('previewImage')),
                    updated=str(plugin.get('repositoryUpdatedAt') or plugin.get('addedAt') or ''),
                    url=listing_url(ident))
        result.append(item)
    return result


def read_bounded(stream):
    data = stream.read(MAX_BYTES + 1)
    if len(data) > MAX_BYTES:
        raise CatalogSizeError('Marketplace response exceeds the 64 MiB download limit. Update Plugin Studio to support a larger catalog.')
    return data


def fetch_json(url):
    request = Request(url, headers={'Accept': 'application/json', 'Accept-Encoding': 'gzip', 'User-Agent': 'PluginStudio/0.3'})
    with urlopen(request, timeout=12) as response:
        encoding = response.headers.get('Content-Encoding', 'identity').strip().lower()
        data = read_bounded(response)
    if encoding == 'gzip':
        with gzip.GzipFile(fileobj=io.BytesIO(data)) as decoded:
            data = read_bounded(decoded)
    return json.loads(data)


def match_plugins(installed, catalog, stats):
    if not isinstance(catalog, dict) or not isinstance(catalog.get('plugins'), list):
        raise ValueError('Invalid public catalog')
    by_repo = {}
    builtins = {}
    for plugin in catalog['plugins']:
        if not isinstance(plugin, dict):
            continue
        ident, repo = plugin.get('id'), repository_key(plugin.get('repo'))
        if not repo or not isinstance(ident, str) or not re.fullmatch(r'[A-Za-z0-9][A-Za-z0-9._-]{0,127}', ident):
            continue
        by_repo.setdefault(repo, []).append(plugin)
        if plugin.get('builtIn') is True and plugin.get('sourceType') == 'builtin':
            builtins.setdefault(ident, []).append(plugin)
    result = {}
    # Missing records mean zero only after receiving a valid aggregate response,
    # matching the website's own handling of plugins without engagement events.
    hearts = stats.get('plugins') if isinstance(stats, dict) else None
    for item in installed:
        candidates = by_repo.get(repository_key(item.get('remote')), [])
        exact = [p for p in candidates if p['id'] == item['id']]
        match = exact[0] if len(exact) == 1 else candidates[0] if len(candidates) == 1 else None
        if item.get('firstParty') is True:
            official = builtins.get(item['id'], [])
            match = official[0] if len(official) == 1 else None
        if not match:
            continue
        entry = hearts.get(match['id'], {'hearts': 0}) if isinstance(hearts, dict) else None
        result[item['id']] = {'remote': item['remote'], 'hearts': count(entry.get('hearts')) if isinstance(entry, dict) else None,
                              'stars': count(match.get('stars')), 'catalogId': match['id'],
                              'url': listing_url(match['id']),
                              'catalogUpdated': catalog.get('generatedAt', ''),
                              'snapshotVerified': (match.get('verificationSnapshotStatus') == 'verified'
                                                   or match.get('verificationStatus') == 'verified')
                                                  and match.get('repositoryLayout') != 'suite',
                              'snapshotCommit': match.get('verificationCommit', '')}
    return result


def verification_badges(installed, engagement, available):
    """Compare exact installed commits with marketplace snapshot evidence locally."""
    result = {}
    for item in installed:
        if item.get('firstParty') is True:
            continue
        entry = engagement.get(item['id'])
        commit = item.get('commit', '')
        snapshot = entry.get('snapshotCommit', '') if entry else ''
        full_commit = lambda value: isinstance(value, str) and bool(re.fullmatch(r'(?:[0-9a-f]{40}|[0-9a-f]{64})', value))
        verified_snapshot = bool(available and entry and entry['snapshotVerified'] and full_commit(snapshot))
        if not available:
            state, label, message = 'unavailable', 'Verification unavailable', 'The marketplace could not be reached. Refresh to retry.'
        elif not repository_key(item.get('remote')):
            state, label, message = 'unknown', 'Verification unknown', 'This installation has no known repository to match with the marketplace.'
        elif not entry:
            state, label, message = 'unlisted', 'Not listed', 'No unique marketplace listing matches this repository and plugin.'
        elif not verified_snapshot:
            state, label, message = 'unverified', 'Unverified', 'The marketplace provides no verified snapshot for this listing.'
        elif not full_commit(commit):
            state, label, message = 'unknown', 'Verification unknown', 'The installed commit could not be read, so its verification cannot be confirmed.'
        elif item.get('dirty') is True:
            state, label, message = 'modified', 'Local changes', 'This checkout has local changes or extra files. Its installed files are not covered by snapshot verification.'
        elif item.get('dirty') is not False:
            state, label, message = 'unknown', 'Verification unknown', 'Local files could not be fully checked. Git settings or an inspection failure may prevent verification.'
        elif commit == snapshot:
            state, label, message = 'verified', 'Verified', 'At the last refresh, the checkout was clean and its commit matched the marketplace’s verified snapshot. This is not a security audit.'
        else:
            state, label, message = 'different', 'Differs from verified', 'The installed commit differs from the marketplace’s verified snapshot. Its code is not covered by that verification.'
        result[item['id']] = {'state': state, 'label': label, 'message': message,
                              'remote': item.get('remote', ''), 'commit': commit, 'dirty': item.get('dirty'),
                              'snapshotCommit': snapshot if verified_snapshot else '',
                              'url': listing_url(entry['catalogId']) if entry else ''}
    return result


def confirm_listing(ident, repo, revision, observed):
    """Recheck the selected listing directly against the current public catalog."""
    try:
        catalog = fetch_json(CATALOG_URL)
        matches = [p for p in catalog['plugins'] if isinstance(p, dict) and p.get('id') == ident]
        rows = listings({'plugins': matches}, None)
        if len(matches) != 1 or len(rows) != 1:
            raise ValueError()
        row = rows[0]
        current = row['verificationCommit'] if row['verified'] else ''
        if (not row['installAvailable'] or row['repo'] != repo or current != revision
                or row['observedCommit'] != observed or (row['verified'] and not current)):
            raise ValueError()
        pin = current or observed
        if pin and not re.fullmatch(r'(?:[0-9a-f]{40}|[0-9a-f]{64})', pin):
            raise ValueError()
        return pin
    except Exception as exc:
        raise ValueError('Could not confirm the current listing, trust and revision. Refresh the catalog and review it again.') from exc


FRESH_SECONDS = 15 * 60
MAX_AGE = 7 * 86400


def cache_path():
    base = os.environ.get('XDG_CACHE_HOME') or Path.home() / '.cache'
    return Path(base) / 'plugin-studio' / 'catalog-v1.json'


def valid_catalog(data):
    return (isinstance(data, dict) and isinstance(data.get('plugins'), list)
            and bool(data['plugins']) and all(isinstance(p, dict) and isinstance(p.get('id'), str)
                                               for p in data['plugins'])
            and any(repository_key(p.get('repo')) for p in data['plugins']))


def safe_cache_directory(directory):
    info = directory.lstat()
    return stat.S_ISDIR(info.st_mode) and info.st_uid == os.getuid() and not info.st_mode & 0o022


def read_cache(path):
    try:
        if not safe_cache_directory(path.parent):
            return None
        fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
        with os.fdopen(fd, 'rb') as stream:
            info = os.fstat(fd)
            if (not stat.S_ISREG(info.st_mode) or info.st_uid != os.getuid()
                    or info.st_mode & 0o077 or info.st_size > MAX_BYTES):
                return None
            record = json.loads(read_bounded(stream))
        if (record['schema'] != 1 or not valid_catalog(record['catalog'])
                or not 0 <= time.time() - record['fetched'] <= MAX_AGE
                or (record['stats'] is not None and not isinstance(record['stats'].get('plugins'), dict))):
            return None
        return record
    except (OSError, ValueError, TypeError, KeyError, AttributeError):
        return None


def write_cache(path, record):
    encoded = json.dumps(record, separators=(',', ':')).encode()
    if len(encoded) > MAX_BYTES:
        raise ValueError('Catalog is too large to cache')
    path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    if not safe_cache_directory(path.parent):
        raise ValueError('Unsafe catalog cache directory')
    with tempfile.NamedTemporaryFile(dir=path.parent, delete=False) as stream:
        temporary = Path(stream.name)
        try:
            stream.write(encoded)
            stream.flush()
            temporary.replace(path)
        finally:
            temporary.unlink(missing_ok=True)


def load(installed, fetch=fetch_json, *, mode='refresh', cache=None):
    saved = read_cache(cache) if cache else None
    if saved and (mode == 'local' or (mode == 'auto' and time.time() - saved['fetched'] < FRESH_SECONDS)):
        return project(installed, saved, [], mode, time.time() - saved['fetched'] >= FRESH_SECONDS)
    if mode == 'local':
        return project(installed, None, ['Catalog unavailable. Refresh Marketplace.'], mode, True)
    warnings = []
    with ThreadPoolExecutor(max_workers=2) as pool:
        catalog_future = pool.submit(fetch, CATALOG_URL)
        stats_future = pool.submit(fetch, STATS_URL)
        try:
            catalog = catalog_future.result()
        except CatalogSizeError as error:
            catalog = None
            warnings.append(str(error))
        except Exception:
            catalog = None
            warnings.append('Marketplace unavailable. Refresh to retry.')
        try:
            stats = stats_future.result()
            if not isinstance(stats, dict) or not isinstance(stats.get('plugins'), dict):
                raise ValueError('Invalid heart counts')
        except Exception:
            stats = None
            warnings.append('Heart counts unavailable. Stars may still be shown.')
    if valid_catalog(catalog) or (cache is None and catalog == {'plugins': []}):
        record = {'schema': 1, 'fetched': time.time(), 'catalog': catalog, 'stats': stats}
        if cache:
            try:
                write_cache(cache, record)
            except (OSError, ValueError):
                warnings.append('Could not save a local catalog copy.')
        return project(installed, record, warnings, mode, False)
    if catalog is not None:
        warnings.append('The catalog response was invalid. Refresh to retry.')
    return project(installed, saved, warnings, mode, True)


def project(installed, record, warnings, mode, stale):
    catalog = record['catalog'] if record else None
    stats = record['stats'] if record else None
    stamp = datetime.fromtimestamp(record['fetched'], timezone.utc).isoformat() if record else ''
    engagement = match_plugins(installed, catalog, stats) if record else {}
    result = {'engagement': engagement, 'verification': verification_badges(installed, engagement, bool(record)),
              'message': ' '.join(warnings), 'stale': stale, 'fetchedAt': stamp}
    if mode != 'local':
        result['catalog'] = listings(catalog, stats) if catalog else []
    return result


if __name__ == '__main__':
    argument = sys.argv[1] if len(sys.argv) > 1 else 'auto'
    if argument.lstrip().startswith('['):
        # An already-open v0.2.3 window still uses the old helper interface.
        installed = json.loads(argument)
        mode = 'refresh'
    else:
        installed = json.loads(sys.stdin.readline())
        mode = argument
    print(json.dumps(load(installed, mode=mode, cache=cache_path())))
