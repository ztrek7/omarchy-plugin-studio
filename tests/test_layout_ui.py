import json
import os
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest


@unittest.skipUnless(shutil.which("quickshell") and Path("/usr/share/omarchy/shell/Commons").is_dir(), "Native Omarchy UI unavailable")
class LayoutUI(unittest.TestCase):
    def test_drag_keyboard_apply_settings_and_filter(self):
        source = Path(__file__).resolve().parents[1]
        for small in (False, True):
            with self.subTest(compact=small), tempfile.TemporaryDirectory() as tmp:
                root = Path(tmp)
                for name in ("App.qml", "MarketplaceView.qml", "bar_layout.py", "bar_storage.py", "update_evidence.py", "update_schedule.py"):
                    shutil.copy2(source / name, root)
                shutil.copytree(source / "ui", root / "ui")
                shutil.copy2(source / "backend.py", root / "runtime_backend.py")
                shutil.copy2(source / "tests/LayoutProbe.qml", root / "Probe.qml")
                data = json.loads((source / "tests/demo.json").read_text())
                data["plugins"][0]["kinds"] = []
                (root / "plugins.json").write_text(json.dumps(data["plugins"]))
                (root / "marketplace.py").write_text('print(\'{"catalog":[],"engagement":{},"verification":{}}\')')
                (root / "backend.py").write_text("""import json, os
from pathlib import Path
import runtime_backend as backend
backend.inventory = lambda: json.loads(Path(__file__).with_name("plugins.json").read_text())
def ipc(command, **kwargs):
    assert command == ["omarchy-shell","shell","listShellConfig"]
    return (Path.home()/".config/omarchy/shell.json").read_text()
backend.run = ipc
if os.environ["LATE_BAR_EDIT"] == "1":
    import bar_storage
    exchange = bar_storage.exchange
    def editor_save(*args):
        path = Path.home()/".config/omarchy/shell.json"
        config = json.loads(path.read_bytes())
        config["idle"]["lock"] = 21
        path.write_text(json.dumps(config))
        exchange(*args)
    bar_storage.exchange = editor_save
raise SystemExit(backend.main())
""")
                config = root / ".config"
                path = config / "omarchy/shell.json"
                path.parent.mkdir(parents=True)
                layout = {"left": ["omarchy.audio", {"id":"example.weather","style":{"color":"red"}}],
                          "center":[{"id":"omarchy.clock"}],"right":["io.github.ztrek7.plugin-studio"]}
                path.write_text(json.dumps({"version":1,"bar":{"layout":layout},"idle":{"lock":20}}))
                (root / "colors.toml").write_text(('background="#fafafa"\nforeground="#191919"\naccent="#442288"\n' if small
                                                 else 'background="#151922"\nforeground="#f1f1f4"\naccent="#93c5fd"\n'))
                (root / "theme.toml").write_text("")
                journal = root / "state/plugin-studio/update-state.json"
                journal.parent.mkdir(parents=True)
                weather = next(p for p in data["plugins"] if p["id"] == "example.weather")
                result = {"id": weather["id"], "state":"error","message":"Offline fixture",
                          "checkedAt":"2026-01-01T12:00:00Z",
                          "fingerprint":[weather["commit"],weather["remote"],False,""]}
                stale = dict(result, id="example.metrics")
                journal.write_text(json.dumps({"source":"Automatic","at":result["checkedAt"],"status":"error",
                    "message":"1 checked · 1 failed","checks":{weather["id"]:result,stale["id"]:stale}}))
                journal.chmod(0o600)
                runtime = root / "run"
                runtime.mkdir(mode=0o700)
                env = dict(os.environ, HOME=tmp, XDG_RUNTIME_DIR=str(runtime), XDG_STATE_HOME=str(root / "state"),
                           XDG_CONFIG_HOME=str(config), QT_QPA_PLATFORM="offscreen", QT_QUICK_BACKEND="software",
                           PLUGIN_STUDIO_DEMO="0", LATE_BAR_EDIT="0" if small else "1", SMALL=str(int(small)), STUDIO_CAPTURE="")
                if base := os.environ.get("PLUGIN_STUDIO_CAPTURE_DIR"):
                    target = Path(base) / ("light" if small else "dark")
                    target.mkdir(parents=True, exist_ok=True)
                    env["STUDIO_CAPTURE"] = str(target)
                result = subprocess.run(["quickshell","-n","-p",str(root/"Probe.qml")],env=env,
                                        capture_output=True,text=True,timeout=18)
                log = result.stdout + result.stderr
                self.assertIn("LAYOUT AND SETTINGS PASSED", log)
                self.assertNotIn("TypeError", log)
                self.assertNotIn("ReferenceError", log)
                saved = json.loads(path.read_text())
                self.assertEqual(saved["bar"]["layout"]["centerEnd"], ["omarchy.audio"])
                self.assertEqual(saved["bar"]["layout"]["left"], [layout["left"][1]])
                self.assertEqual(saved["idle"], {"lock":20})
                if not small:
                    slot, = (path.parent / ".plugin-studio-recovery").glob("shell-*.json")
                    self.assertEqual(json.loads(slot.read_bytes())["idle"], {"lock":21})
                prefs = json.loads((config/"plugin-studio/schedule.json").read_text())
                self.assertEqual(prefs, {"enabled":False,"hours":3})
