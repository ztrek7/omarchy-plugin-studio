"""Exercise overlapping inventory/catalog requests through the native QML Process."""
import json
import os
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest


@unittest.skipUnless(shutil.which('quickshell') and Path('/usr/share/omarchy/shell/Commons').is_dir(),
                     'Native Omarchy UI unavailable')
class VerificationRefreshUI(unittest.TestCase):
    def test_pending_refresh_uses_latest_inventory_after_success_or_failure(self):
        source = Path(__file__).resolve().parents[1]
        for fail_first in (False, True):
            with self.subTest(fail_first=fail_first), tempfile.TemporaryDirectory(prefix='plugin-verification-ui-') as temporary:
                root = Path(temporary)
                for name in ('App.qml', 'MarketplaceView.qml'):
                    shutil.copy2(source / name, root / name)
                shutil.copytree(source / 'ui', root / 'ui')
                shutil.copytree(source / 'tests', root / 'tests', ignore=shutil.ignore_patterns('__pycache__'))
                shutil.copy2(source / 'marketplace.py', root / 'marketplace_runtime.py')
                (root / 'backend.py').write_text('''import json, sys
from pathlib import Path
root = Path(__file__).parent
assert len(sys.argv) == 1
assert json.loads(sys.stdin.readline())['action'] == 'list'
counter = root / 'inventory_calls'
n = int(counter.read_text()) + 1 if counter.exists() else 1
counter.write_text(str(n))
p = next(p for p in json.loads((root / 'tests/demo.json').read_text())['plugins'] if p['id'] == 'example.weather')
p.update(remote='https://github.com/example/plugin', commit=('b' if n > 2 else 'a') * 40,
         revision='bbbbbbb' if n > 2 else 'aaaaaaa', dirty=n == 2)
print(json.dumps({'ok': True, 'plugins': [p]}))
''')
                (root / 'marketplace.py').write_text('''import json, sys, time
from pathlib import Path
import marketplace_runtime as marketplace
root = Path(__file__).parent
requests = root / 'catalog_requests'
assert len(sys.argv) == 2
payload = sys.stdin.readline().strip()
first = not requests.exists()
with requests.open('a') as stream:
    stream.write(payload + '\\n')
if first:
    time.sleep(2)
    if (root / 'fail_first').exists():
        raise SystemExit(1)
catalog = {'plugins': [{'id': 'example.weather', 'repo': 'https://github.com/example/plugin',
                       'verificationSnapshotStatus': 'verified', 'verificationCommit': 'a' * 40}]}
print(json.dumps(marketplace.load(json.loads(payload),
    fetch=lambda url: catalog if url == marketplace.CATALOG_URL else {'plugins': {}})))
''')
                if fail_first:
                    (root / 'fail_first').touch()
                (root / 'Probe.qml').write_text('''import QtQuick
import Quickshell
import "."
App {
    id: app
    property int step: 0
    function require(value, message) {
        if (!value) { console.error(message); Qt.exit(1); throw new Error(message) }
    }
    Timer {
        interval: 40; running: true; repeat: true
        property int ticks: 0
        onTriggered: {
            app.require(++ticks < 200, "verification refresh timed out")
            if (app.step === 0 && app.plugins.length && !app.busy) {
                app.require(app.plugins[0].dirty === false, "first inventory must be clean")
                app.require(app.communityMessage === "Loading marketplace counts…", "catalog must be pending")
                app.execute({action: "list"})
                app.step = 1
            } else if (app.step === 1 && !app.busy && app.plugins[0].dirty === true) {
                app.require(!app.communityFetchedAt, "refresh must overlap first catalog request")
                app.require(app.verificationFor(app.plugins[0]).state !== "verified", "dirty state cannot reuse evidence")
                app.execute({action: "list"})
                app.step = 2
            } else if (app.step === 2 && !app.busy && app.plugins[0].commit === "b".repeat(40)) {
                app.require(!app.communityFetchedAt, "both refreshes must overlap first request")
                app.step = 3
            } else if (app.step === 3 && app.verificationFor(app.plugins[0]).state === "different") {
                app.require(!app.communityRefreshPending, "queued refresh must be consumed")
                console.log("VERIFICATION REFRESH PASSED")
                Qt.quit()
            }
        }
    }
}
''')
                runtime = root / 'runtime'
                runtime.mkdir(mode=0o700)
                env = dict(os.environ, QT_QPA_PLATFORM='offscreen', QT_QPA_PLATFORMTHEME='generic',
                           QT_QUICK_CONTROLS_STYLE='Basic', QT_QUICK_BACKEND='software',
                           PLUGIN_STUDIO_DEMO='0', HOME=str(root), XDG_CONFIG_HOME=str(root/'config'),
                           XDG_STATE_HOME=str(root/'state'), XDG_RUNTIME_DIR=str(runtime))
                result = subprocess.run(['quickshell', '-p', str(root / 'Probe.qml')], env=env,
                                        capture_output=True, text=True, timeout=15)
                self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
                self.assertIn('VERIFICATION REFRESH PASSED', result.stdout + result.stderr)
                requests = [json.loads(line) for line in (root / 'catalog_requests').read_text().splitlines()]
                self.assertEqual(len(requests), 2, 'overlapping refreshes should coalesce')
                self.assertEqual(requests[-1][0]['commit'], 'b' * 40)
                self.assertIs(requests[-1][0]['dirty'], False)
