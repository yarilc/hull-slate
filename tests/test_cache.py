"""Unit tests for the shared --hull-cache guest storage management command."""

from contextlib import redirect_stderr, redirect_stdout
import fcntl
import io
import json
import os
from pathlib import Path
import stat
import sys
import tempfile
import time
import unittest
from unittest.mock import patch

from sandbox_profile import ROOT, env as setting, test_setting

sys.path.insert(0, str(ROOT / 'setup'))
sys.path.insert(0, str(ROOT / 'network'))
from acl import project_key  # noqa: E402
import cache  # noqa: E402
from common import SetupError  # noqa: E402
import mirror_cache  # noqa: E402


class CacheCommandTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(prefix='hull-cache-', dir=test_setting('TEST_TMPDIR'))
        self.addCleanup(self.tmp.cleanup)
        self.base = Path(self.tmp.name).resolve()
        self.addCleanup(os.umask, os.umask(0o077))
        self.home = self.base / 'home'
        self.home.mkdir(mode=0o700)
        self.xdg_cache = self.base / 'xdg-cache'
        self.xdg_state = self.base / 'xdg-state'
        self.runtime = self.base / 'runtime'
        self.xdg_cache.mkdir(mode=0o700)
        self.xdg_state.mkdir(mode=0o700)
        self.runtime.mkdir(mode=0o700)
        self.project_a = self.base / 'work' / 'project-a'
        self.project_b = self.base / 'work' / 'project-b'
        self.project_a.mkdir(parents=True)
        self.project_b.mkdir(parents=True)
        self.env = {
            'HOME': str(self.home),
            'XDG_CACHE_HOME': str(self.xdg_cache),
            'XDG_STATE_HOME': str(self.xdg_state),
            setting('NETWORK_RUNTIME_DIR'): str(self.runtime),
        }
        # Patch filesystem type detection to ext4 so tests stay independent of host mount fstype.
        fstype_patch = patch.object(cache, '_path_fstype', return_value='ext4')
        fstype_patch.start()
        self.addCleanup(fstype_patch.stop)

    def run_cmd(self, *args, cwd=None, now=None, env=None, proc='/proc'):
        out, err = io.StringIO(), io.StringIO()
        target_env = self.env if env is None else env
        with redirect_stdout(out), redirect_stderr(err):
            code = cache.main(list(args), target_env, cwd=cwd or self.project_a, now=now, proc=proc)
        return code, out.getvalue(), err.getvalue()

    def make_project_cache(self, key, *, path=None, recorded_at=None, scope='shared', payload=b'cached-data'):
        root = self.xdg_cache / 'hull' / 'projects'
        (self.xdg_cache / 'hull').mkdir(mode=0o700, exist_ok=True)
        root.mkdir(mode=0o700, exist_ok=True)
        pdir = root / key
        pdir.mkdir(mode=0o700, exist_ok=True)
        if path is not None and recorded_at is not None:
            meta = pdir / '.project'
            meta.write_text(f'{int(recorded_at)}\n{path}\n', encoding='utf-8')
            meta.chmod(0o600)
        sdir = pdir / scope / 'shared'
        sdir.mkdir(mode=0o700, parents=True, exist_ok=True)
        (pdir / scope).chmod(0o700)
        data = sdir / 'blob.dat'
        data.write_bytes(payload)
        return pdir, pdir / scope, data

    def make_scratch(self, token, *, owner=None, cache_ref=None, payload=b'scratch-bytes', age_seconds=0, now=None):
        (self.xdg_state / 'hull').mkdir(mode=0o700, exist_ok=True)
        sroot = self.xdg_state / 'hull' / 'scratch'
        sroot.mkdir(mode=0o700, exist_ok=True)
        sdir = sroot / f'session.{token}'
        sdir.mkdir(mode=0o700)
        if owner is not None:
            owner_file = sdir / 'owner'
            owner_file.write_text(owner + '\n', encoding='utf-8')
            owner_file.chmod(0o600)
        if cache_ref is not None:
            ref_file = sdir / 'cache-ref'
            ref_file.write_text(f'{cache_ref[0]} {cache_ref[1]}\n', encoding='utf-8')
            ref_file.chmod(0o600)
        work = sdir / 'work'
        work.mkdir(mode=0o700)
        (work / 'tmp.bin').write_bytes(payload)
        if age_seconds and now is not None:
            ts = now - age_seconds
            os.utime(sdir, (ts, ts))
        return sdir

    def make_netlog(self, key, *, retained_names=('20261201T000000Z-session.abc123.jsonl',),
                    active_token=None, payload=b'{"kind":"mirror"}\n', mtime=None):
        nroot = self.runtime / 'netlog'
        nroot.mkdir(mode=0o700, exist_ok=True)
        pdir = nroot / key
        pdir.mkdir(mode=0o700, exist_ok=True)
        created = []
        for name in retained_names:
            log = pdir / name
            log.write_bytes(payload)
            log.chmod(0o600)
            if mtime is not None:
                os.utime(log, (mtime, mtime))
            created.append(log)
        if active_token is not None:
            adir = pdir / 'active'
            adir.mkdir(mode=0o700, exist_ok=True)
            ptr = adir / f'session.{active_token}'
            ptr.write_text(str(self.runtime / f'session.{active_token}') + '\n', encoding='utf-8')
            ptr.chmod(0o600)
        return pdir, created

    def test_list_absent_storage_succeeds_without_creating_directories(self):
        code, out, _ = self.run_cmd('list')
        self.assertEqual(code, 0)
        self.assertIn('Hull guest storage usage:', out)
        self.assertIn('Total: 0 B', out)
        self.assertFalse((self.xdg_cache / 'hull').exists())
        self.assertFalse((self.xdg_state / 'hull').exists())
        self.assertFalse((self.runtime / 'netlog').exists())

        code, jout, _ = self.run_cmd('list', '--json')
        self.assertEqual(code, 0)
        data = json.loads(jout)
        self.assertEqual(data['schema'], 1)
        self.assertEqual(data['total_bytes'], 0)
        self.assertEqual(data['current_project_key'], project_key(self.project_a))
        for bucket in ('projects', 'mirror', 'scratch', 'netlog'):
            self.assertFalse(data['buckets'][bucket]['exists'])
        self.assertFalse((self.xdg_cache / 'hull').exists())

    def test_list_reports_all_four_buckets_flags_and_legacy_unknown_projects(self):
        now = time.time()
        key_a = project_key(self.project_a)
        key_b = project_key(self.project_b)
        deleted_path = self.base / 'work' / 'deleted-project'
        key_orphan = project_key(deleted_path)
        key_legacy = 'f' * 64

        self.make_project_cache(key_a, path=str(self.project_a), recorded_at=now - 3600, payload=b'a' * 100)
        self.make_project_cache(key_b, path=str(self.project_b), recorded_at=now - 7200, payload=b'b' * 200)
        self.make_project_cache(key_orphan, path=str(deleted_path), recorded_at=now - 90 * 86400, payload=b'o' * 300)
        self.make_project_cache(key_legacy, path=None, recorded_at=None, payload=b'l' * 50)

        self_id = cache._launcher_identity(os.getpid())
        self.make_scratch('live1', owner=self_id, cache_ref=(key_b, 'shared'), payload=b'x' * 40)
        self.make_scratch('dead1', owner='99999999-1', cache_ref=(key_a, 'shared'), payload=b'y' * 60)

        (self.xdg_cache / 'hull' / 'mirror').mkdir(mode=0o700, parents=True, exist_ok=True)
        mc = mirror_cache.Cache(self.xdg_cache / 'hull' / 'mirror', capacity=4096, object_limit=512, entries=8, ttl=3600)
        with mc.write(('p', 'r1', '', 'https://repo.test/a.rpm', ''), (200, {}, 12, False), ttl=3600) as w:
            w.write(b'mirror-bytes')

        self.make_netlog(key_a, active_token='live1', payload=b'{"ok":1}\n')

        code, out, _ = self.run_cmd('list', now=now)
        self.assertEqual(code, 0)
        self.assertIn('[current]', out)
        self.assertIn('[active]', out)
        self.assertIn('[orphaned]', out)
        self.assertIn('(unknown)', out)
        self.assertIn('1 live, 1 orphaned, 0 foreign', out)

        code, jout, _ = self.run_cmd('list', '--json', now=now)
        self.assertEqual(code, 0)
        data = json.loads(jout)
        by_key = {item['key']: item for item in data['buckets']['projects']['entries']}
        self.assertTrue(by_key[key_a]['current'])
        self.assertFalse(by_key[key_a]['active'])
        self.assertTrue(by_key[key_b]['active'])
        self.assertTrue(by_key[key_orphan]['orphaned'])
        self.assertIsNone(by_key[key_legacy]['path'])
        self.assertFalse(by_key[key_legacy]['orphaned'])
        self.assertEqual(data['buckets']['mirror']['live_count'], 1)
        self.assertEqual(data['buckets']['scratch']['live_count'], 1)
        self.assertEqual(data['buckets']['scratch']['orphaned_count'], 1)
        self.assertEqual(data['buckets']['netlog']['retained_count'], 1)
        self.assertEqual(data['buckets']['netlog']['active_count'], 1)
        self.assertGreater(data['total_bytes'], 0)

    def test_prune_validation_fails_closed(self):
        for bad in (
            (),
            ('bogus',),
            ('help', 'extra'),
            ('list', '--bogus'),
            ('prune',),
            ('prune', '--dry-run'),
            ('prune', '--all', '--project'),
            ('prune', '--all', '--all-projects'),
            ('prune', '--all', '--orphaned'),
            ('prune', '--older-than', '0'),
            ('prune', '--older-than', '-5'),
            ('prune', '--older-than', 'abc'),
        ):
            with self.subTest(args=bad), self.assertRaises(SetupError) as ctx:
                self.run_cmd(*bad)
            if bad in ((), ('bogus',), ('prune',), ('prune', '--dry-run')):
                self.assertIn('help', str(ctx.exception))

    def test_prune_project_orphaned_and_older_than_preserve_legacy_unknown_and_roots(self):
        now = 1_800_000_000.0
        key_a = project_key(self.project_a)
        key_b = project_key(self.project_b)
        deleted_path = self.base / 'work' / 'gone'
        key_orphan = project_key(deleted_path)
        key_legacy = 'a' * 64

        p_a, _, _ = self.make_project_cache(key_a, path=str(self.project_a), recorded_at=now - 2 * 86400, payload=b'a' * 50)
        p_b, _, _ = self.make_project_cache(key_b, path=str(self.project_b), recorded_at=now - 45 * 86400, payload=b'b' * 60)
        p_o, _, _ = self.make_project_cache(key_orphan, path=str(deleted_path), recorded_at=now - 5 * 86400, payload=b'o' * 70)
        p_l, s_l, _ = self.make_project_cache(key_legacy, path=None, recorded_at=None, payload=b'l' * 80)
        os.utime(p_l, (now - 1 * 86400, now - 1 * 86400))
        os.utime(s_l, (now - 1 * 86400, now - 1 * 86400))

        # Dry-run --orphaned previews without deleting.
        code, jout, _ = self.run_cmd('prune', '--orphaned', '--dry-run', '--json', now=now)
        self.assertEqual(code, 0)
        preview = json.loads(jout)
        self.assertTrue(preview['dry_run'])
        self.assertEqual(preview['buckets']['projects']['removed_projects'], 1)
        self.assertTrue(p_o.exists())

        # Real --orphaned removes only the deleted-workspace project, never unknown legacy caches.
        code, _, _ = self.run_cmd('prune', '--orphaned', now=now)
        self.assertEqual(code, 0)
        self.assertFalse(p_o.exists())
        self.assertTrue(p_a.exists() and p_b.exists() and p_l.exists())

        # --older-than 30 alone defaults to --all-projects and removes only project_b (45d old).
        code, jout, _ = self.run_cmd('prune', '--older-than', '30', '--json', now=now)
        self.assertEqual(code, 0)
        aged = json.loads(jout)
        self.assertEqual(aged['buckets']['projects']['removed_projects'], 1)
        self.assertFalse(p_b.exists())
        self.assertTrue(p_a.exists() and p_l.exists())

        # --project removes only current project_a and preserves hull/projects root.
        code, _, _ = self.run_cmd('prune', '--project', now=now)
        self.assertEqual(code, 0)
        self.assertFalse(p_a.exists())
        self.assertTrue(p_l.exists())
        self.assertTrue((self.xdg_cache / 'hull' / 'projects').is_dir())
        self.assertEqual(stat.S_IMODE((self.xdg_cache / 'hull' / 'projects').stat().st_mode), 0o700)

    def test_prune_protects_live_and_foreign_sessions_across_scratch_and_projects(self):
        now = 1_800_000_000.0
        key_a = project_key(self.project_a)
        key_b = project_key(self.project_b)
        p_a, scope_a_shared, _ = self.make_project_cache(key_a, path=str(self.project_a), recorded_at=now - 10, scope='shared')
        _, scope_a_iso, _ = self.make_project_cache(key_a, path=str(self.project_a), recorded_at=now - 10,
                                                    scope='isolated-' + ('1' * 64))
        p_b, _, _ = self.make_project_cache(key_b, path=str(self.project_b), recorded_at=now - 10, scope='shared')

        self_id = cache._launcher_identity(os.getpid())
        self_ns = cache._proc_pidns('self')
        foreign_ns = str(int(self_ns) + 12345) if self_ns else '999999999'

        s_live = self.make_scratch('live1', owner=self_id, cache_ref=(key_a, 'shared'))
        s_foreign = self.make_scratch('foreign1', owner=f'42-100-{foreign_ns}', cache_ref=(key_b, 'shared'))
        s_dead = self.make_scratch('dead1', owner='99999999-1', cache_ref=(key_a, 'isolated-' + ('1' * 64)))
        s_ownerless_fresh = self.make_scratch('fresh1', owner=None, age_seconds=5, now=now)
        s_ownerless_stale = self.make_scratch('stale1', owner=None, age_seconds=120, now=now)

        code, jout, _ = self.run_cmd('prune', '--all', '--json', now=now)
        self.assertEqual(code, 0)
        summary = json.loads(jout)
        # Active shared scope of project_a and foreign-referenced project_b are skipped; inactive isolated scope is removed.
        self.assertTrue(scope_a_shared.exists())
        self.assertTrue((p_a / '.project').exists())
        self.assertFalse(scope_a_iso.exists())
        self.assertTrue(p_b.exists())
        # Scratch: live, foreign, and fresh ownerless kept; dead and stale ownerless removed.
        self.assertTrue(s_live.exists())
        self.assertTrue(s_foreign.exists())
        self.assertTrue(s_ownerless_fresh.exists())
        self.assertFalse(s_dead.exists())
        self.assertFalse(s_ownerless_stale.exists())
        self.assertEqual(summary['buckets']['scratch']['removed_count'], 2)
        reasons = {(item['bucket'], item['reason']) for item in summary['skipped_active']}
        self.assertIn(('projects', 'active-session'), reasons)
        self.assertIn(('scratch', 'active-session'), reasons)
        self.assertIn(('scratch', 'foreign-pid-namespace'), reasons)

    def test_prune_mirror_and_netlog_preserve_locks_and_active_pointers(self):
        now = time.time() + 10
        key_a = project_key(self.project_a)
        key_b = project_key(self.project_b)

        (self.xdg_cache / 'hull' / 'mirror').mkdir(mode=0o700, parents=True, exist_ok=True)
        mc = mirror_cache.Cache(self.xdg_cache / 'hull' / 'mirror', capacity=4096, object_limit=512, entries=8, ttl=3600)
        k1 = ('p', 'r1', '', 'https://repo.test/1.rpm', '')
        with mc.write(k1, (200, {}, 5, False), ttl=3600) as w:
            w.write(b'12345')
        shard = next((self.xdg_cache / 'hull' / 'mirror' / 'entries').iterdir())
        live_partial = shard / '.partial-77-active'
        pfd = os.open(live_partial, os.O_CREAT | os.O_EXCL | os.O_RDWR, 0o600)
        try:
            fcntl.flock(pfd, fcntl.LOCK_EX | fcntl.LOCK_NB)
            # Busy .gc.lock produces SetupError without deleting k1.
            gc_fd = os.open(self.xdg_cache / 'hull' / 'mirror' / '.gc.lock', os.O_RDWR | os.O_NOFOLLOW)
            try:
                fcntl.flock(gc_fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
                with self.assertRaisesRegex(SetupError, 'busy'):
                    cache.cmd_prune(['--mirror'], self.env, cwd=self.project_a, now=now, lock_timeout=0.05)
            finally:
                os.close(gc_fd)

            code, jout, _ = self.run_cmd('prune', '--mirror', '--json', now=now)
            self.assertEqual(code, 0)
            res = json.loads(jout)
            self.assertEqual(res['buckets']['mirror']['removed_count'], 1)
            self.assertEqual(res['buckets']['mirror']['skipped_locked'], 1)
            self.assertTrue(live_partial.exists())
            self.assertTrue((self.xdg_cache / 'hull' / 'mirror').is_dir())
        finally:
            os.close(pfd)

        # Netlog: --project --netlog prunes only project_a retained logs and preserves active/ pointer.
        pdir_a, [old_a, new_a] = self.make_netlog(
            key_a,
            retained_names=('20261101T000000Z-session.old1.jsonl', '20261215T000000Z-session.new1.jsonl'),
            active_token='run1',
            mtime=now - 100,
        )
        os.utime(old_a, (now - 40 * 86400, now - 40 * 86400))
        pdir_b, [old_b] = self.make_netlog(
            key_b,
            retained_names=('20261101T000000Z-session.old2.jsonl',),
            mtime=now - 40 * 86400,
        )
        code, jout, _ = self.run_cmd('prune', '--project', '--netlog', '--older-than', '30', '--json', now=now)
        self.assertEqual(code, 0)
        res = json.loads(jout)
        self.assertEqual(res['buckets']['netlog']['removed_count'], 1)
        self.assertFalse(old_a.exists())
        self.assertTrue(new_a.exists())
        self.assertTrue((pdir_a / 'active' / 'session.run1').exists())
        self.assertTrue(old_b.exists())
        # Broad --netlog removes remaining retained logs while keeping active/ and netlog root.
        code, _, _ = self.run_cmd('prune', '--netlog', now=now)
        self.assertEqual(code, 0)
        self.assertFalse(new_a.exists())
        self.assertTrue((pdir_a / 'active' / 'session.run1').exists())
        self.assertFalse(old_b.exists())
        self.assertFalse(pdir_b.exists())
        self.assertTrue((self.runtime / 'netlog').is_dir())

    def test_symlink_inside_project_cache_never_escapes_and_readonly_dirs_prune_cleanly(self):
        key_a = project_key(self.project_a)
        outside_dir = self.base / 'outside-secret'
        outside_dir.mkdir(mode=0o700)
        outside_file = outside_dir / 'precious.txt'
        outside_file.write_bytes(b'X' * 50_000)

        pdir, scope_dir, _ = self.make_project_cache(key_a, path=str(self.project_a), recorded_at=1_700_000_000,
                                                     payload=b'12345')
        shared = scope_dir / 'shared'
        (shared / 'escape-file').symlink_to(outside_file)
        (shared / 'escape-dir').symlink_to(outside_dir)
        # Go-module-cache-style read-only directory (0555) and read-only file (0444).
        ro_dir = shared / 'gomod' / 'mod@v1.0.0'
        ro_dir.mkdir(parents=True)
        ro_file = ro_dir / 'go.mod'
        ro_file.write_bytes(b'module example.test/mod\n')
        ro_file.chmod(0o444)
        ro_dir.chmod(0o555)
        (shared / 'gomod').chmod(0o555)

        code, jout, _ = self.run_cmd('list', '--json')
        self.assertEqual(code, 0)
        data = json.loads(jout)
        # Symlink target's 50,000 bytes must not be counted in project usage.
        self.assertLess(data['buckets']['projects']['total_bytes'], 1000)

        code, _, _ = self.run_cmd('prune', '--project')
        self.assertEqual(code, 0)
        self.assertFalse(pdir.exists())
        self.assertTrue(outside_file.exists())
        self.assertEqual(outside_file.read_bytes(), b'X' * 50_000)

    def test_refuses_host_shares_symlinked_roots_and_non_private_roots(self):
        # Host share refusal (even when hull/ does not exist yet).
        for share in ('virtiofs', 'drvfs', '9p', 'vboxsf', 'fuse.osxfs'):
            with self.subTest(share=share), patch.object(cache, '_path_fstype', return_value=share):
                with self.assertRaisesRegex(SetupError, 'native Linux guest storage'):
                    self.run_cmd('list')

        # Non-private managed root refused without repairing permissions.
        hull_dir = self.xdg_cache / 'hull'
        hull_dir.mkdir(mode=0o700)
        projects_dir = hull_dir / 'projects'
        projects_dir.mkdir(mode=0o755)
        projects_dir.chmod(0o755)
        with self.assertRaisesRegex(SetupError, 'must be private'):
            self.run_cmd('list')
        self.assertEqual(stat.S_IMODE(projects_dir.stat().st_mode), 0o755)
        projects_dir.chmod(0o700)

        # Symlinked managed root refused.
        real_mirror = self.base / 'real-mirror'
        real_mirror.mkdir(mode=0o700)
        (hull_dir / 'mirror').symlink_to(real_mirror)
        with self.assertRaisesRegex(SetupError, 'symbolic link'):
            self.run_cmd('prune', '--mirror')
        self.assertTrue(real_mirror.exists())


if __name__ == '__main__':
    unittest.main()
