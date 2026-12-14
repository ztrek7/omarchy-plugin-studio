"""Run two native timers without a Studio window, using offline inventory and Git fixtures."""
import os
import json
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest


@unittest.skipUnless(shutil.which("quickshell"), "Quickshell unavailable")
class ClosedStudio(unittest.TestCase):
    def test_two_widgets_restart_disable_and_manual_overlap(self):
        source = Path(__file__).resolve().parents[1]
        root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        (root / "ui").mkdir()
        shutil.copytree(source / "ui", root / "ui", dirs_exist_ok=True)
        shutil.copy2(source / "Widget.qml", root)
        for name in ("update_schedule.py", "update_evidence.py"):
            shutil.copy2(source / name, root)
        shutil.copy2(source / "backend.py", root / "runtime_backend.py")
        (root / "backend.py").write_text("""import runtime_backend as backend
import time
from pathlib import Path
backend.inventory = lambda: [{"id":"fixture.repo","managed":True,"commit":"base","remote":"fixture","dirty":False,"gitError":""}]
def simulated_remote(item):
    with Path(__file__).with_name("requests").open("a") as f:
        f.write("fetch\\n")
    time.sleep(.4)
    return {"id":item["id"],"state":"error","message":"Offline fixture"}
backend.check_one = simulated_remote
raise SystemExit(backend.main())
""")
        (root / "Probe.qml").write_text("""import QtQuick
import Quickshell
import "."
Scope {
    Widget {}
    Widget {}
    Timer { interval: 1600; running: true; onTriggered: Qt.quit() }
}
""")
        rt = root / "run"
        rt.mkdir(mode=0o700)
        env = dict(os.environ, HOME=str(root), XDG_RUNTIME_DIR=str(rt), XDG_CONFIG_HOME=str(root / "config"),
                   XDG_STATE_HOME=str(root / "state"), QT_QPA_PLATFORM="offscreen", QT_QUICK_BACKEND="software")
        def run_widget():
            result = subprocess.run(["quickshell", "-n", "-p", str(root / "Probe.qml")], env=env,
                                    capture_output=True, text=True, timeout=7)
            self.assertEqual(result.returncode, 0, result.stderr)
        def configure(enabled):
            subprocess.run(["python3", "-B", str(root / "backend.py"), json.dumps(
                {"action":"schedule_config","enabled":enabled,"hours":1})], env=env, capture_output=True, check=True)
        requests = root / "requests"
        run_widget()
        self.assertFalse(requests.exists())
        configure(True)
        run_widget()
        self.assertEqual(requests.read_text().splitlines(), ["fetch"])
        state = root / "state/plugin-studio/update-state.json"
        self.assertEqual(json.loads(state.read_text())["checks"]["fixture.repo"]["message"], "Offline fixture")
        run_widget()
        self.assertEqual(requests.read_text().splitlines(), ["fetch"])
        state.unlink()
        proc = subprocess.Popen(["python3","-B",str(root/"backend.py"),'{"action":"check"}'],env=env,stdout=subprocess.PIPE)
        try:
            run_widget()
            self.assertEqual(proc.wait(3), 0)
        finally:
            proc.kill()
            proc.communicate()
        self.assertEqual(requests.read_text().splitlines(), ["fetch","fetch"])
        configure(False)
        state.unlink()
        run_widget()
        self.assertFalse(state.exists())
