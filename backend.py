#!/usr/bin/env python3
"""Small JSON bridge to Omarchy's CLI. No shell evaluation or third-party libraries."""

import fcntl
import json
import os
from pathlib import Path
import re
import signal
import subprocess
import sys
import tempfile
from concurrent.futures import ThreadPoolExecutor, as_completed
from urllib.parse import urlparse
import security_scan
from security_scan import failed_report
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
    env = dict(os.environ, GIT_TERMINAL_PROMPT="0", GIT_SSH_COMMAND="ssh -oBatchMode=yes -oConnectTimeout=15", LC_ALL="C.UTF-8")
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
    # Query attributes, not configured drivers: a globally installed filter such
    # as Git LFS should not prevent verification of files that never use it.
    for offset in range(0, len(paths), 128):
        attributes = git(path, "check-attr", "--all", "-z", "--", *paths[offset:offset + 128], binary=True, strip=False)
        if b"filter" in attributes.split(b"\0")[1::3]:
            raise OperationError("Verification cannot inspect files with Git filters without running conversion helpers.")
    # Extra files can affect plugin behavior even when Git ignores them.
    return bool(git(path, "status", "--porcelain",
                    "--untracked-files=all", "--ignored=matching", "--ignore-submodules=none"))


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
    if git(path, "status", "--porcelain", "--untracked-files=all"):
        raise OperationError("Local changes found. Commit or back them up before updating or removing this plugin.")
    return path


def check_removal(item):
    path = clean_repo(item)
    unpublished = ("rev-list", "--branches", "HEAD", "--not", "--remotes")
    if not git(path, *unpublished):
        return
    # Omarchy merges FETCH_HEAD without advancing origin's tracking branches.
    # Refresh the publication evidence before treating newer commits as local work.
    # Explicitly fetch all branches even in checkouts configured for one branch.
    try:
        git(path, "fetch", "--quiet", "--no-tags", "origin", "+refs/heads/*:refs/remotes/origin/*")
    except OperationError as exc:
        raise OperationError("Could not verify whether this plugin has local commits because its remote information could not be refreshed. Nothing was removed. Check your connection and try again.") from exc
    if git(path, *unpublished):
        raise OperationError("Unpublished commits found after refreshing the remote. Back up your local branches before removing this plugin.")


def scan(path, before, after):
    # A separate process bounds CPU time even while a pattern is matching.
    return json.loads(run([sys.executable, "-B", str(Path(__file__).resolve()),
                           "--scan-tree", str(path), before, after], timeout=35))


def check_one(item):
    try:
        path = clean_repo(item)
        # Matches Omarchy's updater: origin HEAD, not an inferred tracking branch.
        git(path, "fetch", "--quiet", "origin", "HEAD")
        before = git(path, "rev-parse", "HEAD")
        after = git(path, "rev-parse", "FETCH_HEAD")
        if before == after:
            return {"id": item["id"], "state": "current", "message": "Up to date", "revision": after[:8]}
        try:
            git(path, "merge-base", "--is-ancestor", "HEAD", "FETCH_HEAD")
        except OperationError:
            raise OperationError("History has diverged. A fast-forward update is not possible.")
        # Summary evidence is independent of the mandatory source scan.
        try:
            evidence = collect_update_evidence(git, path, before, after)
        except (OperationError, OSError, ValueError) as exc:
            evidence = {"baseRevision": before, "revision": after, "commits": [], "facts": [],
                        "limitations": ["Update descriptions unavailable. " + str(exc)], "statistics": ""}
        try:
            security = scan(path, before, after)
        except (OperationError, OSError, ValueError) as exc:
            security = failed_report(before, after, str(exc))
        return {"id": item["id"], "state": "available", "message": "Update available", "revision": after[:8],
                "evidence": evidence, "security": security}
    except (OperationError, OSError) as exc:
        return {"id": item["id"], "state": "error", "message": str(exc)}


def scan_repository(url):
    """Assess repository source without checking out, enabling, or running it."""
    with tempfile.TemporaryDirectory(prefix="plugin-studio-scan-") as temporary:
        path = Path(temporary) / "repository"
        try:
            run(["git", "-c", "core.hooksPath=/dev/null", "clone", "--quiet", "--no-checkout", "--depth=1",
                 "--", url, str(path)], timeout=90)
        except OperationError as exc:
            raise OperationError("Couldn't download the repository to scan it: " + str(exc).replace(" Refresh to verify its final state.", "")) from exc
        revision = git(path, "rev-parse", "HEAD")
        empty = git(path, "hash-object", "-t", "tree", "-w", "/dev/null")
        try:
            result = scan(path, empty, revision)
        except (OperationError, OSError, ValueError) as exc:
            result = failed_report("", revision, str(exc))
        result.update(scope="installation", repository=url, baseRevision="")
        return result


def remote_head(url_or_path, *prefix):
    """The commit a remote currently advertises as HEAD."""
    output = run(["git", "-c", "core.hooksPath=/dev/null", *prefix, "ls-remote", url_or_path, "HEAD"], timeout=60)
    return output.split()[0] if output else ""


def require_scanned(expected, actual):
    """Reject a remote that already differs from the scanned commit before delegation."""
    if expected and actual != expected:
        raise OperationError("The remote no longer matches the reviewed commit. Scan the current version before installing.")


def verify_installed_revision(url, expected, previous_paths):
    """Verify the new checkout without modifying any installed plugin."""
    try:
        matches = []
        for path in set(PLUGINS.iterdir()) - previous_paths:
            if path.is_symlink() or not (path / ".git").is_dir():
                continue
            try:
                valid_id(path.name)
                if git(path, "config", "--get", "remote.origin.url") == url:
                    matches.append(path)
            except OperationError:
                continue
        if len(matches) != 1:
            raise OperationError("Could not identify a unique new checkout for this repository.")
        actual = git(matches[0], "rev-parse", "HEAD")
    except (OperationError, OSError) as exc:
        raise OperationError("The add command completed, but the installed commit could not be verified. "
                             "Refresh and inspect the plugin before enabling it. " + str(exc)) from exc
    if actual != expected:
        raise OperationError("The plugin was added, but its installed commit differs from the reviewed one. "
                             "It has not been enabled. Refresh and inspect it before enabling it.")


def perform(request, progress=None):
    action = request.get("action")

    def report(message, completed=0, total=0, **details):
        if progress:
            progress({"event": "progress", "action": action, "message": message,
                      "completed": completed, "total": total, **details})

    report({"list": "Reading your plugins…", "install": "Installing plugin…",
            "market_scan": "Downloading and scanning repository source…",
            "check": "Reading plugins to check…", "update": "Preparing updates…",
            "remove": "Checking plugin before uninstalling…",
            "enable": "Enabling plugin…", "disable": "Disabling plugin…"}.get(action, "Working…"))
    if action == "list":
        return {"plugins": inventory()}
    if action == "install":
        url = repository_url(str(request.get("url", "")).strip())
        expected = str(request.get("revision") or "")
        if expected:
            require_scanned(expected, remote_head(url))
            previous_paths = set(PLUGINS.iterdir()) if PLUGINS.exists() else set()
        message = run(["omarchy", "plugin", "add", url, "--yes"], timeout=180)
        if expected:
            verify_installed_revision(url, expected, previous_paths)
        return {"message": redact_remote_urls(message)}
    if action == "market_scan":
        return {"security": scan_repository(repository_url(str(request.get("url", "")).strip()))}
    items = inventory()
    if action == "remove_many":
        return remove_many(request, items)
    if action == "check":
        target = request.get("id")
        selected = [lookup(items, target)] if target else [p for p in items if p["managed"]]
        report("Checking updates and scanning changed files…", total=len(selected))
        results = {}
        with ThreadPoolExecutor(max_workers=4) as pool:
            futures = {pool.submit(check_one, item): item for item in selected}
            for future in as_completed(futures):
                result = future.result()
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
        if action == "remove" and item["managed"]:
            check_removal(item)
        args = ["omarchy", "plugin", action, item["id"]]
        if action == "remove":
            args.append("--yes")
            report("Uninstalling " + item.get("name", item["id"]) + "…")
        message = run(args, timeout=90)
        return {"message": redact_remote_urls(message)}
    if action == "update":
        ids = request.get("ids")
        if not isinstance(ids, list) or not ids or not all(isinstance(i, str) for i in ids):
            raise OperationError("Select at least one plugin to update.")
        revisions = request.get("revisions") or {}
        if not isinstance(revisions, dict):
            raise OperationError("Invalid scanned revisions.")
        selected = [lookup(items, i) for i in dict.fromkeys(ids)]
        selected.sort(key=lambda p: p["id"] == PLUGIN_ID)
        results = []
        for item in selected:
            report(f"Updating {len(results) + 1} of {len(selected)} · {item.get('name', item['id'])}",
                   len(results), len(selected), id=item["id"])
            try:
                path = clean_repo(item)
                expected = str(revisions.get(item["id"]) or "")
                # Omarchy's updater fetches origin HEAD again. Stop if it moved since the scan.
                if expected:
                    require_scanned(expected, remote_head("origin", "-C", str(path)))
                message = run(["omarchy", "plugin", "update", item["id"], "--yes"], timeout=180)
                if expected:
                    try:
                        actual = git(path, "rev-parse", "HEAD")
                    except (OperationError, OSError) as exc:
                        raise OperationError("The update command completed, but the installed commit could not be verified. "
                                             "Check this plugin again. " + str(exc)) from exc
                    if actual != expected:
                        raise OperationError("The plugin was already updated, but the installed commit differs from the scanned one. "
                                             "Check this plugin again.")
                results.append({"id": item["id"], "ok": True, "message": redact_remote_urls(message)})
            except (OperationError, OSError) as exc:
                results.append({"id": item["id"], "ok": False, "message": str(exc)})
            report(f"Finished {len(results)} of {len(selected)} · {item.get('name', item['id'])}",
                   len(results), len(selected), result=results[-1])
        return {"results": results}
    raise OperationError("Unknown action.")


def main():
    try:
        request = json.loads(sys.argv[1])
        if not isinstance(request, dict):
            raise OperationError("Expected a JSON request object.")
        # Serialize our GUI operations across windows/processes. The live shell
        # remains responsible for atomic config writes and plugin validation.
        lock_dir = Path(os.environ.get("XDG_RUNTIME_DIR", f"/run/user/{os.getuid()}"))
        if lock_dir.is_symlink() or lock_dir.stat().st_uid != os.getuid() or lock_dir.stat().st_mode & 0o077:
            raise OperationError("A private user runtime directory is required.")
        with (lock_dir / "plugin-studio.lock").open("w") as lock:
            try:
                fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
            except BlockingIOError:
                raise OperationError("Another Plugin Studio operation is running. Try again when it finishes.")
            # Opt-in newline-delimited progress preserves the one-object CLI contract.
            progress = (lambda event: print(json.dumps(event), flush=True)) if request.get("stream") is True else None
            result = perform(request, progress=progress)
        print(json.dumps({"ok": True, **result}))
    except (OperationError, OSError, ValueError, KeyError, IndexError, TypeError) as exc:
        print(json.dumps({"ok": False, "error": str(exc)}))
        return 1
    return 0


if __name__ == "__main__":
    if len(sys.argv) == 5 and sys.argv[1] == "--scan-tree":
        print(json.dumps(security_scan.scan(git, Path(sys.argv[2]), sys.argv[3], sys.argv[4])))
    else:
        sys.exit(main())
