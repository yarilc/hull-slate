"""Shared unit tests for deterministic GitHub release packaging."""
import hashlib
import importlib.util
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tarfile
import tempfile
import unittest
from unittest.mock import patch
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
    (repo / 'README.md').write_text(
        f'# {PROFILE.name}\n\nSee [product guide](docs/product-guide.md) and '
        '[maintainer notes](docs/maintainer.md).\n', encoding='utf-8'
    )
    (repo / 'CHANGELOG.md').write_text(
        '# Changelog\n\n## [1.0.0] - 2026-12-07\n\n### Added\n\n- Initial 1.0.0 release.\n',
        encoding='utf-8',
    )
    (repo / 'docs/templates').mkdir(parents=True)
    (repo / 'docs/templates/README.md.tmpl').write_text('# template\n', encoding='utf-8')
    (repo / 'docs/linux.md').write_text('# Linux guide\n', encoding='utf-8')
    (repo / 'docs/product-guide.md').write_text(
        '# Product guide\n\nSee [maintainer notes](maintainer.md).\n', encoding='utf-8'
    )
    (repo / 'docs/maintainer.md').write_text('# Maintainer notes\n', encoding='utf-8')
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


def commit_source(repo):
    """Give the synthetic source tree a local commit and a GitHub origin."""
    subprocess.run(['git', 'init', '-q', str(repo)], check=True)
    subprocess.run(['git', 'remote', 'add', 'origin', 'https://github.com/example/project.git'], cwd=repo, check=True)
    subprocess.run(['git', 'add', '.'], cwd=repo, check=True)
    subprocess.run(['git', '-c', 'user.email=packaging@example.invalid', '-c', 'user.name=Packaging Test',
                    '-c', 'commit.gpgsign=false', 'commit', '-qm', 'fixture'], cwd=repo, check=True)
    return subprocess.check_output(['git', 'rev-parse', 'HEAD'], cwd=repo, text=True).strip()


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
                'docs/product-guide.md',
                'docs/maintainer.md',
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
            self.assertEqual(
                zf.read(prefix + 'docs/product-guide.md'),
                (repo / 'docs/product-guide.md').read_bytes(),
            )

        lines = res1['checksums'].read_text(encoding='utf-8').splitlines()
        self.assertEqual(len(lines), 2)
        for line in lines:
            digest, fname = line.split('  ', 1)
            self.assertEqual(digest, hashlib.sha256((out1 / fname).read_bytes()).hexdigest())

    def test_archived_markdown_matches_between_formats(self):
        repo = build_synthetic_repo(self.base)
        result = packager.package_release(repo, self.base / 'docs-out', tag='v1.0.0', source_date_epoch=1700000123)
        with tarfile.open(result['tarball'], 'r:gz') as tar, zipfile.ZipFile(result['zipfile']) as zf:
            tar_docs = {
                Path(member.name).relative_to(f'{PROFILE.name}-v1.0.0').as_posix(): tar.extractfile(member).read()
                for member in tar.getmembers()
                if member.isfile() and member.name.endswith('.md')
            }
            zip_docs = {name.removeprefix(f'{PROFILE.name}-v1.0.0/'): zf.read(name)
                        for name in zf.namelist() if name.endswith('.md')}
        self.assertEqual(tar_docs, zip_docs)

    def test_markdown_links_inside_archives_are_verified(self):
        repo = build_synthetic_repo(self.base, extra_files={
            'README.md': '# Product\n\n[Guide](docs/product-guide.md#setup) and [code](docs/product-guide.md#setup).\n',
            'docs/product-guide.md': '# Product guide\n\n## Setup\n\nUse `[](missing.md)` literally.\n\n```md\n[example](missing.md)\n```\n',
        })
        result = packager.package_release(repo, self.base / 'links-out', tag='v1.0.0', source_date_epoch=1700000123)
        with tarfile.open(result['tarball'], 'r:gz') as tar:
            readme = tar.extractfile(f'{PROFILE.name}-v1.0.0/README.md').read().decode()
            guide = tar.extractfile(f'{PROFILE.name}-v1.0.0/docs/product-guide.md').read().decode()
        self.assertIn('[Guide](docs/product-guide.md#setup)', readme)
        self.assertIn('`[](missing.md)`', guide)
        self.assertIn('```md\n[example](missing.md)\n```', guide)

    def test_repository_only_links_are_pinned_to_verified_source_revision(self):
        repo = build_synthetic_repo(self.base, extra_files={
            'README.md': '# Product\n\n[Propagation](docs/propagation.md?view=full#archive-link-gate) and [specs](openspec/).\n',
            'docs/propagation.md': '# Publication\n\n## Archive link gate\n',
            'openspec/specs/github-releases/spec.md': '# GitHub releases\n\n## Archive link gate\n',
        })
        revision = commit_source(repo)
        original_readme = (repo / 'README.md').read_bytes()
        for workspace, repository in ((self.base, 'example/project'), (repo, 'example/ci')):
            with self.subTest(workspace=workspace), patch.dict(os.environ, {
                'GITHUB_WORKSPACE': str(workspace), 'GITHUB_REPOSITORY': 'example/ci',
            }):
                result = packager.package_release(repo, self.base / 'source-out', tag='v1.0.0',
                                                  source_date_epoch=1700000123)
                with tarfile.open(result['tarball'], 'r:gz') as tar:
                    readme = tar.extractfile(f'{PROFILE.name}-v1.0.0/README.md').read().decode()
                    self.assertFalse(any(m.name.endswith('/docs/propagation.md') for m in tar.getmembers()))
                source_url = f'https://github.com/{repository}'
                self.assertIn(f'{source_url}/blob/{revision}/docs/propagation.md?view=full#archive-link-gate', readme)
                self.assertIn(f'{source_url}/tree/{revision}/openspec', readme)
        self.assertEqual((repo / 'README.md').read_bytes(), original_readme)

    def test_missing_repository_only_source_target_fails(self):
        repo = build_synthetic_repo(self.base, extra_files={
            'README.md': '# Product\n\n[Missing](docs/validation.md)\n',
        })
        commit_source(repo)
        (repo / 'docs/validation.md').write_text('# Validation outside the source commit\n', encoding='utf-8')
        run = subprocess.run(
            [sys.executable, '-I', '-B', str(PACKAGER_PATH), '--root', str(repo),
             '--output-dir', str(self.base / 'missing-source-out')],
            capture_output=True, text=True, check=False,
        )
        self.assertNotEqual(run.returncode, 0, run.stdout)
        self.assertIn('README.md', run.stderr)
        self.assertIn('docs/validation.md', run.stderr)

    def test_gitless_checkout_packages_without_repository_links(self):
        repo = build_synthetic_repo(self.base)
        result = packager.package_release(repo, self.base / 'gitless-out', tag='v1.0.0', source_date_epoch=1700000123)
        self.assertTrue(result['tarball'].is_file())
        self.assertTrue(result['zipfile'].is_file())

    def test_gitless_export_uses_explicit_source_identity(self):
        repo = build_synthetic_repo(self.base, extra_files={
            'README.md': '# Product\n\n[Validation](docs/validation.md).\n',
            'docs/validation.md': '# Validation\n',
        })
        revision = 'a' * 40
        result = packager.package_release(
            repo, self.base / 'identified-export-out', tag='v1.0.0', source_date_epoch=1700000123,
            source_repository='example/project', source_revision=revision,
        )
        with zipfile.ZipFile(result['zipfile']) as zf:
            readme = zf.read(f'{PROFILE.name}-v1.0.0/README.md').decode()
        self.assertIn(f'https://github.com/example/project/blob/{revision}/docs/validation.md', readme)

    def test_invalid_archive_links_fail_with_referrer_and_destination(self):
        bad_links = ('missing.md', 'docs/missing-guide.md', 'docs/product-guide.md#absent-heading',
                     '../outside.md', '%2e%2e/outside.md')
        for index, destination in enumerate(bad_links):
            with self.subTest(destination=destination):
                root = self.base / f'bad-{index}'
                root.mkdir()
                repo = build_synthetic_repo(root, extra_files={
                    'README.md': f'# Product\n\n[Guide](docs/product-guide.md) [Bad]({destination})\n',
                })
                run = subprocess.run(
                    [sys.executable, '-I', '-B', str(PACKAGER_PATH), '--root', str(repo),
                     '--output-dir', str(root / 'out'), '--tag', 'v1.0.0'],
                    capture_output=True, text=True, check=False,
                )
                self.assertNotEqual(run.returncode, 0, run.stdout)
                self.assertIn('README.md', run.stderr)
                self.assertIn(destination, run.stderr)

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
