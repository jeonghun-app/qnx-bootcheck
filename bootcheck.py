#!/usr/bin/env python3
"""Conservative static checks for a bounded subset of QNX mkifs buildfiles."""
import argparse
import json
import posixpath
import re
import shlex
import sys
from dataclasses import asdict, dataclass
from pathlib import Path

INTERNAL = {"display_msg", "procmgr_symlink", "reopen", "waitfor"}
ATTR = re.compile(r"^\s*\[([^]]+)\]\s*")
ASSIGN = re.compile(r"^[A-Za-z_][A-Za-z_0-9]*=")
DYNAMIC = re.compile(r"[$*?`{}\\]")


@dataclass(frozen=True)
class Finding:
    line: int
    severity: str
    code: str
    message: str


def norm(path):
    return posixpath.normpath(path)


def attrs_and_rest(line):
    attrs = []
    while True:
        match = ATTR.match(line)
        if not match:
            break
        attrs.extend(match.group(1).split())
        line = line[match.end():]
    return attrs, line.strip()


def tokens(line):
    try:
        return shlex.split(line, comments=True, posix=True)
    except ValueError:
        return None


def analyze(source):
    files = {}  # image destination -> source line (may be a directory)
    directories = set()
    links = {}  # static image destination -> (target, source line)
    runtime_links = {}  # process-manager links active at this script line
    runtime_link_events = []
    commands = []
    findings = []
    section = None
    path_value = None
    prefix = "/proc/boot"
    unsupported_layout = False
    uncertain_contents = False
    persistent_attrs = set()
    saw_bootstrap = False
    for number, original in enumerate(source.splitlines(), 1):
        raw = original.strip()
        if not raw or raw.startswith("#"):
            continue
        attrs, rest = attrs_and_rest(original)
        if "{" in rest and rest.rstrip().endswith("{"):
            if "+script" in attrs:
                section = "script"
            elif not saw_bootstrap and any(a.startswith(("virtual=", "physical=")) for a in attrs):
                section = "bootstrap"
                saw_bootstrap = True
            else:
                section = "inline"
            continue
        if section and raw == "}":
            section = None
            continue
        if section == "bootstrap":
            if raw.startswith("PATH="):
                value = raw[5:].split(maxsplit=1)[0] if raw[5:].split() else ""
                path_value = None if DYNAMIC.search(value) else value
            continue
        if section == "inline":
            continue
        if section == "script":
            words = tokens(rest)
            if words is None:
                findings.append(Finding(number, "info", "UNPARSED_SCRIPT", "Could not parse this script line; command availability is unknown."))
                continue
            local_path = path_value
            while words and ASSIGN.match(words[0]):
                key, value = words.pop(0).split("=", 1)
                if key == "PATH":
                    local_path = value
            if not words:
                path_value = local_path
                continue
            command = words[0]
            if command in INTERNAL and "+external" not in attrs:
                if command == "procmgr_symlink" and len(words) >= 3:
                    runtime_links[norm(words[2])] = (words[1], number)
                    runtime_link_events.append((norm(words[2]), number, runtime_links.copy()))
                continue
            if DYNAMIC.search(command) or not (command.startswith("/") or re.fullmatch(r"[A-Za-z0-9_.+-]+", command)):
                findings.append(Finding(number, "info", "DYNAMIC_COMMAND", "Command expression cannot be resolved statically."))
                continue
            commands.append((number, command, local_path, runtime_links.copy()))
            continue
        if not rest or rest.startswith("#"):
            for attr in attrs:
                if attr.startswith(("prefix=", "mount=")):
                    unsupported_layout = True
                if attr.startswith(("+", "-")):
                    persistent_attrs.discard("-" + attr[1:])
                    persistent_attrs.discard("+" + attr[1:])
                    persistent_attrs.add(attr)
            continue
        effective_attrs = persistent_attrs | set(attrs)
        if any(a.startswith(("prefix=", "mount=")) for a in attrs):
            unsupported_layout = True
        if "+include" in effective_attrs and "-include" not in attrs:
            uncertain_contents = True
            continue
        if rest in ("{", "}") or rest.endswith("{"):
            continue
        if "=" in rest:
            dest, src = rest.split("=", 1)
        else:
            dest, src = rest, rest
        dest, src = dest.strip(), src.strip()
        if not dest or not src or any(c.isspace() for c in dest):
            continue
        if DYNAMIC.search(dest):
            uncertain_contents = True
            continue
        image_path = norm(dest if dest.startswith("/") else posixpath.join(prefix, dest))
        if "+optional" in effective_attrs and "-optional" not in attrs:
            directories.add(image_path)  # Its host source may be absent.
        elif "type=link" in attrs:
            links[image_path] = (src, number)
        elif "type=dir" in attrs:
            directories.add(image_path)
        elif "type=fifo" not in attrs:
            files[image_path] = number
    if unsupported_layout:
        findings.append(Finding(1, "info", "CUSTOM_LAYOUT", "Custom prefix/mount is outside this checker\'s image-path model; definite absence checks are suppressed."))

    def parents(path):
        parent = posixpath.dirname(path)
        while parent != "/":
            yield parent
            parent = posixpath.dirname(parent)

    def resolve(path, active_links):
        current = norm(path)
        seen = set()
        followed_link = False
        while True:
            if current in seen:
                return "cycle", current
            seen.add(current)
            if current in files:
                return "file", current
            # A link may name a directory prefix, not just the complete path.
            alias = next((p for p in (current, *parents(current))
                          if p in active_links or p in links), None)
            if alias is not None:
                followed_link = True
                target, _ = active_links.get(alias, links.get(alias))
                if DYNAMIC.search(target):
                    return "unknown", current
                replacement = target if target.startswith("/") else posixpath.join(posixpath.dirname(alias), target)
                current = norm(posixpath.join(replacement, posixpath.relpath(current, alias))) if current != alias else norm(replacement)
                continue
            if any(parent in files or parent in directories for parent in parents(current)) or current in directories:
                return "unknown", current
            if followed_link and not current.startswith("/proc/boot/"):
                return "unknown", current
            return "absent", current

    for dest, line, active_links in runtime_link_events:
        status, terminal = resolve(dest, active_links)
        if status == "cycle":
            findings.append(Finding(line, "error", "LINK_CYCLE", "Image link %s forms a cycle." % dest))
        elif status == "absent" and terminal.startswith("/proc/boot/") and not (unsupported_layout or uncertain_contents):
            findings.append(Finding(line, "error", "BROKEN_IMAGE_LINK", "Image link %s resolves to absent %s." % (dest, terminal)))
    for dest, (_, line) in links.items():
        status, terminal = resolve(dest, {})
        if status == "cycle":
            findings.append(Finding(line, "error", "LINK_CYCLE", "Image link %s forms a cycle." % dest))
        elif status == "absent" and terminal.startswith("/proc/boot/") and not (unsupported_layout or uncertain_contents):
            findings.append(Finding(line, "error", "BROKEN_IMAGE_LINK", "Image link %s resolves to absent %s." % (dest, terminal)))
    for line, command, effective_path, active_links in commands:
        if command.startswith("/"):
            status, terminal = resolve(command, active_links)
            if status == "absent" and command.startswith("/proc/boot/") and not (unsupported_layout or uncertain_contents):
                findings.append(Finding(line, "error", "MISSING_IMAGE_EXECUTABLE", "%s is absent from the image." % command))
            elif status == "absent":
                findings.append(Finding(line, "info", "UNVERIFIED_EXTERNAL_PATH", "%s is not declared in the image; it may come from another filesystem." % command))
            elif status == "unknown":
                findings.append(Finding(line, "info", "UNVERIFIED_IMAGE_PATH", "%s may be provided by a declared directory or dynamic link target." % command))
            continue
        if effective_path is None or DYNAMIC.search(effective_path):
            findings.append(Finding(line, "info", "UNKNOWN_PATH", "Cannot verify %s without a literal PATH." % command))
            continue
        dirs = effective_path.split(":")
        candidates = [norm(posixpath.join(d, command)) for d in dirs if d.startswith("/")]
        statuses = [resolve(candidate, active_links)[0] for candidate in candidates]
        if "file" in statuses:
            continue
        if any(not d.startswith("/") for d in dirs) or "unknown" in statuses or "cycle" in statuses:
            findings.append(Finding(line, "info", "UNVERIFIED_COMMAND", "%s has an unresolved PATH candidate." % command))
            continue
        other = [p for p in files if posixpath.basename(p) == command]
        if other and not (unsupported_layout or uncertain_contents):
            findings.append(Finding(line, "warning", "PATH_MISMATCH", "%s is in the image at %s but not in literal PATH %s; an external copy may still exist." % (command, ", ".join(sorted(other)), effective_path)))
        else:
            findings.append(Finding(line, "info", "UNVERIFIED_COMMAND", "%s is not found in declared image PATH entries; another filesystem may provide it." % command))
    return sorted(findings, key=lambda f: (f.line, f.code, f.message))


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("buildfile", type=Path)
    parser.add_argument("--format", choices=("text", "json"), default="text")
    args = parser.parse_args(argv)
    try:
        source = args.buildfile.read_text(encoding="utf-8")
    except (OSError, UnicodeError) as exc:
        parser.error(str(exc))
    findings = analyze(source)
    if args.format == "json":
        print(json.dumps({"schema_version": 1, "file": str(args.buildfile), "findings": [asdict(f) for f in findings]}, indent=2, sort_keys=True))
    else:
        for f in findings:
            print("%s:%d: %s %s: %s" % (args.buildfile, f.line, f.severity, f.code, f.message))
        if not findings:
            print("%s: no findings within supported syntax" % args.buildfile)
    return 1 if any(f.severity == "error" for f in findings) else 0


if __name__ == "__main__":
    sys.exit(main())
