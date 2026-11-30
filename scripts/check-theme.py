#!/usr/bin/env python3
"""Verify a live dark-to-light theme directory replacement in an isolated app."""
from pathlib import Path
import os, subprocess, tempfile, time, selectors
root=Path(tempfile.mkdtemp(prefix='plugin-studio-theme-test-'))
(root/'theme').mkdir()
(root/'theme/colors.toml').write_text('background="#111111"\nforeground="#eeeeee"\naccent="#dddddd"\n')
(root/'theme/shell.toml').write_text('')
(root/'user-shell.toml').write_text('')
runtime=root/'runtime'
runtime.mkdir(mode=0o700)
env=dict(os.environ,QT_QPA_PLATFORM='offscreen',QT_QPA_PLATFORMTHEME='generic',QT_QUICK_CONTROLS_STYLE='Basic',QT_QUICK_BACKEND='software',PLUGIN_STUDIO_DEMO='1',PLUGIN_STUDIO_TEST_THEME_DIR=str(root),XDG_RUNTIME_DIR=str(runtime))
proc=subprocess.Popen(['quickshell','-p',str(Path(__file__).resolve().parents[1]/'ThemeSmoke.qml')],env=env,stdout=subprocess.PIPE,stderr=subprocess.STDOUT)
selector=selectors.DefaultSelector();selector.register(proc.stdout,selectors.EVENT_READ)
output=b'';swapped=False;end=time.monotonic()+15
try:
    while time.monotonic()<end:
        for key,_ in selector.select(.2):
            chunk=os.read(key.fileobj.fileno(),65536)
            output+=chunk
        if not swapped and b'THEME DARK PASSED' in output:
            (root/'next-theme').mkdir()
            (root/'next-theme/colors.toml').write_text('background="#fafafa"\nforeground="#191919"\naccent="#442288"\n')
            (root/'next-theme/shell.toml').write_text('[menu]\nbackground="#eee9f9"\ntext="#222228"\n')
            (root/'theme').rename(root/'previous-theme')
            (root/'next-theme').rename(root/'theme')
            swapped=True
        if proc.poll() is not None: break
    else: raise AssertionError('Theme test timed out')
    print(output.decode())
    assert proc.returncode==0 and b'THEME LIGHT PASSED' in output
    print('Screenshot:',root/'light-preview.png')
finally:
    if proc.poll() is None: proc.kill();proc.wait()
