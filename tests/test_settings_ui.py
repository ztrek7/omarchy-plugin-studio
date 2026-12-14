"""Open the native Settings page and check its choices in a new process."""
import os
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest


ROOT = Path(__file__).resolve().parents[1]


@unittest.skipUnless(shutil.which("quickshell") and Path("/usr/share/omarchy/shell").is_dir(),
                     "Omarchy shell required")
class SettingsUI(unittest.TestCase):
    def test_preferences_survive_restart(self):
        with tempfile.TemporaryDirectory() as tmp:
            work = Path(tmp)
            runtime = work / "runtime"
            runtime.mkdir(mode=0o700)
            imports = work / "imports"
            imports.mkdir()
            (imports / "qs").symlink_to("/usr/share/omarchy/shell")
            for name in ("App.qml", "MarketplaceView.qml", "ui", "tests"):
                (work / name).symlink_to(ROOT / name)
            probe = work / "SettingsProbe.qml"
            probe.write_text('''import QtQuick
import Quickshell
import "."
App {
    id: app
    function find(item, name) {
        if (item.objectName === name) return item
        for (let child of item.children || []) {
            let found = find(child, name)
            if (found) return found
        }
        return null
    }
    Timer {
        interval: 250; running: true
        onTriggered: {
            const first = Quickshell.env("SETTINGS_FIRST") === "1"
            if (app.page !== (first ? "library" : "marketplace") ||
                app.marketView.verifiedOnly !== first) return Qt.exit(1)
            app.find(app.windowItem, "nav-settings").clicked()
            const opening = app.find(app.windowItem, "startPageSetting")
            const verified = app.find(app.windowItem, "verifiedDefaultSetting")
            if (!opening.visible || !verified.visible || opening.currentIndex !== (first ? 0 : 1))
                return Qt.exit(1)
            if (first) {
                opening.activated(1)
                verified.clicked()
                if (app.marketView.verifiedOnly || verified.value) return Qt.exit(1)
            }
            console.log("Settings checked")
            Qt.quit()
        }
    }
}''')
            for first in ("1", "0"):
                env = dict(os.environ, HOME=str(work), XDG_CONFIG_HOME=str(work / "config"), XDG_STATE_HOME=str(work / "state"),
                           XDG_RUNTIME_DIR=str(runtime), QML_IMPORT_PATH=str(imports),
                           QT_QPA_PLATFORM="offscreen", QT_QPA_PLATFORMTHEME="generic",
                           QT_QUICK_CONTROLS_STYLE="Basic", QT_QUICK_BACKEND="software",
                           PLUGIN_STUDIO_DEMO="1", SETTINGS_FIRST=first)
                result = subprocess.run(["quickshell", "-n", "-p", str(probe)], env=env,
                                        capture_output=True, text=True, timeout=15)
                self.assertEqual(result.returncode, 0, result.stderr + result.stdout)
                self.assertIn("Settings checked", result.stdout + result.stderr)
