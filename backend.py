#!/usr/bin/env python3
"""Small JSON bridge to Omarchy's CLI. No shell evaluation or third-party libraries."""

import fcntl
import hashlib
import stat
import importlib.util
import json
import os
from pathlib import Path
import py_compile
import re
import signal
import shutil
import subprocess
import sys
import tempfile
from datetime import datetime, timezone
from concurrent.futures import ThreadPoolExecutor, as_completed
from urllib.parse import urlparse
from update_evidence import collect as collect_update_evidence

PLUGIN_ID = "io.github.ztrek7.plugin-studio"
PLUGINS = Path.home() / ".config/omarchy/plugins"


class OperationError(Exception):
    pass


def redact_remote_urls(text):
    """Keep credentials on Git's side of the UI and process-argument boundary."""
    def redact(match):
        url = match.group()
        try:
            parsed = urlparse(url)
            if (parsed.password is not None or parsed.query or parsed.fragment
                    or (parsed.username is not None and (parsed.scheme != "ssh" or parsed.username != "git"))):
                return "[private repository URL]"
        except ValueError:
            return "[private repository URL]"
        return url
    return re.sub(r"""(?i)(?:https?|ssh)://[^\s<>"']+""", redact, text)


def run(args, timeout=30, strip=True, binary=False):
    # Qt/Quickshell warns on stdout for LC_ALL=C, corrupting CLI JSON.
    # Keep deterministic command messages without abandoning UTF-8.
    env = dict(os.environ, GIT_TERMINAL_PROMPT="0", GIT_ASKPASS="/usr/bin/false", SSH_ASKPASS="/usr/bin/false", GCM_INTERACTIVE="never", GIT_SSH_COMMAND="ssh -oBatchMode=yes -oConnectTimeout=15", LC_ALL="C.UTF-8")
    # Kill the entire command tree on timeout, including Git children.
    with subprocess.Popen(args, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                          stderr=subprocess.PIPE, text=not binary,
                          encoding=None if binary else "utf-8", errors=None if binary else "replace",
                          env=env, start_new_session=True) as proc:
        try:
            out, err = proc.communicate(timeout=timeout)
        except subprocess.TimeoutExpired:
            os.killpg(proc.pid, signal.SIGKILL)
            proc.communicate()
            raise OperationError("Command timed out. Refresh to verify its final state.")
        if proc.returncode:
            message = err or out or f"Command exited with status {proc.returncode}"
            if isinstance(message, bytes):
                message = message.decode("utf-8", errors="replace")
            raise OperationError(redact_remote_urls(message.strip())[-12000:])
        return out.strip() if strip else out


def remove_many(request, items):
    ids = request.get("ids")
    if not isinstance(ids, list) or not ids or not all(isinstance(i, str) for i in ids):
        raise OperationError("Select at least one plugin to uninstall.")
    selected = [lookup(items, ident) for ident in dict.fromkeys(ids)]
    if any(item["firstParty"] for item in selected):
        raise OperationError("Built-in plugins belong to Omarchy and cannot be removed here.")
    # Keep the manager available until the other requested removals finish.
    selected.sort(key=lambda item: item["id"] == PLUGIN_ID)
    results = []
    for item in selected:
        if request.get("stream") is True:
            print(json.dumps({"event": "progress", "action": "remove_many",
                              "message": f"Uninstalling {len(results) + 1} of {len(selected)} · {item.get('name', item['id'])}",
                              "completed": len(results), "total": len(selected)}), flush=True)
        try:
            # Re-read live inventory and reuse every single-removal protection.
            result = perform({"action": "remove", "id": item["id"]})
            results.append({"id": item["id"], "ok": True, "message": result["message"]})
        except (OperationError, OSError) as exc:
            results.append({"id": item["id"], "ok": False, "message": str(exc)})
    return {"results": results}


def valid_id(value):
    if not isinstance(value, str) or not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._-]*", value) or ".." in value:
        raise OperationError("Invalid plugin ID.")
    return value


def git(path, *args, strip=True, binary=False):
    # Never invoke external diff/text conversion programs or repository hooks.
    return run(["git", "-c", "core.hooksPath=/dev/null", "-c", "core.fsmonitor=false", "-C", str(path), *args], timeout=90, strip=strip, binary=binary)


def repository_url(value):
    parsed = urlparse(value)
    if (parsed.scheme != "https" or not parsed.hostname or parsed.username or parsed.password
            or not parsed.path.strip("/") or parsed.query or parsed.fragment
            or any(c.isspace() or ord(c) < 32 for c in value)):
        raise OperationError("Enter an HTTPS repository URL without credentials, a query, or a fragment.")
    return value


def matches_python_cache(root, name, tracked):
    """Compare generated bytecode without loading the cache or executing plugin code."""
    entry = Path(name)
    if entry.parent.name != "__pycache__":
        return False
    match = re.fullmatch(r"(.+)\." + re.escape(sys.implementation.cache_tag) +
                         r"(?:\.opt-([12]))?\.pyc", entry.name)
    if not match:
        return False
    relative_source = entry.parent.parent / (match[1] + ".py")
    source, cache = root / relative_source, root / entry
    if str(relative_source) not in tracked:
        return False
    try:
        if (source.is_symlink() or cache.is_symlink() or not source.is_file()
                or not cache.is_file() or cache.parent.is_symlink()):
            return False
        with cache.open("rb") as stream:
            header = stream.read(16)
            if len(header) != 16 or header[:4] != importlib.util.MAGIC_NUMBER:
                return False
            flags = int.from_bytes(header[4:8], "little")
            modes = py_compile.PycInvalidationMode
            mode = {0: modes.TIMESTAMP, 1: modes.UNCHECKED_HASH, 3: modes.CHECKED_HASH}.get(flags)
            if mode is None:
                return False
            with tempfile.TemporaryDirectory() as tmp:
                reference = Path(tmp) / "expected.pyc"
                py_compile.compile(str(source), str(reference), doraise=True,
                                   optimize=int(match[2] or 0), invalidation_mode=mode)
                expected = reference.read_bytes()
            # A timestamp can change across checkouts even when the source is identical.
            metadata_start = 12 if mode == modes.TIMESTAMP else 8
            return (header[metadata_start:] == expected[metadata_start:16]
                    and stream.read(len(expected) - 16 + 1) == expected[16:])
    except (OSError, py_compile.PyCompileError, ValueError, OverflowError, RecursionError):
        return False


def verification_dirty(path):
    """Inspect ordinary checkouts without trusting hidden files or running filters."""
    entries = git(path, "ls-files", "-v", "--stage", "-z", binary=True, strip=False)
    paths = []
    for entry in entries.split(b"\0"):
        if not entry:
            continue
        metadata, name = entry.split(b"\t", 1)
        tag, mode, _, _ = metadata.split()
        if tag.islower() or tag.upper() == b"S":
            raise OperationError("Verification cannot inspect files marked assume-unchanged or skip-worktree.")
        if mode == b"160000":
            raise OperationError("Verification cannot fully inspect submodule contents.")
        paths.append(os.fsdecode(name))
    reject_checkout_filters(path, paths)
    # List individual ignored files, including mixed contents of ignored directories.
    status = git(path, "status", "--porcelain", "-z", "--untracked-files=all",
                 "--ignored=traditional", "--ignore-submodules=none", binary=True, strip=False)
    tracked = set(paths)
    for record in status.split(b"\0"):
        if record and (not record.startswith(b"!! ") or
                       not matches_python_cache(path, os.fsdecode(record[3:]), tracked)):
            return True
    return False


def reject_checkout_filters(path, paths, revision=None):
    source = ["--source=" + revision] if revision else []
    # Query attributes, not configured drivers: a globally installed filter such
    # as Git LFS should not prevent verification of files that never use it.
    for offset in range(0, len(paths), 128):
        attributes = git(path, "check-attr", *source, "--all", "-z", "--", *paths[offset:offset + 128], binary=True, strip=False)
        if b"filter" in attributes.split(b"\0")[1::3]:
            raise OperationError("Verification cannot inspect files with Git filters without running conversion helpers.")


def git_details(item):
    path = PLUGINS / item["id"]
    item["dirty"] = None
    try:
        item.update(remote=redact_remote_urls(git(path, "config", "--get", "remote.origin.url")), revision=git(path, "rev-parse", "--short", "HEAD"),
                    commit=git(path, "rev-parse", "HEAD"))
        item["dirty"] = verification_dirty(path)
    except OperationError as exc:
        item["gitError"] = str(exc)


def inventory():
    try:
        live = json.loads(run(["omarchy", "plugin", "list", "--json"]))
        catalog = json.loads(run(["omarchy-plugin-catalog"]))
    except json.JSONDecodeError as exc:
        raise OperationError("Omarchy returned an invalid plugin inventory. Refresh the list and try again.") from exc
    if not isinstance(live, list) or not isinstance(catalog, list):
        raise OperationError("Omarchy returned an unexpected plugin inventory.")
    metadata = {p.get("id"): p for p in catalog if isinstance(p, dict)}
    result = []
    for state in live:
        if not isinstance(state, dict) or not isinstance(state.get("id"), str):
            continue
        item = dict(state)
        item.setdefault("name", item["id"])
        item.setdefault("kinds", [])
        item["firstParty"] = item.get("firstParty") is True
        meta = metadata.get(item["id"], {})
        manifest = {}
        try:
            manifest = json.loads(Path(meta["manifestPath"]).read_text())
        except (KeyError, TypeError, OSError, ValueError):
            pass
        if not isinstance(manifest, dict):
            manifest = {}
        kinds = manifest.get("kinds", item["kinds"])
        item["kinds"] = list(dict.fromkeys(k for k in kinds if isinstance(k, str) and k.strip())) if isinstance(kinds, list) else []
        # An unusual ID is still listed, but never used to build a filesystem path.
        try:
            path = PLUGINS / valid_id(item["id"])
            managed = not item["firstParty"] and (path / ".git").is_dir() and not path.is_symlink()
        except OperationError:
            managed = False
        item.update(description=manifest.get("description", ""), version=str(manifest.get("version", "—")),
                    author=str(manifest.get("author", "Unknown")), path=meta.get("sourceDir", ""),
                    managed=managed, remote="", revision="", commit="", dirty=None, gitError="")
        result.append(item)
    with ThreadPoolExecutor(max_workers=4) as pool:
        list(pool.map(git_details, [item for item in result if item["managed"]]))
    return result


def lookup(items, ident):
    valid_id(ident)
    for item in items:
        if item["id"] == ident:
            return item
    raise OperationError(f"Plugin {ident} is no longer installed. Refresh the list.")


def clean_repo(item):
    if not item["managed"]:
        raise OperationError("Only installed Git checkouts can be updated here.")
    path = PLUGINS / item["id"]
    if verification_dirty(path):
        raise OperationError("Local changes or extra files found, including ignored data. Back them up before updating or uninstalling.")
    return path


def backup_contents(root):
    """Compare complete trees, including Git metadata, without following links."""
    files = {}
    def visit(folder):
        for entry in folder.iterdir():
            name = entry.relative_to(root)
            mode = entry.lstat().st_mode
            if stat.S_ISDIR(mode):
                files[name] = (mode, None)
                visit(entry)
            elif stat.S_ISLNK(mode):
                files[name] = (mode, os.readlink(entry))
            elif stat.S_ISREG(mode):
                fd = os.open(entry, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
                with os.fdopen(fd, "rb") as stream:
                    if not stat.S_ISREG(os.fstat(fd).st_mode):
                        raise OperationError("A file changed during backup. Nothing was removed.")
                    files[name] = (mode, hashlib.file_digest(stream, "sha256").digest())
            else:
                raise OperationError("Unsupported file in checkout. Back it up manually before uninstalling.")
    visit(root)
    return files


def check_removal(item):
    path = PLUGINS / item["id"]
    if (path / ".git").is_symlink():
        raise OperationError("Git metadata lives outside this checkout. Preserve it manually before uninstalling.")
    path = clean_repo(item)
    if git(path, "stash", "list", "--max-count=1"):
        raise OperationError("A Git stash contains local work. Export or apply the stash before uninstalling.")
    if (path / ".git/objects/info/alternates").exists():
        raise OperationError("This checkout depends on an external Git object store. Back it up independently before uninstalling.")
    if (path / ".git/worktrees").exists():
        raise OperationError("This checkout has linked worktrees. Preserve them before uninstalling.")
    # Only freshly advertised origin branches prove publication. Old tracking refs
    # may survive force-pushes and branch deletions. Keep the user's refs intact.
    unpublished = ("rev-list", "--branches", "--tags", "HEAD", "--not")
    # Omarchy merges FETCH_HEAD without advancing origin's tracking branches.
    # Refresh the publication evidence before treating newer commits as local work.
    # Explicitly fetch all branches even in checkouts configured for one branch.
    try:
        advertised = git(path, "ls-remote", "--heads", "origin")
        tips = [line.split()[0] for line in advertised.splitlines()]
        if not tips:
            raise OperationError("Origin has no published branches.")
        refs = [line.split()[1] for line in advertised.splitlines()]
        git(path, "fetch", "--quiet", "--no-tags", "--no-write-fetch-head", "--refmap=", "origin", *refs)
        unshared = git(path, *unpublished, *tips)
    except OperationError as exc:
        raise OperationError("Could not verify whether this plugin has local commits because its remote information could not be refreshed. Nothing was removed. Check your connection and try again.") from exc
    if unshared:
        raise OperationError("Unpublished commits found after refreshing the remote. Back up your local branches before removing this plugin.")

    return backup_checkout(path)


def backup_checkout(path):
    state = Path(os.environ.get("XDG_STATE_HOME") or Path.home() / ".local/state")
    backups = state / "plugin-studio" / "removed"
    if not backups.is_absolute() or backups.resolve().is_relative_to(PLUGINS.resolve()):
        raise OperationError("Choose a state directory outside your plugins before uninstalling.")
    backups.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    parent = backups.parent.lstat()
    if not stat.S_ISDIR(parent.st_mode) or parent.st_uid != os.getuid() or parent.st_mode & 0o022:
        raise OperationError("The Plugin Studio state directory must be owned and writable only by your account.")
    backups.mkdir(mode=0o700, exist_ok=True)
    if backups.is_symlink() or backups.stat().st_uid != os.getuid() or backups.stat().st_mode & 0o077:
        raise OperationError("The removal backup directory must be private to your account: " + str(backups))
    destination = Path(tempfile.mkdtemp(prefix=path.name + "-", dir=backups)) / path.name
    try:
        before = backup_contents(path)
        shutil.copytree(path, destination, symlinks=True)
        if backup_contents(destination) != before or backup_contents(path) != before:
            raise OperationError("The checkout changed during backup. Nothing was removed. Inspect " + str(destination))
    except (OSError, shutil.Error) as exc:
        raise OperationError("Backup incomplete. The checkout was kept. Inspect " + str(destination)) from exc
    return destination


def check_one(item):
    try:
        path = clean_repo(item)
        # Matches Omarchy's updater: origin HEAD, not an inferred tracking branch.
        git(path, "fetch", "--quiet", "origin", "HEAD")
        before = git(path, "rev-parse", "HEAD")
        after = git(path, "rev-parse", "FETCH_HEAD")
        if before == after:
            return {"id": item["id"], "state": "current", "message": "Up to date", "revision": after}
        try:
            git(path, "merge-base", "--is-ancestor", before, after)
        except OperationError:
            raise OperationError("History has diverged. A fast-forward update is not possible.")
        try:
            evidence = collect_update_evidence(git, path, before, after)
        except (OperationError, OSError, ValueError) as exc:
            evidence = {"baseRevision": before, "revision": after, "commits": [], "facts": [],
                        "limitations": ["Update descriptions unavailable. " + str(exc)], "statistics": ""}
        return {"id": item["id"], "state": "available", "message": "Update available", "revision": after,
                "evidence": evidence}
    except (OperationError, OSError) as exc:
        return {"id": item["id"], "state": "error", "message": str(exc)}


def update_reviewed(item, revision):
    if not isinstance(revision, str) or not re.fullmatch(r"(?:[0-9a-f]{40}|[0-9a-f]{64})", revision):
        raise OperationError("Check updates again to select an exact commit.")
    path = clean_repo(item)
    if git(path, "rev-parse", "--verify", revision + "^{commit}") != revision:
        raise OperationError("The reviewed commit is unavailable. Check updates again.")
    before = git(path, "rev-parse", "HEAD")
    git(path, "merge-base", "--is-ancestor", before, revision)

    incoming = git(path, "ls-tree", "-r", "--name-only", "-z", revision, binary=True, strip=False)
    reject_checkout_filters(path, [os.fsdecode(name) for name in incoming.split(b"\0") if name], revision)

    # Validate the fetched object outside the shell's plugin directory.
    with tempfile.TemporaryDirectory(prefix="plugin-studio-update-") as temporary:
        candidate = Path(temporary) / "candidate"
        git(path, "worktree", "add", "--detach", str(candidate), revision)
        try:
            run(["omarchy", "plugin", "validate", str(candidate)])
            if json.loads((candidate / "manifest.json").read_text()).get("id") != item["id"]:
                raise OperationError("The update changes the plugin ID.")
        finally:
            git(path, "worktree", "remove", "--force", str(candidate))

    git(path, "merge", "--ff-only", "--no-overwrite-ignore", revision)
    if git(path, "rev-parse", "HEAD") != revision:
        raise OperationError("The checkout changed during the update. Inspect it before continuing.")
    try:
        run(["omarchy-shell", "shell", "rescanPlugins"])
    except (OSError, OperationError) as exc:
        raise OperationError("The reviewed update is installed, but the shell could not reload it. " + str(exc)) from exc
    return "Updated " + item["id"] + " to " + revision[:12] + "."


def remote_head(url_or_path, *prefix):
    """The commit a remote currently advertises as HEAD."""
    output = run(["git", "-c", "core.hooksPath=/dev/null", *prefix, "ls-remote", url_or_path, "HEAD"], timeout=60)
    return output.split()[0] if output else ""


def require_revision(expected, actual):
    """Reject a remote that already differs from the reviewed commit before installation."""
    if expected and actual != expected:
        raise OperationError("The remote no longer matches the reviewed commit. Refresh and review the current version.")


def matching_checkouts(url, paths):
    matches = []
    for path in paths:
        if path.is_symlink() or not (path / ".git").is_dir():
            continue
        try:
            valid_id(path.name)
            if git(path, "config", "--get", "remote.origin.url") == url:
                matches.append(path)
        except OperationError:
            continue
    return matches


def checkout_for_ui(url):
    try:
        matches = matching_checkouts(url, PLUGINS.iterdir())
        return matches[0].name if len(matches) == 1 else ""
    except OSError:
        return ""


def verify_installed_revision(url, expected, previous_paths):
    """Verify the new checkout without modifying any installed plugin."""
    try:
        matches = matching_checkouts(url, set(PLUGINS.iterdir()) - previous_paths)
        if len(matches) != 1:
            raise OperationError("Could not identify a unique new checkout for this repository.")
        actual = git(matches[0], "rev-parse", "HEAD")
    except (OperationError, OSError) as exc:
        raise OperationError("The add command completed, but the installed commit could not be verified. "
                             "Refresh and inspect the plugin before enabling it. " + str(exc)) from exc
    if actual != expected:
        raise OperationError("The plugin was added, but its installed commit differs from the reviewed one. "
                             "Inspect the installed plugin and its current state.")


def perform(request, progress=None):
    action = request.get("action")

    def report(message, completed=0, total=0, **details):
        if progress:
            progress({"event": "progress", "action": action, "message": message,
                      "completed": completed, "total": total, **details})

    report({"list": "Reading your plugins…", "install": "Installing plugin…",
            "check": "Reading plugins to check…", "update": "Preparing updates…",
            "remove": "Checking plugin before uninstalling…",
            "enable": "Enabling plugin…", "disable": "Disabling plugin…"}.get(action, "Working…"))
    if action in ("bar_read", "bar_apply"):
        try:
            import bar_layout
        except ImportError as exc:
            raise OperationError("Bar layout requires PyGObject and Gio (python-gobject on Omarchy).") from exc
        try:
            return bar_layout.handle(request, run)
        except bar_layout.GLib.Error as exc:
            raise OperationError(str(exc)) from exc
    if action == "schedule_config":
        import update_schedule
        return update_schedule.configure(request)
    if action == "list":
        return {"plugins": inventory()}
    if action == "install":
        url = repository_url(str(request.get("url", "")).strip())
        expected = str(request.get("revision") or "")
        if "listingId" in request:
            from marketplace import confirm_listing
            expected = confirm_listing(request["listingId"], url, expected, request.get("observedCommit", ""))
            if not expected:
                expected = remote_head(url)
                if not re.fullmatch(r"(?:[0-9a-f]{40}|[0-9a-f]{64})", expected):
                    raise OperationError("Could not identify the current repository revision.")
        if expected:
            require_revision(expected, remote_head(url))
            previous_paths = set(PLUGINS.iterdir()) if PLUGINS.exists() else set()
        try:
            message = run(["omarchy", "plugin", "add", url, "--yes"], timeout=180)
            if expected:
                verify_installed_revision(url, expected, previous_paths)
            result = {"message": redact_remote_urls(message)}
        except (OSError, OperationError) as exc:
            if request.get("stream"):
                exc.checkout_id = checkout_for_ui(url)
            raise
        if request.get("stream"):
            result["checkoutId"] = checkout_for_ui(url)
        return result
    items = inventory()
    if action == "remove_many":
        return remove_many(request, items)
    if action == "check":
        target = request.get("id")
        selected = [lookup(items, target)] if target else [p for p in items if p["managed"]]
        report("Checking updates…", total=len(selected))
        results = {}
        with ThreadPoolExecutor(max_workers=4) as pool:
            futures = {pool.submit(check_one, item): item for item in selected}
            for future in as_completed(futures):
                result = future.result()
                item = futures[future]
                result["fingerprint"] = [item.get(k) for k in ("commit", "remote", "dirty", "gitError")]
                result["checkedAt"] = datetime.now(timezone.utc).isoformat()
                results[result["id"]] = result
                report(f"Checked {len(results)} of {len(selected)} · {futures[future].get('name', result['id'])}",
                       len(results), len(selected), check=result)
        return {"checks": [results[item["id"]] for item in selected]}
    if action in ("enable", "disable", "remove"):
        item = lookup(items, request.get("id"))
        if action == "disable" and not item.get("canDisable", True):
            raise OperationError("The active bar cannot be disabled. Enable another bar to replace it.")
        if action == "remove" and item["firstParty"]:
            raise OperationError("Built-in plugins belong to Omarchy and cannot be removed here.")
        backup = None
        if action == "remove":
            path = PLUGINS / item["id"]
            if item["managed"]:
                backup = check_removal(item)
            elif path.is_dir() and not path.is_symlink():
                if os.path.lexists(path / ".git"):
                    raise OperationError("This checkout has unexpected Git metadata. Inspect it before uninstalling.")
                backup = backup_checkout(path)
        args = ["omarchy", "plugin", action, item["id"]]
        if action == "remove":
            args.append("--yes")
            report("Uninstalling " + item.get("name", item["id"]) + "…")
        try:
            message = run(args, timeout=90)
        except (OSError, OperationError) as exc:
            if backup:
                raise OperationError(f"{exc} Recovery copy: {backup}") from exc
            raise
        if backup:
            message += f" Recovery copy: {backup}"
        return {"message": redact_remote_urls(message)}
    if action == "update":
        ids = request.get("ids")
        if not isinstance(ids, list) or not ids or not all(isinstance(i, str) for i in ids):
            raise OperationError("Select at least one plugin to update.")
        revisions = request.get("revisions") or {}
        if not isinstance(revisions, dict):
            raise OperationError("Invalid update revisions.")
        selected = [lookup(items, i) for i in dict.fromkeys(ids)]
        selected.sort(key=lambda p: p["id"] == PLUGIN_ID)
        results = []
        for item in selected:
            report(f"Updating {len(results) + 1} of {len(selected)} · {item.get('name', item['id'])}",
                   len(results), len(selected), id=item["id"])
            try:
                message = update_reviewed(item, revisions.get(item["id"]))
                results.append({"id": item["id"], "ok": True, "message": message})
            except (OperationError, OSError) as exc:
                results.append({"id": item["id"], "ok": False, "message": str(exc)})
            report(f"Finished {len(results)} of {len(selected)} · {item.get('name', item['id'])}",
                   len(results), len(selected), result=results[-1])
        return {"results": results}
    raise OperationError("Unknown action.")


def main():
    try:
        request = json.loads(sys.argv[1] if len(sys.argv) > 1 else sys.stdin.readline())
        if not isinstance(request, dict):
            raise OperationError("Expected a JSON request object.")
        # Serialize our GUI operations across windows/processes. The live shell
        # remains responsible for atomic config writes and plugin validation.
        lock_dir = Path(os.environ.get("XDG_RUNTIME_DIR", f"/run/user/{os.getuid()}"))
        if lock_dir.is_symlink() or lock_dir.stat().st_uid != os.getuid() or lock_dir.stat().st_mode & 0o077:
            raise OperationError("A private user runtime directory is required.")
        fd = os.open(lock_dir / "plugin-studio.lock", os.O_CREAT | os.O_RDWR | os.O_NOFOLLOW | os.O_NONBLOCK, 0o600)
        with os.fdopen(fd, "r+b") as lock:
            info = os.fstat(lock.fileno())
            if not stat.S_ISREG(info.st_mode) or info.st_uid != os.getuid() or info.st_nlink != 1:
                raise OperationError("Unsafe operation lock in the runtime directory.")
            try:
                if request.get("action") not in ("list", "bar_read", "schedule_config"):
                    fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
            except BlockingIOError:
                if request.get("action") == "scheduled":
                    return 0
                raise OperationError("Another Plugin Studio operation is running. Try again when it finishes.")
            # Opt-in newline-delimited progress preserves the one-object CLI contract.
            progress = (lambda event: print(json.dumps(event), flush=True)) if request.get("stream") is True else None
            if request.get("action") in ("scheduled", "check"):
                import update_schedule
                result = update_schedule.check(request, perform, progress=progress)
                if request["action"] == "scheduled":
                    return 0
            else:
                result = perform(request, progress=progress)
        print(json.dumps({"ok": True, **result}))
    except (OperationError, OSError, ValueError, KeyError, IndexError, TypeError) as exc:
        print(json.dumps({"ok": False, "error": str(exc), "checkoutId": getattr(exc, "checkout_id", "")}))
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
