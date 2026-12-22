#!/usr/bin/env python3
"""Offline publication privacy checks for Git repositories and release files."""

import argparse
from collections import Counter
import hashlib
import html
from io import BytesIO
import json
import os
from pathlib import Path, PurePosixPath
import re
import shlex
import stat
import subprocess
import sys
import tarfile
import tempfile
from typing import NamedTuple
from urllib.parse import unquote
import zipfile


# Fixed public history snapshots. Advancing these would exempt new objects.
BOUNDARIES = frozenset({
    "8c407b8c3fcc05e44d56f46553f12426c443f702",
    "3c2c022257da6e6693ab544f7cce4f65ca4927b7",
    "d06454ee3c68fd5a897765058fcd6145ea59e91e",
    "c3f38dc8dde4a2dc91329da64c7441bb28c52bf3",
    "0c824c600dd9bd05f810ed19795590073fcdb928",
    "92a3ccf81f83c3022c6feaecf9498c93b2966894",
    "074067b39730c698d9814613f3f46ae7333ee499",
    "379bd2c70666b3ba023b6b6625d439bce4da9d77",
    "f22a1823e5cb9264389b24b1d0b6ed18afb8e49b",
    "c150d4968495830274d03f3691a7ba5c7d57eaf1",
    "93244b76bebff2d85b45b06f991b36faf7ee6700",
    "966a49f76e385d162afc42f6f7506186e9ba0d12",
    "69c053ecc98bc25c3e90708a4b17700bf5db3871",
    "57c5dfef508c95aa4e4f13eba195fe38aec16a96",
    "fe039f7625bf13087655613e13d25ebbbcddf601",
    "11d1be55cd5ef1a8391ad2365aab207f0ba16d3a",
    "e2d580f849fe7f9aa7c91284553681aa016323b4",
})
OBJECT_ID = re.compile(r"(?:[0-9a-f]{40}|[0-9a-f]{64})\Z")
HISTORY_RECOVERY = "Use a complete clone that includes the fixed public baseline."
NOREPLY = re.compile(
    rb"(?:[0-9]+\+)?[a-zA-Z0-9]+(?:-[a-zA-Z0-9]+)*(?:\[bot\])?@users\.noreply\.github\.com"
)
WEBFLOW = b"noreply@github.com"
IDENTITY = re.compile(rb"[^<>\n]* <([^<>\s]+)> [0-9]+ [+-][0-9]{4}")
MAILBOX = re.compile(r"\w[\w!#$%&'*+=?^.{|}~+-]*@[\w-]+(?:\.[\w-]+)*\.[a-zA-Z]{2,}(?![\w-])")
# The synthetic profile name "user" is the conventional placeholder for the
# local part of an example address, such as the rejected userinfo shape
# user@github.com; it names no person, whatever the domain.
PLACEHOLDER_LOCAL_PARTS = frozenset({"user"})
PROFILE = re.compile(
    r"(?<![\w.-])(?:(?:[a-zA-Z]:|/mnt/[a-zA-Z])/users/|/(?:Users|(?:var/)?home)/)"
    r"([\w.@+-]+(?: [\w.@+-]+)*(?=/)|[\w.@+-]+)",
    re.IGNORECASE,
)
VOLUME = re.compile(r"(?<![\w.-])/Volumes/([\w.-]+(?: [\w.-]+)*(?=/)|[\w.-]+)", re.IGNORECASE)
SYNTHETIC_PROFILES = frozenset({
    "agent", "alice", "bob", "core", "default", "example", "me", "node",
    "operator", "podman", "public", "root", "runner", "sandbox", "test", "user",
})
SAFE_LOCATION = re.compile(r"[a-zA-Z0-9_.\-/]+\Z")
TEXT_SUFFIXES = {".md", ".markdown", ".txt", ".rst", ".adoc", ".tmpl"}
REPOSITORY_RECORDS = frozenset({"docs/validation.md", "AGENTS.md", "CLAUDE.md", "release-smoke.json"})
SYSTEMD_INSTANCE = re.compile(r"(?:user(?:-runtime-dir)?@[0-9]+|getty@tty[0-9]+)\.service")
PACKAGE_VERSION = re.compile(r"[\w.-]+@v?[0-9]+\.[0-9]+\.[0-9]+(?:-[\w.-]+)?")
HOOK_SCRIPT = "hull-privacy.py"
HOOK_MANIFEST = "hull-privacy.json"
HOOK_MODES = {HOOK_SCRIPT: 0o600, "pre-commit": 0o700, "pre-merge-commit": 0o700,
              "pre-push": 0o700, HOOK_MANIFEST: 0o600}
if os.name == "nt":
    # Windows chmod and stat expose the writable flag, not POSIX owner modes.
    HOOK_MODES = dict.fromkeys(HOOK_MODES, 0o666)
HOOK_CONFLICT = "Conflicting Git hook files. Review the installation or integrate the check manually."


class PrivacyError(Exception):
    """A failure described only by policy text and validated locations."""


class Entry(NamedTuple):
    mode: bytes
    oid: str


class Finding(NamedTuple):
    rule: str
    line: int
    value: str


class Git:
    def __init__(self, cwd=None):
        self.cwd = cwd
        self.env = dict(os.environ, GIT_NO_REPLACE_OBJECTS="1", GIT_NO_LAZY_FETCH="1",
                        GIT_TERMINAL_PROMPT="0", GIT_PROTOCOL_FROM_USER="0",
                        GIT_GRAFT_FILE=os.devnull, GIT_ALLOW_PROTOCOL="")

    def run(self, *args, allowed=(0,), error="Unable to inspect Git data.", data=None):
        try:
            result = subprocess.run(
                ["git", *args], cwd=self.cwd, env=self.env, stdout=subprocess.PIPE,
                stderr=subprocess.PIPE, stdin=subprocess.DEVNULL if data is None else None,
                input=data, check=False,
            )
        except OSError:
            raise PrivacyError(error) from None
        if result.returncode not in allowed:
            raise PrivacyError(error)
        return result

    def resolve(self, ref):
        error = "Expected an existing object ID or an unambiguous Git ref."
        if OBJECT_ID.fullmatch(ref):
            return ref
        if ref == "HEAD":
            matches = [self.run("rev-parse", "--verify", "HEAD", error=error).stdout.strip()]
        else:
            names = {ref} if ref.startswith("refs/") else {
                ref, f"refs/{ref}", f"refs/tags/{ref}", f"refs/heads/{ref}",
                f"refs/remotes/{ref}", f"refs/remotes/{ref}/HEAD",
            }
            refs = self.run("for-each-ref", "--format=%(refname) %(objectname)", error=error).stdout
            matches = []
            for entry in refs.splitlines():
                name, _, oid = entry.partition(b" ")
                if os.fsdecode(name) in names:
                    matches.append(oid)
        if len(matches) != 1:
            raise PrivacyError(error)
        return object_id(matches[0])

    def objects(self, oids):
        if not oids:
            return
        error = f"Cannot read required Git objects. {HISTORY_RECOVERY}"
        data = "\n".join(oids).encode("ascii") + b"\n"
        with BytesIO(self.run("cat-file", "--batch", data=data, error=error).stdout) as stream:
            for oid in oids:
                header = stream.readline().rstrip(b"\n").split(b" ")
                if len(header) != 3 or header[0] != oid.encode("ascii") or not header[2].isdigit():
                    raise PrivacyError(error)
                size = int(header[2])
                body = stream.read(size)
                if len(body) != size or stream.read(1) != b"\n":
                    raise PrivacyError(error)
                yield header[1], body

    def tree(self, commit):
        data = self.run("ls-tree", "-r", "-z", commit).stdout
        entries = {}
        for record in data.split(b"\0")[:-1]:
            metadata, _, path = record.partition(b"\t")
            mode, _, oid = metadata.split()
            entries[os.fsdecode(path)] = Entry(mode, object_id(oid))
        return entries

    def index(self):
        data = self.run("ls-files", "-z", "--stage").stdout
        entries = {}
        for record in data.split(b"\0")[:-1]:
            metadata, _, path = record.partition(b"\t")
            mode, oid, stage = metadata.split()
            if stage != b"0":
                raise PrivacyError("Cannot check an index with unresolved conflicts.")
            entries[os.fsdecode(path)] = Entry(mode, object_id(oid))
        return entries

    def renames(self, parent, commit):
        data = self.run("diff-tree", "-r", "-M", "--no-commit-id", "--name-status", "-z",
                        "--diff-filter=R", parent, commit).stdout
        fields = data.split(b"\0")[:-1]
        return {os.fsdecode(new): os.fsdecode(old)
                for _, old, new in zip(fields[::3], fields[1::3], fields[2::3])}

    def boundary(self, commit, boundaries):
        error = f"Cannot establish Git history. {HISTORY_RECOVERY}"
        if self.run("rev-parse", "--is-shallow-repository", error=error).stdout != b"false\n":
            raise PrivacyError(error)
        matches = []
        ordered = sorted(boundaries)
        query = ("\n".join(ordered) + "\n").encode("ascii")
        kinds = self.run("cat-file", "--batch-check=%(objectname) %(objecttype)",
                         data=query, error=error).stdout.splitlines()
        if len(kinds) != len(ordered):
            raise PrivacyError(error)
        for boundary, kind in zip(ordered, kinds):
            oid, _, object_type = kind.partition(b" ")
            if oid.decode("ascii", errors="replace") != boundary:
                raise PrivacyError(error)
            if object_type == b"missing":
                # Most boundaries belong to other repositories.
                continue
            if object_type != b"commit":
                raise PrivacyError(error)
            ancestor = self.run("merge-base", "--is-ancestor", boundary, commit,
                                allowed=(0, 1), error=error)
            if ancestor.returncode == 0:
                matches.append(boundary)
        if len(matches) != 1:
            raise PrivacyError(f"Expected exactly one public baseline. {HISTORY_RECOVERY}")
        return matches[0]


def report(error):
    print(f"Privacy check: {error}", file=sys.stderr)


def object_id(value):
    oid = value.decode("ascii", errors="replace")
    if not OBJECT_ID.fullmatch(oid):
        raise PrivacyError("Malformed Git object ID.")
    return oid


def headers(body, key):
    prefix = key + b" "
    return [line[len(prefix):] for line in body.partition(b"\n\n")[0].split(b"\n")
            if line.startswith(prefix)]


def identity_findings(role, values, oid=None):
    address = IDENTITY.fullmatch(values[0]) if len(values) == 1 else None
    if address and (NOREPLY.fullmatch(address[1]) or (role == "committer" and address[1] == WEBFLOW)):
        return []
    location = f" in object {oid[:12]}" if oid else ""
    return [f"Disallowed {role} identity{location}. Configure a GitHub user noreply address."]


def local_identities(git):
    findings = []
    for role in ("author", "committer"):
        result = git.run("var", f"GIT_{role.upper()}_IDENT", allowed=(0, 128))
        findings.extend(identity_findings(role, result.stdout.splitlines()))
    return findings


def document_path(path):
    name = PurePosixPath(path)
    return (
        name.suffix.lower() in TEXT_SUFFIXES
        or path.startswith("help/")
        or (path.startswith("openspec/") and name.suffix.lower() in {".yaml", ".yml", ".json"})
        or path in {"LICENSE", "release-smoke.json", "tests/test_launcher.py"}
    )


def normalized(value):
    # Links, JSON strings and Markdown examples can spell the same paths
    # differently. Normalize for matching, while keeping source line numbers.
    return re.sub(r"\\+", "/", unquote(html.unescape(value)))


def permitted_mailbox_like_token(value, match):
    address = match.group()
    local, domain = address.lower().rsplit("@", 1)
    if local in PLACEHOLDER_LOCAL_PARTS:
        return True
    if domain in {"example.com", "example.net", "example.org"}:
        return True
    if domain.endswith((".example", ".invalid", ".test")):
        return True
    if NOREPLY.fullmatch(address.encode("utf-8")) or address == WEBFLOW.decode("ascii"):
        return True
    before, after = value[:match.start()], value[match.end():]
    if address == "token@github.com" and before.endswith("https://") and after.startswith("/"):
        return True
    if address.startswith("git@"):
        if re.match(r":[\w~/]", after) or (before.endswith("ssh://") and after.startswith("/")):
            return True
    # Unit instances and scoped npm coordinates are recognized token by token.
    if SYSTEMD_INSTANCE.fullmatch(address):
        return True
    return bool(PACKAGE_VERSION.fullmatch(address) and re.search(r"@[\w.-]+/$", before))


def line_rules(value):
    value = normalized(value)
    for match in MAILBOX.finditer(value):
        if not permitted_mailbox_like_token(value, match):
            yield "personal mailbox"
    for match in PROFILE.finditer(value):
        profile = match[1].casefold().rstrip(".")
        if profile and profile not in SYNTHETIC_PROFILES:
            yield "personal profile path"
    if any(match[1].strip(".") for match in VOLUME.finditer(value)):
        yield "workstation volume path"


def safe_location(path):
    if SAFE_LOCATION.fullmatch(path) and not list(line_rules("/" + path)):
        return path
    return "file " + hashlib.sha256(os.fsencode(path)).hexdigest()[:12]


def document_findings(data, path):
    try:
        content = data.decode("utf-8")
    except UnicodeDecodeError:
        raise PrivacyError(f"Cannot read documentation at {safe_location(path)}.") from None
    if "\0" in content:
        raise PrivacyError(f"Cannot read documentation at {safe_location(path)}.")
    return [Finding(rule, line, value) for line, value in enumerate(content.splitlines(), 1)
            for rule in line_rules(value)]


def describe(finding, path, oid):
    source = f" in object {oid[:12]}" if oid else ""
    line = f":{finding.line}" if finding.line else ""
    return f"{finding.rule} at {safe_location(path)}{line}{source}."


def require_document(data, path):
    findings = document_findings(data, path)
    if findings:
        raise PrivacyError(describe(findings[0], path, None))


def repository_record(path):
    return any(path == record or path.startswith(record + "/") for record in REPOSITORY_RECORDS)


def require_payload_path(path):
    if "\\" in path or any(part in {"", ".", ".."} for part in path.split("/")):
        raise PrivacyError("Invalid path in release payload.")
    if repository_record(path):
        raise PrivacyError(f"Forbidden repository record at {safe_location(path)}.")
    for rule in line_rules("/" + path):
        raise PrivacyError(f"{rule} at {safe_location(path)}.")


def check_archive_members(members, read, stem):
    prefix = stem + "/"
    for name in members:
        if not name.startswith(prefix):
            raise PrivacyError("Invalid path in release archive.")
        path = name[len(prefix):]
        require_payload_path(path)
        if not document_path(path):
            continue
        try:
            data = read(name)
        except (OSError, EOFError, KeyError, TypeError, tarfile.TarError, zipfile.BadZipFile):
            raise PrivacyError(f"Cannot read archive documentation at {safe_location(path)}.") from None
        require_document(data, path)


class Documents:
    def __init__(self, git):
        self.git = git
        self.scanned = {}
        self.trees = {}

    def tree(self, commit):
        if commit not in self.trees:
            self.trees[commit] = self.git.tree(commit)
        return self.trees[commit]

    def scan(self, entries):
        pending = {}
        for path, entry in entries.items():
            if not document_path(path):
                continue
            if entry.mode not in {b"100644", b"100755", b"120000"}:
                raise PrivacyError(f"Cannot read documentation at {safe_location(path)}.")
            if entry.oid not in self.scanned:
                pending.setdefault(entry.oid, path)
        for (oid, path), (kind, body) in zip(pending.items(), self.git.objects(list(pending))):
            if kind != b"blob":
                raise PrivacyError(f"Cannot read documentation at {safe_location(path)}.")
            self.scanned[oid] = document_findings(body, path)

    def file_findings(self, path, entry):
        findings = [Finding(rule, 0, path) for rule in line_rules("/" + path)]
        if document_path(path):
            findings.extend(self.scanned[entry.oid])
        return findings

    def current(self, entries, oid=None):
        self.scan(entries)
        return [describe(finding, path, oid) for path, entry in entries.items()
                for finding in self.file_findings(path, entry)]

    def introduced(self, oid, parents):
        tree = self.tree(oid)
        prior = [(self.tree(parent), self.git.renames(parent, oid)) for parent in parents]
        changed = {path: entry for path, entry in tree.items()
                   if all(old.get(path) != entry for old, _ in prior)}
        self.scan(changed)
        findings = []
        for path, entry in changed.items():
            current = self.file_findings(path, entry)
            if not current:
                continue
            inherited = Counter()
            for old, renames in prior:
                old_path = renames.get(path, path)
                if old_path not in old:
                    continue
                self.scan({old_path: old[old_path]})
                previous = self.file_findings(old_path, old[old_path])
                inherited |= Counter((item.rule, item.value) for item in previous)
            for item in current:
                key = item.rule, item.value
                if inherited[key]:
                    inherited[key] -= 1
                else:
                    findings.append(describe(item, path, oid))
        return findings


class CandidateCheck:
    def __init__(self, git, boundaries=None):
        self.git = git
        self.boundaries = BOUNDARIES if boundaries is None else boundaries
        self.tags = {}
        self.commits = set()
        self.documents = Documents(git)
        self.tips = set()

    def peel(self, oid):
        findings = []
        while oid not in self.tags:
            kind, body = next(self.git.objects([oid]))
            if kind == b"commit":
                return oid, findings
            if kind != b"tag":
                raise PrivacyError("Expected a Git commit or an annotated tag pointing to a commit.")
            findings.extend(identity_findings("tagger", headers(body, b"tagger"), oid))
            targets = headers(body, b"object")
            if len(targets) != 1:
                raise PrivacyError("Malformed annotated tag target.")
            target = object_id(targets[0])
            self.tags[oid] = target
            oid = target
        # Tag objects are content addressed. A chain revisited across ref updates
        # has already had its tagger fields inspected.
        while oid in self.tags:
            oid = self.tags[oid]
        return oid, findings

    def check(self, ref):
        tip, findings = self.peel(self.git.resolve(ref))
        base = self.git.boundary(tip, self.boundaries)
        error = f"Cannot enumerate required Git commits. {HISTORY_RECOVERY}"
        self.git.run("rev-list", "--quiet", tip, error=error)
        revisions = self.git.run("rev-list", tip, f"^{base}", error=error).stdout.splitlines()
        commits = [oid for oid in map(object_id, revisions) if oid not in self.commits]
        for oid, (kind, body) in zip(commits, self.git.objects(commits)):
            if kind != b"commit":
                raise PrivacyError(error)
            for role in ("author", "committer"):
                findings.extend(identity_findings(role, headers(body, role.encode("ascii")), oid))
            parents = [object_id(value) for value in headers(body, b"parent")]
            findings.extend(self.documents.introduced(oid, parents))
            self.commits.add(oid)
        if tip not in self.tips:
            findings.extend(self.documents.current(self.documents.tree(tip), tip))
            self.tips.add(tip)
        return findings


def push_findings(git, updates):
    checker = CandidateCheck(git)
    findings = []
    for update in updates:
        fields = update.split()
        if len(fields) != 4:
            raise PrivacyError("Malformed Git pre-push input.")
        local = object_id(fields[1])
        object_id(fields[3])
        if local.strip("0"):
            findings.extend(checker.check(local))
    return findings


def ci_findings(git, event, ref, pull_head):
    checker = CandidateCheck(git)
    checkout = git.resolve("HEAD")
    if ref.startswith("refs/tags/"):
        tag = git.resolve(ref)
        commit, findings = checker.peel(tag)
        if commit != checkout:
            raise PrivacyError("Release tag does not point to the tested commit.")
        return findings + checker.check(tag)
    if event == "pull_request":
        if not OBJECT_ID.fullmatch(pull_head):
            raise PrivacyError("Missing or invalid pull request head object ID.")
        # GitHub can synthesize the checkout commit. Inspect its tested tree
        # and the full history actually proposed by the pull request.
        return checker.check(pull_head) + checker.documents.current(checker.documents.tree(checkout), checkout)
    return checker.check(checkout)


def other_owner(info):
    return hasattr(os, "getuid") and info.st_uid != os.getuid()


def snapshot(path):
    try:
        info = path.lstat()
    except FileNotFoundError:
        return None
    if not stat.S_ISREG(info.st_mode) or other_owner(info):
        raise PrivacyError(HOOK_CONFLICT)
    return path.read_bytes(), stat.S_IMODE(info.st_mode)


def fingerprints(files):
    return {name: {"sha256": hashlib.sha256(data).hexdigest(), "mode": mode}
            for name, (data, mode) in files.items() if name != HOOK_MANIFEST}


def hook_files():
    python = shlex.quote(Path(sys.executable).as_posix())
    files = {HOOK_SCRIPT: (Path(__file__).read_bytes(), HOOK_MODES[HOOK_SCRIPT])}
    for name in ("pre-commit", "pre-merge-commit", "pre-push"):
        command = (
            f'#!/bin/sh\nexec {python} -I -B "${{0%/*}}/{HOOK_SCRIPT}" hook {name}\n'
        ).encode("utf-8")
        files[name] = command, HOOK_MODES[name]
    contents = json.dumps({"version": 1, "files": fingerprints(files)}, sort_keys=True) + "\n"
    files[HOOK_MANIFEST] = contents.encode("ascii"), HOOK_MODES[HOOK_MANIFEST]
    return files


def manifest_files(existing):
    if existing is None:
        return {}
    data, mode = existing
    try:
        manifest = json.loads(data)
        files = manifest["files"]
        if (mode == HOOK_MODES[HOOK_MANIFEST] and manifest["version"] == 1
                and set(files) == set(HOOK_MODES) - {HOOK_MANIFEST}
                and all(re.fullmatch(r"[a-f0-9]{64}", details["sha256"])
                        and details["mode"] == HOOK_MODES[name] for name, details in files.items())):
            return files
    except (ValueError, KeyError, TypeError, AttributeError):
        pass
    raise PrivacyError(HOOK_CONFLICT)


def stage_hook_file(path, contents):
    data, mode = contents
    path.write_bytes(data)
    path.chmod(mode)


def update_hook_files(directory, changes, existing):
    """Prepare every file before changing a hook and restore files on error."""
    with tempfile.TemporaryDirectory(prefix=".hull-privacy-", dir=directory) as tmp:
        staging = Path(tmp)
        for name, contents in changes.items():
            if contents is not None:
                stage_hook_file(staging / name, contents)
            if existing[name] is not None:
                stage_hook_file(staging / f"{name}.old", existing[name])
        applied = []
        try:
            for name, contents in changes.items():
                target = directory / name
                if snapshot(target) != existing[name]:
                    raise PrivacyError(HOOK_CONFLICT)
                if contents is None:
                    target.unlink()
                else:
                    os.replace(staging / name, target)
                applied.append(name)
        except (OSError, PrivacyError):
            for name in reversed(applied):
                target = directory / name
                if snapshot(target) != changes[name]:
                    continue
                if existing[name] is None:
                    target.unlink()
                else:
                    os.replace(staging / f"{name}.old", target)
            raise


def apply_hook_operation(directory, operation):
    existing = {name: snapshot(directory / name) for name in HOOK_MODES}
    owned = manifest_files(existing[HOOK_MANIFEST])
    recorded = fingerprints({name: data for name, data in existing.items() if data is not None})
    conflicts = {name for name, details in recorded.items() if owned.get(name) != details}
    if operation == "remove":
        removable = [name for name in reversed(recorded) if name not in conflicts]
        if existing[HOOK_MANIFEST] is not None:
            removable.append(HOOK_MANIFEST)
        if removable:
            update_hook_files(directory, dict.fromkeys(removable), existing)
        print("Managed Git hooks removed." if removable else "No managed Git hooks to remove.")
        return ["Conflicting hook files were preserved."] if conflicts else []

    desired = hook_files()
    if conflicts:
        return [HOOK_CONFLICT]
    if operation == "status":
        if not owned:
            return ["Managed Git hooks are missing."]
        if existing != desired:
            return ["Managed Git hooks are stale. Run hooks install from the reviewed checkout."]
        print("Managed Git hooks are current.")
        return []
    changes = {name: contents for name, contents in desired.items() if contents != existing[name]}
    if changes:
        directory.mkdir(mode=0o700, exist_ok=True)
        update_hook_files(directory, changes, existing)
    print("Managed Git hooks are installed.")
    return []


def manage_hooks(git, operation):
    custom = git.run("config", "--get-all", "core.hooksPath", allowed=(0, 1))
    if custom.returncode == 0:
        raise PrivacyError("Custom Git hook path. Integrate the checks with the existing hooks.")
    raw = git.run("rev-parse", "--path-format=absolute", "--git-common-dir").stdout
    common = Path(os.fsdecode(raw.removesuffix(b"\n")))
    directory = common / "hooks"
    try:
        for path in (common, directory):
            if path == directory and not path.exists() and not path.is_symlink():
                continue
            info = path.lstat()
            if not stat.S_ISDIR(info.st_mode) or other_owner(info):
                raise PrivacyError(HOOK_CONFLICT)
        if operation == "status":
            return apply_hook_operation(directory, operation)
        lock = common / ".hull-privacy.lock"
        lock.mkdir(mode=0o700)
        try:
            return apply_hook_operation(directory, operation)
        finally:
            lock.rmdir()
    except OSError:
        raise PrivacyError("Unable to manage Git hooks. Check permissions and concurrent operations.") from None


class Parser(argparse.ArgumentParser):
    def error(self, message):
        raise PrivacyError("Invalid command or arguments. See --help.")


def main(argv=None):
    parser = Parser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("identity", help="Check the effective local author and committer")
    commands.add_parser("staged", help="Check the staged Git index")
    commands.add_parser("ci", help="Check the tested tree and proposed GitHub event refs")
    check = commands.add_parser("check", help="Check candidate Git objects")
    check.add_argument("--ref", required=True)
    hooks = commands.add_parser("hooks", help="Manage local Git hook copies")
    hooks.add_argument("operation", choices=("install", "status", "remove"))
    hook = commands.add_parser("hook", help="Run an installed Git hook check")
    hook.add_argument("event", choices=("pre-commit", "pre-merge-commit", "pre-push"))
    try:
        args = parser.parse_args(argv)
        git = Git()
        if args.command == "identity":
            findings = local_identities(git)
        elif args.command == "staged":
            findings = Documents(git).current(git.index())
        elif args.command == "ci":
            findings = ci_findings(git, os.environ.get("GITHUB_EVENT_NAME", ""),
                                   os.environ.get("GITHUB_REF", ""), os.environ.get("HULL_PRIVACY_PR_HEAD", ""))
        elif args.command == "hooks":
            findings = manage_hooks(git, args.operation)
        elif args.command == "hook":
            if args.event == "pre-push":
                findings = push_findings(git, sys.stdin.buffer)
            else:
                findings = local_identities(git) + Documents(git).current(git.index())
        else:
            findings = CandidateCheck(git).check(args.ref)
    except PrivacyError as error:
        report(error)
        return 2
    for finding in findings:
        report(finding)
    return int(bool(findings))


if __name__ == "__main__":
    sys.exit(main())
