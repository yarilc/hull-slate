#!/usr/bin/env python3
"""Validate release metadata and package deterministic Hull release archives.

This script is shared across all Hull repositories via .github/ and derives
all product names and file lists dynamically from agent/profile.json and
setup/common.py --manifest.
"""
import argparse
import gzip
import hashlib
import html
import io
import json
import os
from pathlib import Path
import posixpath
import re
import stat
import subprocess
import sys
import tempfile
import tarfile
import time
from urllib.parse import quote, unquote, urlsplit, urlunsplit
import zipfile

VERSION_RE = re.compile(r'^[0-9]+\.[0-9]+\.[0-9]+([+-][A-Za-z0-9.-]+)?$')
TAG_RE = re.compile(r'^v([0-9]+\.[0-9]+\.[0-9]+(?:[+-][A-Za-z0-9.-]+)?)$')
WIN_PS1_RE = re.compile(r'^[a-z][a-z0-9-]*\.ps1$')
ARG_VERSION_RE = re.compile(r'^ARG\s+([A-Z0-9_]+_VERSION)=([^\s]+)$')
FORBIDDEN_PREFIXES = ('tests/', 'openspec/', 'tools/', '.github/', 'docs/templates/')
USER_DOCS = (
    'docs/linux.md',
    'docs/macos.md',
    'docs/windows.md',
    'docs/toolchains.md',
    'docs/mirrors.md',
    'docs/security.md',
    'docs/setup.md',
    'docs/network-contract.md',
    'docs/providers.md',
)
SOURCE_DOCS = {
    'docs/launcher-contract.md',
    'docs/launcher-test-map.md',
    'docs/propagation.md',
    'docs/validation.md',
    'network/README.md',
}
SOURCE_SPIKE = re.compile(r'docs/[^/]+-spike\.md')
GITHUB_REMOTE = re.compile(r'(?:https://github\.com/|git@github\.com:|ssh://git@github\.com/)([^?#]+)')
GITHUB_REPOSITORY = re.compile(r'[A-Za-z0-9][A-Za-z0-9_.-]*/[A-Za-z0-9][A-Za-z0-9_.-]*')
GIT_COMMIT = re.compile(r'[a-f0-9]{40}')
MARKDOWN_ESCAPE = re.compile(r'\\([\x21-\x2f\x3a-\x40\x5b-\x60\x7b-\x7e])')
FENCE = re.compile(r'^ {0,3}([~]{3,}|[\x60]{3,})(.*)$')
HEADING = re.compile(r'^ {0,3}#{1,6}(?:[ \t]+(.*)|$)', re.MULTILINE)
# Recognize the inline syntax used in the guides. Consume code spans first
# so Markdown examples inside them are not treated as navigable links.
MARKDOWN_TOKEN = re.compile(
    r'(?<![\\\x60])(?P<ticks>\x60+)(?!\x60)(?:(?!\n[ \t]*\n).)*?(?<!\x60)(?P=ticks)(?!\x60)'
    r'|(?<!\\)!?\[(?P<label>(?:\\[^\n]|[^\[\]\\\n]|\[[^\[\]\n]*\])*)\]\([ \t]*'
    r'(?:<(?P<angle>[^<>\n]*)>|(?P<bare>(?:\\[^\n]|[^ \t\n()\\]|\((?:\\[^\n]|[^()\n\\])*\))*))'
    r'''(?:[ \t]+(?:"(?:\\[^\n]|[^"\\\n])*"|'(?:\\[^\n]|[^'\\\n])*'|\([^)\n]*\)))?[ \t]*\)''',
    re.DOTALL,
)
DEFAULT_EPOCH = 1700000000


class PackagingError(Exception):
    """Raised when release metadata or archive inputs fail validation."""


def read_text_lf(path):
    """Read a required UTF-8 file and refuse missing files or CR bytes."""
    if not path.is_file():
        raise PackagingError(f'missing required file: {path}')
    raw = path.read_bytes()
    if b'\r' in raw:
        raise PackagingError(f'CRLF line endings found in {path}; use LF')
    try:
        return raw.decode('utf-8')
    except UnicodeDecodeError as error:
        raise PackagingError(f'invalid UTF-8 in {path}: {error}') from None


def read_version(root):
    """Return the validated semantic version string from root/VERSION."""
    text = read_text_lf(root / 'VERSION')
    version = text[:-1] if text.endswith('\n') else text
    if not version or '\n' in version or not VERSION_RE.fullmatch(version):
        raise PackagingError('VERSION must contain a single semantic version line (X.Y.Z)')
    return version


def read_profile_name(root):
    """Return the product name from agent/profile.json."""
    profile_path = root / 'agent/profile.json'
    try:
        data = json.loads(read_text_lf(profile_path))
    except json.JSONDecodeError as error:
        raise PackagingError(f'invalid JSON in {profile_path}: {error}') from None
    name = data.get('name', '')
    if not isinstance(name, str) or not re.fullmatch(r'[a-z][a-z0-9-]*', name):
        raise PackagingError(f'invalid product name in {profile_path}')
    return name


def extract_changelog_section(root, version):
    """Extract the CHANGELOG.md section body for the given version."""
    text = read_text_lf(root / 'CHANGELOG.md')
    header_re = re.compile(rf'^## \[{re.escape(version)}\](?:\s+-\s+.*)?$')
    next_re = re.compile(r'^## \[')
    lines = text.splitlines()
    start = None
    for idx, line in enumerate(lines):
        if header_re.fullmatch(line.strip()):
            start = idx + 1
            break
    if start is None:
        raise PackagingError(f'CHANGELOG.md is missing a "## [{version}]" section')
    body = []
    for line in lines[start:]:
        if next_re.match(line):
            break
        body.append(line)
    while body and not body[0].strip():
        body.pop(0)
    while body and not body[-1].strip():
        body.pop()
    if not body:
        raise PackagingError(f'CHANGELOG.md section "## [{version}]" is empty')
    return '\n'.join(body) + '\n'


def pinned_components_markdown(root):
    """Return a concise Markdown summary of pinned Containerfile/.version inputs."""
    items = []
    containerfile = root / 'Containerfile'
    if containerfile.is_file():
        for line in read_text_lf(containerfile).splitlines():
            stripped = line.strip()
            if stripped.startswith('FROM '):
                items.append(f'- Base image: `{stripped[5:].strip()}`')
            else:
                match = ARG_VERSION_RE.fullmatch(stripped)
                if match:
                    items.append(f'- `{match.group(1)}`: `{match.group(2)}`')
    dot_version = root / '.version'
    if dot_version.is_file():
        cli_ver = read_text_lf(dot_version).strip()
        if cli_ver:
            items.append(f'- Harness CLI (`.version`): `{cli_ver}`')
    if not items:
        return ''
    return '\n### Pinned runtime components\n\n' + '\n'.join(items) + '\n'


def build_release_notes(root, version):
    """Build GitHub Release Markdown notes from CHANGELOG.md and pinned components."""
    section = extract_changelog_section(root, version)
    pins = pinned_components_markdown(root)
    return section + pins


def markdown_without_fences(markdown):
    """Mask fenced examples while retaining offsets into the original document."""
    lines = []
    fence = ''
    for line in markdown.splitlines(keepends=True):
        body = line.rstrip('\n')
        marker = FENCE.match(body)
        if fence:
            if marker and marker[1].startswith(fence) and not marker[2].strip():
                fence = ''
        elif marker:
            fence = marker[1]
        else:
            lines.append(line)
            continue
        lines.append(' ' * len(body) + line[len(body):])
    return ''.join(lines)


def local_links(document, markdown):
    """Yield the spans and normalized targets of inline local Markdown links."""
    for match in MARKDOWN_TOKEN.finditer(markdown_without_fences(markdown)):
        if match['ticks']:
            continue
        group = 'angle' if match['angle'] is not None else 'bare'
        destination = match[group]
        try:
            parts = urlsplit(html.unescape(MARKDOWN_ESCAPE.sub(r'\1', destination)))
            if parts.scheme or parts.netloc:
                continue
            path = unquote(parts.path, errors='strict')
        except ValueError as error:
            raise PackagingError(f'{document}: invalid link {destination!r}: {error}') from None
        if not path:
            target = document
        else:
            target = posixpath.normpath(posixpath.join(posixpath.dirname(document), path))
        if target == '..' or target.startswith(('../', '/')):
            raise PackagingError(f'{document}: link {destination!r} escapes the archive root')
        if '\\' in path or re.search(r'[\x00-\x1f\x7f]', path):
            raise PackagingError(f'{document}: link {destination!r} has an invalid archive path')
        yield match.span(group), destination, parts, target


def markdown_headings(markdown):
    """Return unique anchors for the ATX headings used in the release guides."""
    anchors = set()
    for match in HEADING.finditer(markdown_without_fences(markdown)):
        title = re.sub(r'[ \t]+#+[ \t]*$', '', (match[1] or '').strip())
        title = MARKDOWN_TOKEN.sub(lambda token: token['label'] if token['label'] is not None else token[0], title)
        title = html.unescape(re.sub(r'</?[A-Za-z][^>]*>', '', title))
        slug = re.sub(r'[^\w \t-]', '', title.lower()).replace(' ', '-').replace('\t', '-')
        anchor = slug
        suffix = 1
        while anchor in anchors:
            anchor = f'{slug}-{suffix}'
            suffix += 1
        anchors.add(anchor)
    return anchors


def repository_only(path):
    return (path in SOURCE_DOCS or SOURCE_SPIKE.fullmatch(path) is not None
            or path == 'openspec' or path.startswith('openspec/'))


def git_output(root, *args):
    """Read local Git metadata without contacting the source repository."""
    try:
        result = subprocess.run(['git', *args], cwd=root, capture_output=True, encoding='utf-8',
                                env={**os.environ, 'GIT_ALLOW_PROTOCOL': ''})
    except FileNotFoundError:
        return None
    return result.stdout.rstrip('\n') if result.returncode == 0 else None


class SourceLinks:
    """Resolve repository-only targets against the source commit or an identified export."""

    def __init__(self, root, repository, revision):
        toplevel = git_output(root, 'rev-parse', '--show-toplevel')
        self.checkout = bool(toplevel and Path(toplevel).resolve() == root)
        head = git_output(root, 'rev-parse', 'HEAD') if self.checkout else None
        self.root = root
        self.revision = revision or head
        self.repository = repository
        workspace = os.environ.get('GITHUB_WORKSPACE')
        if not self.repository and workspace and Path(workspace).resolve() == root:
            self.repository = os.environ.get('GITHUB_REPOSITORY')
        if not self.repository and self.checkout:
            origin = GITHUB_REMOTE.fullmatch(git_output(root, 'remote', 'get-url', 'origin') or '')
            if origin:
                self.repository = origin[1].rstrip('/').removesuffix('.git')
        if not GITHUB_REPOSITORY.fullmatch(self.repository or ''):
            raise PackagingError('a GitHub source repository is required (use --source-repository OWNER/REPO)')
        if not GIT_COMMIT.fullmatch(self.revision or ''):
            raise PackagingError('a full source commit ID is required (use --source-revision COMMIT)')
        if self.checkout and self.revision != head:
            raise PackagingError('the source revision must match the checkout HEAD')
        self.targets = {}
        self.headings = {}

    def url(self, parts, target):
        path = self.root / target
        if target not in self.targets:
            if self.checkout:
                kind = git_output(self.root, 'cat-file', '-t', f'{self.revision}:{target}')
            elif path.resolve().is_relative_to(self.root):
                kind = 'tree' if path.is_dir() else 'blob' if path.is_file() else None
            else:
                kind = None
            if kind not in ('blob', 'tree'):
                raise PackagingError(f'target is missing at source revision {self.revision}')
            self.targets[target] = kind
        kind = self.targets[target]
        if parts.path.endswith('/') and kind != 'tree':
            raise PackagingError('a trailing slash requires a directory target')
        if parts.fragment and kind == 'blob' and target.endswith('.md'):
            if target not in self.headings:
                if self.checkout:
                    markdown = git_output(self.root, 'show', f'{self.revision}:{target}')
                    if markdown is None:
                        raise PackagingError(f'cannot read target at source revision {self.revision}')
                else:
                    markdown = read_text_lf(path)
                self.headings[target] = markdown_headings(markdown)
            if unquote(parts.fragment) not in self.headings[target]:
                raise PackagingError(f'heading is missing at source revision {self.revision}')
        return urlunsplit(('https', 'github.com',
                           f'/{self.repository}/{kind}/{self.revision}/{quote(target)}',
                           parts.query, parts.fragment))


def render_documentation(root, files, source_repository, source_revision):
    """Convert repository-only links in the archive copy of each Markdown file."""
    source = None
    documents = {}
    payload = set(files)
    for document in files:
        if not document.endswith('.md'):
            continue
        markdown = read_text_lf(root / document)
        chunks = []
        cursor = 0
        for (start, end), destination, parts, target in local_links(document, markdown):
            if target in payload or not repository_only(target):
                continue
            try:
                if source is None:
                    source = SourceLinks(root, source_repository, source_revision)
                url = source.url(parts, target)
            except PackagingError as error:
                raise PackagingError(f'{document}: link {destination!r}: {error}') from None
            chunks.extend((markdown[cursor:start], url))
            cursor = end
        chunks.append(markdown[cursor:])
        documents[document] = ''.join(chunks).encode('utf-8')
    return documents


def collect_release_files(root):
    """Collect and validate the sorted relative paths to include in release archives."""
    root = Path(root).resolve()
    name = read_profile_name(root)
    result = subprocess.run(
        [sys.executable, '-I', '-B', 'setup/common.py', '--manifest'],
        cwd=root,
        capture_output=True,
        check=False,
    )
    if result.returncode != 0:
        err = result.stderr.decode('utf-8', errors='replace').strip()
        raise PackagingError(f'setup/common.py --manifest failed: {err}')
    files = {item.decode('utf-8') for item in result.stdout.split(b'\0') if item}
    files.add(f'{name}.ps1')
    win_dir = root / 'launcher/windows'
    if win_dir.is_dir():
        for path in sorted(win_dir.iterdir()):
            if path.is_file() and WIN_PS1_RE.fullmatch(path.name):
                files.add(f'launcher/windows/{path.name}')
    for meta in ('LICENSE', 'README.md', 'CHANGELOG.md', 'VERSION'):
        files.add(meta)
    for doc in USER_DOCS:
        if (root / doc).is_file():
            files.add(doc)
    for _, destination, _, target in local_links('README.md', read_text_lf(root / 'README.md')):
        if posixpath.dirname(target) == 'docs' and target.endswith('.md') and not repository_only(target):
            guide = root / target
            if not guide.is_file() or not guide.resolve().is_relative_to(root):
                raise PackagingError(f'README.md: link {destination!r} has no guide in the checkout')
            files.add(target)

    ordered = sorted(files)
    for rel in ordered:
        if rel.startswith(FORBIDDEN_PREFIXES):
            raise PackagingError(f'forbidden path in release payload: {rel}')
        full = root / rel
        if not full.is_file():
            raise PackagingError(f'missing release payload file: {rel}')
        if rel.endswith('.md') and not full.resolve().is_relative_to(root):
            raise PackagingError(f'document resolves outside the checkout: {rel}')
        raw = full.read_bytes()
        if b'\0' not in raw and b'\r' in raw:
            raise PackagingError(f'CRLF line endings found in release file: {rel}')
    return name, ordered


def _file_mode(path, rel):
    if rel.endswith('.sh') or (path.stat().st_mode & 0o111):
        return 0o755
    return 0o644


def _sha256_file(path):
    digest = hashlib.sha256()
    with path.open('rb') as handle:
        for chunk in iter(lambda: handle.read(65536), b''):
            digest.update(chunk)
    return digest.hexdigest()


def check_archive_documents(archive, members, read, stem, files):
    """Validate path and heading targets against the members of this archive."""
    prefix = stem + '/'
    if sorted(members) != [prefix + path for path in files]:
        raise PackagingError(f'{archive}: archive members differ from the release payload')
    directories = {'.'}
    documents = {}
    for member in files:
        parent = posixpath.dirname(member)
        while parent and parent not in directories:
            directories.add(parent)
            parent = posixpath.dirname(parent)
        if member.endswith('.md'):
            documents[member] = read(prefix + member).decode('utf-8')
    paths = set(files)
    headings = {}
    for document, markdown in documents.items():
        for _, destination, parts, target in local_links(document, markdown):
            if target not in directories and (target not in paths or parts.path.endswith('/')):
                raise PackagingError(f'{archive}: {document}: link {destination!r} has no archive target')
            if parts.fragment and target in documents:
                if target not in headings:
                    headings[target] = markdown_headings(documents[target])
                if unquote(parts.fragment) not in headings[target]:
                    raise PackagingError(f'{archive}: {document}: link {destination!r} has no archive heading')
    return documents


def write_archives(root, output_dir, stem, files, documents, epoch):
    """Write both formats using the same prepared documentation."""
    zip_time = time.gmtime(epoch)[:6]
    tar_path = output_dir / f'{stem}.tar.gz'
    zip_path = output_dir / f'{stem}.zip'

    with tar_path.open('wb') as raw_out:
        with gzip.GzipFile(filename='', mode='wb', fileobj=raw_out, mtime=0) as gz_out:
            with tarfile.open(fileobj=gz_out, mode='w', format=tarfile.PAX_FORMAT) as tar:
                for rel in files:
                    src = root / rel
                    data = documents[rel] if rel in documents else src.read_bytes()
                    info = tarfile.TarInfo(name=f'{stem}/{rel}')
                    info.size = len(data)
                    info.mode = _file_mode(src, rel)
                    info.mtime = epoch
                    info.uid = 0
                    info.gid = 0
                    info.uname = ''
                    info.gname = ''
                    tar.addfile(info, io.BytesIO(data))

    with zipfile.ZipFile(zip_path, 'w', compression=zipfile.ZIP_DEFLATED) as zf:
        for rel in files:
            src = root / rel
            data = documents[rel] if rel in documents else src.read_bytes()
            info = zipfile.ZipInfo(filename=f'{stem}/{rel}', date_time=zip_time)
            info.create_system = 3
            info.external_attr = (stat.S_IFREG | _file_mode(src, rel)) << 16
            zf.writestr(info, data)

    with tarfile.open(tar_path, 'r:gz') as tar:
        def read_member(name):
            with tar.extractfile(name) as item:
                return item.read()

        tar_documents = check_archive_documents(tar_path.name, tar.getnames(), read_member, stem, files)
    with zipfile.ZipFile(zip_path) as zf:
        zip_documents = check_archive_documents(zip_path.name, zf.namelist(), zf.read, stem, files)
    if tar_documents != zip_documents:
        raise PackagingError('documentation differs between the tar and ZIP archives')
    return tar_path, zip_path


def package_release(root, output_dir, *, tag=None, source_date_epoch=None, source_repository=None,
                    source_revision=None):
    """Create deterministic .tar.gz, .zip, and SHA256SUMS in output_dir."""
    root = Path(root).resolve()
    output_dir = Path(output_dir).resolve()
    version = read_version(root)
    if tag is not None:
        match = TAG_RE.fullmatch(tag)
        if not match:
            raise PackagingError(f'invalid release tag {tag!r}; expected v<X.Y.Z>')
        if match.group(1) != version:
            raise PackagingError(f'tag {tag} does not match VERSION {version}')
        extract_changelog_section(root, version)

    name, files = collect_release_files(root)
    epoch_raw = source_date_epoch if source_date_epoch is not None else os.environ.get('SOURCE_DATE_EPOCH')
    epoch = int(epoch_raw) if epoch_raw is not None else DEFAULT_EPOCH
    stem = f'{name}-v{version}'
    documents = render_documentation(root, files, source_repository, source_revision)
    output_dir.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix='.package-', dir=output_dir) as temporary:
        staging = Path(temporary)
        tar_path, zip_path = write_archives(root, staging, stem, files, documents, epoch)
        checksums = staging / 'SHA256SUMS'
        lines = [f'{_sha256_file(artifact)}  {artifact.name}\n' for artifact in (tar_path, zip_path)]
        checksums.write_text(''.join(lines), encoding='utf-8')
        for artifact in (tar_path, zip_path, checksums):
            artifact.replace(output_dir / artifact.name)
    return {
        'name': name,
        'version': version,
        'tarball': output_dir / tar_path.name,
        'zipfile': output_dir / zip_path.name,
        'checksums': output_dir / checksums.name,
    }


def main(argv=None):
    parser = argparse.ArgumentParser(description='Validate and package Hull release archives.')
    parser.add_argument('--root', default=str(Path(__file__).resolve().parents[2]),
                        help='repository root directory')
    parser.add_argument('--check-version', action='store_true',
                        help='validate VERSION and product profile name')
    parser.add_argument('--check-tag', metavar='TAG',
                        help='validate that TAG equals v<VERSION> and CHANGELOG.md has a section for it')
    parser.add_argument('--extract-notes', metavar='VERSION',
                        help='print release notes for VERSION extracted from CHANGELOG.md')
    parser.add_argument('--output-dir', metavar='DIR',
                        help='build deterministic release archives and SHA256SUMS in DIR')
    parser.add_argument('--tag', metavar='TAG',
                        help='optional release tag to cross-check during --output-dir packaging')
    parser.add_argument('--source-repository', metavar='OWNER/REPO',
                        help='GitHub source repository for documentation links')
    parser.add_argument('--source-revision', metavar='COMMIT',
                        help='full source commit for documentation links in an exported checkout')
    args = parser.parse_args(argv)
    root = Path(args.root).resolve()

    try:
        if args.check_version:
            name = read_profile_name(root)
            version = read_version(root)
            print(f'{name} {version}')
            return 0
        if args.check_tag:
            version = read_version(root)
            match = TAG_RE.fullmatch(args.check_tag)
            if not match or match.group(1) != version:
                raise PackagingError(f'tag {args.check_tag!r} does not match VERSION {version!r}')
            extract_changelog_section(root, version)
            print(f'{read_profile_name(root)} {args.check_tag}')
            return 0
        if args.extract_notes:
            sys.stdout.write(build_release_notes(root, args.extract_notes))
            return 0
        if args.output_dir:
            result = package_release(root, args.output_dir, tag=args.tag, source_repository=args.source_repository,
                                     source_revision=args.source_revision)
            print(f"Packaged {result['tarball'].name} and {result['zipfile'].name}")
            return 0
        parser.print_help(sys.stderr)
        return 2
    except PackagingError as error:
        print(f'package_release: {error}', file=sys.stderr)
        return 1


if __name__ == '__main__':
    sys.exit(main())
