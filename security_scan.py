"""Local, bounded source review. Never execute or import plugin code.

Every scan ends in one of three verdicts: safe, risky, or malicious (signs of
malicious behaviour). Risky and malicious verdicts carry plain-language reasons.
"""

from collections import defaultdict
from datetime import datetime, timezone
import json
from pathlib import PurePosixPath
import re
import shlex
import time

MAX_FILES = 400
MAX_FILE_BYTES = 256 * 1024
MAX_TOTAL_BYTES = 4 * 1024 * 1024  # Changed content, both versions.
MAX_CONTEXT_BYTES = 4 * 1024 * 1024  # Unchanged files read only to classify changed ones.
MAX_FINDINGS = 60
MAX_CONTEXT_FILES = 300

SHELL = r"(?:sudo\s+)?(?:ba|z|da)?sh\b"
RULES = [
    ("download_execute", "malicious",
     r"\b(?:curl|wget)\b(?:(?!\b(?:curl|wget)\b)[^\n])*?\|\s*" + SHELL
     + r"|\b(?:ba|z|da)?sh\s+(?:-c\s+)?[\"']?(?:\$\(|<\()\s*(?:curl|wget)\b"),
    ("remote_shell", "malicious",
     r"/dev/tcp/|\bnc(?:at)?\b[^\n|;]{0,200}\s-[a-z]*e\s|\bbash\s+-i\s*>&|\bsocat\b[^\n]{0,200}\bexec:"),
    ("obfuscated", "malicious",
     r"\b(?:eval|exec|Function)\s*\(\s*(?:atob|(?:base64\.)?b64decode|Buffer\.from|zlib\.decompress|bytes\.fromhex|codecs\.decode)\b"
     r"|\bbase64\s+(?:-d|--decode)\b[^\n]{0,200}\|\s*" + SHELL),
    ("secret_theft", "malicious",
     r"/etc/shadow\b|\blogins\.json\b|\bkey4\.db\b|\bLogin Data\b|\bcookies\.sqlite\b|\bwallet\.dat\b"),
    ("privilege", "risky", r"\b(?:sudo|pkexec|doas)\b"),
    # Require a filesystem-like boundary, never a domain ending in .aws.
    ("credentials", "risky",
     r"(?<![\w.])(?:~?/|\$HOME/|\$\{HOME\}/)?\.(?:ssh|gnupg|aws|netrc)(?=[/\s'\"`)]|$)|(?<![\w.])id_(?:rsa|ed25519|ecdsa)(?![\w.])|\bsecret-tool\b"),
    ("persistence", "risky", r"\bcrontab\b|\bsystemctl\b|\.config/(?:autostart|systemd)\b|\.(?:bashrc|zshrc|profile)\b"),
    ("dynamic_code", "risky", r"(?<![\w.])(?:eval|exec)\s*\(|\bQt\.createQmlObject\s*\(|\bnew\s+Function\s*\("),
    ("destructive", "risky", r"\brm\s+(?:--\s+|-[a-zA-Z]+\s+)+[^\n;|&]{1,500}|\bmkfs(?:\.[a-z0-9]+)?\s+[^\n;|&]{1,200}|\bdd\s+[^\n]{0,500}\bof=[^\s;|&]+"),
]
RULES = [(key, verdict, re.compile(pattern, re.IGNORECASE)) for key, verdict, pattern in RULES]

# One plain-language explanation per kind of finding, and a short title for the location list.
EXPLANATIONS = {
    "download_execute": ("Matches a command that downloads and runs a script immediately.", "Runs a downloaded script"),
    "remote_shell": ("Matches a remote-shell command pattern.", "Remote-control pattern"),
    "obfuscated": ("Matches encoded text passed to code execution.", "Runs hidden code"),
    "secret_theft": ("References browser-password, cookie, wallet, or system-password files.", "Reads saved passwords"),
    "destructive_broad": ("Matches deletion of home/system files or writing to a disk device.", "Broad deletion or disk wipe"),
    "privilege": ("References administrator commands (sudo, pkexec, or doas).", "Administrator access"),
    "credentials": ("References SSH keys, cloud-login paths, or keyring commands.", "Reads login secrets"),
    "persistence": ("References autostart or background-service commands or paths.", "Starts automatically"),
    "dynamic_code": ("Contains a dynamic code-execution pattern.", "Runs code built on the fly"),
    "destructive": ("Matches a deletion command; the scan couldn't tell which files it targets.", "Deletes files"),
    "unreadable": ("Contains compiled or binary files that can't be checked.", "Binary file"),
    "external": ("Pulls in files from elsewhere (links, submodules, or large-file storage) that weren't checked.", "Not checked: stored elsewhere"),
    "limits": ("Too large to check completely, so part of it wasn't checked.", "Not checked: too large"),
    "context": ("Couldn't check all file references, so code run by the plugin may have been missed.", "File references not fully checked"),
    "baseline": ("Couldn't read all installed source for comparison; the available incoming code was checked as new.", "Installed source not fully compared"),
    "scan_failed": ("The scan did not finish. Review the source before updating.", "Scan failed"),
}
LABELS = {"safe": "No warning patterns found", "risky": "Review needed", "malicious": "Serious warning patterns"}
DEVELOPMENT_NOTE = " This is in a development or test script, which the plugin doesn't normally run."

SOURCE_SUFFIXES = {".qml", ".js", ".mjs", ".cjs", ".ts", ".py", ".sh", ".bash", ".zsh", ".rs", ".json"}
# A comment starts only at a line start or after whitespace, so `//` inside a URL
# or an escaped regular expression can never hide the rest of a line.
C_TOKENS = re.compile(r'(?<!\S)//[^\n]*|(?<!\S)/\*.*?\*/|"(?:\\.|[^"\\\n])*"|\'(?:\\.|[^\'\\\n])*\'|`(?:\\.|[^`\\])*`', re.DOTALL)
RUST_TOKENS = re.compile(r'(?<!\S)//[^\n]*|(?<!\S)/\*.*?\*/|r(#{0,16})".*?"\1|"(?:\\.|[^"\\])*"|\'(?:\\.|[^\'\\])\'', re.DOTALL)
C_LIKE = {".qml", ".js", ".mjs", ".cjs", ".ts", ".c", ".cpp", ".h"}


def file_context(filename):
    path = PurePosixPath(filename)
    parts = {p.lower() for p in path.parts[:-1]}
    name = path.name.lower()
    # QML loads implicit sibling types and directory modules regardless of naming.
    if path.suffix.lower() in {".qml", ".js", ".mjs", ".cjs"}:
        return "application"
    if ".github" in parts:
        return "ci"
    if parts & {"docs", "site", "website", "examples"} and path.suffix.lower() in {".html", ".css", ".md", ".rst", ".txt"}:
        return "documentation"
    if path.suffix.lower() in {".md", ".rst", ".txt"}:
        return "documentation"
    if parts & {"test", "tests", "__tests__", "golden", "fixtures"} or re.match(
            r"(?:test[_.-]|check-|build-|release-|package-.*release|pin-.*release|tag-.*release|bump-.*version|setup-fixture)", name) \
            or re.search(r"[_.-](?:tests?|spec)\.[a-z0-9]+$", name):
        return "development"
    return "application"


def comment_line(line, filename):
    stripped = line.lstrip()
    suffix = PurePosixPath(filename).suffix
    if suffix in {".sh", ".bash", ".zsh", ".py", ".toml", ".yml", ".yaml"} or not suffix:
        return stripped.startswith("#")
    if suffix in C_LIKE or suffix == ".rs":
        return stripped.startswith("//") or (stripped.startswith("/*") and
                ("*/" not in stripped or not stripped.split("*/", 1)[1].strip()))
    return False


def comment_ranges(content, filename):
    suffix = PurePosixPath(filename).suffix
    tokens = RUST_TOKENS if suffix == ".rs" else C_TOKENS if suffix in C_LIKE else None
    if tokens is None:
        return None
    comments = []
    uncertain = False
    for match in tokens.finditer(content):
        prefix = content[content.rfind("\n", 0, match.start()) + 1:match.start()]
        if not match.group().startswith(("//", "/*")):
            if suffix != ".rs" and "/" in prefix:
                # A quote or backtick may belong to a regex, not a string.
                # Its pairing can affect later lines, so keep all later matches.
                uncertain = True
            continue
        # Regex and division syntax cannot be distinguished with this tokenizer.
        # Only suppress unambiguous comments; uncertain trailing comments remain
        # reviewable rather than letting a quote/regex hide executable code.
        if uncertain or (suffix != ".rs" and any(char in prefix for char in "/\"'`")):
            continue
        comments.append((match.start(), match.end()))
    return comments


def matches(content, filename):
    """Yield every rule match with its line, full evidence line, and comment/test status."""
    test_ranges = rust_test_ranges(content) if filename.endswith(".rs") else []
    comments = comment_ranges(content, filename)
    # Keep offsets into the original source when joining shell continuations.
    joined = content.replace("\\\n", "  ")
    for key, verdict, pattern in RULES:
        for match in pattern.finditer(joined if key == "download_execute" else content):
            start = content.rfind("\n", 0, match.start()) + 1
            end = content.find("\n", match.end())
            evidence = content[start:len(content) if end < 0 else end].strip()
            is_comment = any(a <= match.start() < b for a, b in comments) if comments is not None else comment_line(evidence, filename)
            where = "comment" if is_comment else "development" if any(a <= match.start() < b for a, b in test_ranges) else ""
            yield key, verdict, evidence, where, content.count("\n", 0, match.start()) + 1, match.group()


def rust_test_ranges(content):
    """Locate conventional cfg(test) modules, preserving offsets and brace nesting."""
    masked = RUST_TOKENS.sub(lambda m: re.sub(r"[^\n]", " ", m.group()), content)
    ranges = []
    for match in re.finditer(r"#\[\s*cfg\s*\(\s*test\s*\)\s*\]\s*mod\s+\w+\s*\{", masked):
        depth = 1
        for i in range(match.end(), len(masked)):
            depth += (masked[i] == "{") - (masked[i] == "}")
            if depth == 0:
                ranges.append((match.start(), i + 1))
                break
    return ranges


def reference_code(content, filename):
    tests = rust_test_ranges(content) if filename.endswith(".rs") else []
    lines, offset = [], 0
    for line in content.splitlines(keepends=True):
        excluded = comment_line(line, filename) or any(a <= offset < b for a, b in tests)
        lines.append("\n" if excluded else line)
        offset += len(line)
    return "".join(lines)


SHELL_REFERENCE = re.compile(r"\b(?:bash|sh|python[0-9.]*|source|exec|import)\s+[\"']?([\w./-]+)")
CALL_REFERENCE = re.compile(r"(?:(?:Process|Command)::new\s*\(|(?:execDetached|subprocess\.\w+|require)\s*\(|\b(?:command|source)\s*:)([^;\n]{0,180})")


def referenced_paths(code):
    """Paths named by literal execution/import references; descriptive links don't count.

    Each path also counts by its trailing components, so "$DIR/tests/run.sh"
    references tests/run.sh. This is conservative, not a call graph.
    """
    tokens = [m[1] for m in SHELL_REFERENCE.finditer(code)]
    for m in CALL_REFERENCE.finditer(code):
        tokens += re.findall(r"[\w./-]+", m[1])
    paths = set()
    for token in tokens:
        parts = token.removeprefix("./").split("/")
        paths.update("/".join(parts[i:]) for i in range(len(parts)))
    return paths


def references(code, candidate):
    return candidate in referenced_paths(code)


def variable_writes(content, name):
    """Conservative shell write sites, including forms we cannot safely resolve."""
    ident = re.escape(name)
    pattern = re.compile(r"(?<![\w$])" + ident + r"(?:\[[^]\n]*\])?\+?="
                         + r"|\b(?:for|select)\s+" + ident + r"\b"
                         + r"|\bprintf\b[^;\n]*-v\s*['\"]?" + ident + r"\b"
                         + r"|\bgetopts\b[^;\n]*\b" + ident + r"\b"
                         + r"|\b(?:read|readarray|mapfile|local|declare|typeset|readonly|unset)\b[^;\n]*\b" + ident + r"\b")
    return tuple(line.strip() for line in content.splitlines() if pattern.search(line))


def cleanup_kind(command, content):
    """Classify a deletion: broad (malicious sign), unknown target (risky), or narrow cleanup (ignored)."""
    if re.match(r"(?:mkfs\b|mkfs\.)", command):
        return "malicious"
    if command.startswith("dd "):
        return "malicious" if re.search(r"\bof=['\"]?/dev/", command) else "risky"
    try:
        # trap 'rm ...' leaves a closing single quote in the regex match.
        command = re.sub(r"'\s+(?:EXIT|INT|TERM|HUP|0)(?:\s+(?:EXIT|INT|TERM|HUP|0))*\s*$", "", command)
        words = shlex.split(command)
    except ValueError:
        return "risky"
    targets = [w for w in words[1:] if not w.startswith("-")]
    if not targets:
        return "risky"
    assignments = defaultdict(list)
    for name, value in re.findall(r"^\s*(?:export\s+)?([A-Za-z_]\w*)=(.+)$", content, re.MULTILINE):
        assignments[name].append(value.strip().strip('"'))
    # A single simple assignment is the only write we can resolve. Any other
    # write invalidates temporary-cleanup exemptions, including shell locals.
    assignments = {name: values for name, values in assignments.items()
                   if len(variable_writes(content, name)) == 1}
    resolved = []
    for target in targets:
        var = re.fullmatch(r"\$(?:([A-Za-z_]\w*)|\{([A-Za-z_]\w*)\})(/.*)?", target)
        values = assignments.get(var[1] or var[2], []) if var else []
        resolved.append(values[0] + (var[3] or "") if len(values) == 1 else target)
    # Broad: the home folder, a whole top-level system folder, or a user's entire home.
    broad = {"~", "~/", "~/*", "$HOME", "${HOME}", "$HOME/", "$HOME/*", "${HOME}/*", "${HOME}/"}
    if any(t in broad or re.fullmatch(r"/(?!tmp/?\*?$)[^/]*/?\*?|/home/[^/]+/?\*?", t) for t in resolved):
        return "malicious"
    scoped = set()
    for name, values in assignments.items():
        if len(values) != 1:
            continue
        value = values[0]
        if re.fullmatch(r"\$\(mktemp(?:\s+[^\n]*)?\)", value):
            scoped.add(name)
        elif re.fullmatch(r"\$(?:PWD|\{PWD\})/target/[A-Za-z0-9_./-]+", value) and ".." not in value:
            scoped.add(name)
    for target in targets:
        var = re.fullmatch(r"\$(?:([A-Za-z_]\w*)|\{([A-Za-z_]\w*)\})(/[A-Za-z0-9_./*-]+)?", target)
        if var and (var[1] or var[2]) in scoped and ".." not in target:
            continue
        if re.fullmatch(r"(?:\./)?target/[A-Za-z0-9_./*-]+", target) and ".." not in target:
            continue
        return "risky"
    return None


def finding(rule, verdict, path, line=0, context="application"):
    return {"rule": rule, "verdict": verdict, "title": EXPLANATIONS[rule][1], "path": path, "line": line, "context": context}


def text_findings(filename, old, new, context, previous_context):
    """Risky or malicious matches that the incoming text adds.

    Matches already in the installed version, and matches in documentation,
    comments, or CI configuration, are not reported. In development tooling a
    malicious sign is reported as risky and a risky match is not reported.
    `old` is None when the installed text could not be read.
    """
    def signature(key, evidence, where, content):
        variables = re.findall(r"\$\{?([A-Za-z_]\w*)", evidence)
        assignments = tuple((var, variable_writes(content, var)) for var in variables)
        return key, evidence, where, assignments

    remaining = defaultdict(int)
    if context == previous_context:
        for key, _, evidence, where, _, _ in matches(old or "", filename):
            remaining[signature(key, evidence, where, old or "")] += 1
    candidates = []
    for key, verdict, evidence, where, line, matched in matches(new, filename):
        identity = signature(key, evidence, where, new)
        if remaining[identity] > 0:
            remaining[identity] -= 1
            continue
        if key == "destructive":
            verdict = cleanup_kind(matched, new)
            if verdict == "malicious":
                key = "destructive_broad"
        where = where or context
        if verdict is None or where in {"documentation", "comment", "ci"}:
            continue
        if where == "development":
            if verdict != "malicious":
                continue
            verdict = "risky"
        candidates.append(finding(key, verdict, filename, line, where))
    # One finding per rule and line; a malicious line isn't also listed for lesser patterns.
    serious = {f["line"] for f in candidates if f["verdict"] == "malicious"}
    result, seen = [], set()
    for f in candidates:
        if (f["rule"], f["line"]) in seen or (f["verdict"] == "risky" and f["line"] in serious):
            continue
        seen.add((f["rule"], f["line"]))
        result.append(f)
    return result


MEDIA_SUFFIXES = {".png", ".jpg", ".jpeg", ".gif", ".webp", ".ico", ".icns", ".ttf", ".otf", ".woff", ".woff2"}
MAX_MEDIA_BYTES = 16 * 1024 * 1024
LFS_POINTER = "version https://git-lfs.github.com/spec/v1\n"
COVERAGE = {"limits": "Content limits reached (256 KiB per file, 4 MiB of changed content).",
            "unreadable": "Binary contents were not checked.",
            "external": "Symbolic links, submodules, and Git LFS objects were not checked."}


def media_asset(filename, data):
    """Images and fonts, recognized by both their extension and their file signature."""
    suffix = PurePosixPath(filename).suffix.lower()
    return ((suffix == ".png" and data.startswith(b"\x89PNG\r\n\x1a\n") and data[12:16] == b"IHDR")
            or (suffix in {".jpg", ".jpeg"} and data.startswith(b"\xff\xd8\xff"))
            or (suffix == ".gif" and data.startswith((b"GIF87a", b"GIF89a")))
            or (suffix == ".webp" and data.startswith(b"RIFF") and data[8:12] == b"WEBP")
            or (suffix == ".ico" and data.startswith(b"\x00\x00\x01\x00"))
            or (suffix == ".icns" and data.startswith(b"icns"))
            or (suffix in {".ttf", ".otf"} and data.startswith((b"\x00\x01\x00\x00", b"true", b"OTTO")))
            or (suffix == ".woff" and data.startswith(b"wOFF"))
            or (suffix == ".woff2" and data.startswith(b"wOF2")))


def verdict(findings):
    """Reduce findings to a verdict, a label, and one plain reason per kind of finding."""
    level = ("malicious" if any(f["verdict"] == "malicious" for f in findings)
             else "risky" if findings else "safe")
    groups = {}
    for f in sorted(findings, key=lambda f: f["verdict"] != "malicious"):
        groups.setdefault((f["rule"], f["context"] == "development"), []).append(f)
    reasons = []
    for (rule, development), items in groups.items():
        first = items[0]
        where = first["path"] + (f", line {first['line']}" if first["line"] else "")
        if len(items) > 1:
            where += f", and {len(items) - 1} more place" + ("s" if len(items) > 2 else "")
        text = EXPLANATIONS[rule][0] + (f" ({where})" if first["path"] else "")
        reasons.append(text + (DEVELOPMENT_NOTE if development else ""))
    return {"verdict": level, "label": LABELS[level], "reasons": reasons}


def failed_report(before, after, message):
    report = {"version": 4, "baseRevision": before, "revision": after, "complete": False,
              "scannedAt": datetime.now(timezone.utc).isoformat(), "filesScanned": 0, "filesChanged": 0,
              "limitations": ["Scan failed: " + message], "findings": [finding("scan_failed", "risky", "")]}
    report.update(verdict(report["findings"]))
    report["label"] = "Check incomplete"
    return report


def scan(git, path, before, after):
    report = {"version": 4, "baseRevision": before, "revision": after,
              "scannedAt": datetime.now(timezone.utc).isoformat(), "filesScanned": 0,
              "filesChanged": 0, "assetsRecognized": 0, "complete": True, "limitations": []}
    # Reserve time to judge cached content when reading runs out of time.
    read_deadline = time.monotonic() + 20
    analysis_deadline = read_deadline + 10
    # Separate budgets: unchanged context files must never crowd out the changes themselves.
    budgets = {"changes": MAX_TOTAL_BYTES, "context": MAX_CONTEXT_BYTES}
    cache = {}
    binary_media = {}
    findings = []

    def blob(oid, budget="changes"):
        if oid in cache:
            return cache[oid]
        if time.monotonic() >= read_deadline:
            raise ValueError("Read deadline reached")
        size = int(git(path, "cat-file", "-s", oid))
        if size > MAX_FILE_BYTES or size > budgets[budget] or time.monotonic() >= read_deadline:
            raise ValueError("Content or time limit reached")
        budgets[budget] -= size
        cache[oid] = git(path, "cat-file", "blob", oid, strip=False, binary=True)
        return cache[oid]

    def is_media(filename, mode, oid):
        # Media are recognized by signature and don't use the text budget.
        if mode == "100755" or PurePosixPath(filename).suffix.lower() not in MEDIA_SUFFIXES:
            return False
        if oid not in cache and int(git(path, "cat-file", "-s", oid)) > MAX_MEDIA_BYTES:
            return False
        data = cache.get(oid) or git(path, "cat-file", "blob", oid, strip=False, binary=True)
        recognized = media_asset(filename, data)
        if recognized:
            try:
                data.decode("utf-8")
                binary_media[oid] = b"\0" in data
            except UnicodeError:
                binary_media[oid] = True
        return recognized

    def limitation(message):
        report["complete"] = False
        if message not in report["limitations"]:
            report["limitations"].append(message)

    raw = git(path, "diff", "--no-ext-diff", "--no-textconv", "--no-renames", "--raw", "-z",
              "--abbrev=64", "--ignore-submodules=none", before, after, "--", strip=False)
    pieces = raw.rstrip("\0").split("\0") if raw else []
    records = [(header.lstrip(":").split(), filename) for header, filename in zip(pieces[::2], pieces[1::2])]
    report["filesChanged"] = len(records)
    def read_tree(revision):
        result = {}
        for record in git(path, "ls-tree", "-rz", revision, strip=False).rstrip("\0").split("\0"):
            if record:
                header, name = record.split("\t", 1)
                result[name] = header.split()
        return result

    tree = read_tree(after)
    context_complete = True

    # Pass 1: read the incoming version of every changed path.
    deleted = {fields[2]: name for fields, name in records if fields[4] == "D"}
    changed = []  # (filename, kind, content, old, previous filename)
    for index, (fields, filename) in enumerate(records):
        if index >= MAX_FILES or time.monotonic() >= read_deadline:
            limitation("File or time limit reached; some changed paths were not checked.")
            findings.append(finding("limits", "risky", ""))
            break
        old_mode, mode, old_oid, oid, status = fields
        if status == "D":
            continue
        if mode in {"120000", "160000"}:
            changed.append((filename, "external", None, None, None))
            continue
        if is_media(filename, mode, oid):
            changed.append((filename, "media", None, None, filename))
            continue
        try:
            data = blob(oid)
        except ValueError:
            changed.append((filename, "limits", None, None, None))
            continue
        try:
            content = data.decode("utf-8")
        except UnicodeError:
            changed.append((filename, "unreadable", None, None, None))
            continue
        if b"\0" in data or content.startswith(LFS_POINTER):
            changed.append((filename, "unreadable" if b"\0" in data else "external", None, None, None))
            continue
        previous_filename = filename
        if status == "A" and oid in deleted:
            old_oid, previous_filename = oid, deleted[oid]
        old = ""
        if set(old_oid) != {"0"}:
            try:
                old = blob(old_oid).decode("utf-8")
            except ValueError:
                old = None
                limitation("Some installed source could not be read for comparison.")
                findings.append(finding("baseline", "risky", filename))
        changed.append((filename, "text", content, old, previous_filename))

    # Which docs, tests, or CI files does plugin code explicitly run or import?
    # Changed files double as context, so a full-repository scan reads each file once.
    def runtime_paths(snapshot, changed_texts, unread):
        nonlocal context_complete
        promoted = set()
        if "manifest.json" in snapshot:
            try:
                manifest = json.loads(blob(snapshot["manifest.json"][2], "context"))
                promoted.update(v.removeprefix("./") for v in manifest.get("entryPoints", {}).values() if isinstance(v, str))
            except (ValueError, AttributeError, TypeError):
                context_complete = False
        candidates = {name for name in snapshot if file_context(name) != "application"
                      or PurePosixPath(name).suffix.lower() in MEDIA_SUFFIXES} - promoted
        if not candidates:
            return promoted
        context_reads = 0

        def source_references(name):
            code = source_text(name)
            if PurePosixPath(name).suffix == ".qml":
                # Image/font source properties load data. Loader.source still loads code.
                tokens = re.finditer(C_TOKENS.pattern + r"|(?P<object>\b[A-Za-z_]\w*)\s*\{|(?P<brace>[{}])|(?P<source>\b(?:icon\.)?source\s*:)", code, re.DOTALL)
                objects, resources = [], []
                for token in tokens:
                    if token.lastgroup == "object":
                        objects.append(token["object"])
                    elif token.lastgroup == "brace":
                        if token["brace"] == "{":
                            objects.append("")
                        elif objects:
                            objects.pop()
                    elif token.lastgroup == "source":
                        resource_property = token["source"].startswith("icon.") or (objects and objects[-1] in {
                            "Image", "AnimatedImage", "BorderImage", "FontLoader", "IconImage"})
                        literal = re.match(r"\s*['\"]([^'\"]+)['\"]", code[token.end():])
                        resource = literal[1].removeprefix("./") if literal else ""
                        entry = snapshot.get(resource)
                        # Scope recognition is heuristic: only omit confirmed binary media,
                        # never text/code that a confused brace stack could accidentally hide.
                        if resource_property and entry and entry[1] == "blob" and entry[0] == "100644":
                            if is_media(resource, entry[0], entry[2]) and binary_media.get(entry[2]):
                                resources.append((token.start(), token.end()))
                for start, end in reversed(resources):
                    code = code[:start] + " " * (end - start) + code[end:]
            code = re.sub(r"\bQt\.createComponent\s*\(", "require(", code)
            return referenced_paths(code)

        def source_text(name):
            nonlocal context_reads, context_complete
            if name in changed_texts:
                return reference_code(changed_texts[name], name)
            mode, kind, oid = snapshot[name]
            if name in unread or context_reads >= MAX_CONTEXT_FILES:
                context_complete = False
                return ""
            context_reads += 1
            try:
                data = blob(oid, "context")
                if media_asset(name, data):
                    try:
                        data.decode("utf-8")
                    except UnicodeError:
                        return ""
                    if b"\0" in data:
                        return ""
                if b"\0" in data:
                    raise ValueError("Binary reference context")
                return reference_code(data.decode("utf-8"), name)
            except ValueError:
                context_complete = False
                return ""

        referenced = set()
        for name, (mode, kind, oid) in snapshot.items():
            if time.monotonic() >= read_deadline:
                context_complete = False
                break
            if (kind == "blob" and mode in {"100644", "100755"} and (name in promoted or file_context(name) == "application")
                    and (name in promoted or PurePosixPath(name).suffix in SOURCE_SUFFIXES or mode == "100755")):
                referenced |= source_references(name)
        remaining = candidates
        while newly_promoted := remaining & referenced:
            promoted |= newly_promoted
            remaining -= newly_promoted
            for name in sorted(newly_promoted):
                if time.monotonic() >= read_deadline:
                    context_complete = False
                    return promoted
                if snapshot[name][1] == "blob" and snapshot[name][0] in {"100644", "100755"}:
                    referenced |= source_references(name)
        return promoted

    promoted = runtime_paths(tree, {entry[0]: entry[2] for entry in changed if entry[1] == "text"},
                             {entry[0] for entry in changed if entry[1] == "limits"})
    previous_tree = read_tree(before) if promoted else {}
    previous_promoted = runtime_paths(previous_tree, {}, set()) if promoted else set()

    def promoted_content(filename):
        mode, kind, oid = tree[filename]
        if mode in {"120000", "160000"}:
            return filename, "external", None, None, filename
        try:
            data = blob(oid)
        except ValueError:
            return filename, "limits", None, None, filename
        try:
            content = data.decode("utf-8")
        except UnicodeError:
            return filename, "unreadable", None, None, filename
        if b"\0" in data or content.startswith(LFS_POINTER):
            return filename, "unreadable" if b"\0" in data else "external", None, None, filename
        old = ""
        if filename in previous_promoted and filename in previous_tree:
            try:
                old = blob(previous_tree[filename][2], "context").decode("utf-8")
            except ValueError:
                old = None
                limitation("Some installed source could not be read for comparison.")
                findings.append(finding("baseline", "risky", filename))
        return filename, "text", content, old, filename

    changed_names = {entry[0] for entry in changed}
    newly_active = ((promoted - previous_promoted) & tree.keys()) - changed_names
    for index, filename in enumerate(sorted(newly_active)):
        if len(changed_names) + index >= MAX_FILES or time.monotonic() >= read_deadline:
            limitation("File or time limit reached; some newly referenced paths were not checked.")
            findings.append(finding("limits", "risky", ""))
            break
        changed.append(promoted_content(filename))
    if not context_complete:
        limitation("Some plugin code was not read, so a development script it runs may not be recognized as plugin code.")
        findings.append(finding("context", "risky", ""))

    def context_of(name):
        return "application" if name in promoted else file_context(name)

    # Pass 2: judge each changed path in its context.
    for filename, kind, content, old, previous_filename in changed:
        if time.monotonic() >= analysis_deadline:
            limitation("Time limit reached; some files were not checked.")
            findings.append(finding("limits", "risky", filename))
            break
        if kind == "media":
            if filename not in promoted:
                report["assetsRecognized"] += 1
                continue
            filename, kind, content, old, previous_filename = promoted_content(filename)
        context = context_of(filename)
        if kind != "text":
            limitation(COVERAGE[kind])
            findings.append(finding(kind, "risky", filename))
            continue
        report["filesScanned"] += 1
        previous_context = "application" if previous_filename in previous_promoted else file_context(previous_filename)
        findings.extend(text_findings(filename, old, content, context, previous_context))

    findings.sort(key=lambda f: (f["verdict"] != "malicious", f["path"], f["line"]))
    report.update(verdict(findings))
    if not report["complete"] and report["verdict"] != "malicious":
        report["label"] = "Check incomplete"
    report["findings"] = findings[:MAX_FINDINGS]
    report["omittedFindings"] = max(0, len(findings) - MAX_FINDINGS)
    return report
