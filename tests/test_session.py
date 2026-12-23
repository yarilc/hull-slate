"""Shared restricted-session helper contracts with a synthetic engine.

The helper runs as a separate process, exactly as wrappers call it. Engine,
control and guard are synthetic fixtures; real enforcement acceptance lives in
the runtime suites. Needs executable temporary storage (HULL_TEST_TMPDIR).
"""
import hashlib
import json
import os
from pathlib import Path
import secrets
import shutil
import signal
import socket
import subprocess
import sys
import tempfile
import time
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parent))
from sandbox_profile import NETWORK, PROFILE, ROOT, SHELL_FIXTURE, fixture_root, test_setting
import agent_profile
from agent_profile import NO_METHODS
from revisions import GUARD_FILTERS, MUX_PROTOCOL, TLS_ENFORCEMENT

DIGEST = 'c' * 64
PROXY = 'b' * 64
POLICY_IDENTITY = 'fixture-policy 0123'
TOKEN = 'e' * 32
ARCH = os.uname().machine
PLATFORM = json.dumps({'kernel': '6.6.87.2-microsoft-standard-WSL2',
                       'arch': {'x86_64': 'amd64', 'aarch64': 'arm64'}[ARCH],
                       'security': {'seccompEnabled': True, 'selinuxEnabled': False, 'apparmorEnabled': False}})

FAKE_ENGINE = r'''#!/usr/bin/env python3
import json, os, pathlib, signal, sys, time
args = sys.argv[1:]
with open(os.environ['FAKE_LOG'], 'a') as log:
    log.write(json.dumps(args) + '\n')
command = args[0]
if command in os.environ.get('FAKE_STALL', '').split(','):
    if command == 'create' and '--cidfile' in args:
        pathlib.Path(args[args.index('--cidfile') + 1]).write_text(os.environ['FAKE_PROXY'] + '\n')
    signal.signal(signal.SIGTERM, signal.SIG_IGN)
    pathlib.Path(os.environ['FAKE_LOG'] + '.stalled').write_text(str(os.getpid()))
    while True:
        time.sleep(0.05)
if command in os.environ.get('FAKE_FAIL', '').split(','):
    sys.exit(17)
if command == 'create':
    pathlib.Path(args[args.index('--cidfile') + 1]).write_text(os.environ['FAKE_PROXY'] + '\n')
    # The created command as Podman reports it: the image follows EGRESS_SESSION=<token>
    # and the options after it; --entrypoint replaces the image's entrypoint.
    image = next(i for i, a in enumerate(args) if a.startswith('EGRESS_SESSION=')) + 1
    while args[image].startswith('--'):
        image += 2
    options = args[:image]
    entry = [options[options.index('--entrypoint') + 1]] if '--entrypoint' in options else \
        ['python3', '/opt/hull-egress/proxy.py']
    created = entry + args[image + 1:]
    pathlib.Path(os.environ['FAKE_LOG'] + '.command').write_text(json.dumps([created[0], created[1:]]))
    print(os.environ.get('FAKE_CREATED', os.environ['FAKE_PROXY']))
elif args[:2] == ['image', 'inspect']:
    if '{{.Os}} {{.Architecture}}' in args:
        print(os.environ.get('FAKE_IMAGE_PLATFORM', 'linux ' + os.uname().machine))
    else:
        print(os.environ.get('FAKE_IMAGE_PROGRAM', '[["python3","/opt/hull-egress/proxy.py"],null]'))
elif command == 'inspect':
    if args[-2] == '{{.State.Status}} {{.State.ExitCode}}':
        print(os.environ.get('FAKE_STATE', 'running 0'))
        sys.exit(int(os.environ.get('FAKE_STATE_STATUS', '0')))
    if args[-2] == '{{json .HostConfig}}':
        print(os.environ.get('FAKE_CONFIG', '{"PidsLimit":128,"Memory":268435456}'))
    elif args[-2] == '[{{json .Path}},{{json .Args}}]':
        print(os.environ.get('FAKE_COMMAND', pathlib.Path(os.environ['FAKE_LOG'] + '.command').read_text()))
    else:
        print(os.environ.get('FAKE_OWNER', ''))
elif command == 'logs':
    sys.stdout.write(os.environ.get('FAKE_LOGS', ''))
elif command == 'exec':
    print(os.environ.get('FAKE_EFFECTIVE',
          '{"pids":128,"memory":268435456,"capabilities":[0,0,0,0,0],"no_new_privs":1,"seccomp":2,'
          '"nproc":[63948,63948]}'))
elif command == 'ps':
    print(os.environ.get('FAKE_RECOVERY', ''))
elif command == 'info' and args[-1] == '{{.Host.CgroupManager}}':
    print(os.environ.get('FAKE_CGROUP_MANAGER', 'systemd'))
elif command == 'info' and args[-1] == '{{.Host.Kernel}}':
    print(os.environ.get('FAKE_KERNEL', '6.6.87.2-microsoft-standard-WSL2'))
elif command == 'info':
    print(os.environ.get('FAKE_CONTROLLERS', '[cpu memory pids]'))
'''

FAKE_CONTROL = r'''import json, os, pathlib, socket, sys
args = sys.argv[1:]
with open(os.environ['FAKE_LOG'], 'a') as log:
    log.write(json.dumps(['control', *args]) + '\n')
if os.environ.get('FAKE_CONTROL_FAIL') == args[0]:
    print('control refused ' + args[0], file=sys.stderr)
    sys.exit(23)
if args[0] == 'snapshot':
    session = pathlib.Path(args[args.index('--session') + 1])
    for name in ('config', 'transport', 'logs'):
        (session / name).mkdir()
    ready = os.environ.get('FAKE_READY')
    if ready is not None:
        (session / 'transport/ready').write_text(ready + '\n')
        fd = os.open(session / 'transport', os.O_RDONLY | os.O_DIRECTORY)
        try:
            with socket.socket(socket.AF_UNIX) as listener:
                listener.bind(f'/proc/self/fd/{fd}/proxy.sock')
        finally:
            os.close(fd)
    print(os.environ['FAKE_POLICY_IDENTITY'])
elif args[0] == 'qualification-input':
    print(os.environ.get('FAKE_QUALIFICATION', 'e' * 32 + ' 1'))
'''


def unix_sockets_available():
    try:
        socket.socket(socket.AF_UNIX).close()
    except OSError:
        return False
    return True


def process_gone_or_zombie(pid, proc_root=Path('/proc')):
    try:
        stat = (proc_root / str(pid) / 'stat').read_text()
    except (FileNotFoundError, ProcessLookupError):
        return True
    _, _, tail = stat.rpartition(')')
    fields = tail.split()
    return bool(fields) and fields[0] == 'Z'


class SessionHelper(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(prefix='session-helper-', dir=test_setting('TEST_TMPDIR'))
        self.addCleanup(self.tmp.cleanup)
        self.base = Path(self.tmp.name)
        self.install = self.base / 'installed'
        (self.install / 'network/bin').mkdir(parents=True)
        (self.install / 'agent').mkdir()
        for name in ('session.py', 'revisions.py', 'agent_profile.py', 'agent_budgets.py', 'policy.py',
                     'mirror_policy.py', 'mirror_settings.py', 'proxy_hardening.py', 'platform_check.py',
                     'relay.py', 'mux.py', 'resolv.conf', 'qualification_proxy.py',
                     'qualification_probe.py', 'qualification_runtime.py', 'hull-fetch'):
            shutil.copyfile(NETWORK / name, self.install / 'network' / name)
        shutil.copyfile(ROOT / 'agent/profile.json', self.install / 'agent/profile.json')
        (self.install / 'network/control.py').write_text(FAKE_CONTROL)
        guard = self.install / 'network/bin/hull-egress-guard'
        guard.write_text('#!/bin/sh\necho "Landlock ABI 3; required >= 3; query-only, enforcement unverified"\n')
        guard.chmod(0o700)
        (guard.parent / 'hull-egress-guard.sha256').write_text(DIGEST + '  hull-egress-guard\n')
        self.bin = self.base / 'bin'
        self.bin.mkdir()
        (self.bin / 'podman').write_text(FAKE_ENGINE)
        (self.bin / 'podman').chmod(0o700)
        self.log = self.base / 'calls.jsonl'
        self.runtime = self.base / 'runtime'
        self.runtime.mkdir(mode=0o700)
        self.session = self.runtime / 'session.fixture12345'
        self.session.mkdir(mode=0o700)
        self.env = {'PATH': str(self.bin) + ':' + os.environ['PATH'], 'FAKE_LOG': str(self.log),
                    'FAKE_PROXY': PROXY, 'FAKE_POLICY_IDENTITY': POLICY_IDENTITY,
                    'FAKE_OWNER': self.session.name}
        self.provider = ['--policy', str(self.base / 'policy.json'), '--profile', 'fixture',
                         '--proxy-image', 'd' * 64, '--runtime', str(self.runtime)]

    def helper(self, *args, env=None, input=None, **kwargs):
        return subprocess.run([sys.executable, '-I', str(self.install / 'network/session.py'), *args],
                              env=self.env | (env or {}), input=input, capture_output=True, **kwargs)

    def calls(self):
        return [json.loads(line) for line in self.log.read_text().splitlines()] if self.log.exists() else []

    def engine_calls(self):
        return [call for call in self.calls() if call[0] != 'control']

    def network(self):
        return ['--installation', str(self.install), '--writable', str(self.base / 'workspace'),
                '--mount-target', str(self.base / 'workspace')]

    def offline_fixture(self, layout):
        phase = self.base / f'.{PROFILE.name}-qualification-{TOKEN}-test' / layout
        project = phase / 'project'
        project.mkdir(mode=0o700, parents=True)
        phase.chmod(0o700)
        phase.parent.chmod(0o700)
        input_path = phase / 'input.json'
        input_path.write_text('{}')
        input_path.chmod(0o600)
        state = [phase / 'state'] if layout == 'isolated' else [
            phase / 'home' / name for name in (PROFILE.config_home, *PROFILE.shared_dirs)]
        for directory in state:
            directory.mkdir(mode=0o700, parents=True, exist_ok=True)
        return ['--probe', '--qualification-input', str(input_path), '--workspace', str(project)], [project, *state]

    def prepare(self, mode='offline', *extra, env=None, writable=None):
        network = self.network()
        if writable is not None:
            network = ['--installation', str(self.install)]
            for path in writable:
                network += ['--writable', str(path)]
        return self.helper('prepare', *network, *(self.provider if mode == 'provider' else []),
                           '--mode', mode, '--server-version', '4.9.3', '--backend', 'netavark',
                           '--endpoint', 'unix:///run/service.sock', '--engine', 'true linux true', *extra,
                           env=env, input=PLATFORM.encode())

    def start(self, *extra, env=None, **kwargs):
        return self.helper('start', *self.network(), *self.provider, '--session', str(self.session),
                           '--guard-digest', DIGEST, *extra, env=env, **kwargs)

    def stop(self, deadline=20, env=None):
        return self.helper('stop', '--session', str(self.session), '--deadline', str(deadline),
                           '--container', 'a' * 64, env=env, text=True)

    def guard_digest(self):
        return hashlib.sha256((self.install / 'network/bin/hull-egress-guard').read_bytes()).hexdigest()

    def stage(self):
        """The launcher's release stage: a fresh private directory beside the installation."""
        stage = self.base / f'.{PROFILE.name}-session.{secrets.token_hex(6)}'
        stage.mkdir(mode=0o700)
        return stage

    def agent_args(self, mode, *extra, command=('/usr/local/bin/agent',), digest=None, stage=None):
        self.last_stage = stage or self.stage()
        result = self.helper('agent-args', '--installation', str(self.install), '--mode', mode,
                             '--session', str(self.session), '--stage', str(self.last_stage),
                             '--guard-digest', digest or self.guard_digest(), *extra, '--', *command)
        self.assertEqual(result.returncode, 0, result.stderr)
        records = result.stdout.split(b'\0')
        self.assertEqual(records[-1], b'')
        records = [record.decode() for record in records[:-1]]
        count = int(records[0])
        return records[1:1 + count], records[1 + count:], result.stderr.decode()

    def staged(self, options):
        """Each privately labeled mount by target, with its source."""
        mounts = [value.rsplit(':', 2) for value in options if value.endswith(':ro,Z')]
        return {target: Path(source) for source, target, _ in mounts}

    # Interface -----------------------------------------------------------------

    def test_rejects_unknown_operations_and_arguments_without_side_effects(self):
        for args in (('bogus',), ('stop', '--session', str(self.session)),
                     ('stop', '--session', str(self.session), '--deadline', '5', 'extra'),
                     ('agent-args', '--installation', str(self.install), '--mode', 'offline',
                      '--session', str(self.session), '--guard-digest', DIGEST),
                     ('agent-args', '--installation', str(self.install), '--mode', 'offline',
                      '--session', str(self.session), '--guard-digest', 'short', '--', 'x'),
                     ('agent-args', '--installation', str(self.install), '--mode', 'unrestricted',
                      '--session', str(self.session), '--guard-digest', DIGEST, '--', 'x'),
                     ('agent-args', '--installation', str(self.install), '--mode', 'offline', '--tls',
                      '--session', str(self.session), '--guard-digest', DIGEST, '--', 'x'),
                     ('start', *self.network(), '--session', str(self.session), '--guard-digest', DIGEST)):
            with self.subTest(args=args):
                result = self.helper(*args)
                self.assertNotEqual(result.returncode, 0)
                self.assertFalse(self.calls())

    # prepare -------------------------------------------------------------------

    def test_prepare_outputs_guard_identity_and_probe_record(self):
        result = self.prepare()
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(result.stdout.decode(), DIGEST + '\n/opt/hull-egress/client\n')
        self.assertIn(b'Landlock ABI 3', result.stderr)
        self.assertEqual([call[:2] for call in self.calls()], [['control', 'preflight']])
        self.assertFalse(self.engine_calls())
        self.log.unlink()
        result = self.prepare('provider')
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn('--proxy-image', self.calls()[0])
        self.log.unlink()
        probe, writable = self.offline_fixture('isolated')
        result = self.prepare('offline', *probe, writable=writable)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(result.stdout.decode(), f'{DIGEST} {TOKEN} 1\n/opt/hull-egress/client\n')
        self.assertEqual([call[:2] for call in self.calls()],
                         [['control', 'preflight'], ['control', 'qualification-input']])
        for invalid in ('short 1', TOKEN + ' 2', TOKEN, ''):
            result = self.prepare('offline', '--probe', '--qualification-input', 'x', '--workspace', 'y',
                                  env={'FAKE_QUALIFICATION': invalid})
            self.assertNotEqual(result.returncode, 0, invalid)
            self.assertIn(b'invalid fixed qualification input', result.stderr)

    def test_prepare_probe_uses_pipes_and_reports_failures(self):
        guard = self.install / 'network/bin/hull-egress-guard'
        # Like the real guard: exit 78 silently unless stdout/stderr are ordinary descriptors.
        guard.write_text('#!/bin/sh\n[ -S /dev/stdout ] || [ -S /dev/stderr ] && exit 78\n'
                         'echo "Landlock ABI 3; required >= 3; query-only, enforcement unverified"\n')
        caller, peer = socket.socketpair()
        self.addCleanup(caller.close)
        self.addCleanup(peer.close)
        command = [sys.executable, '-I', str(self.install / 'network/session.py'), 'prepare', *self.network(),
                   '--mode', 'offline', '--server-version', '4.9.3', '--backend', 'netavark',
                   '--endpoint', 'unix:///run/service.sock', '--engine', 'true linux true']
        result = subprocess.run(command, input=PLATFORM.encode(), stdout=subprocess.PIPE, stderr=caller,
                                env=os.environ | self.env)
        caller.close()
        self.assertEqual(result.returncode, 0)
        self.assertEqual(result.stdout.decode(), DIGEST + '\n/opt/hull-egress/client\n')
        self.assertIn(b'Landlock ABI 3', peer.recv(65536))
        guard.write_text('#!/bin/sh\nexit 78\n')
        result = self.prepare()
        self.assertEqual(result.returncode, 78)
        self.assertIn(b'sandbox egress guard probe failed (status 78)', result.stderr)
        self.assertEqual(result.stdout, b'')

    def test_prepare_refusals_stop_before_the_guard_and_keep_status(self):
        result = self.prepare(env={'FAKE_CONTROL_FAIL': 'preflight'})
        self.assertEqual(result.returncode, 23)
        self.assertIn(b'control refused preflight', result.stderr)
        self.assertNotIn(b'query-only', result.stderr)
        result = self.helper('prepare', *self.network(), '--mode', 'offline', '--server-version', '4.8.0',
                             '--backend', 'netavark', '--endpoint', 'unix:///run/service.sock',
                             '--engine', 'true linux true', input=PLATFORM.encode())
        self.assertNotEqual(result.returncode, 0)
        self.assertIn(b'ineligible restricted platform', result.stderr)
        self.assertNotIn(b'query-only', result.stderr)

    # start ---------------------------------------------------------------------

    def ready_env(self, ready=None):
        if not unix_sockets_available():
            self.skipTest('AF_UNIX unavailable; run on the host')
        filter_id = GUARD_FILTERS[ARCH]
        return {'FAKE_READY': ready or
                f'{POLICY_IDENTITY} guard={DIGEST} mux={MUX_PROTOCOL} tls={TLS_ENFORCEMENT} filter={filter_id}'}

    def test_start_creates_verifies_and_records_the_owned_proxy(self):
        result = self.start(env=self.ready_env(), text=True)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(result.stdout, POLICY_IDENTITY + '\n')
        self.assertIn(f'network profile=fixture policy={POLICY_IDENTITY}', result.stderr)
        self.assertIn(f'egress session={self.session.name}', result.stderr)
        self.assertEqual((self.session / 'proxy.id').read_text(), PROXY + '\n')
        self.assertFalse((self.session / 'proxy.pending').exists())
        calls = self.engine_calls()
        self.assertEqual([call[0] for call in calls], ['image', 'info', 'info', 'info', 'create', 'start', 'inspect', 'exec'])
        self.assertEqual(calls[1], ['info', '--format', '{{.Host.CgroupControllers}}'])
        self.assertEqual(calls[2], ['info', '--format', '{{.Host.Kernel}}'])
        self.assertEqual(calls[3], ['info', '--format', '{{.Host.CgroupManager}}'])
        self.assertNotIn('budget not enforced', result.stderr)
        create = calls[4]
        self.assertNotIn('--ulimit', create)
        self.assertEqual(create[create.index('--name') + 1], PROFILE.state_name + '-' + self.session.name)
        self.assertEqual(create[create.index('type=tmpfs,destination=/run/secrets,ro=true') - 1], '--mount')
        for option in ('--cap-drop=all', '--security-opt=no-new-privileges', '--pids-limit=128',
                       '--memory=256m', '--read-only', PROFILE.label('egress') + '=' + self.session.name,
                       'EGRESS_PROFILE=fixture', 'EGRESS_SESSION=' + self.session.name):
            self.assertIn(option, create)
        self.assertEqual(create[-1], 'd' * 64)

    def test_start_rejects_non_native_proxy_before_creation(self):
        result = self.start(env=self.ready_env() | {'FAKE_IMAGE_PLATFORM': 'linux s390x'}, text=True)
        self.assertNotEqual(result.returncode, 0)
        self.assertIn('verified native Linux architecture', result.stderr)
        self.assertFalse(any(call[0] == 'create' for call in self.engine_calls()))

    def test_proxy_budgets_follow_delegated_controllers(self):
        # network-egress: Proxy process budget falls back to the process rlimit. The
        # proxy's first process sets the limit; the engine applies none at creation.
        default_rlimit = ',"Ulimits":[{"Name":"RLIMIT_NPROC","Soft":63948,"Hard":63948}]}'
        config = {'memory': '{"PidsLimit":0,"Memory":268435456}', 'pids': '{"PidsLimit":128,"Memory":0}',
                  'none': '{"PidsLimit":-1,"Memory":0}',
                  'memory-default': '{"PidsLimit":0,"Memory":268435456' + default_rlimit,
                  'rlimit': '{"PidsLimit":-1,"Memory":0}'}
        effective = ('{{"pids":{},"memory":{},"capabilities":[0,0,0,0,0],"no_new_privs":1,"seccomp":2,'
                     '"nproc":{}}}')
        default, fallback = '[63948,63948]', '[128,128]'
        script = '{ ulimit -u 128 2>/dev/null || ulimit -p 128; } && exec "$0" "$@"'
        step = ['-c', script, 'python3', '/opt/hull-egress/proxy.py']
        old = '5.10.0-28-amd64'
        cases = (('[cpu memory]', None, config['memory-default'], effective.format('null', 268435456, fallback),
                  ['memory'], 'rlimit'),
                 ('[cpu memory]', old, config['memory'], effective.format('null', 268435456, default),
                  ['memory'], 'none'),
                 ('[cpu pids]', None, config['pids'], effective.format(128, 'null', default), ['pids'], 'cgroup'),
                 ('[]', None, config['rlimit'], effective.format('null', 'null', fallback), [], 'rlimit'),
                 ('[]', 'bogus', config['none'], effective.format('null', 'null', default), [], 'none'))
        for controllers, kernel, configured, measured, enforced, process in cases:
            with self.subTest(controllers=controllers, kernel=kernel):
                shutil.rmtree(self.session); self.session.mkdir(mode=0o700)
                Path(str(self.log)).unlink(missing_ok=True)
                env = self.ready_env() | {'FAKE_CONTROLLERS': controllers, 'FAKE_CONFIG': configured,
                                          'FAKE_EFFECTIVE': measured} | ({'FAKE_KERNEL': kernel} if kernel else {})
                result = self.start(env=env, text=True)
                self.assertEqual(result.returncode, 0, result.stderr)
                create = next(call for call in self.engine_calls() if call[0] == 'create')
                self.assertEqual('--memory=256m' in create, 'memory' in enforced)
                self.assertEqual('--pids-limit=128' in create, process == 'cgroup')
                self.assertEqual('--pids-limit=-1' in create, process != 'cgroup')
                self.assertNotIn('--ulimit', create)
                image = create.index('d' * 64)
                if process == 'rlimit':
                    self.assertEqual(create[image - 2:image], ['--entrypoint', '/bin/sh'])
                    self.assertEqual(create[image + 1:], step)
                    self.assertIn(['inspect', '--type', 'container', '--format', '[{{json .Path}},{{json .Args}}]',
                                   PROXY], self.engine_calls())
                else:
                    self.assertNotIn('--entrypoint', create)
                    self.assertEqual(create[-1], 'd' * 64)
                self.assertEqual('proxy memory budget not enforced: cgroup controller memory' in result.stderr,
                                 'memory' not in enforced)
                self.assertEqual('proxy process budget not enforced: cgroup controller pids' in result.stderr,
                                 process == 'none')
                self.assertEqual('proxy process budget enforced through the process rlimit (128 tasks'
                                 in result.stderr, process == 'rlimit')
                if process == 'none':
                    self.assertRegex(result.stderr, 'kernel 5.10.0-28-amd64 counts the process rlimit per user'
                                     '|unrecognized kernel version')
        # cgroupfs reports every controller but delegates none: no cgroup limits, the rlimit fallback.
        shutil.rmtree(self.session); self.session.mkdir(mode=0o700)
        Path(str(self.log)).unlink(missing_ok=True)
        env = self.ready_env() | {'FAKE_CONTROLLERS': '[cpuset cpu io memory hugetlb pids rdma]',
                                  'FAKE_CGROUP_MANAGER': 'cgroupfs', 'FAKE_CONFIG': config['rlimit'],
                                  'FAKE_EFFECTIVE': effective.format('null', 'null', fallback)}
        result = self.start(env=env, text=True)
        self.assertEqual(result.returncode, 0, result.stderr)
        create = next(call for call in self.engine_calls() if call[0] == 'create')
        self.assertFalse(any(a.startswith('--memory') for a in create))
        self.assertNotIn('--pids-limit=128', create)
        self.assertNotIn('--ulimit', create)
        self.assertEqual(create[create.index('d' * 64) + 1:], step)
        manager = 'the rootless engine uses the cgroupfs cgroup manager, which applies no cgroup limits'
        self.assertIn('proxy memory budget not enforced: ' + manager, result.stderr)
        self.assertIn('proxy process budget enforced through the process rlimit (128 tasks of the proxy user, '
                      'threads included): ' + manager, result.stderr)
        # The TLS qualification fixture runs its own program through the same step.
        shutil.rmtree(self.session); self.session.mkdir(mode=0o700)
        Path(str(self.log)).unlink(missing_ok=True)
        (self.base / 'qualification').mkdir()
        (self.base / 'qualification/input.json').write_text('{"mirror": false}\n')
        result = self.start('--probe', '--token', TOKEN, '--tls', '--workspace', str(self.base / 'workspace'),
                            '--qualification-input', str(self.base / 'qualification/input.json'),
                            env=env, text=True)
        self.assertEqual(result.returncode, 0, result.stderr)
        create = next(call for call in self.engine_calls() if call[0] == 'create')
        self.assertEqual(create.count('--entrypoint'), 1)
        self.assertEqual(create[create.index('d' * 64) + 1:], [*step[:3], '-I', '/qualification-proxy.py'])
        # support-selinux-egress-sessions, design D3: the fixture program is a staged
        # copy in the private session directory, never the installed file.
        staged = [value.rsplit(':', 2)[0] for value in create if value.endswith(':/qualification-proxy.py:ro,Z')]
        self.assertEqual(len(staged), 1)
        self.assertEqual(Path(staged[0]).parent, self.session)
        self.assertEqual(Path(staged[0]).read_bytes(), (self.install / 'network/qualification_proxy.py').read_bytes())
        self.assertEqual(Path(staged[0]).stat().st_mode & 0o777, 0o400)
        self.assertFalse([value for value in create if str(self.install) in value])
        self.assertFalse(any('[{{json .Config.Entrypoint}},{{json .Config.Cmd}}]' in call for call in self.engine_calls()))
        # The step executes what the proxy image runs by itself: its entrypoint and default command.
        for program, expected in (('[["python3","/test/upstream.py"],null]', ['python3', '/test/upstream.py']),
                                  ('[null,["/bin/sh"]]', ['/bin/sh']),
                                  ('[["/entry","a b"],["c"]]', ['/entry', 'a b', 'c'])):
            with self.subTest(program=program):
                shutil.rmtree(self.session); self.session.mkdir(mode=0o700)
                Path(str(self.log)).unlink(missing_ok=True)
                result = self.start(env=env | {'FAKE_IMAGE_PROGRAM': program}, text=True)
                self.assertEqual(result.returncode, 0, result.stderr)
                create = next(call for call in self.engine_calls() if call[0] == 'create')
                self.assertEqual(create[create.index('d' * 64) + 1:], [*step[:2], *expected])
                self.assertIn(['image', 'inspect', '--format', '[{{json .Config.Entrypoint}},{{json .Config.Cmd}}]',
                               'd' * 64], self.engine_calls())
        for program in ('[null,null]', '[[],[]]', '[[""],null]', '["python3",null]', 'not json', '[[1],null]'):
            with self.subTest(unreadable_program=program):
                shutil.rmtree(self.session); self.session.mkdir(mode=0o700)
                Path(str(self.log)).unlink(missing_ok=True)
                result = self.start(env=env | {'FAKE_IMAGE_PROGRAM': program}, text=True)
                self.assertNotEqual(result.returncode, 0)
                self.assertIn('cannot read the program of the proxy image', result.stderr)
                self.assertFalse(any(call[0] == 'create' for call in self.engine_calls()))
        for bad in ('', 'Systemd'):
            with self.subTest(manager=bad):
                shutil.rmtree(self.session); self.session.mkdir(mode=0o700)
                result = self.start(env=self.ready_env() | {'FAKE_CGROUP_MANAGER': bad}, text=True)
                self.assertNotEqual(result.returncode, 0)
                self.assertIn('unverifiable cgroup controller list or cgroup manager', result.stderr)
        # A delegated budget that is missing, or an unenforced one that appears, stops startup;
        # so does a fallback without the step, with an engine-applied limit at or below the
        # budget, or that the proxy does not measure.
        at_budget = ',"Ulimits":[{"Name":"RLIMIT_NPROC","Soft":128,"Hard":128}]}'
        below = ',"Ulimits":[{"Name":"RLIMIT_NPROC","Soft":64,"Hard":63948}]}'
        command = lambda *args: json.dumps(['/bin/sh', list(args)])
        for controllers, configured, measured, extra in (
                ('[cpu memory]', config['memory'], effective.format(128, 268435456, fallback), {}),
                ('[cpu memory]', '{"PidsLimit":128,"Memory":268435456}', effective.format('null', 268435456, fallback),
                 {}),
                ('[cpu memory pids]', config['memory'], effective.format('null', 268435456, default), {}),
                ('[cpu memory]', config['memory'], effective.format('null', 268435456, default), {}),
                ('[cpu memory]', config['memory'], effective.format('null', 268435456, '[128,null]'), {}),
                ('[cpu memory]', '{"PidsLimit":0,"Memory":268435456' + at_budget,
                 effective.format('null', 268435456, fallback), {}),
                ('[cpu memory]', '{"PidsLimit":0,"Memory":268435456' + below,
                 effective.format('null', 268435456, fallback), {}),
                ('[cpu memory]', config['memory'], effective.format('null', 268435456, fallback),
                 {'FAKE_COMMAND': json.dumps(['python3', ['/opt/hull-egress/proxy.py']])}),
                ('[cpu memory]', config['memory'], effective.format('null', 268435456, fallback),
                 {'FAKE_COMMAND': command('-c', script.replace('128', '512'), 'python3')}),
                ('[cpu memory]', config['memory'], effective.format('null', 268435456, fallback),
                 {'FAKE_COMMAND': command('-c', 'ulimit -u 128 && exec "$0" "$@"', 'python3')}),
                ('[cpu memory]', config['memory'], effective.format('null', 268435456, fallback),
                 {'FAKE_COMMAND': command('-c', script)}),
                ('[cpu memory]', config['memory'], effective.format('null', 268435456, fallback),
                 {'FAKE_COMMAND': '{"Path":"/bin/sh"}'}),
                ('bogus', config['none'], effective.format('null', 'null', default), {})):
            with self.subTest(controllers=controllers, configured=configured, measured=measured, extra=extra):
                shutil.rmtree(self.session); self.session.mkdir(mode=0o700)
                env = self.ready_env() | {'FAKE_CONTROLLERS': controllers, 'FAKE_CONFIG': configured,
                                          'FAKE_EFFECTIVE': measured} | extra
                result = self.start(env=env, text=True)
                self.assertNotEqual(result.returncode, 0)
                self.assertRegex(result.stderr, 'proxy hardening unavailable|unverifiable cgroup controller list')

    def test_proxy_hardening_verification_is_exact_per_enforced_budget(self):
        sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'network'))
        import proxy_hardening as hardening
        full = dict(capabilities=[0] * 5, no_new_privs=1, seccomp=2, nproc=[63948, 63948])
        hardening.verify({'PidsLimit': 128, 'Memory': 268435456}, full | dict(pids=128, memory=268435456))
        hardening.verify({'PidsLimit': 128, 'Memory': 0}, full | dict(pids=128, memory=None), ('pids',))
        hardening.verify({'PidsLimit': -1, 'Memory': 0}, full | dict(pids=None, memory=None), ())
        hardening.verify({'PidsLimit': -1, 'Memory': 0, 'Ulimits': None},
                         full | dict(pids=None, memory=None, nproc=[None, None]), (), 'none')
        # The process rlimit fallback: the proxy starts with the step that sets 128, the
        # engine applies no limit at or below it, and the proxy measures 128.
        import agent_budgets
        self.assertEqual(hardening.STEP, ['/bin/sh', *agent_budgets.process_step(128)])
        script = '{ ulimit -u 128 2>/dev/null || ulimit -p 128; } && exec "$0" "$@"'
        step = ['/bin/sh', ['-c', script, 'python3', '/opt/hull-egress/proxy.py']]
        default = {'Name': 'RLIMIT_NPROC', 'Soft': 63948, 'Hard': 63948}
        nproc = {'Name': 'RLIMIT_NPROC', 'Soft': 128, 'Hard': 128}
        fallback = full | dict(pids=None, memory=None, nproc=[128, 128])
        hardening.verify({'PidsLimit': -1, 'Memory': 0}, fallback, (), 'rlimit', step)
        hardening.verify({'PidsLimit': -1, 'Memory': 0, 'Ulimits': [default]}, fallback, (), 'rlimit', step)
        hardening.verify({'PidsLimit': 0, 'Memory': 0, 'Ulimits': [{'Name': 'RLIMIT_NOFILE', 'Soft': 1, 'Hard': 1}]},
                         fallback, (), 'rlimit', [step[0], [*step[1][:3], '-I', '/qualification-proxy.py']])
        hardening.verify({'PidsLimit': -1, 'Memory': 0}, fallback, (), 'rlimit', [step[0], [*step[1][:2], '/bin/sh']])
        for config, effective, process, command in (
                ({'PidsLimit': -1, 'Memory': 0}, fallback, 'rlimit', None),
                ({'PidsLimit': -1, 'Memory': 0}, fallback, 'rlimit', ['python3', ['/opt/hull-egress/proxy.py']]),
                ({'PidsLimit': -1, 'Memory': 0}, fallback, 'rlimit', [step[0], [step[1][0], script.replace('128', '64'),
                                                                               *step[1][2:]]]),
                ({'PidsLimit': -1, 'Memory': 0}, fallback, 'rlimit', [step[0], step[1][:2]]),
                ({'PidsLimit': -1, 'Memory': 0}, fallback, 'rlimit', [step[0], [*step[1][:2], '']]),
                ({'PidsLimit': -1, 'Memory': 0}, fallback, 'rlimit', [step[0], [*step[1][:2], None]]),
                ({'PidsLimit': -1, 'Memory': 0}, fallback, 'rlimit', ['/bin/bash', step[1]]),
                ({'PidsLimit': -1, 'Memory': 0}, fallback, 'rlimit', step[1]),
                ({'PidsLimit': -1, 'Memory': 0}, fallback, 'rlimit', {'Path': '/bin/sh'}),
                ({'PidsLimit': -1, 'Memory': 0, 'Ulimits': [nproc]}, fallback, 'rlimit', step),
                ({'PidsLimit': -1, 'Memory': 0, 'Ulimits': [default | {'Soft': 64}]}, fallback, 'rlimit', step),
                ({'PidsLimit': -1, 'Memory': 0, 'Ulimits': [default | {'Hard': 128}]}, fallback, 'rlimit', step),
                ({'PidsLimit': -1, 'Memory': 0, 'Ulimits': [default | {'Hard': '63948'}]}, fallback, 'rlimit', step),
                ({'PidsLimit': -1, 'Memory': 0, 'Ulimits': [default, nproc]}, fallback, 'rlimit', step),
                ({'PidsLimit': -1, 'Memory': 0, 'Ulimits': default}, fallback, 'rlimit', step),
                ({'PidsLimit': 128, 'Memory': 0}, fallback, 'rlimit', step),
                ({'PidsLimit': -1, 'Memory': 0}, fallback | dict(nproc=[128, None]), 'rlimit', step),
                ({'PidsLimit': -1, 'Memory': 0}, fallback | dict(nproc=[63948, 63948]), 'rlimit', step),
                ({'PidsLimit': -1, 'Memory': 0}, fallback | dict(pids=128), 'rlimit', step),
                ({'PidsLimit': -1, 'Memory': 0}, {k: v for k, v in fallback.items() if k != 'nproc'}, 'rlimit', step),
                ({'PidsLimit': -1, 'Memory': 0}, full | dict(pids=None, memory=None, nproc='128'), 'none', None),
                ({'PidsLimit': -1, 'Memory': 0}, full | dict(pids=None, memory=None), 'other', None)):
            with self.subTest(config=config, effective=effective, process=process, command=command), \
                    self.assertRaises(ValueError):
                hardening.verify(config, effective, (), process, command)
        with self.assertRaises(ValueError):
            hardening.verify({'PidsLimit': 128, 'Memory': 0}, full | dict(pids=128, memory=None), ('pids',), 'rlimit')
        self.assertEqual(hardening.process_rlimit('Max open files 1 1 files\nMax processes 128 128 processes\n'),
                         [128, 128])
        self.assertEqual(hardening.process_rlimit('Max processes unlimited unlimited processes'), [None, None])
        with self.assertRaises(ValueError):
            hardening.process_rlimit('Max open files 1 1 files')
        for config, effective, enforced in (
                ({'PidsLimit': 128, 'Memory': 0}, full | dict(pids=128, memory=None), ('memory', 'pids')),
                ({'PidsLimit': 128, 'Memory': 268435456}, full | dict(pids=128, memory=268435456), ('pids',)),
                ({'PidsLimit': 2048, 'Memory': 0}, full | dict(pids=None, memory=None), ()),
                ({'PidsLimit': -1, 'Memory': 0}, full | dict(pids=None, memory=1), ()),
                ({'PidsLimit': 128, 'Memory': 0}, full | dict(pids='128', memory=None), ('pids',)),
                ({'PidsLimit': -1, 'Memory': 0}, full | dict(pids=None, memory=None), ('cpu',))):
            with self.subTest(config=config, effective=effective, enforced=enforced), self.assertRaises(ValueError):
                hardening.verify(config, effective, enforced)

    def test_start_fails_closed_on_identity_hardening_and_invalid_results(self):
        cases = [({'FAKE_READY': 'wrong-policy guard=' + DIGEST + f' mux={MUX_PROTOCOL} tls=' + TLS_ENFORCEMENT},
                  'identity mismatch'),
                 ({'FAKE_READY': f'{POLICY_IDENTITY} guard={DIGEST} mux={MUX_PROTOCOL} tls=tls-clienthello-sni-v1'},
                  'identity mismatch'),
                 ({'FAKE_CONFIG': '{"PidsLimit":0,"Memory":268435456}'}, 'proxy hardening unavailable'),
                 ({'FAKE_EFFECTIVE': '{"pids":129}'}, 'proxy hardening unavailable'),
                 ({'FAKE_FAIL': 'inspect'}, 'cannot inspect proxy resource budgets'),
                 ({'FAKE_FAIL': 'exec'}, 'cannot verify effective proxy hardening')]
        for case, message in cases:
            with self.subTest(case=case):
                env = self.ready_env(case.get('FAKE_READY')) | {k: v for k, v in case.items() if k != 'FAKE_READY'}
                shutil.rmtree(self.session)
                self.session.mkdir(mode=0o700)
                result = self.start(env=env, text=True)
                self.assertEqual(result.returncode, 1, result.stderr)
                self.assertIn(message, result.stderr)
                self.assertEqual(result.stdout, '')
                self.assertTrue((self.session / 'proxy.id').exists())

    def test_start_rejects_invalid_identity_and_keeps_engine_status(self):
        result = self.start(env={'FAKE_CREATED': 'not-an-id'}, text=True)
        self.assertEqual(result.returncode, 1)
        self.assertIn('invalid egress proxy container ID', result.stderr)
        self.assertTrue((self.session / 'proxy.pending').exists())
        shutil.rmtree(self.session)
        self.session.mkdir(mode=0o700)
        result = self.start(env={'FAKE_FAIL': 'create'}, text=True)
        self.assertEqual(result.returncode, 17)
        self.assertEqual(result.stdout, '')

    def test_start_readiness_deadline_is_bounded(self):
        # A running proxy, or one whose state cannot be read, keeps the deadline report.
        for env in ({}, {'FAKE_STATE_STATUS': '125'}):
            with self.subTest(env=env):
                Path(str(self.log)).unlink(missing_ok=True)
                shutil.rmtree(self.session); self.session.mkdir(mode=0o700)
                started = time.monotonic()
                result = self.start(env=env, text=True)
                self.assertEqual(result.returncode, 1)
                self.assertIn('readiness deadline expired', result.stderr)
                self.assertNotIn('exited before readiness', result.stderr)
                self.assertLess(time.monotonic() - started, 15)
                states = [call for call in self.engine_calls()
                          if call[0] == 'inspect' and '{{.State.Status}} {{.State.ExitCode}}' in call]
                # At most one bounded state query every half second.
                self.assertTrue(10 <= len(states) <= 21, len(states))

    def test_start_reports_a_proxy_that_exits_before_readiness(self):
        # support-selinux-egress-sessions, design D4.
        output = ('\n'.join(f'line {n}' for n in range(30)) + '\n\x1b[31mPermissionError: [Errno 13] '
                  "Permission denied: '/config/manifest.json'\x1b[0m\r\n" + 'x' * 1000 + '\n\x07')
        started = time.monotonic()
        result = self.start(env={'FAKE_STATE': 'exited 1', 'FAKE_LOGS': output}, text=True)
        elapsed = time.monotonic() - started
        self.assertEqual(result.returncode, 1, result.stderr)
        self.assertLess(elapsed, 3)
        lines = [line for line in result.stderr.splitlines() if 'exited before readiness' in line]
        self.assertEqual(len(lines), 1, result.stderr)
        report = lines[0]
        self.assertIn('egress proxy exited before readiness (status 1); last output: ', report)
        self.assertIn("[31mPermissionError: [Errno 13] Permission denied: '/config/manifest.json'[0m", report)
        self.assertNotIn('\x1b', report)
        self.assertNotIn('\x07', report)
        # The last 20 lines: line 13 to 29, the error, the long line and the bell line.
        self.assertNotIn('line 12 |', report)
        self.assertIn('last output: line 13 |', report)
        self.assertIn(' | ' + 'x' * 300, report)
        self.assertNotIn('x' * 301, report)
        self.assertNotIn('readiness deadline expired', result.stderr)
        self.assertEqual((self.session / 'proxy.id').read_text(), PROXY + '\n')
        logs = [call for call in self.engine_calls() if call[0] == 'logs']
        self.assertEqual(logs, [['logs', '--tail', '20', PROXY]])
        # The record stays bounded however long the output is.
        Path(str(self.log)).unlink(missing_ok=True)
        shutil.rmtree(self.session); self.session.mkdir(mode=0o700)
        result = self.start(env={'FAKE_STATE': 'dead 137', 'FAKE_LOGS': ('y' * 299 + '\n') * 40}, text=True)
        report = next(line for line in result.stderr.splitlines() if 'exited before readiness' in line)
        self.assertIn('(status 137)', report)
        self.assertLessEqual(len(report.split('last output: ', 1)[1]), 2048)

    def test_interrupted_start_group_is_terminated_and_stop_recovers_ownership(self):
        process = subprocess.Popen([sys.executable, '-I', str(self.install / 'network/session.py'), 'start',
                                    *self.network(), *self.provider, '--session', str(self.session),
                                    '--guard-digest', DIGEST], env=self.env | {'FAKE_STALL': 'create'},
                                   stdout=subprocess.PIPE, stderr=subprocess.PIPE)
        marker = Path(str(self.log) + '.stalled')
        deadline = time.monotonic() + 10
        while not marker.exists() and time.monotonic() < deadline:
            time.sleep(0.02)
        self.assertTrue(marker.exists(), 'start did not reach proxy creation')
        stalled = int(marker.read_text())
        self.assertEqual(os.getpgid(stalled), process.pid, 'engine client must share the helper process group')
        os.killpg(process.pid, signal.SIGTERM)
        time.sleep(0.1)
        os.killpg(process.pid, signal.SIGKILL)
        process.communicate(timeout=5)
        deadline = time.monotonic() + 2
        while not process_gone_or_zombie(stalled) and time.monotonic() < deadline:
            time.sleep(0.02)
        self.assertTrue(process_gone_or_zombie(stalled))
        self.assertTrue((self.session / 'proxy.pending').exists())
        self.log.unlink()
        result = self.stop()
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual([call[0] for call in self.calls()], ['inspect', 'rm'])
        self.assertEqual(self.calls()[-1][-1], PROXY)

    # stop ----------------------------------------------------------------------

    def test_stop_recovers_only_confirmed_owned_proxies(self):
        cases = (
            ('known', {}, ['rm']),
            ('pending-cid', {}, ['inspect', 'rm']),
            ('pending-label', {'FAKE_RECOVERY': PROXY}, ['ps', 'inspect', 'rm']),
            ('pending-none', {}, ['ps']),
            ('foreign', {'FAKE_OWNER': 'session.other'}, ['inspect']),
            ('never-started', {}, []),
        )
        for name, env, expected in cases:
            with self.subTest(case=name):
                shutil.rmtree(self.session)
                self.session.mkdir(mode=0o700)
                self.log.unlink(missing_ok=True)
                if name == 'known':
                    (self.session / 'proxy.id').write_text(PROXY + '\n')
                elif name != 'never-started':
                    (self.session / 'proxy.pending').touch()
                if name in ('pending-cid', 'foreign'):
                    (self.session / 'proxy.cid').write_text(PROXY + '\n')
                result = self.stop(env=env)
                self.assertEqual([call[0] for call in self.calls()], expected, result.stderr)
                if 'rm' in expected:
                    self.assertEqual(self.calls()[-1], ['rm', '--force', '--time', '0', '--ignore', PROXY])
                if name == 'foreign':
                    self.assertIn('could not confirm recovered proxy ownership', result.stderr)
                    self.assertIn('container=' + 'a' * 64, result.stderr)

    def test_stop_respects_the_remaining_deadline(self):
        (self.session / 'proxy.id').write_text(PROXY + '\n')
        result = self.stop(deadline=3)
        self.assertEqual(result.returncode, 1)
        self.assertIn('deadline exhausted before rm', result.stderr)
        self.assertFalse(self.calls())
        started = time.monotonic()
        result = self.stop(deadline=8, env={'FAKE_STALL': 'rm'})
        self.assertEqual(result.returncode, 1)
        self.assertLess(time.monotonic() - started, 6)
        self.assertIn('cleanup rm failed or timed out', result.stderr)
        self.assertIn('proxy=' + PROXY, result.stderr)
        stalled = int(Path(str(self.log) + '.stalled').read_text())
        self.assertTrue(process_gone_or_zombie(stalled))

    def test_process_gone_or_zombie_handles_vanishing_stat_and_spaced_comm(self):
        fake_proc = self.base / 'fake-proc'
        fake_proc.mkdir()
        # Missing /proc/<pid>/stat (reaped between exists() and read_text()) counts as gone.
        self.assertTrue(process_gone_or_zombie(999999, proc_root=fake_proc))
        # Zombie with spaces and parentheses in comm.
        zombie_dir = fake_proc / '42'
        zombie_dir.mkdir()
        (zombie_dir / 'stat').write_text('42 (my worker (1)) Z 1 42 42 0 -1\n')
        self.assertTrue(process_gone_or_zombie(42, proc_root=fake_proc))
        # Running/sleeping process with spaces in comm is not gone.
        alive_dir = fake_proc / '43'
        alive_dir.mkdir()
        (alive_dir / 'stat').write_text('43 (my worker) S 1 43 43 0 -1\n')
        self.assertFalse(process_gone_or_zombie(43, proc_root=fake_proc))

    def test_fake_control_binds_proxy_socket_under_deep_path_exceeding_af_unix_limit(self):
        if not unix_sockets_available():
            self.skipTest('AF_UNIX unavailable; run on the host')
        deep_session = self.base / ('deep-segment-' * 9) / 'session.deep'
        deep_session.mkdir(parents=True, mode=0o700)
        socket_path = deep_session / 'transport/proxy.sock'
        self.assertGreater(len(str(socket_path).encode()), 108)
        result = subprocess.run(
            [sys.executable, '-I', str(self.install / 'network/control.py'), 'snapshot',
             '--session', str(deep_session)],
            env=self.env | {'FAKE_READY': 'ready'}, capture_output=True, text=True, timeout=15)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertTrue(socket_path.is_socket())

    def test_stop_prints_the_sanitized_diagnostics_tail(self):
        (self.session / 'logs').mkdir()
        (self.session / 'logs/denials.jsonl').write_text(''.join(f'{{"n": {n}}}\n' for n in range(25)))
        result = self.stop()
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn(PROFILE.message_prefix + 'recent protected egress diagnostics (sanitized)', result.stderr)
        self.assertIn('{"n": 24}', result.stderr)
        self.assertIn('{"n": 5}', result.stderr)
        self.assertNotIn('{"n": 4}\n', result.stderr)

    # agent-args ----------------------------------------------------------------

    def test_agent_arguments_for_each_mode_are_exact(self):
        command = ('/usr/local/bin/agent', '-p', 'hello world', '', 'line\nbreak', '--help', '--')
        options, args, stderr = self.agent_args('offline', command=command)
        self.assertEqual(args, ['--offline', '--', *command])
        self.assertIn(f'guard={self.guard_digest()} abi-min=3 filter={GUARD_FILTERS[ARCH]} mux={MUX_PROTOCOL}', stderr)
        for option in ('--network=none', '--pid=private', '--ipc=private', '--cap-drop=all',
                       '--security-opt=no-new-privileges'):
            self.assertIn(option, options)
        self.assertEqual(set(self.staged(options)), {'/opt/hull-egress/guard', '/etc/resolv.conf'})
        self.assertEqual(options[-2:], ['--entrypoint', '/opt/hull-egress/guard'])
        self.assertEqual([options[i + 1] for i, value in enumerate(options) if value == '--unsetenv'],
                         ['HTTP_PROXY', 'HTTPS_PROXY', 'NO_PROXY', 'ALL_PROXY',
                          'http_proxy', 'https_proxy', 'no_proxy', 'all_proxy'])
        self.assertNotIn(f'{self.session}/transport:/run/hull-egress:ro', options)
        options, args, _ = self.agent_args('provider', command=('/bin/bash',))
        self.assertEqual(args, ['--provider', '--', '/usr/bin/python3', '-I', '/opt/hull-egress/relay.py',
                                '/bin/bash'])
        for option in (f'{self.session}/transport:/run/hull-egress:ro',
                       'HTTP_PROXY=http://127.0.0.1:18080', 'https_proxy=http://127.0.0.1:18080',
                       'NO_PROXY=localhost,127.0.0.1,::1', 'no_proxy=localhost,127.0.0.1,::1'):
            self.assertIn(option, options)
        self.assertGreater(options.index('HTTP_PROXY=http://127.0.0.1:18080'),
                           options.index('--unsetenv'))
        self.assertFalse(self.calls())

    def test_mirror_sessions_run_both_listeners_with_the_proxy_variables(self):
        (self.session / 'mirror.json').write_text('{"schema": 1, "profiles": {}}')
        for mode in ('mirror', 'provider'):
            with self.subTest(mode=mode):
                options, args, _ = self.agent_args(mode, command=('/bin/bash',))
                # One relay mode opens the CONNECT frontend (18080) and the loopback mirror (18081).
                self.assertEqual(args, [f'--{mode}', '--', '/usr/bin/python3', '-I', '/opt/hull-egress/relay.py',
                                        '--mirror-with-provider', '/bin/bash'])
                environment = [options[i + 1] for i, value in enumerate(options) if value == '--env']
                for value in ('HTTP_PROXY=http://127.0.0.1:18080', 'HTTPS_PROXY=http://127.0.0.1:18080',
                              'http_proxy=http://127.0.0.1:18080', 'https_proxy=http://127.0.0.1:18080',
                              'NO_PROXY=localhost,127.0.0.1,::1', 'no_proxy=localhost,127.0.0.1,::1'):
                    self.assertIn(value, environment)
                self.assertFalse([value for value in environment if value.upper().startswith('ALL_PROXY=')])
                # Inherited and image values are cleared before the session's own are set.
                self.assertLess(max(i for i, value in enumerate(options) if value == '--unsetenv'),
                                options.index('HTTP_PROXY=http://127.0.0.1:18080'))
        options, args, _ = self.agent_args('offline', command=('/bin/bash',))
        self.assertEqual(args, ['--offline', '--', '/bin/bash'])
        self.assertFalse([value for value in options if 'PROXY=' in value.upper()])
        self.assertEqual(len([value for value in options if value == '--unsetenv']), 8)

    def test_relay_opens_the_mirror_listener_only_for_the_mirror_switch(self):
        sys.path.insert(0, str(NETWORK))
        import relay
        self.assertEqual(relay.listeners(['--mirror-with-provider', '/bin/bash', '-c', 'x']),
                         (True, ['/bin/bash', '-c', 'x']))
        self.assertEqual(relay.listeners(['/bin/bash']), (False, ['/bin/bash']))
        # The retired mirror-only switch is no relay mode: it would be the application path.
        self.assertEqual(relay.listeners(['--mirror-only', '/bin/bash']), (False, ['--mirror-only', '/bin/bash']))
        self.assertNotIn('--mirror-only', (NETWORK / 'relay.py').read_text())

    def test_probe_arguments_ignore_application_commands(self):
        probe = ['--probe', '--token', TOKEN, '--workspace', str(self.base / 'workspace'),
                 '--qualification-input', str(self.base / 'input/input.json'), '--tls']
        options, args, _ = self.agent_args('provider', *probe, command=('touch', 'agent-started'))
        self.assertEqual(args, ['--provider', '--', '/usr/bin/python3', '-I', '/opt/hull-egress/relay.py',
                                '/usr/bin/python3', '-I', '/opt/hull-egress/qualification_probe.py', 'probe'])
        self.assertIn(PROFILE.label('qualification') + '=' + TOKEN, options)
        self.assertIn(f'{self.base}/input/cert.pem:/opt/hull-egress/qualification-cert.pem:ro', options)
        for target in ('/workspace', '/shared-state', '/isolated-home', '/worktree-parent'):
            self.assertIn(f'{self.base}/workspace:{target}:rw', options)
        probe, _ = self.offline_fixture('shared')
        guard = self.install / 'network/bin/hull-egress-guard'
        digest = hashlib.sha256(guard.read_bytes()).hexdigest()
        options, args, _ = self.agent_args('offline', *probe, '--token', TOKEN, command=(), digest=digest)
        self.assertEqual(args, ['--offline', '--', '/usr/bin/python3', '-I',
                                '/opt/hull-egress/qualification_probe.py', 'probe'])
        self.assertNotIn('--tls', options)
        private_mounts = [value.rsplit(':', 2) for value in options if value.endswith(':ro,Z')]
        phase = Path(probe[2]).parent
        self.assertEqual({target for _, target, _ in private_mounts}, {
            '/opt/hull-egress/qualification.json', '/opt/hull-egress/qualification_probe.py',
            '/opt/hull-egress/qualification_runtime.py', '/opt/hull-egress/guard', '/etc/resolv.conf',
        })
        for source, target, _ in private_mounts:
            source = Path(source)
            self.assertEqual(source.parent.parent, phase)
            if target == '/opt/hull-egress/guard':
                self.assertEqual(source.read_bytes(), guard.read_bytes())
                self.assertEqual(source.stat().st_mode & 0o777, 0o500)
        # The offline probe keeps its own staging inside the fixture.
        self.assertFalse(any(self.last_stage.iterdir()))
        rejected = self.helper('agent-args', '--installation', str(self.install), '--mode', 'offline',
                               '--session', str(self.session), '--stage', str(self.stage()),
                               '--guard-digest', DIGEST, *probe, '--token', TOKEN, '--')
        self.assertNotEqual(rejected.returncode, 0)
        self.assertIn(b'guard digest changed after preflight', rejected.stderr)
        self.assertEqual(rejected.stdout, b'')

    def test_offline_probe_accepts_only_fresh_state_inside_current_fixture(self):
        for layout in ('shared', 'isolated'):
            with self.subTest(layout=layout):
                probe, writable = self.offline_fixture(layout)
                prepared = self.prepare('offline', *probe, writable=writable)
                self.assertEqual(prepared.returncode, 0, prepared.stderr)
                # Disposable probe guest cache and scratch directories strictly inside
                # phase/home/.cache/hull/projects and phase/home/.local/state/hull/scratch are admitted.
                phase = Path(probe[2]).parent
                home = phase / 'home'
                home.mkdir(mode=0o700, exist_ok=True)
                home.chmod(0o700)
                cache_dir = home / '.cache' / 'hull' / 'projects' / ('a' * 64) / layout / 'shared'
                scratch_work = home / '.local' / 'state' / 'hull' / 'scratch' / 'session.probe1234567' / 'work'
                for path in (cache_dir, scratch_work):
                    cur = home
                    for part in path.relative_to(home).parts:
                        cur = cur / part
                        cur.mkdir(mode=0o700, exist_ok=True)
                        cur.chmod(0o700)
                # Owner metadata file inside session.<token> (parent of work/) must not reject work/.
                owner_file = scratch_work.parent / 'owner'
                owner_file.write_text('12345-67890\n')
                owner_file.chmod(0o600)
                prepared = self.prepare('offline', *probe, writable=[*writable, scratch_work, cache_dir])
                self.assertEqual(prepared.returncode, 0, prepared.stderr)
                # Duplicate guest paths are rejected.
                rejected = self.prepare('offline', *probe, writable=[*writable, scratch_work, scratch_work])
                self.assertNotEqual(rejected.returncode, 0)
                self.assertIn(b'duplicate guest paths', rejected.stderr)
                # Root directories themselves or paths outside hull/projects and hull/scratch are rejected.
                for bad_extra in (home / '.cache' / 'hull' / 'projects',
                                  home / '.local' / 'state' / 'hull' / 'scratch',
                                  home / '.cache' / 'other'):
                    bad_extra.mkdir(mode=0o700, parents=True, exist_ok=True)
                    rejected = self.prepare('offline', *probe, writable=[*writable, bad_extra])
                    self.assertNotEqual(rejected.returncode, 0)
                    self.assertIn(b'state must belong to the current fixture', rejected.stderr)
                # Non-empty regular file or non-private directory inside probe guest cache is rejected.
                (cache_dir / 'stale').write_text('x')
                rejected = self.prepare('offline', *probe, writable=[*writable, cache_dir])
                self.assertNotEqual(rejected.returncode, 0)
                self.assertIn(b'fresh private directories', rejected.stderr)
                (cache_dir / 'stale').unlink()
                cache_dir.chmod(0o755)
                rejected = self.prepare('offline', *probe, writable=[*writable, cache_dir])
                self.assertNotEqual(rejected.returncode, 0)
                self.assertIn(b'fresh private directories', rejected.stderr)
                cache_dir.chmod(0o700)
                # Symlink inside probe guest root pointing elsewhere is rejected.
                unrelated = self.base / 'persistent-state'
                unrelated.mkdir(mode=0o700, exist_ok=True)
                link_cache = home / '.cache' / 'hull' / 'projects' / 'escape'
                link_cache.symlink_to(unrelated, target_is_directory=True)
                rejected = self.prepare('offline', *probe, writable=[*writable, link_cache])
                self.assertNotEqual(rejected.returncode, 0)
                self.assertIn(b'canonical scratch paths', rejected.stderr)
                link_cache.unlink()
                rejected = self.prepare('offline', *probe, writable=[*writable[:-1], unrelated])
                self.assertIn(b'state must belong to the current fixture', rejected.stderr)
                (writable[-1] / 'alias').symlink_to(unrelated, target_is_directory=True)
                rejected = self.prepare('offline', *probe, writable=writable)
                self.assertIn(b'fresh private directories', rejected.stderr)

    def test_offline_fixture_state_admits_probe_guest_cache_and_scratch_only(self):
        import session as session_mod
        for layout in ('shared', 'isolated'):
            with self.subTest(layout=layout):
                probe, writable = self.offline_fixture(layout)
                phase = Path(probe[2]).parent
                home = phase / 'home'
                home.mkdir(mode=0o700, exist_ok=True)
                home.chmod(0o700)
                base_writable = [str(p) for p in writable]
                # Base state alone passes.
                session_mod.offline_fixture_state(phase, base_writable)
                # Disposable probe guest cache and scratch directories pass.
                cache_shared = home / '.cache' / 'hull' / 'projects' / ('a' * 64) / layout / 'shared'
                scratch_work = home / '.local' / 'state' / 'hull' / 'scratch' / 'session.probe1234567' / 'work'
                for path in (cache_shared, scratch_work):
                    cur = home
                    for part in path.relative_to(home).parts:
                        cur = cur / part
                        cur.mkdir(mode=0o700, exist_ok=True)
                        cur.chmod(0o700)
                (scratch_work.parent / 'owner').write_text('12345-67890\n')
                (scratch_work.parent / 'owner').chmod(0o600)
                session_mod.offline_fixture_state(phase, [*base_writable, str(scratch_work), str(cache_shared)])
                # Duplicate guest path is refused.
                with self.assertRaisesRegex(session_mod.Exit, 'duplicate guest paths'):
                    session_mod.offline_fixture_state(phase, [*base_writable, str(scratch_work), str(scratch_work)])
                # Root directories or paths outside hull/projects and hull/scratch are refused.
                for bad in (home / '.cache' / 'hull' / 'projects',
                            home / '.local' / 'state' / 'hull' / 'scratch',
                            home / '.cache' / 'other'):
                    bad.mkdir(mode=0o700, parents=True, exist_ok=True)
                    with self.assertRaisesRegex(session_mod.Exit, 'state must belong to the current fixture'):
                        session_mod.offline_fixture_state(phase, [*base_writable, str(bad)])
                # Regular file or group/world permissions inside guest cache are refused.
                (cache_shared / 'file').write_text('x')
                with self.assertRaisesRegex(session_mod.Exit, 'fresh private directories'):
                    session_mod.offline_fixture_state(phase, [*base_writable, str(cache_shared)])
                (cache_shared / 'file').unlink()
                cache_shared.chmod(0o755)
                with self.assertRaisesRegex(session_mod.Exit, 'fresh private directories'):
                    session_mod.offline_fixture_state(phase, [*base_writable, str(cache_shared)])
                cache_shared.chmod(0o700)
                # Symlink inside probe guest cache root is refused.
                outside = self.base / f'outside-{layout}'
                outside.mkdir(mode=0o700, exist_ok=True)
                escape = home / '.cache' / 'hull' / 'projects' / 'escape'
                escape.symlink_to(outside, target_is_directory=True)
                with self.assertRaisesRegex(session_mod.Exit, 'canonical scratch paths'):
                    session_mod.offline_fixture_state(phase, [*base_writable, str(escape)])
                escape.unlink()

    def test_restricted_sessions_require_an_application(self):
        result = self.helper('agent-args', '--installation', str(self.install), '--mode', 'offline',
                             '--session', str(self.session), '--stage', str(self.stage()),
                             '--guard-digest', self.guard_digest(), '--')
        self.assertNotEqual(result.returncode, 0)
        self.assertIn(b'restricted sessions require an application command', result.stderr)
        self.assertEqual(result.stdout, b'')

    def test_release_files_are_staged_copies_in_every_mode(self):
        # support-enforcing-selinux-sessions, design D1: no release file is mounted
        # from the installation, whose labels confined containers may not map or read.
        (self.session / 'mirror.json').write_text('{"schema": 1, "profiles": {}}')
        common = {'/opt/hull-egress/guard': ('bin/hull-egress-guard', 0o500),
                  '/etc/resolv.conf': ('resolv.conf', 0o400)}
        relay = {f'/opt/hull-egress/{name}': (name, 0o400) for name in ('relay.py', 'mux.py', 'revisions.py')}
        probe = {f'/opt/hull-egress/{name}': (name, 0o400)
                 for name in ('qualification_probe.py', 'qualification_runtime.py')}
        qualification = ['--probe', '--token', TOKEN, '--workspace', str(self.base / 'workspace'),
                         '--qualification-input', str(self.base / 'input/input.json')]
        for mode, extra, expected in (('offline', (), common), ('mirror', (), common | relay),
                                      ('provider', (), common | relay),
                                      ('mirror', qualification, common | relay | probe),
                                      ('provider', qualification, common | relay | probe)):
            with self.subTest(mode=mode, probe=bool(extra)):
                options, _, _ = self.agent_args(mode, *extra)
                staged = self.staged(options)
                # Client files form one read-only directory in the stage (project-egress-acl).
                client = staged.pop('/opt/hull-egress/client', None)
                if mode != 'offline':
                    self.assertEqual(client, self.last_stage / 'client')
                    self.assertEqual(sorted(path.name for path in client.iterdir()),
                                     ['acl-routes', 'acl-tunnels', 'hull-fetch'])
                    self.assertEqual((client / 'hull-fetch').read_bytes(), (self.install / 'network/hull-fetch').read_bytes())
                    self.assertEqual((client / 'hull-fetch').stat().st_mode & 0o777, 0o500)
                    for name in ('acl-routes', 'acl-tunnels'):
                        self.assertEqual((client / name).read_text(), '')
                        self.assertEqual((client / name).stat().st_mode & 0o777, 0o400)
                    staged_names = sorted([*(source.name for source in staged.values()), 'client'])
                else:
                    self.assertIsNone(client)
                    staged_names = sorted(source.name for source in staged.values())
                self.assertEqual(set(staged), set(expected))
                for target, (name, mode_bits) in expected.items():
                    source = staged[target]
                    self.assertEqual(source.parent, self.last_stage)
                    self.assertEqual(source.read_bytes(), (self.install / 'network' / name).read_bytes())
                    self.assertEqual(source.stat().st_mode & 0o777, mode_bits)
                self.assertEqual(sorted(path.name for path in self.last_stage.iterdir()), staged_names)
                self.assertFalse([value for value in options if str(self.install) in value])
                self.assertFalse(any(value.endswith((':ro,z', ':rw,z', ':rw,Z')) for value in options))
        self.assertFalse(self.calls())

    def test_acl_snapshot_reaches_the_proxy_read_only(self):
        self.acl_session()
        result = self.helper('start', *self.network(), '--mode', 'mirror', '--proxy-image', 'd' * 64,
                             '--runtime', str(self.runtime), '--session', str(self.session),
                             '--guard-digest', DIGEST, env=self.ready_env(), text=True)
        self.assertEqual(result.returncode, 0, result.stderr)
        control = [call for call in self.calls() if call[:2] == ['control', 'snapshot']][0]
        self.assertEqual(control[control.index('--acl-config') + 1], str(self.session / 'acl.json'))
        self.assertGreater(control.index('--acl-config'), control.index('--mirror-config'))
        create = next(call for call in self.engine_calls() if call[0] == 'create')
        volumes = [create[i + 1] for i, value in enumerate(create) if value == '--volume']
        # The proxy reads the validated copy under its read-only /config; only its logs are writable.
        self.assertIn(f'{self.session}/config:/config:ro', volumes)
        self.assertEqual([volume for volume in volumes if volume.endswith(':rw')],
                         [f'{self.session}/transport:/transport:rw', f'{self.session}/logs:/logs:rw'])

    def test_mirror_tls_probe_requires_the_gate_connect_fixture(self):
        # design D5 of add-acl-tunnel-grants: the mirror qualification proxy gets the
        # gate's isolated fixture destination, never a policy file or a project grant.
        qualification = self.base / 'qualification-mirror'
        qualification.mkdir(mode=0o700)
        (qualification / 'input.json').write_text('{"mirror": true}\n')
        (qualification / 'cert.pem').write_text('fixture certificate\n')
        args = ('start', *self.network(), '--mode', 'mirror', '--proxy-image', 'd' * 64,
                '--runtime', str(self.runtime), '--session', str(self.session), '--guard-digest', DIGEST,
                '--probe', '--token', TOKEN, '--tls', '--workspace', str(self.base / 'workspace'),
                '--qualification-input', str(qualification / 'input.json'))
        result = self.helper(*args, env=self.ready_env(), text=True)
        self.assertNotEqual(result.returncode, 0)
        self.assertFalse([call for call in self.engine_calls() if call[0] == 'create'])
        (qualification / 'connect.json').write_text('{}\n')
        shutil.rmtree(self.session)
        self.session.mkdir(mode=0o700)
        result = self.helper(*args, env=self.ready_env(), text=True)
        self.assertEqual(result.returncode, 0, result.stderr)
        create = next(call for call in self.engine_calls() if call[0] == 'create')
        self.assertIn(f'{qualification}:/qualification:ro', create)
        self.assertIn('EGRESS_MODE=mirror', create)
        self.assertEqual([value for value in create if value.startswith('EGRESS_PROFILE=')], ['EGRESS_PROFILE='])

    def acl_session(self):
        sys.path.insert(0, str(NETWORK))
        import mirror_policy
        (self.session / 'mirror.json').write_text('{"schema": 1, "profiles": {}}')
        acls = [mirror_policy.acl_entry('github.com/octo-org/docs-site'),
                mirror_policy.acl_entry('https://docs.test:8443/v2/')]
        tunnels = [mirror_policy.tunnel_entry('github.com'), mirror_policy.tunnel_entry('api.example.org')]
        (self.session / 'acl.json').write_text(json.dumps({'schema': 1, 'acls': acls, 'tunnels': tunnels}))
        return acls

    def test_acl_routes_reach_the_agent_only_as_a_read_only_client_file(self):
        acls = self.acl_session()
        for mode in ('mirror', 'provider'):
            with self.subTest(mode=mode):
                options, _, _ = self.agent_args(mode)
                client = self.last_stage / 'client'
                self.assertEqual((client / 'acl-routes').read_text(),
                                 'raw.githubusercontent.com 443 /octo-org/docs-site/\n'
                                 'github.com 443 /octo-org/docs-site/archive/\n'
                                 'codeload.github.com 443 /octo-org/docs-site/\n'
                                 'docs.test 8443 /v2/\n')
                self.assertEqual((client / 'acl-tunnels').read_text(), 'github.com\napi.example.org\n')
                for name in ('acl-routes', 'acl-tunnels'):
                    self.assertEqual((client / name).stat().st_mode & 0o777, 0o400)
                volumes = [options[i + 1] for i, value in enumerate(options) if value == '--volume']
                self.assertIn(f'{client}:/opt/hull-egress/client:ro,Z', volumes)
                # No ACL input, store or snapshot is mounted, let alone writable, in the agent.
                # Only the part below the test directory names a source: HULL_TEST_TMPDIR may contain 'acl'.
                self.assertFalse([volume for volume in volumes
                                  if 'acl' in volume.rsplit(':', 2)[0].removeprefix(str(self.base)).lower()
                                  or str(self.session) + '/' in volume and 'transport' not in volume])
                self.assertFalse([volume for volume in volumes if volume.rsplit(':', 1)[-1].startswith('rw')])
        for content in ({'schema': 1, 'acls': [dict(acls[0], routes=[])]},
                        {'schema': 1, 'acls': [], 'tunnels': [{'id': '00000000', 'host': 'github.com'}]}):
            with self.subTest(content=content):
                (self.session / 'acl.json').write_text(json.dumps(content))
                result = self.helper('agent-args', '--installation', str(self.install), '--mode', 'mirror',
                                     '--session', str(self.session), '--stage', str(self.stage()),
                                     '--guard-digest', self.guard_digest(), '--', '/bin/true')
                self.assertNotEqual(result.returncode, 0)

    def test_sessions_refuse_a_guard_changed_after_preflight(self):
        stage = self.stage()
        result = self.helper('agent-args', '--installation', str(self.install), '--mode', 'offline',
                             '--session', str(self.session), '--stage', str(stage), '--guard-digest', DIGEST,
                             '--', '/bin/bash')
        self.assertNotEqual(result.returncode, 0)
        self.assertIn(b'session guard digest changed after preflight', result.stderr)
        self.assertEqual(result.stdout, b'')

    def test_release_stage_must_be_fresh_private_and_beside_the_installation(self):
        valid = self.stage()
        outside = self.runtime / valid.name
        outside.mkdir(mode=0o700)
        misnamed = self.base / 'stage'
        misnamed.mkdir(mode=0o700)
        shared = self.stage()
        shared.chmod(0o750)
        used = self.stage()
        (used / 'resolv.conf').write_text('nameserver 192.0.2.1\n')
        alias = self.base / f'.{PROFILE.name}-session.{secrets.token_hex(6)}'
        alias.symlink_to(valid)
        for stage in (outside, misnamed, shared, used, alias, self.base / f'.{PROFILE.name}-session.missing00000'):
            with self.subTest(stage=stage.name, parent=stage.parent.name):
                before = sorted(path.name for path in stage.iterdir()) if stage.is_dir() else None
                result = self.helper('agent-args', '--installation', str(self.install), '--mode', 'offline',
                                     '--session', str(self.session), '--stage', str(stage),
                                     '--guard-digest', self.guard_digest(), '--', '/bin/bash')
                self.assertNotEqual(result.returncode, 0)
                self.assertEqual(result.stdout, b'')
                self.assertEqual(sorted(path.name for path in stage.iterdir()) if stage.is_dir() else None, before)
        self.assertFalse(any(valid.iterdir()))
        missing = self.helper('agent-args', '--installation', str(self.install), '--mode', 'offline',
                              '--session', str(self.session), '--guard-digest', self.guard_digest(), '--', '/bin/bash')
        self.assertNotEqual(missing.returncode, 0)
        self.assertEqual(missing.stdout, b'')

    def test_trusted_mirror_cache_mounts_proxy_only(self):
        (self.session / 'mirror.json').write_text('{"schema": 1, "profiles": {}}')
        cache_dir = self.base / 'mirror-cache'
        cache_dir.mkdir(mode=0o700)
        # Normal rw mirror cache mounts only in proxy container.
        result = self.helper('start', *self.network(), '--mode', 'mirror', '--proxy-image', 'd' * 64,
                             '--runtime', str(self.runtime), '--session', str(self.session),
                             '--guard-digest', DIGEST, '--mirror-cache', str(cache_dir),
                             env=self.ready_env(), text=True)
        self.assertEqual(result.returncode, 0, result.stderr)
        control = [call for call in self.calls() if call[:2] == ['control', 'snapshot']][0]
        self.assertEqual(control[control.index('--mirror-cache') + 1], str(cache_dir))
        self.assertNotIn('--mirror-cache-readonly', control)
        create = next(call for call in self.engine_calls() if call[0] == 'create')
        volumes = [create[i + 1] for i, value in enumerate(create) if value == '--volume']
        envs = [create[i + 1] for i, value in enumerate(create) if value == '--env']
        self.assertIn(f'{cache_dir}:/cache:rw,nosuid,nodev,noexec', volumes)
        self.assertIn('EGRESS_MIRROR_CACHE=/cache', envs)
        self.assertNotIn('EGRESS_MIRROR_CACHE_RO=1', envs)
        # Read-only mirror cache passes :ro and EGRESS_MIRROR_CACHE_RO=1.
        self.log.unlink()
        session_ro = self.runtime / 'session.fixture67890'
        session_ro.mkdir(mode=0o700)
        (session_ro / 'mirror.json').write_text('{"schema": 1, "profiles": {}}')
        ro_env = self.ready_env() | {'FAKE_OWNER': session_ro.name}
        result_ro = self.helper('start', *self.network(), '--mode', 'mirror', '--proxy-image', 'd' * 64,
                                '--runtime', str(self.runtime), '--session', str(session_ro),
                                '--guard-digest', DIGEST, '--mirror-cache', str(cache_dir),
                                '--mirror-cache-readonly', env=ro_env, text=True)
        self.assertEqual(result_ro.returncode, 0, result_ro.stderr)
        control_ro = [call for call in self.calls() if call[:2] == ['control', 'snapshot']][0]
        self.assertIn('--mirror-cache-readonly', control_ro)
        create_ro = next(call for call in self.engine_calls() if call[0] == 'create')
        volumes_ro = [create_ro[i + 1] for i, value in enumerate(create_ro) if value == '--volume']
        envs_ro = [create_ro[i + 1] for i, value in enumerate(create_ro) if value == '--env']
        self.assertIn(f'{cache_dir}:/cache:ro,nosuid,nodev,noexec', volumes_ro)
        self.assertIn('EGRESS_MIRROR_CACHE=/cache', envs_ro)
        self.assertIn('EGRESS_MIRROR_CACHE_RO=1', envs_ro)

    def test_trusted_mirror_cache_rejects_probes_offline_and_agent_exposure(self):
        (self.session / 'mirror.json').write_text('{"schema": 1, "profiles": {}}')
        cache_dir = self.base / 'mirror-cache'
        cache_dir.mkdir(mode=0o700)
        # agent-args never exposes /cache or EGRESS_MIRROR_CACHE.
        agent_options, _, _ = self.agent_args('mirror')
        self.assertFalse(any('/cache' in opt or 'EGRESS_MIRROR_CACHE' in opt for opt in agent_options))
        # Probes, offline mode, and standalone --mirror-cache-readonly are refused.
        for bad_args in (
            ('prepare', *self.network(), '--mode', 'mirror', '--proxy-image', 'd' * 64,
             '--runtime', str(self.runtime), '--server-version', '4.9.3', '--backend', 'netavark',
             '--endpoint', 'unix:///run/podman.sock', '--engine', 'podman',
             '--probe', '--qualification-input', str(self.base / 'input/input.json'),
             '--workspace', str(self.base / 'workspace'), '--mirror-cache', str(cache_dir)),
            ('prepare', *self.network(), '--mode', 'offline',
             '--server-version', '4.9.3', '--backend', 'netavark',
             '--endpoint', 'unix:///run/podman.sock', '--engine', 'podman',
             '--mirror-cache', str(cache_dir)),
            ('prepare', *self.network(), '--mode', 'mirror', '--proxy-image', 'd' * 64,
             '--runtime', str(self.runtime), '--server-version', '4.9.3', '--backend', 'netavark',
             '--endpoint', 'unix:///run/podman.sock', '--engine', 'podman',
             '--mirror-cache-readonly'),
        ):
            bad = self.helper(*bad_args)
            self.assertNotEqual(bad.returncode, 0, bad_args)


class ProfileWithoutMethodsTests(unittest.TestCase):
    """Provider mode is refused before any engine operation without authentication methods."""
    @classmethod
    def setUpClass(cls):
        cls.root = fixture_root(SHELL_FIXTURE)
        cls.addClassCleanup(shutil.rmtree, cls.root, True)
        cls.log = cls.root / 'podman.log'
        cls.bin = cls.root / 'bin-fake'
        cls.bin.mkdir()
        (cls.bin / 'podman').write_text('#!/bin/sh\necho "$@" >> ' + str(cls.log) + '\nexit 125\n')
        (cls.bin / 'podman').chmod(0o700)

    def run_module(self, *args, env=None):
        environment = {'PATH': str(self.bin) + ':' + os.environ['PATH'], 'HOME': str(self.root)} | (env or {})
        return subprocess.run([sys.executable, '-I', *map(str, args)], env=environment,
                              capture_output=True, text=True, timeout=30)

    def assert_refused(self, result):
        self.assertEqual(result.returncode, 1, result.stderr)
        self.assertIn(NO_METHODS, result.stderr)
        self.assertEqual(result.stdout, '')
        self.assertFalse(self.log.exists(), 'no engine command may run')

    def test_session_helper_refuses_provider_operations(self):
        helper = self.root / 'network/session.py'
        common = ('--installation', self.root, '--server-version', '4.9.3', '--backend', 'netavark',
                  '--endpoint', 'unix:///run/podman.sock', '--engine', 'podman')
        self.assert_refused(self.run_module(helper, 'prepare', '--mode', 'provider', *common))
        self.assert_refused(self.run_module(helper, 'prepare', '--mode', 'offline', '--policy', self.root, *common))
        self.assert_refused(self.run_module(helper, 'start', '--installation', self.root, '--session', 'a' * 32,
                                            '--guard-digest', 'b' * 64))
        self.assert_refused(self.run_module(helper, 'agent-args', '--installation', self.root, '--mode', 'provider',
                                            '--session', 'a' * 32, '--stage', 'a' * 32, '--guard-digest', 'b' * 64,
                                            '--', 'bash'))

    def test_qualification_refuses_provider(self):
        result = self.run_module(self.root / 'network/qualify.py', 'qualify', env={
            'CONTAINER_HOST': 'unix:///run/podman.sock', 'FIXTURE_SHELL_NETWORK': 'provider'})
        self.assert_refused(result)
        self.assertIn('status=qualification-required', result.stderr)

    def test_toolchain_protection_without_approval_bypass(self):
        profile = agent_profile.load(self.root / agent_profile.PROFILE)
        sys.path.insert(0, str(ROOT / 'setup'))
        import toolchains
        names, prefixes = toolchains.profile_protection(profile)
        self.assertEqual(names, {profile.config_dir_env.lower()})
        self.assertEqual(prefixes, (profile.env_prefix.lower() + '_',))


if __name__ == '__main__':
    unittest.main()
