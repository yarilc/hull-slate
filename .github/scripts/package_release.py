#!/usr/bin/env python3
"""Validate release metadata and package deterministic Hull release archives.

This script is shared across all Hull repositories via .github/ and derives
all product names and file lists dynamically from agent/profile.json and
setup/common.py --manifest.
"""
import argparse
import gzip
import hashlib
import io
import json
import os
from pathlib import Path
import re
import stat
import subprocess
import sys
import tarfile
import time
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


def collect_release_files(root):
    """Collect and validate the sorted relative paths to include in release archives."""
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

    ordered = sorted(files)
    for rel in ordered:
        if rel.startswith(FORBIDDEN_PREFIXES):
            raise PackagingError(f'forbidden path in release payload: {rel}')
        full = root / rel
        if not full.is_file():
            raise PackagingError(f'missing release payload file: {rel}')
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


def package_release(root, output_dir, *, tag=None, source_date_epoch=None):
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
    zip_time = time.gmtime(epoch)[:6]
    stem = f'{name}-v{version}'
    output_dir.mkdir(parents=True, exist_ok=True)
    tar_path = output_dir / f'{stem}.tar.gz'
    zip_path = output_dir / f'{stem}.zip'

    with tar_path.open('wb') as raw_out:
        with gzip.GzipFile(filename='', mode='wb', fileobj=raw_out, mtime=0) as gz_out:
            with tarfile.open(fileobj=gz_out, mode='w', format=tarfile.PAX_FORMAT) as tar:
                for rel in files:
                    src = root / rel
                    data = src.read_bytes()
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
            data = src.read_bytes()
            info = zipfile.ZipInfo(filename=f'{stem}/{rel}', date_time=zip_time)
            info.create_system = 3
            info.external_attr = (stat.S_IFREG | _file_mode(src, rel)) << 16
            zf.writestr(info, data)

    checksums_path = output_dir / 'SHA256SUMS'
    lines = []
    for artifact in sorted((tar_path, zip_path), key=lambda p: p.name):
        lines.append(f'{_sha256_file(artifact)}  {artifact.name}\n')
    checksums_path.write_text(''.join(lines), encoding='utf-8')
    return {
        'name': name,
        'version': version,
        'tarball': tar_path,
        'zipfile': zip_path,
        'checksums': checksums_path,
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
            result = package_release(root, args.output_dir, tag=args.tag)
            print(f"Packaged {result['tarball'].name} and {result['zipfile'].name}")
            return 0
        parser.print_help(sys.stderr)
        return 2
    except PackagingError as error:
        print(f'package_release: {error}', file=sys.stderr)
        return 1


if __name__ == '__main__':
    sys.exit(main())
