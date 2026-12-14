"""Private scheduling state shared by Studio windows and native bar widgets."""
import json
import os
from pathlib import Path
import stat
import tempfile
import time
from datetime import datetime, timezone

HOURS = (1, 3, 6, 12, 24)


def location(name):
    if name == "schedule":
        root = os.environ.get("XDG_CONFIG_HOME") or Path.home() / ".config"
    else:
        root = os.environ.get("XDG_STATE_HOME") or Path.home() / ".local/state"
    return Path(root) / "plugin-studio" / (name + ".json")


def read(name):
    path = location(name)
    try:
        fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
    except FileNotFoundError:
        return {}
    with os.fdopen(fd, "rb") as f:
        info = os.fstat(fd)
        if not stat.S_ISREG(info.st_mode) or info.st_uid != os.getuid() or info.st_mode & 0o077:
            raise ValueError("Unsafe Studio update-state permissions.")
        value = json.load(f)
        if not isinstance(value, dict):
            raise ValueError("Invalid Studio update state.")
        return value


def save(name, value):
    path = location(name)
    path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    info = path.parent.lstat()
    if not stat.S_ISDIR(info.st_mode) or info.st_uid != os.getuid() or info.st_mode & 0o022:
        raise ValueError("Studio needs a private writable directory.")
    with tempfile.NamedTemporaryFile(dir=path.parent, delete=False) as f:
        tmp = Path(f.name)
        try:
            f.write(json.dumps(value, separators=(",", ":")).encode())
            f.flush()
            os.replace(tmp, path)
        finally:
            tmp.unlink(missing_ok=True)


def configure(request):
    enabled, hours = request.get("enabled"), request.get("hours")
    if type(enabled) is not bool or type(hours) is not int or hours not in HOURS:
        raise ValueError("Choose a supported update interval.")
    save("schedule", {"enabled": enabled, "hours": hours})
    return {"message": "Update preferences saved."}


def check(request, perform, progress=None, now=time.time):
    scheduled = request["action"] == "scheduled"
    if scheduled:
        pref = read("schedule")
        hours = pref.get("hours")
        if pref.get("enabled") is not True or type(hours) is not int or hours not in HOURS:
            return {}
    state = read("update-state")
    start = now()
    # The caller holds the common operation lock. A previous running record
    # at this point means its worker stopped before it could save a result.
    if state.get("status") == "running":
        state.update(status="error", message="Previous check was interrupted.")
        save("update-state", state)
    if scheduled and 0 <= start - state.get("lastAll", 0) < pref["hours"] * 3600:
        return {}
    if not request.get("id"):
        state["lastAll"] = start
    state.update(status="running", source="Automatic" if scheduled else "Manual",
                 at=datetime.fromtimestamp(start, timezone.utc).isoformat(), message="Checking updates…")
    save("update-state", state)
    try:
        result = perform(dict(request, action="check"), progress=progress)
        results = dict(state.get("checks", {})) if request.get("id") else {}
        results.update({r["id"]: r for r in result["checks"]})
        failures = sum(r.get("state") == "error" for r in result["checks"])
        state.update(checks=results, status="error" if failures else "done",
                     message=f"{len(result['checks'])} checked · {failures} failed")
        return result
    except Exception:
        state.update(status="error", message="Could not complete the update check. Check connectivity and retry.")
        raise
    finally:
        save("update-state", state)
