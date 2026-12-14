"""Exercise the real QML Process/parser against a harmless delayed backend."""
import os
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest


@unittest.skipUnless(shutil.which('quickshell') and Path('/usr/share/omarchy/shell/Commons').is_dir(), 'Native Omarchy UI unavailable')
class ProgressUI(unittest.TestCase):
    def test_progress_reaches_qml_while_operation_is_running(self):
        source = Path(__file__).resolve().parents[1]
        with tempfile.TemporaryDirectory(prefix='plugin-studio-progress-ui-') as temporary:
            root = Path(temporary)
            for name in ('App.qml', 'MarketplaceView.qml', 'update_evidence.py', 'update_schedule.py'):
                shutil.copy2(source / name, root / name)
            shutil.copytree(source / 'ui', root / 'ui')
            shutil.copytree(source / 'tests', root / 'tests', ignore=shutil.ignore_patterns('__pycache__'))
            shutil.copy2(source / 'backend.py', root / 'backend_runtime.py')
            (root / 'backend.py').write_text('''import json, time
from pathlib import Path
import backend_runtime as backend
items = json.loads(Path(__file__).with_name("tests").joinpath("demo.json").read_text())["plugins"]
items = [p for p in items if p["id"] in ("example.focus", "example.weather")]
removed = Path(__file__).with_name("removed")
backend.inventory = lambda: [p for p in items if p["id"] != "example.focus" or not removed.exists()]
perform = backend.perform
def simulate(request, progress=None):
    if request.get("action") == "remove":
        removed.touch()
        raise backend.OperationError("Shell rescan failed. Recovery copy: saved")
    return perform(request, progress)
backend.perform = simulate
def check(item):
    time.sleep(0.2 if item["id"] == "example.focus" else 1)
    return {"id": item["id"], "state": "available", "message": "Update available", "revision": "a" * 40}
def update(item, revision):
    assert revision == "a" * 40
    time.sleep(0.5)
    if item["id"] == "example.weather":
        raise backend.OperationError("Simulated update failure")
    return "Simulated update complete"
backend.check_one = check
backend.update_reviewed = update
raise SystemExit(backend.main())
''')
            (root / 'marketplace.py').write_text('print(\'{"engagement":{},"catalog":[],"verification":{},"message":"","fetchedAt":""}\')\n')
            (root / 'Probe.qml').write_text('''import QtQuick
import Quickshell
import "."
App {
    id: app
    property int step: 0
    property bool sawCheck: false
    property bool sawUpdate: false
    function require(value, message) {
        if (!value) { console.error(message); Qt.exit(1); throw new Error(message) }
    }
    Timer {
        interval: 40; running: true; repeat: true
        property int ticks: 0
        onTriggered: {
            app.require(++ticks < 250, "progress probe timed out")
            if (app.step === 0 && app.plugins.length > 0 && !app.busy) {
                app.demo = false
                app.execute({action: "check"})
                app.step = 1
            } else if (app.step === 1) {
                if (app.busy && app.checks["example.focus"] && !app.checks["example.weather"] && app.operationProgress?.completed === 1)
                    app.sawCheck = true
                if (!app.busy) {
                    app.require(app.sawCheck, "check progress did not arrive before process exit")
                    app.execute({action: "update", ids: ["example.focus", "example.weather"], revisions: app.checkedRevisions(["example.focus", "example.weather"])})
                    app.step = 2
                }
            } else if (app.step === 2) {
                if (app.busy && app.request.action === "update" && app.operationProgress?.completed === 1)
                    app.sawUpdate = true
                if (!app.busy && app.request.action === "list") {
                    app.require(app.sawUpdate, "batch progress did not arrive before process exit")
                    app.require(app.failed && app.status.indexOf("1 failed") >= 0, "partial failure lost after refresh")
                    app.require(app.operationProgress === null, "terminal progress not cleared")
                    app.step = 3
                    app.execute({action: "remove", id: "example.focus"})
                }
            } else if (app.step === 3 && !app.busy && app.request.action === "list") {
                app.require(!app.plugins.some(p => p.id === "example.focus"), "removed plugin still listed")
                app.require(app.failed && app.status.includes("Recovery copy: saved"), "lost partial removal error")
                console.log("PROGRESS INTEGRATION PASSED")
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
                       PLUGIN_STUDIO_DEMO='1', HOME=str(root), XDG_CONFIG_HOME=str(root/'config'),
                       XDG_STATE_HOME=str(root/'state'), XDG_RUNTIME_DIR=str(runtime))
            result = subprocess.run(['quickshell', '-p', str(root / 'Probe.qml')], env=env,
                                    capture_output=True, text=True, timeout=20)
            self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
            self.assertIn('PROGRESS INTEGRATION PASSED', result.stdout + result.stderr)
