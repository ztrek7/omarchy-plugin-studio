"""Reorder raw shell.json entries using the running shell's effective configuration."""
import copy
import hashlib
import json
from pathlib import Path
import time

import bar_storage as storage

SECTIONS = ("left", "centerBegin", "center", "centerEnd", "right", "tray")
BUILTIN_BAR = {"position": "top", "background": "none", "layout": {
    "left": [{"id": "omarchy.menu"}, {"id": "omarchy.workspaces"}], "centerBegin": [],
    "center": [{"id": "omarchy.clock", "format": "dddd HH:mm"}], "centerEnd": [],
    "right": [{"id": "omarchy.audio"}]}}


def unique(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError("Repeated config key. Resolve it before editing the layout.")
        result[key] = value
    return result


def encoded(value):
    return (json.dumps(value, ensure_ascii=False, allow_nan=False, indent=2) + "\n").encode()


def widget_id(entry):
    value = entry.get("id") if isinstance(entry, dict) else entry
    return value if isinstance(value, str) else ""


def snapshot(run):
    path = Path.home() / ".config/omarchy/shell.json"
    try:
        raw, stamp = storage.read_path(path)
    except FileNotFoundError:
        raw = stamp = None
    live = json.loads(run(["omarchy-shell", "shell", "listShellConfig"], timeout=4), object_pairs_hook=unique)
    if not isinstance(live, dict) or type(live.get("version")) is not int or live["version"] != 1:
        raise ValueError("Cannot read the effective Omarchy configuration.")
    config = json.loads(raw, object_pairs_hook=unique) if raw and raw.strip() else live
    if json.dumps(config, sort_keys=True) != json.dumps(live, sort_keys=True):
        raise ValueError("The shell and its config disagree. Reload the layout before applying.")
    bar = config.get("bar", BUILTIN_BAR)
    if not isinstance(bar, dict) or not isinstance(bar.get("layout", {}), dict):
        raise ValueError("Unsupported bar configuration. The file has been kept.")
    layout = bar.get("layout", {})
    if any(not isinstance(layout.get(section, []), list) for section in SECTIONS):
        raise ValueError("A bar section is not a list. The file has been kept.")
    token = hashlib.sha256(encoded([stamp, hashlib.sha256(raw).hexdigest() if raw is not None else None, config])).hexdigest()
    return path, raw, stamp, config, layout, token


def describe(layout, token):
    groups = {}
    for section in SECTIONS:
        groups[section] = []
        for i, entry in enumerate(layout.get(section, [])):
            instance = entry.get("instance", "") if isinstance(entry, dict) else ""
            groups[section].append({"key": f"{section}/{i}", "id": widget_id(entry) or "Unknown entry",
                                    "instance": instance if isinstance(instance, str) else ""})
    return {"groups": groups, "token": token}


def handle(request, run):
    path, raw, stamp, config, layout, token = snapshot(run)
    if request["action"] == "bar_read":
        return describe(layout, token)
    if request.get("token") != token:
        raise ValueError("Bar configuration changed. Reload the layout and try again.")
    order = request.get("order")
    entries = {f"{s}/{i}": entry for s in SECTIONS for i, entry in enumerate(layout.get(s, []))}
    if not isinstance(order, dict) or set(order) != set(SECTIONS) or any(
            not isinstance(seq, list) or any(not isinstance(k, str) for k in seq) for seq in order.values()):
        raise ValueError("Invalid bar sections.")
    keys = [key for seq in order.values() for key in seq]
    if len(keys) != len(entries) or set(keys) != set(entries):
        raise ValueError("Every original widget must occur exactly once.")
    entering = {widget_id(entries[k]) for k in order["tray"] if not k.startswith("tray/")}
    if entering:
        trays = {"omarchy.tray"}
        for row in json.loads(run(["omarchy-plugin-catalog"])):
            if row.get("id") in entering:
                manifest = json.loads(Path(row["manifestPath"]).read_bytes())
                if (manifest.get("omarchy") or {}).get("clonedFrom") == "omarchy.tray":
                    trays.add(row["id"])
        if entering & trays:
            raise ValueError("The tray cannot be moved inside its own drawer.")
    updated = copy.deepcopy(config)
    target = updated.setdefault("bar", copy.deepcopy(BUILTIN_BAR)).setdefault("layout", {})
    for section in SECTIONS:
        if section in layout or order[section]:
            target[section] = [entries[k] for k in order[section]]
    if order == {s: [f"{s}/{i}" for i in range(len(layout.get(s, [])))] for s in SECTIONS}:
        return describe(layout, token)
    data = encoded(updated)
    saved = storage.backup(raw, encoded(config))
    if snapshot(run)[-1] != token:
        raise ValueError(f"Bar configuration changed before writing. Reload the layout. Pre-save backup: {saved}")
    try:
        published, slot = storage.install(path, data, raw, stamp, saved)
    except OSError as exc:
        raise ValueError(f"Could not save the layout ({exc.strerror}). Inspect the backup at {saved}.") from exc
    storage.verify_displaced(slot, raw, stamp, saved)
    # The native FileView watches shell.json. Never restart the bar or reload plugins.
    confirmed = False
    for attempt in range(8):
        try:
            after = snapshot(run)
            if after[2] == published and after[1] == data and after[3] == updated:
                if storage.read_path(path) == (data, published):
                    confirmed = True
                    break
            if after[1] != data or after[2] != published:
                break
        except ValueError:
            pass  # The native file watcher may still have the old configuration.
        except Exception:
            break  # Preserve the recovery location on IPC or filesystem failure.
        time.sleep(0.15)
    storage.verify_displaced(slot, raw, stamp, saved)
    if confirmed:
        return dict(describe(after[4], after[5]), message=f"Layout applied. Backup: {saved}")
    raise ValueError(f"Config written, but the shell did not confirm this layout. Reload and inspect {path}. "
                     f"Recovery copy: {saved}" + (f" · Displaced entry: {slot}" if slot else "") + (" (previously inherited; no user file existed)." if raw is None else ""))
