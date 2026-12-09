"""Shared unit tests for deterministic GitHub release packaging."""
import hashlib
import importlib.util
from pathlib import Path
import shutil
import subprocess
import sys
import tarfile
import tempfile
import unittest
import zipfile

sys.path.insert(0, str(Path(__file__).resolve().parent))
from sandbox_profile import PROFILE, ROOT, test_setting  # noqa: E402

REPO_ROOT = Path(__file__).resolve().parents[1]
PACKAGER_PATH = REPO_ROOT / '.github/scripts/package_release.py'


def load_packager():
    spec = importlib.util.spec_from_file_location('hull_package_release', PACKAGER_PATH)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


packager = load_packager()


def build_synthetic_repo(base, *, extra_files=None):
    """Create a self-contained synthetic checkout from the shared fixture root."""
    repo = base / 'repo'
    for sub in ('network', 'setup', 'launcher', 'agent', 'help', 'tests'):
        shutil.copytree(ROOT / sub, repo / sub, ignore=shutil.ignore_patterns('__pycache__', 'bin'))
    for top in ('Containerfile', '.containerignore'):
        if (ROOT / top).is_file():
            shutil.copyfile(ROOT / top, repo / top)
    shutil.copyfile(ROOT / PROFILE.wrapper, repo / PROFILE.wrapper)
    (repo / PROFILE.wrapper).chmod(0o755)
    (repo / f'{PROFILE.name}.ps1').write_text('# synthetic ps1\n', encoding='utf-8')
    (repo / 'VERSION').write_text('1.0.0\n', encoding='utf-8')
    (repo / 'LICENSE').write_text('MIT License\n', encoding='utf-8')
    (repo / 'README.md').write_text(f'# {PROFILE.name}\n', encoding='utf-8')
    (repo / 'CHANGELOG.md').write_text(
        '# Changelog\n\n## [1.0.0] - 2026-12-07\n\n### Added\n\n- Initial 1.0.0 release.\n',
        encoding='utf-8',
    )
    (repo / 'docs/templates').mkdir(parents=True)
    (repo / 'docs/templates/README.md.tmpl').write_text('# template\n', encoding='utf-8')
    (repo / 'docs/linux.md').write_text('# Linux guide\n', encoding='utf-8')
    (repo / 'openspec/specs').mkdir(parents=True)
    (repo / 'openspec/specs/sample.md').write_text('# spec\n', encoding='utf-8')
    (repo / 'tools').mkdir()
    (repo / 'tools/helper.py').write_text('# tool\n', encoding='utf-8')
    (repo / '.github/workflows').mkdir(parents=True)
    (repo / '.github/workflows/ci.yml').write_text('name: CI\n', encoding='utf-8')
    for rel, content in (extra_files or {}).items():
        target = repo / rel
        target.parent.mkdir(parents=True, exist_ok=True)
        if isinstance(content, bytes):
            target.write_bytes(content)
        else:
            target.write_text(content, encoding='utf-8')
    return repo


class ReleasePackagingTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(prefix='hull-pkg-', dir=test_setting('TEST_TMPDIR'))
        self.addCleanup(self.tmp.cleanup)
        self.base = Path(self.tmp.name)

    def test_archives_are_deterministic_lf_clean_and_filtered(self):
        repo = build_synthetic_repo(self.base)
        out1 = self.base / 'out1'
        out2 = self.base / 'out2'
        res1 = packager.package_release(repo, out1, tag='v1.0.0', source_date_epoch=1700000123)
        res2 = packager.package_release(repo, out2, tag='v1.0.0', source_date_epoch=1700000123)

        self.assertEqual(res1['tarball'].read_bytes(), res2['tarball'].read_bytes())
        self.assertEqual(res1['zipfile'].read_bytes(), res2['zipfile'].read_bytes())
        self.assertEqual(res1['checksums'].read_bytes(), res2['checksums'].read_bytes())

        prefix = f'{PROFILE.name}-v1.0.0/'
        with tarfile.open(res1['tarball'], 'r:gz') as tar:
            members = tar.getmembers()
            names = [m.name for m in members]
            for required in (
                'VERSION',
                PROFILE.wrapper,
                f'{PROFILE.name}.ps1',
                'launcher/core.sh',
                'launcher/windows/core.ps1',
                'setup/common.py',
                'LICENSE',
                'README.md',
                'CHANGELOG.md',
                'docs/linux.md',
            ):
                self.assertIn(prefix + required, names)
            for forbidden in ('tests/', 'openspec/', 'tools/', '.github/', 'docs/templates/'):
                self.assertFalse(any(n.startswith(prefix + forbidden) for n in names), forbidden)
            for member in members:
                if member.name.endswith('.sh'):
                    self.assertEqual(member.mode & 0o777, 0o755, member.name)
                raw = tar.extractfile(member).read()
                if b'\0' not in raw:
                    self.assertNotIn(b'\r', raw, member.name)

        with zipfile.ZipFile(res1['zipfile'], 'r') as zf:
            znames = zf.namelist()
            self.assertEqual(sorted(names), sorted(znames))
            for info in zf.infolist():
                raw = zf.read(info.filename)
                if b'\0' not in raw:
                    self.assertNotIn(b'\r', raw, info.filename)
                if info.filename.endswith('.sh'):
                    perm = (info.external_attr >> 16) & 0o777
                    self.assertEqual(perm, 0o755, info.filename)

        lines = res1['checksums'].read_text(encoding='utf-8').splitlines()
        self.assertEqual(len(lines), 2)
        for line in lines:
            digest, fname = line.split('  ', 1)
            self.assertEqual(digest, hashlib.sha256((out1 / fname).read_bytes()).hexdigest())

    def test_extract_notes_and_pinned_components(self):
        repo = build_synthetic_repo(self.base, extra_files={'.version': '9.9.9\n'})
        notes = packager.build_release_notes(repo, '1.0.0')
        self.assertIn('Initial 1.0.0 release.', notes)
        self.assertIn('### Pinned runtime components', notes)
        self.assertIn('Base image:', notes)
        self.assertIn('Harness CLI (`.version`): `9.9.9`', notes)

    def test_cli_validation_rejects_mismatches_crlf_and_missing_changelog(self):
        repo = build_synthetic_repo(self.base)
        ok = subprocess.run(
            [sys.executable, '-I', '-B', str(PACKAGER_PATH), '--root', str(repo), '--check-tag', 'v1.0.0'],
            capture_output=True, text=True, check=False,
        )
        self.assertEqual(ok.returncode, 0, ok.stderr)

        bad_tag = subprocess.run(
            [sys.executable, '-I', '-B', str(PACKAGER_PATH), '--root', str(repo), '--check-tag', 'v1.0.1'],
            capture_output=True, text=True, check=False,
        )
        self.assertEqual(bad_tag.returncode, 1)
        self.assertIn('does not match VERSION', bad_tag.stderr)

        (repo / 'CHANGELOG.md').write_text('# Changelog\n\n## [Unreleased]\n\n- Pending.\n', encoding='utf-8')
        missing_cl = subprocess.run(
            [sys.executable, '-I', '-B', str(PACKAGER_PATH), '--root', str(repo), '--check-tag', 'v1.0.0'],
            capture_output=True, text=True, check=False,
        )
        self.assertEqual(missing_cl.returncode, 1)
        self.assertIn('missing a "## [1.0.0]" section', missing_cl.stderr)

        (repo / 'CHANGELOG.md').write_text(
            '# Changelog\n\n## [1.0.0] - 2026-12-07\n\n- Ok.\n', encoding='utf-8'
        )
        (repo / 'VERSION').write_bytes(b'1.0.0\r\n')
        with self.assertRaisesRegex(packager.PackagingError, 'CRLF'):
            packager.package_release(repo, self.base / 'out-crlf')


if __name__ == '__main__':
    unittest.main()
