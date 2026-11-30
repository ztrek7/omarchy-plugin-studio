"""Describe exact Git updates without interpreting or executing plugin code."""
import json
import re
import unicodedata

MAX_COMMITS = 12
MAX_MANIFEST_BYTES = 64 * 1024


def plain(value, limit=240):
    # Remove terminal/control and bidi formatting characters from untrusted text.
    value = " ".join("".join(c for c in str(value) if not unicodedata.category(c).startswith("C")).split())
    return value if len(value) <= limit else value[:limit - 1] + "…"


def describe_commit(revision, subject):
    match = re.match(r"^(feat|fix)(?:\([^)]*\))?(!)?:\s+(.+)$", subject, re.IGNORECASE)
    return {"revision": revision, "subject": plain(subject, 1000),
            "kind": {"feat": "Feature", "fix": "Fix"}.get(match[1].lower(), "Change") if match else "Change",
            "description": plain(match[3] if match else subject),
            "breaking": bool(match and match[2]), "truncated": len(plain(subject, 1000000)) > 1000}


def collect(git, path, before, after):
    notes = []

    def manifest(revision, label):
        entry = git(path, "ls-tree", "-z", revision, "--", "manifest.json", strip=False)
        if not entry:
            notes.append(label + " manifest missing; package changes are unknown.")
            return {}
        metadata = entry.split("\t", 1)[0].split()
        if len(metadata) != 3 or metadata[0] not in {"100644", "100755"} or metadata[1] != "blob":
            notes.append(label + " manifest is not a regular file; package changes are unknown.")
            return {}
        oid = metadata[2]
        if int(git(path, "cat-file", "-s", oid)) > MAX_MANIFEST_BYTES:
            notes.append(label + " manifest exceeds 64 KiB; package changes are unknown.")
            return {}
        try:
            data = json.loads(git(path, "cat-file", "blob", oid, strip=False))
            if not isinstance(data, dict):
                raise ValueError("Manifest must be an object")
            return data
        except ValueError:
            notes.append(label + " manifest could not be read; package changes are unknown.")
            return {}

    old, new = manifest(before, "Installed"), manifest(after, "Incoming")
    total = int(git(path, "rev-list", "--count", before + ".." + after))
    log = git(path, "--no-pager", "log", "--format=%H%x09%s", "-" + str(MAX_COMMITS), before + ".." + after)
    commits = [describe_commit(*line.split("\t", 1)) for line in log.splitlines() if "\t" in line]
    paths = git(path, "diff", "--no-ext-diff", "--no-textconv", "--name-only", "-z", before, after, "--", strip=False).split("\0")
    paths = [p for p in paths if p]
    facts = []
    versions = [plain(m.get("version", ""), 80) if isinstance(m.get("version", ""), (str, int, float)) else "" for m in (old, new)]
    if all(versions) and versions[0] != versions[1]:
        facts.append("Version " + versions[0] + " → " + versions[1])
    entries = [m.get("entryPoints", {}) for m in (old, new)]
    if old and new and entries[0] != entries[1]:
        if all(isinstance(e, dict) and all(isinstance(v, str) for v in e.values()) for e in entries):
            facts.append("Plugin entry points changed; the manifest names different entry files.")
        else:
            notes.append("Entry-point metadata is invalid; its effect is unknown.")
    locks = [p for p in paths if p.rsplit("/", 1)[-1] in {"Cargo.lock", "package-lock.json", "pnpm-lock.yaml", "yarn.lock", "uv.lock", "poetry.lock", "requirements.txt", "release.pin"}]
    if locks:
        facts.append("Dependency or engine records changed: " + ", ".join(plain(p, 120) for p in locks[:3]) + (" and " + str(len(locks) - 3) + " more" if len(locks) > 3 else "") + ". Versions and downloaded code are not assessed.")
    stats = git(path, "--no-pager", "diff", "--no-ext-diff", "--no-textconv", "--stat=80,60,20", before, after)
    if len(stats) > 8000:
        stats = stats[:8000] + "\n[File statistics truncated]"
    return {"baseRevision": before, "revision": after, "source": "Incoming commit messages · author descriptions, not verified behavior",
            "commits": commits, "commitCount": total, "omittedCommits": max(0, total - len(commits)),
            "facts": facts, "limitations": notes, "fileCount": len(paths), "statistics": stats}
