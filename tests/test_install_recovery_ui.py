"""Exercise the rendered marketplace with a recorded post-add failure."""
import json
import os
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest


@unittest.skipUnless(shutil.which("quickshell") and Path("/usr/share/omarchy/shell").is_dir(), "Omarchy UI required")
class InstallRecoveryUI(unittest.TestCase):
    def test_keyboard_and_partial_add(self):
        source = Path(__file__).resolve().parents[1]
        with tempfile.TemporaryDirectory() as temp:
            work = Path(temp)
            for name in ("App.qml", "MarketplaceView.qml", "ui"):
                (work / name).symlink_to(source / name)
            runtime = work / "runtime"
            runtime.mkdir(mode=0o700)
            (work / "qs").symlink_to("/usr/share/omarchy/shell")
            catalog = json.loads((source / "tests/demo.json").read_text())["catalog"]
            row = next(p for p in catalog if p["id"] == "wallpaper")
            (work / "listing.json").write_text(json.dumps([row]))
            (work / "marketplace.py").write_text("""import json, sys
from pathlib import Path
root = Path(__file__).parent
with (root / 'modes').open('a') as log: print(sys.argv[1], file=log)
print(json.dumps(dict(catalog=json.loads((root / 'listing.json').read_text()), engagement={}, verification={}, message='', fetchedAt='2026-01-01T00:00:00Z')))
""")
            (work / "backend.py").write_text("""import json, sys
from pathlib import Path
root = Path(__file__).parent
request = json.loads(sys.stdin.readline())
added = root / 'added'
if request['action'] == 'install':
    assert not added.exists() and request['listingId'] == 'wallpaper'
    added.touch()
    print(json.dumps(dict(ok=False, error='Installed commit differs from review.')))
    sys.exit(1)
assert request['action'] == 'list'
row = dict(id='fixture.wallpaper', remote='https://github.com/example/wallpaper', name='Wallpaper', enabled=False, firstParty=False, kinds=[], managed=True, commit='b'*40, dirty=False)
print(json.dumps(dict(ok=True, plugins=[row] if added.exists() else [])))
""")
            (work / "Probe.qml").write_text("""import QtQuick
import QtTest
import Quickshell
import "."
App {
    id: app
    property int step: 0
    Item { parent: app.windowItem; TestEvent { id: events } }
    function find(item, name) {
        if (!item || !item.visible) return null
        if (item.objectName === name || (item.text === name && item.clicked !== undefined)) return item
        for (let child of item.children || []) {
            let hit = find(child, name)
            if (hit) return hit
        }
        return null
    }
    function button(name) { return find(windowItem.Window.window.contentItem, name) }
    function key(code, modifier) { events.keyClick(code, modifier || Qt.NoModifier, 0) }
    function expect(value, name) { if (!value) throw Error(name) }
    function advance() {
        let window = windowItem.Window.window
        if (step === 0 && marketplaceCatalog.length) {
            window.requestActivate()
            page = "marketplace"
            step++
        } else if (step === 1) {
            button("marketCardDetails").forceActiveFocus()
            key(Qt.Key_Return)
            step++
        } else if (step === 2) {
            expect(marketView.detailsOpen && window.activeFocusItem.text === "Close", "initial focus")
            key(Qt.Key_Tab, Qt.ShiftModifier)
            expect(window.activeFocusItem.text.includes("listing"), "reverse wrap: " + window.activeFocusItem.text)
            key(Qt.Key_Tab)
            expect(window.activeFocusItem.text === "Close", "forward wrap")
            key(Qt.Key_Escape)
            step++
        } else if (step === 3) {
            expect(!marketView.detailsOpen && window.activeFocusItem.objectName === "marketCardDetails", "focus restoration")
            key(Qt.Key_Return)
            step++
        } else if (step === 4) {
            key(Qt.Key_Tab)
            expect(window.activeFocusItem.objectName === "marketInstall", "keyboard install")
            key(Qt.Key_Space)
            step++
        } else if (step === 5 && !busy && !pendingInstall && inspectId) {
            expect(failed && status.includes("differs") && status.includes("disabled"), "preserve error and actual state")
            expect(!button("marketInstall").enabled, "reinstall blocked")
            let inspect = button("Inspect installed plugin")
            events.mouseClick(inspect, inspect.width/2, inspect.height/2, Qt.LeftButton, Qt.NoModifier, 0)
            expect(page === "library" && selectedId === "fixture.wallpaper", "inspect matching checkout")
            step++
        } else if (step === 6 && !communityRefreshPending) {
            console.log("RECOVERY PASSED"); Qt.quit()
        }
    }
    Timer { interval: 120; repeat: true; running: true
        onTriggered: { try { app.advance() } catch(e) { console.error(e); Qt.exit(1) } }
    }
}
""")
            env = dict(os.environ, HOME=temp, XDG_CONFIG_HOME=str(work / "config"),
                       XDG_STATE_HOME=str(work / "state"), XDG_RUNTIME_DIR=str(runtime),
                       QML_IMPORT_PATH=temp, QT_QPA_PLATFORM="offscreen", QT_QPA_PLATFORMTHEME="generic",
                       QT_QUICK_CONTROLS_STYLE="Basic", QT_QUICK_BACKEND="software", PLUGIN_STUDIO_DEMO="0")
            result = subprocess.run(["quickshell", "-n", "-p", str(work / "Probe.qml")], env=env,
                                    capture_output=True, text=True, timeout=12)
            self.assertIn("RECOVERY PASSED", result.stdout + result.stderr)
            self.assertEqual((work / "modes").read_text().splitlines(), ["auto", "local"])
