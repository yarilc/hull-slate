"""Shared runtime cases for launcher, setup and storage behavior, run by every product.

The cases launch the checkout's own wrapper through the real profile, with the
product's variable names and images, against one real rootless engine.
"""
import base64
import errno
import hashlib
import io
import json
import os
from pathlib import Path
import pty
import re
import secrets
import select
import selectors
import shlex
import shutil
import signal
import subprocess
import sys
import tarfile
import tempfile
import termios
import time
import unittest
import uuid

sys.path.insert(0, str(Path(__file__).resolve().parent))
from engine_runtime_cases import engine_budgets, start_crowd  # noqa: E402
from sandbox_profile import REAL_PROFILE, REAL_ROOT, REAL_WRAPPER, real_env  # noqa: E402

PROFILE = REAL_PROFILE
IMAGE = os.environ.get(real_env('IMAGE'), PROFILE.image('agent', 'latest'))
ENABLED = os.environ.get('HULL_RUNTIME_TESTS') == '1'


def terminal_shell(command, script, env, cwd, timeout=90):
    """Wait for interactive Bash, then feed one command through a PTY."""
    master, slave = pty.openpty()
    settings = termios.tcgetattr(slave)
    settings[3] &= ~termios.ECHO
    termios.tcsetattr(slave, termios.TCSANOW, settings)
    process = subprocess.Popen(command, stdin=slave, stdout=slave, stderr=slave,
                               cwd=cwd, env=env, start_new_session=True)
    os.close(slave)
    output = bytearray()
    sent = False
    encoded = base64.b64encode(script.encode()).decode()
    payload = f'exec /bin/bash -euc "$(printf %s {encoded} | base64 -d)"\n'.encode()
    deadline = time.monotonic() + timeout
    try:
        while time.monotonic() < deadline:
            if select.select([master], [], [], 0.1)[0]:
                try:
                    chunk = os.read(master, 65536)
                except OSError as exc:
                    if exc.errno == errno.EIO:
                        break
                    raise
                if not chunk:
                    break
                output.extend(chunk)
            if not sent and (b'$ ' in output or b'# ' in output):
                os.write(master, payload)
                sent = True
            if process.poll() is not None and not select.select([master], [], [], 0)[0]:
                break
        else:
            raise AssertionError('Runtime terminal timed out:\n' + output.decode(errors='replace'))
        status = process.wait(timeout=5)
        return subprocess.CompletedProcess(command, status, output.decode(errors='replace'), '')
    finally:
        if process.poll() is None:
            os.killpg(process.pid, signal.SIGTERM)
            try:
                process.wait(timeout=5)
            except subprocess.TimeoutExpired:
                os.killpg(process.pid, signal.SIGKILL)
                process.wait()
        os.close(master)


@unittest.skipUnless(ENABLED, 'set HULL_RUNTIME_TESTS=1 to use a real rootless engine')
class CommonRuntimeTests(unittest.TestCase):
    """Shared launcher, setup and storage runtime cases."""

    def setUp(self):
        state_root = os.environ.get('HULL_TEST_STATE_ROOT')
        workspace_root = Path(state_root) if state_root else REAL_ROOT / '.test-state'
        workspace_root.mkdir(parents=True, exist_ok=True)
        self.base = Path(tempfile.mkdtemp(prefix='runtime-', dir=workspace_root)).resolve()
        self.addCleanup(shutil.rmtree, self.base, True)
        self.project = self.base / f'project with spaces {secrets.token_hex(3)}'
        self.project.mkdir()
        native_root = Path(state_root) if state_root else workspace_root
        self.native = Path(tempfile.mkdtemp(prefix='hull-runtime-', dir=native_root)).resolve()
        self.addCleanup(shutil.rmtree, self.native, True)
        self.state = self.native / 'state'
        self.host_home = self.native / 'synthetic-host-home'
        self.host_home.mkdir(mode=0o700)
        self.env = {
            'PATH': os.environ['PATH'], 'HOME': str(self.host_home), 'TMPDIR': str(self.native),
            real_env('NETWORK'): 'unrestricted',
            real_env('MAINTENANCE'): '1',
            real_env('IMAGE'): IMAGE,
            real_env('ENGINE'): '0',
            real_env('STATE_DIR'): str(self.state),
        }
        for key in ('CONTAINER_HOST', 'XDG_RUNTIME_DIR'):
            if os.environ.get(key):
                self.env[key] = os.environ[key]

    def shell(self, script, *options, caller_umask=-1, timeout=90, **env):
        return subprocess.run(['bash', str(REAL_WRAPPER), '--hull-shell', *options], cwd=self.project,
                              env=self.env | env, input='set -Eeuo pipefail\n' + script,
                              text=True, capture_output=True, timeout=timeout, umask=caller_umask)

    def pipe_shell(self, script, timeout=60, **env):
        return subprocess.run(['bash', str(REAL_WRAPPER), '--hull-shell'], cwd=self.project,
                              env=self.env | env, input=script, text=True, capture_output=True,
                              timeout=timeout)

    def assert_success(self, result):
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)

    def engine(self, *args, timeout=30):
        return subprocess.run(['podman', *args], env=self.env, capture_output=True, text=True,
                              timeout=timeout)

    def build_fixture(self, context, recipe):
        image = 'localhost/hull-test-' + uuid.uuid4().hex + ':latest'
        (context / 'Containerfile').write_text(f'FROM {IMAGE}\n' + recipe)
        self.addCleanup(subprocess.run, ['podman', 'image', 'rm', '--force', '--ignore', image],
                        env=self.env, check=True, capture_output=True, text=True, timeout=60)
        result = subprocess.run(['podman', 'build', '--pull=never', '--tag', image,
                                 '--file', str(context / 'Containerfile'), str(context)],
                                env=self.env, text=True, capture_output=True, timeout=120)
        self.assert_success(result)
        return image

    def toolchain(self, *args, **env):
        return subprocess.run(['bash', str(REAL_WRAPPER), '--hull-toolchain', *args], cwd=self.project,
                              env=self.env | env, text=True, capture_output=True, timeout=300)

    def archive_recipe(self, name, commands, **values):
        buffer = io.BytesIO()
        with tarfile.open(fileobj=buffer, mode='w:gz') as archive:
            for directory in (name + '-1', name + '-1/bin'):
                info = tarfile.TarInfo(directory)
                info.type, info.mode = tarfile.DIRTYPE, 0o755
                archive.addfile(info)
            for command, output in commands.items():
                data = ('#!/bin/sh\necho ' + output + '-"$*"\n').encode()
                info = tarfile.TarInfo(name + '-1/bin/' + command)
                info.size, info.mode = len(data), 0o755
                archive.addfile(info, io.BytesIO(data))
        path = self.native / (name + '.tar.gz')
        path.write_bytes(buffer.getvalue())
        recipe = {'schema': 1, 'name': name, 'version': '1', 'default': True, 'path': ['bin'],
                  'env': {name.upper() + '_HOME': {'toolchain': ''}},
                  'check': [next(iter(commands)), 'check'],
                  'source': {'archive': str(path), 'sha256': hashlib.sha256(path.read_bytes()).hexdigest(),
                             'strip_components': 1}}
        recipe.update(values)
        recipe_path = self.native / (name + '.json')
        recipe_path.write_text(json.dumps(recipe))
        return recipe_path

    def session_prefix(self):
        prefix = re.sub(r'[^a-zA-Z0-9_.-]+', '-', self.project.name)
        prefix = re.sub(r'^[.-]+', '', prefix)
        prefix = re.sub(r'[.-]+$', '', prefix)
        return prefix or PROFILE.name

    def session_names(self):
        listing = self.engine('ps', '--all', '--format', '{{.Names}}')
        self.assertEqual(listing.returncode, 0, listing.stderr)
        prefix = self.session_prefix() + '-'
        return [name for name in listing.stdout.splitlines() if name.startswith(prefix)]

    def unique_project(self):
        self.project = self.base / ('project-' + self.base.name)
        self.project.mkdir()

    def start_shell(self, script):
        process = subprocess.Popen(['bash', str(REAL_WRAPPER), '--hull-shell'],
                                   stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                                   stderr=subprocess.PIPE, text=True, env=self.env,
                                   cwd=self.project, start_new_session=True)

        def stop():
            if process.poll() is None:
                process.send_signal(signal.SIGTERM)
                try:
                    process.wait(timeout=25)
                except subprocess.TimeoutExpired:
                    os.killpg(process.pid, signal.SIGKILL)
            process.communicate(timeout=5)

        self.addCleanup(stop)
        process.stdin.write(script)
        process.stdin.close()
        process.stdin = None
        return process

    def wait_file(self, path, process):
        deadline = time.monotonic() + 30
        while not path.exists():
            if process.poll() is not None:
                out, err = process.communicate()
                self.fail('Runtime wrapper exited before readiness:\n' + out + err)
            self.assertLess(time.monotonic(), deadline, 'runtime readiness timed out')
            time.sleep(0.05)

    def owned_ids(self, all_states=False):
        label = PROFILE.label('session')
        listing = self.engine('ps', *(['--all'] if all_states else []),
                              '--filter', 'label=' + label, '--format', '{{.ID}}')
        self.assertEqual(listing.returncode, 0, listing.stderr)
        found = []
        for ident in listing.stdout.split():
            inspect = self.engine('inspect', '--format', '{{.Config.WorkingDir}}', ident)
            if inspect.returncode == 0 and inspect.stdout.strip() == str(self.project):
                found.append(ident)
        return ' '.join(found)

    def launch_socket(self):
        connection = self.env.get('CONTAINER_HOST', '')
        if connection.startswith('unix:///'):
            return connection.removeprefix('unix://')
        return str(Path(os.environ.get('XDG_RUNTIME_DIR', f'/run/user/{os.getuid()}')) / 'podman/podman.sock')

    def test_image_environment_defaults_are_cleared_and_delegation_is_refused(self):
        context = self.base / 'environment-context'
        context.mkdir()
        image = self.build_fixture(
            context,
            'ENV CONTAINER_HOST=unix:///synthetic/default.sock\n'
            'ENV DOCKER_HOST=unix:///synthetic/docker-default.sock\n',
        )
        for isolated in ('', str(self.state)):
            with self.subTest(isolated=isolated):
                env = {real_env('IMAGE'): image, real_env('STATE_DIR'): isolated}
                self.assert_success(self.shell(
                    'test "${CONTAINER_HOST+x}" != x\ntest "${DOCKER_HOST+x}" != x\n'
                    'test ! -S /run/podman/podman.sock\n', **env))
                result = self.shell('true\n', **env, **{real_env('PODMAN'): '1'})
                self.assertEqual(result.returncode, 1)
                self.assertIn(f"{real_env('PODMAN')}=1: host Podman delegation was removed", result.stderr)

    def test_effective_hardening_and_budgets_in_every_unrestricted_variant(self):
        delegated, mechanism = engine_budgets(self.env)
        script = '''python3 - "$@" <<'CHECK'
import pathlib, sys
memory, nano, pids = map(int, sys.argv[1:4])
delegated, mechanism = sys.argv[4].split(','), sys.argv[5]
status = dict(line.split(':', 1) for line in pathlib.Path('/proc/self/status').read_text().splitlines())
assert all(int(status[k], 16) == 0 for k in ('CapInh', 'CapPrm', 'CapEff', 'CapBnd', 'CapAmb')), status
assert int(status['NoNewPrivs']) == 1
root = pathlib.Path('/sys/fs/cgroup')
assert pathlib.Path('/proc/self/cgroup').read_text() == '0::/\\n'
def limit(name):
    path = root / name
    return path.read_text().split() if path.exists() else ['max']
if 'memory' in delegated:
    assert int(limit('memory.max')[0]) == memory
else:
    assert limit('memory.max') == ['max'], limit('memory.max')
quota, *period = limit('cpu.max')
if 'cpu' in delegated:
    assert int(quota) * 10**9 == nano * int(period[0])
else:
    assert quota == 'max', quota
if mechanism == 'cgroup':
    assert int(limit('pids.max')[0]) == pids
else:
    assert limit('pids.max') == ['max'], limit('pids.max')
if mechanism == 'rlimit':
    line = next(l for l in pathlib.Path('/proc/self/limits').read_text().splitlines() if l.startswith('Max processes'))
    assert line.split()[2:4] == [str(pids), str(pids)], line
print('EFFECTIVE_HARDENING_OK')
CHECK
git --version >/dev/null && ! command -v openspec >/dev/null
'''
        cases = (({}, (6 << 30, 4 * 10**9, 1024)),
                 ({real_env('MEMORY_LIMIT'): '1536m', real_env('CPU_LIMIT'): '1.5',
                   real_env('PIDS_LIMIT'): '256'}, (1536 << 20, 1500000000, 256)))
        for extra, expected in cases:
            for isolated in ('', str(self.state)):
                with self.subTest(env=extra, isolated=isolated):
                    arguments = 'set -- ' + ' '.join(map(shlex.quote, [*map(str, expected),
                                                     ','.join(delegated) or 'none', mechanism])) + '\n'
                    env = {real_env('STATE_DIR'): isolated, **extra}
                    result = self.shell(arguments + script, **env)
                    self.assert_success(result)
                    self.assertIn('EFFECTIVE_HARDENING_OK', result.stdout)
                    for budget, controller in (('memory', 'memory'), ('CPU', 'cpu')):
                        notice = f'agent {budget} budget not enforced'
                        if controller in delegated:
                            self.assertNotIn(notice, result.stderr)
                        else:
                            self.assertIn(notice, result.stderr)
                    rlimit = f'agent process budget enforced through the process rlimit ({expected[2]} tasks'
                    self.assertEqual(rlimit in result.stderr, mechanism == 'rlimit', result.stderr)
                    self.assertEqual('agent process budget not enforced' in result.stderr,
                                     mechanism == 'none', result.stderr)
        if mechanism == 'none':
            return
        result = self.shell('python3 - <<\'CHECK\'\nimport subprocess\nchildren = []\ntry:\n'
                            '    for _ in range(200):\n        children.append(subprocess.Popen(["sleep", "30"]))\n'
                            'except (BlockingIOError, OSError):\n    print("PIDS_BUDGET_ENFORCED")\n'
                            'finally:\n    [child.kill() for child in children]\nCHECK\n',
                            **{real_env('PIDS_LIMIT'): '128'})
        self.assert_success(result)
        self.assertIn('PIDS_BUDGET_ENFORCED', result.stdout)

    def test_process_rlimit_counts_per_container(self):
        _, mechanism = engine_budgets(self.env)
        if mechanism != 'rlimit':
            self.skipTest('the engine does not use the process rlimit fallback')
        start_crowd(self, self.env, 150)
        result = self.shell('python3 - <<\'CHECK\'\nimport subprocess\nchildren = []\n'
                            'def spawn(total):\n    try:\n        while len(children) < total:\n'
                            '            children.append(subprocess.Popen(["sleep", "60"]))\n'
                            '    except (BlockingIOError, OSError):\n        pass\n    return len(children)\n'
                            'first, second = spawn(100), spawn(200)\n[child.kill() for child in children]\n'
                            'print("PROCESSES", first, second)\nCHECK\n', **{real_env('PIDS_LIMIT'): '128'})
        self.assert_success(result)
        counts = next(line.split()[1:] for line in result.stdout.splitlines() if line.startswith('PROCESSES'))
        first, second = map(int, counts)
        self.assertEqual(first, 100, result.stdout)
        self.assertTrue(115 <= second < 128, result.stdout)

    def test_session_lifetime_limit_and_early_exit(self):
        started = time.monotonic()
        result = self.shell('sleep 60\n', **{real_env('RUN_TIMEOUT'): '3'})
        self.assertLess(time.monotonic() - started, 45)
        self.assertNotEqual(result.returncode, 0)
        self.assertIn(f'session lifetime limit reached (3 s); exit status {result.returncode}', result.stderr)
        self.assertNotIn(self.session_prefix() + '-',
                         subprocess.run(['podman', 'ps', '--all', '--format', '{{.Names}}'],
                                        env=self.env, capture_output=True, text=True).stdout)
        result = self.shell('exit 7\n', **{real_env('RUN_TIMEOUT'): '30'})
        self.assertEqual(result.returncode, 7)
        self.assertNotIn('lifetime limit', result.stderr)

    def test_sensitive_workspace_refused_before_engine(self):
        result = subprocess.run(['bash', str(REAL_WRAPPER), '--hull-shell'], cwd=self.host_home, env=self.env,
                                input='true\n', text=True, capture_output=True, timeout=30)
        self.assertEqual(result.returncode, 1)
        self.assertIn('refusing sensitive workspace ' + str(self.host_home), result.stderr)
        self.assertFalse(self.state.exists())

    def test_explicit_temporary_mounts_and_lifecycle(self):
        exec_tmp = '1' if PROFILE.exec_tmp else '0'
        script = '''python3 - <<'CHECK'
import errno, json, os, pathlib, shutil, stat, subprocess
assert os.environ.get('HULL_CACHE_DIR') == '/hull-cache', os.environ.get('HULL_CACHE_DIR')
assert os.environ.get('HULL_SCRATCH_DIR') == '/hull-scratch', os.environ.get('HULL_SCRATCH_DIR')
assert 'TMPDIR' not in os.environ, os.environ.get('TMPDIR')
exec_tmp = bool(__EXEC_TMP__)
for path, size in (('/tmp', 128 << 20), ('/run', 32 << 20), ('/var/tmp', 64 << 20)):
    mount = json.loads(subprocess.check_output([
        'findmnt', '--json', '--bytes', '--output', 'TARGET,FSTYPE,OPTIONS,SIZE',
        '--target', path]))['filesystems'][0]
    assert mount['target'] == path and mount['fstype'] == 'tmpfs', mount
    options = set(mount['options'].split(','))
    assert {'rw', 'nosuid', 'nodev'} <= options, mount
    if path == '/tmp' and exec_tmp:
        assert 'noexec' not in options, mount
    else:
        assert 'noexec' in options, mount
    assert int(mount['size']) == size, mount
    if path == '/run':
        continue
    directory = pathlib.Path(path)
    assert stat.S_IMODE(directory.stat().st_mode) == 0o1777
    (directory / 'ephemeral-sentinel').write_text('temporary')
    executable = directory / 'hull-test-executable'
    shutil.copy('/bin/true', executable)
    executable.chmod(0o755)
    allowed = path == '/tmp' and exec_tmp
    try:
        subprocess.run([str(executable)], check=True)
    except PermissionError as error:
        assert error.errno == errno.EACCES
        assert not allowed, 'execution denied from ' + path
    else:
        assert allowed, 'execution allowed from ' + path
try:
    with open('/tmp/exhaust', 'wb', buffering=0) as target:
        block = b'x' * (1024 * 1024)
        for _ in range(130):
            target.write(block)
except OSError as error:
    assert error.errno == errno.ENOSPC, error
else:
    raise AssertionError('/tmp exceeded its capacity')
finally:
    os.unlink('/tmp/exhaust')
print('Explicit temporary mount checks passed.')
CHECK
! touch /var/log/hull-test-write 2>/dev/null
'''.replace('__EXEC_TMP__', exec_tmp)
        for isolated in ('', str(self.state)):
            with self.subTest(isolated=isolated):
                env = {real_env('STATE_DIR'): isolated}
                self.assert_success(self.shell(script, **env))
                self.assert_success(self.shell('test ! -e /tmp/ephemeral-sentinel\n'
                                               'test ! -e /var/tmp/ephemeral-sentinel\n', **env))
        home_script = '''python3 - <<'CHECK'
import errno, json, pathlib, shutil, stat, subprocess
exec_tmp = bool(__EXEC_TMP__)
mount = json.loads(subprocess.check_output([
    'findmnt', '--json', '--output', 'TARGET,FSTYPE,OPTIONS', '--target', '/hull-home']))['filesystems'][0]
assert mount['fstype'] != 'tmpfs', mount
home = pathlib.Path('/hull-home')
assert stat.S_IMODE(home.stat().st_mode) == 0o700
options = set(mount['options'].split(','))
assert {'rw', 'nosuid', 'nodev'} <= options, mount
assert ('noexec' not in options) == exec_tmp, mount
executable = home / 'hull-test-executable'
shutil.copy('/bin/true', executable)
executable.chmod(0o755)
try:
    subprocess.run([str(executable)], check=True)
except PermissionError as error:
    assert error.errno == errno.EACCES and not exec_tmp, error
else:
    assert exec_tmp, 'execution allowed from /hull-home'
(home / 'ephemeral-home-sentinel').write_text('temporary')
print('HOME_MOUNT_OK')
CHECK
'''.replace('__EXEC_TMP__', exec_tmp)
        shared_env = {real_env('STATE_DIR'): ''}
        result = self.shell(home_script, **shared_env)
        self.assert_success(result)
        self.assertIn('HOME_MOUNT_OK', result.stdout)
        self.assert_success(self.shell('test ! -e "$HOME/ephemeral-home-sentinel"\n', **shared_env))

    def test_pseudo_terminals_and_device_masks(self):
        probe = r'''import os
import pathlib
import pty
master, slave = pty.openpty()
assert os.ttyname(slave).startswith('/dev/pts/'), os.ttyname(slave)
os.close(master); os.close(slave)
for path in ('/dev/shm', '/run/secrets'):
    assert list(pathlib.Path(path).iterdir()) == [], path
    try:
        (pathlib.Path(path) / 'probe').write_text('x')
    except OSError:
        pass
    else:
        raise AssertionError(path + ' is writable')
print('pty-and-masks-ok')
'''
        result = self.shell('python3 -c ' + shlex.quote(probe) + '\n')
        self.assert_success(result)
        self.assertIn('pty-and-masks-ok', result.stdout)

    def test_toolchain_library_sources_environment_and_read_only_mount(self):
        library = self.host_home / '.local/share/hull-toolchains'
        self.assert_success(self.toolchain('add', str(self.archive_recipe('hello', {'hello': 'hello'}))))
        self.assert_success(self.toolchain('add', str(self.archive_recipe(
            'shadow', {'node': 'fake-node', 'python3': 'fake-python'}, env={}))))
        failing = self.archive_recipe('broken', {'broken': 'broken'}, check=['false'], env={})
        result = self.toolchain('add', str(failing))
        self.assertNotEqual(result.returncode, 0)
        self.assertIn('toolchain check failed for broken', result.stderr)
        self.assertFalse((library / 'broken').exists())
        context = self.native / 'image-context'
        (context / 'opt/imgtool/bin').mkdir(parents=True)
        (context / 'opt/imgtool/bin/imgtool').write_text('#!/bin/sh\necho image-tool\n')
        (context / 'opt/imgtool/bin/imgtool').chmod(0o755)
        (context / 'Containerfile').write_text('FROM scratch\nCOPY opt /opt\n')
        image = 'localhost/hull-toolchain-test-' + uuid.uuid4().hex
        self.addCleanup(subprocess.run, ['podman', 'image', 'rm', '--force', '--ignore', image + ':latest'],
                        env=self.env, capture_output=True, timeout=60)
        self.assert_success(subprocess.run(['podman', 'build', '--tag', image + ':latest', str(context)],
                                           env=self.env, text=True, capture_output=True, timeout=120))
        digest = subprocess.run(['podman', 'image', 'inspect', '--format', '{{.Digest}}', image + ':latest'],
                                env=self.env, text=True, capture_output=True, timeout=60).stdout.strip()
        recipe = self.native / 'imgtool.json'
        recipe.write_text(json.dumps({'schema': 1, 'name': 'imgtool', 'version': '1', 'default': False,
                                      'source': {'image': image + '@' + digest, 'path': '/opt/imgtool'},
                                      'check': ['imgtool']}))
        self.assert_success(self.toolchain('add', str(recipe)))
        listing = self.toolchain('list')
        self.assert_success(listing)
        for name in ('hello', 'shadow', 'imgtool'):
            self.assertIn(name + '\t', listing.stdout)
        result = self.shell('''test "$(hello a)" = hello-a
test "$HELLO_HOME" = /toolchains/hello
test "$(command -v node)" = /usr/local/bin/node
test "$(command -v python3)" = /usr/bin/python3
test "$(. /toolchains/shadow/env.sh && node b)" = fake-node-b
test "$(. /toolchains/imgtool/env.sh && imgtool)" = image-tool
if command -v imgtool; then exit 9; fi
grep -q 'hello 1' /toolchains/toolchains.md
python3 -c 'import json; assert [t["name"] for t in json.load(open("/toolchains/index.json"))["toolchains"]] == ["hello", "imgtool", "shadow"]'
if touch /toolchains/new 2>/dev/null; then exit 10; fi
if rm /toolchains/hello/bin/hello 2>/dev/null; then exit 11; fi
test -x /toolchains/hello/bin/hello
echo toolchains-ok
''')
        self.assert_success(result)
        self.assertIn('toolchains-ok', result.stdout)
        self.assert_success(self.toolchain('remove', 'imgtool'))
        self.assertFalse((library / 'imgtool').exists())

    def test_toolchain_library_can_be_omitted(self):
        result = self.shell('test ! -e /toolchains\necho omitted\n', **{real_env('TOOLCHAINS'): '0'})
        self.assert_success(result)
        self.assertIn('omitted', result.stdout)

    def test_runtime_permissions_are_measured_separately(self):
        script = '''python3 - <<'CHECK'
import json, os, pathlib, stat, tempfile
mask = os.umask(0)
os.umask(mask)
config = pathlib.Path(os.environ[__CONFIG_ENV__])
assert stat.S_IMODE(config.stat().st_mode) == 0o700
with tempfile.TemporaryDirectory(dir=config) as directory:
    root = pathlib.Path(directory)
    file = root / 'file'
    file.write_text('synthetic')
    child = root / 'directory'
    child.mkdir()
    file_mode = stat.S_IMODE(file.stat().st_mode)
    directory_mode = stat.S_IMODE(child.stat().st_mode)
    assert file_mode == 0o666 & ~mask
    assert directory_mode == 0o777 & ~mask
    assert file.stat().st_uid == os.getuid()
    print(json.dumps({'umask': oct(mask), 'file': oct(file_mode),
                      'directory': oct(directory_mode)}))
CHECK
'''.replace('__CONFIG_ENV__', repr(PROFILE.config_dir_env))
        for isolated in ('', str(self.state)):
            for mask in (0o022, 0o002):
                with self.subTest(isolated=isolated, host_umask=oct(mask)):
                    result = self.shell(script, caller_umask=mask,
                                        **{real_env('STATE_DIR'): isolated})
                    self.assert_success(result)
                    source = (self.state if isolated else self.host_home) / PROFILE.config_home
                    self.assertEqual(source.stat().st_mode & 0o777, 0o700)

    def test_mount_boundary_identity_and_persistence(self):
        sentinel = self.base / 'outside-sentinel'
        sentinel.write_text('outside')
        gitconfig = self.host_home / '.gitconfig'
        gitconfig.write_text('[user]\n\tname = Runtime Test\n')
        for isolated in ('', str(self.state)):
            with self.subTest(isolated=isolated):
                shared_lines = []
                for shared in PROFILE.shared_dirs:
                    shared_lines.append(f'test -d "$HOME/{shared}"')
                    shared_lines.append(f'test -w "$HOME/{shared}"')
                    shared_lines.append(f'printf shared > "$HOME/{shared}/persistent-shared"')
                script = '''test "$PWD" = __PROJECT__
test ! -e __SENTINEL__
test ! -e "$HOME/.gitconfig"
! touch /usr/hull-test-write 2>/dev/null
printf owned > owned-file
printf persistent > "$__CONFIG_ENV__/persistent"
printf temporary > /tmp/ephemeral-sentinel
test ! -S /run/podman/podman.sock
test -z "${CONTAINER_HOST:-}"
__SHARED__
'''.replace('__PROJECT__', shlex.quote(str(self.project))).replace(
                    '__SENTINEL__', shlex.quote(str(sentinel))).replace(
                    '__CONFIG_ENV__', PROFILE.config_dir_env).replace(
                    '__SHARED__', '\n'.join(shared_lines))
                env = {real_env('STATE_DIR'): isolated}
                self.assert_success(self.shell(script, **env))
                self.assertEqual((self.project / 'owned-file').stat().st_uid, os.getuid())
                source = (self.state if isolated else self.host_home) / PROFILE.config_home
                self.assertEqual((source / 'persistent').read_text(), 'persistent')
                shared_root = self.state if isolated else self.host_home
                for shared in PROFILE.shared_dirs:
                    self.assertEqual((shared_root / shared / 'persistent-shared').read_text(), 'shared')
                checks = [f'test "$(cat "${PROFILE.config_dir_env}/persistent")" = persistent']
                for shared in PROFILE.shared_dirs:
                    checks.append(f'test "$(cat "$HOME/{shared}/persistent-shared")" = shared')
                checks.extend(['test ! -e /tmp/ephemeral-sentinel', 'test ! -e "$HOME/.gitconfig"'])
                self.assert_success(self.shell('\n'.join(checks) + '\n', **env))
                self.assertEqual(source.stat().st_mode & 0o777, 0o700)
        self.assertEqual(gitconfig.read_text(), '[user]\n\tname = Runtime Test\n')

    def test_shared_state_ephemeral_home_ignores_image_layer_leftovers(self):
        first_component = Path(PROFILE.config_home).parts[0]
        context = self.base / 'image-leftover-context'
        context.mkdir()
        image = self.build_fixture(
            context,
            'USER root\n'
            f'RUN mkdir -p /hull-home/{first_component} && chmod 0700 /hull-home/{first_component} '
            f"&& printf 'image leftover' > /hull-home/{first_component}/baked-sentinel\n")
        parent_check = ''
        if len(Path(PROFILE.config_home).parts) > 1:
            parent = Path(PROFILE.config_home).parent
            parent_check = f'test -x "$HOME/{parent}"'
        shared_checks = []
        for shared in PROFILE.shared_dirs:
            parent = Path(shared).parent
            if str(parent) != '.':
                shared_checks.append(f'test -x "$HOME/{parent}"')
            shared_checks.extend([
                f'test -d "$HOME/{shared}"',
                f'test -w "$HOME/{shared}"',
                f'printf shared > "$HOME/{shared}/.runtime-shared-sentinel"',
            ])
        script = '''test "$(id -u)" != 0
test "$HOME" = /hull-home
test "$(findmnt -n -o FSTYPE -T /hull-home)" != tmpfs
test ! -e "$HOME/__FIRST__/baked-sentinel"
__PARENT__
test -d "$__CONFIG_ENV__"
test -w "$__CONFIG_ENV__"
printf writable > "$__CONFIG_ENV__/nested-write"
test "$(cat "$__CONFIG_ENV__/nested-write")" = writable
printf ephemeral > "$HOME/ephemeral-home-file"
test ! -e "$HOME/.npm"
__SHARED__
'''.replace('__FIRST__', first_component).replace('__PARENT__', parent_check).replace(
            '__CONFIG_ENV__', PROFILE.config_dir_env).replace(
            '__SHARED__', '\n'.join(shared_checks))
        env = {real_env('IMAGE'): image, real_env('STATE_DIR'): ''}
        result = self.shell(script, **env)
        self.assert_success(result)
        for shared in PROFILE.shared_dirs:
            self.assertEqual((self.host_home / shared / '.runtime-shared-sentinel').read_text(), 'shared')
        self.assert_success(self.shell('test ! -e "$HOME/ephemeral-home-file"\n', **env))

    def test_storage_classes_cache_scratch_overlays_readonly_and_agents_dir(self):
        check_exec = '''python3 - <<'CHECK'
import errno, json, pathlib, shutil, subprocess
cache_mount = json.loads(subprocess.check_output([
    'findmnt', '--json', '--output', 'TARGET,FSTYPE,OPTIONS', '--target', '/hull-cache']))['filesystems'][0]
scratch_mount = json.loads(subprocess.check_output([
    'findmnt', '--json', '--output', 'TARGET,FSTYPE,OPTIONS', '--target', '/hull-scratch']))['filesystems'][0]
assert cache_mount['fstype'] != 'tmpfs' and 'noexec' in cache_mount['options'].split(','), cache_mount
assert scratch_mount['fstype'] != 'tmpfs', scratch_mount
cache_bin = pathlib.Path('/hull-cache/denied-bin')
shutil.copy('/bin/true', cache_bin)
cache_bin.chmod(0o755)
try:
    subprocess.run([str(cache_bin)], check=True)
except PermissionError as error:
    assert error.errno == errno.EACCES
else:
    raise AssertionError('execution allowed from /hull-cache')
cache_bin.unlink()
pathlib.Path('/hull-cache/project-sentinel').write_text('project-a')
scratch_bin = pathlib.Path('/hull-scratch/run-bin')
shutil.copy('/bin/true', scratch_bin)
scratch_bin.chmod(0o755)
if 'noexec' not in scratch_mount['options'].split(','):
    subprocess.run([str(scratch_bin)], check=True)
pathlib.Path('/hull-scratch/ephemeral').write_text('gone')
print('STORAGE_EXEC_OK')
CHECK
'''
        shared_env = {real_env('STATE_DIR'): ''}
        res_a1 = self.shell(check_exec, **shared_env)
        self.assert_success(res_a1)
        self.assertIn('STORAGE_EXEC_OK', res_a1.stdout)
        scratch_root = self.host_home / '.local/state/hull/scratch'
        self.assertEqual(list(scratch_root.glob('session.*')), [])
        res_a2 = self.shell('test "$(cat /hull-cache/project-sentinel)" = project-a\n'
                            'test ! -e /hull-scratch/ephemeral\n', **shared_env)
        self.assert_success(res_a2)
        other_project = self.base / f'other-project-{secrets.token_hex(3)}'
        other_project.mkdir()
        res_b = subprocess.run(['bash', str(REAL_WRAPPER), '--hull-shell'], cwd=other_project,
                               env=self.env | shared_env,
                               input='set -Eeuo pipefail\ntest ! -e /hull-cache/project-sentinel\n',
                               text=True, capture_output=True, timeout=90)
        self.assert_success(res_b)
        res_iso1 = self.shell('test ! -e /hull-cache/project-sentinel\n'
                              'printf iso-cache > "$HOME/.cache/probe"\n'
                              'printf iso-npm > "$HOME/.npm/probe"\n')
        self.assert_success(res_iso1)
        self.assertFalse((self.state / '.cache/probe').exists())
        self.assertFalse((self.state / '.npm/probe').exists())
        res_iso2 = self.shell('test "$(cat "$HOME/.cache/probe")" = iso-cache\n'
                              'test "$(cat "$HOME/.npm/probe")" = iso-npm\n')
        self.assert_success(res_iso2)
        res_ro = self.shell('test ! -e /hull-cache/project-sentinel\n'
                            'printf ro-scratch > /hull-cache/ro-temp\n',
                            **shared_env, **{real_env('READONLY_STATE'): '1'})
        self.assert_success(res_ro)
        res_after_ro = self.shell('test "$(cat /hull-cache/project-sentinel)" = project-a\n'
                                  'test ! -e /hull-cache/ro-temp\n', **shared_env)
        self.assert_success(res_after_ro)
        agents = self.host_home / '.agents'
        agents.mkdir(mode=0o700)
        (agents / 'skill.md').write_text('global-skill')
        self.assert_success(self.shell('test ! -e "$HOME/.agents/skill.md"\n', **shared_env))
        res_agents = self.shell('test "$(cat "$HOME/.agents/skill.md")" = global-skill\n'
                                '! printf denied > "$HOME/.agents/escape" 2>/dev/null\n',
                                **shared_env, **{real_env('AGENTS_DIR'): '1'})
        self.assert_success(res_agents)
        self.assertFalse((agents / 'escape').exists())

    def test_isolated_profiles_do_not_import_or_merge(self):
        shared = self.host_home / PROFILE.config_home
        shared.mkdir(mode=0o700, parents=True)
        (shared / 'host-sentinel').write_text('synthetic')
        script = '''test ! -e "$__CONFIG_ENV__/host-sentinel"
printf isolated > "$HOME/isolated-marker"
'''.replace('__CONFIG_ENV__', PROFILE.config_dir_env)
        self.assert_success(self.shell(script))
        script = '''test -e "$__CONFIG_ENV__/host-sentinel"
test ! -e "$HOME/isolated-marker"
'''.replace('__CONFIG_ENV__', PROFILE.config_dir_env)
        self.assert_success(self.shell(script, **{real_env('STATE_DIR'): ''}))
        self.assertEqual((self.state / 'isolated-marker').read_text(), 'isolated')
        self.assertEqual((shared / 'host-sentinel').read_text(), 'synthetic')

    def test_toolchain_state_persists_between_shared_sessions(self):
        host_openspec = self.host_home / '.config/openspec'
        host_openspec.mkdir(mode=0o700, parents=True)
        (host_openspec / 'host-sentinel').write_text('synthetic')
        shared_env = {real_env('STATE_DIR'): ''}
        self.assert_success(self.shell('true\n', **shared_env))
        library = self.host_home / '.local/share/hull-toolchains'
        entry = {'name': 'spec', 'version': '1.0', 'default': False, 'commands': [], 'path': [], 'env': {},
                 'requires': [], 'notes': [], 'check': ['true'], 'source': [],
                 'verified': {'base': 'x', 'date': '2026-12-08'}}
        (library / 'spec').mkdir()
        (library / 'spec/toolchain.json').write_text(json.dumps({**entry, 'schema': 3, 'state': ['.config/openspec']}))
        (library / 'index.json').write_text(json.dumps({'schema': 1, 'toolchains': [entry]}))
        self.assert_success(self.shell('test ! -e "$HOME/.config/openspec/host-sentinel"\n'
                                       'printf persisted > "$HOME/.config/openspec/config.json"\n',
                                       **shared_env))
        self.assert_success(self.shell('test "$(cat "$HOME/.config/openspec/config.json")" = persisted\n'
                                       'test ! -e "$HOME/.config/openspec/host-sentinel"\n', **shared_env))
        source = self.host_home / '.config/hull-toolchain-state/spec/.config/openspec'
        self.assertEqual((source / 'config.json').read_text(), 'persisted')
        self.assertEqual(source.stat().st_mode & 0o777, 0o700)
        self.assertEqual(sorted(path.name for path in host_openspec.iterdir()), ['host-sentinel'])

    def test_real_worktree_and_outside_metadata(self):
        repo = self.base / 'main'
        subprocess.run(['git', 'init', '-q', str(repo)], check=True, env=self.env)
        subprocess.run(['git', '-C', str(repo), '-c', 'user.name=Test', '-c', 'user.email=test@example.invalid',
                        'commit', '--allow-empty', '-qm', 'initial'], check=True, env=self.env)
        worktree = self.base / 'worktree'
        subprocess.run(['git', '-C', str(repo), 'worktree', 'add', '-qb', 'test', str(worktree)],
                       check=True, env=self.env)
        self.project = worktree
        self.assert_success(self.shell('git status --porcelain\ngit worktree list\n'
                                       'printf sibling > ../sibling-file\n', '--hull-git-worktree'))
        self.assertEqual((self.base / 'sibling-file').read_text(), 'sibling')
        self.assertNotEqual(self.shell('git status --porcelain\n').returncode, 0)

    def test_ca_mount_and_environment(self):
        bundle = self.native / 'synthetic-ca.pem'
        bundle.write_text('synthetic bundle, no TLS request')
        for isolated in ('', str(self.state)):
            env = {real_env('STATE_DIR'): isolated}
            self.assert_success(self.shell(
                'test ! -e /hull-home/ca/bundle.pem\n'
                'test -z "${SSL_CERT_FILE:-}${REQUESTS_CA_BUNDLE:-}${CURL_CA_BUNDLE:-}${NODE_EXTRA_CA_CERTS:-}"\n',
                **env))
            if isolated:
                (self.state / 'ca').mkdir(mode=0o700, exist_ok=True)
            script = '''for variable in SSL_CERT_FILE REQUESTS_CA_BUNDLE CURL_CA_BUNDLE NODE_EXTRA_CA_CERTS; do
                test "${!variable}" = /hull-home/ca/bundle.pem
            done
            test "$(cat /hull-home/ca/bundle.pem)" = 'synthetic bundle, no TLS request'
            ! printf denied >> /hull-home/ca/bundle.pem
            '''
            self.assert_success(self.shell(script, **env, **{real_env('TRUST_HOST_CA'): '1',
                                                             real_env('CA_BUNDLE'): str(bundle)}))
        self.assertEqual(bundle.read_text(), 'synthetic bundle, no TLS request')

    def test_exit_code_and_concurrent_sessions(self):
        for status in (23, 125):
            self.assertEqual(self.shell(f'exit {status}\n').returncode, status)
        first = subprocess.Popen(['bash', str(REAL_WRAPPER), '--hull-shell'], cwd=self.project,
                                 env=self.env, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                                 stderr=subprocess.PIPE, text=True)
        try:
            first.stdin.write('echo ready\nread -r finish\n')
            first.stdin.flush()
            self.assertEqual(first.stdout.readline().strip(), 'ready')
            self.assert_success(self.shell('printf second\n'))
            self.assertIsNone(first.poll())
            first.stdin.write('finish\n')
            first.stdin.close()
            self.assertEqual(first.wait(timeout=30), 0)
        finally:
            if first.poll() is None:
                first.terminate()
                first.wait(timeout=15)
            first.stdout.close()
            first.stderr.close()
            if not first.stdin.closed:
                first.stdin.close()

    def start_ready_shell(self, script, isolated):
        proc = subprocess.Popen(['bash', str(REAL_WRAPPER), '--hull-shell'], cwd=self.project,
                                env=self.env | {real_env('STATE_DIR'): isolated},
                                stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                                stderr=subprocess.PIPE, text=True)
        identity = []

        def finish():
            if proc.poll() is None:
                proc.terminate()
            if proc.stdin is not None and proc.stdin.closed:
                proc.stdin = None
            try:
                proc.communicate(timeout=25)
            except subprocess.TimeoutExpired:
                proc.kill()
                proc.communicate(timeout=5)
            if identity:
                result = subprocess.run(['podman', 'rm', '--force', '--time', '0', '--ignore', identity[0]],
                                        env=self.env, text=True, capture_output=True, timeout=10)
                self.assert_success(result)

        self.addCleanup(finish)
        proc.stdin.write(script)
        proc.stdin.flush()
        with selectors.DefaultSelector() as selector:
            selector.register(proc.stdout, selectors.EVENT_READ)
            self.assertTrue(selector.select(timeout=15), 'shell did not announce readiness')
        ready = proc.stdout.readline().strip().split()
        self.assertEqual(ready[:1], ['ready'])
        result = subprocess.run(['podman', 'inspect', '--format', '{{.Id}}', ready[1]],
                                env=self.env, text=True, capture_output=True, timeout=10)
        self.assert_success(result)
        identity.append(result.stdout.strip())
        return proc, identity[0]

    def test_bounded_signal_shutdown_preserves_other_session(self):
        for isolated in ('', str(self.state)):
            other, other_id = self.start_ready_shell(
                'printf "ready %s\\n" "$HOSTNAME"\nread -r finish\n', isolated)
            for ignore in (False, True):
                for name, status in (('TERM', 143), ('INT', 130), ('HUP', 129)):
                    with self.subTest(isolated=isolated, ignore=ignore, signal=name):
                        (self.project / 'received').unlink(missing_ok=True)
                        handler = ("trap '' TERM INT HUP\n" if ignore else
                                   f"trap 'printf {name} > received; exit 0' TERM INT HUP\n")
                        proc, container = self.start_ready_shell(
                            handler + 'printf "ready %s\\n" "$HOSTNAME"\n'
                            'while :; do read -r -t 0.2 ignored || true; done\n', isolated)
                        started = time.monotonic()
                        proc.send_signal(getattr(signal, 'SIG' + name))
                        stdout, stderr = proc.communicate(timeout=25)
                        self.assertEqual(proc.returncode, status, stdout + stderr)
                        if ignore:
                            self.assertFalse((self.project / 'received').exists())
                        else:
                            self.assertEqual((self.project / 'received').read_text(), name)
                        self.assertLess(time.monotonic() - started, 22)
                        exists = subprocess.run(['podman', 'container', 'exists', container],
                                                env=self.env, capture_output=True, timeout=10)
                        self.assertEqual(exists.returncode, 1, stdout + stderr)
                        self.assertIsNone(other.poll())
                        running = subprocess.run(['podman', 'inspect', '--format', '{{.State.Running}}', other_id],
                                                 env=self.env, text=True, capture_output=True, timeout=10)
                        self.assert_success(running)
                        self.assertEqual(running.stdout.strip(), 'true')
            other.stdin.write('finish\n')
            other.stdin.close()
            self.assertEqual(other.wait(timeout=25), 0)

    def test_session_carries_only_the_ownership_label(self):
        script = '''
for i in $(seq 1 100); do test -e "$PWD/ready" && break; sleep 0.1; done
'''
        process = subprocess.Popen(['bash', str(REAL_WRAPPER), '--hull-shell'], stdin=subprocess.PIPE,
                                   stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True,
                                   env=self.env, cwd=self.project)
        try:
            deadline = time.monotonic() + 60
            ids = ''
            while time.monotonic() < deadline and not ids:
                ids = self.owned_ids()
                time.sleep(0.2)
            self.assertTrue(ids, 'session container not found by its ownership label')
            labels = self.engine('inspect', '--format', '{{json .Config.Labels}}', ids.split()[0]).stdout
            keys = [key for key in json.loads(labels) if key.startswith(PROFILE.label_namespace)]
            self.assertEqual(keys, [PROFILE.label('session')])
            (self.project / 'ready').write_text('')
            out, err = process.communicate('set -e\n' + script + 'exit 7\n', timeout=60)
        finally:
            if process.poll() is None:
                process.kill()
                process.wait()
        self.assertEqual(process.returncode, 7, err)
        self.assertEqual(self.owned_ids(all_states=True), '')

    def test_concurrent_reservation_with_stopped_container(self):
        self.unique_project()
        # Prepare the host guest directories once, as previous sessions would have,
        # so the concurrent starts exercise container reservation only.
        self.assert_success(self.shell('true\n'))
        stopped = self.engine('create', '--name', self.project.name + '-08',
                              '--entrypoint', '/bin/true', IMAGE)
        self.assertEqual(stopped.returncode, 0, stopped.stderr)
        stopped_id = stopped.stdout.strip()
        self.addCleanup(self.engine, 'rm', '--force', '--ignore', stopped_id)
        processes = []
        for index in range(2):
            process = self.start_shell(f'touch ready-{index}\n'
                                       'while test ! -e release; do sleep 0.05; done\n')
            processes.append(process)
        for index, process in enumerate(processes):
            self.wait_file(self.project / f'ready-{index}', process)
        self.assertEqual(set(self.session_names()),
                         {self.project.name + suffix for suffix in ('-08', '-9', '-10')})
        (self.project / 'release').touch()
        for process in processes:
            out, err = process.communicate(timeout=30)
            self.assertEqual(process.returncode, 0, out + err)
        self.assertEqual(self.session_names(), [self.project.name + '-08'])

    def test_nonterminal_input_exit_status_and_pty(self):
        self.unique_project()
        result = self.pipe_shell('test ! -t 0\nprintf "pipe payload\\n"\nexit 125\n')
        self.assertEqual(result.returncode, 125, result.stdout + result.stderr)
        self.assertIn('pipe payload\n', result.stdout)
        self.assertEqual(self.session_names(), [])
        source = self.base / 'commands.sh'
        source.write_text('test ! -t 0\nprintf "file payload\\n"\n')
        with source.open() as stream:
            result = subprocess.run(['bash', str(REAL_WRAPPER), '--hull-shell'],
                                    stdin=stream, capture_output=True, text=True,
                                    env=self.env, cwd=self.project, timeout=60)
        self.assert_success(result)
        self.assertIn('file payload\n', result.stdout)
        self.assert_success(terminal_shell(
            ['bash', str(REAL_WRAPPER), '--hull-shell'], 'test -t 0\ntest -t 1', self.env, self.project))
        result = subprocess.run(
            ['bash', str(REAL_WRAPPER), '--hull-shell', '-c',
             'printf "[%s][%s]" "$1" "$2"; exit 7', 'bash', 'with space', ''],
            cwd=self.project, env=self.env, stdin=subprocess.DEVNULL,
            capture_output=True, text=True, timeout=60)
        self.assertEqual(result.returncode, 7, result.stdout + result.stderr)
        self.assertEqual(result.stdout, '[with space][]')

    def test_containerized_caller_with_remapped_socket(self):
        query = subprocess.run(
            ['podman', '--remote', '--url', 'unix://' + self.launch_socket(),
             'info', '--format', '{{.Host.RemoteSocket.Path}}'],
            env=self.env, capture_output=True, text=True, timeout=20)
        if query.returncode != 0:
            self.skipTest('requires a Unix launch service socket')
        host_socket = query.stdout.strip().removeprefix('unix://')
        if not host_socket.startswith('/'):
            self.skipTest('requires a Unix launch service socket')
        visible = '/run/hull-test-service/socket.sock'
        self.assertNotEqual(host_socket, visible)
        base_cmd = ['podman', 'run', '--rm', '--interactive', '--read-only', '--userns=keep-id',
                    '--user', f'{os.getuid()}:{os.getgid()}',
                    '--volume', f'{REAL_ROOT}:{REAL_ROOT}:ro',
                    '--volume', f'{self.base}:{self.base}:rw',
                    '--volume', f'{self.native}:{self.native}:rw',
                    '--volume', f'{host_socket}:{visible}:rw',
                    '--workdir', str(self.project),
                    '--env', 'CONTAINER_HOST=unix://' + visible,
                    '--env', 'HOME=' + str(self.host_home),
                    '--env', f"{PROFILE.config_dir_env}={self.state}",
                    '--env', f"{real_env('IMAGE')}={IMAGE}",
                    '--env', f"{real_env('NETWORK')}=unrestricted",
                    '--env', f"{real_env('MAINTENANCE')}=1",
                    '--env', f"{real_env('ENGINE')}=0",
                    '--entrypoint', '/bin/bash']
        result = subprocess.run(
            [*base_cmd, IMAGE, str(REAL_WRAPPER), '--hull-shell'],
            input='set -e\ntest ! -S /run/podman/podman.sock\n'
                  'test -z "${CONTAINER_HOST+x}"\ntest -z "${DOCKER_HOST+x}"\n'
                  'printf nested > nested-file\n',
            capture_output=True, text=True, timeout=90)
        self.assert_success(result)
        self.assertEqual((self.project / 'nested-file').read_text(), 'nested')
        self.assertEqual((self.project / 'nested-file').stat().st_uid, os.getuid())

    def test_profile_cache_and_scratch_directories(self):
        if not PROFILE.cache_dirs and not PROFILE.scratch_dirs:
            self.skipTest('the profile declares no cache_dirs or scratch_dirs')
        self.unique_project()
        shared_env = {real_env('STATE_DIR'): ''}
        for item in PROFILE.cache_dirs:
            path = item['path']
            executable = bool(item.get('exec'))
            marker = secrets.token_hex(8)
            with self.subTest(cache=path):
                script = '''
set -eu
test -d "$HOME/__PATH__"
test -w "$HOME/__PATH__"
printf %s __MARKER__ > "$HOME/__PATH__/sentinel"
cp /bin/true "$HOME/__PATH__/exec-probe"
chmod 700 "$HOME/__PATH__/exec-probe"
if "$HOME/__PATH__/exec-probe" >/dev/null 2>&1; then echo EXEC_ALLOWED; else echo EXEC_DENIED; fi
'''.replace('__PATH__', path).replace('__MARKER__', marker)
                result = self.shell(script, **shared_env)
                self.assert_success(result)
                self.assertIn('EXEC_ALLOWED' if executable else 'EXEC_DENIED', result.stdout)
                self.assertFalse((self.host_home / path).exists())
                cache_root = self.host_home / '.cache/hull/projects'
                sentinels = [p.read_text() for p in cache_root.glob('*/shared/dirs/*/sentinel')]
                self.assertIn(marker, sentinels)
                result = self.shell(f'test "$(cat "$HOME/{path}/sentinel")" = {marker}', **shared_env)
                self.assert_success(result)
        for path in PROFILE.scratch_dirs:
            marker = secrets.token_hex(8)
            with self.subTest(scratch=path):
                script = '''
set -eu
test -d "$HOME/__PATH__"
test -w "$HOME/__PATH__"
printf %s __MARKER__ > "$HOME/__PATH__/sentinel"
'''.replace('__PATH__', path).replace('__MARKER__', marker)
                self.assert_success(self.shell(script, **shared_env))
                self.assertFalse((self.host_home / path).exists())
                self.assert_success(self.shell(f'test ! -e "$HOME/{path}/sentinel"\n', **shared_env))

    def test_toolchain_cannot_set_agent_variables(self):
        variables = [PROFILE.config_dir_env]
        protected = next((name for name in PROFILE.protected_env if not name.endswith('_')), None)
        if protected is not None:
            variables.append(protected)
        for variable in variables:
            with self.subTest(variable=variable):
                recipe = self.archive_recipe(
                    'hostile', {'hostile': 'hostile'}, env={variable: {'value': 'hostile'}})
                result = self.toolchain('add', str(recipe))
                self.assertNotEqual(result.returncode, 0, result.stdout + result.stderr)
                self.assertIn(variable + ' is protected', result.stdout + result.stderr)
        recipe = self.archive_recipe('noisy', {'noisy': 'noisy'}, env={'NOISY_HOME': {'toolchain': ''}})
        self.assert_success(self.toolchain('add', str(recipe)))
        lines = ['test "$NOISY_HOME" = /toolchains/noisy',
                 f'test "${PROFILE.config_dir_env}" = /hull-home/{PROFILE.config_home}']
        if protected is not None:
            lines.append(f'test "${{{protected}:-}}" != hostile')
        lines.append('echo settings-ok')
        result = self.shell('\n'.join(lines) + '\n')
        self.assert_success(result)
        self.assertIn('settings-ok', result.stdout)


if __name__ == '__main__':
    unittest.main()
