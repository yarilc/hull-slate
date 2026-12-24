"""Shared launcher tests: the core (launcher/core.sh) through the thin entry script.

The tests run against a private fixture root (tests/sandbox_profile.py) with a
fixture agent part, never the checkout's own profile, so every wrapper runs the
same cases. The fixture shell profile mirrors the reference shell; agent-only
paths use the fixture agent profile. The engine is the shared fake
(tests/fake_podman.py).
"""
import atexit
import hashlib
import json
import itertools
import os
from pathlib import Path
import stat
import sys
import subprocess
import tempfile
import time
import signal
import re
import shutil
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parent))
from sandbox_profile import SHELL_FIXTURE, fixture_root  # noqa: E402

TESTS = Path(__file__).resolve().parent
# A private fixture root with the shell fixture: shared code, launcher and fixture agent part.
ROOT = fixture_root(SHELL_FIXTURE)
atexit.register(shutil.rmtree, ROOT, True)
WRAPPER = ROOT / 'fixture-shell.sh'
OWNED_ID = 'a' * 64
FAKE = (TESTS / 'fake_podman.py').read_text()

# SELinux host tools for an engine that reports SELinux enabled. Contexts live in
# the FAKE_CONTEXTS JSON file (realpath -> context; unlisted paths are default_t);
# chcon updates it; findmnt reports a fixed context below FAKE_FIXED_CONTEXT.
# Every query and label change is logged to FAKE_LOG.selinux; other stat formats
# run the real stat.
SELINUX_TOOL = r'''#!/usr/bin/env python3
import json, os, sys
args = sys.argv[1:]
name = os.path.basename(sys.argv[0])
store = os.environ.get('FAKE_CONTEXTS', '')

def log(entry):
    with open(os.environ['FAKE_LOG'] + '.selinux', 'a') as handle:
        handle.write(json.dumps(entry) + '\n')

def contexts():
    return json.loads(open(store).read()) if store and os.path.exists(store) else {}

if name == 'stat' and args[:2] == ['-c', '%C']:
    path = os.path.realpath(args[-1])
    log(['stat', path])
    # A file created in a labeled directory inherits its label.
    values, ancestor = contexts(), path
    while ancestor not in values and ancestor != '/':
        ancestor = os.path.dirname(ancestor)
    print(values.get(ancestor, 'unconfined_u:object_r:default_t:s0'))
elif name == 'stat':
    own = os.path.realpath(sys.argv[0])
    for directory in os.environ['PATH'].split(':'):
        candidate = os.path.join(directory, 'stat')
        if os.path.realpath(candidate) != own and os.access(candidate, os.X_OK):
            os.execv(candidate, ['stat', *args])
    sys.exit(127)
elif name == 'findmnt':
    path = os.path.realpath(args[-1])
    if 'FSTYPE' in args:
        print(os.environ.get('FAKE_FSTYPE', 'ext4'))
        sys.exit(0)
    log(['findmnt', path])
    fixed = os.environ.get('FAKE_FIXED_CONTEXT', '')
    prefixes = [p.rstrip('/') + '/' for p in fixed.split(':') if p]
    print('rw,relatime,context="system_u:object_r:nfs_t:s0"' if any((path + '/').startswith(p) for p in prefixes)
          else 'rw,relatime,seclabel')
elif name == 'chcon':
    path = os.path.realpath(args[-1])
    log(['chcon', *args[:-1], path, not any(os.scandir(path)) if os.path.isdir(path) else None])
    if os.environ.get('FAKE_CHCON_STATUS', '0') != '0':
        print('chcon: failed to change context of ' + repr(args[-1]) + ': Permission denied', file=sys.stderr)
        sys.exit(int(os.environ['FAKE_CHCON_STATUS']))
    values = contexts()
    values[path] = 'unconfined_u:object_r:' + args[args.index('-t') + 1] + ':' + args[args.index('-l') + 1]
    with open(store, 'w') as handle:
        handle.write(json.dumps(values))
'''
SHARED_LABEL = 'system_u:object_r:container_file_t:s0'

# The test timeout(1) (design D2 of speed-up-launcher-tests): it logs the nominal
# bound of every call to FAKE_LOG.timeout and shortens it, by FAKE_TIMEOUT_SCALE,
# only for the podman subcommands listed in FAKE_STALL, so a test asserts the
# bound instead of waiting it out. Other calls keep their bounds. --version runs
# the real GNU timeout; any other argument form fails like an unknown engine call.
TIMEOUT_SHIM = r'''#!/usr/bin/env python3
import json, os, sys
args = sys.argv[1:]
own = os.path.realpath(sys.argv[0])
real = next(candidate for candidate in (os.path.join(d, 'timeout') for d in os.environ['PATH'].split(':'))
            if os.path.realpath(candidate) != own and os.access(candidate, os.X_OK))
if args == ['--version']:
    os.execv(real, [real, *args])
if (len(args) < 3 or not args[0].startswith('--kill-after=') or not args[0].endswith('s')
        or not args[1].endswith('s') or args[2] != 'podman'):
    print('test timeout: unsupported arguments: ' + ' '.join(args), file=sys.stderr)
    sys.exit(99)
kill_after, duration, command = args[0][len('--kill-after='):], args[1], args[2:]
with open(os.environ['FAKE_LOG'] + '.timeout', 'a') as log:
    log.write(json.dumps([kill_after, duration, command]) + '\n')
kill_seconds, seconds = float(kill_after[:-1]), float(duration[:-1])
if command[1:2] and command[1] in os.environ.get('FAKE_STALL', '').split(','):
    scale = float(os.environ.get('FAKE_TIMEOUT_SCALE', '10'))
    kill_seconds, seconds = kill_seconds / scale, seconds / scale
os.execv(real, [real, '--kill-after=%gs' % kill_seconds, '%gs' % seconds, *command])
'''


# Shared accept/reject table for the Bash wrapper and network/agent_budgets.py.
BUDGET_REJECTIONS = {
    'MEMORY_LIMIT': ('', ' ', '0', '0g', '-1', '-1g', 'max', '4', '4t', '4gb', '1.5g', '04g', 'abc', '2000000g'),
    'CPU_LIMIT': ('', '0', '0.0', '0.0000', '-1', 'max', '1.5555', '1.', '.5', '1025', 'two', ' 2'),
    'PIDS_LIMIT': ('', '0', '-1', 'max', '4194305', '01', '1.5', 'x'),
    'RUN_TIMEOUT': ('-1', '1.5', 'x', '01', '2147483648', ' 5'),
}
BUDGET_ACCEPTED = {
    'MEMORY_LIMIT': ('1k', '4g', '4G', '512m', '1048576k', '1048576g'),
    'CPU_LIMIT': ('0.001', '2', '1.5', '1024', '02', '3.25'),
    'PIDS_LIMIT': ('1', '512', '4194304'),
    'RUN_TIMEOUT': ('0', '1', '2147483647'),
}

# Kernel versions for the process-budget mechanism (cgroup, rlimit from Linux 5.14, none).
BUDGET_KERNELS = ('6.6.87.2-microsoft-standard-WSL2', '5.14', '5.14.0-427.13.1.el9_4.x86_64',
                  '5.15.0-91-generic', '6.8.9+deb13', '10.0', '5.140', '5.13.19', '5.10.0-28-amd64',
                  '4.18.0-553.el8_10.x86_64', '5.9', '', '5', '5.', 'x5.14', ' 5.14', '5.14 x',
                  '5.14-\x1b[0m', '5.14/x', '5.x', '12345.1', '5.14.0-\xe9')


def build_inputs_hash(root, extra=()):
    """The launcher's build-inputs-hash rule (docs/launcher-contract.md, Build hash)."""
    lines, seen = '', set()
    for relative in ('Containerfile', '.containerignore', 'network/relay.py', 'network/mux.py', *extra):
        if relative in seen:
            continue
        seen.add(relative)
        lines += f'{relative} {hashlib.sha256((root / relative).read_bytes()).hexdigest()}\n'
    return hashlib.sha256(lines.encode()).hexdigest()


def synthetic_install(base, root, wrapper_name):
    """A protected-looking installation with a synthetic guard and control helper."""
    # Argument/lifecycle instrumentation only. Real guard and protected-path
    # acceptance lives in test_network_runtime; no production check is changed.
    install = base / 'synthetic-install'
    (install / 'network/bin').mkdir(parents=True)
    wrapper = install / wrapper_name
    shutil.copyfile(root / wrapper_name, wrapper)
    wrapper.chmod(0o700)
    guard = install / 'network/bin/hull-egress-guard'
    guard.write_text('#!/bin/sh\nexit 0\n')
    guard.chmod(0o700)
    # Sessions mount a staged copy only when it matches the preflight digest.
    digest = hashlib.sha256(guard.read_bytes()).hexdigest()
    (guard.parent / 'hull-egress-guard.sha256').write_text(digest + '  hull-egress-guard\n')
    shutil.copyfile(root / 'network/proxy_hardening.py', install / 'network/proxy_hardening.py')
    shutil.copyfile(root / 'network/platform_check.py', install / 'network/platform_check.py')
    for name in ('network/session.py', 'network/agent_profile.py', 'network/agent_budgets.py', 'network/policy.py',
                 'network/revisions.py', 'network/mirror_policy.py', 'network/mirror.py', 'network/mirror_cache.py',
                 'network/mirror_settings.py', 'network/mirror_metadata.py', 'agent/profile.json', 'setup/common.py',
                 'setup/toolchains.py', 'setup/mirrors.py', 'setup/acl.py', 'setup/netlog.py', 'setup/cache.py',
                 'setup/engine.py',
                 'Containerfile', '.containerignore', 'VERSION', 'network/relay.py', 'network/mux.py',
                 'network/resolv.conf', 'network/hull-fetch', 'launcher/core.sh', 'agent/launcher.sh'):
        (install / name).parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(root / name, install / name)
    shutil.copytree(root / 'help', install / 'help')
    (install / 'network/qualify.py').write_text('# Synthetic argument fixture only.\n')
    (install / 'network/control.py').write_text('''import pathlib,socket,sys
sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))
from revisions import GUARD_FILTERS, MUX_PROTOCOL, TLS_ENFORCEMENT
args=sys.argv[1:]
import json,os
with open(os.environ['FAKE_LOG']+'.control','a') as log: log.write(json.dumps(args)+'\\n')
if args[0]=='snapshot':
 p=pathlib.Path(args[args.index('--session')+1]); (p/'transport').mkdir()
 (p/'config').mkdir(); (p/'logs').mkdir()
 fd=os.open(p/'transport',os.O_RDONLY|os.O_DIRECTORY)
 try:
  with socket.socket(socket.AF_UNIX) as s: s.bind(f'/proc/self/fd/{fd}/proxy.sock')
 finally:
  os.close(fd)
 (p/'transport/ready').write_text('fixture-policy guard='+ '@DIGEST@' +f' mux={MUX_PROTOCOL} tls=' + TLS_ENFORCEMENT +
                                  ' filter='+GUARD_FILTERS[os.uname().machine]+'\\n')
 print('fixture-policy')
elif args[0]=='qualification-input':
 print('e'*32+' 0')
'''.replace('@DIGEST@', digest))
    return wrapper


# Every fixture root and synthetic installation shares the same build inputs.
BUILD_HASH = build_inputs_hash(ROOT)


def write_state_library(library, toolchains):
    """Index and manifests of non-default toolchains, as (name, version, state paths), that declare state."""
    entries = []
    for name, version, state in toolchains:
        entry = {'name': name, 'version': version, 'default': False, 'commands': [], 'path': [], 'env': {},
                 'requires': [], 'notes': [], 'check': ['true'], 'source': [],
                 'verified': {'base': 'x', 'date': '2026-12-08'}}
        (library / name).mkdir(exist_ok=True)
        (library / name / 'toolchain.json').write_text(json.dumps({**entry, 'schema': 3, 'state': state}))
        entries.append(entry)
    (library / 'index.json').write_text(json.dumps({'schema': 1, 'toolchains': entries}))


class LauncherCase(unittest.TestCase):
    """setUp and helpers of the launcher phase classes; it holds no test."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(prefix='hull-wrapper-', dir=os.environ.get('HULL_TEST_TMPDIR'))
        self.addCleanup(self.tmp.cleanup)
        self.base = Path(self.tmp.name)
        self.bin = self.base / 'bin'
        self.bin.mkdir()
        podman = self.bin / 'podman'
        podman.write_text(FAKE)
        podman.chmod(0o755)
        self.project = self.base / 'parent with spaces' / 'my project'
        self.project.mkdir(parents=True)
        self.log = self.base / 'calls.jsonl'
        self.state = self.base / 'state'
        # Sessions start without their container engine unless a case opts in with
        # engine_env(), so unrelated cases log no engine calls
        # (always-start-session-engine, design D8).
        self.env = {'PATH': os.environ['PATH'], 'FIXTURE_SHELL_NETWORK': 'unrestricted',
                    'FAKE_LABEL_HASH': BUILD_HASH,
                    'FIXTURE_SHELL_MAINTENANCE': '1',
                    'FIXTURE_SHELL_ENGINE': '0', 'FIXTURE_AGENT_ENGINE': '0'}
        self.env['HOME'] = str(self.base / 'host-home')
        # If HULL_TEST_TMPDIR resides on a host share (for example virtiofs inside
        # a macOS sandbox), place default XDG guest cache/scratch on native /tmp
        # so native-storage enforcement stays active without breaking host tests.
        base_fs = subprocess.run(['findmnt', '-n', '-o', 'FSTYPE', '-T', str(self.base)],
                                 capture_output=True, text=True).stdout.strip()
        if base_fs in ('virtiofs', 'drvfs', '9p', 'vboxsf', 'fuse.osxfs'):
            self._guest_tmp = tempfile.TemporaryDirectory(prefix='hull-guest-test-')
            self.addCleanup(self._guest_tmp.cleanup)
            self.env['XDG_CACHE_HOME'] = str(Path(self._guest_tmp.name) / 'cache')
            self.env['XDG_STATE_HOME'] = str(Path(self._guest_tmp.name) / 'state')
        self.env.pop('FIXTURE_SHELL_CONFIG_DIR', None)
        self.env.update(PATH=str(self.bin) + ':' + self.env['PATH'],
                        FAKE_LOG=str(self.log),
                        FIXTURE_SHELL_STATE_DIR=str(self.state))
        self.library = self.base / 'host-home/.local/share/hull-toolchains'

    def run_wrapper(self, *args, cwd=None, caller_umask=-1, **env):
        return subprocess.run([str(getattr(self, 'wrapper', WRAPPER)), *args], cwd=cwd or self.project,
                              env=self.env | env, input='input payload',
                              text=True, capture_output=True, timeout=25, umask=caller_umask)

    def calls(self):
        return [json.loads(s) for s in self.log.read_text().splitlines()] if self.log.exists() else []

    def mirror_values(self):
        values = self.restricted_fixture()
        runtime = self.base / 'egress'
        runtime.mkdir(mode=0o700, exist_ok=True)
        values.update(FIXTURE_SHELL_NETWORK='mirror', FIXTURE_SHELL_NETWORK_RUNTIME_DIR=str(runtime),
                      FIXTURE_SHELL_EGRESS_IMAGE='sha256:' + 'e' * 64)
        return values

    def agent_create(self):
        return next(call for call in self.calls() if call[0] == 'create' and '--cidfile' in call
                    and any(arg.startswith('CONTAINER_NAME=') for arg in call))

    def create(self):
        return next(c for c in self.calls() if c[0] == 'create')

    def created_command(self, create):
        # The arguments after the image, which follows --env CONTAINER_NAME=<name>.
        return create[next(i for i, a in enumerate(create) if a.startswith('CONTAINER_NAME=')) + 2:]

    @staticmethod
    def step(limit=1024):
        # The process rlimit step: /bin/sh sets the limit, then executes the entry program.
        return ['-c', f'{{ ulimit -u {limit} 2>/dev/null || ulimit -p {limit}; }} && exec "$0" "$@"']

    def has_step(self, create, limit=1024):
        return self.created_command(create)[:2] == self.step(limit)

    def wait_marker(self, proc, suffix):
        marker = Path(str(self.log) + suffix)
        # A deadline, not a wait: parallel load can slow the fake engine's start.
        deadline = time.monotonic() + 20
        while not marker.exists() and time.monotonic() < deadline:
            if proc.poll() is not None:
                self.fail(str(proc.communicate()))
            time.sleep(0.02)
        self.assertTrue(marker.exists(), suffix)

    def start_waiting_wrapper(self, marker='.started', **env):
        diagnostics = self.base / 'diagnostics'
        diagnostics.mkdir(exist_ok=True)
        proc = subprocess.Popen([str(WRAPPER)], cwd=self.project,
                                env=self.env | {'TMPDIR': str(diagnostics)} | env,
                                stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                                stderr=subprocess.PIPE, text=True)
        def finish():
            if proc.poll() is None:
                proc.kill()
            proc.communicate(timeout=25)
            pid_files = [Path(str(self.log) + suffix) for suffix in ('.pid', '.create-pid')]
            pid_files.extend(self.base.glob('calls.jsonl.stalled-*'))
            for pid in pid_files:
                if pid.exists():
                    try:
                        child = int(pid.read_text())
                        if str(self.bin / 'podman').encode() in Path(f'/proc/{child}/cmdline').read_bytes():
                            os.kill(child, signal.SIGKILL)
                    except (ProcessLookupError, FileNotFoundError):
                        pass
        self.addCleanup(finish)
        self.wait_marker(proc, marker)
        return proc, diagnostics

    def use_timeout_shim(self):
        shim = self.bin / 'timeout'
        shim.write_text(TIMEOUT_SHIM)
        shim.chmod(0o755)

    def bounds(self, subcommand):
        """The nominal (kill delay, duration) of each bounded call of a podman subcommand."""
        path = Path(str(self.log) + '.timeout')
        records = [json.loads(line) for line in path.read_text().splitlines()] if path.exists() else []
        return [(kill_after, duration) for kill_after, duration, command in records if command[1:2] == [subcommand]]

    def bounded(self):
        """The podman subcommands that ran under timeout(1)."""
        path = Path(str(self.log) + '.timeout')
        return {json.loads(line)[2][1] for line in path.read_text().splitlines()} if path.exists() else set()

    def assert_no_fake_client(self):
        for suffix in ('.pid', '.create-pid'):
            path = Path(str(self.log) + suffix)
            if path.exists():
                with self.assertRaises(ProcessLookupError):
                    os.kill(int(path.read_text()), 0)

    # Toolchain library

    def volumes(self):
        create = self.create()
        return [create[i + 1] for i, a in enumerate(create) if a == '--volume']

    def environment(self):
        create = self.create()
        return [create[i + 1] for i, a in enumerate(create) if a == '--env']

    # Session container engine (session-container-engine)

    ENGINE = 'e' * 64

    def engine_env(self):
        """Sessions with their default container engine: drop the harness opt-out (design D8).

        The checkout has no prepared seccomp profile, so the launcher derives the
        engine's from the engine host's default, which the fake reports.
        """
        for name in ('FIXTURE_SHELL_ENGINE', 'FIXTURE_AGENT_ENGINE'):
            self.env.pop(name, None)
        default = self.base / 'default-seccomp.json'
        default.write_text(json.dumps({'syscalls': [{'names': ['read'], 'action': 'SCMP_ACT_ALLOW'}]}))
        return {'FAKE_SECCOMP': str(default)}

    def image_library(self):
        """A library whose index lists an image toolchain, and sessions with their default engine."""
        self.library.mkdir(parents=True, exist_ok=True)
        os.chmod(self.library, 0o700)
        (self.library / 'index.json').write_text(json.dumps({'schema': 1, 'toolchains': [{
            'name': 'db', 'version': '16', 'default': False, 'commands': [], 'path': [], 'env': {}, 'requires': [],
            'notes': [], 'check': ['true'], 'source': [], 'verified': {'base': 'x', 'date': '2026-11-24'},
            'images': [{'reference': 'docker.io/library/db@sha256:' + 'a' * 64, 'image_id': 'd' * 64}]}]}))
        return self.engine_env()

    def engine_volumes_and_labels(self):
        run = self.engine_run()
        return ([run[i + 1] for i, arg in enumerate(run) if arg == '--volume'],
                [run[i + 1] for i, arg in enumerate(run) if arg == '--label'])

    def session_variables(self):
        """CONTAINER_HOST and DOCKER_HOST as the session container gets them: set values, unset names."""
        create = self.create()
        values = [arg for arg in create if arg.startswith(('CONTAINER_HOST=', 'DOCKER_HOST='))]
        unsets = [a for i, a in enumerate(create[1:]) if create[i] == '--unsetenv' and a in ('CONTAINER_HOST', 'DOCKER_HOST')]
        return values, unsets

    def engine_run(self):
        return next((c for c in self.calls() if c[:2] == ['run', '--detach']), None)

    def restricted_fixture(self):
        # Argument/lifecycle instrumentation only. Real guard and protected-path
        # acceptance lives in test_network_runtime; no production check is changed.
        self.wrapper = synthetic_install(self.base, ROOT, 'fixture-shell.sh')
        return dict(FAKE_NETWORK='1', FAKE_INFO='true linux true',
                    CONTAINER_HOST='unix:///run/service.sock',
                    FIXTURE_SHELL_NETWORK='offline')

    # SELinux engines (support-enforcing-selinux-sessions, design D5) ----------

    def selinux_tools(self):
        self.contexts = self.base / 'contexts.json'
        self.contexts.write_text('{}')
        for name in ('stat', 'findmnt', 'chcon'):
            (self.bin / name).write_text(SELINUX_TOOL)
            (self.bin / name).chmod(0o755)
        # Offline session directories are created here, so tests can tell them apart.
        self.session_tmp = self.base / 'session-tmp'
        self.session_tmp.mkdir(exist_ok=True)
        return {'FAKE_CONTEXTS': str(self.contexts), 'FAKE_SELINUX': 'true', 'TMPDIR': str(self.session_tmp)}

    def session_label(self, labeled, parent=None):
        """Split the session directory's label (support-selinux-egress-sessions, D1) from the others."""
        if parent is None:
            scratch = os.path.realpath(Path(self.env.get('XDG_STATE_HOME', str(self.base / 'host-home/.local/state'))) / 'hull/scratch')
            session = [call for call in labeled
                       if os.path.basename(call[-2]) == 'session'
                       and os.path.dirname(os.path.dirname(call[-2])) == scratch]
        else:
            parent = os.path.realpath(parent)
            session = [call for call in labeled
                       if os.path.dirname(call[-2]) == parent
                       or (os.path.basename(call[-2]) == 'session'
                           and os.path.dirname(os.path.dirname(call[-2])) == parent)]
        self.assertEqual(len(session), 1, labeled)
        self.assertEqual(session[0], ['chcon', '-t', 'container_file_t', '-l', 's0', '--', session[0][-2], True])
        return [call for call in labeled if call not in session]

    def selinux_calls(self, kind=None):
        path = Path(str(self.log) + '.selinux')
        calls = [json.loads(line) for line in path.read_text().splitlines()] if path.exists() else []
        return [call for call in calls if kind in (None, call[0])]

    def set_context(self, path, context=SHARED_LABEL):
        values = json.loads(self.contexts.read_text())
        values[os.path.realpath(path)] = context
        self.contexts.write_text(json.dumps(values))

    def core_process_rule(self, pairs):
        """process_budget_rule of launcher/core.sh over (controllers, kernel) pairs, in one Bash process."""
        lines = (ROOT / 'launcher/core.sh').read_text().splitlines(keepends=True)
        layout = ('launcher/core.sh must define "process_budget_rule() {" and close it with "}" alone on a line; '
                  'it must set process_budget')
        start = next((i for i, line in enumerate(lines) if line == 'process_budget_rule() {\n'), None)
        self.assertIsNotNone(start, layout)
        end = next((i for i in range(start, len(lines)) if lines[i] == '}\n'), None)
        self.assertIsNotNone(end, layout)
        function = ''.join(lines[start:end + 1])
        self.assertIn('process_budget=', function, layout)
        script = 'set -Eeuo pipefail\n' + function + (
            "while IFS= read -r -d '' controllers && IFS= read -r -d '' kernel; do\n"
            '    process_budget_rule "$controllers" "$kernel"\n'
            "    printf '%s\\0%s\\0' \"$process_budget\" \"$process_reason\"\n"
            'done\n')
        payload = ''.join(f'{controllers}\0{kernel}\0' for controllers, kernel in pairs).encode()
        result = subprocess.run(['bash', '-c', script], input=payload, env=self.env, capture_output=True, timeout=25)
        self.assertEqual(result.returncode, 0, result.stderr)
        fields = result.stdout.decode().split('\0')[:-1]
        return [tuple(fields[i:i + 2]) for i in range(0, len(fields), 2)]

    def assert_agent_dev_layout(self, create):
        self.assertIn('--read-only', create)
        self.assertNotIn('--read-only-tmpfs=false', create)
        # The engine provides /dev and a devpts that allows pseudo-terminals; an
        # explicit devpts would get ptmxmode=000.
        tmpfs = [create[i + 1] for i, arg in enumerate(create) if arg == '--tmpfs']
        self.assertFalse(any(t == '/dev' or t.startswith('/dev:') or t.startswith('/dev/') for t in tmpfs), tmpfs)
        mounts = [create[i + 1] for i, arg in enumerate(create) if arg == '--mount']
        self.assertFalse(any('type=devpts' in m or m.endswith('destination=/dev') or 'destination=/dev,' in m
                             for m in mounts), mounts)
        self.assertIn('type=tmpfs,destination=/dev/shm,ro=true', mounts)
        self.assertIn('type=tmpfs,destination=/run/secrets,ro=true', mounts)

    def run_with_windows_drive(self, cwd, *args, **env):
        """Run the entry in a user and mount namespace whose /mnt is a fresh tmpfs."""
        if str(self.base).startswith('/mnt/'):
            self.skipTest('the test directory is under /mnt')
        if subprocess.run(['unshare', '-rm', 'true'], capture_output=True).returncode:
            self.skipTest('unprivileged user and mount namespaces are unavailable')
        script = ('mount -t tmpfs tmpfs /mnt || exit 97\n'
                  'printf "%s\\n" "$TEST_WINDOWS_DIRS" | while IFS= read -r d; do mkdir -p -- "$d"; done\n'
                  'cd -- "$1" || exit 98\nshift\nexec "$@"\n')
        command = ['unshare', '-rm', 'sh', '-c', script, 'sh', str(cwd), str(getattr(self, 'wrapper', WRAPPER)), *args]
        # Unmapped owners make host ancestors look unsafe to the toolchain check, which is not under test.
        env = {'FIXTURE_SHELL_TOOLCHAINS': '0'} | env | {'TEST_WINDOWS_DIRS': str(cwd)}
        return subprocess.run(command, env=self.env | env,
                              input='input payload', text=True, capture_output=True, timeout=25)


class LauncherArgumentTests(LauncherCase):
    """Phase 1-2 of docs/launcher-contract.md: arguments, help, modes and budgets."""

    def test_help_without_podman_or_side_effects(self):
        help_bin = self.base / 'help-bin'
        help_bin.mkdir()
        (help_bin / 'cat').symlink_to('/bin/cat')
        result = subprocess.run(
            ['/bin/bash', str(WRAPPER), '--hull-help'],
            env=self.env | {'PATH': str(help_bin)},
            text=True, capture_output=True)
        self.assertEqual(result.returncode, 0)
        self.assertIn('Host Podman delegation was removed: FIXTURE_SHELL_PODMAN=1 stops startup.', result.stdout)
        self.assertIn('--hull-version', result.stdout)
        self.assertFalse(self.calls())
        self.assertFalse(self.state.exists())

    def run_bare(self, *args, wrapper=None, **env):
        """Run the wrapper with no tool on PATH at all: only Bash itself is available."""
        bare = self.base / 'bare-bin'
        bare.mkdir(exist_ok=True)
        return subprocess.run(['/bin/bash', str(wrapper or WRAPPER), *args], env=self.env | {'PATH': str(bare)} | env,
                              text=True, capture_output=True)

    def test_help_prints_the_rendered_file_with_builtins_only(self):
        expected = (ROOT / 'help/main.txt').read_text(encoding='ascii')
        for env in ({}, {'FIXTURE_SHELL_PODMAN': '1'}):
            with self.subTest(env=env):
                result = self.run_bare('--hull-help', **env)
                self.assertEqual(result.returncode, 0, result.stderr)
                self.assertEqual(result.stdout, expected)
                self.assertEqual(result.stderr, '')
        self.assertFalse(self.calls())
        self.assertFalse(self.state.exists())

    def test_help_stops_when_its_file_is_missing(self):
        wrapper = synthetic_install(self.base, ROOT, WRAPPER.name)
        install = wrapper.parent
        (install / 'help/main.txt').unlink()
        for args in (('--hull-help',), ('--hull-build', '--hull-help')):
            with self.subTest(args=args):
                result = self.run_bare(*args, wrapper=wrapper)
                self.assertEqual(result.returncode, 1)
                self.assertEqual(result.stdout, '')
                self.assertIn(f'help file missing: {install}/help/main.txt; reinstall or run setup', result.stderr)
        (install / 'help/main.txt').write_text('x\n')
        (install / 'help/main.txt').chmod(0)
        if os.access(install / 'help/main.txt', os.R_OK):
            return  # running as a user that ignores file modes
        result = self.run_bare('--hull-help', wrapper=wrapper)
        self.assertEqual(result.returncode, 1)
        self.assertIn('help file missing', result.stderr)

    def test_management_command_help_needs_no_python_engine_or_state(self):
        for topic in ('toolchain', 'mirror', 'acl', 'netlog', 'cache'):
            expected = (ROOT / f'help/{topic}.txt').read_text(encoding='ascii')
            for form in ('help', '--help'):
                for env in ({}, {'FIXTURE_SHELL_PODMAN': '1'}):
                    with self.subTest(topic=topic, form=form, env=env):
                        result = self.run_bare(f'--hull-{topic}', form, **env)
                        self.assertEqual(result.returncode, 0, result.stderr)
                        self.assertEqual(result.stdout, expected)
                        self.assertEqual(result.stderr, '')
        self.assertFalse(self.calls())
        self.assertFalse(self.state.exists())

    def test_help_forms_with_other_arguments_reach_the_module(self):
        self.wrapper = synthetic_install(self.base, ROOT, 'fixture-shell.sh')
        for args, usage in ((('--hull-acl', 'help', 'list'), 'usage: --hull-acl'),
                            (('--hull-mirror', 'help', 'npm'), 'usage: --hull-mirror'),
                            (('--hull-toolchain', 'help', 'list'), 'usage: --hull-toolchain'),
                            (('--hull-netlog', 'help', 'extra'), 'usage: --hull-netlog'),
                            (('--hull-cache', 'help', 'list'), 'usage: --hull-cache')):
            with self.subTest(args=args):
                result = self.run_wrapper(*args)
                self.assertEqual(result.returncode, 1)
                self.assertEqual(result.stdout, '')
                self.assertIn(usage, result.stderr)
                self.assertIn('| help', result.stderr)
        self.assertEqual(self.calls(), [])

    def test_help_anywhere_wins_over_a_management_command(self):
        result = self.run_bare('--hull-toolchain', '--hull-help')
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(result.stdout, (ROOT / 'help/main.txt').read_text(encoding='ascii'))

    def test_version_without_podman_or_side_effects(self):
        version_bin = self.base / 'version-bin'
        version_bin.mkdir()
        result = subprocess.run(
            ['/bin/bash', str(WRAPPER), '--hull-version'],
            env={'PATH': str(version_bin), 'HOME': str(self.base / 'version-home')},
            text=True, capture_output=True)
        expected = (ROOT / 'VERSION').read_text(encoding='utf-8').strip()
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(result.stdout, f'fixture-shell {expected}\n')
        self.assertEqual(result.stderr, '')
        self.assertFalse(self.calls())
        self.assertFalse(self.state.exists())
        # Installed wrapper copy also preserves VERSION and answers --hull-version.
        installed = synthetic_install(self.base, ROOT, WRAPPER.name)
        installed_result = subprocess.run(
            ['/bin/bash', str(installed), '--hull-version'],
            env={'PATH': str(version_bin), 'HOME': str(self.base / 'version-home')},
            text=True, capture_output=True)
        self.assertEqual(installed_result.returncode, 0, installed_result.stderr)
        self.assertEqual(installed_result.stdout, f'fixture-shell {expected}\n')

    def test_version_fails_closed_when_missing_or_malformed(self):
        copy = self.base / 'version-copy'
        (copy / 'launcher').mkdir(parents=True)
        (copy / 'agent').mkdir()
        shutil.copyfile(WRAPPER, copy / WRAPPER.name)
        shutil.copyfile(ROOT / 'launcher/core.sh', copy / 'launcher/core.sh')
        shutil.copyfile(ROOT / 'agent/launcher.sh', copy / 'agent/launcher.sh')
        cases = (
            (None, 'missing or unreadable VERSION file'),
            (b'1.0.0\r\n', 'LF line endings'),
            (b'1.0.0\n2.0.0\n', 'single version line'),
            (b'\n', 'single version line'),
            (b'not-a-version\n', 'invalid VERSION value'),
        )
        for content, message in cases:
            with self.subTest(content=content):
                version_file = copy / 'VERSION'
                if content is None:
                    version_file.unlink(missing_ok=True)
                else:
                    version_file.write_bytes(content)
                result = subprocess.run(
                    ['/bin/bash', str(copy / WRAPPER.name), '--hull-version'],
                    env={'PATH': '/usr/bin:/bin', 'HOME': str(self.base / 'version-home')},
                    text=True, capture_output=True)
                self.assertEqual(result.returncode, 1)
                self.assertEqual(result.stdout, '')
                self.assertIn(message, result.stderr)

    def test_missing_mode_defaults_to_offline_and_needs_an_installation(self):
        for mode in (None, ''):
            with self.subTest(mode=mode):
                env = self.env.copy()
                env.pop('FIXTURE_SHELL_NETWORK')
                if mode is not None:
                    env['FIXTURE_SHELL_NETWORK'] = mode
                result = subprocess.run(['/bin/bash', str(WRAPPER)], cwd=self.project,
                                        env=env, input='input payload', text=True,
                                        capture_output=True, timeout=5)
                self.assertEqual(result.returncode, 1, result.stderr)
                self.assertIn('setup required: offline sessions need a protected installation; run bash ',
                              result.stderr)
                self.assertIn('--hull-setup', result.stderr)
                self.assertIn('FIXTURE_SHELL_NETWORK=unrestricted', result.stderr)
                self.assertEqual(result.stdout, '')
                self.assertFalse(self.calls())
                self.assertFalse(self.state.exists())
                self.assertFalse(Path(env['HOME']).exists())

    def test_setup_guidance_from_the_windows_entry_names_the_windows_step(self):
        # A launch from the Windows entry prepares the machine from Windows.
        result = self.run_wrapper(FIXTURE_SHELL_NETWORK='offline', WRAPPER_WINDOWS_ENTRY='/mnt/c/Work')
        self.assertEqual(result.returncode, 1, result.stderr)
        self.assertIn('setup required: offline sessions need a protected installation; '
                      'run fixture-shell.ps1 --hull-setup from Windows, '
                      'or set FIXTURE_SHELL_NETWORK=unrestricted for a direct session', result.stderr)
        self.assertNotIn('bash ', result.stderr)
        self.assertNotIn(str(WRAPPER), result.stderr)
        self.assertNotIn('managed launcher', result.stderr)
        self.assertFalse(self.calls())
        result = self.run_wrapper(FIXTURE_SHELL_NETWORK='offline', WRAPPER_WINDOWS_ENTRY='')
        self.assertIn('; run bash ', result.stderr)
        self.assertIn('--hull-setup and use the managed launcher', result.stderr)

    def test_setup_guidance_from_the_macos_entry_names_the_mac_step(self):
        # fix-macos-setup-guidance: the macOS entry runs the release in the guest,
        # but setup runs from the wrapper's checkout on the Mac.
        mac = {'WRAPPER_MACOS_INSTALLATION': '/var/home/core/.local/lib/fixture-shell'}
        result = self.run_wrapper(FIXTURE_SHELL_NETWORK='offline', **mac)
        self.assertEqual(result.returncode, 1, result.stderr)
        self.assertIn('setup required: offline sessions need a protected installation; '
                      'run fixture-shell.sh --hull-setup from its checkout on the Mac, '
                      'or set FIXTURE_SHELL_NETWORK=unrestricted for a direct session', result.stderr)
        self.assertNotIn('bash ', result.stderr)
        self.assertNotIn(str(WRAPPER), result.stderr)
        self.assertNotIn('managed launcher', result.stderr)
        self.assertFalse(self.calls())
        # The label refusal names the same step, and the machine for its chcon command.
        selinux = self.selinux_tools()
        self.state.mkdir(mode=0o700)
        state = os.path.realpath(self.state)
        result = self.run_wrapper('-c', 'true', **selinux, **mac)
        self.assertEqual(result.returncode, 1, result.stderr)
        self.assertIn(f'state directory has no container label on this SELinux host: {state}; '
                      'run fixture-shell.sh --hull-setup from its checkout on the Mac, or label it inside the '
                      f'machine (podman machine ssh) with: chcon -R -t container_file_t -l s0 -- {state}', result.stderr)
        self.assertNotIn(str(WRAPPER), result.stderr)
        self.assertNotIn('managed launcher', result.stderr)
        self.assertFalse([call for call in self.calls() if call[0] in ('create', 'run')])
        # An empty variable keeps the Linux step and label hint.
        result = self.run_wrapper(FIXTURE_SHELL_NETWORK='offline', WRAPPER_MACOS_INSTALLATION='')
        self.assertIn('; run bash ', result.stderr)
        self.assertIn('--hull-setup and use the managed launcher', result.stderr)
        result = self.run_wrapper('-c', 'true', **selinux, WRAPPER_MACOS_INSTALLATION='')
        self.assertIn(f'and use the managed launcher, or label it with: chcon -R -t container_file_t -l s0 -- {state}',
                      result.stderr)

    def test_missing_mode_precedes_options_prerequisites_and_other_configuration(self):
        (self.project / 'setup.json').write_text('{"network":"unrestricted"}')
        (self.project / 'qualification').mkdir()
        (self.project / 'qualification/report.json').write_text('{"checks":"passed"}')
        options = ('--hull-shell', '--hull-build', '--hull-git-worktree')
        for enabled in itertools.product((False, True), repeat=3):
            for missing_tools in (False, True):
                for mode in (None, ''):
                    with self.subTest(enabled=enabled, missing_tools=missing_tools, mode=mode):
                        env = self.env | {'FIXTURE_SHELL_TRUST_HOST_CA': 'invalid',
                            'FIXTURE_SHELL_MAINTENANCE': '1',
                            'FIXTURE_SHELL_PODMAN': '1', 'CONTAINER_HOST': 'invalid',
                            'FIXTURE_SHELL_NETWORK_POLICY': '/invalid/policy',
                            'FIXTURE_SHELL_CONFIG_DIR': '/conflicting/config'}
                        env.pop('FIXTURE_SHELL_NETWORK')
                        if mode is not None:
                            env['FIXTURE_SHELL_NETWORK'] = mode
                        if missing_tools:
                            env['PATH'] = ''
                        args = [option for option, use in zip(options, enabled) if use]
                        result = subprocess.run(['/bin/bash', str(WRAPPER), *args, '-c', ''],
                                                cwd=self.project, env=env, input='payload',
                                                text=True, capture_output=True, timeout=5)
                        self.assertEqual(result.returncode, 1, result.stderr)
                        self.assertIn('setup required:', result.stderr)
                        self.assertEqual(result.stdout, '')
                        self.assertFalse(self.calls())
                        self.assertFalse(self.state.exists())
                        self.assertFalse(Path(env['HOME']).exists())
        for mode in ('invalid', ' ', '\t', 'provider'):
            with self.subTest(invalid_mode=repr(mode)):
                result = self.run_wrapper(FIXTURE_SHELL_NETWORK=mode)
                self.assertEqual(result.returncode, 1)
                if mode == 'provider':
                    self.assertIn('declares no authentication method', result.stderr)
                else:
                    self.assertIn('must be offline, mirror or unrestricted', result.stderr)
                self.assertNotIn('setup required:', result.stderr)
                self.assertFalse(self.calls())

    def test_boolean_forms_and_invalid_values(self):
        # An early-exit probe (speed-up-launcher-tests, design D4): an accepted form
        # passes its check and the launch stops at the invalid memory budget, which
        # the core validates later, before any engine query. A rejected form in the
        # same launch stops with its own message, which proves it is checked first.
        for variable in ('FIXTURE_SHELL_TOOLCHAINS', 'FIXTURE_SHELL_ENGINE', 'FIXTURE_SHELL_TRUST_HOST_CA'):
            for value in ('1', 'true', 'TrUe', 'yes', 'YES', '', '0', 'false', 'FALSE', 'no', 'NO'):
                with self.subTest(variable=variable, accepted=value):
                    result = self.run_wrapper(**{variable: value, 'FIXTURE_SHELL_MEMORY_LIMIT': '0'})
                    self.assertEqual(result.returncode, 1)
                    self.assertIn('FIXTURE_SHELL_MEMORY_LIMIT must be', result.stderr)
                    self.assertNotIn(variable, result.stderr)
                    self.assertFalse(self.calls())
            with self.subTest(variable=variable, rejected='maybe'):
                result = self.run_wrapper(**{variable: 'maybe', 'FIXTURE_SHELL_MEMORY_LIMIT': '0'})
                self.assertEqual(result.returncode, 1)
                self.assertIn(variable + ' must be 0, 1, true, false, yes, or no', result.stderr)
                self.assertNotIn('MEMORY_LIMIT', result.stderr)
                self.assertFalse(self.calls())

    def test_shell_option_is_equivalent(self):
        creates = []
        for flags in ((), ('--hull-shell',)):
            self.log.unlink(missing_ok=True)
            result = self.run_wrapper(*flags, '-c', 'echo "$0"', '')
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertIn('stdin:input payload', result.stdout)
            create = self.create()
            # The cidfile, ownership label and per-session scratch paths carry the session token.
            normalized = [re.sub(r'/session\.[A-Za-z0-9]{12}(?=/)', '/session.TOKEN', a)
                          for i, a in enumerate(create) if i == 0 or create[i - 1] not in ('--cidfile', '--label')]
            creates.append(normalized)
        self.assertEqual(creates[0], creates[1])
        self.assertEqual(creates[0][creates[0].index('--entrypoint'):creates[0].index('--entrypoint') + 2],
                         ['--entrypoint', '/bin/bash'])
        self.assertIn('CONTAINER_NAME=my-project-0', creates[0])
        self.assertEqual(creates[0][-4:], ['localhost/fixture-shell:latest',
                                           '-c', 'echo "$0"', ''])

    def test_budget_overrides_and_rejections_precede_engine(self):
        result = self.run_wrapper(FIXTURE_SHELL_MEMORY_LIMIT='8G', FIXTURE_SHELL_CPU_LIMIT='1.5',
                                  FIXTURE_SHELL_PIDS_LIMIT='1024', FIXTURE_SHELL_RUN_TIMEOUT='60')
        self.assertEqual(result.returncode, 0, result.stderr)
        create = self.create()
        for option in ('--memory=8589934592', '--cpus=1.5', '--pids-limit=1024'):
            self.assertIn(option, create)
        self.assertEqual(create[create.index('--timeout') + 1], '60')
        for value in ('', '0', None):
            with self.subTest(timeout=value):
                self.log.unlink(missing_ok=True)
                env = {} if value is None else {'FIXTURE_SHELL_RUN_TIMEOUT': value}
                self.assertEqual(self.run_wrapper(**env).returncode, 0)
                self.assertNotIn('--timeout', self.create())
        for name, cases in BUDGET_REJECTIONS.items():
            for value in cases:
                with self.subTest(name=name, value=value):
                    self.log.unlink(missing_ok=True)
                    fresh = self.base / 'rejected-state'
                    result = self.run_wrapper(**{'FIXTURE_SHELL_' + name: value,
                                                 'FIXTURE_SHELL_STATE_DIR': str(fresh)})
                    self.assertEqual(result.returncode, 1)
                    self.assertIn('FIXTURE_SHELL_' + name + ' must be', result.stderr)
                    self.assertFalse(self.calls())
                    self.assertFalse(fresh.exists())

    def test_budget_rules_match_shared_python_module(self):
        # Shared rules compared as tables (speed-up-launcher-tests, design D3): every
        # value against network/agent_budgets.py without a launch, then one launch
        # per outcome for the created command and the messages.
        import sys
        sys.path.insert(0, str(ROOT / 'network'))
        import agent_budgets
        keys = {'MEMORY_LIMIT': 'memory', 'CPU_LIMIT': 'nano_cpus', 'PIDS_LIMIT': 'pids', 'RUN_TIMEOUT': 'timeout'}
        for name, values in BUDGET_REJECTIONS.items():
            for value in values:
                with self.subTest(rejected=name, value=value), self.assertRaises(agent_budgets.BudgetError):
                    agent_budgets.normalize({name: value})
        for manager in ('', 'Systemd', 'system d', 'x' * 33):
            with self.subTest(malformed_manager=manager), self.assertRaises(agent_budgets.ControllerError):
                agent_budgets.delegated('[cpu memory pids]', manager)
        # The accepted values through the core: each launch sets all four budgets.
        for row in range(max(len(values) for values in BUDGET_ACCEPTED.values())):
            values = {name: cases[row % len(cases)] for name, cases in BUDGET_ACCEPTED.items()}
            with self.subTest(accepted=values):
                self.log.unlink(missing_ok=True)
                expected = agent_budgets.normalize(values)
                result = self.run_wrapper(**{'FIXTURE_SHELL_' + name: value for name, value in values.items()})
                self.assertEqual(result.returncode, 0, result.stderr)
                create = self.create()
                timeout = int(create[create.index('--timeout') + 1]) if '--timeout' in create else 0
                configured = Path(str(self.log) + '.budgets').read_text().split()
                actual = dict(memory=int(configured[0]), nano_cpus=int(configured[1]),
                              pids=int(configured[2]), timeout=timeout)
                self.assertEqual(actual, {key: expected[key] for key in keys.values()})
        # The process-budget mechanism: the core's function and the Python rule over every pair.
        pairs = [(controllers, kernel) for kernel in BUDGET_KERNELS
                 for controllers in ('[cpu memory]', '[cpu memory pids]')]
        table = self.core_process_rule(pairs)
        self.assertEqual(len(table), len(pairs))
        for (controllers, kernel), actual in zip(pairs, table):
            with self.subTest(controllers=controllers, kernel=kernel):
                mechanism = agent_budgets.process_mechanism(controllers, kernel)
                self.assertEqual(actual, (mechanism, agent_budgets.fallback_reason(kernel) if mechanism == 'none' else ''))
        # One launch per mechanism: the created command and the fallback message.
        for controllers, kernel, mechanism in (('[cpu memory pids]', '5.10.0-28-amd64', 'cgroup'),
                                               ('[cpu memory]', '5.14', 'rlimit'),
                                               ('[cpu memory]', '5.13.19', 'none')):
            with self.subTest(mechanism=mechanism):
                self.log.unlink(missing_ok=True)
                self.assertEqual(agent_budgets.process_mechanism(controllers, kernel), mechanism)
                result = self.run_wrapper(FAKE_CONTROLLERS=controllers, FAKE_KERNEL=kernel)
                self.assertEqual(result.returncode, 0, result.stderr)
                create = self.create()
                self.assertEqual('--pids-limit=1024' in create, mechanism == 'cgroup')
                self.assertEqual(self.has_step(create), mechanism == 'rlimit')
                self.assertNotIn('--ulimit', create)
                self.assertEqual(agent_budgets.fallback_reason(kernel) in result.stderr, mechanism == 'none')
        # Delegation: the manager rule is inline in the core, so one launch per outcome.
        for manager, controllers in (('systemd', '[cpu memory pids]'), ('systemd', '[memory]'),
                                     ('cgroupfs', '[cpu memory pids]'), ('other', '[]')):
            with self.subTest(manager=manager, controllers=controllers):
                self.log.unlink(missing_ok=True)
                delegated = agent_budgets.delegated(controllers, manager)
                result = self.run_wrapper(FAKE_CONTROLLERS=controllers, FAKE_CGROUP_MANAGER=manager)
                self.assertEqual(result.returncode, 0, result.stderr)
                create = self.create()
                self.assertEqual(any(a.startswith('--memory=') for a in create), 'memory' in delegated)
                self.assertEqual(any(a.startswith('--cpus=') for a in create), 'cpu' in delegated)
                self.assertEqual('--pids-limit=1024' in create, 'pids' in delegated)
                self.assertEqual(self.has_step(create),
                                 agent_budgets.process_mechanism(delegated, '6.6.87.2') == 'rlimit')
                for controller in {'memory', 'cpu', 'pids'} - set(delegated):
                    self.assertIn(agent_budgets.cgroup_reason(controller, manager), result.stderr)

    def test_tmpdir_with_delimiters_or_workspace_overlap_refused(self):
        arch = 'arm64' if os.uname().machine == 'aarch64' else 'amd64'
        bad_colon = self.base / 'tmp:colon'
        bad_comma = self.base / 'tmp,comma'
        bad_ws = self.project / 'subtmp'
        for d in (bad_colon, bad_comma, bad_ws):
            d.mkdir(parents=True, exist_ok=True)
        # XDG_STATE_HOME (non-egress scratch/session root) rejects delimiters and workspace overlap.
        for bad_dir, expected in ((bad_colon, 'forbidden delimiter'), (bad_comma, 'forbidden delimiter'),
                                  (bad_ws, 'must not overlap the workspace')):
            with self.subTest(kind='xdg_state', bad_dir=bad_dir.name):
                self.log.unlink(missing_ok=True)
                result = self.run_wrapper(XDG_STATE_HOME=str(bad_dir), FAKE_PLATFORM=f'linux/{arch}')
                self.assertEqual(result.returncode, 1, result.stdout + result.stderr)
                self.assertIn(expected, result.stderr)
                self.assertFalse(any(call and call[0] == 'create' for call in self.calls()))
        # TMPDIR (build CA stage) also rejects delimiters and workspace overlap.
        ca = self.base / 'ca.pem'
        ca.write_text('-----BEGIN CERTIFICATE-----\ntest\n-----END CERTIFICATE-----\n')
        for bad_dir, expected in ((bad_colon, 'forbidden delimiter'), (bad_comma, 'forbidden delimiter'),
                                  (bad_ws, 'overlaps workspace')):
            with self.subTest(kind='build_tmpdir', bad_dir=bad_dir.name):
                self.log.unlink(missing_ok=True)
                result = self.run_wrapper(
                    '--hull-build', '-c', 'true', TMPDIR=str(bad_dir), FAKE_PLATFORM=f'linux/{arch}',
                    FIXTURE_SHELL_TRUST_HOST_CA='1', FIXTURE_SHELL_CA_BUNDLE=str(ca),
                )
                self.assertEqual(result.returncode, 1, result.stdout + result.stderr)
                self.assertIn(expected, result.stderr)
                self.assertFalse(any(call and call[0] in ('build', 'create') for call in self.calls()))


class LauncherHostStateTests(LauncherCase):
    """Phase 3-4: workspace, isolated state, engine and cgroup checks, SELinux labels."""

    def test_leftover_delegation_opt_in_is_refused(self):
        # Host Podman delegation was removed: another value of the old variable
        # mounts no socket and adds no privilege, and the exact old opt-in stops
        # every launch before any engine query.
        for value in ('', 'true'):
            with self.subTest(value=value):
                self.log.unlink(missing_ok=True)
                result = self.run_wrapper('-c', 'test', FIXTURE_SHELL_PODMAN=value)
                self.assertEqual(result.returncode, 0, result.stderr)
                create = self.create()
                self.assertEqual(create[-2:], ['-c', 'test'])
                self.assertFalse(any('podman.sock' in a for a in create))
                self.assertNotIn('--privileged', create)
                self.assertFalse(any('label=disable' in a for a in create))
                self.assertIn('CONTAINER_HOST', [a for i, a in enumerate(create[1:]) if create[i] == '--unsetenv'])
        for options in ((), ('-c', 'true'), ('--hull-shell',), ('--hull-build',)):
            with self.subTest(options=options):
                self.log.unlink(missing_ok=True)
                result = self.run_wrapper(*options, FIXTURE_SHELL_PODMAN='1')
                self.assertEqual(result.returncode, 1)
                self.assertIn('FIXTURE_SHELL_PODMAN=1: host Podman delegation was removed', result.stderr)
                # always-start-session-engine, design D5: sessions already have their own engine.
                self.assertIn('every session already has its own container engine', result.stderr)
                self.assertIn('--hull-toolchain add', result.stderr)
                self.assertEqual(self.calls(), [])

    def test_workspace_worktree_and_symlink(self):
        alias = self.base / 'alias'
        alias.symlink_to(self.project, target_is_directory=True)
        self.assertEqual(self.run_wrapper(cwd=alias).returncode, 0)
        self.assertIn(f'{self.project}:{self.project}:rw', self.create())
        self.assertIn(str(self.project), self.create())
        self.log.unlink()
        self.assertEqual(self.run_wrapper('--hull-git-worktree', cwd=alias).returncode, 0)
        self.assertIn(f'{self.project.parent}:{self.project.parent}:rw', self.create())
        self.assertIn(str(self.project), self.create())
        self.assertNotIn(f'{self.project}:{self.project}:rw', self.create())

    def test_selinux_launch_labels_only_the_directories_it_creates(self):
        selinux = self.selinux_tools()
        home = self.base / 'host-home'
        cache_base = Path(self.env.get('XDG_CACHE_HOME', str(home / '.cache')))
        proj_hash = hashlib.sha256(os.path.realpath(self.project).encode()).hexdigest()
        iso_scope = 'isolated-' + hashlib.sha256(os.path.realpath(self.state).encode()).hexdigest()
        iso_cache = cache_base / 'hull/projects' / proj_hash / iso_scope
        shared_cache = cache_base / 'hull/projects' / proj_hash / 'shared'
        shared = {'FIXTURE_SHELL_STATE_DIR': ''}
        for layout, values, created in (
                ('isolated', {}, [self.state, iso_cache / 'shared', iso_cache / 'home-cache',
                                  iso_cache / 'home-npm', self.library]),
                ('shared', shared, [home / '.config/fixture-shell', home / '.config/fixture-shared',
                                    shared_cache / 'shared'])):
            with self.subTest(layout=layout):
                for run in ('first', 'second'):
                    self.log.unlink(missing_ok=True)
                    Path(str(self.log) + '.selinux').unlink(missing_ok=True)
                    result = self.run_wrapper('-c', 'true', **selinux, **values)
                    self.assertEqual(result.returncode, 0, result.stderr)
                    labeled = self.session_label(self.selinux_calls('chcon'))
                    if run == 'first':
                        # Each new directory, still empty, gets the shared label and nothing else.
                        self.assertEqual(labeled, [['chcon', '-t', 'container_file_t', '-l', 's0', '--',
                                                    os.path.realpath(path), True] for path in created])
                    else:
                        self.assertEqual(labeled, [])
                    create = self.create()
                    volumes = [create[i + 1] for i, a in enumerate(create) if a == '--volume']
                    # Agent-exclusive scratch mounts get private :Z; persistent state, library and project cache never do.
                    for vol in volumes:
                        if ':/hull-scratch:' in vol or (layout == 'shared' and '/home:/fixture-shell-home:' in vol):
                            self.assertTrue(vol.endswith(',Z'), vol)
                        else:
                            self.assertFalse(vol.endswith((':z', ':Z', ',z', ',Z')), vol)
                    self.assertNotIn('label=disable', ' '.join(create))
        # Children created in a labeled new directory inherit its label.
        self.assertTrue((self.state / '.config/fixture-shell').is_dir())

    def test_selinux_launch_accepts_labeled_and_fixed_context_directories(self):
        selinux = self.selinux_tools()
        self.state.mkdir(mode=0o700)
        self.library.mkdir(mode=0o700, parents=True)
        cache_base = Path(self.env.get('XDG_CACHE_HOME', str(self.base / 'host-home/.cache')))
        # Pre-create the project cache root on the first pass so both labeled and fixed-context
        # subtests exercise existing labeled / fixed-context mounts cleanly.
        for case, extra in (('labeled', {}), ('fixed context', {'FAKE_FIXED_CONTEXT': str(self.base)})):
            with self.subTest(case=case):
                if case == 'labeled':
                    self.set_context(self.state)
                    self.set_context(self.library)
                    self.set_context(cache_base / 'hull/projects')
                else:
                    self.contexts.write_text('{}')
                    extra = {'FAKE_FIXED_CONTEXT': os.path.realpath(self.base)}
                    if hasattr(self, '_guest_tmp'):
                        extra = {'FAKE_FIXED_CONTEXT': os.path.realpath(self.base) + ':' + os.path.realpath(self._guest_tmp.name)}
                self.log.unlink(missing_ok=True)
                Path(str(self.log) + '.selinux').unlink(missing_ok=True)
                result = self.run_wrapper('-c', 'true', **selinux, **extra)
                self.assertEqual(result.returncode, 0, result.stderr)
                if case == 'labeled':
                    remaining = self.session_label(self.selinux_calls('chcon'))
                    # Newly created project/isolated cache leaf dirs may inherit or be labeled once while empty.
                    for call in remaining:
                        self.assertTrue(call[-2].startswith(os.path.realpath(cache_base / 'hull/projects') + '/')
                                        or call[-2].startswith(os.path.realpath(self.state) + '/'), call)
                else:
                    # The fixed-context filesystem holds the session directory too.
                    self.assertEqual(self.selinux_calls('chcon'), [])
                self.assertLessEqual({os.path.realpath(self.state), os.path.realpath(self.library)},
                                     {call[1] for call in self.selinux_calls('stat')})
                self.create()

    def test_selinux_launch_refuses_existing_unlabeled_directories(self):
        selinux = self.selinux_tools()
        home = self.base / 'host-home'
        config = home / '.config/fixture-shell'
        self.state.mkdir(mode=0o700)
        self.library.mkdir(mode=0o700, parents=True)
        cache_base = Path(self.env.get('XDG_CACHE_HOME', str(home / '.cache')))
        import hashlib
        proj_hash = hashlib.sha256(str(self.project.resolve()).encode()).hexdigest()
        state_hash = hashlib.sha256(str(self.state.resolve()).encode()).hexdigest()
        existing_cache = cache_base / 'hull/projects' / proj_hash / f'isolated-{state_hash}' / 'shared'
        private_label = 'system_u:object_r:container_file_t:s0:c12,c345'
        cases = (
            ('isolated', {}, self.state, None, 'state directory'),
            ('private label', {}, self.state, private_label, 'state directory'),
            ('read-only', {'FIXTURE_SHELL_STATE_DIR': '', 'FIXTURE_SHELL_READONLY_STATE': '1'}, config, None,
             'state directory'),
            ('project cache', {}, existing_cache, None, 'guest cache directory'),
            ('library', {}, self.library, None, 'toolchain library'),
        )
        for case, values, refused, context, kind in cases:
            with self.subTest(case=case):
                self.contexts.write_text('{}')
                if case == 'read-only':
                    (home / '.config/fixture-shared').mkdir(parents=True, exist_ok=True)
                    config.mkdir(parents=True, exist_ok=True)
                    self.set_context(home / '.config/fixture-shared')
                if case in ('project cache', 'library'):
                    self.set_context(self.state)
                    cur = cache_base
                    cur.mkdir(parents=True, mode=0o700, exist_ok=True)
                    for part in ('hull', 'projects', proj_hash, f'isolated-{state_hash}'):
                        cur = cur / part
                        cur.mkdir(mode=0o700, exist_ok=True)
                        cur.chmod(0o700)
                    for sub in ('shared', 'home-cache', 'home-npm'):
                        (cur / sub).mkdir(mode=0o700, exist_ok=True)
                        (cur / sub).chmod(0o700)
                    if case == 'library':
                        for sub in ('shared', 'home-cache', 'home-npm'):
                            self.set_context(cur / sub)
                        for child in ('.cache', '.npm'):
                            (self.state / child).mkdir(mode=0o700, exist_ok=True)
                            self.set_context(self.state / child)
                if context:
                    self.set_context(refused, context)
                self.log.unlink(missing_ok=True)
                Path(str(self.log) + '.selinux').unlink(missing_ok=True)
                result = self.run_wrapper('-c', 'true', **selinux, **values)
                self.assertEqual(result.returncode, 1, result.stderr)
                self.assertIn(f'{kind} has no container label on this SELinux host: {os.path.realpath(refused)}',
                              result.stderr)
                self.assertIn('--hull-setup', result.stderr)
                self.assertIn(f'chcon -R -t container_file_t -l s0 -- {os.path.realpath(refused)}', result.stderr)
                if case == 'library':
                    self.assertIn('or set FIXTURE_SHELL_TOOLCHAINS=0', result.stderr)
                elif case != 'project cache':
                    # Refused before anything is created in it.
                    self.assertFalse(any(refused.iterdir()))
                self.assertEqual(self.selinux_calls('chcon'), [])
                self.assertFalse([call for call in self.calls() if call[0] in ('create', 'run')])

    def test_qualification_probe_mounts_its_scratch_state_without_label_checks(self):
        # The gate's fresh scratch state is not wrapper-owned: offline, the probe
        # gives it private labels, and it is never checked or labeled here. Its
        # session directory belongs to the launch and is labeled.
        restricted = self.restricted_fixture()
        selinux = self.selinux_tools()
        installation = self.wrapper.parent
        for name in ('qualification_probe.py', 'qualification_runtime.py'):
            shutil.copyfile(ROOT / 'network' / name, installation / 'network' / name)
        phase = installation.parent / ('.fixture-shell-qualification-' + 'e' * 32 + '-test') / 'isolated'
        project, home = phase / 'project', phase / 'home'
        for path in (phase.parent, phase, project, home):
            path.mkdir(mode=0o700)
        input_file = phase / 'input.json'
        input_file.write_text('{}')
        input_file.chmod(0o600)
        result = self.run_wrapper('--hull-qualify-probe', cwd=project, **restricted, **selinux,
                                  HOME=str(home), XDG_CACHE_HOME='', XDG_STATE_HOME='',
                                  FIXTURE_SHELL_STATE_DIR=str(phase / 'state'),
                                  FIXTURE_SHELL_QUALIFICATION_INPUT=str(input_file))
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual([value.rsplit(':', 2)[0] for value in self.create() if value.endswith(':rw,Z')],
                         [str(phase / 'state')])
        self.assertEqual(self.session_label(self.selinux_calls('chcon'),
                                            parent=home / '.local/state/hull/scratch'), [])
        # Every label query/change concerns the session directory alone; mount-option checks stay inside its scratch dir.
        session = self.selinux_calls('chcon')[0][-2]
        work = str(Path(session).parent / 'work')
        self.assertEqual({call[-2] if call[0] == 'chcon' else call[1]
                          for call in self.selinux_calls() if call[0] != 'findmnt'}, {session})
        self.assertLessEqual({call[1] for call in self.selinux_calls('findmnt')}, {session, work})

    def test_selinux_launch_stops_when_a_new_directory_cannot_be_labeled(self):
        selinux = self.selinux_tools()
        result = self.run_wrapper('-c', 'true', **selinux, FAKE_CHCON_STATUS='1')
        self.assertEqual(result.returncode, 1, result.stderr)
        self.assertIn('Permission denied', result.stderr)
        self.assertIn(f'cannot give the new directory the container label on this SELinux host: {self.state}',
                      result.stderr)
        self.assertFalse([call for call in self.calls() if call[0] in ('create', 'run')])

    def test_selinux_launch_labels_its_session_directory_before_any_session_file(self):
        # support-selinux-egress-sessions, design D1: the proxy, the agent and the
        # session engine mount files from the session directory.
        restricted = self.restricted_fixture()
        selinux = self.selinux_tools()
        self.state.mkdir(mode=0o700)
        self.library.mkdir(mode=0o700, parents=True)
        self.set_context(self.state)
        self.set_context(self.library)
        runtime = self.base / 'egress'
        runtime.mkdir(mode=0o700)
        mirror = {'FIXTURE_SHELL_NETWORK': 'mirror', 'FIXTURE_SHELL_NETWORK_RUNTIME_DIR': str(runtime),
                  'FIXTURE_SHELL_EGRESS_IMAGE': 'sha256:' + 'e' * 64}
        scratch_parent = Path(self.env.get('XDG_STATE_HOME', str(self.base / 'host-home/.local/state'))) / 'hull/scratch'
        cache_root = Path(self.env.get('XDG_CACHE_HOME', str(self.base / 'host-home/.cache'))) / 'hull/projects'
        mirror_cache_root = Path(self.env.get('XDG_CACHE_HOME', str(self.base / 'host-home/.cache'))) / 'hull/mirror'
        for mode, values, parent in (('unrestricted', {'FIXTURE_SHELL_NETWORK': 'unrestricted'}, scratch_parent),
                                     ('offline', {}, scratch_parent), ('mirror', mirror, runtime)):
            with self.subTest(mode=mode):
                self.log.unlink(missing_ok=True)
                Path(str(self.log) + '.selinux').unlink(missing_ok=True)
                result = self.run_wrapper('-c', 'true', **(restricted | selinux | values))
                self.assertEqual(result.returncode, 0, result.stderr)
                # Session dir labeled once while empty; any other chcon calls are only for newly created cache/state subdirs.
                remaining = self.session_label(self.selinux_calls('chcon'), parent)
                for call in remaining:
                    self.assertTrue(call[-2].startswith(os.path.realpath(cache_root) + '/')
                                    or call[-2].startswith(os.path.realpath(self.state) + '/')
                                    or (mode == 'mirror' and call[-2] == os.path.realpath(mirror_cache_root)), call)
                self.create()
                # The project's traffic logs stay in netlog/, which no container mounts.
                self.assertEqual([path for path in parent.iterdir() if path.name != 'netlog'], [])
        # A failing label stops the launch before any container call, and the
        # session/scratch directory is removed.
        self.log.unlink(missing_ok=True)
        result = self.run_wrapper('-c', 'true', **(restricted | selinux), FAKE_CHCON_STATUS='1')
        self.assertEqual(result.returncode, 1, result.stderr)
        self.assertIn('cannot give the new directory the container label on this SELinux host: '
                      + str(scratch_parent), result.stderr)
        self.assertFalse([call for call in self.calls() if call[0] in ('create', 'run', 'start')])
        self.assertEqual(list(scratch_parent.iterdir()), [])

    def test_engines_without_selinux_query_and_change_no_label(self):
        selinux = self.selinux_tools() | {'FAKE_SELINUX': 'false'}
        for values in ({}, {'FIXTURE_SHELL_STATE_DIR': ''}, {'FIXTURE_SHELL_STATE_DIR': '', 'FIXTURE_SHELL_READONLY_STATE': '1'}):
            with self.subTest(values=values):
                self.log.unlink(missing_ok=True)
                result = self.run_wrapper('-c', 'true', **selinux, **values)
                self.assertEqual(result.returncode, 0, result.stderr)
                self.create()
        self.assertEqual(self.selinux_calls('stat') + self.selinux_calls('chcon'), [])
        for value in ('', 'yes', 'true\ntrue'):
            with self.subTest(response=value):
                self.log.unlink(missing_ok=True)
                result = self.run_wrapper('-c', 'true', FAKE_SELINUX=value)
                self.assertEqual(result.returncode, 1)
                self.assertIn('invalid engine SELinux state response', result.stderr)
                self.assertFalse([call for call in self.calls() if call[0] in ('create', 'run')])

    def test_budgets_follow_delegated_controllers(self):
        notices = {'memory': 'agent memory budget not enforced: cgroup controller memory',
                   'cpu': 'agent CPU budget not enforced: cgroup controller cpu',
                   'pids': 'agent process budget not enforced: cgroup controller pids'}
        rlimit_notice = ('agent process budget enforced through the process rlimit (1024 tasks of the session user, '
                         'threads included): cgroup controller pids is not delegated')
        old_kernel = 'kernel 5.13.19 counts the process rlimit per user, not per container'
        flags = {'memory': '--memory=6442450944', 'cpu': '--cpus=4', 'pids': '--pids-limit=1024'}
        # Without pids, a kernel from 5.14 counts the process rlimit per container: the
        # fallback applies. An older or unrecognized kernel leaves the budget unenforced.
        for kernel, fallback, reason in (('6.6.87.2-microsoft-standard-WSL2', True, ''),
                                         ('5.13.19', False, old_kernel),
                                         ('unknown', False, 'unrecognized kernel version')):
            for controllers in ('[cpu memory pids]', '[cpuset cpu io memory pids]', '[memory pids]',
                                '[cpu pids]', '[cpu memory]', '[]'):
                # With the pids controller the kernel is never read (process_budget_rule),
                # so those lists run with the first kernel only.
                if 'pids' in controllers[1:-1].split() and not fallback:
                    continue
                with self.subTest(controllers=controllers, kernel=kernel):
                    self.log.unlink(missing_ok=True)
                    result = self.run_wrapper(FAKE_CONTROLLERS=controllers, FAKE_KERNEL=kernel)
                    self.assertEqual(result.returncode, 0, result.stderr)
                    create = self.create()
                    present = controllers[1:-1].split()
                    missing_pids = 'pids' not in present
                    for name in ('memory', 'cpu'):
                        self.assertEqual(flags[name] in create, name in present)
                        self.assertEqual(notices[name] in result.stderr, name not in present)
                    self.assertEqual(flags['pids'] in create, not missing_pids)
                    self.assertEqual('--pids-limit=-1' in create, missing_pids)
                    self.assertNotIn('--ulimit', create)
                    self.assertEqual(self.has_step(create), missing_pids and fallback)
                    self.assertEqual(rlimit_notice in result.stderr, missing_pids and fallback)
                    self.assertEqual(notices['pids'] in result.stderr, missing_pids and not fallback)
                    self.assertEqual(reason != '' and reason in result.stderr, missing_pids and not fallback)
                    self.assertFalse(any(a.startswith('--cpus=') for a in create) and 'cpu' not in present)
                    self.assertTrue(any(c[0] == 'start' for c in self.calls()))
        # cgroupfs reports controllers but applies no limits: nothing is delegated, and the
        # process budget uses the rlimit fallback. The manager is a strict single record.
        self.log.unlink(missing_ok=True)
        result = self.run_wrapper(FAKE_CONTROLLERS='[cpuset cpu io memory hugetlb pids rdma]',
                                  FAKE_CGROUP_MANAGER='cgroupfs')
        self.assertEqual(result.returncode, 0, result.stderr)
        create = self.create()
        self.assertFalse(any(a.startswith(('--memory=', '--cpus=')) for a in create))
        self.assertNotIn('--pids-limit=1024', create)
        self.assertIn('--pids-limit=-1', create)
        self.assertNotIn('--ulimit', create)
        self.assertTrue(self.has_step(create))
        manager = 'the rootless engine uses the cgroupfs cgroup manager, which applies no cgroup limits'
        for budget in ('memory', 'CPU'):
            self.assertIn(f'agent {budget} budget not enforced: {manager}', result.stderr)
        self.assertIn('agent process budget enforced through the process rlimit (1024 tasks of the session user, '
                      'threads included): ' + manager, result.stderr)
        self.log.unlink(missing_ok=True)
        result = self.run_wrapper(FAKE_CONTROLLERS='[cpu memory pids]', FAKE_CGROUP_MANAGER='cgroupfs',
                                  FAKE_KERNEL='5.10.0')
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertFalse(self.has_step(self.create()))
        self.assertIn(f'agent process budget not enforced: {manager}; kernel 5.10.0 counts', result.stderr)
        for env in (dict(FAKE_CGROUP_MANAGER=''), dict(FAKE_CGROUP_MANAGER='Systemd'),
                    dict(FAKE_CGROUP_MANAGER='system d'), dict(FAKE_CGROUP_MANAGER_RAW='systemd\\nsystemd\\n'),
                    dict(FAKE_CGROUP_MANAGER_RAW='systemd\\r\\n'), dict(FAKE_CGROUP_MANAGER_STATUS='3')):
            with self.subTest(manager_response=env):
                self.log.unlink(missing_ok=True)
                result = self.run_wrapper(**env)
                self.assertEqual(result.returncode, 1)
                self.assertRegex(result.stderr, 'unverifiable cgroup manager|cannot query the rootless cgroup manager')
                self.assertFalse(any(c[0] in ('create', 'build', 'image') for c in self.calls()))
        # The fallback uses the selected process budget.
        self.log.unlink(missing_ok=True)
        result = self.run_wrapper(FAKE_CONTROLLERS='[cpu memory]', FIXTURE_SHELL_PIDS_LIMIT='1024')
        self.assertEqual(result.returncode, 0, result.stderr)
        create = self.create()
        self.assertTrue(self.has_step(create, 1024))
        self.assertIn('(1024 tasks of the session user', result.stderr)
        # The kernel is an engine query with the same record and failure rules as the others.
        for env in (dict(FAKE_KERNEL_RAW='6.6.87.2\\n5.10\\n'), dict(FAKE_KERNEL_RAW='6.6.87.2\\r\\n'),
                    dict(FAKE_KERNEL_STATUS='3')):
            with self.subTest(kernel_response=env):
                self.log.unlink(missing_ok=True)
                result = self.run_wrapper(FAKE_CONTROLLERS='[cpu memory]', **env)
                self.assertEqual(result.returncode, 1)
                self.assertRegex(result.stderr, 'invalid engine kernel version response|cannot query the engine kernel')
                self.assertFalse(any(c[0] in ('create', 'build', 'image') for c in self.calls()))
        # A delegated controller whose limit the engine drops still stops the launch;
        # an unenforced limit that unexpectedly appears is rejected too.
        for controllers, reported in (('[memory pids]', '0 0 1024'), ('[memory pids]', '6442450944 4000000000 1024'),
                                      ('[cpu memory]', '6442450944 4000000000 1024'),
                                      ('[cpu memory]', '6442450944 4000000000 2048')):
            with self.subTest(controllers=controllers, reported=reported):
                self.log.unlink(missing_ok=True)
                result = self.run_wrapper(FAKE_CONTROLLERS=controllers, FAKE_AGENT_BUDGETS=reported)
                self.assertEqual(result.returncode, 1)
                self.assertIn('agent resource budgets were not applied', result.stderr)
                self.assertFalse(any(c[0] == 'start' for c in self.calls()))
        for controllers in ('cpu memory pids', '[cpu,memory]', '[CPU]', '[ cpu]', ''):
            with self.subTest(malformed=controllers):
                self.log.unlink(missing_ok=True)
                result = self.run_wrapper(FAKE_CONTROLLERS=controllers)
                self.assertEqual(result.returncode, 1)
                self.assertIn('unverifiable cgroup controller list', result.stderr)
                self.assertFalse(any(c[0] == 'create' for c in self.calls()))
        self.log.unlink(missing_ok=True)
        result = self.run_wrapper(FAKE_CONTROLLERS_STATUS='125')
        self.assertEqual(result.returncode, 1)
        self.assertIn('cannot query the rootless cgroup controllers', result.stderr)

    def test_sensitive_workspaces_refused_before_engine(self):
        home = Path(self.env['HOME'])
        home.mkdir()
        (home / 'project').mkdir()
        etc_link = self.base / 'etc-link'
        etc_link.symlink_to('/etc', target_is_directory=True)
        refused = [(home, ()), (home / 'project', ('--hull-git-worktree',)), (etc_link, ()),
                   (Path('/'), ()), (Path('/tmp'), ())]
        if Path('/mnt').is_dir():
            refused.append((Path('/mnt'), ()))
        for cwd, flags in refused:
            for override in (None, 'true', 'yes', '0', ' 1'):
                with self.subTest(cwd=str(cwd), flags=flags, override=override):
                    self.log.unlink(missing_ok=True)
                    env = {} if override is None else {'FIXTURE_SHELL_ALLOW_UNSAFE_WORKSPACE': override}
                    result = self.run_wrapper(*flags, cwd=cwd, **env)
                    self.assertEqual(result.returncode, 1, result.stderr)
                    self.assertIn('refusing sensitive workspace', result.stderr)
                    self.assertIn('project subdirectory', result.stderr)
                    self.assertFalse(self.calls())
                    self.assertFalse(self.state.exists())
        self.log.unlink(missing_ok=True)
        # An exposed home contains the default toolchain library, which must
        # never be writable through the workspace: the launch stops first.
        xdg_out = {'XDG_CACHE_HOME': str(self.base / 'xdg-cache'), 'XDG_STATE_HOME': str(self.base / 'xdg-state')}
        if hasattr(self, '_guest_tmp'):
            xdg_out = {'XDG_CACHE_HOME': self.env['XDG_CACHE_HOME'], 'XDG_STATE_HOME': self.env['XDG_STATE_HOME']}
        result = self.run_wrapper(cwd=home, FIXTURE_SHELL_ALLOW_UNSAFE_WORKSPACE='1', **xdg_out)
        self.assertEqual(result.returncode, 1, result.stderr)
        self.assertIn('overlaps ' + str(home), result.stderr)
        self.assertFalse(any(c[0] in ('create', 'build') for c in self.calls()))
        self.log.unlink(missing_ok=True)
        result = self.run_wrapper(cwd=home, FIXTURE_SHELL_ALLOW_UNSAFE_WORKSPACE='1',
                                  FIXTURE_SHELL_TOOLCHAINS='0', **xdg_out)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn(f'WARNING: sensitive workspace explicitly exposed read/write: {home}', result.stderr)
        self.assertIn(f'{home}:{home}:rw', self.create())
        self.log.unlink(missing_ok=True)
        self.assertEqual(self.run_wrapper(cwd=home / 'project', **xdg_out).returncode, 0)
        self.assertNotIn('WARNING', self.run_wrapper(cwd=home / 'project', **xdg_out).stderr)

    def test_wsl_drive_roots_refused_but_subdirectories_accepted(self):
        drives = [p for p in Path('/mnt').glob('?') if p.is_dir()] if Path('/mnt').is_dir() else []
        if not drives:
            self.skipTest('no single-letter drive root under /mnt')
        result = self.run_wrapper(cwd=drives[0])
        self.assertEqual(result.returncode, 1)
        self.assertIn('refusing sensitive workspace ' + str(drives[0]), result.stderr)
        self.assertFalse(self.calls())

    def test_windows_system_and_profile_folders_refused_before_engine(self):
        refused = ['/mnt/c/Users', '/mnt/c/Users/me', '/mnt/c/Users/me/AppData', '/mnt/c/Windows',
                   '/mnt/c/Program Files', '/mnt/c/Program Files (x86)', '/mnt/c/ProgramData', '/mnt/d/Users/Public',
                   '/mnt/c/Users/me/Documents', '/mnt/c/Users/me/OneDrive', '/mnt/c/Users/me/OneDrive/Documents',
                   '/mnt/c/Users/me/OneDrive - Example/Documents', '/mnt/c/Users/me/AppData/Local/project',
                   '/mnt/c/Users/me/AppData/Roaming/Microsoft/Windows/Start Menu/Programs/Startup']
        cases = [(path, ()) for path in refused] + [(path.upper().replace('/MNT/', '/mnt/'), ()) for path in refused]
        cases += [('/mnt/c/users/operator', ()), ('/mnt/C/PROGRAM FILES', ()),
                  ('/mnt/c/Users/me/app', ('--hull-git-worktree',))]
        for cwd, flags in cases:
            with self.subTest(cwd=cwd, flags=flags):
                self.log.unlink(missing_ok=True)
                result = self.run_with_windows_drive(cwd, *flags)
                self.assertEqual(result.returncode, 1, result.stderr)
                expected = str(Path(cwd).parent) if flags else cwd
                self.assertIn('refusing sensitive workspace ' + expected, result.stderr)
                self.assertFalse(self.calls())
                self.assertFalse(self.state.exists())
        self.log.unlink(missing_ok=True)
        result = self.run_with_windows_drive('/mnt/c/Users/me', FIXTURE_SHELL_ALLOW_UNSAFE_WORKSPACE='1')
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn('WARNING: sensitive workspace explicitly exposed read/write: /mnt/c/Users/me', result.stderr)
        self.assertIn('/mnt/c/Users/me:/mnt/c/Users/me:rw', self.create())
        for cwd in ('/mnt/c/Users/me/projects/app', '/mnt/c/Users/me/Documents/GitHub/app',
                    '/mnt/c/Users/me/OneDrive/Projects/app', '/mnt/c/Users/me/AppDataFiles', '/mnt/c/WindowsApps'):
            with self.subTest(accepted=cwd):
                self.log.unlink(missing_ok=True)
                result = self.run_with_windows_drive(cwd)
                self.assertEqual(result.returncode, 0, result.stderr)
                self.assertNotIn('WARNING', result.stderr)
                self.assertIn(f'{cwd}:{cwd}:rw', self.create())

    def test_insecure_existing_state_rejected(self):
        self.state.mkdir(mode=0o777)
        self.state.chmod(0o777)
        result = self.run_wrapper()
        self.assertNotEqual(result.returncode, 0)
        self.assertIn('must be private', result.stderr)
        self.assertFalse(any(c[0] == 'create' for c in self.calls()))

    def test_rootful_and_remote_rejected_local_unix_accepted(self):
        cases = ({'FAKE_INFO': 'false linux false'},
                 {'CONTAINER_HOST': 'ssh://other-host'},
                 {'CONTAINER_HOST': 'tcp://127.0.0.1:1234'},
                 {'CONTAINER_CONNECTION': 'machine'},
                 {'FAKE_INFO': 'true linux true'})
        for env in cases:
            self.assertNotEqual(self.run_wrapper(**env).returncode, 0)
        self.assertEqual(self.run_wrapper(FAKE_INFO='true linux true', CONTAINER_HOST='unix:///run/podman/podman.sock').returncode, 0)

    def test_empty_engine_context_reaches_podman_unset(self):
        # Podman treats a set but empty CONTAINER_HOST or CONTAINER_CONNECTION as remote.
        probe = self.bin / 'podman'
        probe.write_text(FAKE.replace("args = sys.argv[1:]",
                         "assert 'CONTAINER_HOST' not in os.environ and 'CONTAINER_CONNECTION' not in os.environ\n"
                         "args = sys.argv[1:]"))
        result = self.run_wrapper('-c', 'true', CONTAINER_HOST='', CONTAINER_CONNECTION='')
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn('create', [c[0] for c in self.calls()])

    def test_timeout_prerequisite_and_independent_help(self):
        restricted = self.base / 'prerequisite-bin'
        restricted.mkdir()
        for name, target in (('bash', '/bin/bash'), ('cat', '/bin/cat'),
                             ('podman', str(self.bin / 'podman'))):
            (restricted / name).symlink_to(target)
        for unsupported in (False, True):
            with self.subTest(unsupported=unsupported):
                if unsupported:
                    timeout = restricted / 'timeout'
                    timeout.write_text('#!/bin/sh\nprintf "unsupported timeout\\n"\n')
                    timeout.chmod(0o755)
                result = self.run_wrapper(PATH=str(restricted))
                self.assertNotEqual(result.returncode, 0)
                self.assertIn('GNU timeout is required', result.stderr)
                self.assertFalse(self.calls())
                self.assertFalse(self.state.exists())
                help_result = self.run_wrapper('--hull-help', PATH=str(restricted))
                self.assertEqual(help_result.returncode, 0, help_result.stderr)

    def test_engine_records_reject_carriage_returns_and_extra_records(self):
        # One capture rule for every read-only query (phase 3-4).
        for env in ({'FAKE_INFO_RAW': 'true linux false\r\n'}, {'FAKE_INFO_RAW': 'true linux false extra\n'},
                    {'FAKE_CONTROLLERS': '[cpu memory pids]\r'}, {'FAKE_CONTROLLERS': '[cpu memory pids]\n[cpu]'}):
            with self.subTest(env=env):
                self.log.unlink(missing_ok=True)
                result = self.run_wrapper(**env)
                self.assertNotEqual(result.returncode, 0)
                self.assertFalse(any(c[0] in ('image', 'build', 'create') for c in self.calls()))

    def test_state_paths_are_checked_before_the_engine(self):
        for value in ('relative/state', '/with:colon', '/with\nnewline'):
            with self.subTest(value=value):
                self.log.unlink(missing_ok=True)
                result = self.run_wrapper(FIXTURE_SHELL_STATE_DIR=value)
                self.assertEqual(result.returncode, 1)
                self.assertIn('FIXTURE_SHELL_STATE_DIR must be an absolute path without colon, CR or LF', result.stderr)
                self.assertEqual(self.calls(), [])

    def test_isolated_children_are_contained_and_private(self):
        # M4: every child of the isolated home and the CA mount parent.
        shared = self.state / '.config/fixture-shared'
        shared.mkdir(parents=True)
        self.state.chmod(0o700)
        (self.state / '.config').chmod(0o700)
        shared.chmod(0o755)
        result = self.run_wrapper()
        self.assertEqual(result.returncode, 1)
        self.assertIn('state directory must be private: ' + str(shared.resolve()), result.stderr)
        shared.chmod(0o700)
        outside = self.base / 'outside-ca'
        outside.mkdir(mode=0o700)
        (self.state / 'ca').symlink_to(outside)
        bundle = self.base / 'bundle.pem'
        bundle.write_text('synthetic certificate bundle')
        result = self.run_wrapper(FIXTURE_SHELL_TRUST_HOST_CA='1', FIXTURE_SHELL_CA_BUNDLE=str(bundle))
        self.assertEqual(result.returncode, 1)
        self.assertIn('isolated configuration escapes state home', result.stderr)
        self.assertFalse(any(c[0] == 'create' for c in self.calls()))

    def test_read_only_state_mounts_existing_directories_read_only(self):
        # U6, M9: shared or isolated state, existing directories only, nothing writable.
        home = Path(self.env['HOME'])
        result = self.run_wrapper(FIXTURE_SHELL_STATE_DIR='', FIXTURE_SHELL_READONLY_STATE='1')
        self.assertEqual(result.returncode, 1)
        self.assertIn('read-only state needs an existing directory', result.stderr)
        self.assertFalse((home / '.config/fixture-shell').exists())
        for relative in ('.config/fixture-shell', '.config/fixture-shared'):
            (home / relative).mkdir(parents=True, exist_ok=True)
            (self.state / relative).mkdir(parents=True, exist_ok=True)
        for isolated, root in (('', home), (str(self.state), self.state)):
            with self.subTest(isolated=bool(isolated)):
                self.log.unlink(missing_ok=True)
                result = self.run_wrapper(FIXTURE_SHELL_STATE_DIR=isolated, FIXTURE_SHELL_READONLY_STATE='yes')
                self.assertEqual(result.returncode, 0, result.stderr)
                create = self.create()
                volumes = [create[i + 1] for i, a in enumerate(create) if a == '--volume']
                for relative in ('.config/fixture-shell', '.config/fixture-shared'):
                    self.assertIn(f'{(root / relative).resolve()}:/fixture-shell-home/{relative}:ro', volumes)
                self.assertFalse(any(v.endswith(':/fixture-shell-home:rw') for v in volumes))
                self.assertFalse(any(v.endswith(':rw') and '/fixture-shell-home' in v for v in volumes))

    def test_response_validation_composes_with_launch_modes(self):
        for isolated in ('', str(self.state)):
            for shell in (False, True):
                for bad in (False, True):
                    with self.subTest(isolated=isolated, shell=shell, bad=bad):
                        self.log.unlink(missing_ok=True)
                        options = ['--hull-build', '--hull-git-worktree']
                        if shell:
                            options.append('--hull-shell')
                        raw = 'true linux false\n' + ('\n' if bad else '')
                        result = self.run_wrapper(*options, FIXTURE_SHELL_STATE_DIR=isolated, FAKE_INFO_RAW=raw)
                        self.assertEqual(result.returncode == 0, not bad, result.stderr)
                        self.assertEqual(any(c[0] in ('build', 'image', 'create') for c in self.calls()), not bad)
                        self.assertFalse(any(c[0] == '--remote' for c in self.calls()))

    def test_pathless_or_relative_unix_launch_endpoint_rejected_before_query(self):
        for endpoint in ('unix://', 'unix:///', 'unix://////', 'unix://relative/socket'):
            with self.subTest(endpoint=endpoint):
                self.log.unlink(missing_ok=True)
                result = self.run_wrapper('--hull-build', CONTAINER_HOST=endpoint)
                self.assertNotEqual(result.returncode, 0)
                self.assertIn('absolute Unix socket path', result.stderr)
                self.assertEqual(self.calls(), [])

    def test_help_with_pathless_launch_endpoint(self):
        result = self.run_wrapper('--hull-help', CONTAINER_HOST='unix:///')
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn('absolute socket pathname', result.stdout)
        self.assertEqual(self.calls(), [])
        self.assertFalse(self.state.exists())

    def test_shared_state_default_and_override(self):
        for custom in ('', str(self.base / 'custom config')):
            with self.subTest(custom=custom):
                self.log.unlink(missing_ok=True)
                result = self.run_wrapper(FIXTURE_SHELL_STATE_DIR='', FIXTURE_SHELL_CONFIG_DIR=custom)
                self.assertEqual(result.returncode, 0, result.stderr)
                home = Path(self.env['HOME'])
                source = Path(custom) if custom else home / '.config/fixture-shell'
                self.assertIn(f'{source}:/fixture-shell-home/.config/fixture-shell:rw', self.create())
                self.assertIn(f'{home}/.config/fixture-shared:/fixture-shell-home/.config/fixture-shared:rw', self.create())
                self.assertNotIn(f'{self.state}:/fixture-shell-home:rw', self.create())
                self.assertNotIn(f'{home}/.cache:/fixture-shell-home/.cache:rw', self.create())
                if (home / '.cache').exists():
                    self.assertEqual([p.name for p in (home / '.cache').iterdir()], ['hull'])
                # Only the toolchain library is created below ~/.local/share.
                self.assertEqual([p.name for p in (home / '.local/share').iterdir()], ['hull-toolchains'])

    def test_state_conflict_fails_without_engine(self):
        result = self.run_wrapper(FIXTURE_SHELL_CONFIG_DIR=str(self.base / 'custom'))
        self.assertNotEqual(result.returncode, 0)
        self.assertIn('conflicts', result.stderr)
        self.assertFalse(self.calls())

    def test_state_overlapping_the_workspace_fails_without_engine(self):
        alias = self.base / 'alias'
        alias.symlink_to(self.project)
        for case, state in (('workspace', self.project), ('inside', self.project / '.hull-state'),
                            ('containing', self.project.parent), ('symlink', alias / 'state')):
            with self.subTest(case=case):
                self.log.unlink(missing_ok=True)
                result = self.run_wrapper(FIXTURE_SHELL_STATE_DIR=str(state))
                self.assertNotEqual(result.returncode, 0)
                self.assertIn('FIXTURE_SHELL_STATE_DIR must not overlap the workspace: ' + str(state), result.stderr)
                self.assertFalse(self.calls())
                self.assertFalse((self.project / '.hull-state').exists())
        result = self.run_wrapper('--hull-git-worktree', FIXTURE_SHELL_STATE_DIR=str(self.project.parent / 'state'))
        self.assertNotEqual(result.returncode, 0)
        self.assertIn('must not overlap the workspace', result.stderr)
        self.assertFalse(self.calls())

    def test_private_creation_does_not_change_host_command_umask(self):
        for mask in (0o022, 0o002):
            for isolated in (False, True):
                with self.subTest(mask=oct(mask), isolated=isolated):
                    home = self.base / f'home-{mask}-{isolated}'
                    state = self.base / f'state-{mask}-{isolated}'
                    umask_log = self.base / f'umask-{mask}-{isolated}.jsonl'
                    result = self.run_wrapper('--hull-build', '-c', 'true', caller_umask=mask,
                                              HOME=str(home), FAKE_UMASK_LOG=str(umask_log),
                                              FIXTURE_SHELL_STATE_DIR=str(state) if isolated else '')
                    self.assertEqual(result.returncode, 0, result.stderr)
                    observations = [json.loads(line) for line in umask_log.read_text().splitlines()]
                    self.assertTrue({'build', 'create', 'start', 'rm'} <= {c for c, _ in observations})
                    self.assertTrue(all(actual == mask for _, actual in observations), observations)
                    root = state if isolated else home
                    for relative in ('.', '.config', '.config/fixture-shell', '.config/fixture-shared'):
                        self.assertEqual((root / relative).stat().st_mode & 0o777, 0o700)

    def test_shell_state_and_history_location(self):
        for isolated in ('', str(self.state)):
            with self.subTest(isolated=isolated):
                self.log.unlink(missing_ok=True)
                result = self.run_wrapper(FIXTURE_SHELL_STATE_DIR=isolated)
                self.assertEqual(result.returncode, 0, result.stderr)
                environment = self.environment()
                self.assertIn('HOME=/fixture-shell-home', environment)
                self.assertIn('FIXTURE_SHELL_CONFIG_DIR=/fixture-shell-home/.config/fixture-shell', environment)
                self.assertIn('HISTFILE=/fixture-shell-home/.config/fixture-shell/bash_history', environment)
                volumes = self.volumes()
                if isolated:
                    self.assertIn(f'{self.state}:/fixture-shell-home:rw', volumes)
                else:
                    home = Path(self.env['HOME'])
                    self.assertIn(f'{home}/.config/fixture-shell:/fixture-shell-home/.config/fixture-shell:rw',
                                  volumes)
                    self.assertIn(f'{home}/.config/fixture-shared:/fixture-shell-home/.config/fixture-shared:rw', volumes)

    def test_state_alias_and_configuration_escape(self):
        self.state.mkdir(mode=0o700)
        alias = self.base / 'state-alias'
        alias.symlink_to(self.state)
        self.assertEqual(self.run_wrapper(FIXTURE_SHELL_STATE_DIR=str(alias)).returncode, 0)
        self.assertIn(f'{self.state}:/fixture-shell-home:rw', self.create())
        outside = self.base / 'outside'
        outside.mkdir()
        for relative in ('.config/fixture-shell', '.config/fixture-shared'):
            with self.subTest(relative=relative):
                target = self.state / relative
                target.rmdir()
                target.symlink_to(outside)
                self.log.unlink(missing_ok=True)
                result = self.run_wrapper()
                self.assertNotEqual(result.returncode, 0)
                self.assertIn('escapes', result.stderr)
                self.assertFalse(any(c[0] == 'create' for c in self.calls()))
                target.unlink()
                target.mkdir(mode=0o700)

    def test_private_existing_configuration_and_wrong_owner(self):
        self.state.mkdir(mode=0o700)
        config = self.state / '.config/fixture-shell'
        config.mkdir(mode=0o755, parents=True)
        result = self.run_wrapper()
        self.assertNotEqual(result.returncode, 0)
        self.assertIn(str(config), result.stderr)
        self.assertEqual(config.stat().st_mode & 0o777, 0o755)
        config.chmod(0o700)
        stat = self.bin / 'stat'
        stat.write_text('#!/bin/bash\nif [[ "$2" == %u ]]; then echo 999999; else exec /usr/bin/stat "$@"; fi\n')
        stat.chmod(0o755)
        result = self.run_wrapper()
        self.assertNotEqual(result.returncode, 0)
        self.assertIn('belong', result.stderr)

    def test_inaccessible_state_and_ignored_permissions(self):
        # Every state directory the caller cannot enter, or cannot create, stops
        # with the wrapper's own diagnostic and hint, never a raw shell error.
        home = self.base / 'host-home'
        config = home / '.config/fixture-shell'
        shared = home / '.config/fixture-shared'
        cases = [
            ('isolated home', {}, [self.state], self.state, 'not accessible'),
            ('isolated child', {}, [self.state, self.state / '.config/fixture-shell'],
             self.state / '.config/fixture-shell', 'not accessible'),
            ('shared configuration', {'FIXTURE_SHELL_STATE_DIR': ''}, [config], config, 'not accessible'),
            ('shared directory', {'FIXTURE_SHELL_STATE_DIR': ''}, [config, shared], shared, 'not accessible'),
            ('read-only state', {'FIXTURE_SHELL_STATE_DIR': '', 'FIXTURE_SHELL_READONLY_STATE': '1'},
             [config, shared], config, 'not accessible'),
            ('uncreatable', {'FIXTURE_SHELL_STATE_DIR': ''}, [], config, 'cannot create'),
        ]
        for name, env, directories, locked, problem in cases:
            with self.subTest(name=name):
                shutil.rmtree(home, ignore_errors=True)
                shutil.rmtree(self.state, ignore_errors=True)
                home.mkdir(mode=0o700)
                for directory in directories:
                    directory.mkdir(mode=0o700, parents=True, exist_ok=True)
                target = home if problem == 'cannot create' else locked
                target.chmod(0o500 if problem == 'cannot create' else 0o000)
                self.log.unlink(missing_ok=True)
                try:
                    result = self.run_wrapper(**env)
                finally:
                    target.chmod(0o700)
                self.assertEqual(result.returncode, 1, result.stderr)
                self.assertIn(f'fixture-shell: ', result.stderr)
                self.assertIn(f'{problem}', result.stderr)
                self.assertIn(str(locked), result.stderr)
                self.assertIn('choose another directory', result.stderr)
                self.assertNotIn('Permission denied', result.stderr)
                self.assertFalse(any(c[0] in ('image', 'build', 'create') for c in self.calls()), name)
        shutil.rmtree(self.state, ignore_errors=True)
        stat = self.bin / 'stat'
        stat.write_text('#!/bin/bash\nif [[ "$2" == %a ]]; then echo 777; else exec /usr/bin/stat "$@"; fi\n')
        stat.chmod(0o755)
        self.assertIn('native Linux storage', self.run_wrapper().stderr)

    def test_composition_and_independence_in_both_state_modes(self):
        # Each state mode and each shell value once.
        for isolated, shell in (('', False), (str(self.state), True)):
            with self.subTest(isolated=isolated, shell=shell):
                self.log.unlink(missing_ok=True)
                options = ['--hull-build', '--hull-git-worktree', '-c', 'true']
                if shell:
                    options.append('--hull-shell')
                result = self.run_wrapper(*options, FIXTURE_SHELL_STATE_DIR=isolated)
                self.assertEqual(result.returncode, 0, result.stderr)
                create = self.create()
                self.assertNotIn('--dangerously-skip-permissions', create)
                self.assertFalse(any('podman.sock' in a for a in create))
                unsets = [a for i, a in enumerate(create[1:]) if create[i] == '--unsetenv']
                self.assertIn('CONTAINER_HOST', unsets)
                self.assertIn('CONTAINER_CONNECTION', unsets)
                self.assertNotIn('--read-only-tmpfs=false', create)
                mounts = [create[i+1] for i, arg in enumerate(create) if arg == '--tmpfs']
                # U7 / storage-classes: /tmp, /run and /var/tmp stay tmpfs (128m/32m/64m);
                # shared-state /hull-home is backed by per-session guest scratch instead of tmpfs.
                expected = ['/tmp:rw,nosuid,nodev,noexec,size=128m,mode=1777',
                            '/run:rw,nosuid,nodev,noexec,size=32m',
                            '/var/tmp:rw,nosuid,nodev,noexec,size=64m,mode=1777']
                self.assertEqual(mounts, expected)
                volumes = [create[i+1] for i, arg in enumerate(create) if arg == '--volume']
                self.assertTrue(any(v.endswith(':/hull-scratch:rw,nosuid,nodev') for v in volumes), volumes)
                self.assertTrue(any(v.endswith(':/hull-cache:rw,nosuid,nodev,noexec') for v in volumes), volumes)
                if not isolated:
                    self.assertTrue(any(v.endswith('/home:/fixture-shell-home:rw,nosuid,nodev,noexec') for v in volumes), volumes)
                else:
                    self.assertTrue(any(v.endswith(':/fixture-shell-home/.cache:rw,nosuid,nodev,noexec') for v in volumes), volumes)
                    self.assertTrue(any(v.endswith(':/fixture-shell-home/.npm:rw,nosuid,nodev,noexec') for v in volumes), volumes)
                self.assertIn(f'{self.project.parent}:{self.project.parent}:rw', create)

    def test_host_launch_endpoint_is_not_forwarded(self):
        probe = self.bin / 'podman'
        probe.write_text(FAKE.replace("args = sys.argv[1:]",
                         "assert os.environ['CONTAINER_HOST'] == 'unix:///launch/socket'\nargs = sys.argv[1:]"))
        result = self.run_wrapper('--hull-build', '-c', 'true', CONTAINER_HOST='unix:///launch/socket')
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn('--unsetenv', self.create())

    def test_symlink_invocation_and_native_permissions(self):
        alias = self.base / 'agent-alias'
        alias.symlink_to(WRAPPER)
        result = subprocess.run([str(alias), '--hull-build', '--dangerously-skip-permissions'],
                                cwd=self.project, env=self.env, input='', text=True, capture_output=True)
        self.assertEqual(result.returncode, 0, result.stderr)
        build = next(c for c in self.calls() if c[0] == 'build')
        self.assertEqual(build[-3:], ['--file', str(ROOT / 'Containerfile'), str(ROOT)])
        self.assertEqual(self.create()[-1], '--dangerously-skip-permissions')

    def test_host_sandbox_dir_default_shared_and_readonly_mounts(self):
        host_root = self.base / 'host-hull'
        host_root.mkdir(mode=0o700)
        result = self.run_wrapper(
            '--hull-build', '-c', 'true',
            FIXTURE_SHELL_STATE_DIR='',
            WRAPPER_HOST_SANDBOX_DIR=str(host_root),
        )
        self.assertEqual(result.returncode, 0, result.stderr)
        expected_config = (host_root / 'fixture-shell' / 'config').resolve()
        expected_shared = (host_root / 'shared' / '.config/fixture-shared').resolve()
        self.assertTrue(expected_config.is_dir())
        self.assertTrue(expected_shared.is_dir())
        create = self.create()
        self.assertIn(f'{expected_config}:/fixture-shell-home/.config/fixture-shell:rw', create)
        self.assertIn(f'{expected_shared}:/fixture-shell-home/.config/fixture-shared:rw', create)
        # Read-only mode uses the same host-backed directories read-only without creating missing dirs.
        self.log.unlink(missing_ok=True)
        ro = self.run_wrapper(
            '--hull-build', '-c', 'true',
            FIXTURE_SHELL_STATE_DIR='',
            FIXTURE_SHELL_READONLY_STATE='1',
            WRAPPER_HOST_SANDBOX_DIR=str(host_root),
        )
        self.assertEqual(ro.returncode, 0, ro.stderr)
        ro_create = self.create()
        self.assertIn(f'{expected_config}:/fixture-shell-home/.config/fixture-shell:ro', ro_create)
        self.assertIn(f'{expected_shared}:/fixture-shell-home/.config/fixture-shared:ro', ro_create)
        shutil.rmtree(expected_shared)
        missing_ro = self.run_wrapper(
            '--hull-build', '-c', 'true',
            FIXTURE_SHELL_STATE_DIR='',
            FIXTURE_SHELL_READONLY_STATE='1',
            WRAPPER_HOST_SANDBOX_DIR=str(host_root),
        )
        self.assertEqual(missing_ro.returncode, 1)
        self.assertIn(str(expected_shared), missing_ro.stderr)
        self.assertFalse(expected_shared.exists())

    def test_host_verified_drvfs_admission_and_fail_closed_in_core_sh(self):
        host_root = self.base / 'drvfs-root'
        cfg = host_root / 'fixture-shell' / 'config'
        cfg.mkdir(parents=True, mode=0o777)
        cfg.chmod(0o777)
        shared = host_root / 'shared' / '.config/fixture-shared'
        shared.mkdir(parents=True, mode=0o777)
        shared.chmod(0o777)
        outside = self.base / 'outside-dir'
        outside.mkdir(mode=0o777)
        outside.chmod(0o777)
        link = host_root / 'fixture-shell' / 'cfg-link'
        link.symlink_to(cfg)
        stat_shim = self.bin / 'stat'
        stat_shim.write_text(
            '#!/bin/bash\n'
            'target="${@: -1}"\n'
            f'if [[ "$2" == %a && ( "$target" == "{host_root}"* || "$target" == "{outside}"* ) ]]; then echo 777; else exec /usr/bin/stat "$@"; fi\n'
        )
        stat_shim.chmod(0o755)
        findmnt_shim = self.bin / 'findmnt'
        findmnt_shim.write_text(
            '#!/bin/bash\n'
            'target="${@: -1}"\n'
            'if [[ "$*" == *FSTYPE* ]]; then\n'
            f'    if [[ "$target" == "{host_root}"* || "$target" == "{outside}"* ]]; then echo "${{FAKE_FSTYPE:-ext4}}"; else echo ext4; fi\n'
            '    exit 0\n'
            'fi\n'
            'echo "rw,relatime"\n'
        )
        findmnt_shim.chmod(0o755)
        # Admitted on confirmed drvfs/9p strictly inside WRAPPER_HOST_SANDBOX_DIR with WRAPPER_HOST_SANDBOX_DRVFS=1.
        for fstype in ('drvfs', '9p'):
            self.log.unlink(missing_ok=True)
            ok = self.run_wrapper(
                '--hull-build', '-c', 'true',
                FIXTURE_SHELL_STATE_DIR='',
                WRAPPER_HOST_SANDBOX_DIR=str(host_root),
                WRAPPER_HOST_SANDBOX_DRVFS='1',
                FAKE_FSTYPE=fstype,
            )
            self.assertEqual(ok.returncode, 0, ok.stderr)
        # Refused when fstype is ext4 or virtiofs, even with WRAPPER_HOST_SANDBOX_DRVFS=1.
        for fstype in ('ext4', 'virtiofs'):
            bad = self.run_wrapper(
                '--hull-build', '-c', 'true',
                FIXTURE_SHELL_STATE_DIR='',
                WRAPPER_HOST_SANDBOX_DIR=str(host_root),
                WRAPPER_HOST_SANDBOX_DRVFS='1',
                FAKE_FSTYPE=fstype,
            )
            self.assertEqual(bad.returncode, 1)
            self.assertIn('state directory must be private', bad.stderr)
        # Refused when WRAPPER_HOST_SANDBOX_DRVFS is unset.
        unverified = self.run_wrapper(
            '--hull-build', '-c', 'true',
            FIXTURE_SHELL_STATE_DIR='',
            WRAPPER_HOST_SANDBOX_DIR=str(host_root),
            FAKE_FSTYPE='drvfs',
        )
        self.assertEqual(unverified.returncode, 1)
        self.assertIn('state directory must be private', unverified.stderr)
        # Refused when state directory is outside WRAPPER_HOST_SANDBOX_DIR or is a symlink under it.
        for bad_cfg in (outside, link):
            bad = self.run_wrapper(
                '--hull-build', '-c', 'true',
                FIXTURE_SHELL_STATE_DIR='',
                FIXTURE_SHELL_CONFIG_DIR=str(bad_cfg),
                WRAPPER_HOST_SANDBOX_DIR=str(host_root),
                WRAPPER_HOST_SANDBOX_DRVFS='1',
                FAKE_FSTYPE='drvfs',
            )
            self.assertEqual(bad.returncode, 1, str(bad_cfg))
            self.assertIn('state directory must be private', bad.stderr)

    def test_canonical_project_path_matches_acl_table(self):
        # Compare launcher/core.sh canonical_project_path() against setup/acl.py:project_path()
        # across normal repos, linked worktrees, subdirectories, symlinks, and forged .git files.
        import hashlib
        setup_dir = str(ROOT / 'setup')
        sys.path.insert(0, setup_dir)
        try:
            import acl
        finally:
            sys.path.remove(setup_dir)
        cases_root = self.base / 'worktree-cases'
        cases_root.mkdir()
        plain = cases_root / 'plain dir'
        plain.mkdir()
        repo = cases_root / 'main repo'
        (repo / '.git/worktrees/wt1').mkdir(parents=True)
        (repo / 'sub/deep').mkdir(parents=True)
        wt = cases_root / 'linked wt'
        (wt / 'sub/deep').mkdir(parents=True)
        (wt / '.git').write_text(f'gitdir: {repo / ".git/worktrees/wt1"}\n')
        (repo / '.git/worktrees/wt1/gitdir').write_text(f'{wt / ".git"}\n')
        (repo / '.git/worktrees/wt1/commondir').write_text('../..\n')
        # Forged one-way .git pointing at repo's worktree admin dir without back-pointer match.
        forged = cases_root / 'forged-wt'
        forged.mkdir()
        (forged / '.git').write_text(f'gitdir: {repo / ".git/worktrees/wt1"}\n')
        # Symlink .git inside a child of main repo is skipped, so parent .git dir matches.
        sym_sub = repo / 'symchild'
        sym_sub.mkdir()
        (sym_sub / '.git').symlink_to(wt / '.git')
        # Broken commondir.
        broken = cases_root / 'broken-wt'
        (repo / '.git/worktrees/broken').mkdir(parents=True)
        broken.mkdir()
        (broken / '.git').write_text(f'gitdir: {repo / ".git/worktrees/broken"}\n')
        (repo / '.git/worktrees/broken/gitdir').write_text(f'{broken / ".git"}\n')
        (repo / '.git/worktrees/broken/commondir').write_text('/nonexistent/elsewhere\n')
        # Oversized .git file (>4096 bytes).
        oversized = cases_root / 'oversized'
        oversized.mkdir()
        (oversized / '.git').write_text('gitdir: ' + 'a' * 5000 + '\n')

        targets = [plain, repo, repo / 'sub/deep', wt, wt / 'sub/deep', forged, sym_sub, broken, oversized]
        core_lines = (ROOT / 'launcher/core.sh').read_text().splitlines(keepends=True)
        def extract_fn(name):
            start = next(i for i, line in enumerate(core_lines) if line == f'{name}() {{\n')
            end = next(i for i in range(start, len(core_lines)) if core_lines[i] == '}\n')
            return ''.join(core_lines[start:end + 1])
        script = ('set -Eeuo pipefail\n' + extract_fn('read_git_meta_line') + extract_fn('canonical_project_path')
                  + 'for p in "$@"; do canonical_project_path "$p"; printf "\\0"; done\n')
        res = subprocess.run(['bash', '-c', script, 'check', *(str(t) for t in targets)],
                             capture_output=True, text=True, check=True)
        bash_paths = res.stdout.split('\0')[:-1]
        self.assertEqual(len(bash_paths), len(targets))
        for target, bash_out in zip(targets, bash_paths):
            with self.subTest(target=target.name):
                py_out = str(acl.project_path(target))
                self.assertEqual(bash_out, py_out)
                self.assertEqual(hashlib.sha256(bash_out.encode()).hexdigest(), acl.project_key(py_out))

    def test_guest_storage_refuses_host_shares_and_overlaps(self):
        cache_base = self.base / 'guest-cache'
        state_base = self.base / 'guest-state'
        findmnt_shim = self.bin / 'findmnt'
        findmnt_shim.write_text(
            '#!/bin/bash\n'
            'if [[ "$*" == *FSTYPE* ]]; then echo "${FAKE_FSTYPE:-ext4}"; exit 0; fi\n'
            'echo "rw,relatime"\n'
        )
        findmnt_shim.chmod(0o755)
        for fstype in ('virtiofs', 'drvfs', '9p'):
            with self.subTest(fstype=fstype):
                res = self.run_wrapper('-c', 'true', XDG_CACHE_HOME=str(cache_base),
                                       XDG_STATE_HOME=str(state_base), FAKE_FSTYPE=fstype)
                self.assertEqual(res.returncode, 1)
                self.assertIn('native Linux guest storage', res.stderr)
                self.assertIn(fstype, res.stderr)
                self.assertFalse([c for c in self.calls() if c[0] in ('create', 'start')])
        # Overlap with workspace is refused even on native ext4.
        bad_overlap = self.run_wrapper('-c', 'true', XDG_CACHE_HOME=str(self.project / 'cache'),
                                       XDG_STATE_HOME=str(state_base), FAKE_FSTYPE='ext4')
        self.assertEqual(bad_overlap.returncode, 1)
        self.assertIn('must not overlap the workspace', bad_overlap.stderr)
        # Symlink below hull/ cache root is refused.
        target = self.base / 'symlink-target'
        target.mkdir(mode=0o700)
        (cache_base / 'hull').mkdir(parents=True, mode=0o700)
        (cache_base / 'hull/projects').symlink_to(target)
        bad_link = self.run_wrapper('-c', 'true', XDG_CACHE_HOME=str(cache_base),
                                    XDG_STATE_HOME=str(state_base), FAKE_FSTYPE='ext4')
        self.assertEqual(bad_link.returncode, 1)
        self.assertIn('symbolic link', bad_link.stderr)

    def test_scratch_reconcile_reclaims_dead_and_preserves_live_and_foreign_pidns(self):
        cache_base = Path(self.env.get('XDG_CACHE_HOME', str(self.base / 'host-home/.cache')))
        state_base = Path(self.env.get('XDG_STATE_HOME', str(self.base / 'host-home/.local/state')))
        scratch_root = state_base / 'hull/scratch'
        (state_base / 'hull').mkdir(parents=True, mode=0o700, exist_ok=True)
        (state_base / 'hull').chmod(0o700)
        scratch_root.mkdir(mode=0o700, exist_ok=True)
        scratch_root.chmod(0o700)
        # Current process PID identity so live session is preserved.
        stat_fields = Path(f'/proc/{os.getpid()}/stat').read_text().rsplit(')', 1)[1].split()
        pidns_link = os.readlink(f'/proc/{os.getpid()}/ns/pid')
        pidns = pidns_link[len('pid:['):-1] if pidns_link.startswith('pid:[') else ''
        live_owner = f'{os.getpid()}-{stat_fields[19]}' + (f'-{pidns}' if pidns else '')
        dead_dir = scratch_root / 'session.deadlauncher1'
        live_dir = scratch_root / 'session.livelauncher1'
        foreign_dir = scratch_root / 'session.foreignns001'
        stale_ownerless = scratch_root / 'session.staleowner01'
        fresh_ownerless = scratch_root / 'session.freshowner01'
        for d in (dead_dir, live_dir, foreign_dir, stale_ownerless, fresh_ownerless):
            d.mkdir(mode=0o700)
        (dead_dir / 'owner').write_text('999999999-12345' + (f'-{pidns}' if pidns else '') + '\n')
        (live_dir / 'owner').write_text(live_owner + '\n')
        (foreign_dir / 'owner').write_text('999999999-12345-9999999999\n')
        old_time = time.time() - 120
        os.utime(stale_ownerless, (old_time, old_time))

        res = self.run_wrapper('-c', 'true', XDG_CACHE_HOME=str(cache_base), XDG_STATE_HOME=str(state_base))
        self.assertEqual(res.returncode, 0, res.stderr)
        self.assertFalse(dead_dir.exists())
        self.assertFalse(stale_ownerless.exists())
        self.assertTrue(live_dir.exists())
        self.assertTrue(foreign_dir.exists())
        self.assertTrue(fresh_ownerless.exists())
        # This launch's own scratch directory was cleaned up on exit.
        remaining = {p.name for p in scratch_root.iterdir()}
        self.assertEqual(remaining, {live_dir.name, foreign_dir.name, fresh_ownerless.name})

    def test_unrestricted_launch_without_python_computes_project_cache_and_scratch(self):
        # Strip python3 from PATH while keeping fake podman and GNU coreutils available.
        import hashlib
        no_py_bin = self.base / 'no-py-bin'
        no_py_bin.mkdir()
        (no_py_bin / 'podman').write_text(
            '#!/bin/sh\n'
            'case "$1" in\n'
            '  info)\n'
            '    case "$*" in\n'
            '      *Rootless*) echo "true linux false" ;;\n'
            '      *CgroupControllers*) echo "[memory cpu pids]" ;;\n'
            '      *CgroupManager*) echo "systemd" ;;\n'
            '      *Kernel*) echo "6.12.0" ;;\n'
            '      *SELinuxEnabled*) echo "false" ;;\n'
            '    esac ;;\n'
            '  image)\n'
            '    case "$2" in\n'
            '      exists) exit 0 ;;\n'
            f'      inspect) case "$*" in *build-inputs-hash*) echo "{BUILD_HASH}" ;; *Os*) echo "linux $(uname -m | sed s/x86_64/amd64/\;s/aarch64/arm64/)" ;; esac ;;\n'
            '    esac ;;\n'
            '  ps) : ;;\n'
            '  create) echo "aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa" ;;\n'
            '  inspect) echo "6442450944 4000000000 1024 []" ;;\n'
            '  start|rm) : ;;\n'
            'esac\n'
        )
        (no_py_bin / 'podman').chmod(0o755)
        for tool in ('bash', 'timeout', 'readlink', 'stat', 'sha256sum', 'id', 'dirname', 'mkdir',
                     'mktemp', 'mv', 'rm', 'sed', 'date', 'findmnt', 'uname'):
            path = shutil.which(tool)
            if path:
                (no_py_bin / tool).symlink_to(path)
        repo = self.base / 'no-py-repo'
        (repo / '.git/worktrees/wt').mkdir(parents=True)
        wt = self.base / 'no-py-wt'
        wt.mkdir()
        (wt / '.git').write_text(f'gitdir: {repo / ".git/worktrees/wt"}\n')
        (repo / '.git/worktrees/wt/gitdir').write_text(f'{wt / ".git"}\n')
        (repo / '.git/worktrees/wt/commondir').write_text('../..\n')
        cache_base = Path(self.env.get('XDG_CACHE_HOME', str(self.base / 'host-home/.cache'))) / 'nopy'
        state_base = Path(self.env.get('XDG_STATE_HOME', str(self.base / 'host-home/.local/state'))) / 'nopy'
        res = self.run_wrapper(
            '-c', 'true', cwd=wt,
            PATH=str(no_py_bin),
            FIXTURE_SHELL_TOOLCHAINS='0',
            FIXTURE_SHELL_STATE_DIR='',
            XDG_CACHE_HOME=str(cache_base),
            XDG_STATE_HOME=str(state_base),
        )
        self.assertEqual(res.returncode, 0, res.stderr)
        expected_hash = hashlib.sha256(str(repo.resolve()).encode()).hexdigest()
        self.assertTrue((cache_base / 'hull/projects' / expected_hash / 'shared').is_dir())
        meta = cache_base / 'hull/projects' / expected_hash / '.project'
        self.assertTrue(meta.is_file())
        self.assertEqual(meta.stat().st_mode & 0o777, 0o600)
        ts_line, path_line = meta.read_text(encoding='utf-8').splitlines()
        self.assertTrue(ts_line.isdigit())
        self.assertEqual(path_line, str(repo.resolve()))
        self.assertEqual(list((state_base / 'hull/scratch').iterdir()), [])

    def test_trusted_mirror_cache_wiring_readonly_selinux_and_agent_isolation(self):
        cache_base = Path(self.env.get('XDG_CACHE_HOME', str(self.base / 'host-home/.cache'))) / 'mirror-test'
        state_base = Path(self.env.get('XDG_STATE_HOME', str(self.base / 'host-home/.local/state'))) / 'mirror-test'
        mirror_dir = cache_base / 'hull/mirror'
        mirror_vals = self.mirror_values()
        offline_vals = mirror_vals | {'FIXTURE_SHELL_NETWORK': 'offline'}
        # Offline mode does not create hull/mirror and passes no --mirror-cache.
        offline_res = self.run_wrapper('-c', 'true', **offline_vals,
                                       XDG_CACHE_HOME=str(cache_base), XDG_STATE_HOME=str(state_base))
        self.assertEqual(offline_res.returncode, 0, offline_res.stderr)
        self.assertFalse(mirror_dir.exists())
        # READONLY_STATE=1 with absent hull/mirror does not create it and omits /cache.
        self.log.unlink(missing_ok=True)
        Path(str(self.log) + '.control').unlink(missing_ok=True)
        self.state.mkdir(mode=0o700, exist_ok=True)
        ro_absent = self.run_wrapper('-c', 'true', **mirror_vals,
                                     FIXTURE_SHELL_READONLY_STATE='1',
                                     XDG_CACHE_HOME=str(cache_base), XDG_STATE_HOME=str(state_base))
        self.assertEqual(ro_absent.returncode, 0, ro_absent.stderr)
        self.assertFalse(mirror_dir.exists())
        control_lines = [json.loads(line) for line in Path(str(self.log) + '.control').read_text().splitlines()]
        self.assertFalse(any('--mirror-cache' in call for call in control_lines))
        # Normal mirror mode creates 0700 hull/mirror and mounts /cache:rw ONLY in the proxy container.
        self.log.unlink(missing_ok=True)
        Path(str(self.log) + '.control').unlink(missing_ok=True)
        rw_res = self.run_wrapper('-c', 'true', **mirror_vals,
                                  XDG_CACHE_HOME=str(cache_base), XDG_STATE_HOME=str(state_base))
        self.assertEqual(rw_res.returncode, 0, rw_res.stderr)
        self.assertTrue(mirror_dir.is_dir())
        self.assertEqual(mirror_dir.stat().st_mode & 0o777, 0o700)
        creates = [call for call in self.calls() if call[0] == 'create']
        proxy_create = next(call for call in creates if 'EGRESS_MODE=mirror' in call)
        agent_create = self.agent_create()
        proxy_vols = [proxy_create[i + 1] for i, v in enumerate(proxy_create) if v == '--volume']
        agent_vols = [agent_create[i + 1] for i, v in enumerate(agent_create) if v == '--volume']
        self.assertIn(f'{mirror_dir}:/cache:rw,nosuid,nodev,noexec', proxy_vols)
        self.assertIn('EGRESS_MIRROR_CACHE=/cache', proxy_create)
        self.assertNotIn('EGRESS_MIRROR_CACHE_RO=1', proxy_create)
        self.assertFalse(any('hull/mirror' in vol or ':/cache' in vol for vol in agent_vols))
        # READONLY_STATE=1 with existing hull/mirror mounts /cache:ro and sets EGRESS_MIRROR_CACHE_RO=1.
        self.log.unlink(missing_ok=True)
        ro_present = self.run_wrapper('-c', 'true', **mirror_vals,
                                      FIXTURE_SHELL_READONLY_STATE='1',
                                      XDG_CACHE_HOME=str(cache_base), XDG_STATE_HOME=str(state_base))
        self.assertEqual(ro_present.returncode, 0, ro_present.stderr)
        proxy_ro = next(call for call in self.calls() if call[0] == 'create' and 'EGRESS_MODE=mirror' in call)
        proxy_ro_vols = [proxy_ro[i + 1] for i, v in enumerate(proxy_ro) if v == '--volume']
        self.assertIn(f'{mirror_dir}:/cache:ro,nosuid,nodev,noexec', proxy_ro_vols)
        self.assertIn('EGRESS_MIRROR_CACHE=/cache', proxy_ro)
        self.assertIn('EGRESS_MIRROR_CACHE_RO=1', proxy_ro)
        # SELinux refuses existing unlabeled hull/mirror without relabeling in both rw and ro modes.
        selinux = self.selinux_tools()
        self.set_context(self.state)
        self.library.mkdir(mode=0o700, parents=True, exist_ok=True)
        self.set_context(self.library)
        for ro_flag in ('0', '1'):
            self.log.unlink(missing_ok=True)
            Path(str(self.log) + '.selinux').unlink(missing_ok=True)
            res_se = self.run_wrapper('-c', 'true', **(mirror_vals | selinux),
                                      FIXTURE_SHELL_READONLY_STATE=ro_flag,
                                      XDG_CACHE_HOME=str(cache_base), XDG_STATE_HOME=str(state_base))
            self.assertEqual(res_se.returncode, 1, f'ro={ro_flag}: {res_se.stderr}')
            self.assertIn('trusted mirror cache directory', res_se.stderr)
            self.assertEqual(self.selinux_calls('chcon'), [])
        # Symlink hull/mirror is refused in both rw and ro modes.
        shutil.rmtree(mirror_dir)
        target = self.base / 'mirror-symlink-target'
        target.mkdir(mode=0o700)
        mirror_dir.symlink_to(target)
        for ro_flag in ('0', '1'):
            res_link = self.run_wrapper('-c', 'true', **mirror_vals,
                                        FIXTURE_SHELL_READONLY_STATE=ro_flag,
                                        XDG_CACHE_HOME=str(cache_base), XDG_STATE_HOME=str(state_base))
            self.assertEqual(res_link.returncode, 1)
            self.assertIn('symbolic link', res_link.stderr)


class LauncherMountImageTests(LauncherCase):
    """Phase 5: mounts, toolchains, mirrors, CA and the image."""

    def test_network_preflight_rejections_precede_image_operations(self):
        for values in (
            {'FIXTURE_SHELL_NETWORK': 'invalid'},
            {'FIXTURE_SHELL_NETWORK': 'provider'},
            {'FIXTURE_SHELL_NETWORK': 'offline', 'FIXTURE_SHELL_PODMAN': '1'},
            {'FIXTURE_SHELL_NETWORK': 'provider', 'FIXTURE_SHELL_PODMAN': '1'},
        ):
            for flags in ((), ('--hull-shell', '--hull-build', '--hull-git-worktree')):
                with self.subTest(values=values, flags=flags):
                    self.log.unlink(missing_ok=True)
                    result = self.run_wrapper(*flags, **values)
                    self.assertNotEqual(result.returncode, 0)
                    self.assertFalse(self.calls())
        fixture = self.restricted_fixture()
        for values in ({'FAKE_BACKEND': 'cni'}, {'FAKE_SERVER_VERSION': '4.8.0'}):
            self.log.unlink(missing_ok=True)
            result = self.run_wrapper(**(fixture | values | {'FIXTURE_SHELL_NETWORK':'offline'}))
            self.assertNotEqual(result.returncode, 0)
            self.assertIn('ineligible restricted platform', result.stderr)
            self.assertFalse(any(c[0] in ('image', 'build', 'create') for c in self.calls()))

    def test_maintenance_is_separate_from_runtime_mode(self):
        for maintenance in ('', '0', 'true', 'yes', '01'):
            for explicit in (False, True):
                self.log.unlink(missing_ok=True)
                result = self.run_wrapper(*(['--hull-build'] if explicit else []),
                    FIXTURE_SHELL_MAINTENANCE=maintenance, FAKE_IMAGE_STATUS='1')
                self.assertNotEqual(result.returncode, 0)
                self.assertIn('MAINTENANCE=1', result.stderr)
                self.assertFalse(any(c[0] in ('build', 'pull', 'create') for c in self.calls()))

    def test_read_only_identity_and_no_extra_host_mounts(self):
        self.assertEqual(self.run_wrapper().returncode, 0)
        create = self.create()
        for option in ('--read-only', '--userns=keep-id', f'{os.getuid()}:{os.getgid()}'):
            self.assertIn(option, create)
        volumes = [create[i+1] for i, a in enumerate(create) if a == '--volume']
        targets = [v.rsplit(':', 2)[1] for v in volumes]
        self.assertEqual(set(targets), {
            str(self.project), '/hull-scratch', '/hull-cache',
            '/fixture-shell-home', '/fixture-shell-home/.cache', '/fixture-shell-home/.npm', '/toolchains',
        })
        self.assertEqual(len(volumes), 7)
        self.assertIn(f'{self.state}:/fixture-shell-home:rw', volumes)
        self.assertIn(f'{self.library}:/toolchains:ro,nosuid,nodev', volumes)

    def test_toolchain_command_dispatch(self):
        env = {k: v for k, v in self.env.items() if k != 'FIXTURE_SHELL_NETWORK'}
        result = subprocess.run([str(WRAPPER), '--hull-toolchain', 'list'], cwd=self.project, env=env,
                                text=True, capture_output=True, timeout=25)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn('Toolchain library: ' + str(self.library), result.stdout)
        self.assertIn('No toolchains are installed.', result.stdout)
        self.assertEqual(self.calls(), [])
        usage = ('usage: --hull-toolchain add <recipe.json> | check <recipe.json> | list | remove <name> | '
                 'verify [<name>] | restore [<name>] | help')
        for args, message in ((('--version', '--hull-toolchain', 'list'), 'must be the first argument'),
                              (('--hull-toolchain', 'launch-env'), usage),
                              (('--hull-toolchain',), usage)):
            with self.subTest(args=args):
                result = self.run_wrapper(*args)
                self.assertNotEqual(result.returncode, 0)
                self.assertIn(message, result.stderr)
                self.assertFalse(any(c[0] in ('create', 'build') for c in self.calls()))
        # The common help points to the detailed help, which describes the recipe arguments.
        result = self.run_wrapper('--hull-help')
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn('details: --hull-toolchain help', result.stdout)
        self.assertIn('details: --hull-mirror help', result.stdout)
        # check reaches the library module: it validates offline, without a library or an engine call.
        recipe = self.base / 'recipes/state.json'
        recipe.parent.mkdir(mode=0o700)
        recipe.write_text(json.dumps({'schema': 3, 'name': 'state', 'version': '1', 'check': ['true'],
                                      'default': False, 'state': ['.config/state'],
                                      'sources': [{'url': 'https://unreachable.invalid/t.tar', 'sha256': 'a' * 64}]}))
        result = subprocess.run([str(WRAPPER), '--hull-toolchain', 'check', str(recipe)], cwd=self.project, env=env,
                                text=True, capture_output=True, timeout=25)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn('Toolchain recipe state 1 passes the check.', result.stdout)
        self.assertFalse(os.path.lexists(self.library))
        recipe.write_text(recipe.read_text().replace('.config/state', '.config/hull-x'))
        result = subprocess.run([str(WRAPPER), '--hull-toolchain', 'check', str(recipe)], cwd=self.project, env=env,
                                text=True, capture_output=True, timeout=25)
        self.assertEqual(result.returncode, 1)
        self.assertIn('state path .config/hull-x', result.stderr)
        self.assertNotIn('Traceback', result.stderr)
        self.assertEqual(self.calls(), [])
        result = self.run_wrapper('--hull-toolchain', 'help')
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn('add <recipe.json>', result.stdout)
        self.assertIn('check <recipe.json>', result.stdout)
        self.assertIn('Prints each\n                      digest-pinned image or HTTPS archive before fetching it', result.stdout)
        self.assertFalse(any(c[0] in ('create', 'build', 'pull') for c in self.calls()))

    def test_mirror_command_dispatch(self):
        self.wrapper = synthetic_install(self.base, ROOT, 'fixture-shell.sh')
        result = self.run_wrapper('--hull-mirror', 'list')
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn('Mirror library:', result.stdout)
        self.assertIn('No mirror profiles are installed.', result.stdout)
        result = self.run_wrapper('--hull-shell', '--hull-mirror', 'list')
        self.assertNotEqual(result.returncode, 0)
        self.assertIn('--hull-mirror must be the first argument', result.stderr)
        self.assertEqual(self.calls(), [])

    def test_acl_command_dispatch(self):
        self.wrapper = synthetic_install(self.base, ROOT, 'fixture-shell.sh')
        result = self.run_wrapper('--hull-acl', 'add', 'github.com/octo-org/docs-site')
        self.assertEqual(result.returncode, 0, result.stderr)
        for route in ('https://raw.githubusercontent.com/octo-org/docs-site/',
                      'https://github.com/octo-org/docs-site/archive/', 'https://codeload.github.com/octo-org/docs-site/'):
            self.assertIn(route, result.stdout)
        result = self.run_wrapper('--hull-acl', 'add', '--tunnel', 'GitHub.com')
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn('opens CONNECT tunnels to github.com:443 with full access', result.stdout)
        self.assertIn('methods, paths and bodies inside the tunnel are not inspected', result.stdout)
        result = self.run_wrapper('--hull-acl', 'list')
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn('\tread\tgithub.com/octo-org/docs-site', result.stdout)
        self.assertIn('\ttunnel\tgithub.com:443 (full access', result.stdout)
        self.assertIn(f'Project: {self.project.resolve()}', result.stdout)
        for args, message in ((('--hull-shell', '--hull-acl', 'list'), '--hull-acl must be the first argument'),
                              (('-c', 'true', '--hull-acl'), '--hull-acl must be the first argument'),
                              (('--hull-acl', 'snapshot', '--project', '/'), 'use --hull-acl add, list, or remove'),
                              (('--hull-acl', 'count', '--project', '/'), 'use --hull-acl add, list, or remove'),
                              (('--hull-acl', 'add', 'http://example.org/'), 'must use https'),
                              (('--hull-acl', 'add', '--tunnel', 'github.com:8443'), 'port 443'),
                              (('--hull-acl', 'add', '--tunnel'), 'usage: --hull-acl'),
                              (('--hull-acl',), 'usage: --hull-acl')):
            with self.subTest(args=args):
                result = self.run_wrapper(*args)
                self.assertNotEqual(result.returncode, 0)
                self.assertIn(message, result.stderr)
        self.assertEqual(self.calls(), [])
        result = self.run_wrapper('--hull-help')
        self.assertIn('--hull-acl        manage read ACLs and tunnel grants of the current project', result.stdout)
        self.assertIn('details: --hull-acl help', result.stdout)
        self.assertIn('a path itself can carry data to them', result.stdout)
        result = self.run_wrapper('--hull-acl', 'help')
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn('add <rule>', result.stdout)
        self.assertIn('https://<host>[:<port>]/<prefix>', result.stdout)
        # The tunnel kind and its disclosure are described apart from the read rules.
        self.assertIn('add --tunnel <host>', result.stdout)
        self.assertLess(result.stdout.index('read ACL '), result.stdout.index('tunnel grant '))
        for text in ('two-way channel to everything', 'are not inspected', 'client credentials are not removed',
                     'can receive session data'):
            self.assertIn(text, result.stdout.replace('\n                 ', ' '))

    def test_unsafe_toolchain_library_stops_before_engine_operations(self):
        self.library.mkdir(parents=True, mode=0o700)
        os.chmod(self.library, 0o755)
        cases = [({}, str(self.library))]
        cases += [({'FIXTURE_SHELL_TOOLCHAINS_DIR': str(path)}, str(path))
                  for path in (self.project / 'tools', self.base, self.state / 'tools')]
        for env, path in cases:
            with self.subTest(env=env):
                self.log.unlink(missing_ok=True)
                result = self.run_wrapper(**env)
                self.assertNotEqual(result.returncode, 0)
                self.assertIn(path, result.stderr)
                self.assertFalse(any(c[0] in ('create', 'build', 'image', 'pull') for c in self.calls()))

    def test_toolchain_mount_can_be_disabled(self):
        for value in ('0', 'false', 'no'):
            with self.subTest(value=value):
                result = self.run_wrapper(FIXTURE_SHELL_TOOLCHAINS=value)
                self.assertEqual(result.returncode, 0, result.stderr)
                self.assertFalse(any(v.endswith(':/toolchains:ro,nosuid,nodev') for v in self.volumes()))
                self.assertFalse(self.library.exists())
        result = self.run_wrapper(FIXTURE_SHELL_TOOLCHAINS='maybe')
        self.assertNotEqual(result.returncode, 0)
        self.assertIn('FIXTURE_SHELL_TOOLCHAINS', result.stderr)

    # Toolchain state (toolchain-state) ----------------------------------------

    def state_library(self, *toolchains, library=None):
        """A library whose index lists toolchains, as (name, state paths), that declare state."""
        library = library or self.library
        library.mkdir(parents=True, exist_ok=True)
        os.chmod(library, 0o700)
        write_state_library(library, [(name, '1.0', state) for name, state in toolchains])

    def test_toolchain_state_is_mounted_at_native_paths_in_shared_state(self):
        self.state_library(('spec', ['.config/spec', '.local/state/spec']), ('side', ['.local/share/side']))
        result = self.run_wrapper(FIXTURE_SHELL_STATE_DIR='')
        self.assertEqual(result.returncode, 0, result.stderr)
        area = Path(self.env['HOME']) / '.config/hull-toolchain-state'
        volumes = self.volumes()
        for name, path in (('spec', '.config/spec'), ('spec', '.local/state/spec'), ('side', '.local/share/side')):
            with self.subTest(path=path):
                source = area / name / path
                self.assertEqual(stat.S_IMODE(source.stat().st_mode), 0o700)
                self.assertIn(f'{source.resolve()}:/fixture-shell-home/{path}:rw', volumes)
        self.assertEqual(stat.S_IMODE(area.stat().st_mode), 0o700)
        # Data stays where it is for the next session.
        (area / 'spec/.config/spec/config.json').write_text('{}')
        self.log.unlink()
        self.assertEqual(self.run_wrapper(FIXTURE_SHELL_STATE_DIR='').returncode, 0)
        self.assertEqual((area / 'spec/.config/spec/config.json').read_text(), '{}')
        # On a Podman machine host the area lies below the host sandbox data root.
        host_root = self.base / 'host-hull'
        host_root.mkdir(mode=0o700)
        self.log.unlink()
        result = self.run_wrapper(FIXTURE_SHELL_STATE_DIR='', WRAPPER_HOST_SANDBOX_DIR=str(host_root))
        self.assertEqual(result.returncode, 0, result.stderr)
        source = host_root / 'shared/.config/hull-toolchain-state/spec/.config/spec'
        self.assertIn(f'{source.resolve()}:/fixture-shell-home/.config/spec:rw', self.volumes())

    def test_toolchain_state_needs_the_library(self):
        self.state_library(('spec', ['.config/spec']))
        result = self.run_wrapper(FIXTURE_SHELL_STATE_DIR='', FIXTURE_SHELL_TOOLCHAINS='0')
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertFalse(os.path.lexists(Path(self.env['HOME']) / '.config/hull-toolchain-state'))
        self.assertFalse([volume for volume in self.volumes() if '.config/spec' in volume])

    def test_isolated_state_persists_toolchain_state_in_the_home(self):
        self.state_library(('spec', ['.config/spec']))
        result = self.run_wrapper()
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual([volume for volume in self.volumes() if volume.endswith(':/fixture-shell-home:rw')],
                         [f'{self.state.resolve()}:/fixture-shell-home:rw'])
        self.assertFalse([volume for volume in self.volumes() if '.config/spec' in volume])
        self.assertFalse(os.path.lexists(Path(self.env['HOME']) / '.config/hull-toolchain-state'))
        # A declared path that escapes the isolated home stops the launch.
        outside = self.base / 'outside'
        outside.mkdir(mode=0o700)
        (self.state / '.config/spec').symlink_to(outside)
        self.log.unlink()
        result = self.run_wrapper()
        self.assertEqual(result.returncode, 1)
        self.assertIn('isolated toolchain state escapes state home: ' + str(self.state.resolve()) + '/.config/spec',
                      result.stderr)
        self.assertNotIn('create', [call[0] for call in self.calls()])

    def test_readonly_state_mounts_existing_toolchain_state_only(self):
        self.state_library(('spec', ['.config/spec', '.local/state/spec']))
        self.assertEqual(self.run_wrapper(FIXTURE_SHELL_STATE_DIR='').returncode, 0)
        area = Path(self.env['HOME']) / '.config/hull-toolchain-state/spec'
        shutil.rmtree(area / '.local/state/spec')
        self.log.unlink()
        result = self.run_wrapper(FIXTURE_SHELL_STATE_DIR='', FIXTURE_SHELL_READONLY_STATE='1')
        self.assertEqual(result.returncode, 0, result.stderr)
        volumes = self.volumes()
        self.assertIn(f'{(area / ".config/spec").resolve()}:/fixture-shell-home/.config/spec:ro', volumes)
        self.assertFalse([volume for volume in volumes if '.local/state/spec' in volume])
        self.assertFalse((area / '.local/state/spec').exists())

    def test_unsafe_toolchain_state_directories_stop_the_launch(self):
        self.state_library(('spec', ['.config/spec']))
        area = Path(self.env['HOME']) / '.config/hull-toolchain-state'
        source = area / 'spec/.config/spec'
        source.mkdir(parents=True, mode=0o700)
        os.chmod(area, 0o700)
        outside = self.base / 'elsewhere'
        outside.mkdir(mode=0o700)
        cases = (('shared', lambda: source.chmod(0o755), 'state directory must be private: ' + str(source.resolve())),
                 ('symlink', lambda: (shutil.rmtree(source), source.symlink_to(outside)),
                  'toolchain state directory must not be a symbolic link: ' + str(source)),
                 ('shared area', lambda: (source.unlink(), source.mkdir(mode=0o700), area.chmod(0o755)),
                  'state directory must be private: ' + str(area)))
        for label, prepare, message in cases:
            with self.subTest(case=label):
                prepare()
                self.log.unlink(missing_ok=True)
                result = self.run_wrapper(FIXTURE_SHELL_STATE_DIR='')
                self.assertEqual(result.returncode, 1, result.stdout)
                self.assertIn(message, result.stderr)
                self.assertNotIn('create', [call[0] for call in self.calls()])
        self.assertEqual(stat.S_IMODE(area.stat().st_mode), 0o755)

    def test_toolchain_state_conflicts_stop_the_launch_and_name_every_conflict(self):
        # Two toolchains, each overlapping one path of the running wrapper.
        self.state_library(('spec', ['.config/fixture-shared']), ('cfg', ['.config/fixture-shell/cache']))
        for state in ('', str(self.state)):
            with self.subTest(state=state):
                self.log.unlink(missing_ok=True)
                result = self.run_wrapper(FIXTURE_SHELL_STATE_DIR=state)
                self.assertEqual(result.returncode, 1)
                stderr = result.stderr
                self.assertIn("fixture-shell: toolchain state conflicts with this wrapper's own paths (2 found)", stderr)
                area = Path(self.env['HOME']) / '.config/hull-toolchain-state'
                for name, path, owner in (
                        ('spec', '.config/fixture-shared', 'a shared directory of fixture-shell'),
                        ('cfg', '.config/fixture-shell/cache', 'the configuration directory of fixture-shell')):
                    source = (self.state.resolve() / path) if state else area / name / path
                    self.assertIn(f'toolchain {name} 1.0 (recipe: {self.library / name / "toolchain.json"}) '
                                  f'declares state {path}', stderr)
                    self.assertIn(owner, stderr)
                    self.assertIn('host path: ' + str(source), stderr)
                    self.assertIn('container path: /fixture-shell-home/' + path, stderr)
                for text in ('one mount would hide the other', '--hull-toolchain check <recipe.json>',
                             '--hull-toolchain add <recipe.json>', '--hull-toolchain remove <name>',
                             'FIXTURE_SHELL_TOOLCHAINS=0', 'docs/toolchains.md', '#toolchain-state-conflicts'):
                    self.assertIn(text, stderr)
                for text in ('Traceback', 'unbound variable', 'syntax error', 'command not found', 'line '):
                    self.assertNotIn(text, stderr)
                self.assertNotIn('create', [call[0] for call in self.calls()])
                self.assertFalse(os.path.lexists(area))

    def test_default_toolchain_environment_is_appended(self):
        sys.path.insert(0, str(ROOT / 'setup'))
        import toolchains
        base = toolchains.base_reference(ROOT)
        self.library.mkdir(parents=True, mode=0o700)
        entry = {'version': '1', 'default': True, 'commands': ['tool'], 'requires': [], 'notes': [],
                 'check': ['tool'], 'source': {}}
        index = {'schema': 1, 'toolchains': [
            {**entry, 'name': 'current', 'path': ['/toolchains/current/bin'],
             'env': {'CURRENT_HOME': '/toolchains/current'}, 'verified': {'base': base, 'date': '2026-11-13'}},
            {**entry, 'name': 'stale', 'path': ['/toolchains/stale/bin'], 'env': {},
             'verified': {'base': 'docker.io/library/other@sha256:' + 'e' * 64, 'date': '2026-11-13'}}]}
        (self.library / 'index.json').write_text(json.dumps(index))
        result = self.run_wrapper(FAKE_IMAGE_ENV='PATH=/usr/bin:/bin\nNODE_VERSION=22')
        self.assertEqual(result.returncode, 0, result.stderr)
        environment = self.environment()
        self.assertIn('PATH=/usr/bin:/bin:/toolchains/current/bin', environment)
        self.assertIn('CURRENT_HOME=/toolchains/current', environment)
        self.assertFalse(any('/toolchains/stale' in e for e in environment))
        self.assertEqual(result.stderr.count('toolchain stale was verified on another base image'), 1)
        self.assertIn('verify stale', result.stderr)

    def test_toolchain_variables_and_protected_session_variables(self):
        # The shell profile declares no agent variables, so another agent's
        # variables reach the shell; neutral session variables never do.
        sys.path.insert(0, str(ROOT / 'setup'))
        import toolchains
        self.library.mkdir(parents=True, mode=0o700)
        entry = {'name': 'tools', 'version': '1', 'default': True, 'commands': ['tool'], 'requires': [],
                 'notes': [], 'check': ['tool'], 'source': {}, 'path': ['/toolchains/tools/bin'],
                 'verified': {'base': toolchains.base_reference(ROOT), 'date': '2026-11-15'}}
        index = {'schema': 1, 'toolchains': [entry | {'env': {
            'JAVA_HOME': '/toolchains/tools', 'OTHER_AGENT_BASE_URL': 'https://example.invalid'}}]}
        (self.library / 'index.json').write_text(json.dumps(index))
        result = self.run_wrapper()
        self.assertEqual(result.returncode, 0, result.stderr)
        environment = self.environment()
        self.assertIn('JAVA_HOME=/toolchains/tools', environment)
        self.assertIn('OTHER_AGENT_BASE_URL=https://example.invalid', environment)
        for variable in ('FIXTURE_SHELL_CONFIG_DIR', 'HISTFILE', 'HOME'):
            with self.subTest(variable=variable):
                self.log.unlink(missing_ok=True)
                index['toolchains'][0]['env'] = {variable: '/toolchains/tools'}
                (self.library / 'index.json').write_text(json.dumps(index))
                result = self.run_wrapper()
                if variable == 'HISTFILE':
                    # Not a protected name, but the wrapper sets its own value after the toolchains.
                    self.assertEqual(result.returncode, 0, result.stderr)
                    values = [e.split('=', 1)[1] for e in self.environment() if e.startswith('HISTFILE=')]
                    self.assertEqual(values[-1], '/fixture-shell-home/.config/fixture-shell/bash_history')
                    continue
                if variable == 'FIXTURE_SHELL_CONFIG_DIR':
                    # The profile's own variables are left out with a warning; the core sets its value.
                    self.assertEqual(result.returncode, 0, result.stderr)
                    self.assertIn(variable, result.stderr)
                    values = [e.split('=', 1)[1] for e in self.environment() if e.startswith(variable + '=')]
                    self.assertEqual(values, ['/fixture-shell-home/.config/fixture-shell'])
                    continue
                self.assertNotEqual(result.returncode, 0)
                self.assertIn('toolchain library check failed', result.stderr)
                self.assertFalse(any(c[0] == 'create' for c in self.calls()))

    def test_restricted_sessions_declare_the_toolchain_mount(self):
        values = self.restricted_fixture()
        for mode in ('offline',):
            with self.subTest(mode=mode):
                self.log.unlink(missing_ok=True)
                Path(str(self.log) + '.control').unlink(missing_ok=True)
                result = self.run_wrapper(**(values | {'FIXTURE_SHELL_NETWORK': mode}))
                self.assertEqual(result.returncode, 0, result.stderr)
                agent = next(c for c in self.calls() if c[0] == 'create'
                             and not any(a.startswith('io.fixture-shell.egress=') for a in c))
                volumes = [agent[i + 1] for i, a in enumerate(agent) if a == '--volume']
                self.assertIn(f'{self.library}:/toolchains:ro,nosuid,nodev', volumes)
                control = [json.loads(line) for line in Path(str(self.log) + '.control').read_text().splitlines()]
                self.assertTrue(any(c[i:i + 2] == ['--mount-target', '/toolchains']
                                    for c in control for i in range(len(c) - 1)), control)

    def test_offline_default_ignores_mirror_selection(self):
        values = self.restricted_fixture() | {'FIXTURE_SHELL_NETWORK': ''}
        (self.project / '.hull-mirrors.json').write_text('invalid JSON')
        result = self.run_wrapper('-c', 'true', **values)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn('network mode=offline', result.stderr)
        self.assertNotIn('mirror profile=', result.stderr)

    def test_only_managed_restricted_sessions_select_bootstrap_qualification(self):
        env = self.env | self.restricted_fixture() | {'managed_qualification': '1'}
        env['FAKE_PLATFORM'] = json.dumps({
            'arch': os.uname().machine, 'kernel': '6.6.87.2',
            'security': {'seccompEnabled': True, 'selinuxEnabled': False, 'apparmorEnabled': False},
        })
        installation = self.base / 'installed'
        release = installation / 'releases' / 'initial'
        release.parent.mkdir(parents=True)
        self.wrapper.parent.rename(release)
        wrapper = release / self.wrapper.name
        command = self.bin / 'managed'
        command.touch(mode=0o700)
        launch = release / 'setup/launch.py'
        shutil.copyfile(ROOT / 'setup/launch.py', launch)
        (release / 'agent/policies').mkdir()
        shutil.copyfile(ROOT / 'agent/policies/default.json', release / 'agent/policies/default.json')
        subprocess.run([sys.executable, '-I', '-c', '''
import sys
from pathlib import Path
root, command = map(Path, sys.argv[1:])
sys.path.insert(0, str(root / 'setup'))
from common import defaults, save
value = defaults(root.parent.parent)
value.update(command=str(command))
save(root / 'setup.json', value)
''', str(release), str(command)], env=env, check=True)
        qualifier = release / 'network/qualify.py'
        qualifier.write_text('import os, sys\n'
                             'print("qualification call:", *sys.argv[1:], "stdin:", repr(sys.stdin.read()), file=sys.stderr)\n'
                             'if sys.argv[1] == "bootstrap" and not os.getenv("ALLOW_TEST_BOOTSTRAP"):\n'
                             '    sys.exit(19)\n')
        direct = ['bash', str(wrapper)]
        managed = [sys.executable, '-I', str(launch), '--managed-launcher', str(command)]
        cases = (
            (direct, ['-c', 'true'], {}, 0, "check stdin: ''"),
            (managed, ['-c', 'true'], {}, 19, "bootstrap stdin: ''"),
            (managed, ['-c', 'true'], {'WRAPPER_MACOS_INSTALLATION': str(installation)}, 19, "bootstrap stdin: ''"),
            (managed, ['-c', 'true'], {'WRAPPER_WINDOWS_ENTRY': str(self.bin)}, 19, "bootstrap stdin: ''"),
            (managed, ['-c', 'true'], {'ALLOW_TEST_BOOTSTRAP': '1'}, 0, "bootstrap stdin: ''"),
            (managed, ['-c', 'true'], {'FIXTURE_SHELL_NETWORK': 'unrestricted'}, 0, None),
            (managed, ['--hull-help'], {}, 0, None),
            (managed, ['--hull-setup'], {}, 1, None),
            (managed, ['--hull-mirror', 'unknown'], {}, 1, None),
            (managed, ['--hull-acl', 'unknown'], {}, 1, None),
            (managed, ['--hull-qualify'], {}, 0, "qualify stdin: 'application input'"),
        )
        for invocation, args, extra, status, expected in cases:
            with self.subTest(args=args, extra=extra, expected=expected):
                self.log.unlink(missing_ok=True)
                result = subprocess.run([*invocation, *args], env=env | extra,
                                        cwd=self.project, input='application input',
                                        text=True, capture_output=True, timeout=25)
                self.assertEqual(result.returncode, status, result.stderr)
                if expected is None:
                    self.assertNotIn('qualification call:', result.stderr)
                else:
                    self.assertIn('qualification call: ' + expected, result.stderr)
                if status == 19:
                    self.assertFalse(any(call[0] == 'create' for call in self.calls()))
                if 'ALLOW_TEST_BOOTSTRAP' in extra:
                    self.assertIn('stdin:application input', result.stdout)

        self.log.unlink(missing_ok=True)
        master, slave = os.openpty()
        try:
            result = subprocess.run([*managed, '-c', 'true'], cwd=self.project, stdin=slave,
                                    stdout=slave, stderr=subprocess.PIPE, text=True, timeout=25,
                                    env=env | {'ALLOW_TEST_BOOTSTRAP': '1', 'FAKE_NO_STDIN': '1'})
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertIn("qualification call: bootstrap stdin: ''", result.stderr)
            self.assertIn('--tty', self.create())
        finally:
            os.close(slave)
            os.close(master)

    def test_explicit_mirror_uses_restricted_entry_with_the_connect_frontend(self):
        values = self.restricted_fixture()
        runtime = self.base / 'egress'
        runtime.mkdir(mode=0o700)
        values.update(FIXTURE_SHELL_NETWORK='mirror', FIXTURE_SHELL_NETWORK_RUNTIME_DIR=str(runtime),
                      FIXTURE_SHELL_EGRESS_IMAGE='sha256:' + 'e' * 64)
        result = self.run_wrapper('-c', 'true', **values)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn('network mode=mirror', result.stderr)
        agent = next(call for call in self.calls() if call[0] == 'create' and '--cidfile' in call
                     and any(arg.startswith('CONTAINER_NAME=') for arg in call))
        command = self.created_command(agent)
        self.assertIn('--mirror', command)
        # Both relay listeners and the proxy variables, without a provider policy or profile.
        self.assertIn('--mirror-with-provider', command)
        self.assertNotIn('--mirror-only', command)
        self.assertNotIn('--provider', command)
        for value in ('HTTP_PROXY=http://127.0.0.1:18080', 'HTTPS_PROXY=http://127.0.0.1:18080',
                      'http_proxy=http://127.0.0.1:18080', 'https_proxy=http://127.0.0.1:18080',
                      'NO_PROXY=localhost,127.0.0.1,::1', 'no_proxy=localhost,127.0.0.1,::1'):
            self.assertIn(value, agent)

    def test_project_acls_are_announced_and_snapshotted_at_launch(self):
        values = self.mirror_values()
        result = self.run_wrapper('-c', 'true', **values)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn('fixture-shell: project ACLs: none (add one on the host with --hull-acl add <rule> '
                      'or --hull-acl add --tunnel <host>)', result.stderr)
        self.assertLess(result.stderr.index('network mode=mirror'), result.stderr.index('project ACLs: none'))
        # hull-fetch, in the mounted client files, follows the image PATH.
        self.assertIn('PATH=/usr/local/sbin:/usr/local/bin:/usr/sbin:/usr/bin:/sbin:/bin:/opt/hull-egress/client',
                      [agent[i + 1] for agent in (self.agent_create(),) for i, arg in enumerate(agent) if arg == '--env'])
        self.assertEqual(self.run_wrapper('--hull-acl', 'add', 'github.com/octo-org/docs-site').returncode, 0)
        # An ACL added while a session runs reaches only the next launch.
        during = self.base / 'during.json'
        hook = self.base / 'hook.py'
        hook.write_text(f'''import json, pathlib, shutil, subprocess
lines = pathlib.Path({str(self.log) + '.control'!r}).read_text().splitlines()
control = [json.loads(line) for line in lines if '--acl-config' in line][-1]
shutil.copyfile(control[control.index('--acl-config') + 1], {str(during)!r})
subprocess.run([{str(self.wrapper)!r}, '--hull-acl', 'add', 'https://docs.test/v2/'], check=True,
               cwd={str(self.project)!r}, stdout=subprocess.DEVNULL)
''')
        result = self.run_wrapper('-c', 'true', FAKE_START_HOOK=str(hook), **values)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn('fixture-shell: project ACLs (1):\nfixture-shell:   github.com/octo-org/docs-site (3 routes)\n',
                      result.stderr)
        self.assertEqual([entry['rule'] for entry in json.loads(during.read_text())['acls']],
                         ['github.com/octo-org/docs-site'])
        result = self.run_wrapper('-c', 'true', **values)
        self.assertIn('project ACLs (2):', result.stderr)
        self.assertIn('  https://docs.test/v2/ (1 route)', result.stderr)
        self.assertNotIn('inactive in offline mode', result.stderr)
        # A tunnel grant is announced after the read ACLs, marked as full access.
        self.assertEqual(self.run_wrapper('--hull-acl', 'add', '--tunnel', 'github.com').returncode, 0)
        result = self.run_wrapper('-c', 'true', **values)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn('fixture-shell: project ACLs (3):\n', result.stderr)
        self.assertIn('fixture-shell:   https://docs.test/v2/ (1 route)\n'
                      'fixture-shell:   tunnel github.com:443 (full access: methods, paths and bodies not inspected)\n',
                      result.stderr)
        self.assertIn('client credentials are not removed', result.stderr)

    def test_offline_launch_reports_inactive_acls_without_a_gateway(self):
        values = self.restricted_fixture()
        result = self.run_wrapper('-c', 'true', **values)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertNotIn('project ACL', result.stderr)
        # One read ACL and one tunnel grant count as two inactive ACLs.
        for args in (('github.com/octo-org/docs-site',), ('--tunnel', 'github.com')):
            self.assertEqual(self.run_wrapper('--hull-acl', 'add', *args).returncode, 0)
        self.log.unlink(missing_ok=True)
        result = self.run_wrapper('-c', 'true', **values)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(result.stderr.count('project ACL'), 1)
        self.assertIn('fixture-shell: notice: 2 project ACLs are inactive in offline mode; '
                      'set FIXTURE_SHELL_NETWORK=mirror to use them', result.stderr)
        agent = self.agent_create()
        self.assertFalse([arg for arg in agent if '/opt/hull-egress/client' in arg or '/run/hull-egress' in arg])
        self.assertIn('--offline', self.created_command(agent))
        self.assertFalse(any(call[0] == 'create' and any('.egress=' in arg for arg in call) for call in self.calls()))
        result = self.run_wrapper('-c', 'true', **(values | {'FIXTURE_SHELL_NETWORK': 'unrestricted'}))
        self.assertNotIn('project ACL', result.stderr)

    def test_hardening_and_budgets_in_every_mode(self):
        values = self.restricted_fixture()
        # Each mode, state and flag once: the shell flag and the state mode do not
        # change the created options (test_shell_option_is_equivalent, the composition
        # test), while the network mode adds the proxy.
        cases = [('offline', str(self.state), ('--hull-shell',), {}), ('unrestricted', '', (), {})]
        for mode, state, flags, extra in cases:
            with self.subTest(mode=mode, state=state, flags=flags, extra=extra):
                self.log.unlink(missing_ok=True)
                result = self.run_wrapper(*flags, **(values | extra | {
                    'FIXTURE_SHELL_NETWORK': mode, 'FIXTURE_SHELL_STATE_DIR': state}))
                self.assertEqual(result.returncode, 0, result.stderr)
                creates = [c for c in self.calls() if c[0] == 'create']
                self.assertEqual(len(creates), 1)
                for create in creates:
                    for option in ('--cap-drop=all', '--security-opt=no-new-privileges', '--userns=keep-id'):
                        self.assertIn(option, create)
                    self.assertIn(f'{os.getuid()}:{os.getgid()}', create)
                    proxy = any(a.startswith('io.fixture-shell.egress=') for a in create)
                    self.assertEqual('--pids-limit=128' in create, proxy)
                    self.assertEqual('--memory=256m' in create, proxy)
                    agent = ('--memory=6442450944', '--cpus=4', '--pids-limit=1024')
                    for option in agent:
                        self.assertEqual(option in create, not proxy)
                    self.assertFalse(any(a == '--timeout' for a in create))
                agent_inspect = [c for c in self.calls() if c[0] == 'inspect' and '{{.HostConfig.Memory}}' in c[-2]]
                self.assertEqual(len(agent_inspect), 1)
                self.assertEqual(agent_inspect[0][-1], OWNED_ID)
                if '--hull-shell' not in flags:
                    self.assertNotIn('lifetime limit', result.stderr)

    def test_restricted_launches_stage_release_files_beside_the_release(self):
        # support-enforcing-selinux-sessions, design D1: restricted sessions mount
        # copies staged beside the release, never the installed files, and the
        # stage is removed at shutdown.
        values = self.restricted_fixture()
        installation = self.wrapper.parent
        for mode, status in (('offline', 0), ('offline', 7), ('unrestricted', 0)):
            with self.subTest(mode=mode, status=status):
                self.log.unlink(missing_ok=True)
                result = self.run_wrapper('-c', 'true', **(values | {'FIXTURE_SHELL_NETWORK': mode,
                                                                     'FAKE_EXIT': str(status)}))
                self.assertEqual(result.returncode, status, result.stderr)
                create = self.create()
                staged = {value.rsplit(':', 2)[1]: Path(value.rsplit(':', 2)[0])
                          for value in create if value.endswith(':ro,Z')}
                if mode == 'unrestricted':
                    self.assertEqual(staged, {})
                else:
                    self.assertEqual(set(staged), {'/opt/hull-egress/guard', '/etc/resolv.conf'})
                    parents = {source.parent for source in staged.values()}
                    self.assertEqual(len(parents), 1)
                    stage = parents.pop()
                    self.assertEqual(stage.parent, installation.parent)
                    self.assertRegex(stage.name, r'^\.fixture-shell-session\.[A-Za-z0-9]{12}$')
                self.assertFalse([value for value in create if str(installation / 'network') in value])
                self.assertEqual(sorted(installation.parent.glob('.fixture-shell-session.*')), [])

    def test_selinux_host_ca_is_staged_for_sessions_engines_and_builds(self):
        # support-selinux-toolchains-and-ca, design D2 and D3: sessions stage a
        # 0400 CA copy inside the labeled session directory for the agent and
        # engine, and image builds stage a 0400 copy in a labeled temporary
        # directory; the operator's host CA file is never relabeled.
        selinux = self.selinux_tools()
        self.state.mkdir(mode=0o700)
        self.library.mkdir(mode=0o700, parents=True)
        self.set_context(self.state)
        self.set_context(self.library)
        ca = self.base / 'custom-ca.pem'
        ca.write_text('-----BEGIN CERTIFICATE-----\ncustom-ca\n-----END CERTIFICATE-----\n')
        ca_log = Path(str(self.log) + '.ca')
        # Session with an image engine: both agent and engine mount the same
        # 0400 staged copy from the labeled session directory.
        store = self.library / '.images'
        (store / 'storage').mkdir(parents=True, mode=0o700)
        (self.library / 'index.json').write_text(json.dumps({
            'schema': 1,
            'toolchains': [{'name': 'img', 'version': '1', 'default': False, 'commands': [], 'path': [], 'env': {},
                            'requires': [], 'notes': [], 'check': ['true'], 'source': [],
                            'verified': {'base': 'x@sha256:' + 'a' * 64, 'date': '2026-12-01'},
                            'images': [{'reference': 'localhost/img:1', 'image_id': 'a' * 64}]}]}))
        ca_env = selinux | self.engine_env() | {'FIXTURE_SHELL_TRUST_HOST_CA': '1', 'FIXTURE_SHELL_CA_BUNDLE': str(ca)}
        result = self.run_wrapper('-c', 'true', **ca_env)
        self.assertEqual(result.returncode, 0, result.stderr)
        records = [json.loads(line) for line in ca_log.read_text().splitlines()]
        by_kind = {kind: (Path(src), mode, text) for kind, src, mode, text in records}
        self.assertEqual(set(by_kind), {'agent', 'engine'})
        agent_src, agent_mode, agent_text = by_kind['agent']
        engine_src, engine_mode, engine_text = by_kind['engine']
        self.assertEqual(agent_src, engine_src)
        scratch_parent = Path(self.env.get('XDG_STATE_HOME', str(self.base / 'host-home/.local/state'))) / 'hull/scratch'
        self.assertEqual(agent_src.name, 'ca-bundle.pem')
        self.assertEqual(agent_src.parent.name, 'session')
        self.assertEqual(agent_src.parent.parent.parent, scratch_parent)
        self.assertNotEqual(agent_src, ca.resolve())
        self.assertEqual((agent_mode, engine_mode), ('0o400', '0o400'))
        self.assertEqual(agent_text, ca.read_text())
        self.assertEqual(engine_text, ca.read_text())
        # Session directory was labeled while empty; the host CA was never labeled.
        self.session_label(self.selinux_calls('chcon'), scratch_parent)
        self.assertFalse(any(str(ca) in ' '.join(map(str, call)) for call in self.selinux_calls('chcon')))
        self.assertEqual(list(scratch_parent.iterdir()), [])

        # Build-only and on-demand builds stage a 0400 copy in a labeled temp dir
        # and remove it afterwards (including when the build fails).
        for flags, extra, expected_status in (
            (('--hull-build',), {}, 0),
            (('--hull-build',), {'FAKE_BUILD_STATUS': '17'}, 17),
            ((), {'FAKE_IMAGE_STATUS': '1'}, 0),
        ):
            with self.subTest(flags=flags, expected_status=expected_status):
                self.log.unlink(missing_ok=True)
                ca_log.unlink(missing_ok=True)
                Path(str(self.log) + '.selinux').unlink(missing_ok=True)
                result = self.run_wrapper(*flags, **(ca_env | extra))
                self.assertEqual(result.returncode, expected_status, result.stderr)
                records = [json.loads(line) for line in ca_log.read_text().splitlines()]
                build_records = [r for r in records if r[0] == 'build']
                self.assertEqual(len(build_records), 1)
                _, src, mode, text = build_records[0]
                staged = Path(src)
                self.assertEqual(staged.name, 'build-ca.pem')
                self.assertEqual(staged.parent.parent, self.session_tmp)
                self.assertEqual(mode, '0o400')
                self.assertEqual(text, ca.read_text())
                chcon_calls = self.selinux_calls('chcon')
                self.assertIn(['chcon', '-t', 'container_file_t', '-l', 's0', '--', str(staged.parent), True],
                              chcon_calls)
                self.assertFalse(any(str(ca) in ' '.join(map(str, call)) for call in chcon_calls))
                self.assertEqual(list(self.session_tmp.iterdir()), [])

        # Failing chcon on the build CA stage stops before podman build and cleans up.
        self.log.unlink(missing_ok=True)
        ca_log.unlink(missing_ok=True)
        result = self.run_wrapper('--hull-build', **(ca_env | {'FAKE_CHCON_STATUS': '1'}))
        self.assertEqual(result.returncode, 1, result.stderr)
        self.assertIn('cannot give the new directory the container label on this SELinux host: '
                      + str(self.session_tmp), result.stderr)
        self.assertFalse([call for call in self.calls() if call[0] == 'build'])
        self.assertEqual(list(self.session_tmp.iterdir()), [])

    def test_engine_default_secrets_are_masked_in_every_mode(self):
        mask = 'type=tmpfs,destination=/run/secrets,ro=true'
        for args, env in (((), {}), (('--hull-shell',), {}), (('--hull-git-worktree',), {})):
            with self.subTest(args=args, env=env):
                self.log.unlink(missing_ok=True)
                result = self.run_wrapper(*args, **env)
                self.assertEqual(result.returncode, 0, result.stderr)
                create = self.create()
                index = create.index(mask)
                self.assertEqual(create[index - 1], '--mount')
                self.assertEqual(create.count(mask), 1)
                self.assertFalse(any(':/run/secrets' in arg for arg in create))

    def test_build_location_refresh_and_missing_image(self):
        self.assertEqual(self.run_wrapper('--hull-build').returncode, 0)
        build = next(c for c in self.calls() if c[0] == 'build')
        self.assertEqual(build[-3:], ['--file', str(ROOT / 'Containerfile'), str(ROOT)])
        self.log.unlink()
        self.assertEqual(self.run_wrapper(FAKE_IMAGE_STATUS='1').returncode, 0)
        self.assertTrue(any(c[0] == 'build' for c in self.calls()))

    def test_runtime_build_receives_host_ca_only_when_trusted(self):
        ca = self.base / 'bundle.pem'
        ca.write_text('synthetic certificate bundle')
        ca_log = Path(str(self.log) + '.ca')
        for trust in ('0', '1'):
            for build in (('--hull-build',), ()):
                with self.subTest(trust=trust, build=build):
                    self.log.unlink(missing_ok=True)
                    ca_log.unlink(missing_ok=True)
                    result = self.run_wrapper(*build, FIXTURE_SHELL_TRUST_HOST_CA=trust,
                                              FIXTURE_SHELL_CA_BUNDLE=str(ca),
                                              **({} if build else {'FAKE_IMAGE_STATUS': '1'}))
                    self.assertEqual(result.returncode, 0, result.stderr)
                    args = next(c for c in self.calls() if c[0] == 'build')
                    secrets = [args[i + 1] for i, arg in enumerate(args) if arg == '--secret']
                    if trust == '1':
                        self.assertEqual(len(secrets), 1)
                        self.assertTrue(secrets[0].startswith('id=build-ca,src='))
                        staged = Path(secrets[0].split('src=', 1)[1])
                        self.assertEqual(staged.name, 'build-ca.pem')
                        self.assertNotEqual(staged, ca.resolve())
                        self.assertFalse(staged.parent.exists())
                        records = [json.loads(line) for line in ca_log.read_text().splitlines()]
                        build_rec = next(r for r in records if r[0] == 'build')
                        self.assertEqual(build_rec, ['build', str(staged), '0o400', 'synthetic certificate bundle'])
                    else:
                        self.assertEqual(secrets, [])
                    self.assertEqual(args[-3:], ['--file', str(ROOT / 'Containerfile'), str(ROOT)])

    def test_build_and_image_inspection_errors(self):
        self.assertEqual(self.run_wrapper('--hull-build', FAKE_BUILD_STATUS='17').returncode, 17)
        self.assertNotEqual(self.run_wrapper(FAKE_IMAGE_STATUS='125').returncode, 0)
        self.assertFalse(any(c[0] == 'create' for c in self.calls()))

    def test_build_rejects_non_native_base_before_starting(self):
        result = self.run_wrapper('--hull-build', FAKE_IMAGE_PLATFORM='linux s390x')
        self.assertNotEqual(result.returncode, 0)
        self.assertIn('requires a native linux', result.stderr)
        self.assertFalse(any(call[0] in ('build', 'create') for call in self.calls()))

    def test_build_only_operation_builds_and_exits(self):
        # U3, U16, U17: no application argument means build and exit, also from a
        # managed worktree launcher; settings are still validated before the build.
        for options in (('--hull-build',), ('--hull-build', '--hull-git-worktree'),
                        ('--hull-build', '--hull-shell')):
            with self.subTest(options=options):
                self.log.unlink(missing_ok=True)
                result = self.run_wrapper(*options)
                self.assertEqual(result.returncode, 0, result.stderr)
                commands = [c[0] for c in self.calls()]
                self.assertIn('build', commands)
                self.assertFalse({'create', 'start', 'ps'} & set(commands), commands)
                self.assertFalse(self.state.exists())
        self.log.unlink(missing_ok=True)
        self.assertEqual(self.run_wrapper('--hull-build', FAKE_BUILD_STATUS='17').returncode, 17)
        self.assertNotIn('create', [c[0] for c in self.calls()])
        self.log.unlink(missing_ok=True)
        result = self.run_wrapper('--hull-build', FIXTURE_SHELL_MEMORY_LIMIT='lots')
        self.assertEqual(result.returncode, 1)
        self.assertEqual(self.calls(), [])
        result = self.run_wrapper('--hull-build', FIXTURE_SHELL_MAINTENANCE='')
        self.assertIn('MAINTENANCE=1', result.stderr)
        self.assertNotIn('build', [c[0] for c in self.calls()])

    def test_launch_verification_fails_before_image_operations(self):
        for result in ('', 'false linux false', 'true darwin false', 'true linux',
                       'true linux maybe', 'true linux false extra', 'true linux false\nextra'):
            with self.subTest(result=result):
                self.log.unlink(missing_ok=True)
                run = self.run_wrapper('--hull-build', FAKE_INFO=result)
                self.assertNotEqual(run.returncode, 0)
                self.assertFalse(any(c[0] in ('image', 'build', 'create') for c in self.calls()))
        self.assertNotEqual(self.run_wrapper(FAKE_INFO_STATUS='125').returncode, 0)

    def test_ca_mount_and_security_policy(self):
        ca = self.base / 'bundle.pem'
        ca.write_text('synthetic certificate bundle')
        ca_log = Path(str(self.log) + '.ca')
        # Each trust value once, alternating the state mode.
        for isolated, trust in (('', '0'), (str(self.state), '1'), ('', 'TrUe')):
            self.log.unlink(missing_ok=True)
            ca_log.unlink(missing_ok=True)
            result = self.run_wrapper(FIXTURE_SHELL_STATE_DIR=isolated,
                                      FIXTURE_SHELL_TRUST_HOST_CA=trust,
                                      FIXTURE_SHELL_CA_BUNDLE=str(ca))
            self.assertEqual(result.returncode, 0, result.stderr)
            create = self.create()
            for variable in ('SSL_CERT_FILE', 'REQUESTS_CA_BUNDLE', 'CURL_CA_BUNDLE', 'NODE_EXTRA_CA_CERTS'):
                self.assertEqual(f'{variable}=/fixture-shell-home/ca/bundle.pem' in create, trust != '0')
            ca_mounts = [arg for arg in create if arg.endswith(':/fixture-shell-home/ca/bundle.pem:ro')]
            if trust != '0':
                self.assertEqual(len(ca_mounts), 1)
                staged = Path(ca_mounts[0].rsplit(':', 2)[0])
                self.assertEqual(staged.name, 'ca-bundle.pem')
                self.assertNotEqual(staged, ca.resolve())
                self.assertFalse(staged.exists())
                records = [json.loads(line) for line in ca_log.read_text().splitlines()]
                self.assertEqual(records, [['agent', str(staged), '0o400', 'synthetic certificate bundle']])
            else:
                self.assertEqual(ca_mounts, [])
            self.assertIn('/tmp:rw,nosuid,nodev,noexec,size=128m,mode=1777', create)
            self.assertIn('/var/tmp:rw,nosuid,nodev,noexec,size=64m,mode=1777', create)
            self.assertIn('/run:rw,nosuid,nodev,noexec,size=32m', create)
            self.assertIn('HULL_CACHE_DIR=/hull-cache', create)
            self.assertIn('HULL_SCRATCH_DIR=/hull-scratch', create)
            self.assertFalse(any(x.startswith(('--privileged', '--cap-add')) for x in create))
            self.assertEqual([x for x in create if x.startswith('--security-opt')],
                             ['--security-opt=no-new-privileges'])
            self.assertFalse(any(x.endswith((':z', ':Z')) for x in create))
        self.log.unlink()
        self.assertNotEqual(self.run_wrapper(FIXTURE_SHELL_TRUST_HOST_CA='1',
                                            FIXTURE_SHELL_CA_BUNDLE='/missing').returncode, 0)
        self.assertFalse(any(c[0] in ('image', 'build', 'create') for c in self.calls()))

    def test_storage_classes_project_isolation_readonly_scratch_and_noexec_warning(self):
        cache_base = Path(self.env.get('XDG_CACHE_HOME', str(self.base / 'host-home/.cache'))) / 'sc-test'
        state_base = Path(self.env.get('XDG_STATE_HOME', str(self.base / 'host-home/.local/state'))) / 'sc-test'
        proj_a = self.base / 'proj-a'
        proj_b = self.base / 'proj-b'
        proj_a.mkdir()
        proj_b.mkdir()
        # Different projects get distinct /hull-cache backing dirs.
        def cache_src(create):
            vols = [create[i + 1] for i, a in enumerate(create) if a == '--volume']
            return next(v.split(':', 1)[0] for v in vols if ':/hull-cache:' in v)
        res_a = self.run_wrapper('-c', 'true', cwd=proj_a, FIXTURE_SHELL_STATE_DIR='',
                                 XDG_CACHE_HOME=str(cache_base), XDG_STATE_HOME=str(state_base))
        self.assertEqual(res_a.returncode, 0, res_a.stderr)
        src_a_shared = cache_src(self.create())
        self.log.unlink()
        res_b = self.run_wrapper('-c', 'true', cwd=proj_b, FIXTURE_SHELL_STATE_DIR='',
                                 XDG_CACHE_HOME=str(cache_base), XDG_STATE_HOME=str(state_base))
        self.assertEqual(res_b.returncode, 0, res_b.stderr)
        src_b_shared = cache_src(self.create())
        self.assertNotEqual(src_a_shared, src_b_shared)
        # Isolated mode on proj_a gets a distinct state-scoped cache and overlays ~/.cache & ~/.npm.
        self.log.unlink()
        res_a_iso = self.run_wrapper('-c', 'true', cwd=proj_a, FIXTURE_SHELL_STATE_DIR=str(self.state),
                                     XDG_CACHE_HOME=str(cache_base), XDG_STATE_HOME=str(state_base))
        self.assertEqual(res_a_iso.returncode, 0, res_a_iso.stderr)
        iso_create = self.create()
        src_a_iso = cache_src(iso_create)
        self.assertNotEqual(src_a_shared, src_a_iso)
        vols_iso = [iso_create[i + 1] for i, a in enumerate(iso_create) if a == '--volume']
        home_idx = next(i for i, v in enumerate(vols_iso) if ':/fixture-shell-home:rw' in v)
        cache_idx = next(i for i, v in enumerate(vols_iso) if ':/fixture-shell-home/.cache:rw,nosuid,nodev,noexec' in v)
        npm_idx = next(i for i, v in enumerate(vols_iso) if ':/fixture-shell-home/.npm:rw,nosuid,nodev,noexec' in v)
        self.assertLess(home_idx, cache_idx)
        self.assertLess(home_idx, npm_idx)
        # READONLY_STATE=1 substitutes per-session scratch for /hull-cache without touching persistent cache.
        self.log.unlink()
        ro_cache_base = cache_base / 'untouched-ro'
        res_ro = self.run_wrapper('-c', 'true', cwd=proj_a, FIXTURE_SHELL_STATE_DIR='',
                                  FIXTURE_SHELL_READONLY_STATE='1',
                                  XDG_CACHE_HOME=str(ro_cache_base), XDG_STATE_HOME=str(state_base))
        self.assertEqual(res_ro.returncode, 0, res_ro.stderr)
        ro_src = cache_src(self.create())
        self.assertIn('/hull/scratch/session.', ro_src)
        self.assertFalse(ro_cache_base.exists())
        # Warning emitted if backing filesystem of /hull-scratch is mounted noexec.
        findmnt_shim = self.bin / 'findmnt'
        findmnt_shim.write_text(
            '#!/bin/bash\n'
            'if [[ "$*" == *FSTYPE* ]]; then echo ext4; else echo "rw,nosuid,nodev,noexec,relatime"; fi\n'
        )
        findmnt_shim.chmod(0o755)
        self.log.unlink()
        res_warn = self.run_wrapper('-c', 'true', cwd=proj_a, FIXTURE_SHELL_STATE_DIR='',
                                    XDG_CACHE_HOME=str(cache_base), XDG_STATE_HOME=str(state_base))
        self.assertEqual(res_warn.returncode, 0, res_warn.stderr)
        self.assertIn('/hull-scratch inherited noexec', res_warn.stderr)
        # Scratch directory cleaned up after every run.
        self.assertEqual(list((state_base / 'hull/scratch').iterdir()), [])
        # Writable sessions record 0600 launcher-only .project metadata outside container mounts.
        proj_a_dir = Path(src_a_shared).parents[1]
        meta_a = proj_a_dir / '.project'
        self.assertTrue(meta_a.is_file())
        self.assertEqual(meta_a.stat().st_mode & 0o777, 0o600)
        ts_line, path_line = meta_a.read_text(encoding='utf-8').splitlines()
        self.assertTrue(ts_line.isdigit())
        self.assertEqual(path_line, str(proj_a.resolve()))
        # Verify cache-ref exists outside work/ and home/ during a running session, and is omitted under READONLY_STATE=1.
        ref_record = self.base / 'cache-ref-observed.txt'
        hook = self.base / 'check_cache_ref.py'
        hook.write_text(
            'import pathlib, sys\n'
            f'sroot = pathlib.Path({str(state_base / "hull/scratch")!r})\n'
            'refs = [p.read_text().strip() for p in sorted(sroot.glob("session.*/cache-ref"))]\n'
            f'pathlib.Path({str(ref_record)!r}).write_text("\\n".join(refs))\n'
        )
        self.log.unlink()
        res_ref = self.run_wrapper('-c', 'true', cwd=proj_a, FIXTURE_SHELL_STATE_DIR='',
                                   XDG_CACHE_HOME=str(cache_base), XDG_STATE_HOME=str(state_base),
                                   FAKE_START_HOOK=str(hook))
        self.assertEqual(res_ref.returncode, 0, res_ref.stderr)
        self.assertEqual(ref_record.read_text(), f'{proj_a_dir.name} shared')
        # None of the container volume mounts expose .project or cache-ref.
        ref_vols = [self.create()[i + 1] for i, a in enumerate(self.create()) if a == '--volume']
        for vol in ref_vols:
            src = vol.split(':', 1)[0]
            self.assertNotEqual(src, str(proj_a_dir))
            self.assertFalse(src.endswith('/cache-ref'))
            self.assertFalse(src.endswith('/.project'))
        # Under READONLY_STATE=1, cache-ref is not written and .project is not touched.
        before_meta_mtime = meta_a.stat().st_mtime_ns
        ref_record.unlink()
        self.log.unlink()
        res_ro_ref = self.run_wrapper('-c', 'true', cwd=proj_a, FIXTURE_SHELL_STATE_DIR='',
                                      FIXTURE_SHELL_READONLY_STATE='1',
                                      XDG_CACHE_HOME=str(cache_base), XDG_STATE_HOME=str(state_base),
                                      FAKE_START_HOOK=str(hook))
        self.assertEqual(res_ro_ref.returncode, 0, res_ro_ref.stderr)
        self.assertEqual(ref_record.read_text(), '')
        self.assertEqual(meta_a.stat().st_mtime_ns, before_meta_mtime)
        # --hull-cache dispatch as first argument succeeds and non-first position fails closed.
        self.wrapper = synthetic_install(self.base, ROOT, 'fixture-shell.sh')
        listed = self.run_wrapper('--hull-cache', 'list', '--json', cwd=proj_a,
                                  XDG_CACHE_HOME=str(cache_base), XDG_STATE_HOME=str(state_base))
        self.assertEqual(listed.returncode, 0, listed.stderr)
        data = json.loads(listed.stdout)
        self.assertEqual(data['schema'], 1)
        self.assertGreaterEqual(data['buckets']['projects']['count'], 2)
        bad_pos = self.run_wrapper('--hull-shell', '--hull-cache', 'list', cwd=proj_a,
                                   XDG_CACHE_HOME=str(cache_base), XDG_STATE_HOME=str(state_base))
        self.assertEqual(bad_pos.returncode, 1)
        self.assertIn('--hull-cache must be the first argument', bad_pos.stderr)


class LauncherEngineTests(LauncherCase):
    """The session container engine (session-container-engine)."""

    def test_session_engine_owns_the_network_and_joins_the_session(self):
        # session-container-engine: Engine in every session / Loopback endpoint /
        # Engine mounts only the workspace and the image store / Engine lifecycle follows the session.
        engine_env = self.image_library()
        restricted = self.restricted_fixture()
        for mode, values in (('unrestricted', {}), ('offline', restricted)):
            with self.subTest(mode=mode):
                self.log.unlink(missing_ok=True)
                result = self.run_wrapper('-c', 'true', **(values | engine_env | {'FIXTURE_SHELL_NETWORK': mode}))
                self.assertEqual(result.returncode, 0, result.stderr)
                run, create = self.engine_run(), self.create()
                self.assertIsNotNone(run)
                calls = self.calls()
                self.assertLess(calls.index(run), calls.index(create))
                # support-nested-systemd-containers: the startup program runs as the user
                # namespace's root with CHOWN, without --init (design D1).
                for option in ('--rm', '--userns=keep-id:uid=1000,gid=1000', '--cap-drop=all',
                               '--cap-add=SETUID,SETGID,SYS_CHROOT,CHOWN', '--security-opt=no-new-privileges',
                               '--http-proxy=false'):
                    self.assertIn(option, run)
                self.assertNotIn('--init', run)
                self.assertEqual(run[run.index('--user') + 1], '0:0')
                name = run[run.index('--name') + 1]
                self.assertTrue(name.startswith('my-project-engine-'), name)
                self.assertEqual(run[-2:], ['localhost/fixture-shell-engine:latest', '2375'])
                volumes = [run[i + 1] for i, arg in enumerate(run) if arg == '--volume']
                workspace = str(self.project.resolve())
                self.assertEqual(volumes, ['/var/lib/hull-engine',
                                           str(self.library / '.images/storage') + ':/var/lib/shared:ro',
                                           workspace + ':' + workspace + ':rw'])
                labels = [run[i + 1] for i, arg in enumerate(run) if arg == '--label']
                self.assertTrue(any(re.fullmatch(r'hull-engine\.owner=[0-9]+-[0-9]+(-[0-9]+)?', label) for label in labels))
                self.assertIn('hull-engine.store=' + str(self.library / '.images'), labels)
                self.assertEqual('--network=none' in run, mode == 'offline')
                self.assertFalse([arg for arg in create if arg.startswith('--network=')])
                self.assertEqual(create[create.index('--network') + 1], 'container:' + self.ENGINE)
                self.assertTrue(any(arg.endswith(':/etc/hosts:ro') for arg in create))
                for variable in ('CONTAINER_HOST', 'DOCKER_HOST'):
                    self.assertIn(variable + '=tcp://127.0.0.1:2375', create)
                    self.assertNotIn(variable, [a for i, a in enumerate(create[1:]) if create[i] == '--unsetenv'])
                self.assertIn(['exec', '--user', 'podman', self.ENGINE, 'podman', '--remote', '--url',
                               'tcp://127.0.0.1:2375', 'info', '--format', '{{.Host.Security.Rootless}}'], calls)
                # Every launcher command in the engine runs as its user (design D4).
                in_engine = [call for call in calls if call[0] == 'exec' and self.ENGINE in call]
                self.assertTrue(in_engine)
                self.assertEqual([call[:4] for call in in_engine],
                                 [['exec', '--user', 'podman', self.ENGINE]] * len(in_engine))
                self.assertIn(['rm', '--force', '--volumes', '--time', '0', '--ignore', self.ENGINE], calls)
                hosts = Path(str(self.log) + '.hosts').read_text()
                self.assertIn('127.0.0.1\tlocalhost\n', hosts)
                self.assertIn('127.0.0.1\t' + 'a' * 12 + ' my-project-', hosts)
                self.assertIn('selected budgets are 4 CPUs, 4294967296 bytes of memory and 921 tasks',
                              result.stderr)
                budgets = ('--memory=', '--cpus=', '--pids-limit=')
                self.assertEqual([arg for arg in create if arg.startswith(budgets)],
                                 ['--memory=6442450944', '--cpus=4', '--pids-limit=1024'])
                self.assertEqual([arg for arg in run if arg.startswith(budgets)],
                                 ['--memory=4294967296', '--cpus=4', '--pids-limit=921'])

    def test_engine_budgets_scale_with_the_sandbox_and_warn_when_adjusted(self):
        image_env = self.image_library()
        cases = (
            ('8', '12g', '2048', '8', 10 << 30, 1843, ()),
            ('3.25', '2561m', '144', '3.250', 513 << 20, 129, ()),
            ('3', '2560m', '143', '3', 512 << 20, 128, ()),
            ('2.5', '2g', '100', '2.500', 512 << 20, 128,
             ('memory budget adjusted (sandbox 2147483648 bytes, calculated 0 bytes, selected 536870912 bytes)',
              'PID budget adjusted (sandbox 100, calculated 90, selected 128)')),
            ('0.5', '256m', '128', '0.500', 256 << 20, 128,
             ('memory budget adjusted (sandbox 268435456 bytes, calculated -1879048192 bytes, selected 268435456 bytes)',
              'PID budget adjusted (sandbox 128, calculated 115, selected 128)')),
        )
        for cpu, memory, pids, engine_cpu, engine_memory, engine_pids, warnings in cases:
            with self.subTest(cpu=cpu, memory=memory, pids=pids):
                self.log.unlink(missing_ok=True)
                result = self.run_wrapper('-c', 'true', FIXTURE_SHELL_CPU_LIMIT=cpu,
                                          FIXTURE_SHELL_MEMORY_LIMIT=memory, FIXTURE_SHELL_PIDS_LIMIT=pids,
                                          **image_env)
                self.assertEqual(result.returncode, 0, result.stderr)
                run, create = self.engine_run(), self.create()
                self.assertIn(f'--cpus={cpu}', create)
                self.assertIn(f'--pids-limit={pids}', create)
                self.assertIn(f'--cpus={engine_cpu}', run)
                # Equal default CPU weights: neither container sets one (design D2).
                self.assertEqual([arg for arg in run + create if arg.startswith(('--cpu-shares', '--cpu-weight'))],
                                 [])
                self.assertIn(f'--memory={engine_memory}', run)
                self.assertIn(f'--pids-limit={engine_pids}', run)
                self.assertNotIn('CPU budget adjusted', result.stderr)
                prefix = 'WARNING: container engine '
                self.assertEqual([line.split(prefix, 1)[1] for line in result.stderr.splitlines() if prefix in line],
                                 list(warnings))

    def test_engine_without_images_and_without_the_library(self):
        # session-container-engine: Engine in every session / Library without images / Library mount
        # disabled; Engine mounts only the workspace and the image store / Engine without the library.
        engine_env = self.engine_env()
        workspace = str(self.project.resolve())
        result = self.run_wrapper('-c', 'true', **engine_env)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIsNotNone(self.engine_run())
        volumes, labels = self.engine_volumes_and_labels()
        self.assertEqual(volumes, ['/var/lib/hull-engine', str(self.library / '.images/storage') + ':/var/lib/shared:ro',
                                   workspace + ':' + workspace + ':rw'])
        self.assertIn('hull-engine.store=' + str(self.library / '.images'), labels)
        self.assertTrue((self.library / '.images/storage/overlay-images/images.lock').is_file())
        self.assertEqual(self.session_variables(),
                         (['CONTAINER_HOST=tcp://127.0.0.1:2375', 'DOCKER_HOST=tcp://127.0.0.1:2375'], []))
        # Without the library the engine still starts, on its own empty store only.
        self.image_library()
        self.log.unlink()
        result = self.run_wrapper('-c', 'true', FIXTURE_SHELL_TOOLCHAINS='0', **engine_env)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIsNotNone(self.engine_run())
        volumes, labels = self.engine_volumes_and_labels()
        self.assertEqual(volumes, ['/var/lib/hull-engine', workspace + ':' + workspace + ':rw'])
        self.assertFalse([label for label in labels if label.startswith('hull-engine.store')])
        self.assertFalse([arg for arg in self.engine_run() if str(self.library) in arg])
        self.assertEqual(self.session_variables(),
                         (['CONTAINER_HOST=tcp://127.0.0.1:2375', 'DOCKER_HOST=tcp://127.0.0.1:2375'], []))

    def test_engine_can_be_disabled_for_one_launch(self):
        # session-container-engine: Engine disabled for one launch / Restricted session without an engine.
        engine_env = self.image_library()
        restricted = self.restricted_fixture()
        # The fixture's qualification check reports its arguments.
        (Path(self.wrapper).parent / 'network/qualify.py').write_text(
            'import sys\nprint("qualification call:", *sys.argv[1:], file=sys.stderr)\n')
        for value in ('0', 'false', 'no', 'NO'):
            for mode, values in (('unrestricted', {}), ('offline', restricted)):
                with self.subTest(value=value, mode=mode):
                    self.log.unlink(missing_ok=True)
                    result = self.run_wrapper('-c', 'true', FIXTURE_SHELL_ENGINE=value,
                                              **(values | engine_env | {'FIXTURE_SHELL_NETWORK': mode}))
                    self.assertEqual(result.returncode, 0, result.stderr)
                    self.assertIsNone(self.engine_run())
                    self.assertFalse([call for call in self.calls() if self.ENGINE in call
                                      or 'label=hull-engine.owner' in call or call[:3] == ['image', 'exists',
                                                                                          'localhost/fixture-shell-engine:latest']])
                    self.assertEqual(self.session_variables(), ([], ['CONTAINER_HOST', 'DOCKER_HOST']))
                    self.assertFalse([arg for arg in self.create() if arg.startswith('container:')])
                    if mode == 'offline':
                        self.assertIn('qualification call: check\n', result.stderr)
        # With the engine, the same restricted launch asks for the engine's qualification.
        self.log.unlink(missing_ok=True)
        result = self.run_wrapper('-c', 'true', **(restricted | engine_env))
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn('qualification call: check --engine\n', result.stderr)
        self.assertIsNotNone(self.engine_run())

    def test_session_without_an_engine_leaves_the_store_alone(self):
        # session-container-engine: Empty image store at launch / Session without an engine / Unsafe store path.
        engine_env = self.image_library()
        store = self.library / '.images'
        elsewhere = self.base / 'store-link-target'
        elsewhere.mkdir(mode=0o700)
        store.symlink_to(elsewhere)
        result = self.run_wrapper('-c', 'true', FIXTURE_SHELL_ENGINE='0', **engine_env)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIsNone(self.engine_run())
        self.assertEqual(list(elsewhere.iterdir()), [])
        self.assertTrue(any(v.endswith(':/toolchains:ro,nosuid,nodev') for v in self.volumes()))
        # With the engine, the same launch stops before any container, naming both opt-outs.
        self.log.unlink(missing_ok=True)
        result = self.run_wrapper('-c', 'true', **engine_env)
        self.assertEqual(result.returncode, 1)
        self.assertIn(str(store) + ' is a symbolic link', result.stderr)
        self.assertIn('set FIXTURE_SHELL_ENGINE=0 to start without a container engine', result.stderr)
        self.assertIn('set FIXTURE_SHELL_TOOLCHAINS=0', result.stderr)
        self.assertFalse([call for call in self.calls() if call[:1] in (['run'], ['create'])])
        # An old-format store gives a session without an engine no warning about one.
        store.unlink()
        marker = store / 'storage/overlay/.has-mount-program'
        marker.parent.mkdir(parents=True, mode=0o700)
        marker.write_text('true')
        self.log.unlink(missing_ok=True)
        result = self.run_wrapper('-c', 'true', FIXTURE_SHELL_ENGINE='0', **engine_env)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertNotIn('container engine', result.stderr)
        self.assertIsNone(self.engine_run())

    def test_old_format_store_gives_an_engine_without_the_store(self):
        # session-container-engine: Store written for fuse-overlayfs.
        engine_env = self.image_library()
        marker = self.library / '.images/storage/overlay/.has-mount-program'
        marker.parent.mkdir(parents=True, mode=0o700)
        marker.write_text('true')
        result = self.run_wrapper('-c', 'true', **engine_env)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn('the container engine of this session runs without library images', result.stderr)
        self.assertIn('written for fuse-overlayfs', result.stderr)
        self.assertIsNotNone(self.engine_run())
        volumes, labels = self.engine_volumes_and_labels()
        workspace = str(self.project.resolve())
        self.assertEqual(volumes, ['/var/lib/hull-engine', workspace + ':' + workspace + ':rw'])
        self.assertFalse([label for label in labels if label.startswith('hull-engine.store')])
        self.assertTrue(any(v.endswith(':/toolchains:ro,nosuid,nodev') for v in self.volumes()))
        self.assertEqual(marker.read_text(), 'true')
        self.assertFalse((self.library / '.images/storage/overlay-images').exists())

    def test_engine_failures_stop_the_launch_before_the_session(self):
        # session-container-engine: Engine fails to start.
        engine_env = self.image_library()
        sleep = self.bin / 'sleep'
        sleep.write_text('#!/bin/sh\nexit 0\n')
        sleep.chmod(0o755)
        cases = ({'FAKE_ENGINE_IMAGE_STATUS': '1'}, 'container engine image', False),
        cases += (({'FAKE_ENGINE_STATUS': '125'}, 'cannot start the container engine', False),
                  ({'FAKE_ENGINE_READY': 'false'}, 'did not answer as a rootless engine', True),
                  ({'FAKE_ENGINE_BUDGETS': '1 1 1 []'}, 'container engine resource budgets were not applied', True))
        for extra, message, started in cases:
            with self.subTest(message=message):
                self.log.unlink(missing_ok=True)
                result = self.run_wrapper('-c', 'true', **(engine_env | extra))
                self.assertEqual(result.returncode, 1, result.stderr)
                self.assertIn(message, result.stderr)
                # session-container-engine: Engine errors name the opt-out.
                self.assertIn('set FIXTURE_SHELL_ENGINE=0 to start the session without a container engine', result.stderr)
                self.assertFalse([c for c in self.calls() if c[0] == 'create'])
                removed = ['rm', '--force', '--volumes', '--time', '0', '--ignore', self.ENGINE] in self.calls()
                self.assertEqual(removed, started)

    def test_engine_readiness_is_polled_every_quarter_second(self):
        # always-start-session-engine, design D6: every session waits for its engine,
        # polled every 0.25 s within the 30-second budget.
        engine_env = self.image_library()
        sleeps = self.base / 'sleeps.log'
        sleep = self.bin / 'sleep'
        sleep.write_text('#!/bin/sh\necho "$@" >> "$FAKE_SLEEPS"\nexit 0\n')
        sleep.chmod(0o755)
        polls = Path(str(self.log) + '.engine-polls')
        result = self.run_wrapper('-c', 'true', FAKE_ENGINE_READY_AFTER='3', FAKE_SLEEPS=str(sleeps), **engine_env)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(polls.read_text(), '3')
        self.assertEqual(sleeps.read_text().splitlines(), ['0.25', '0.25'])
        # An engine that never answers stops the launch after 120 polls, 30 seconds of sleeps.
        self.log.unlink()
        polls.unlink()
        sleeps.unlink()
        result = self.run_wrapper('-c', 'true', FAKE_ENGINE_READY='false', FAKE_SLEEPS=str(sleeps), **engine_env)
        self.assertEqual(result.returncode, 1, result.stderr)
        self.assertIn('did not answer as a rootless engine within 30 seconds', result.stderr)
        self.assertEqual(polls.read_text(), '120')
        self.assertEqual(sleeps.read_text().splitlines(), ['0.25'] * 119)
        self.assertFalse([c for c in self.calls() if c[0] == 'create'])

    def test_signal_removes_the_engine_with_the_session(self):
        # session-container-engine: Engine lifecycle follows the session / Session ends.
        engine_env = self.image_library()
        proc = subprocess.Popen([str(WRAPPER)], cwd=self.project, env=self.env | engine_env | {'FAKE_WAIT': '1'},
                                stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
        deadline = time.monotonic() + 15
        while not Path(str(self.log) + '.started').exists():
            self.assertLess(time.monotonic(), deadline, 'the fake engine never started the session container')
            time.sleep(0.02)
        proc.terminate()
        proc.communicate(timeout=25)
        self.assertEqual(proc.returncode, 143)
        self.assertIn(['rm', '--force', '--volumes', '--time', '0', '--ignore', self.ENGINE], self.calls())

    def test_engine_budgets_follow_the_agent_rules(self):
        # session-container-engine: Engine budgets / Delegated controllers / Cgroupfs engine.
        engine_env = self.image_library()
        for manager, kernel, controllers in (('systemd', '6.6.87.2', '[cpu memory pids]'),
                                             ('systemd', '6.6.87.2', '[memory pids]'),
                                             ('systemd', '6.6.87.2', '[cpu memory]'),
                                             ('cgroupfs', '6.6.87.2', '[cpu memory pids]'),
                                             ('cgroupfs', '5.4.0', '[cpu memory pids]')):
            with self.subTest(manager=manager, kernel=kernel, controllers=controllers):
                self.log.unlink(missing_ok=True)
                result = self.run_wrapper('-c', 'true', FAKE_CGROUP_MANAGER=manager, FAKE_KERNEL=kernel,
                                          FAKE_CONTROLLERS=controllers, **engine_env)
                self.assertEqual(result.returncode, 0, result.stderr)
                run, create = self.engine_run(), self.create()
                delegated = controllers[1:-1].split() if manager == 'systemd' else []
                for resource, option in (('memory', '--memory=4294967296'), ('cpu', '--cpus=4')):
                    self.assertEqual(option in run, resource in delegated)
                    notice = 'memory' if resource == 'memory' else 'CPU'
                    self.assertEqual(f'container engine {notice} budget not enforced:' in result.stderr,
                                     resource not in delegated)
                self.assertEqual('--pids-limit=921' in run, 'pids' in delegated)
                self.assertEqual('--pids-limit=-1' in run, 'pids' not in delegated)
                # On the process rlimit fallback the engine's entrypoint sets the limit
                # given after the port; the engine applies no process rlimit.
                fallback = 'pids' not in delegated and kernel != '5.4.0'
                self.assertEqual('container engine process budget enforced through the process rlimit (921 tasks'
                                 in result.stderr, fallback)
                self.assertEqual('container engine process budget not enforced:' in result.stderr,
                                 'pids' not in delegated and not fallback)
                self.assertNotIn('--ulimit', run)
                self.assertEqual(run[run.index('localhost/fixture-shell-engine:latest') + 1:],
                                 ['2375', '921'] if fallback else ['2375'])
                self.assertEqual(self.has_step(create), fallback)
                self.assertEqual(['exec', '--user', 'podman', self.ENGINE, 'grep', '^Max processes ', '/proc/1/limits']
                                 in self.calls(), fallback)

    def test_engine_process_rlimit_is_verified_before_the_session(self):
        # set-process-limits-inside-containers: the engine's first process, its startup
        # program (support-nested-systemd-containers), must run with the budget; an exec
        # process would show the engine's default.
        engine_env = self.image_library() | {'FAKE_CGROUP_MANAGER': 'cgroupfs'}
        result = self.run_wrapper('-c', 'true', **engine_env)
        self.assertEqual(result.returncode, 0, result.stderr)
        for env, message in (
                ({'FAKE_ENGINE_LIMIT': '63948 63948'}, 'does not run with the process rlimit fallback'),
                ({'FAKE_ENGINE_LIMIT': '921 1024'}, 'does not run with the process rlimit fallback'),
                ({'FAKE_ENGINE_LIMIT': '1024 1024'}, 'does not run with the process rlimit fallback'),
                ({'FAKE_ENGINE_LIMIT': '256 256'}, 'does not run with the process rlimit fallback'),
                ({'FAKE_ENGINE_LIMIT': 'missing'}, 'cannot read the process rlimit of the container engine'),
                ({'FAKE_ENGINE_COMMAND': json.dumps(['/usr/local/bin/hull-engine-start', '2375'])},
                 'container engine resource budgets were not applied'),
                ({'FAKE_ENGINE_COMMAND': json.dumps(['/usr/local/bin/hull-engine-start', '2375', '256'])},
                 'container engine resource budgets were not applied'),
                # An engine still started under --init, or by its services directly.
                ({'FAKE_ENGINE_COMMAND': json.dumps(['/run/podman-init', '--', '/usr/local/bin/hull-engine-start',
                                                      '2375', '921'])}, 'container engine resource budgets were not applied'),
                ({'FAKE_ENGINE_COMMAND': json.dumps(['/usr/local/bin/hull-engine', '2375', '921'])},
                 'container engine resource budgets were not applied'),
                ({'FAKE_ENGINE_BUDGETS': '0 0 -1 [RLIMIT_NPROC=921:921,]'},
                 'container engine resource budgets were not applied')):
            with self.subTest(env=env):
                self.log.unlink(missing_ok=True)
                result = self.run_wrapper('-c', 'true', **engine_env, **env)
                self.assertEqual(result.returncode, 1)
                self.assertIn(message, result.stderr)
                self.assertIn('set FIXTURE_SHELL_ENGINE=0 to start the session without a container engine', result.stderr)
                self.assertFalse(any(c[0] == 'create' for c in self.calls()))
                self.assertIn(['rm', '--force', '--volumes', '--time', '0', '--ignore', self.ENGINE], self.calls())

    def test_engine_cgroup_delegation_state_is_reported(self):
        # support-nested-systemd-containers: Ineligible engines are announced; a
        # delegated engine is silent, and any other state stops the launch.
        engine_env = self.image_library()
        notice = 'systemd containers and explicit limits for nested containers are unavailable'
        for state, status, message in (
                (None, 0, None),
                ('ineligible: /sys/fs/cgroup is mounted without nsdelegate', 0,
                 notice + ': /sys/fs/cgroup is mounted without nsdelegate'),
                ('eligible', 1, 'reports an unexpected cgroup delegation state'),
                ('delegated extra', 1, 'reports an unexpected cgroup delegation state'),
                ('fail', 1, 'cannot read the cgroup delegation state'),
                ('ineligible: \x1b[2Jcleared', 1, 'invalid cgroup delegation state'),
                ('ineligible: ', 1, 'invalid cgroup delegation state'),
                ('delegated\r', 1, 'invalid cgroup delegation state')):
            with self.subTest(state=state):
                self.log.unlink(missing_ok=True)
                result = self.run_wrapper('-c', 'true', **engine_env,
                                          **({} if state is None else {'FAKE_ENGINE_CGROUP': state}))
                self.assertEqual(result.returncode, status, result.stderr)
                calls = self.calls()
                self.assertIn(['exec', '--user', 'podman', self.ENGINE, '/usr/local/bin/hull-engine-cgroup'], calls)
                if status == 0:
                    self.assertTrue(any(call[0] == 'create' for call in calls))
                    if message:
                        self.assertIn(message, result.stderr)
                    else:
                        self.assertNotIn(notice, result.stderr)
                    continue
                self.assertIn(message, result.stderr)
                self.assertIn('set FIXTURE_SHELL_ENGINE=0 to start the session without a container engine', result.stderr)
                self.assertFalse(any(call[0] == 'create' for call in calls))
                self.assertIn(['rm', '--force', '--volumes', '--time', '0', '--ignore', self.ENGINE], calls)

    def test_engines_of_launchers_that_no_longer_run_are_removed(self):
        # session-container-engine: Session-owned engine storage / Interrupted session.
        engine_env = self.image_library()
        fields = Path('/proc/self/stat').read_text().rsplit(') ', 1)[1].split()
        alive = f'{os.getpid()}-{fields[19]}'
        listing = 'f' * 64 + ' 1-1\\n' + 'c' * 64 + ' ' + alive + '\\n'
        result = self.run_wrapper('-c', 'true', FAKE_ENGINES=listing, **engine_env)
        self.assertEqual(result.returncode, 0, result.stderr)
        removed = [c[-1] for c in self.calls() if c[:2] == ['rm', '--force']]
        self.assertIn('f' * 64, removed)
        self.assertNotIn('c' * 64, removed)


class LauncherCreationTests(LauncherCase):
    """Phase 6: creation, budget verification and start."""

    def test_setup_diagnostic_quotes_invoked_symlink_and_runs_from_other_workspace(self):
        link = self.base / 'wrapper with spaces $(touch injected) `touch injected-too`.sh'
        link.symlink_to(WRAPPER)
        env = self.env.copy()
        env.pop('FIXTURE_SHELL_NETWORK')
        for wrapper in (str(link), os.path.relpath(link, self.project), str(WRAPPER)):
            with self.subTest(wrapper=wrapper):
                result = subprocess.run(['/bin/bash', wrapper], cwd=self.project,
                                        env=env, capture_output=True, text=True, timeout=5)
                self.assertEqual(result.returncode, 1)
                command = result.stderr.split('protected installation; run ', 1)[1].split(
                    ' and use the managed launcher', 1)[0]
                # Execute the suggested command with help taking precedence over
                # setup: this verifies shell quoting without starting a setup.
                help_result = subprocess.run(['/bin/bash', '-c', command + ' --hull-help'],
                                             cwd=self.project, env=env, capture_output=True,
                                             text=True, timeout=5)
                self.assertEqual(help_result.returncode, 0, help_result.stderr)
                self.assertIn('Session options:', help_result.stdout)
                if wrapper != str(WRAPPER):
                    self.assertIn('wrapper', command)
                    self.assertNotIn(str(WRAPPER), command)
                self.assertFalse((self.project / 'injected').exists())
                self.assertFalse((self.project / 'injected-too').exists())
                self.assertFalse(self.calls())
                self.assertFalse(self.state.exists())

    def test_argument_forwarding_and_defaults(self):
        result = self.run_wrapper('-p', 'hello world', '', '--help')
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(self.create()[-5:], ['localhost/fixture-shell:latest', '-p', 'hello world', '', '--help'])
        self.assertNotIn('--tty', self.create())
        self.assertNotIn('--dangerously-skip-permissions', self.create())
        unsets = [a for i, a in enumerate(self.create()[1:]) if self.create()[i] == '--unsetenv']
        self.assertIn('CONTAINER_HOST', unsets)
        self.assertIn('CONTAINER_CONNECTION', unsets)
        self.assertIn('stdin:input payload', result.stdout)
        self.assertEqual(self.state.stat().st_mode & 0o777, 0o700)

    def test_old_option_prefix_has_no_special_meaning(self):
        # rename-to-hull: an option with the pre-rename prefix is an ordinary session argument.
        OLD_OPTION = '--container-setup'
        result = self.run_wrapper(OLD_OPTION)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(self.create()[-2:], ['localhost/fixture-shell:latest', OLD_OPTION])

    def test_toolchain_library_created_private_and_mounted_read_only(self):
        self.assertFalse(self.library.exists())
        result = self.run_wrapper()
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(stat.S_IMODE(self.library.stat().st_mode), 0o700)
        self.assertIn('No toolchains are installed', (self.library / 'toolchains.md').read_text())
        self.assertIn(f'{self.library}:/toolchains:ro,nosuid,nodev', self.volumes())
        self.assertFalse(any(e.startswith('PATH=') for e in self.environment()))

    def test_process_rlimit_step_wraps_the_entry_program(self):
        # set-process-limits-inside-containers, design D1 and D2: on the fallback the
        # session's first process sets the limit, then executes the entry program.
        restricted = self.restricted_fixture()
        guard = '/opt/hull-egress/guard'
        rlimit, cgroup, none = {'FAKE_CONTROLLERS': '[cpu memory]'}, {}, {'FAKE_CONTROLLERS': '[cpu memory]',
                                                                            'FAKE_KERNEL': '5.10.0'}
        for mode, values, init, entry in (('unrestricted', {}, True, '/bin/bash'), ('offline', restricted, False, guard)):
            for mechanism, env in (('rlimit', rlimit), ('cgroup', cgroup), ('none', none)):
                with self.subTest(mode=mode, mechanism=mechanism):
                    self.log.unlink(missing_ok=True)
                    result = self.run_wrapper('-c', 'true', **(values | env | {'FIXTURE_SHELL_NETWORK': mode}))
                    self.assertEqual(result.returncode, 0, result.stderr)
                    create = self.create()
                    self.assertNotIn('--ulimit', create)
                    self.assertEqual(create.count('--entrypoint'), 1)
                    self.assertEqual('--init' in create, init)
                    self.assertFalse(any(value.endswith((':rw,Z', ':rw,z')) for value in create))
                    # Only the staged release copies carry a private label.
                    self.assertEqual(sorted(value.rsplit(':', 2)[1] for value in create if value.endswith(':ro,Z')),
                                     [] if mode == 'unrestricted' else ['/etc/resolv.conf', guard])
                    application = (['/bin/bash', '-c', 'true'] if mode == 'unrestricted'
                                   else ['--offline', '--', '/bin/bash', '-c', 'true'])
                    inspected = [c[-2] for c in self.calls() if c[0] == 'inspect' and c[-1] == OWNED_ID]
                    if mechanism == 'rlimit':
                        self.assertEqual(create[create.index('--entrypoint') + 1], '/bin/sh')
                        self.assertEqual(self.created_command(create),
                                         [*self.step(), entry, *application[mode == 'unrestricted':]])
                        self.assertEqual(inspected[1:], ['{{.Path}}', *(f'{{{{index .Args {i}}}}}'
                                                                        for i in range(3 + 2 * init))])
                    else:
                        self.assertEqual(create[create.index('--entrypoint') + 1], entry)
                        self.assertEqual(self.created_command(create), application[mode == 'unrestricted':])
                        self.assertEqual(len(inspected), 1)
        # The qualification probe goes through the same launch and gets the same step.
        installation = self.wrapper.parent
        guard_file = installation / 'network/bin/hull-egress-guard'
        manifest = guard_file.with_name(guard_file.name + '.sha256')
        manifest.write_text(hashlib.sha256(guard_file.read_bytes()).hexdigest() + '  ' + guard_file.name + '\n')
        for name in ('qualification_probe.py', 'qualification_runtime.py', 'resolv.conf'):
            shutil.copyfile(ROOT / 'network' / name, installation / 'network' / name)
        gate = installation.parent / ('.fixture-shell-qualification-' + 'e' * 32 + '-test')
        gate.mkdir(mode=0o700)
        for layout in ('isolated', 'shared'):
            with self.subTest(layout=layout):
                phase = gate / layout
                phase.mkdir(mode=0o700)
                project, home = phase / 'project', phase / 'home'
                project.mkdir(mode=0o700)
                home.mkdir(mode=0o700)
                state = str(phase / 'state') if layout == 'isolated' else ''
                input_file = phase / 'input.json'
                input_file.write_text('{}')
                input_file.chmod(0o600)
                self.log.unlink(missing_ok=True)
                result = self.run_wrapper('--hull-qualify-probe', cwd=project, **restricted, **rlimit,
                                          HOME=str(home), FIXTURE_SHELL_STATE_DIR=state,
                                          FIXTURE_SHELL_QUALIFICATION_INPUT=str(input_file))
                self.assertEqual(result.returncode, 0, result.stderr)
                create = self.create()
                self.assertEqual(self.created_command(create),
                                 [*self.step(), guard, '--offline', '--', '/usr/bin/python3', '-I',
                                  '/opt/hull-egress/qualification_probe.py', 'probe'])
                self.assertIn(f'{project}:{project}:rw', create)
                private_writes = [value.rsplit(':', 2)[0] for value in create if value.endswith(':rw,Z')]
                self.assertTrue(private_writes)
                if state:
                    self.assertEqual(private_writes, [state])
                else:
                    self.assertTrue(all(Path(source).is_relative_to(home) for source in private_writes))
                read_mounts = [value for value in create if value.endswith(':ro,Z')]
                self.assertEqual(len(read_mounts), 5)
                self.assertTrue(all(Path(value.rsplit(':', 2)[0]).parent.parent == phase for value in read_mounts))

    def test_agent_dev_layout_attaches_terminals_in_every_mode(self):
        values = self.restricted_fixture()
        # Each flag once, both modes (each value of each option at least once).
        cases = [('offline', (), {}), ('unrestricted', ('--hull-shell',), {}),
                 ('offline', ('--hull-git-worktree',), {})]
        for mode, flags, extra in cases:
            with self.subTest(mode=mode, flags=flags, extra=extra):
                self.log.unlink(missing_ok=True)
                result = self.run_wrapper(*flags, **(values | extra | {'FIXTURE_SHELL_NETWORK': mode}))
                self.assertEqual(result.returncode, 0, result.stderr)
                for create in (c for c in self.calls() if c[0] == 'create'):
                    if any(a.startswith('io.fixture-shell.egress=') for a in create):
                        # The proxy never attaches a terminal and keeps /dev read-only.
                        self.assertIn('--read-only-tmpfs=false', create)
                        self.assertFalse(any(a.startswith('/dev') or 'destination=/dev' in a for a in create))
                    else:
                        self.assert_agent_dev_layout(create)

    def test_ignored_budgets_stop_before_start_and_remove_owned_container(self):
        for reported in ('0 0 0', '6442450944 4000000000 0', '6442450944 0 1024', '0 4000000000 1024',
                         '6442450944 4000000000 1025', ''):
            with self.subTest(reported=reported):
                self.log.unlink(missing_ok=True)
                result = self.run_wrapper(FAKE_AGENT_BUDGETS=reported)
                self.assertEqual(result.returncode, 1)
                self.assertIn('agent resource budgets were not applied', result.stderr)
                self.assertIn('controller delegation', result.stderr)
                self.assertFalse(any(c[0] == 'start' for c in self.calls()))
                self.assertTrue(any(c[0] == 'rm' and c[-1] == OWNED_ID for c in self.calls()))
        # The process rlimit fallback (set-process-limits-inside-containers): no cgroup limit,
        # no engine process rlimit at or below the budget, and the created command starts
        # with the step that sets the budget. Each failure removes only the owned container.
        configured = '6442450944 4000000000 '
        shell = ['/run/podman-init', '--', '/bin/sh', *self.step(), '/bin/bash']
        for reported, command in (
                (configured + '-1 [RLIMIT_NPROC=1024:1024,]', None),
                (configured + '-1 [RLIMIT_NPROC=256:63948,]', None),
                (configured + '-1 [RLIMIT_NPROC=63948:1024,]', None),
                (configured + '-1 [RLIMIT_NPROC=63948:63948,RLIMIT_NPROC=100:100,]', None),
                (configured + '1024 []', None), (configured + '-1 RLIMIT_NPROC=63948:63948', None),
                (configured + '-1 [RLIMIT_NPROC=63948:63948]', None), (configured + '-1', None),
                (configured + '-1 [] extra', None),
                (configured + '-1 []', ['/run/podman-init', '--', '/bin/bash']),
                (configured + '-1 []', ['/bin/sh', *self.step(), '/bin/bash']),
                (configured + '-1 []', [*shell[:3], *self.step(256), '/bin/bash']),
                (configured + '-1 []', [*shell[:4], 'ulimit -u 1024 && exec "$0" "$@"', '/bin/bash']),
                (configured + '-1 []', [*shell[:5], '/usr/local/bin/other']),
                (configured + '-1 []', shell[:4]), (configured + '-1 []', [])):
            with self.subTest(fallback=reported, command=command):
                self.log.unlink(missing_ok=True)
                env = {} if command is None else {'FAKE_AGENT_COMMAND': json.dumps(command)}
                result = self.run_wrapper('--hull-shell', FAKE_CONTROLLERS='[cpu memory]',
                                          FAKE_AGENT_BUDGETS=reported, **env)
                self.assertEqual(result.returncode, 1)
                self.assertIn('agent resource budgets were not applied', result.stderr)
                self.assertIn('process rlimit fallback', result.stderr)
                self.assertFalse(any(c[0] == 'start' for c in self.calls()))
                self.assertTrue(any(c[0] == 'rm' and c[-1] == OWNED_ID for c in self.calls()))
        # Accepted: the step beside other rlimits, an engine default above the budget, and an
        # engine-default process rlimit when the budget uses the cgroup controller or has no enforcement.
        for controllers, kernel, reported in (
                ('[cpu memory]', '6.6.87.2', configured + '-1 [RLIMIT_NOFILE=1024:1024,]'),
                ('[cpu memory]', '6.6.87.2', configured + '0 []'),
                ('[cpu memory]', '6.6.87.2', configured + '-1 [RLIMIT_NPROC=63948:63948,]'),
                ('[cpu memory]', '6.6.87.2', configured + '-1 [RLIMIT_NPROC=1025:18446744073709551615,]'),
                ('[cpu memory pids]', '6.6.87.2', configured + '1024 [RLIMIT_NPROC=63948:63948,]'),
                ('[cpu memory]', '5.10.0', configured + '-1 [RLIMIT_NPROC=63948:63948,]')):
            with self.subTest(accepted=reported, controllers=controllers):
                self.log.unlink(missing_ok=True)
                result = self.run_wrapper(FAKE_CONTROLLERS=controllers, FAKE_KERNEL=kernel,
                                          FAKE_AGENT_BUDGETS=reported)
                self.assertEqual(result.returncode, 0, result.stderr)
                self.assertTrue(any(c[0] == 'start' for c in self.calls()))
        self.log.unlink(missing_ok=True)
        result = self.run_wrapper(FAKE_FAIL='inspect')
        self.assertEqual(result.returncode, 1)
        self.assertIn('cannot inspect agent resource budgets', result.stderr)
        self.assertFalse(any(c[0] == 'start' for c in self.calls()))

    def test_tty_allocated_for_terminal(self):
        import pty
        master, slave = pty.openpty()
        proc = subprocess.Popen([str(WRAPPER), '--version'], cwd=self.project,
                                env=self.env | {'FAKE_NO_STDIN': '1'},
                                stdin=slave, stdout=slave, stderr=slave)
        os.close(slave)
        try:
            self.assertEqual(proc.wait(timeout=10), 0)
            self.assertIn('--tty', self.create())
            self.assert_agent_dev_layout(self.create())
        finally:
            os.close(master)
            if proc.poll() is None:
                proc.terminate()
                proc.wait(timeout=5)

    def test_successful_restart_check_is_informational_and_real_errors_remain(self):
        diagnostics = ('ERRO[0074] Should restart: false\n'
                       'ERRO[0074] Failed to check if container should restart: unavailable\n'
                       'ERRO[0074] Should restart: true\n')
        result = self.run_wrapper('--version', FAKE_START_STDERR=diagnostics, FAKE_EXIT='17')
        self.assertEqual(result.returncode, 17, result.stderr)
        self.assertIn('INFO[0074] Should restart: false\n', result.stderr)
        self.assertNotIn('ERRO[0074] Should restart: false\n', result.stderr)
        self.assertIn('ERRO[0074] Failed to check if container should restart: unavailable\n', result.stderr)
        self.assertIn('ERRO[0074] Should restart: true\n', result.stderr)
        self.assertNotIn('Should restart', result.stdout)

    def test_failed_create_after_id_publication_is_cleaned(self):
        result = self.run_wrapper(FAKE_CREATED_STATUS='19')
        self.assertEqual(result.returncode, 19, result.stderr)
        self.assertIn(['rm', '--force', '--time', '0', '--ignore', OWNED_ID], self.calls())
        self.assertFalse(any(c[0] == 'start' for c in self.calls()))

    def test_each_attempt_names_itself_and_reads_no_stdin(self):
        result = self.run_wrapper(FAKE_NAMES='my-project-0', FAKE_COLLISION='1')
        self.assertEqual(result.returncode, 0, result.stderr)
        creates = [c for c in self.calls() if c[0] == 'create']
        self.assertEqual(len(creates), 2)
        for create in creates:
            self.assertIn('CONTAINER_NAME=' + create[create.index('--name') + 1], create)

    def test_owned_name_behind_a_failed_create_is_not_a_collision(self):
        result = self.run_wrapper(FAKE_COLLISION='1', FAKE_NAME_OWNER='self')
        self.assertEqual(result.returncode, 125)
        self.assertEqual(len([c for c in self.calls() if c[0] == 'create']), 1)
        self.assertIn('creation outcome unresolved', result.stderr)

    def test_existing_names_and_collision_retry(self):
        result = self.run_wrapper(FAKE_NAMES='my-project-2\nmy-project-09\nother-50', FAKE_COLLISION='1')
        self.assertEqual(result.returncode, 0, result.stderr)
        creates = [c for c in self.calls() if c[0] == 'create']
        self.assertEqual(creates[0][2], 'my-project-10')
        self.assertEqual(creates[1][2], 'my-project-11')

    def test_container_under_a_pre_rename_prefix_is_left_untouched(self):
        def assert_own_label():
            create = next(c for c in self.calls() if c[0] == 'create'
                          and c[c.index('--name') + 1] == 'my-project-1')
            labels = [create[i + 1] for i, arg in enumerate(create) if arg == '--label']
            owned = [label for label in labels if label.startswith('io.fixture-shell.')]
            self.assertEqual(len(owned), 1, labels)
            name, separator, token = owned[0].partition('=')
            self.assertEqual(name, 'io.fixture-shell.session')
            self.assertTrue(separator and token, owned[0])

        with self.subTest(case='listed'):
            self.log.unlink(missing_ok=True)
            result = self.run_wrapper(FAKE_NAMES='my-project-0')
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertEqual(self.created_names(), ['my-project-1'])
            self.assertFalse(any('my-project-0' in call for call in self.calls()))
            assert_own_label()

        with self.subTest(case='behind a failed create'):
            self.log.unlink(missing_ok=True)
            result = self.run_wrapper(
                FAKE_COLLISION='1',
                FAKE_NAME_LABELS='io.prior-name.session=old-token\nio.prior-name.managed=true',
            )
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertEqual(self.created_names(), ['my-project-0', 'my-project-1'])
            named = [call for call in self.calls() if 'my-project-0' in call]
            kinds = [' '.join(call[:2]) if call[0] == 'container' else call[0] for call in named]
            self.assertEqual(kinds, ['create', 'container exists', 'inspect'])
            assert_own_label()

    def created_names(self):
        return [c[c.index('--name') + 1] for c in self.calls() if c[0] == 'create']

    def test_released_name_is_created_once_more(self):
        # Another session's container held the name and was removed before the lookup.
        result = self.run_wrapper(FAKE_RELEASED='1')
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(self.created_names(), ['my-project-0', 'my-project-0'])
        self.assertTrue(any(c[0] == 'start' for c in self.calls()))
        self.assertFalse(any(c[0] == 'rm' and 'my-project-0' in c for c in self.calls()))

    def test_name_removed_between_the_lookups_is_released(self):
        result = self.run_wrapper(FAKE_RELEASED='inspect')
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(self.created_names(), ['my-project-0', 'my-project-0'])
        self.assertEqual(len([c for c in self.calls() if c[:2] == ['container', 'exists']]), 2)

    def test_name_released_twice_reports_the_failure(self):
        result = self.run_wrapper(FAKE_RELEASED='always')
        self.assertEqual(result.returncode, 125)
        self.assertEqual(self.created_names(), ['my-project-0', 'my-project-0'])
        self.assertEqual(result.stderr.count('is already in use'), 1)
        self.assertFalse(any(c[0] in ('rm', 'start') for c in self.calls()))

    def test_failed_existence_lookup_is_not_a_release(self):
        result = self.run_wrapper(FAKE_CREATE_FAILURE='1', FAKE_EXISTS_STATUS='125')
        self.assertEqual(result.returncode, 125)
        self.assertEqual(self.created_names(), ['my-project-0'])
        self.assertIn('create failed', result.stderr)

    def test_verification_preserves_exact_record_boundaries_and_status(self):
        for query, valid in (('INFO', 'true linux false'),):
            for raw, accepted in ((valid, True), (valid + '\n', True), ('', False),
                                  (valid + '\n\n', False), (valid + '\n\n\n', False),
                                  ('\n' + valid, False), (valid + '\n\nextra\n', False),
                                  (valid + '\nextra\n', False)):
                with self.subTest(query=query, raw=repr(raw)):
                    self.log.unlink(missing_ok=True)
                    result = self.run_wrapper('--hull-build', '-c', 'true',
                                              **{f'FAKE_{query}_RAW': raw})
                    self.assertEqual(result.returncode == 0, accepted, result.stderr)
                    operations = [c for c in self.calls() if c[0] in ('image', 'build', 'create')]
                    self.assertEqual(bool(operations), accepted)
            for raw in (valid, valid + '\n', valid + '\n\n'):
                with self.subTest(query=query, failed_after_output=repr(raw)):
                    self.log.unlink(missing_ok=True)
                    result = self.run_wrapper('--hull-build', '-c', 'true',
                                              **{f'FAKE_{query}_RAW': raw, f'FAKE_{query}_STATUS': '19'})
                    self.assertNotEqual(result.returncode, 0)
                    self.assertIn('cannot query Podman', result.stderr)
                    self.assertFalse(any(c[0] in ('image', 'build', 'create') for c in self.calls()))

    def test_collision_exhaustion_and_diagnostic_cleanup(self):
        diagnostics = self.base / 'diagnostics'
        diagnostics.mkdir()
        result = self.run_wrapper(FAKE_COLLISION='1', FAKE_ALWAYS_COLLIDE='1', TMPDIR=str(diagnostics))
        self.assertNotEqual(result.returncode, 0)
        self.assertIn('20 attempts', result.stderr)
        self.assertEqual(len([c for c in self.calls() if c[0] == 'create']), 20)
        self.assertFalse(list(diagnostics.iterdir()))
        self.assertFalse(any(c[0] == 'rm' for c in self.calls()))


class LauncherCreationLifetimeTests(LauncherCase):
    """Phase 6: the session lifetime notice. It measures elapsed times below one second, so it runs alone."""

    run_alone = True

    def test_lifetime_notice_preserves_status(self):
        result = self.run_wrapper(FIXTURE_SHELL_RUN_TIMEOUT='1', FAKE_START_DELAY='1.2', FAKE_EXIT='137')
        self.assertEqual(result.returncode, 137)
        self.assertIn('session lifetime limit reached (1 s); exit status 137', result.stderr)
        for env in ({'FAKE_EXIT': '3'}, {'FAKE_START_DELAY': '1.2', 'FAKE_EXIT': '0'}):
            with self.subTest(env=env):
                result = self.run_wrapper(FIXTURE_SHELL_RUN_TIMEOUT='1', **env)
                self.assertEqual(result.returncode, int(env['FAKE_EXIT']))
                self.assertNotIn('lifetime limit', result.stderr)
        # A short failing session that crosses a whole-second boundary is not a
        # reached limit: elapsed time is measured below one second. A session of
        # about 0.7 s crosses a boundary in about 70 % of the attempts, so four
        # attempts catch a whole-second clock about 99 % of the time. The class runs
        # alone, so parallel load cannot push the session past one second.
        for attempt in range(4):
            with self.subTest(boundary_attempt=attempt):
                result = self.run_wrapper(FIXTURE_SHELL_RUN_TIMEOUT='1', FAKE_START_DELAY='0.5', FAKE_EXIT='3')
                self.assertEqual(result.returncode, 3)
                self.assertNotIn('lifetime limit', result.stderr)


class LauncherShutdownTests(LauncherCase):
    """Phase 7: signals, shutdown and recovery."""

    def test_restricted_unprotected_installation_fails_before_image_operations(self):
        result = self.run_wrapper('--hull-shell', '--hull-build',
                                  FIXTURE_SHELL_NETWORK='offline',
                                  CONTAINER_HOST='unix:///run/service.sock',
                                  FAKE_INFO='true linux true')
        self.assertNotEqual(result.returncode, 0)
        self.assertIn('setup required:', result.stderr)
        self.assertFalse(self.calls())

    def test_exit_status_and_owned_cleanup(self):
        for status in ('7', '125'):
            result = self.run_wrapper(FAKE_EXIT=status)
            self.assertEqual(result.returncode, int(status))
            self.assertIn(['rm', '--force', '--time', '0', '--ignore', OWNED_ID], self.calls())

    def test_cleanup_failure_or_stall_preserves_application_status(self):
        self.use_timeout_shim()
        for mode in ('FAKE_FAIL', 'FAKE_STALL'):
            for status in (0, 7, 125):
                with self.subTest(mode=mode, status=status):
                    self.log.unlink(missing_ok=True)
                    Path(str(self.log) + '.timeout').unlink(missing_ok=True)
                    started = time.monotonic()
                    result = self.run_wrapper(FAKE_EXIT=str(status), **{mode: 'rm'})
                    self.assertEqual(result.returncode, status, result.stderr)
                    self.assertLess(time.monotonic() - started, 22)
                    self.assertIn('cleanup rm failed or timed out', result.stderr)
                    self.assertIn(OWNED_ID, result.stderr)
                    self.assertTrue(all(c[-1] == OWNED_ID for c in self.calls() if c[0] == 'rm'))
                    # Shutdown controls: at most 2 s, then KILL after 1 s.
                    self.assertEqual(self.bounds('rm'), [('1s', '2s')])

    def test_ignored_signals_force_owned_removal(self):
        # The forced removal after the grace does not depend on the signal's name;
        # the forwarding tests cover each signal's name and status.
        for name, status in (('TERM', 143),):
            with self.subTest(signal=name):
                self.log.unlink(missing_ok=True)
                Path(str(self.log) + '.started').unlink(missing_ok=True)
                proc, diagnostics = self.start_waiting_wrapper(FAKE_WAIT='1', FAKE_IGNORE_SIGNALS='1')
                started = time.monotonic()
                proc.send_signal(getattr(signal, 'SIG' + name))
                _, stderr = proc.communicate(timeout=25)
                self.assertEqual(proc.returncode, status, stderr)
                self.assertGreater(time.monotonic() - started, 3.5)
                self.assertLess(time.monotonic() - started, 22)
                self.assertIn(['kill', '--signal', name, OWNED_ID], self.calls())
                self.assertIn(['rm', '--force', '--time', '0', '--ignore', OWNED_ID], self.calls())
                self.assertEqual(list(diagnostics.iterdir()), [])
                self.assert_no_fake_client()

    def test_stalled_controls_and_repeated_signal_are_bounded(self):
        self.use_timeout_shim()
        proc, diagnostics = self.start_waiting_wrapper(FAKE_WAIT='1', FAKE_IGNORE_SIGNALS='1',
                                                       FAKE_STALL='kill,rm')
        started = time.monotonic()
        proc.terminate()
        self.wait_marker(proc, '.stalled-kill')
        proc.send_signal(signal.SIGHUP)
        _, stderr = proc.communicate(timeout=25)
        self.assertEqual(proc.returncode, 143, stderr)
        self.assertLess(time.monotonic() - started, 22)
        self.assertIn('cleanup kill failed or timed out', stderr)
        self.assertIn('cleanup rm failed or timed out', stderr)
        self.assertEqual(len([c for c in self.calls() if c[0] == 'rm']), 1)
        self.assertEqual(self.bounds('kill'), [('1s', '2s')])
        self.assertEqual(self.bounds('rm'), [('1s', '2s')])
        self.assertEqual(list(diagnostics.iterdir()), [])
        self.assert_no_fake_client()

    def netlog_hook(self, records):
        """A start hook: the proxy's records, and the running session's pointers as seen on the host."""
        hook = self.base / 'netlog_hook.py'
        hook.write_text(f'''import json, pathlib
lines = pathlib.Path({str(self.log) + '.control'!r}).read_text().splitlines()
control = [json.loads(line) for line in lines if '--acl-config' in line][-1]
session = pathlib.Path(control[control.index('--acl-config') + 1]).parent
(session / 'logs').mkdir(exist_ok=True)
log = session / 'logs' / 'traffic.jsonl'
if not log.exists():
    log.write_text({records!r})
pointers = [str(path.relative_to({str(self.base / 'egress')!r})) + '=' + path.read_text().strip()
            for path in pathlib.Path({str(self.base / 'egress')!r}).glob('netlog/*/active/*')]
pathlib.Path({str(self.base / 'pointers')!r}).write_text(json.dumps([str(session), pointers]))
''')
        return hook

    def test_traffic_log_is_retained_rotated_and_shown_after_shutdown(self):
        values = self.mirror_values()
        runtime = self.base / 'egress'
        logs = runtime / 'netlog' / hashlib.sha256(str(self.project.resolve()).encode()).hexdigest()
        logs.mkdir(parents=True, mode=0o700)
        logs.parent.chmod(0o700)
        for day in range(1, 11):
            (logs / f'202601{day:02d}T000000Z-session.old{day:02d}.jsonl').write_text('{}\n')
        # A stale pointer from a session that ended without cleanup.
        (logs / 'active').mkdir(mode=0o700)
        (logs / 'active' / 'session.stale').write_text(str(runtime / 'session.stale') + '\n')
        record = json.dumps({'time': 1, 'kind': 'acl', 'id': '0a1b2c3d', 'method': 'GET', 'host': 'docs.test',
                             'port': 443, 'path': '/v2/index.html', 'outcome': 'allowed', 'status': 200,
                             'bytes_out': 1, 'bytes_in': 2, 'duration_ms': 3, 'reason': ''}) + '\n'
        result = self.run_wrapper('-c', 'true', FAKE_EXIT='7', FAKE_START_HOOK=str(self.netlog_hook(record)),
                                  **values)
        self.assertEqual(result.returncode, 7, result.stderr)
        self.assertNotIn('traffic log', result.stderr)
        session, pointers = json.loads((self.base / 'pointers').read_text())
        token = Path(session).name
        self.assertIn(f'netlog/{logs.name}/active/{token}={session}', pointers)
        self.assertFalse(Path(session).exists())
        self.assertFalse((logs / 'active' / token).exists())
        retained = sorted(path.name for path in logs.glob('*.jsonl'))
        self.assertEqual(len(retained), 10)
        self.assertNotIn('20260101T000000Z-session.old01.jsonl', retained)
        self.assertRegex(retained[-1], r'^\d{8}T\d{6}Z-' + re.escape(token) + r'\.jsonl$')
        self.assertEqual((logs / retained[-1]).stat().st_mode & 0o777, 0o600)
        self.assertEqual((logs / retained[-1]).read_text(), record)
        shown = self.run_wrapper('--hull-netlog', **values)
        self.assertEqual(shown.returncode, 0, shown.stderr)
        self.assertIn('retained log ' + retained[-1], shown.stderr)
        self.assertRegex(shown.stdout, r' acl allowed GET docs.test:443/v2/index.html 200 out=1 in=2 3ms \[0a1b2c3d\]\n$')
        self.assertFalse((logs / 'active' / 'session.stale').exists())
        self.assertEqual(self.run_wrapper('--hull-netlog', '--json', **values).stdout, record)
        self.assertIn('--hull-netlog must be the first argument',
                      self.run_wrapper('-c', 'true', '--hull-netlog', **values).stderr)

    def test_netlog_selects_running_or_retained_sessions_and_follow_stops_at_session_end(self):
        values = self.mirror_values()
        result = self.run_wrapper('--hull-netlog', **values)
        self.assertEqual(result.returncode, 1)
        self.assertIn('fixture-shell: no traffic log exists for this project; only mirror and provider sessions '
                      'record traffic, offline and unrestricted sessions produce none', result.stderr)
        self.assertEqual(self.calls(), [])
        self.assertIn('usage: --hull-netlog', self.run_wrapper('--hull-netlog', '--bogus', **values).stderr)
        help_text = self.run_wrapper('--hull-help').stdout
        self.assertIn('--hull-netlog     show the traffic log of the current project', help_text)
        self.assertIn('details: --hull-netlog help', help_text)
        self.assertIn('[--follow | --denied] [--session <n>] [--json]', self.run_wrapper('--hull-netlog', 'help').stdout)
        first = json.dumps({'time': 1, 'kind': 'mirror', 'id': 'rocky/os', 'method': 'GET', 'host': 'packages.test',
                            'port': 443, 'path': '/first', 'outcome': 'allowed', 'status': 200, 'bytes_out': 1,
                            'bytes_in': 2, 'duration_ms': 3, 'reason': ''}) + '\n'
        result = self.run_wrapper('-c', 'true', FAKE_START_HOOK=str(self.netlog_hook(first)), **values)
        self.assertEqual(result.returncode, 0, result.stderr)
        # While the second session runs, --hull-netlog shows it, not the retained log,
        # and a follower started then stops when the session ends.
        second = first.replace('/first', '/second')
        hook = self.netlog_hook(second)
        follow, shown = self.base / 'follow.out', self.base / 'shown.out'
        hook.write_text(hook.read_text() + f'''
import subprocess
command = [{str(self.wrapper)!r}, '--hull-netlog']
env = {dict(self.env | values)!r}
with open({str(shown)!r}, 'w') as output:
    subprocess.run(command, cwd={str(self.project)!r}, env=env, stdout=output, stderr=output, check=True)
subprocess.Popen(command + ['--follow'], cwd={str(self.project)!r}, env=env, start_new_session=True,
                 stdout=open({str(follow)!r}, 'w'), stderr=subprocess.STDOUT)
import time
time.sleep(1)
''')
        result = self.run_wrapper('-c', 'true', FAKE_START_HOOK=str(hook), **values)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn('running session session.', shown.read_text())
        self.assertIn('packages.test:443/second', shown.read_text())
        self.assertNotIn('/first', shown.read_text())
        deadline = time.monotonic() + 10
        while 'session ended' not in follow.read_text() and time.monotonic() < deadline:
            time.sleep(.1)
        followed = follow.read_text()
        self.assertIn('session ended', followed)
        self.assertIn('packages.test:443/second', followed)
        self.assertIn('/second', self.run_wrapper('--hull-netlog', **values).stdout)
        self.assertIn('/first', self.run_wrapper('--hull-netlog', '--session', '2', **values).stdout)
        result = self.run_wrapper('--hull-netlog', '--session', '3', **values)
        self.assertNotEqual(result.returncode, 0)
        self.assertIn('only 2 retained traffic log(s) exist', result.stderr)

    def test_denied_summary_reads_the_retained_log_without_an_engine(self):
        values = self.mirror_values()
        runtime = self.base / 'egress'
        logs = runtime / 'netlog' / hashlib.sha256(str(self.project.resolve()).encode()).hexdigest()
        logs.mkdir(parents=True, mode=0o700)
        logs.parent.chmod(0o700)
        denied = [{'time': 1796738790 + index, 'session': 's', 'kind': 'connect', 'outcome': 'denied',
                   'host': 'github.com', 'port': 443, 'reason': 'policy-denied'} for index in range(3)]
        retained = logs / '20261220T100000Z-session.Ret41n3d.jsonl'
        retained.write_text(''.join(json.dumps(record) + '\n' for record in denied))
        retained.chmod(0o600)
        result = self.run_wrapper('--hull-netlog', '--denied', **values)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn('retained log ' + retained.name, result.stderr)
        self.assertNotIn('warning', result.stderr)
        self.assertRegex(result.stdout, r'^connect github.com:443 count=3 first=\S+ \S+ last=\S+ \S+ reasons=policy-denied\n'
                                        r'  fixture-shell --hull-acl add --tunnel github.com\n$')
        self.assertEqual(json.loads(self.run_wrapper('--hull-netlog', '--denied', '--json', **values).stdout)['count'], 3)
        self.assertIn('usage: --hull-netlog', self.run_wrapper('--hull-netlog', '--denied', '--follow', **values).stderr)
        self.assertEqual(self.calls(), [])

    def test_traffic_log_retention_failure_keeps_the_exit_status(self):
        values = self.mirror_values()
        # A shared netlog directory is refused without repair, at start and at shutdown.
        (self.base / 'egress' / 'netlog').mkdir(mode=0o755)
        (self.base / 'egress' / 'netlog').chmod(0o755)
        for status in ('0', '7'):
            with self.subTest(status=status):
                result = self.run_wrapper('-c', 'true', FAKE_EXIT=status,
                                          FAKE_START_HOOK=str(self.netlog_hook('{}\n')), **values)
                self.assertEqual(result.returncode, int(status), result.stderr)
                self.assertIn('warning: --hull-netlog cannot follow this session', result.stderr)
                self.assertIn('warning: the session traffic log was not retained', result.stderr)
                session, _ = json.loads((self.base / 'pointers').read_text())
                self.assertFalse(Path(session).exists())
        self.assertEqual((self.base / 'egress' / 'netlog').stat().st_mode & 0o777, 0o755)
        shown = self.run_wrapper('--hull-netlog', **values)
        self.assertNotEqual(shown.returncode, 0)
        self.assertIn('no traffic log exists for this project', shown.stderr)

    def test_interrupted_creation_recovers_only_owned_identity(self):
        for phase in ('before', 'after'):
            with self.subTest(phase=phase):
                self.log.unlink(missing_ok=True)
                Path(str(self.log) + '.creating').unlink(missing_ok=True)
                proc, diagnostics = self.start_waiting_wrapper('.creating', FAKE_CREATE_PAUSE=phase)
                create = self.create()
                cid_file = Path(create[create.index('--cidfile') + 1])
                self.assertEqual(cid_file.parent.stat().st_mode & 0o777, 0o700)
                self.assertEqual(cid_file.exists(), phase == 'after')
                proc.terminate()
                _, stderr = proc.communicate(timeout=25)
                self.assertEqual(proc.returncode, 143, stderr)
                self.assertIn(['rm', '--force', '--time', '0', '--ignore', OWNED_ID], self.calls())
                self.assertFalse(any(c[0] == 'start' for c in self.calls()))
                self.assertEqual(list(diagnostics.iterdir()), [])
                self.assert_no_fake_client()

    def test_interrupted_creation_rejects_foreign_recovery_result(self):
        proc, diagnostics = self.start_waiting_wrapper('.creating', FAKE_CREATE_PAUSE='before',
                                                       FAKE_RECOVERY_ID='b' * 64)
        proc.terminate()
        _, stderr = proc.communicate(timeout=25)
        self.assertEqual(proc.returncode, 143, stderr)
        self.assertIn('could not confirm recovered container ownership', stderr)
        self.assertFalse(any(c[0] in ('rm', 'start') for c in self.calls()))
        self.assertEqual(list(diagnostics.iterdir()), [])
        self.assert_no_fake_client()

    def test_interrupted_creation_recovery_calls_are_bounded(self):
        self.use_timeout_shim()
        for phase, stalled in (('before', 'ps'), ('after', 'inspect')):
            with self.subTest(phase=phase, stalled=stalled):
                self.log.unlink(missing_ok=True)
                for suffix in ('.creating', '.timeout'):
                    Path(str(self.log) + suffix).unlink(missing_ok=True)
                proc, diagnostics = self.start_waiting_wrapper('.creating', FAKE_CREATE_PAUSE=phase,
                                                               FAKE_STALL=stalled)
                started = time.monotonic()
                proc.terminate()
                _, stderr = proc.communicate(timeout=25)
                self.assertEqual(proc.returncode, 143, stderr)
                self.assertLess(time.monotonic() - started, 22)
                self.assertIn('failed or timed out', stderr)
                self.assertIn('creation outcome unresolved', stderr)
                self.assertFalse(any(c[0] in ('rm', 'start') for c in self.calls()))
                self.assertEqual(self.bounds(stalled)[-1], ('1s', '2s'))
                self.assertEqual(list(diagnostics.iterdir()), [])
                self.assert_no_fake_client()

    def test_signal_matrix_is_bounded_in_creation_and_attachment(self):
        # Family B's signal and stall cases (X, A, P), rewritten for the shared
        # 20 s deadline (U9): every signal during creation, and TERM while attached
        # to an application that ignores it, with a stalled removal. The attached
        # path does not depend on the signal's name; test_int_and_hup_forwarding
        # covers INT and HUP while attached.
        self.use_timeout_shim()
        for name, status in (('TERM', 143), ('INT', 130), ('HUP', 129)):
            sig = getattr(signal, 'SIG' + name)
            with self.subTest(signal=name, phase='creation'):
                self.log.unlink(missing_ok=True)
                Path(str(self.log) + '.creating').unlink(missing_ok=True)
                proc, diagnostics = self.start_waiting_wrapper('.creating', FAKE_CREATE_PAUSE='after')
                started = time.monotonic()
                proc.send_signal(sig)
                _, stderr = proc.communicate(timeout=25)
                self.assertEqual(proc.returncode, status, stderr)
                self.assertLess(time.monotonic() - started, 22)
                self.assertIn(['rm', '--force', '--time', '0', '--ignore', OWNED_ID], self.calls())
                self.assertFalse(any(c[0] == 'start' for c in self.calls()))
                self.assertEqual(list(diagnostics.iterdir()), [])
                self.assert_no_fake_client()
        with self.subTest(signal='TERM', phase='attached'):
            self.log.unlink(missing_ok=True)
            for suffix in ('.started', '.pid', '.container', '.timeout'):
                Path(str(self.log) + suffix).unlink(missing_ok=True)
            proc, diagnostics = self.start_waiting_wrapper(FAKE_WAIT='1', FAKE_IGNORE_SIGNALS='1',
                                                           FAKE_STALL='rm')
            started = time.monotonic()
            proc.send_signal(signal.SIGTERM)
            _, stderr = proc.communicate(timeout=25)
            self.assertEqual(proc.returncode, 143, stderr)
            self.assertLess(time.monotonic() - started, 22)
            self.assertIn(['kill', '--signal', 'TERM', OWNED_ID], self.calls())
            self.assertIn('cleanup rm failed or timed out', stderr)
            self.assertEqual(self.bounds('rm'), [('1s', '2s')])
            self.assertEqual(list(diagnostics.iterdir()), [])
            self.assert_no_fake_client()

    def test_collision_reconciliation_can_be_interrupted(self):
        proc, diagnostics = self.start_waiting_wrapper('.stalled-inspect', FAKE_COLLISION='1',
                                                       FAKE_STALL='inspect')
        proc.terminate()
        _, stderr = proc.communicate(timeout=25)
        self.assertEqual(proc.returncode, 143, stderr)
        self.assertFalse(any(c[0] in ('rm', 'start') for c in self.calls()))
        self.assertEqual(list(diagnostics.iterdir()), [])
        with self.assertRaises(ProcessLookupError):
            os.kill(int(Path(str(self.log) + '.stalled-inspect').read_text()), 0)

    def test_failed_signal_delivery_still_removes_owned_container(self):
        proc, diagnostics = self.start_waiting_wrapper(FAKE_WAIT='1', FAKE_IGNORE_SIGNALS='1',
                                                       FAKE_FAIL='kill')
        proc.terminate()
        _, stderr = proc.communicate(timeout=25)
        self.assertEqual(proc.returncode, 143, stderr)
        self.assertIn('cleanup kill failed or timed out', stderr)
        self.assertIn(['rm', '--force', '--time', '0', '--ignore', OWNED_ID], self.calls())
        self.assertEqual(list(diagnostics.iterdir()), [])
        self.assert_no_fake_client()

    def test_stalled_read_only_query_is_bounded(self):
        self.use_timeout_shim()
        started = time.monotonic()
        result = self.run_wrapper(FAKE_STALL='info')
        self.assertLess(time.monotonic() - started, 20)
        self.assertEqual(result.returncode, 1)
        self.assertIn('cannot query Podman', result.stderr)
        self.assertFalse(any(c[0] in ('image', 'build', 'create') for c in self.calls()))
        # The stalled query ran under the read-only query bound: 10 s, then KILL after 1 s.
        self.assertEqual(self.bounds('info'), [('1s', '10s')])

    def test_creation_records_are_validated(self):
        result = self.run_wrapper(FAKE_CID_CONTENT='b' * 64 + '\\n')
        self.assertEqual(result.returncode, 1)
        self.assertIn('inconsistent creation IDs', result.stderr)
        self.assertFalse(any(c[0] == 'start' for c in self.calls()))
        for content in ('a' * 64 + '\\x00', 'a' * 64 + '\\n' + 'a' * 64, 'not-an-id'):
            with self.subTest(content=content):
                self.log.unlink(missing_ok=True)
                result = self.run_wrapper(FAKE_CID_CONTENT=content, FAKE_CREATED_STATUS='19')
                self.assertEqual(result.returncode, 19)
                self.assertIn('invalid container ID in the private creation record', result.stderr)
                self.assertFalse(any(c[0] == 'rm' for c in self.calls()))

    def test_healthy_build_and_session_outlive_shutdown_budget(self):
        # build, create and start never run under timeout(1), and a session longer
        # than the 20 s shutdown budget is not cut short.
        self.use_timeout_shim()
        started = time.monotonic()
        result = subprocess.run([str(WRAPPER), '--hull-build', '-c', 'true'], cwd=self.project,
                                env=self.env | {'FAKE_START_DELAY': '21'},
                                input='healthy input', text=True, capture_output=True, timeout=55)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertGreater(time.monotonic() - started, 21)
        self.assertIn('stdin:healthy input', result.stdout)
        self.assertTrue(any(c[0] == 'build' for c in self.calls()))
        self.assertIn('info', self.bounded())
        self.assertFalse(self.bounded() & {'build', 'create', 'start'}, self.bounded())

    def test_create_failure_preserved_without_cleanup_of_other_containers(self):
        # The name is absent after the failure, so it is created once more; the
        # second failure is reported once, with its status.
        result = self.run_wrapper(FAKE_CREATE_FAILURE='1')
        self.assertEqual(result.returncode, 125)
        self.assertEqual(result.stderr.count('create failed'), 1)
        self.assertEqual(len([c for c in self.calls() if c[0] == 'create']), 2)
        self.assertFalse(any(c[0] in ('rm', 'start') for c in self.calls()))

    def test_term_forwarding(self):
        proc = subprocess.Popen([str(WRAPPER)], cwd=self.project, env=self.env | {'FAKE_WAIT': '1'},
                                stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
        import time
        # The launcher installs its traps before it starts the container, so TERM
        # must wait for the fake start; a slow engine host can take seconds.
        deadline = time.monotonic() + 15
        while not Path(str(self.log) + '.started').exists():
            self.assertLess(time.monotonic(), deadline, 'the fake engine never started the session container')
            time.sleep(0.02)
        proc.terminate()
        proc.communicate(timeout=25)
        self.assertEqual(proc.returncode, 143)
        self.assertTrue(any(c[:3] == ['kill', '--signal', 'TERM'] for c in self.calls()))

    def test_int_and_hup_forwarding(self):
        import signal
        import time
        for name, status in (('INT', 130), ('HUP', 129)):
            self.log.unlink(missing_ok=True)
            Path(str(self.log) + '.started').unlink(missing_ok=True)
            proc = subprocess.Popen([str(WRAPPER)], cwd=self.project, env=self.env | {'FAKE_WAIT': '1'},
                                    stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
            try:
                self.wait_marker(proc, '.started')
                proc.send_signal(getattr(signal, 'SIG' + name))
                proc.communicate(timeout=25)
                self.assertEqual(proc.returncode, status)
                self.assertTrue(any(c[:3] == ['kill', '--signal', name] for c in self.calls()))
                self.assertIn(['rm', '--force', '--time', '0', '--ignore', OWNED_ID], self.calls())
                # Only the wrapper forwards the signal; the attached client does not proxy it.
                self.assertIn('--sig-proxy=false', next(c for c in self.calls() if c[0] == 'start'))
                scratch_root = Path(self.env.get('XDG_STATE_HOME', str(self.base / 'host-home/.local/state'))) / 'hull/scratch'
                self.assertEqual(list(scratch_root.iterdir()), [])
            finally:
                if proc.poll() is None:
                    proc.kill()
                    proc.communicate()



from sandbox_profile import AGENT_FIXTURE  # noqa: E402

sys.path.insert(0, str(ROOT / 'network'))
import agent_profile  # noqa: E402
sys.path.pop(0)
AGENT_PROFILE = agent_profile.load(AGENT_FIXTURE / 'profile.json')

# A second fixture root whose agent part defines every hook and declares
# authentication methods: the agent-only paths of the core.
AGENT_ROOT = fixture_root(AGENT_FIXTURE)
atexit.register(shutil.rmtree, AGENT_ROOT, True)
AGENT_WRAPPER = AGENT_ROOT / AGENT_PROFILE.wrapper


class AgentProfileSettingsTests(unittest.TestCase):
    """Phases 1-2 with the fixture agent part (docs/launcher-contract.md)."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(prefix='hull-agent-', dir=os.environ.get('HULL_TEST_TMPDIR'))
        self.addCleanup(self.tmp.cleanup)
        self.base = Path(self.tmp.name)
        self.bin = self.base / 'bin'
        self.bin.mkdir()
        (self.bin / 'podman').write_text(FAKE)
        (self.bin / 'podman').chmod(0o755)
        self.project = self.base / 'project'
        self.project.mkdir()
        self.log = self.base / 'calls.jsonl'
        self.hooks = self.base / 'hooks.log'
        # Without the session engine, as in LauncherCase (always-start-session-engine, design D8).
        self.env = {'PATH': str(self.bin) + ':' + os.environ['PATH'], 'HOME': str(self.base / 'home'),
                    'FAKE_LOG': str(self.log), 'FIXTURE_HOOK_LOG': str(self.hooks), 'FAKE_LABEL_HASH': BUILD_HASH,
                    'FIXTURE_SHELL_ENGINE': '0', 'FIXTURE_AGENT_ENGINE': '0'}
        base_fs = subprocess.run(['findmnt', '-n', '-o', 'FSTYPE', '-T', str(self.base)],
                                 capture_output=True, text=True).stdout.strip()
        if base_fs in ('virtiofs', 'drvfs', '9p', 'vboxsf', 'fuse.osxfs'):
            self._guest_tmp = tempfile.TemporaryDirectory(prefix='hull-agent-guest-')
            self.addCleanup(self._guest_tmp.cleanup)
            self.env['XDG_CACHE_HOME'] = str(Path(self._guest_tmp.name) / 'cache')
            self.env['XDG_STATE_HOME'] = str(Path(self._guest_tmp.name) / 'state')

    def run_agent(self, *args, wrapper=AGENT_WRAPPER, cwd=None, **env):
        return subprocess.run([str(wrapper), *args], cwd=cwd or self.project, env=self.env | env, input='',
                              text=True, capture_output=True, timeout=30)

    def engine_calls(self):
        return self.log.read_text().splitlines() if self.log.exists() else []

    def hook_calls(self):
        return [line.split('\t') for line in self.hooks.read_text().splitlines()] if self.hooks.exists() else []

    def test_agent_profile_defaults_to_provider_and_needs_setup(self):
        # U1: an agent wrapper exists to use its provider; without saved settings it needs setup.
        for value in (None, ''):
            with self.subTest(value=value):
                env = {} if value is None else {'FIXTURE_AGENT_NETWORK': value}
                result = self.run_agent(**env)
                self.assertEqual(result.returncode, 1)
                self.assertIn('setup required: provider sessions', result.stderr)
                self.assertIn('--hull-setup', result.stderr)
                self.assertEqual(self.engine_calls(), [])

    def test_provider_setup_guidance_from_the_windows_entry(self):
        # Both refusals name the Windows step: without an installation, and with
        # one but without the provider settings setup saves.
        install = self.base / 'install'
        shutil.copytree(AGENT_ROOT, install)
        (install / 'network/bin').mkdir(exist_ok=True)
        (install / 'network/bin/guard.sha256').write_text('0' * 64 + '  guard\n')
        step = 'run ' + AGENT_PROFILE.name + '.ps1 --hull-setup from Windows'
        cases = (
            (AGENT_WRAPPER, 'provider sessions need a protected installation; ' + step +
                ', or set ' + AGENT_PROFILE.env_prefix + '_NETWORK=unrestricted'),
            (install / AGENT_PROFILE.wrapper, 'provider sessions, the default for ' + AGENT_PROFILE.display_name +
                ', need the settings setup saves; ' + step + '\n'),
        )
        for wrapper, message in cases:
            with self.subTest(wrapper=wrapper):
                result = self.run_agent(wrapper=wrapper, WRAPPER_WINDOWS_ENTRY='/mnt/c/Work')
                self.assertEqual(result.returncode, 1)
                self.assertIn('setup required: ' + message, result.stderr)
                self.assertNotIn(str(wrapper), result.stderr)
                self.assertNotIn('managed launcher', result.stderr)
                result = self.run_agent(wrapper=wrapper)
                self.assertIn('--hull-setup and use the managed launcher', result.stderr)
                self.assertNotIn('.ps1', result.stderr)
        self.assertEqual(self.engine_calls(), [])

    def test_shell_profile_defaults_to_offline(self):
        result = self.run_agent(wrapper=WRAPPER)
        self.assertEqual(result.returncode, 1)
        self.assertIn('setup required: offline sessions', result.stderr)
        self.assertEqual(self.engine_calls(), [])

    def test_explicit_provider_mode_names_missing_settings(self):
        result = self.run_agent(FIXTURE_AGENT_NETWORK='provider')
        self.assertEqual(result.returncode, 1)
        self.assertIn('setup required: provider sessions', result.stderr)
        install = self.base / 'install'
        shutil.copytree(AGENT_ROOT, install)
        (install / 'network/bin').mkdir(exist_ok=True)
        (install / 'network/bin/guard.sha256').write_text('0' * 64 + '  guard\n')
        result = self.run_agent(wrapper=install / AGENT_PROFILE.wrapper, FIXTURE_AGENT_NETWORK='provider')
        self.assertEqual(result.returncode, 1)
        self.assertIn('provider mode requires FIXTURE_AGENT_NETWORK_PROFILE and FIXTURE_AGENT_NETWORK_POLICY',
                      result.stderr)
        self.assertEqual(self.engine_calls(), [])

    def test_mode_values_follow_the_profile(self):
        result = self.run_agent(FIXTURE_AGENT_NETWORK='direct')
        self.assertIn('must be offline, mirror, provider, or unrestricted', result.stderr)
        result = self.run_agent(wrapper=WRAPPER, FIXTURE_SHELL_NETWORK='provider')
        self.assertIn('the profile declares no authentication method', result.stderr)

    def test_help_composes_profile_provider_and_agent_parts(self):
        # Only bash itself: help needs no other host tool.
        (self.bin / 'bash').symlink_to(shutil.which('bash'))
        result = self.run_agent('--hull-help', PATH=str(self.bin))
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn('Usage: ' + AGENT_PROFILE.wrapper, result.stdout)
        self.assertIn('provider (default when unset or empty)', result.stdout)
        self.assertIn('fixture-account: api.provider.test, login.provider.test', result.stdout)
        self.assertIn('fixture-api: api.provider.test', result.stdout)
        self.assertIn('remote inference', result.stdout)
        self.assertIn('Offline and mirror modes cannot reach a hosted model', result.stdout)
        self.assertIn('FIXTURE_AGENT_EXTRA', result.stdout)
        self.assertLess(result.stdout.index('FIXTURE_AGENT_READONLY_STATE'), result.stdout.index('FIXTURE_AGENT_EXTRA'))
        shell = self.run_agent('--hull-help', wrapper=WRAPPER, PATH=str(self.bin))
        self.assertIn('provider is unavailable', shell.stdout)
        self.assertNotIn('Allowed hosts', shell.stdout)
        self.assertEqual(self.engine_calls(), [])

    def test_settings_are_validated_before_any_engine_call(self):
        cases = (
            ({'FIXTURE_AGENT_ENV_VARS': 'GOOD 1BAD'}, 'FIXTURE_AGENT_ENV_VARS contains an invalid variable name: 1BAD'),
            ({'FIXTURE_AGENT_READONLY_STATE': 'maybe'}, 'FIXTURE_AGENT_READONLY_STATE must be 0, 1, true'),
            ({'FIXTURE_AGENT_YOLO': 'perhaps'}, 'FIXTURE_AGENT_YOLO must be 0, 1, true'),
            ({'FIXTURE_AGENT_IMAGE': 'localhost/agent latest'}, 'must not contain whitespace or control characters'),
            ({'FIXTURE_CONFIG_DIR': 'relative/config'}, 'FIXTURE_CONFIG_DIR must be an absolute path'),
            ({'FIXTURE_CONFIG_DIR': '/with:colon'}, 'FIXTURE_CONFIG_DIR must be an absolute path'),
        )
        for env, message in cases:
            with self.subTest(env=env):
                self.log.unlink(missing_ok=True)
                result = self.run_agent(FIXTURE_AGENT_NETWORK='unrestricted', **env)
                self.assertEqual(result.returncode, 1, result.stderr)
                self.assertIn(message, result.stderr)
                self.assertEqual(self.engine_calls(), [])
        self.log.unlink(missing_ok=True)
        result = self.run_agent(FIXTURE_AGENT_NETWORK='unrestricted',
                                FIXTURE_AGENT_ENV_VARS='GH_TOKEN\tOTHER\n THIRD', FIXTURE_AGENT_READONLY_STATE='yes',
                                FIXTURE_HOOK_FAIL='agent_validate')
        self.assertIn('hook agent_validate failed', result.stderr)

    def test_agent_validate_runs_after_settings_with_the_mode(self):
        result = self.run_agent(FIXTURE_AGENT_NETWORK='unrestricted', FIXTURE_HOOK_FAIL='agent_validate')
        self.assertEqual(result.returncode, 1)
        self.assertIn('hook agent_validate failed', result.stderr)
        self.assertEqual(self.engine_calls(), [])
        calls = self.hook_calls()
        self.assertEqual([call[0] for call in calls], ['agent_validate'])
        self.assertEqual(calls[0][1], 'unrestricted')
        self.assertEqual(calls[0][2:], ['token=unset', 'container=unset'])


    def session_create(self, result):
        self.assertEqual(result.returncode, 0, result.stderr)
        calls = [json.loads(line) for line in self.engine_calls()]
        return next(c for c in calls if c[0] == 'create')

    def test_agent_mounts_are_validated_and_applied(self):
        source = self.base / 'agents'
        source.mkdir()
        create = self.session_create(self.run_agent(
            FIXTURE_AGENT_NETWORK='unrestricted',
            FIXTURE_HOOK_MOUNTS=f'ro:{source}:/fixture-home/.custom-ro tmpfs:/fixture-home/.custom-tmp:64M'))
        self.assertIn(f'{source}:/fixture-home/.custom-ro:ro', create)
        self.assertIn('/fixture-home/.custom-tmp:rw,noexec,nosuid,nodev,mode=0700,U,size=64M', create)
        refused = (f'rw:{source}:/fixture-home/.custom-ro', f'ro:{source}:/tmp', f'ro:{source}:/tmp/sub',
                   f'ro:{source}:/hull-cache', f'ro:{source}:/hull-cache/sub',
                   f'ro:{source}:/hull-scratch', f'ro:{source}:/hull-scratch/sub',
                   f'ro:{source}:/fixture-home/.agents', f'ro:{source}:/fixture-home/.agents/sub',
                   f'ro:{source}:/fixture-home', f'ro:{source}:/',
                   f'ro:{self.base}/missing:/fixture-home/.missing', 'tmpfs:/fixture-home/.custom-tmp:64M,exec',
                   f'ro:{source}:relative', f'ro:{source}:/fixture-home/../etc',
                   f'ro:{source}:/fixture-home/.a ro:{source}:/fixture-home/.a')
        for spec in refused:
            with self.subTest(spec=spec):
                self.log.unlink(missing_ok=True)
                result = self.run_agent(FIXTURE_AGENT_NETWORK='unrestricted', FIXTURE_HOOK_MOUNTS=spec)
                self.assertEqual(result.returncode, 1, result.stderr)
                self.assertIn('hook agent_mounts returned', result.stderr)
                self.assertNotIn('create', [json.loads(line)[0] for line in self.engine_calls()])
        # Isolated mode also protects the core /fixture-home/.cache and /fixture-home/.npm overlays.
        isolated = self.base / 'isolated-hook'
        for target in ('/fixture-home/.cache', '/fixture-home/.npm'):
            with self.subTest(isolated_target=target):
                self.log.unlink(missing_ok=True)
                result = self.run_agent(FIXTURE_AGENT_NETWORK='unrestricted',
                                        FIXTURE_AGENT_STATE_DIR=str(isolated),
                                        FIXTURE_HOOK_MOUNTS=f'ro:{source}:{target}')
                self.assertEqual(result.returncode, 1, result.stderr)
                self.assertIn('hook agent_mounts returned', result.stderr)
                self.assertNotIn('create', [json.loads(line)[0] for line in self.engine_calls()])

    def test_toolchain_state_conflicts_with_an_optional_hook_mount(self):
        library = self.base / 'home/.local/share/hull-toolchains'
        library.mkdir(parents=True)
        os.chmod(library, 0o700)
        write_state_library(library, [('tool', '2', ['.local/share/tool/data'])])
        home = '/' + AGENT_PROFILE.home.strip('/')
        # Without the optional mount, the launch goes ahead and mounts the state.
        create = self.session_create(self.run_agent(FIXTURE_AGENT_NETWORK='unrestricted'))
        self.assertIn(f'{home}/.local/share/tool/data:rw', ' '.join(create))
        self.log.unlink()
        result = self.run_agent(FIXTURE_AGENT_NETWORK='unrestricted',
                                FIXTURE_HOOK_MOUNTS=f'tmpfs:{home}/.local/share/tool:64M')
        self.assertEqual(result.returncode, 1, result.stderr)
        self.assertIn('toolchain tool 2 (recipe: ' + str(library / 'tool/toolchain.json') + ') declares state '
                      '.local/share/tool/data', result.stderr)
        self.assertIn(f'it overlaps {home}/.local/share/tool, a mount that {AGENT_PROFILE.name} adds for this launch '
                      '(agent_mounts)', result.stderr)
        self.assertNotIn('Traceback', result.stderr)
        self.assertNotIn('create', [json.loads(line)[0] for line in self.engine_calls()])

    def test_profile_may_allow_executable_temporary_storage(self):
        create = self.session_create(self.run_agent(FIXTURE_AGENT_NETWORK='unrestricted'))
        mounts = [create[i + 1] for i, arg in enumerate(create) if arg == '--tmpfs']
        self.assertIn('/tmp:rw,nosuid,nodev,exec,size=128m,mode=1777', mounts)
        self.assertIn('/var/tmp:rw,nosuid,nodev,noexec,size=64m,mode=1777', mounts)
        self.assertIn('/run:rw,nosuid,nodev,noexec,size=32m', mounts)
        volumes = [create[i + 1] for i, arg in enumerate(create) if arg == '--volume']
        self.assertTrue(any(v.endswith('/home:/fixture-home:rw,nosuid,nodev') for v in volumes), volumes)
        self.assertTrue(any(v.endswith(':/hull-cache:rw,nosuid,nodev,noexec') for v in volumes), volumes)
        self.assertTrue(any(v.endswith(':/hull-scratch:rw,nosuid,nodev') for v in volumes), volumes)


    def environment_of(self, create):
        return [create[i + 1] for i, arg in enumerate(create) if arg == '--env']

    def test_unrestricted_environment_order_forwarding_and_hooks(self):
        # M6, U10, U11, U13: order, forwarding, reserved names and approval bypass.
        host = {'TERM': 'xterm', 'LANG': 'C.UTF-8', 'HTTPS_PROXY': 'http://proxy.test:3128', 'EDITOR': 'vim',
                'FIXTURE_API_KEY': 'host-key', 'FIXTURE_FORWARDED': 'agent-value', 'GH_TOKEN': 'token',
                'FIXTURE_AGENT_YOLO': '1', 'FIXTURE_AGENT_ENV_VARS': 'GH_TOKEN HOME FIXTURE_FIXED EMPTY_VALUE'}
        result = self.run_agent('--first', FIXTURE_AGENT_NETWORK='unrestricted', EMPTY_VALUE='', **host)
        create = self.session_create(result)
        env = self.environment_of(create)
        for name in ('TERM', 'LANG', 'HTTPS_PROXY', 'FIXTURE_FORWARDED', 'GH_TOKEN'):
            self.assertIn(name, env)
        self.assertNotIn('FIXTURE_API_KEY', env)
        self.assertNotIn('EMPTY_VALUE', env)
        self.assertIn('EDITOR=nano', env)
        self.assertIn('FIXTURE_FIXED=1', env)
        for skipped in ('HOME', 'FIXTURE_FIXED'):
            self.assertIn(f'FIXTURE_AGENT_ENV_VARS: skipping {skipped}', result.stderr)
        order = [env.index(name) for name in ('TERM', 'FIXTURE_FORWARDED', 'GH_TOKEN', 'FIXTURE_BYPASS=1',
                                              'HOME=/fixture-home', 'FIXTURE_ALWAYS=1')]
        self.assertEqual(order, sorted(order))
        self.assertNotIn('FIXTURE_TELEMETRY=0', env)
        self.assertNotIn('FIXTURE_PROVIDER_ONLY=1', env)
        unsets = [create[i + 1] for i, arg in enumerate(create) if arg == '--unsetenv']
        self.assertEqual(unsets, ['DBUS_SESSION_BUS_ADDRESS', 'CONTAINER_CONNECTION', 'CONTAINER_HOST', 'DOCKER_HOST'])
        self.assertIn('--init', create)
        self.assertNotIn('--entrypoint', create)
        self.assertEqual(create[-4:], ['--fixture-mode', 'unrestricted', '--fixture-bypass', '--first'])

    def test_shell_mode_skips_the_agent_arguments_and_bypass(self):
        create = self.session_create(self.run_agent('--hull-shell', '-c', 'true',
                                                    FIXTURE_AGENT_NETWORK='unrestricted', FIXTURE_AGENT_YOLO='1'))
        self.assertEqual(create[create.index('--entrypoint') + 1], '/bin/bash')
        self.assertEqual(create[-2:], ['-c', 'true'])
        self.assertNotIn('FIXTURE_BYPASS=1', self.environment_of(create))
        calls = [call[0] for call in self.hook_calls()]
        self.assertNotIn('agent_approval_bypass', calls)
        self.assertNotIn('agent_command_args', calls)

    def test_process_rlimit_step_wraps_the_agent_program_and_the_proxy(self):
        # set-process-limits-inside-containers, design D2: in unrestricted agent mode the
        # profile's agent program replaces the image entrypoint behind the step.
        step = ['-c', '{ ulimit -u 1024 2>/dev/null || ulimit -p 1024; } && exec "$0" "$@"']
        result = self.run_agent('--first', FIXTURE_AGENT_NETWORK='unrestricted', FAKE_CONTROLLERS='[cpu memory]')
        create = self.session_create(result)
        self.assertEqual(create[create.index('--entrypoint') + 1], '/bin/sh')
        image = next(i for i, a in enumerate(create) if a.startswith('CONTAINER_NAME=')) + 1
        self.assertEqual(create[image + 1:], [*step, '/usr/local/bin/fixture', '--fixture-mode', 'unrestricted',
                                              '--first'])
        # Provider mode: the agent's guard and the proxy program both run behind the step.
        wrapper = synthetic_install(self.base, AGENT_ROOT, AGENT_PROFILE.wrapper)
        policy = wrapper.parent / 'agent/policies/default.json'
        policy.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(AGENT_ROOT / 'agent/policies/default.json', policy)
        runtime = self.base / 'runtime'
        runtime.mkdir(mode=0o700)
        self.log.unlink(missing_ok=True)
        result = self.run_agent('--first', wrapper=wrapper, FIXTURE_AGENT_NETWORK='provider',
                                FIXTURE_AGENT_NETWORK_PROFILE='fixture-api', FIXTURE_AGENT_NETWORK_POLICY=str(policy),
                                FIXTURE_AGENT_NETWORK_RUNTIME_DIR=str(runtime), FIXTURE_AGENT_EGRESS_IMAGE='sha256:' + 'e' * 64,
                                FIXTURE_API_KEY='key', FAKE_NETWORK='1', FAKE_INFO='true linux true',
                                CONTAINER_HOST='unix:///run/service.sock', FAKE_CONTROLLERS='[cpu memory]',
                                FAKE_PROXY_CONFIG='{"PidsLimit":-1,"Memory":268435456}',
                                FAKE_PROXY_EFFECTIVE='{"pids":null,"memory":268435456,"capabilities":[0,0,0,0,0],'
                                                     '"no_new_privs":1,"seccomp":2,"nproc":[128,128]}')
        self.assertEqual(result.returncode, 0, result.stderr)
        calls = [json.loads(line) for line in self.engine_calls()]
        proxy = next(c for c in calls if c[0] == 'create' and any('.egress=' in a for a in c))
        agent = next(c for c in calls if c[0] == 'create' and not any('.egress=' in a for a in c))
        self.assertNotIn('--ulimit', proxy + agent)
        self.assertEqual(proxy[proxy.index('--entrypoint') + 1], '/bin/sh')
        self.assertEqual(proxy[proxy.index('sha256:' + 'e' * 64) + 1:],
                         ['-c', '{ ulimit -u 128 2>/dev/null || ulimit -p 128; } && exec "$0" "$@"', 'python3',
                          '/opt/hull-egress/proxy.py'])
        image = next(i for i, a in enumerate(agent) if a.startswith('CONTAINER_NAME=')) + 1
        self.assertEqual(agent[image + 1:image + 5], [*step, '/opt/hull-egress/guard', '--provider'])

    def test_agent_environment_cannot_set_core_names(self):
        for entries in ('HOME=/elsewhere', 'CONTAINER_NAME=x', 'HULL_CACHE_DIR=/elsewhere',
                        'HULL_SCRATCH_DIR=/elsewhere', 'bad-name=1'):
            with self.subTest(entries=entries):
                self.log.unlink(missing_ok=True)
                result = self.run_agent(FIXTURE_AGENT_NETWORK='unrestricted', FIXTURE_HOOK_ENV=entries)
                self.assertEqual(result.returncode, 1)
                self.assertIn('hook agent_environment returned', result.stderr)
        # ENV_VARS also skips HULL_CACHE_DIR and HULL_SCRATCH_DIR.
        self.log.unlink(missing_ok=True)
        result = self.run_agent(FIXTURE_AGENT_NETWORK='unrestricted',
                                FIXTURE_AGENT_ENV_VARS='HULL_CACHE_DIR HULL_SCRATCH_DIR',
                                HULL_CACHE_DIR='/host/cache', HULL_SCRATCH_DIR='/host/scratch')
        create = self.session_create(result)
        env = self.environment_of(create)
        self.assertIn('HULL_CACHE_DIR=/hull-cache', env)
        self.assertIn('HULL_SCRATCH_DIR=/hull-scratch', env)
        self.assertIn('FIXTURE_AGENT_ENV_VARS: skipping HULL_CACHE_DIR', result.stderr)
        self.assertIn('FIXTURE_AGENT_ENV_VARS: skipping HULL_SCRATCH_DIR', result.stderr)

    def test_centralized_agents_dir_opt_in_and_early_validation(self):
        home = Path(self.env['HOME'])
        home_agents = home / '.agents'
        # Unset or any value other than exact '1' leaves .agents unmounted even when missing.
        for value in (None, '', '0', 'true', 'yes', '2'):
            with self.subTest(value=value):
                self.log.unlink(missing_ok=True)
                extra = {} if value is None else {'FIXTURE_AGENT_AGENTS_DIR': value}
                create = self.session_create(self.run_agent(FIXTURE_AGENT_NETWORK='unrestricted', **extra))
                volumes = [create[i + 1] for i, a in enumerate(create) if a == '--volume']
                self.assertFalse([v for v in volumes if ':/fixture-home/.agents:' in v], volumes)
        # Missing ~/.agents with exact 1 stops BEFORE any engine query and never creates the directory.
        self.log.unlink(missing_ok=True)
        result = self.run_agent(FIXTURE_AGENT_NETWORK='unrestricted', FIXTURE_AGENT_AGENTS_DIR='1')
        self.assertEqual(result.returncode, 1)
        self.assertIn('FIXTURE_AGENT_AGENTS_DIR', result.stderr)
        self.assertIn(str(home_agents), result.stderr)
        self.assertFalse(home_agents.exists())
        self.assertEqual(self.engine_calls(), [])
        # Existing ~/.agents mounts read-only at /fixture-home/.agents.
        home_agents.mkdir(parents=True, mode=0o700)
        create = self.session_create(self.run_agent(FIXTURE_AGENT_NETWORK='unrestricted',
                                                    FIXTURE_AGENT_AGENTS_DIR='1'))
        volumes = [create[i + 1] for i, a in enumerate(create) if a == '--volume']
        self.assertIn(f'{home_agents.resolve()}:/fixture-home/.agents:ro,nosuid,nodev', volumes)
        # With WRAPPER_HOST_SANDBOX_DIR, resolves <host_root>/shared/.agents and rejects symlinks under drvfs.
        host_root = self.base / 'host-sandbox'
        (host_root / 'shared').mkdir(parents=True, mode=0o700)
        self.log.unlink(missing_ok=True)
        result = self.run_agent(FIXTURE_AGENT_NETWORK='unrestricted', FIXTURE_AGENT_AGENTS_DIR='1',
                                WRAPPER_HOST_SANDBOX_DIR=str(host_root))
        self.assertEqual(result.returncode, 1)
        self.assertIn(str(host_root / 'shared/.agents'), result.stderr)
        self.assertEqual(self.engine_calls(), [])
        # Symlink under WRAPPER_HOST_SANDBOX_DRVFS=1 fails before engine.
        outside = self.base / 'outside-agents'
        outside.mkdir(mode=0o700)
        (host_root / 'shared/.agents').symlink_to(outside)
        self.log.unlink(missing_ok=True)
        result = self.run_agent(FIXTURE_AGENT_NETWORK='unrestricted', FIXTURE_AGENT_AGENTS_DIR='1',
                                WRAPPER_HOST_SANDBOX_DIR=str(host_root), WRAPPER_HOST_SANDBOX_DRVFS='1')
        self.assertEqual(result.returncode, 1)
        self.assertIn('symbolic link', result.stderr)
        self.assertEqual(self.engine_calls(), [])
        (host_root / 'shared/.agents').unlink()
        (host_root / 'shared/.agents').mkdir(mode=0o700)
        create = self.session_create(self.run_agent(FIXTURE_AGENT_NETWORK='unrestricted',
                                                    FIXTURE_AGENT_AGENTS_DIR='1',
                                                    WRAPPER_HOST_SANDBOX_DIR=str(host_root)))
        volumes = [create[i + 1] for i, a in enumerate(create) if a == '--volume']
        self.assertIn(f'{(host_root / "shared/.agents").resolve()}:/fixture-home/.agents:ro,nosuid,nodev', volumes)

    def test_profile_cache_dirs_scratch_dirs_depth_order_readonly_skip_and_selinux(self):
        # Build a disposable wrapper copy whose agent/launcher.sh declares nested
        # shared_dirs, cache_dirs (exec + noexec), and scratch_dirs.
        custom = self.base / 'custom-agent'
        shutil.copytree(AGENT_ROOT, custom)
        part = custom / 'agent/launcher.sh'
        text = part.read_text()
        text = text.replace('AGENT_SHARED_DIRS=(.config/fixture-shared)',
                            "AGENT_SHARED_DIRS=('.local/share/fixture')")
        text = text.replace('AGENT_CACHE_DIRS=()',
                            "AGENT_CACHE_DIRS=('.cache/fixture:exec' '.local/share/runtime:noexec')")
        text = text.replace('AGENT_SCRATCH_DIRS=()',
                            "AGENT_SCRATCH_DIRS=('.local/share/fixture/log')")
        part.write_text(text)
        wrapper = custom / AGENT_PROFILE.wrapper

        # 1) Isolated mode: verify ascending depth order (/fixture-home < /.cache < /.cache/fixture),
        #    exec vs noexec options, scratch-backed scratch_dirs, and hook refusal over profile dirs.
        isolated = self.base / 'iso-profile'
        result = self.run_agent(wrapper=wrapper, FIXTURE_AGENT_NETWORK='unrestricted',
                                FIXTURE_AGENT_STATE_DIR=str(isolated))
        create = self.session_create(result)
        volumes = [create[i + 1] for i, a in enumerate(create) if a == '--volume']
        targets = [v.split(':')[1] for v in volumes]
        self.assertLess(targets.index('/fixture-home'), targets.index('/fixture-home/.cache'))
        self.assertLess(targets.index('/fixture-home/.cache'), targets.index('/fixture-home/.cache/fixture'))
        self.assertLess(targets.index('/fixture-home'), targets.index('/fixture-home/.local/share/runtime'))
        self.assertLess(targets.index('/fixture-home'), targets.index('/fixture-home/.local/share/fixture/log'))
        by_target = {v.split(':')[1]: v for v in volumes}
        self.assertEqual(by_target['/fixture-home/.cache'].split(':')[2], 'rw,nosuid,nodev,noexec')
        self.assertEqual(by_target['/fixture-home/.cache/fixture'].split(':')[2], 'rw,nosuid,nodev')
        self.assertEqual(by_target['/fixture-home/.local/share/runtime'].split(':')[2], 'rw,nosuid,nodev,noexec')
        self.assertEqual(by_target['/fixture-home/.local/share/fixture/log'].split(':')[2], 'rw,nosuid,nodev,noexec')
        self.assertIn('/scratch/session.', by_target['/fixture-home/.local/share/fixture/log'].split(':')[0])
        self.assertIn('/projects/', by_target['/fixture-home/.cache/fixture'].split(':')[0])

        # Hook cannot collide with declared cache_dirs or scratch_dirs destinations.
        src = self.base / 'hook-src'
        src.mkdir()
        for bad_target in ('/fixture-home/.cache/fixture', '/fixture-home/.cache/fixture/sub',
                           '/fixture-home/.local/share/fixture/log'):
            with self.subTest(bad_target=bad_target):
                self.log.unlink(missing_ok=True)
                res = self.run_agent(wrapper=wrapper, FIXTURE_AGENT_NETWORK='unrestricted',
                                     FIXTURE_HOOK_MOUNTS=f'ro:{src}:{bad_target}')
                self.assertEqual(res.returncode, 1)
                self.assertIn('hook agent_mounts returned', res.stderr)

        # 2) Shared mode: parent shared_dir precedes nested scratch_dir, and different projects
        #    receive distinct cache_dirs backing directories.
        self.log.unlink(missing_ok=True)
        create_a = self.session_create(self.run_agent(wrapper=wrapper, FIXTURE_AGENT_NETWORK='unrestricted'))
        vols_a = [create_a[i + 1] for i, a in enumerate(create_a) if a == '--volume']
        targs_a = [v.split(':')[1] for v in vols_a]
        self.assertLess(targs_a.index('/fixture-home/.local/share/fixture'),
                        targs_a.index('/fixture-home/.local/share/fixture/log'))
        proj_b = self.base / 'other-project'
        proj_b.mkdir()
        self.log.unlink(missing_ok=True)
        create_b = self.session_create(self.run_agent(wrapper=wrapper, cwd=proj_b,
                                                      FIXTURE_AGENT_NETWORK='unrestricted'))
        by_a = {v.split(':')[1]: v.split(':')[0] for v in vols_a}
        by_b = {create_b[i + 1].split(':')[1]: create_b[i + 1].split(':')[0]
                for i, a in enumerate(create_b) if a == '--volume'}
        self.assertNotEqual(by_a['/fixture-home/.cache/fixture'], by_b['/fixture-home/.cache/fixture'])
        self.assertNotEqual(by_a['/fixture-home/.local/share/runtime'], by_b['/fixture-home/.local/share/runtime'])

        # 3) READONLY_STATE=1: missing child under ro parent is skipped without mutating ro parent;
        #    cache_dirs substitute per-session scratch instead of project cache.
        ro_cfg = self.base / 'ro-cfg'
        ro_cfg.mkdir(mode=0o700)
        ro_home = self.base / 'ro-home'
        ro_shared = ro_home / '.local/share/fixture'
        ro_shared.mkdir(parents=True, mode=0o700)
        self.log.unlink(missing_ok=True)
        ro_res = self.run_agent(wrapper=wrapper, FIXTURE_AGENT_NETWORK='unrestricted',
                                FIXTURE_AGENT_READONLY_STATE='1', FIXTURE_CONFIG_DIR=str(ro_cfg),
                                HOME=str(ro_home))
        create_ro = self.session_create(ro_res)
        self.assertIn('skipping /fixture-home/.local/share/fixture/log under read-only parent', ro_res.stderr)
        self.assertFalse((ro_shared / 'log').exists())
        by_ro = {create_ro[i + 1].split(':')[1]: create_ro[i + 1]
                 for i, a in enumerate(create_ro) if a == '--volume'}
        self.assertNotIn('/fixture-home/.local/share/fixture/log', by_ro)
        self.assertIn('/readonly-cache/shared', by_ro['/hull-cache'])
        self.assertIn('/readonly-cache/dirs/', by_ro['/fixture-home/.cache/fixture'])
        # Once the child exists inside the read-only parent, it mounts cleanly after the parent.
        (ro_shared / 'log').mkdir(mode=0o700)
        self.log.unlink(missing_ok=True)
        create_ro2 = self.session_create(self.run_agent(wrapper=wrapper, FIXTURE_AGENT_NETWORK='unrestricted',
                                                        FIXTURE_AGENT_READONLY_STATE='1',
                                                        FIXTURE_CONFIG_DIR=str(ro_cfg), HOME=str(ro_home)))
        vols_ro2 = [create_ro2[i + 1] for i, a in enumerate(create_ro2) if a == '--volume']
        targs_ro2 = [v.split(':')[1] for v in vols_ro2]
        self.assertLess(targs_ro2.index('/fixture-home/.local/share/fixture'),
                        targs_ro2.index('/fixture-home/.local/share/fixture/log'))

        # 4) SELinux: scratch mounts get ,Z; new project cache dirs are labeled container_file_t:s0
        #    without ,Z; pre-existing unlabeled project cache dirs fail closed; READONLY_STATE cache gets ,Z.
        selinux_bin = self.base / 'selinux-bin'
        selinux_bin.mkdir()
        for tool in ('stat', 'findmnt', 'chcon'):
            p = selinux_bin / tool
            p.write_text(SELINUX_TOOL)
            p.chmod(0o755)
        contexts = self.base / 'contexts.json'
        contexts.write_text('{}')
        se_home = self.base / 'se-home'
        se_native = tempfile.TemporaryDirectory(prefix='hull-agent-se-')
        self.addCleanup(se_native.cleanup)
        se_cache = Path(se_native.name) / 'se-cache'
        se_state = Path(se_native.name) / 'se-state'
        se_env = {'PATH': f'{selinux_bin}:{self.env["PATH"]}', 'FAKE_SELINUX': 'true',
                  'FAKE_CONTEXTS': str(contexts), 'HOME': str(se_home),
                  'XDG_CACHE_HOME': str(se_cache), 'XDG_STATE_HOME': str(se_state),
                  'FIXTURE_AGENT_TOOLCHAINS': '0'}
        self.log.unlink(missing_ok=True)
        se_create = self.session_create(self.run_agent(wrapper=wrapper, FIXTURE_AGENT_NETWORK='unrestricted', **se_env))
        by_se = {se_create[i + 1].split(':')[1]: se_create[i + 1]
                 for i, a in enumerate(se_create) if a == '--volume'}
        self.assertTrue(by_se['/fixture-home'].endswith(',Z'), by_se['/fixture-home'])
        self.assertTrue(by_se['/hull-scratch'].endswith(',Z'), by_se['/hull-scratch'])
        self.assertTrue(by_se['/fixture-home/.local/share/fixture/log'].endswith(',Z'))
        self.assertFalse(by_se['/hull-cache'].endswith(',Z'), by_se['/hull-cache'])
        self.assertFalse(by_se['/fixture-home/.cache/fixture'].endswith(',Z'))
        # Remove the project cache label from contexts: pre-existing unlabeled dir must fail closed.
        ctx_data = json.loads(contexts.read_text())
        cache_shared_src = by_se['/hull-cache'].split(':')[0]
        ctx_data.pop(str(Path(cache_shared_src).resolve()), None)
        contexts.write_text(json.dumps(ctx_data))
        self.log.unlink(missing_ok=True)
        se_fail = self.run_agent(wrapper=wrapper, FIXTURE_AGENT_NETWORK='unrestricted', **se_env)
        self.assertEqual(se_fail.returncode, 1)
        self.assertIn('has no container label on this SELinux host', se_fail.stderr)
        # READONLY_STATE=1 uses scratch with ,Z for /hull-cache and cache_dirs without touching project cache.
        self.log.unlink(missing_ok=True)
        se_ro = self.session_create(self.run_agent(wrapper=wrapper, FIXTURE_AGENT_NETWORK='unrestricted',
                                                   FIXTURE_AGENT_READONLY_STATE='1', **se_env))
        by_se_ro = {se_ro[i + 1].split(':')[1]: se_ro[i + 1]
                    for i, a in enumerate(se_ro) if a == '--volume'}
        self.assertTrue(by_se_ro['/hull-cache'].endswith(',Z'), by_se_ro['/hull-cache'])
        self.assertTrue(by_se_ro['/fixture-home/.cache/fixture'].endswith(',Z'))

        # 5) Toolchain state conflicts with profile cache_dirs/scratch_dirs and .agents/.cache/.npm.
        library = Path(self.env['HOME']) / '.local/share/hull-toolchains'
        library.mkdir(parents=True, exist_ok=True)
        os.chmod(library, 0o700)
        write_state_library(library, [('tool', '1', ['.local/share/runtime/sub'])])
        self.log.unlink(missing_ok=True)
        tc_fail = self.run_agent(wrapper=wrapper, FIXTURE_AGENT_NETWORK='unrestricted')
        self.assertEqual(tc_fail.returncode, 1)
        self.assertIn('toolchain state conflicts with this wrapper', tc_fail.stderr)
        self.assertIn('guest cache directory', tc_fail.stderr)

    def test_restricted_preflight_passes_guest_writable_and_mount_targets(self):
        # Verify launcher/core.sh passes guest cache, scratch, isolated overlays,
        # profile cache_dirs/scratch_dirs, and .agents to session.py prepare.
        custom = self.base / 'custom-preflight'
        shutil.copytree(AGENT_ROOT, custom)
        part = custom / 'agent/launcher.sh'
        text = part.read_text()
        text = text.replace('AGENT_CACHE_DIRS=()', "AGENT_CACHE_DIRS=('.cache/fixture:exec')")
        text = text.replace('AGENT_SCRATCH_DIRS=()', "AGENT_SCRATCH_DIRS=('.local/share/fixture-log')")
        part.write_text(text)
        wrapper = synthetic_install(self.base, custom, AGENT_PROFILE.wrapper)
        prepare_log = self.base / 'prepare.json'
        (wrapper.parent / 'network/session.py').write_text(
            'import json, os, sys\n'
            'if sys.argv[1] == "prepare":\n'
            '    open(os.environ["PREPARE_LOG"], "w").write(json.dumps(sys.argv[2:]))\n'
            '    print("a" * 64 + "\\n/opt/hull-egress/client")\n'
            'elif sys.argv[1] == "agent-args":\n'
            '    sys.stdout.write("0\\0" + "\\0".join(sys.argv[sys.argv.index("--") + 1:]) + "\\0")\n'
        )
        agents = Path(self.env['HOME']) / '.agents'
        agents.mkdir(parents=True, mode=0o700)
        isolated = self.base / 'iso-preflight'
        result = self.run_agent(
            wrapper=wrapper,
            FIXTURE_AGENT_NETWORK='offline',
            FIXTURE_AGENT_STATE_DIR=str(isolated),
            FIXTURE_AGENT_AGENTS_DIR='1',
            FIXTURE_AGENT_TOOLCHAINS='0',
            FAKE_NETWORK='1',
            FAKE_INFO='true linux true',
            CONTAINER_HOST='unix:///run/service.sock',
            PREPARE_LOG=str(prepare_log),
        )
        self.assertEqual(result.returncode, 0, result.stderr)
        argv = json.loads(prepare_log.read_text())
        targets = [argv[i + 1] for i, a in enumerate(argv) if a == '--mount-target']
        writables = [argv[i + 1] for i, a in enumerate(argv) if a == '--writable']
        for expected_target in ('/hull-cache', '/hull-scratch', '/fixture-home', '/fixture-home/.cache',
                                '/fixture-home/.npm', '/fixture-home/.cache/fixture',
                                '/fixture-home/.local/share/fixture-log', '/fixture-home/.agents'):
            self.assertIn(expected_target, targets, targets)
        self.assertTrue(any('/projects/' in w and w.endswith('/shared') for w in writables), writables)
        self.assertTrue(any('/projects/' in w and w.endswith('/home-cache') for w in writables), writables)
        self.assertTrue(any('/projects/' in w and w.endswith('/home-npm') for w in writables), writables)
        self.assertTrue(any('/projects/' in w and '/dirs/' in w for w in writables), writables)
        self.assertTrue(any('/scratch/session.' in w and w.endswith('/work') for w in writables), writables)
        self.assertTrue(any('/scratch/session.' in w and '/scratch-dirs/' in w for w in writables), writables)
        self.assertNotIn(str(agents.resolve()), writables)

    def test_ephemeral_scratch_home_precreates_nested_mountpoints_before_create(self):
        # Under rootless --userns=keep-id, crun creates missing mountpoints inside
        # bind-mounted ephemeral /hull-home owned by the container's mapped root UID,
        # which host cleanup cannot remove. Verify launcher/core.sh pre-creates every
        # nested directory/file mountpoint inside $scratch_dir/home before podman create.
        ca = self.base / 'ca.pem'
        ca.write_text('synthetic ca\n')
        hook_file = self.base / 'hook-file.txt'
        hook_file.write_text('hook\n')
        snapshot = self.base / 'scratch-home-snapshot.json'
        # Wrap fake podman so `create` snapshots $scratch_dir/home before container start.
        shim_bin = self.base / 'snapshot-bin'
        shim_bin.mkdir()
        real_fake = self.bin / 'podman'
        (shim_bin / 'podman').write_text(
            '#!/usr/bin/env python3\n'
            'import json, os, pathlib, sys\n'
            'args = sys.argv[1:]\n'
            'if args and args[0] == "create":\n'
            '    for i, a in enumerate(args):\n'
            '        if a == "--volume" and i + 1 < len(args) and ":/fixture-home:" in args[i + 1]:\n'
            '            home = pathlib.Path(args[i + 1].split(":", 1)[0])\n'
            '            entries = {str(p.relative_to(home)): ("dir" if p.is_dir() else "file", p.stat().st_mode & 0o777)\n'
            '                       for p in sorted(home.rglob("*"))}\n'
            '            pathlib.Path(os.environ["SNAPSHOT_OUT"]).write_text(json.dumps(entries))\n'
            f'os.execv({str(real_fake)!r}, ["podman", *args])\n'
        )
        (shim_bin / 'podman').chmod(0o755)
        result = self.run_agent(
            FIXTURE_AGENT_NETWORK='unrestricted',
            FIXTURE_AGENT_TRUST_HOST_CA='1',
            FIXTURE_AGENT_CA_BUNDLE=str(ca),
            FIXTURE_HOOK_MOUNTS=f'ro:{hook_file}:/fixture-home/.sub/hook.txt tmpfs:/fixture-home/.tmp-hook:16M',
            PATH=f'{shim_bin}:{self.env["PATH"]}',
            SNAPSHOT_OUT=str(snapshot),
        )
        self.assertEqual(result.returncode, 0, result.stderr)
        entries = json.loads(snapshot.read_text())
        for rel in ('.fixture', '.config', '.config/fixture-shared', '.sub', '.tmp-hook', 'ca'):
            self.assertEqual(entries.get(rel), ['dir', 0o700], (rel, entries))
        for rel in ('.sub/hook.txt', 'ca/bundle.pem'):
            self.assertEqual(entries.get(rel), ['file', 0o600], (rel, entries))

    def test_restricted_environment_and_application(self):
        wrapper = synthetic_install(self.base, AGENT_ROOT, AGENT_PROFILE.wrapper)
        host = {'HTTPS_PROXY': 'http://proxy.test:3128', 'LANG': 'C.UTF-8',
                'FIXTURE_AGENT_ENV_VARS': 'HTTPS_PROXY FIXTURE_TELEMETRY'}
        result = self.run_agent('--first', wrapper=wrapper, FIXTURE_AGENT_NETWORK='offline', FAKE_NETWORK='1',
                                FAKE_INFO='true linux true', CONTAINER_HOST='unix:///run/service.sock', **host)
        create = self.session_create(result)
        env = self.environment_of(create)
        self.assertIn('LANG', env)
        self.assertNotIn('HTTPS_PROXY', env)
        self.assertIn('FIXTURE_TELEMETRY=0', env)
        self.assertNotIn('--init', create)
        for skipped in ('HTTPS_PROXY', 'FIXTURE_TELEMETRY'):
            self.assertIn(f'FIXTURE_AGENT_ENV_VARS: skipping {skipped}', result.stderr)
        self.assertIn('/usr/local/bin/fixture', create)
        self.assertEqual(create[-3:], ['--fixture-mode', 'offline', '--first'])


    def build_call(self):
        return next(json.loads(line) for line in self.engine_calls() if json.loads(line)[0] == 'build')

    def test_image_freshness_and_build_arguments(self):
        # U8, U12, H6, M12: a stale image is refused; builds pull bases first and are labeled.
        result = self.run_agent(FIXTURE_AGENT_NETWORK='unrestricted', FAKE_LABEL_HASH='0' * 64)
        self.assertEqual(result.returncode, 1)
        self.assertIn('is stale for the current build inputs', result.stderr)
        self.assertIn('--hull-build', result.stderr)
        self.assertNotIn('create', [json.loads(line)[0] for line in self.engine_calls()])
        self.log.unlink(missing_ok=True)
        result = self.run_agent('--hull-build', FIXTURE_AGENT_NETWORK='unrestricted',
                                FIXTURE_AGENT_MAINTENANCE='1', FAKE_IMAGE_STATUS='1')
        self.assertEqual(result.returncode, 0, result.stderr)
        calls = [json.loads(line) for line in self.engine_calls()]
        bases = [line.split()[1] for line in (AGENT_ROOT / 'Containerfile').read_text().splitlines()
                 if line.upper().startswith('FROM ')]
        self.assertEqual([c[1] for c in calls if c[0] == 'pull'], bases)
        build = self.build_call()
        for flag in ('--pull=never', '--format', 'docker', 'build-inputs-hash=' + BUILD_HASH,
                     '--build-arg', 'FIXTURE_VERSION=1'):
            self.assertIn(flag, build)
        self.assertLess(max(i for i, c in enumerate(calls) if c[0] == 'pull'), calls.index(build))

    def test_agent_build_inputs_join_the_hash(self):
        self.log.unlink(missing_ok=True)
        result = self.run_agent('--hull-build', FIXTURE_AGENT_NETWORK='unrestricted',
                                FIXTURE_AGENT_MAINTENANCE='1', FIXTURE_HOOK_BUILD_INPUTS='agent/profile.json')
        self.assertEqual(result.returncode, 0, result.stderr)
        expected = build_inputs_hash(AGENT_ROOT, ('agent/profile.json',))
        self.assertIn('build-inputs-hash=' + expected, self.build_call())
        for value in ('../outside', '/etc/passwd', 'missing-file'):
            with self.subTest(value=value):
                result = self.run_agent('--hull-build', FIXTURE_AGENT_NETWORK='unrestricted',
                                        FIXTURE_AGENT_MAINTENANCE='1', FIXTURE_HOOK_BUILD_INPUTS=value)
                self.assertEqual(result.returncode, 1)
                self.assertIn('build input is not a file inside the installation', result.stderr)


    def test_provider_session_starts_and_stops_the_proxy_with_the_selected_credential(self):
        # U10: the selected policy profile's credential only; the proxy helper's start and stop.
        wrapper = synthetic_install(self.base, AGENT_ROOT, AGENT_PROFILE.wrapper)
        policy = wrapper.parent / 'agent/policies/default.json'
        policy.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(AGENT_ROOT / 'agent/policies/default.json', policy)
        runtime = self.base / 'runtime'
        runtime.mkdir(mode=0o700)
        library = self.base / 'home/.local/share/hull-mirrors'
        library.mkdir(mode=0o700, parents=True)
        (library / 'local.json').write_text(json.dumps({
            'schema': 1, 'name': 'local', 'revision': '1', 'default': False,
            'upstreams': [{'id': 'rpm', 'ecosystem': 'rpm', 'base_url': 'https://packages.test/rpm/'}],
        }))
        toolchains = library.with_name('hull-toolchains')
        toolchains.mkdir(mode=0o700)
        base = next(line.split()[1] for line in (wrapper.parent / 'Containerfile').read_text().splitlines()
                    if line.startswith('FROM '))
        (toolchains / 'index.json').write_text(json.dumps({'schema': 1, 'toolchains': [{
            'name': 'tool', 'default': True, 'verified': {'base': base}, 'path': [], 'env': {}, 'requires': [],
            'registries': ['local'],
        }]}))
        launch = dict(wrapper=wrapper, FIXTURE_AGENT_NETWORK='provider',
                                FIXTURE_AGENT_NETWORK_PROFILE='fixture-api', FIXTURE_AGENT_NETWORK_POLICY=str(policy),
                                FIXTURE_AGENT_NETWORK_RUNTIME_DIR=str(runtime), FIXTURE_AGENT_EGRESS_IMAGE='sha256:' + 'e' * 64,
                                FIXTURE_API_KEY='key', FIXTURE_AGENT_ENV_VARS='FIXTURE_API_KEY OTHER_KEY',
                                FAKE_NETWORK='1', FAKE_INFO='true linux true', CONTAINER_HOST='unix:///run/service.sock')
        result = self.run_agent('--first', **launch)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn('mirror profile=local revision=1 ', result.stderr)
        calls = [json.loads(line) for line in self.engine_calls()]
        agent = next(c for c in calls if c[0] == 'create' and not any('.egress=' in a for a in c))
        env = self.environment_of(agent)
        self.assertIn('FIXTURE_API_KEY', env)
        self.assertIn('FIXTURE_PROVIDER_ONLY=1', env)
        self.assertIn('FIXTURE_TELEMETRY=0', env)
        self.assertTrue(any(c[0] == 'create' and any('.egress=' in a for a in c) for c in calls))
        # Only the project's traffic log directory remains; no session directory does.
        self.assertEqual([path.name for path in runtime.iterdir()], ['netlog'])
        result = self.run_agent('--first', FIXTURE_AGENT_TOOLCHAINS='0', **launch)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertNotIn('mirror profile=local', result.stderr)


class FakeEngineTests(unittest.TestCase):
    """The shared fake engine's own checks: its records, its responses and its startup cost."""

    def setUp(self):
        tmp = tempfile.TemporaryDirectory(prefix='fake-engine-', dir=os.environ.get('HULL_TEST_TMPDIR'))
        self.addCleanup(tmp.cleanup)
        self.base = Path(tmp.name)
        self.log = self.base / 'calls.jsonl'
        self.env = os.environ | {'FAKE_LOG': str(self.log)}

    def fake(self, *args, flags=(), **env):
        return subprocess.run([sys.executable, *flags, str(TESTS / 'fake_podman.py'), *args],
                              env=self.env | env, capture_output=True, timeout=25)

    def test_records_match_json_dumps(self):
        table = ['plain', '', 'quote " and \\ backslash', 'controls \x01\x1b\x7f\b\f\n\r\t', 'non-ASCII \xe9 中',
                 'outside the BMP \U0001f600', os.fsdecode(b'undecodable \xff byte')]
        umask = self.base / 'umask.jsonl'
        result = self.fake('version', *[os.fsencode(item) for item in table], FAKE_UMASK_LOG=str(umask))
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(self.log.read_text(), json.dumps(['version', *table]) + '\n')
        mask = os.umask(0o022)
        os.umask(mask)
        self.assertEqual(umask.read_text(), json.dumps(['version', mask]) + '\n')

    def test_json_responses_are_canonical(self):
        result = self.fake('info', '--format', '{{json .Host}}')
        self.assertEqual(result.returncode, 0, result.stderr)
        output = result.stdout.decode()
        self.assertEqual(output, json.dumps(json.loads(output)) + '\n')

    def test_unknown_command_fails(self):
        result = self.fake('frobnicate')
        self.assertEqual(result.returncode, 99)
        self.assertIn(b'unsupported command: frobnicate', result.stderr)

    def test_startup_imports_nothing_beyond_the_interpreter(self):
        # A launch makes about a dozen engine calls: json, re and pathlib would
        # double each call's cost.
        def imported(*command):
            result = subprocess.run([sys.executable, '-X', 'importtime', *command], env=self.env,
                                    capture_output=True, text=True, timeout=25)
            self.assertEqual(result.returncode, 0, result.stderr)
            return {line.rsplit('|', 1)[1].strip() for line in result.stderr.splitlines()
                    if re.match(r'import time:\s+\d+ \|', line)}
        # The baseline opens a file in text mode too, which imports locale
        # helpers on Python 3.9.
        baseline = imported('-c', 'import time; open(__import__("os").devnull).close()')
        self.assertEqual(imported(str(TESTS / 'fake_podman.py'), 'version') - baseline, set())

    def test_synthetic_install_binds_proxy_socket_under_deep_path_exceeding_af_unix_limit(self):
        import socket
        try:
            socket.socket(socket.AF_UNIX).close()
        except OSError:
            self.skipTest('AF_UNIX unavailable; run on the host')
        wrapper = synthetic_install(self.base, ROOT, WRAPPER.name)
        deep_session = self.base / ('deep-segment-' * 9) / 'session.deep'
        deep_session.mkdir(parents=True, mode=0o700)
        socket_path = deep_session / 'transport/proxy.sock'
        self.assertGreater(len(str(socket_path).encode()), 108)
        result = subprocess.run(
            [sys.executable, '-I', str(wrapper.parent / 'network/control.py'), 'snapshot',
             '--session', str(deep_session)],
            env=self.env, capture_output=True, text=True, timeout=15)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertTrue(socket_path.is_socket())


if __name__ == '__main__':
    unittest.main()
