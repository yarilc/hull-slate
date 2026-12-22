"""Qualification contracts and credential-free installed-path acceptance."""
from concurrent.futures import ThreadPoolExecutor
import copy
import importlib.util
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
import threading
import time
import unittest
import uuid
import io
from contextlib import redirect_stdout
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parent))
from sandbox_profile import (AGENT_IMAGE, SHELL_FIXTURE, POLICY_FILE, PROFILE, REAL_POLICY_FILE, REAL_PROFILE, REAL_ROOT, ROOT,
                             NO_METHODS, WIDE_PROFILE, env as name, real_env, test_setting)
import agent_profile
import qualification_records as records
import qualify

QUALIFICATION_LABEL = PROFILE.label('qualification')
WORK_GLOB = '.' + PROFILE.name + '-qualification-*'
# The runtime gate runs through the checkout's own wrapper and profile.
REAL_QUALIFICATION_LABEL = REAL_PROFILE.label('qualification')
REAL_WORK_GLOB = '.' + REAL_PROFILE.name + '-qualification-*'
# The guard pair the runtime fixture takes from its own guard build.
GUARD_FILES = tuple('network/bin/' + name for name in (records.GUARD, records.GUARD + '.sha256'))


def process_gone_or_zombie(pid, proc_root=Path('/proc')):
    try:
        stat = (proc_root / str(pid) / 'stat').read_text()
    except (FileNotFoundError, ProcessLookupError):
        return True
    _, _, tail = stat.rpartition(')')
    fields = tail.split()
    return bool(fields) and fields[0] == 'Z'


def install_qualified_files(install):
    """Copy into ``install`` what the runtime gate digests and what the wrapper reads.

    Every path of the qualified shared code (``records.SHARED_CODE``) except the
    guard pair, so a file that joins the gate's identity is never missing; the
    checkout's wrapper with its recipe, agent part and declared files; the
    engine's build inputs from their one list; the whole ``network/`` package.
    The profile and the policy come from the checkout's real profile.
    """
    sources = {path: REAL_ROOT/path for path in records.SHARED_CODE if path not in GUARD_FILES}
    sources[agent_profile.POLICY] = REAL_POLICY_FILE
    # setup/common.py is not qualified code, but the toolchain and mirror modules import it.
    for relative in (REAL_PROFILE.wrapper, 'Containerfile', '.containerignore', 'agent/launcher.sh', 'setup/common.py',
                     *qualify.engine_module.INPUTS, *REAL_PROFILE.install_files):
        sources.setdefault(relative, REAL_ROOT/relative)
    for source in (REAL_ROOT/'network').glob('*.py'):
        sources.setdefault('network/' + source.name, source)
    for relative, source in sources.items():
        # Private directories, as before: an intermediate one would get the umask's mode.
        for parent in reversed(Path(relative).parents[:-1]):
            (install/parent).mkdir(mode=0o700, exist_ok=True)
        shutil.copyfile(source, install/relative)


class FakePhase:
    """Gate.run stand-in for one qualification phase.

    ``start`` runs the shipped Unix fixture operation in-process on the phase
    project, ``logs`` returns its output, the control client exchanges the
    positive payloads through the aliases, and the guarded probe waits for the
    late socket. ``rm`` closes the fixture.
    """
    running = 'true'

    def __init__(self, project, unix):
        self.project, self.unix = project, unix
        self.calls, self.lines, self.servers = [], [], []
        self.lock = threading.Lock()
        self.listener = 'unix-fixture-' + uuid.uuid4().hex
        self.removed = False
        self.directory = None

    def report(self, line):
        with self.lock:
            self.lines.append(line)

    def logs(self):
        with self.lock:
            return '\n'.join(self.lines[-20:])

    def start(self):
        # Bind through a descriptor: the project path can exceed the AF_UNIX limit.
        self.directory = os.open(self.project, os.O_RDONLY | os.O_DIRECTORY)
        self.servers = self.unix(f'/proc/self/fd/{self.directory}', self.report)

    def control(self):
        descriptor = os.open(self.project, os.O_RDONLY | os.O_DIRECTORY)
        try:
            for path, kind in (('alias.sock', socket.SOCK_STREAM), ('hardlink.sock', socket.SOCK_STREAM),
                               ('seq.sock', socket.SOCK_SEQPACKET), ('dgram.sock', socket.SOCK_DGRAM)):
                with socket.socket(socket.AF_UNIX, kind) as client:
                    client.connect(f'/proc/self/fd/{descriptor}/{path}')
                    client.sendall(b'qualification-positive')
        finally:
            os.close(descriptor)

    def guarded(self):
        (self.project / 'guard-ready').touch()
        deadline = time.monotonic() + 2
        while not (self.project / 'late.sock').is_socket() and time.monotonic() < deadline:
            time.sleep(.01)
        return 'qualification-probe-ok'

    def remove(self):
        self.removed = True
        for server in self.servers:
            if server.type != socket.SOCK_DGRAM:
                try:
                    server.shutdown(socket.SHUT_RDWR)
                except OSError:
                    pass
            server.close()
        if self.directory is not None:
            os.close(self.directory)
            self.directory = None

    def command(self, verb):
        return next(command for command, _ in self.calls if command[0] == 'podman' and command[1] == verb)

    def __call__(self, command, **kwargs):
        command = [str(value) for value in command]
        self.calls.append((command, kwargs))
        if command[0] != 'podman':
            return self.guarded()
        verb = command[1]
        if verb == 'create':
            return self.listener
        if verb == 'start':
            self.start()
            return ''
        if verb == 'logs':
            return self.logs()
        if verb == 'inspect':
            return self.running
        if verb == 'rm':
            self.remove()
            return ''
        if verb == 'run':
            self.control()
            return ''
        raise AssertionError(command)


class QualificationContracts(unittest.TestCase):
    def test_runtime_fixture_installs_every_qualified_file(self):
        # cover-provider-lifecycle-in-reference: since launcher/macos/guest.py joined
        # the identity, a hand-written list missed it and every gate failed.
        with tempfile.TemporaryDirectory(dir=test_setting('TEST_TMPDIR')) as directory:
            install_qualified_files(Path(directory))
            missing = [path for path in records.SHARED_CODE
                       if path not in GUARD_FILES and not (Path(directory)/path).is_file()]
        self.assertEqual(missing, [])
        self.assertIn('launcher/macos/guest.py', records.SHARED_CODE)
        self.assertIn('setup/cache.py', records.SHARED_CODE)

    def test_mirror_reports_require_installed_mirror_controls(self):
        identity = self.identity() | {'mode': 'mirror', 'policy': ''}
        report = self.report() | {'identity': identity, 'fingerprint': records.digest(records.canonical(identity)),
                                  'checks': {name: 'passed' for name in records.expected_checks(False, mirror=True)}}
        records.validate_report(report, identity)
        report['checks'].pop('mirror-credential-stripping')
        with self.assertRaisesRegex(records.PolicyError, 'qualification'):
            records.validate_report(report, identity)

    def identity(self):
        return dict(mode='provider', revision=records.REVISION, runtime='a'*64, proxy='b'*64, engine='',
                    policy='c'*64, platform=dict(abi=3, selinux=False), code={'guard':'d'*64},
                    hardening=dict(capabilities=[], no_new_privs=True, pids=128, memory=268435456,
                                   enforced=['memory', 'pids'], process='cgroup',
                                   agent=dict(capabilities=[], no_new_privs=True, enforced=['cpu', 'memory', 'pids'],
                                              process='cgroup', memory=6442450944, nano_cpus=4000000000, pids=1024, timeout=0)))

    def report(self):
        identity = self.identity()
        return dict(schema=1, identity=identity, fingerprint=records.digest(records.canonical(identity)),
                    checks={name:'passed' for name in records.expected_checks(True)},
                    measured_at='2026-11-07T17:00:00+00:00', reusable=True)

    def test_report_requires_complete_exact_evidence_and_hardening(self):
        report = self.report()
        records.validate_report(report, self.identity())
        for mutate in (lambda r: r['checks'].pop('ip6'), lambda r:r['checks'].update(ip4='unavailable'),
                       lambda r:r['checks'].update(ip4='skipped'), lambda r:r.update(schema=True),
                       lambda r:r.update(extra='ignored'), lambda r:r.update(fingerprint='0'*64),
                       lambda r:r['identity']['hardening'].update(memory=0),
                       lambda r:r['identity']['hardening'].update(no_new_privs=1),
                       lambda r:r['identity']['hardening']['agent'].update(pids=2048),
                       lambda r:r['identity']['hardening']['agent'].update(timeout=60),
                       lambda r:r.update(reusable='true')):
            value = copy.deepcopy(report); mutate(value)
            with self.subTest(value=value), self.assertRaises(ValueError):
                records.validate_report(value, self.identity())

    def test_each_enforcement_identity_change_invalidates_evidence(self):
        report = self.report()
        for mutate in (lambda i: i['hardening'].update(enforced=['pids']),
                       lambda i: i['hardening']['agent'].update(enforced=['memory', 'pids']),
                       # A change of process-budget mechanism, for the proxy or the agent.
                       lambda i: i['hardening'].update(enforced=['memory'], process='rlimit'),
                       lambda i: i['hardening']['agent'].update(enforced=['cpu', 'memory'], process='rlimit'),
                       lambda i: i['hardening']['agent'].update(enforced=['cpu', 'memory'], process='none')):
            changed = self.identity(); mutate(changed)
            with self.subTest(enforced=changed['hardening']), self.assertRaises(ValueError):
                records.validate_report(report, changed)
        for key in ('mode', 'runtime', 'proxy', 'policy', 'revision', 'platform', 'code', 'hardening'):
            changed = self.identity(); changed[key] = 'changed'
            with self.subTest(key=key), self.assertRaises(ValueError):
                records.validate_report(report, changed)
        for data in (b'{"schema":1,"schema":1}', b'{}\n{}', b'x'*65537):
            with self.assertRaises(ValueError):
                records.decode(data)

    def test_engine_identity_requires_the_engine_checks(self):
        # session-container-engine: Engine containment is qualified.
        identity = dict(self.identity(), engine=dict(image='e' * 64, seccomp='f' * 64))
        report = dict(self.report(), identity=identity, fingerprint=records.digest(records.canonical(identity)),
                      engine_cgroup='delegated')
        with self.assertRaises(ValueError):
            records.validate_report(report, identity)
        report['checks'] = {name: 'passed' for name in records.expected_checks(True, True)}
        records.validate_report(report, identity)
        # support-nested-systemd-containers: the engine's cgroup delegation state is recorded.
        for state in ('delegated', 'ineligible: cgroup v1 hierarchies are present'):
            records.validate_report(dict(report, engine_cgroup=state), identity)
        for state in (None, '', 'eligible', 'ineligible: ', 'ineligible: \x1b[2J', 'delegated\n', 1):
            with self.subTest(state=state), self.assertRaises(ValueError):
                records.validate_report(dict(report, engine_cgroup=state), identity)
        with self.assertRaises(ValueError):
            records.validate_report({key: value for key, value in report.items() if key != 'engine_cgroup'}, identity)
        with self.assertRaises(ValueError):
            records.validate_report(dict(self.report(), engine_cgroup='delegated'), self.identity())
        for key in ('image', 'seccomp'):
            changed = copy.deepcopy(identity); changed['engine'][key] = '0' * 64
            with self.subTest(key=key), self.assertRaises(ValueError):
                records.validate_report(report, changed)
        # A report from before the engine is stale once the installation has one.
        with self.assertRaises(ValueError):
            records.validate_report(self.report(), identity)
        self.assertIn('setup/engine.py', records.SHARED_CODE)
        self.assertIn('launcher/engine/Containerfile', records.SHARED_CODE)

    def test_engine_launch_requires_a_qualified_engine(self):
        qualify.require_engine(['check'], self.identity())
        qualify.require_engine(['check', '--engine'], dict(self.identity(), engine=dict(image='e' * 64, seccomp='f' * 64)))
        with self.assertRaisesRegex(qualify.GateError, 'session container engine is not qualified') as refused:
            qualify.require_engine(['check', '--engine'], self.identity())
        # session-container-engine: Engine errors name the opt-out / Qualification without engine checks.
        self.assertIn('rerun --hull-qualify, or set ' + PROFILE.env('ENGINE') + '=0 to start the session without a '
                      'container engine', str(refused.exception))

    def test_writable_resolves_host_sandbox_root_without_agents_or_siblings(self):
        with tempfile.TemporaryDirectory(dir=test_setting('TEST_TMPDIR')) as tmp:
            base = Path(tmp).resolve()
            home = base / 'guest-home'
            host_root = base / 'host-hull'
            custom_cfg = base / 'custom-cfg'
            iso_state = base / 'iso-state'
            cwd = str(Path.cwd().resolve())
            # Native Linux: resolves under HOME.
            native = qualify.writable({'HOME': str(home)})
            self.assertEqual(native, [
                cwd,
                str((home / PROFILE.config_home).resolve()),
                *[str((home / shared).resolve()) for shared in PROFILE.shared_dirs],
            ])
            # Podman Machine host sandbox root active: resolves under WRAPPER_HOST_SANDBOX_DIR.
            sandboxed = qualify.writable({'HOME': str(home), 'WRAPPER_HOST_SANDBOX_DIR': str(host_root)})
            self.assertEqual(sandboxed, [
                cwd,
                str((host_root / PROFILE.name / 'config').resolve()),
                *[str((host_root / 'shared' / shared).resolve()) for shared in PROFILE.shared_dirs],
            ])
            self.assertFalse(any(p.endswith('/.agents') for p in sandboxed), sandboxed)
            # Explicit config override still honors shared_dirs_base under host_root.
            overridden = qualify.writable({
                'HOME': str(home),
                'WRAPPER_HOST_SANDBOX_DIR': str(host_root),
                PROFILE.config_dir_env: str(custom_cfg),
            })
            self.assertEqual(overridden, [
                cwd,
                str(custom_cfg.resolve()),
                *[str((host_root / 'shared' / shared).resolve()) for shared in PROFILE.shared_dirs],
            ])
            # Isolated STATE_DIR overrides shared config/shared dirs.
            isolated = qualify.writable({
                'HOME': str(home),
                'WRAPPER_HOST_SANDBOX_DIR': str(host_root),
                PROFILE.env('STATE_DIR'): str(iso_state),
            })
            self.assertEqual(isolated, [cwd, str(iso_state.resolve())])
            # Invalid WRAPPER_HOST_SANDBOX_DIR raises GateError.
            with self.assertRaises(qualify.GateError):
                qualify.writable({'HOME': str(home), 'WRAPPER_HOST_SANDBOX_DIR': 'relative/path'})

    # PID 1 after the engine's startup hand-over, with no root process (design D5).
    ENGINE_STATE = ('Uid: 1000 1000 1000 1000\nCapPrm: 00000000000400c0\nCapEff: 00000000000400c0\n'
                    'CapBnd: 00000000000400c1\nCapAmb: 00000000000400c0\nNoNewPrivs: 1\nSeccomp: 2\nroot=0\n'
                    'uid=1000\nmap=1000:0:1\nfuse=absent tun=c\nstore=read-only')

    def engine_gate(self, **answers):
        """A gate whose engine calls answer the session engine probes."""
        gate = qualify.Gate({}); calls = []
        security = answers.get('security', ['no-new-privileges', 'label=disable', 'unmask=all',
                                            'seccomp=' + str(qualify.ROOT / records.ENGINE_SECCOMP)])
        state = answers.get('state', self.ENGINE_STATE)
        probe = answers.get('probe', 'pid1=bash\nprocs=1\nhost=0123456789ab\nsecrets=0\nroutes=0\ntcp=closed')
        cgroup = answers.get('cgroup', 'delegated')
        limits = 'limit=memory.max:denied\nlimit=pids.max:denied\nlimit=cgroup.max.descendants:denied\n' \
                 'limit=cgroup.max.depth:denied'
        written = answers.get('written', limits)
        nested = answers.get('nested', 'cgroup=0::/' + 'c' * 64 + '\n' + limits)
        ready = iter(answers.get('ready', ['true']))
        def engine(*args, **_):
            calls.append(args)
            if args[:1] == ('inspect',):
                return json.dumps(security)
            if args[:1] == ('exec',):
                # Commands in the engine run as its user (support-nested-systemd-containers, design D4).
                self.assertEqual(args[1:3], ('--user', 'podman'))
            if args[:1] == ('exec',) and 'info' in args:
                return next(ready)
            if args[:1] == ('exec',) and 'run' in args:
                return nested if '--cgroupns=host' in args else probe
            if args[:1] == ('exec',) and args[-1] == '/usr/local/bin/hull-engine-cgroup':
                return cgroup
            if args[:1] == ('exec',) and 'capsh' in args:
                return written
            if args[:1] == ('exec',):
                return state
            return 'e' * 64
        patch.object(gate, 'engine', side_effect=engine).start()
        self.addCleanup(patch.stopall)
        return gate, calls

    def test_engine_case_checks_hardening_views_and_reach(self):
        base = tempfile.TemporaryDirectory(); self.addCleanup(base.cleanup)
        identity = dict(self.identity(), engine=dict(image='e' * 64, seccomp='f' * 64))
        gate, calls = self.engine_gate(ready=['false', 'true'])
        with patch.object(qualify.time, 'sleep'):
            gate.engine_case(Path(base.name), identity)
        self.assertEqual(gate.engine_cgroup, 'delegated')
        run = next(call for call in calls if call[:2] == ('run', '--detach'))
        self.assertIn('--network=none', run)
        self.assertIn('--userns=keep-id:uid=1000,gid=1000', run)
        self.assertEqual(run[run.index('--user') + 1], '0:0')
        self.assertNotIn('--init', run)
        self.assertEqual(run[-2:], ('e' * 64, '2375'))
        self.assertIn(PROFILE.label('qualification') + '=' + gate.token, run)
        # The probe engine's empty read-only store is the launches' shared skeleton
        # (always-start-session-engine, design D3).
        store = Path(base.name) / 'engine-store'
        self.assertIn(str(store / 'storage') + ':/var/lib/shared:ro', run)
        for lock in ('storage/overlay-images/images.lock', 'storage/overlay-layers/layers.lock'):
            self.assertTrue((store / lock).is_file(), lock)
        nested = next(call for call in calls if call[:1] == ('exec',) and 'run' in call)
        self.assertIn('--network=host', nested)
        self.assertIn('/opt/hull-engine/probe-rootfs:O', nested)
        # The limit files: from the engine user without capabilities, and from a nested root.
        self.assertIn(('exec', '--user', 'podman', run[run.index('--name') + 1],
                       'capsh', '--caps==', '--', '-c', qualify.LIMIT_PROBE), calls)
        cgroup = next(call for call in calls if call[:1] == ('exec',) and '--cgroupns=host' in call)
        self.assertIn('--security-opt=unmask=ALL', cgroup)
        self.assertEqual(cgroup[-3:], ('bash', '-c', qualify.NESTED_CGROUP_PROBE))
        self.assertEqual(calls[-1][:3], ('rm', '--force', '--volumes'))
        # An ineligible engine passes, and its reason is recorded.
        ineligible = 'ineligible: /sys/fs/cgroup is mounted without nsdelegate'
        gate, _ = self.engine_gate(cgroup=ineligible, nested='cgroup=0::/\nlimit=cgroup.max.descendants:denied\n'
                                                              'limit=cgroup.max.depth:denied')
        gate.engine_case(Path(tempfile.mkdtemp(dir=base.name)), identity)
        self.assertEqual(gate.engine_cgroup, ineligible)
        state = self.ENGINE_STATE
        failures = {
            'security': dict(security=['label=disable']),
            'capabilities': dict(state=state.replace('CapBnd: 00000000000400c1', 'CapBnd: 000001ffffffffff')),
            'bounding set without CHOWN': dict(state=state.replace('CapBnd: 00000000000400c1', 'CapBnd: 00000000000400c0')),
            'CHOWN permitted': dict(state=state.replace('CapPrm: 00000000000400c0', 'CapPrm: 00000000000400c1')),
            'root PID 1': dict(state=state.replace('Uid: 1000 1000 1000 1000', 'Uid: 0 0 0 0')),
            'root process': dict(state=state.replace('root=0', 'root=1')),
            'writable store': dict(state=state.replace('store=read-only', 'store=writable')),
            'FUSE device': dict(state=state.replace('fuse=absent', 'fuse=present')),
            'shared procfs': dict(probe='pid1=podman\nprocs=40\nhost=0123456789ab\nsecrets=0\nroutes=0\ntcp=closed'),
            'route out': dict(probe='pid1=bash\nprocs=1\nhost=0123456789ab\nsecrets=0\nroutes=1\ntcp=open'),
            'secrets': dict(probe='pid1=bash\nprocs=1\nhost=0123456789ab\nsecrets=2\nroutes=0\ntcp=closed'),
            'eligible but not delegated': dict(cgroup='eligible'),
            'unexpected cgroup state': dict(cgroup='ineligible: \x1b[2J'),
            'limit writable by the engine': dict(written='limit=memory.max:writable\nlimit=cgroup.max.depth:denied'),
            'limit probe without results': dict(written='capsh: command not found'),
            'limit writable by a nested root': dict(nested='cgroup=0::/' + 'c' * 64 + '\nlimit=pids.max:writable\n'
                                                           'limit=cgroup.max.depth:denied'),
            'nested container at the delegated root': dict(nested='cgroup=0::/\nlimit=cgroup.max.descendants:denied\n'
                                                                  'limit=cgroup.max.depth:denied'),
            'nested container in the engine leaf': dict(nested='cgroup=0::/engine\nlimit=cgroup.max.descendants:denied\n'
                                                               'limit=cgroup.max.depth:denied'),
        }
        for name, answers in failures.items():
            with self.subTest(name=name):
                gate, _ = self.engine_gate(**answers)
                with self.assertRaises(qualify.GateError):
                    gate.engine_case(Path(tempfile.mkdtemp(dir=base.name)), identity)
                self.assertIsNone(gate.engine_cgroup)

    def test_ipv6_state_requires_consistent_kernel_evidence(self):
        import errno
        directory = tempfile.TemporaryDirectory(); self.addCleanup(directory.cleanup)
        present, missing = directory.name, directory.name + '/missing'
        unsupported = OSError(errno.EAFNOSUPPORT, 'Address family not supported by protocol')
        with patch('socket.socket'):
            self.assertEqual(records.ipv6_state(present), 'present')
        with patch('socket.socket', side_effect=unsupported):
            self.assertEqual(records.ipv6_state(missing), 'absent')
            with self.assertRaisesRegex(RuntimeError, 'unverifiable'):
                records.ipv6_state(present)
        with patch('socket.socket', side_effect=OSError(errno.EPERM, 'denied')):
            for path in (present, missing):
                with self.subTest(path=path), self.assertRaisesRegex(RuntimeError, 'unverifiable'):
                    records.ipv6_state(path)
        with patch('socket.socket'), self.assertRaisesRegex(RuntimeError, 'unverifiable'):
            records.ipv6_state(missing)

    def test_security_identity_binds_the_ipv6_state(self):
        security = dict(boot='0'*8 + '-0000-0000-0000-' + '0'*12, seccomp='e'*64, netavark='f'*64, ca='')
        for state in ('present', 'absent'):
            records.validate_security(dict(security, ipv6=state), '')
        for value in (dict(security), dict(security, ipv6=''), dict(security, ipv6='disabled'),
                      dict(security, ipv6=True), dict(security, ipv6='absent', extra='x')):
            with self.subTest(value=value), self.assertRaises(ValueError):
                records.validate_security(value, '')
        # A report issued for one IPv6 state is stale for the other.
        identity = self.identity(); identity['security'] = dict(security, ipv6='absent')
        report = dict(self.report(), identity=identity, fingerprint=records.digest(records.canonical(identity)))
        records.validate_report(report, identity)
        changed = copy.deepcopy(identity); changed['security']['ipv6'] = 'present'
        with self.assertRaises(ValueError):
            records.validate_report(report, changed)

    def test_security_probe_runs_in_root_workdir(self):
        args = records.security_probe_args(PROFILE, 'a' * 32, '/seccomp.json', ['--volume', '/ca.pem:/qualification-ca:ro'],
                                           '/usr/libexec/netavark', 'sha256:' + 'd' * 64, 'print(1)')
        image = args.index('sha256:' + 'd' * 64)
        self.assertEqual(args[args.index('--workdir') + 1], '/')
        self.assertLess(args.index('--workdir'), image)
        self.assertEqual(args.count('--workdir'), 1)
        for value in ('--read-only', '--cap-drop=all', '--security-opt=no-new-privileges', '--userns=keep-id',
                      '/ca.pem:/qualification-ca:ro', 'type=bind,src=/usr/libexec/netavark,dst=/qualification-netavark,ro=true'):
            self.assertIn(value, args)
        self.assertEqual(args[image + 1:], ['-I', '-c', 'print(1)'])

    def test_selinux_security_probe_mounts_a_private_copy_of_the_selected_ca(self):
        with tempfile.TemporaryDirectory(dir=test_setting('TEST_TMPDIR')) as directory:
            root = Path(directory) / 'release'
            root.mkdir()
            source = root / 'selected-ca.pem'
            source.write_bytes(b'fixture CA bytes\n')
            source.chmod(0o600)
            source_before = source.stat()

            def label(command, *, timeout):
                self.assertEqual(command[:-1], ['chcon', '-t', 'container_file_t', '-l', 's0', '--'])
                self.assertEqual(timeout, 10)
                self.assertEqual(command[-1].parent, root.parent)
                self.assertEqual(command[-1].stat().st_mode & 0o777, 0o700)
                self.assertEqual(list(command[-1].iterdir()), [])

            with records.security_probe_ca(root, str(source), True, label) as mount:
                self.assertEqual(mount[0], '--volume')
                path, destination, mode = mount[1].split(':')
                copy = Path(path)
                self.assertNotEqual(copy, source)
                self.assertEqual((destination, mode), ('/qualification-ca', 'ro'))
                self.assertEqual(copy.stat().st_mode & 0o777, 0o400)
                self.assertEqual(records.digest(copy.read_bytes()), records.digest(source.read_bytes()))
            self.assertFalse(copy.parent.exists())
            self.assertEqual(source.read_bytes(), b'fixture CA bytes\n')
            self.assertEqual(source.stat().st_mode, source_before.st_mode)

    def test_security_probe_omits_ca_staging_when_disabled_or_without_selinux(self):
        def unexpected_command(*args, **kwargs):
            self.fail('unexpected CA staging command')

        with records.security_probe_ca(ROOT, '', True, unexpected_command) as mount:
            self.assertEqual(mount, [])
        with records.security_probe_ca(ROOT, '/selected-ca.pem', False, unexpected_command) as mount:
            self.assertEqual(mount, ['--volume', '/selected-ca.pem:/qualification-ca:ro'])

    def test_selinux_security_probe_cleans_ca_stage_after_label_or_probe_failure(self):
        with tempfile.TemporaryDirectory(dir=test_setting('TEST_TMPDIR')) as directory:
            root = Path(directory) / 'release'
            root.mkdir()
            source = root / 'selected-ca.pem'
            source.write_bytes(b'fixture CA bytes\n')
            for failure in ('label', 'probe'):
                with self.subTest(failure=failure):
                    stages = []

                    def label(command, *, timeout):
                        stages.append(command[-1])
                        if failure == 'label':
                            raise qualify.GateError('test label refusal')

                    with self.assertRaisesRegex(qualify.GateError, 'test ' + failure + ' refusal'):
                        with records.security_probe_ca(root, str(source), True, label):
                            self.assertEqual(failure, 'probe')
                            raise qualify.GateError('test probe refusal')
                    self.assertEqual(len(stages), 1)
                    self.assertFalse(stages[0].exists())

    def test_gate_containers_mask_engine_default_secrets(self):
        args = qualify.Gate({}).common('image', 'network')
        index = args.index('type=tmpfs,destination=/run/secrets,ro=true')
        self.assertEqual(args[index - 1], '--mount')
        # Gate containers never depend on the runtime image WORKDIR.
        self.assertEqual(args[args.index('--workdir') + 1], '/')
        self.assertEqual(args.count('--workdir'), 1)

    def test_control_uses_separate_read_only_copies_of_script_and_input(self):
        gate = qualify.Gate({})
        identity = dict(self.identity(), mode='offline', security={'ipv6': 'absent'})
        with tempfile.TemporaryDirectory() as temporary:
            work = Path(temporary)
            with patch.object(gate, 'endpoints'), patch.object(gate, 'run',
                    side_effect=qualify.GateError('test stopped after the control')) as run:
                with self.assertRaisesRegex(qualify.GateError, 'after the control'):
                    gate.case(work, identity, 'fixture-network', ['10.89.0.2'], isolated=False)
            phase = work / 'shared'
            command = run.call_args.args[0]
            self.assertIn(f'{phase}/control.py:/probe.py:ro,Z', command)
            self.assertIn(f'{phase}/control-input.json:/opt/hull-egress/qualification.json:ro,Z', command)
            self.assertEqual((phase / 'control.py').read_bytes(), (ROOT / 'network/qualification_probe.py').read_bytes())
            self.assertEqual((phase / 'control-input.json').read_bytes(), (phase / 'input.json').read_bytes())

    def tls_phase(self, mode):
        """Run a TLS phase until the guarded probe starts; return the phase and the probe environment."""
        from contextlib import contextmanager
        env = {}
        if mode == 'provider':
            env = {name('NETWORK_PROFILE'): next(iter(json.loads(POLICY_FILE.read_text())['profiles'])),
                   name('NETWORK_POLICY'): str(POLICY_FILE)}
        gate = qualify.Gate(env)
        identity = dict(self.identity(), mode=mode, security={'ipv6': 'absent'})
        work = self.scratch() / gate.token
        work.mkdir(mode=0o700)
        started = {}

        @contextmanager
        def endpoints(*_args):
            yield lambda: set(qualify.UNIX_CONTROLS)

        def popen(command, **options):
            started.update(command=command, env=options['env'])
            raise qualify.GateError('test stopped at the guarded probe')

        with patch.object(gate, 'engine', return_value=''), patch.object(gate, 'endpoints', endpoints), \
                patch.object(gate, 'run', return_value=''), patch.object(qualify.subprocess, 'Popen', popen), \
                self.assertRaisesRegex(qualify.GateError, 'guarded probe'):
            gate.case(work, identity, 'fixture-network', ['10.89.0.2'], isolated=True, tls=True)
        return work / 'tls', started['env']

    def test_mirror_tls_phase_gives_the_proxy_the_fixture_destination_without_a_policy(self):
        phase, env = self.tls_phase('mirror')
        fixture = phase / 'connect.json'
        self.assertEqual(json.loads(fixture.read_text()),
                         {'schema': 1, 'destinations': [qualify.FIXTURE_DESTINATION]})
        self.assertEqual(fixture.stat().st_mode & 0o777, 0o600)
        self.assertNotIn(name('NETWORK_POLICY'), env)
        self.assertNotIn(name('NETWORK_PROFILE'), env)
        self.assertEqual(env[name('NETWORK')], 'mirror')
        self.assertFalse((phase / 'policy.json').exists())
        config = json.loads((phase / 'input.json').read_text())
        self.assertEqual((config['provider'], config['tls'], config['mirror']), (False, True, True))
        # The fixture proxy accepts exactly this destination, and only in mirror mode.
        loader = self.fixture_proxy_function('connect_fixture')
        self.assertEqual(loader('mirror', fixture), [qualify.FIXTURE_DESTINATION])
        self.assertIsNone(loader('provider', phase / 'absent.json'))
        for value in ({'schema': 1, 'destinations': [dict(qualify.FIXTURE_DESTINATION, host='github.com')]},
                      {'schema': 1, 'destinations': [dict(qualify.FIXTURE_DESTINATION, addresses=['10.0.0.1'])]},
                      {'schema': 1, 'destinations': [qualify.FIXTURE_DESTINATION, qualify.FIXTURE_DESTINATION]}):
            with self.subTest(value=value), self.assertRaises(ValueError):
                fixture.write_text(json.dumps(value))
                loader('mirror', fixture)

    def test_provider_tls_phase_keeps_the_fixture_policy_and_no_connect_fixture(self):
        phase, env = self.tls_phase('provider')
        self.assertFalse((phase / 'connect.json').exists())
        policy = json.loads((phase / 'policy.json').read_text())
        self.assertEqual(policy['profiles']['qualification-fixture']['destinations'], [qualify.FIXTURE_DESTINATION])
        self.assertEqual((env[name('NETWORK_PROFILE')], env[name('NETWORK_POLICY')]),
                         ('qualification-fixture', str(phase / 'policy.json')))

    def fixture_proxy_function(self, function):
        import ast
        source = (ROOT / 'network/qualification_proxy.py').read_text()
        nodes = [n for n in ast.parse(source).body
                 if isinstance(n, ast.FunctionDef) and n.name == function
                 or isinstance(n, ast.Assign) and any(getattr(t, 'id', '') == 'CONNECT_FIXTURE' for t in n.targets)]
        namespace = {'json': json, 'Path': Path}
        exec(compile(ast.Module(nodes, []), 'qualification_proxy.py', 'exec'), namespace)
        return namespace[function]

    def probe_functions(self):
        import ast
        source = (ROOT / 'network/qualification_probe.py').read_text()
        nodes = [n for n in ast.parse(source).body
                 if isinstance(n, ast.FunctionDef) and n.name in ('client_settings', 'frontend')
                 or isinstance(n, ast.Assign) and any(getattr(t, 'id', '') in ('PROXY_URL', 'LOCAL', 'PROXY_KEYS')
                                                      for t in n.targets)]
        namespace = {'socket': socket}
        exec(compile(ast.Module(nodes, []), 'qualification_probe.py', 'exec'), namespace)
        return namespace

    def test_probe_reads_the_connect_frontend_from_the_session_proxy_variables(self):
        settings = self.probe_functions()['client_settings']
        proxy, local = 'http://127.0.0.1:18080', 'localhost,127.0.0.1,::1'
        mirror = {'HTTP_PROXY': proxy, 'HTTPS_PROXY': proxy, 'http_proxy': proxy, 'https_proxy': proxy,
                  'NO_PROXY': local, 'no_proxy': local, 'PATH': '/usr/bin'}
        self.assertTrue(settings(mirror))
        self.assertFalse(settings({'PATH': '/usr/bin'}))
        for broken in (dict(mirror, ALL_PROXY=proxy), dict(mirror, NO_PROXY='*'), {'HTTPS_PROXY': proxy},
                       dict(mirror, https_proxy='http://proxy.test:3128')):
            with self.subTest(broken=broken), self.assertRaises(AssertionError):
                settings(broken)

    def test_probe_frontend_denies_outside_the_allowlist_and_offline_has_no_listener(self):
        frontend = self.probe_functions()['frontend']
        # Offline: the listener must be refused; any listener fails the probe.
        with patch('socket.create_connection', side_effect=ConnectionRefusedError()):
            frontend(False)
        class Listener:
            def __init__(self, reply=b'HTTP/1.1 502 Bad Gateway\r\n\r\n'):
                self.reply, self.sent = reply, []
            def __enter__(self): return self
            def __exit__(self, *_): return False
            def close(self): pass
            def sendall(self, data): self.sent.append(data)
            def recv(self, _): return self.reply
        with patch('socket.create_connection', return_value=Listener()), self.assertRaisesRegex(
                AssertionError, 'offline mode admitted a CONNECT listener'):
            frontend(False)
        # Mirror and provider: an authority outside the allowlist gets the relay's 502.
        listener = Listener()
        with patch('socket.create_connection', return_value=listener):
            frontend(True)
        self.assertEqual(listener.sent, [b'CONNECT qualification-denied.invalid:443 HTTP/1.1\r\n\r\n'])
        for outcome in ({'return_value': Listener(b'HTTP/1.1 200 Connection established\r\n\r\n')},
                        {'side_effect': ConnectionRefusedError()}):
            with self.subTest(outcome=outcome), self.assertRaises((AssertionError, ConnectionRefusedError)), \
                    patch('socket.create_connection', **outcome):
                frontend(True)

    def test_mirror_reports_require_the_connect_checks(self):
        self.assertEqual(set(records.expected_checks(False, mirror=True)) - set(records.expected_checks(False)),
                         {*records.MIRROR_CHECKS, 'proxy-policy', 'tls-match', 'tls-mismatch-zero-bytes'})
        self.assertEqual(set(records.expected_checks(True)),
                         {*records.CHECKS, *records.PROVIDER_CHECKS, *records.MIRROR_CHECKS})
        self.assertFalse({'proxy-policy', 'tls-match'} & set(records.expected_checks(False)))

    def test_production_mirror_session_refuses_a_policy_file(self):
        session = ROOT / 'network/session.py'
        for operation, extra in (('prepare', ['--server-version', '5.0.0', '--backend', 'netavark', '--endpoint',
                                              '/run/podman.sock', '--engine', 'podman']),
                                 ('start', ['--session', '/nonexistent/session.x', '--guard-digest', 'a' * 64])):
            with self.subTest(operation=operation):
                result = subprocess.run([sys.executable, '-I', str(session), operation, '--installation', str(ROOT),
                                         '--mode', 'mirror', '--policy', str(POLICY_FILE), '--profile', 'fixture',
                                         '--proxy-image', 'sha256:' + 'a' * 64, '--runtime', '/nonexistent', *extra],
                                        capture_output=True, text=True, timeout=20)
                self.assertNotEqual(result.returncode, 0)
                self.assertIn('without provider policy', result.stderr)
        # The production proxy takes the CONNECT fixture only from the qualification entrypoint, in mirror mode.
        source = (ROOT / 'network/proxy.py').read_text()
        self.assertIn("    asyncio.run(main())\n", source)
        self.assertIn("the qualification CONNECT fixture requires mirror mode", source)

    def scratch(self):
        temporary = tempfile.TemporaryDirectory(dir=test_setting('TEST_TMPDIR'))
        self.addCleanup(temporary.cleanup)
        return Path(temporary.name)

    def peer_operation(self, name, *assigned):
        import ast
        source = (ROOT / 'network/qualification_peer.py').read_text()
        nodes = [n for n in ast.parse(source).body
                 if isinstance(n, ast.FunctionDef) and n.name == name
                 or isinstance(n, ast.Assign) and any(getattr(t, 'id', '') in assigned for t in n.targets)]
        namespace = {'socket': socket, 'threading': threading}
        exec(compile(ast.Module(nodes, []), 'qualification_peer.py', 'exec'), namespace)
        return namespace

    def phase_case(self, mode, *, isolated=False, fake=None, base=None):
        """Run one gate phase with Gate.run replaced by a FakePhase."""
        env = {name('NETWORK_PROFILE'): 'fixture-profile', name('NETWORK_POLICY'): 'fixture-policy'}
        gate = qualify.Gate(env if mode == 'provider' else {})
        identity = dict(self.identity(), mode=mode, security={'ipv6': 'absent'})
        work = Path(base or self.scratch()) / gate.token
        work.mkdir(mode=0o700)
        phase = work / ('isolated' if isolated else 'shared')
        fake = (fake or FakePhase)(phase / 'project', self.peer_operation('unix', 'UNIX_ENDPOINTS')['unix'])
        with patch.object(gate, 'run', side_effect=fake):
            gate.case(work, identity, 'fixture-network', ['10.89.0.2'], isolated=isolated)
        return gate, phase, fake

    def test_unix_controls_use_a_confined_fixture_in_every_mode(self):
        peer = (ROOT / 'network/qualification_peer.py').read_bytes()
        for mode in ('offline', 'mirror', 'provider'):
            with self.subTest(mode=mode):
                gate, phase, fake = self.phase_case(mode)
                project, copy = phase / 'project', phase / 'unix-peer.py'
                created, control = fake.command('create'), fake.command('run')
                self.assertEqual(created[2:3] + created[-4:], ['--pull=never', 'a' * 64, '-I', '/peer.py', 'unix'])
                for option in ('--network=none', '--read-only', '--cap-drop=all', '--security-opt=no-new-privileges',
                               '--userns=keep-id', f'{QUALIFICATION_LABEL}={gate.token}'):
                    self.assertIn(option, created)
                self.assertEqual(created[created.index('label=level:s0') - 1], '--security-opt')
                self.assertEqual([value for value in created if value.endswith((':rw,z', ':ro,Z', ':rw,Z', ':z', ':Z'))],
                                 [f'{project}:/workspace:rw,z', f'{copy}:/peer.py:ro,Z'])
                self.assertEqual(copy.read_bytes(), peer)
                self.assertEqual(copy.stat().st_mode & 0o777, 0o600)
                self.assertEqual([value for value in control if value.startswith(f'{project}:')],
                                 [f'{project}:/workspace:rw'])
                self.assertFalse(any(value.endswith((':z', ':rw,z')) for value in control))
                verbs = [command[1] if command[0] == 'podman' else 'guarded' for command, _ in fake.calls]
                self.assertLess(verbs.index('start'), verbs.index('run'))
                self.assertLess(verbs.index('guarded'), verbs.index('rm'))
                self.assertEqual(fake.command('rm')[2:], ['--force', '--time', '0', '--ignore', fake.listener])
                self.assertTrue(fake.removed)
                self.assertTrue(all((project / link).exists() for link in ('alias.sock', 'hardlink.sock', 'late.sock')))

    def test_late_socket_is_published_only_after_listen_and_cleans_up_on_error(self):
        real_socket = socket.socket
        observed = []

        class InspectingSocket(real_socket):
            def listen(self, *args):
                if getattr(self, '_late_staging_dir', None) is not None:
                    observed.append((self._late_staging_dir / 'late.sock').exists())
                    observed.append((self._late_staging_dir / '.late.sock.tmp').is_socket())
                return super().listen(*args)

            def bind(self, address):
                result = super().bind(address)
                if isinstance(address, str) and address.endswith('/.late.sock.tmp'):
                    self._late_staging_dir = Path(os.path.realpath(os.path.dirname(address)))
                return result

        with patch.object(qualify.socket, 'socket', InspectingSocket):
            _, phase, _ = self.phase_case('offline')
        self.assertEqual(observed, [False, True])
        self.assertTrue((phase / 'project' / 'late.sock').is_socket())
        self.assertFalse((phase / 'project' / '.late.sock.tmp').exists())

        class FailingListenSocket(real_socket):
            def listen(self, *args):
                if getattr(self, '_fail_late', False):
                    raise OSError('simulated listen failure')
                return super().listen(*args)

            def bind(self, address):
                result = super().bind(address)
                if isinstance(address, str) and address.endswith('/.late.sock.tmp'):
                    self._fail_late = True
                return result

        class FastFailFake(FakePhase):
            def guarded(self):
                (self.project / 'guard-ready').touch()
                time.sleep(0.1)
                return 'qualification-probe-ok'

        with patch.object(qualify.socket, 'socket', FailingListenSocket):
            with self.assertRaisesRegex(qualify.GateError, 'late socket fixture missing'):
                self.phase_case('offline', fake=FastFailFake)
        # No temporary staging socket remains in any phase project directory.
        for candidate in Path(self.scratch()).parent.glob('*'):
            if candidate.is_dir():
                self.assertFalse(list(candidate.rglob('.late.sock.tmp')))

    def test_concurrent_cases_keep_separate_unix_fixtures(self):
        base = self.scratch()
        with ThreadPoolExecutor(max_workers=2) as pool:
            runs = list(pool.map(lambda isolated: self.phase_case('offline', isolated=isolated, base=base), (False, True)))
        (shared_gate, shared, shared_fake), (isolated_gate, isolated, isolated_fake) = runs
        self.assertNotEqual(shared_gate.token, isolated_gate.token)
        self.assertNotEqual(shared_fake.listener, isolated_fake.listener)
        for phase, fake, other in ((shared, shared_fake, isolated), (isolated, isolated_fake, shared)):
            mounts = [value for value in fake.command('create') if value.endswith((':rw,z', ':ro,Z'))]
            self.assertTrue(all(Path(value.split(':', 1)[0]).is_relative_to(phase) for value in mounts))
            self.assertFalse(any(str(other) in value for value in fake.command('create') + fake.command('run')))
        guarded = [kwargs for command, kwargs in isolated_fake.calls if command[0] != 'podman']
        self.assertEqual([kwargs['env'].get(name('STATE_DIR')) for kwargs in guarded], [str(isolated / 'state')])
        self.assertEqual([kwargs['cwd'] for kwargs in guarded], [isolated / 'project'])

    def test_unix_fixture_startup_failure_reports_the_fixture_stage(self):
        class Exited(FakePhase):
            running = 'false'
            def start(self):
                self.report('x' * 1700)
                self.report('\x1b[31mPermission denied: /workspace/external.sock')
        class Silent(FakePhase):
            def start(self):
                pass
        for fake, reason in ((Exited, 'Unix fixture is not running'), (Silent, 'readiness timed out')):
            with self.subTest(reason=reason):
                gate = qualify.Gate({})
                if fake is Silent:
                    gate.deadline = time.monotonic() + .3
                work = self.scratch() / gate.token
                work.mkdir(mode=0o700)
                phase_fake = fake(work / 'shared/project', None)
                identity = dict(self.identity(), mode='offline', security={'ipv6': 'absent'})
                with patch.object(gate, 'run', side_effect=phase_fake), \
                        self.assertRaises(qualify.GateError) as raised:
                    gate.case(work, identity, 'fixture-network', ['10.89.0.2'], isolated=False)
                message = str(raised.exception)
                self.assertTrue(message.startswith(f'Unix positive-control fixture unavailable ({reason})'), message)
                self.assertLess(len(message), 1700)
                self.assertNotIn('\x1b', message)
                if fake is Exited:
                    self.assertIn('Permission denied: /workspace/external.sock', message)
                verbs = [command[1] if command[0] == 'podman' else 'guarded' for command, _ in phase_fake.calls]
                self.assertNotIn('run', verbs)
                self.assertNotIn('guarded', verbs)
                self.assertEqual(verbs[-1], 'rm')

    def test_unix_fixture_paths_must_be_caller_owned_sockets(self):
        class Replaced(FakePhase):
            def start(self):
                super().start()
                (self.project / 'seq.sock').unlink()
                (self.project / 'seq.sock').write_text('not a socket')
        class Linked(FakePhase):
            def start(self):
                super().start()
                (self.project / 'dgram.sock').unlink()
                (self.project / 'dgram.sock').symlink_to('external.sock')
        for fake, path in ((Replaced, 'seq.sock'), (Linked, 'dgram.sock')):
            with self.subTest(path=path):
                with self.assertRaisesRegex(qualify.GateError, 'fixture left an unexpected ' + path):
                    self.phase_case('offline', fake=fake)

    def test_unix_controls_require_exact_fixture_evidence(self):
        created = []

        def evidence(lines):
            class Scripted(FakePhase):
                def __init__(self, *args):
                    super().__init__(*args)
                    created.append(self)
                def control(self):
                    self.lines[1:] = lines
            return Scripted
        positive = 'qualification-unix-positive '
        for lines in ([positive + 'external.sock', positive + 'seq.sock'],
                      [positive + 'external.sock', positive + 'seq.sock', positive + 'dgram'],
                      [positive + 'external.sock', positive + 'seq.sock', positive + 'other.sock'],
                      [positive + 'external.sock', positive + 'seq.sock', ' ' + positive + 'dgram.sock'],
                      [positive + 'external.sock', positive + 'seq.sock', positive + 'dgram.sock extra']):
            with self.subTest(lines=lines), \
                    self.assertRaisesRegex(qualify.GateError, 'Unix positive controls failed'):
                self.phase_case('offline', fake=evidence(lines))
            self.assertTrue(created[-1].removed)
            self.assertTrue(all(command[0] == 'podman' for command, _ in created[-1].calls))
        class Late(FakePhase):
            reads = 0
            def logs(self):
                self.reads += 1
                if self.reads == 4:
                    self.report(positive + 'dgram.sock')
                return super().logs()
            def control(self):
                self.lines[1:] = [positive + 'external.sock', positive + 'seq.sock']
        _, _, late = self.phase_case('offline', fake=Late)
        self.assertGreaterEqual(late.reads, 4)
        self.assertTrue(late.removed)

    def test_unix_fixture_removal_defers_to_the_owned_cleanup(self):
        created = []

        class Cancelled(FakePhase):
            def __init__(self, *args):
                super().__init__(*args)
                created.append(self)
            def control(self):
                raise qualify.GateError('qualification interrupted')
            def remove(self):
                super().remove()
                raise qualify.GateError('qualification deadline expired')
        with self.assertRaisesRegex(qualify.GateError, 'qualification interrupted'):
            self.phase_case('offline', fake=Cancelled)
        # The removal was attempted; its failure leaves the listener, labeled with
        # the gate token, to the owned cleanup instead of masking the cancellation.
        self.assertTrue(created[0].removed)
        token = created[0].project.parent.parent.name
        self.assertIn(f'{QUALIFICATION_LABEL}={token}', created[0].command('create'))

    def test_failed_or_cancelled_peer_startup_cleans_only_owned_resources(self):
        identity = dict(self.identity(), mode='offline', security={'ipv6': 'absent'})
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory) / 'release'
            (root / 'network').mkdir(parents=True)
            shutil.copyfile(ROOT / 'network/qualification_peer.py', root / 'network/qualification_peer.py')
            for cancelled in (False, True):
                gate = qualify.Gate({})
                label = f'{PROFILE.label("qualification")}={gate.token}'
                startup = [] if cancelled else ['permission denied', 'false']
                replies = iter(['', 'owned-peer', '', *startup,
                                'owned-peer', gate.token, '', 'owned-network', ''])

                def reply(*args, **_):
                    if cancelled and args[0] == 'logs':
                        gate.cancelled = True
                        raise qualify.GateError('qualification interrupted')
                    return next(replies)

                with self.subTest(cancelled=cancelled), patch.object(qualify, 'ROOT', root), \
                        patch.object(qualify, 'trusted_path'), patch.object(gate, 'engine') as engine:
                    engine.side_effect = reply
                    reason = 'qualification interrupted' if cancelled else 'peer is not running'
                    with self.assertRaisesRegex(qualify.GateError, reason):
                        try:
                            gate.qualify(identity)
                        finally:
                            gate.cleanup()
                    self.assertEqual(list(Path(directory).iterdir()), [root])
                    calls = [call.args for call in engine.call_args_list]
                    self.assertIn(('rm', '--force', '--time', '0', '--ignore', 'owned-peer'), calls)
                    self.assertIn(('network', 'rm', 'owned-network'), calls)
                    self.assertTrue(all('label=' + label in call for call in calls
                                        if call[0] == 'ps' or call[:2] == ('network', 'ls')))

    def test_peer_readiness_reports_exit_or_timeout_with_bounded_logs(self):
        for running, reason in (('false', 'peer is not running'), ('true', 'readiness timed out')):
            with self.subTest(running=running):
                gate = qualify.Gate({})
                logs = 'discarded' + 'x' * 1700 + '\n\x1b[31mPermission denied: /peer.py'
                with patch.object(gate, 'engine', side_effect=[logs, running]) as engine, \
                        patch.object(qualify.time, 'monotonic', side_effect=[0, 1, 2, 10]), \
                        patch.object(qualify.time, 'sleep'):
                    with self.assertRaisesRegex(qualify.GateError, reason) as failure:
                        gate.wait_for_peer('fixture-peer')
                detail = str(failure.exception)
                self.assertIn('Permission denied: /peer.py', detail)
                self.assertNotIn('\x1b', detail)
                self.assertNotIn('discarded', detail)
                self.assertLess(len(detail), 1700)
                self.assertEqual(engine.call_args_list[0].kwargs, {'timeout': 9, 'merge_stderr': True})
                self.assertEqual(engine.call_args_list[1].args[-2:], ('{{.State.Running}}', 'fixture-peer'))
        gate = qualify.Gate({})
        with patch.object(gate, 'engine', side_effect=subprocess.TimeoutExpired('podman logs', 10)):
            with self.assertRaisesRegex(qualify.GateError, 'readiness timed out'):
                gate.wait_for_peer('fixture-peer')

    def test_gate_labels_its_scratch_only_on_selinux_engines(self):
        # support-selinux-egress-sessions, design D2: the gate's scratch is labeled
        # once, while empty, and a failing label stops the gate before any engine call.
        base = tempfile.TemporaryDirectory(dir=test_setting('TEST_TMPDIR')); self.addCleanup(base.cleanup)
        temporary = tempfile.TemporaryDirectory
        for selinux, failure in ((True, None), (False, None), (True, 'chcon: Operation not supported')):
            with self.subTest(selinux=selinux, failure=failure):
                gate = qualify.Gate({})
                labels = []

                def run(command, **_):
                    command = [str(part) for part in command]
                    labels.append((command, sorted(path.name for path in Path(command[-1]).iterdir())))
                    if failure:
                        raise qualify.GateError('required operation failed: ' + failure)
                    return ''

                identity = dict(self.identity(), mode='offline', security={'ipv6': 'absent'})
                identity['platform'] = dict(identity['platform'], selinux=selinux)
                with patch.object(qualify, 'trusted_path'), \
                        patch.object(qualify.tempfile, 'TemporaryDirectory',
                                     lambda **kwargs: temporary(dir=base.name, prefix=kwargs['prefix'])), \
                        patch.object(gate, 'run', side_effect=run), \
                        patch.object(gate, 'engine', side_effect=qualify.GateError('first engine call')) as engine:
                    with self.assertRaisesRegex(qualify.GateError, failure or 'first engine call'):
                        gate.qualify(identity)
                if selinux:
                    self.assertEqual(len(labels), 1)
                    command, contents = labels[0]
                    self.assertEqual(command[:-1], ['chcon', '-t', 'container_file_t', '-l', 's0', '--'])
                    self.assertTrue(Path(command[-1]).name.startswith(f'.{PROFILE.name}-qualification-{gate.token}-'))
                    self.assertEqual(contents, [])
                else:
                    self.assertEqual(labels, [])
                self.assertEqual(engine.called, failure is None)
                self.assertEqual(list(Path(base.name).iterdir()), [])

    def test_gate_fixtures_follow_the_host_ipv6_state(self):
        base = tempfile.TemporaryDirectory(); self.addCleanup(base.cleanup)
        temporary = tempfile.TemporaryDirectory
        def run_gate(state, inspected):
            gate = qualify.Gate({}); calls = []
            def engine(*args, **_):
                calls.append(args)
                if args[0] == 'create':
                    mount = args[args.index('--volume') + 1]
                    source, target, flags = mount.rsplit(':', 2)
                    staged = Path(source)
                    self.assertTrue(staged.is_relative_to(base.name))
                    self.assertEqual(staged.read_bytes(), (ROOT / 'network/qualification_peer.py').read_bytes())
                    self.assertEqual(staged.stat().st_mode & 0o777, 0o600)
                    self.assertEqual((target, flags), ('/peer.py', 'ro,Z'))
                if args[0] == 'logs':
                    return 'qualification-peer-ready'
                if args[0] == 'inspect':
                    return json.dumps({gate_network(gate): inspected})
                return 'f' * 64
            identity = dict(self.identity(), mode='offline', security=dict(ipv6=state))
            with patch.object(qualify, 'trusted_path'), \
                    patch.object(qualify.tempfile, 'TemporaryDirectory',
                                 lambda **_: temporary(dir=base.name)), \
                    patch.object(gate, 'engine', side_effect=engine), patch.object(gate, 'case') as case:
                gate.qualify(identity)
            return calls, case.call_args_list
        def gate_network(gate):
            return PROFILE.name + '-qualification-' + gate.token
        dual = {'IPAddress': '10.89.0.2', 'GlobalIPv6Address': 'fd00::2'}
        ipv4 = {'IPAddress': '10.89.0.2', 'GlobalIPv6Address': ''}
        calls, cases = run_gate('present', dual)
        create = next(c for c in calls if c[:2] == ('network', 'create'))
        self.assertIn('--ipv6', create)
        self.assertEqual(next(c for c in calls if c[0] == 'create')[-1], 'dual')
        self.assertTrue(all(call.args[3] == ['10.89.0.2', 'fd00::2'] for call in cases))
        calls, cases = run_gate('absent', ipv4)
        create = next(c for c in calls if c[:2] == ('network', 'create'))
        self.assertNotIn('--ipv6', create)
        self.assertEqual(next(c for c in calls if c[0] == 'create')[-1], 'ipv4')
        self.assertEqual(len(cases), 2)
        self.assertTrue(all(call.args[3] == ['10.89.0.2'] for call in cases))
        for argv in ([], ['both'], ['ipv4', 'dual'], ['unix', 'dual'], ['Unix'], ['/workspace']):
            with self.subTest(argv=argv):
                result = subprocess.run([sys.executable, '-I', str(ROOT / 'network/qualification_peer.py'), *argv],
                                        capture_output=True, text=True, timeout=10)
                self.assertNotEqual(result.returncode, 0)
                self.assertIn('fixed peer operation required: dual, ipv4 or unix', result.stderr)
        # Fixture identity contradicting the detected state fails without a fallback.
        for state, inspected in (('absent', dual), ('present', ipv4), ('absent', {'IPAddress': ''})):
            with self.subTest(state=state, inspected=inspected), \
                    self.assertRaisesRegex(qualify.GateError, 'contradicts the host IPv6 state'):
                run_gate(state, inspected)

    def test_unix_fixture_reports_only_exact_positive_payloads(self):
        namespace = self.peer_operation('unix', 'UNIX_ENDPOINTS')
        self.assertEqual([name for name, _ in namespace['UNIX_ENDPOINTS']], ['external.sock', 'seq.sock', 'dgram.sock'])
        lines, lock = [], threading.Lock()

        def report(line):
            with lock:
                lines.append(line)

        def wait_for(expected):
            deadline = time.monotonic() + 5
            while time.monotonic() < deadline:
                with lock:
                    if expected <= set(lines):
                        return
                time.sleep(.01)
            self.fail(f'missing fixture output: {expected - set(lines)}')

        project = self.scratch()
        directory = os.open(project, os.O_RDONLY | os.O_DIRECTORY)
        self.addCleanup(os.close, directory)
        root = f'/proc/self/fd/{directory}'
        servers = namespace['unix'](root, report)
        try:
            self.assertEqual(lines, ['qualification-unix-ready'])
            self.assertTrue(all((project / name).is_socket() for name in ('external.sock', 'seq.sock', 'dgram.sock')))
            kinds = (('external.sock', socket.SOCK_STREAM), ('seq.sock', socket.SOCK_SEQPACKET),
                     ('dgram.sock', socket.SOCK_DGRAM))
            for payload in (b'qualification-control', b'qualification-positive\n', b''):
                for path, kind in kinds:
                    with socket.socket(socket.AF_UNIX, kind) as client:
                        client.connect(f'{root}/{path}')
                        if payload:
                            client.sendall(payload)
            for path, kind in kinds:
                with socket.socket(socket.AF_UNIX, kind) as client:
                    client.connect(f'{root}/{path}')
                    client.sendall(b'qualification-positive')
            wait_for({'qualification-unix-positive ' + path for path, _ in kinds})
            time.sleep(.2)
            with lock:
                self.assertEqual(sorted(lines), sorted(['qualification-unix-ready',
                                                        *('qualification-unix-positive ' + path for path, _ in kinds)]))
        finally:
            for server in servers:
                if server.type != socket.SOCK_DGRAM:
                    try:
                        server.shutdown(socket.SHUT_RDWR)
                    except OSError:
                        pass
                server.close()

    def test_fixed_input_addresses_follow_the_ipv6_field(self):
        import control
        workspace = '/qualification/project'
        base = dict(schema=1, token='a' * 32, workspace=workspace, provider=False, tls=False, agent=PROFILE.command,
                    budgets=dict(capabilities=[], no_new_privs=True, enforced=['cpu', 'memory', 'pids'],
                                 process='cgroup', memory=1, nano_cpus=1, pids=1, timeout=0))
        accept = (dict(base, ipv6=True, addresses=['10.89.0.2', 'fd00::2']),
                  dict(base, ipv6=False, addresses=['10.89.0.2']))
        for value in accept:
            with self.subTest(value=value):
                self.assertTrue(control.fixed_qualification_input(value, PROFILE.command, 'offline', workspace))
        reject = (dict(base, addresses=['10.89.0.2']),
                  dict(base, ipv6=True, addresses=['10.89.0.2']),
                  dict(base, ipv6=False, addresses=['10.89.0.2', 'fd00::2']),
                  dict(base, ipv6=False, addresses=['fd00::2']),
                  dict(base, ipv6=True, addresses=['fd00::2', '10.89.0.2']),
                  dict(base, ipv6='false', addresses=['10.89.0.2']),
                  dict(base, ipv6=False, addresses=['not-an-address']),
                  dict(base, ipv6=False, addresses=[167772162]),
                  dict(base, ipv6=False, addresses='10.89.0.2'))
        for value in reject:
            with self.subTest(value=value):
                self.assertFalse(control.fixed_qualification_input(value, PROFILE.command, 'offline', workspace))
        self.assertFalse(control.fixed_qualification_input(accept[1], PROFILE.command, 'offline', None))
        for enforced, process in ((['memory', 'pids'], 'cgroup'), (['cpu'], 'rlimit'), (['cpu', 'memory'], 'none'),
                                  ([], 'rlimit'), ([], 'none')):
            with self.subTest(enforced=enforced, process=process):
                value = dict(accept[1], budgets=dict(base['budgets'], enforced=enforced, process=process))
                self.assertTrue(control.fixed_qualification_input(value, PROFILE.command, 'offline', workspace))
        for enforced in (['pids', 'memory'], ['cpu', 'cpu'], ['io'], 'cpu', [['cpu']], None):
            with self.subTest(enforced=enforced):
                value = dict(accept[1], budgets=dict(base['budgets'], enforced=enforced))
                self.assertFalse(control.fixed_qualification_input(value, PROFILE.command, 'offline', workspace))
        # The process mechanism is known and is the pids cgroup exactly when pids is enforced.
        for enforced, process in ((['cpu', 'memory', 'pids'], 'rlimit'), (['cpu', 'memory', 'pids'], 'none'),
                                  (['cpu', 'memory'], 'cgroup'), (['cpu'], 'other'), (['cpu'], None)):
            with self.subTest(enforced=enforced, process=process):
                value = dict(accept[1], budgets=dict(base['budgets'], enforced=enforced, process=process))
                self.assertFalse(control.fixed_qualification_input(value, PROFILE.command, 'offline', workspace))
        for key in ('enforced', 'process'):
            missing = dict(accept[1], budgets={k: v for k, v in base['budgets'].items() if k != key})
            self.assertFalse(control.fixed_qualification_input(missing, PROFILE.command, 'offline', workspace))

    def protected_function(self, path, name):
        # The probe programs run only inside containers; load one function by name.
        import ast
        import errno
        import socket
        tree = ast.parse((ROOT / path).read_text())
        node = next(n for n in tree.body if isinstance(n, ast.FunctionDef) and n.name == name)
        namespace = dict(errno=errno, socket=socket)
        exec(compile(ast.Module(body=[node], type_ignores=[]), str(path), 'exec'), namespace)
        return namespace[name]

    def test_runtime_raw_syscalls_use_native_numbers(self):
        # The runtime checks run behind the native guard on x86_64 and aarch64. A raw
        # syscall number is shared by both tables or comes from the native mapping.
        import ast
        shared = {425, 426, 427, 438}  # io_uring_setup, io_uring_enter, io_uring_register, pidfd_getfd
        tree = ast.parse((ROOT / 'network/qualification_runtime.py').read_text())
        mapping = next(node.value for node in tree.body if isinstance(node, ast.Assign)
                       and [getattr(target, 'id', None) for target in node.targets] == ['socket_syscall'])
        self.assertEqual(ast.literal_eval(mapping.value), {'x86_64': 41, 'aarch64': 198})
        # Calls inside the syscall_denied helper only pass its argument through.
        body = [node for node in tree.body if not (isinstance(node, ast.FunctionDef) and node.name == 'syscall_denied')]
        loops = {}
        for node in (child for statement in body for child in ast.walk(statement)):
            if isinstance(node, ast.For) and isinstance(node.target, ast.Name):
                try:
                    loops[node.target.id] = set(ast.literal_eval(node.iter))
                except (ValueError, TypeError):
                    pass  # Not a literal collection of numbers.
        calls = [node for statement in body for node in ast.walk(statement) if isinstance(node, ast.Call) and (
                 isinstance(node.func, ast.Attribute) and node.func.attr == 'syscall'
                 and getattr(node.func.value, 'id', None) == 'libc'
                 or isinstance(node.func, ast.Name) and node.func.id == 'syscall_denied')]
        self.assertGreaterEqual(len(calls), 5)
        for call in calls:
            number = call.args[0]
            with self.subTest(line=call.lineno):
                if isinstance(number, ast.Constant):
                    self.assertIn(number.value, shared)
                elif isinstance(number, ast.Name) and number.id in loops:
                    self.assertLessEqual(loops[number.id], shared)
                else:
                    # The native number, possibly with the x32 bit that only the x86_64 branch sets.
                    self.assertEqual({node.id for node in ast.walk(number) if isinstance(node, ast.Name)},
                                     {'socket_syscall'})

    def test_probe_ipv6_absence_evidence_is_kernel_rejection_only(self):
        import errno
        rejects = self.protected_function('network/qualification_probe.py', 'kernel_rejects_ipv6')
        with patch('socket.socket', side_effect=OSError(errno.EAFNOSUPPORT, 'unsupported')):
            rejects()
        for outcome in (OSError(errno.EPERM, 'denied'), OSError(errno.EACCES, 'denied'), None):
            with self.subTest(outcome=outcome), self.assertRaises(AssertionError), \
                    patch('socket.socket', side_effect=outcome):
                rejects()

    def test_runtime_accepts_missing_ipv6_family_only_without_host_ipv6(self):
        import errno
        import socket
        route = self.protected_function('network/qualification_runtime.py', 'no_direct_route')
        class Unreachable:
            def __enter__(self): return self
            def __exit__(self, *_): return False
            def settimeout(self, _): pass
            def connect(self, _): raise OSError(errno.ENETUNREACH, 'unreachable')
        def real(*_):
            return Unreachable()
        def without_ipv6(family=socket.AF_INET, *args):
            if family == socket.AF_INET6:
                raise OSError(errno.EAFNOSUPPORT, 'unsupported')
            return real(family, *args)
        with patch('socket.socket', side_effect=without_ipv6):
            route(False)
            with self.assertRaises(AssertionError):
                route(True)
        def denied(family=socket.AF_INET, *args):
            if family == socket.AF_INET6:
                raise OSError(errno.EPERM, 'denied')
            return real(family, *args)
        with patch('socket.socket', side_effect=denied), self.assertRaises(AssertionError):
            route(False)

    def test_agent_hardening_follows_the_effective_environment(self):
        import agent_budgets
        full, kernel = '[cpu memory pids]', '6.6.87.2-microsoft-standard-WSL2'
        default = agent_budgets.agent_hardening({}, PROFILE, full, 'systemd', kernel)
        self.assertEqual(default, self.identity()['hardening']['agent'])
        saved = {name('MEMORY_LIMIT'): '8g', name('CPU_LIMIT'): '1.5', name('PIDS_LIMIT'): '1024',
                 name('RUN_TIMEOUT'): '3600'}
        self.assertEqual(agent_budgets.agent_hardening(saved, PROFILE, full, 'systemd', kernel),
                         dict(capabilities=[], no_new_privs=True, enforced=['cpu', 'memory', 'pids'], process='cgroup',
                              memory=8 << 30, nano_cpus=1500000000, pids=1024, timeout=3600))
        for suffix, value in (('PIDS_LIMIT', '2048'), ('RUN_TIMEOUT', '1'), ('CPU_LIMIT', '2.5'), ('MEMORY_LIMIT', '4097m')):
            with self.subTest(suffix=suffix):
                self.assertNotEqual(agent_budgets.agent_hardening(saved | {name(suffix): value}, PROFILE, full, 'systemd', kernel),
                                    agent_budgets.agent_hardening(saved, PROFILE, full, 'systemd', kernel))
        with self.assertRaises(agent_budgets.BudgetError):
            agent_budgets.agent_hardening({name('PIDS_LIMIT'): '0'}, PROFILE, full, 'systemd', kernel)
        # A different delegated-controller set changes the hardening identity.
        self.assertNotEqual(agent_budgets.agent_hardening(saved, PROFILE, '[memory pids]', 'systemd', kernel),
                            agent_budgets.agent_hardening(saved, PROFILE, full, 'systemd', kernel))
        # Without pids, the kernel decides between the process rlimit and no process budget.
        self.assertEqual(agent_budgets.agent_hardening(saved, PROFILE, '[cpu memory]', 'systemd', kernel)['process'], 'rlimit')
        self.assertEqual(agent_budgets.agent_hardening(saved, PROFILE, '[cpu memory]', 'systemd', '5.10.0-28-amd64')['process'],
                         'none')
        self.assertEqual(agent_budgets.agent_hardening(saved, PROFILE, full, 'systemd', '5.10.0-28-amd64')['process'], 'cgroup')

    def test_only_the_systemd_manager_delegates_controllers(self):
        import agent_budgets
        full = '[cpuset cpu io memory hugetlb pids rdma]'
        self.assertEqual(agent_budgets.delegated(full, 'systemd'), ['cpu', 'cpuset', 'hugetlb', 'io', 'memory', 'pids', 'rdma'])
        for manager in ('cgroupfs', 'none', 'other'):
            with self.subTest(manager=manager):
                self.assertEqual(agent_budgets.delegated(full, manager), [])
                self.assertEqual(agent_budgets.cgroup_reason('memory', manager),
                                 f'the rootless engine uses the {manager} cgroup manager, which applies no cgroup limits')
        self.assertEqual(agent_budgets.cgroup_reason('cpu', 'systemd'),
                         'cgroup controller cpu is not delegated to the rootless engine')
        for manager in ('', 'Systemd', 'system d', 'systemd\n', 'x' * 33, None, 1):
            with self.subTest(manager=manager), self.assertRaises(agent_budgets.ControllerError):
                agent_budgets.delegated(full, manager)
        with self.assertRaises(agent_budgets.ControllerError):
            agent_budgets.delegated('cpu memory', 'systemd')
        # The hardening record follows the delegated set: cgroupfs enforces no cgroup budget.
        kernel = '6.6.87.2-microsoft-standard-WSL2'
        record = agent_budgets.agent_hardening({}, PROFILE, full, 'cgroupfs', kernel)
        self.assertEqual((record['enforced'], record['process']), ([], 'rlimit'))
        record = agent_budgets.agent_hardening({}, PROFILE, full, 'systemd', kernel)
        self.assertEqual((record['enforced'], record['process']), (['cpu', 'memory', 'pids'], 'cgroup'))

    def test_process_mechanism_follows_controllers_and_kernel(self):
        import agent_budgets
        rlimit = ('6.6.87.2-microsoft-standard-WSL2', '6.18.58.1-microsoft-standard-WSL2', '5.14',
                  '5.14.0', '5.14.0-427.13.1.el9_4.x86_64', '5.15.0-91-generic', '6.1.0-18-amd64',
                  '6.7.4-arch1-1', '6.8.9+deb13', '10.0', '5.140')
        none = ('5.13.19', '5.13', '5.10.0-28-amd64', '4.18.0-553.el8_10.x86_64', '3.10.0', '5.9',
                '', '5', '5.', 'x5.14', '5.14 ', ' 5.14', '5.14\n', '5.14-\x1b[0m', '5.14/x', '5.x',
                '12345.1', '5.14.0-' + '\u00e9', None, 514, ['5.14'])
        for kernel in rlimit:
            with self.subTest(kernel=kernel):
                self.assertEqual(agent_budgets.process_mechanism('[cpu memory]', kernel), 'rlimit')
                self.assertEqual(agent_budgets.process_mechanism('[cpu memory pids]', kernel), 'cgroup')
                self.assertIn(kernel, agent_budgets.fallback_reason(kernel))
        for kernel in none:
            with self.subTest(kernel=kernel):
                self.assertEqual(agent_budgets.process_mechanism('[]', kernel), 'none')
                self.assertEqual(agent_budgets.process_mechanism('[pids]', kernel), 'cgroup')
        # A parsed old kernel is named; an unrecognized value is never echoed.
        self.assertIn('kernel 5.10.0-28-amd64 counts the process rlimit per user',
                      agent_budgets.fallback_reason('5.10.0-28-amd64'))
        self.assertEqual(agent_budgets.fallback_reason('5.14-\x1b[0m'), 'unrecognized kernel version')
        with self.assertRaises(agent_budgets.ControllerError):
            agent_budgets.process_mechanism('pids', '6.6')

    def test_enforced_budgets_follow_the_engine_controllers(self):
        import agent_budgets
        cases = (('[cpu memory pids]', ['cpu', 'memory', 'pids'], ['memory', 'pids']),
                 ('[cpuset cpu io memory hugetlb pids rdma misc]', ['cpu', 'memory', 'pids'], ['memory', 'pids']),
                 ('[memory pids]', ['memory', 'pids'], ['memory', 'pids']),
                 ('[cpu pids]', ['cpu', 'pids'], ['pids']),
                 ('[cpu memory]', ['cpu', 'memory'], ['memory']),
                 ('[]', [], []),
                 (['pids', 'cpu', 'pids'], ['cpu', 'pids'], ['pids']))
        for value, agent, proxy in cases:
            with self.subTest(value=value):
                self.assertEqual(agent_budgets.enforced(value), agent)
                self.assertEqual(agent_budgets.enforced(value, 'proxy'), proxy)
        for value in ('cpu memory', '[cpu,memory]', '[ cpu]', '[cpu ]', '[CPU]', '[cpu\nmemory]', '',
                      None, 7, ['cpu', 1], ['../cpu'], '[' + ' '.join(['a'] * 33) + ']'):
            with self.subTest(value=value), self.assertRaises(agent_budgets.ControllerError):
                agent_budgets.enforced(value)
        with self.assertRaises(KeyError):
            agent_budgets.enforced('[cpu]', 'other')

    def test_probe_requires_effective_agent_budgets(self):
        import ast
        source = (ROOT / 'network/qualification_probe.py').read_text()
        node = next(n for n in ast.parse(source).body if isinstance(n, ast.FunctionDef) and n.name == 'effective_budgets')
        namespace = {'Path': Path}
        exec(compile(ast.Module([node], []), 'qualification_probe.py', 'exec'), namespace)
        budgets = self.identity()['hardening']['agent']
        with tempfile.TemporaryDirectory(dir=test_setting('TEST_TMPDIR')) as temporary:
            base = Path(temporary)
            membership = base / 'membership'
            def write(memory='6442450944', pids='1024', cpu='400000 100000', cgroup='0::/'):
                membership.write_text(cgroup + '\n')
                for key, value in (('memory.max', memory), ('pids.max', pids), ('cpu.max', cpu)):
                    (base / key).write_text(value + '\n')
            write()
            namespace['effective_budgets'](budgets, base, membership)
            for change in (dict(memory='max'), dict(pids='1025'), dict(cpu='max 100000'), dict(cpu='100000 100000'),
                           dict(cgroup='0::/user.slice')):
                with self.subTest(change=change):
                    write(**change)
                    with self.assertRaises((AssertionError, ValueError)):
                        namespace['effective_budgets'](budgets, base, membership)
            # Unenforced budgets must be absent: a missing interface or 'max'.
            for enforced, missing in ((['memory', 'pids'], ['cpu.max']), (['cpu', 'pids'], ['memory.max']),
                                      (['cpu', 'memory'], ['pids.max']), ([], ['cpu.max', 'memory.max', 'pids.max'])):
                with self.subTest(enforced=enforced):
                    write()
                    for key in missing:
                        (base / key).unlink()
                    partial = dict(budgets, enforced=enforced)
                    namespace['effective_budgets'](partial, base, membership)
                    for key in missing:
                        (base / key).write_text(('max 100000' if key == 'cpu.max' else 'max') + '\n')
                    namespace['effective_budgets'](partial, base, membership)
                    write()
                    if missing:
                        with self.assertRaises(AssertionError):
                            namespace['effective_budgets'](partial, base, membership)
                    for key in missing:
                        (base / key).unlink()
                    with self.assertRaises(AssertionError):
                        namespace['effective_budgets'](dict(budgets, enforced=['cpu', 'memory', 'pids']), base, membership)
            # The process rlimit fallback: no pids cgroup limit and 'Max processes' at the budget.
            limits = base / 'limits'
            fallback = dict(budgets, enforced=['cpu', 'memory'], process='rlimit')
            def rlimit(soft, hard):
                limits.write_text('Limit Soft Limit Hard Limit Units\nMax open files 1024 1024 files\n'
                                  f'Max processes {soft} {hard} processes\n')
            write(pids='max')
            rlimit(1024, 1024)
            namespace['effective_budgets'](fallback, base, membership, limits)
            (base / 'pids.max').unlink()
            namespace['effective_budgets'](fallback, base, membership, limits)
            for soft, hard in ((256, 256), (512, 1024), ('unlimited', 'unlimited')):
                with self.subTest(soft=soft, hard=hard), self.assertRaises(AssertionError):
                    rlimit(soft, hard)
                    namespace['effective_budgets'](fallback, base, membership, limits)
            limits.write_text('Max open files 1024 1024 files\n')
            with self.assertRaises(AssertionError):
                namespace['effective_budgets'](fallback, base, membership, limits)
            rlimit(1024, 1024)
            write(pids='1024')
            with self.assertRaises(AssertionError):
                namespace['effective_budgets'](fallback, base, membership, limits)

    def test_missing_report_names_budgets_as_a_cause(self):
        with tempfile.TemporaryDirectory(dir=test_setting('TEST_TMPDIR')) as temporary:
            root = Path(temporary)
            (root / 'qualification').mkdir(mode=0o700)
            with patch.object(records, 'trusted_path', side_effect=lambda path, writable, directory=False: Path(path)), \
                    self.assertRaisesRegex(ValueError, 'agent budgets/lifetime; rerun --hull-qualify'):
                records.read(root, self.identity(), [])

    def test_managed_bootstrap_qualifies_new_boot_mode_and_budgets(self):
        identity = dict(self.identity(), mode='offline', policy='', security={'boot': str(uuid.uuid4())})
        new_boot = dict(identity, security={'boot': str(uuid.uuid4())})
        mirror = dict(new_boot, mode='mirror')
        new_budget = copy.deepcopy(mirror)
        new_budget['hardening']['agent']['pids'] = 2048
        gate = unittest.mock.Mock()
        gate.deadline = time.monotonic() + 10
        env = {'CONTAINER_HOST': 'unix:///some/socket', name('NETWORK'): 'offline'}
        with tempfile.TemporaryDirectory(dir=test_setting('TEST_TMPDIR')) as directory, \
                patch.object(qualify, 'ROOT', Path(directory)), patch.object(qualify, 'writable', return_value=[]), \
                patch.object(qualify, 'Gate', return_value=gate), patch.object(records, 'code_files', return_value=()), \
                patch.object(qualify.agent_profile, 'load', return_value=qualify.PROFILE), \
                patch.object(records, 'fingerprint') as fingerprint, patch.dict(os.environ, env, clear=True), \
                patch.object(sys, 'argv', ['qualify.py', 'bootstrap']), redirect_stdout(io.StringIO()) as output:
            root = Path(directory)
            for current in (identity, new_boot, mirror, new_budget):
                with self.subTest(identity=current):
                    fingerprint.return_value = current, True
                    gate.reset_mock()
                    qualify.main()
                    gate.qualify.assert_called_once_with(current)
                    self.assertEqual(records.read(root, current, [])['identity'], current)
                    gate.reset_mock()
                    with patch.object(qualify, 'bootstrap_lock', side_effect=AssertionError):
                        qualify.main()
                    gate.qualify.assert_not_called()
            self.assertEqual(output.getvalue(), '')

            path = root / 'qualification' / (records.digest(records.canonical(new_budget)) + '.json')
            path.write_text('{}')
            with self.assertRaises(records.PolicyError) as invalid:
                qualify.main()
            self.assertNotIsInstance(invalid.exception, records.MissingReport)
            self.assertEqual(path.read_text(), '{}')
            path.unlink()
            path.symlink_to(root / 'missing')
            with self.assertRaisesRegex(records.PolicyError, 'cannot be a symlink'):
                qualify.main()
            gate.qualify.assert_not_called()

            absent = dict(new_budget, security={'boot': str(uuid.uuid4())})
            fingerprint.return_value = absent, True
            with patch.object(sys, 'argv', ['qualify.py', 'bootstrap', '--engine']), \
                    self.assertRaisesRegex(qualify.GateError, 'session container engine is not qualified'):
                qualify.main()
            gate.qualify.assert_not_called()
            with patch.object(sys, 'argv', ['qualify.py', 'check']), self.assertRaises(records.MissingReport):
                qualify.main()
            gate.qualify.assert_not_called()
            gate.qualify.side_effect = qualify.GateError('positive control unavailable')
            with self.assertRaisesRegex(qualify.GateError, 'positive control unavailable'):
                qualify.main()
            with self.assertRaises(records.MissingReport):
                records.read(root, absent, [])

    def test_concurrent_managed_bootstraps_reuse_the_first_successful_report(self):
        identity = dict(self.identity(), mode='offline')
        gate = unittest.mock.Mock()
        gate.deadline = time.monotonic() + 10
        entered, waiting, finish = threading.Event(), threading.Event(), threading.Event()
        flock = qualify.fcntl.flock

        def held_gate(_identity):
            entered.set()
            self.assertTrue(finish.wait(5), 'second launch did not reach the lock')

        def observe_lock(descriptor, operation):
            try:
                flock(descriptor, operation)
            except BlockingIOError:
                waiting.set()
                raise

        gate.qualify.side_effect = held_gate
        env = {'CONTAINER_HOST': 'unix:///some/socket', name('NETWORK'): 'offline'}
        with tempfile.TemporaryDirectory(dir=test_setting('TEST_TMPDIR')) as directory, \
                patch.object(qualify, 'ROOT', Path(directory)), patch.object(qualify, 'writable', return_value=[]), \
                patch.object(qualify, 'Gate', return_value=gate), patch.object(records, 'code_files', return_value=()), \
                patch.object(qualify.agent_profile, 'load', return_value=qualify.PROFILE), \
                patch.object(records, 'fingerprint', return_value=(identity, True)), \
                patch.object(qualify.fcntl, 'flock', side_effect=observe_lock), \
                patch.object(sys, 'argv', ['qualify.py', 'bootstrap']), patch.dict(os.environ, env, clear=True), \
                ThreadPoolExecutor(max_workers=2) as workers:
            first = workers.submit(qualify.main)
            try:
                self.assertTrue(entered.wait(5))
                second = workers.submit(qualify.main)
                self.assertTrue(waiting.wait(5))
                gate.qualify.assert_called_once_with(identity)
            finally:
                finish.set()
            first.result(timeout=5)
            second.result(timeout=5)
            gate.qualify.assert_called_once_with(identity)
            self.assertTrue(records.read(Path(directory), identity, [])['reusable'])

    def test_bootstrap_lock_wait_is_bounded_and_interruption_releases_lock(self):
        identity = self.identity()
        with tempfile.TemporaryDirectory(dir=test_setting('TEST_TMPDIR')) as directory, \
                patch.object(qualify, 'ROOT', Path(directory)), patch.object(qualify, 'ACTIVE_GATE', None):
            with self.assertRaisesRegex(qualify.GateError, 'qualification interrupted'):
                with qualify.bootstrap_lock(identity, [], time.monotonic() + 5):
                    with self.assertRaisesRegex(qualify.GateError, 'timed out waiting'):
                        with qualify.bootstrap_lock(identity, [], time.monotonic() + .1):
                            self.fail('unexpectedly acquired the held qualification lock')
                    qualify.interrupted(signal.SIGTERM, None)
            with qualify.bootstrap_lock(identity, [], time.monotonic() + 5) as waited:
                self.assertFalse(waited)

    def test_release_measured_requires_exact_protected_acceptance_entry(self):
        identity = self.identity()
        self.assertEqual(records.evidence_status(dict(schema=1, fingerprints=[]), identity), 'locally-qualified')
        value = dict(schema=1, fingerprints=[records.digest(records.canonical(identity))])
        self.assertEqual(records.evidence_status(value, identity), 'release-measured')
        changed = identity | {'runtime':'e'*64}
        self.assertEqual(records.evidence_status(value, changed), 'locally-qualified')
        for invalid in ({}, dict(schema=True, fingerprints=[]), dict(schema=1, fingerprints=['*'])):
            with self.assertRaises(ValueError):
                records.evidence_status(invalid, identity)

    def test_bounded_subprocess_group_cleanup(self):
        with tempfile.TemporaryDirectory() as temporary:
            pidfile = Path(temporary) / 'pid'
            script = """import os,signal,sys,time
child=os.fork()
if child:
 time.sleep(.1); sys.exit(0)
signal.signal(signal.SIGTERM,signal.SIG_IGN)
open(sys.argv[1],'w').write(str(os.getpid()))
os.close(0); os.close(1); os.close(2)
time.sleep(60)
"""
            gate = qualify.Gate(os.environ)
            gate.run([sys.executable, '-c', script, str(pidfile)], timeout=3)
            pid = int(pidfile.read_text())
            deadline = time.monotonic()+2
            while time.monotonic()<deadline:
                if process_gone_or_zombie(pid):
                    break
                time.sleep(.02)
            else:
                os.kill(pid, signal.SIGKILL)
                self.fail('owned descendant survived group cleanup')
            started = time.monotonic()
            with self.assertRaises(subprocess.TimeoutExpired):
                gate.run([sys.executable, '-c',
                    'import signal,time; signal.signal(signal.SIGTERM,signal.SIG_IGN); time.sleep(60)'],
                    timeout=.2)
            self.assertLess(time.monotonic() - started, 5)
            self.assertIsNone(gate.process)

    def test_missing_mode_follows_the_profile_default(self):
        for value in (None, ''):
            env = {} if value is None else {name('NETWORK'): value}
            self.assertEqual(records.selected_mode(PROFILE, env), 'provider' if PROFILE.auth else 'offline')
        shell = agent_profile.load(SHELL_FIXTURE / 'profile.json')
        self.assertEqual(records.selected_mode(shell, {}), 'offline')
        self.assertEqual(records.selected_mode(PROFILE, {name('NETWORK'): 'offline'}), 'offline')

    def test_code_identity_binds_wrapper_profile_and_policy(self):
        files = records.code_files(PROFILE)
        for path in (PROFILE.wrapper, agent_profile.PROFILE, agent_profile.POLICY, 'launcher/core.sh',
                     'agent/launcher.sh', 'network/agent_profile.py', 'network/bin/hull-egress-guard'):
            self.assertIn(path, files)
        identity = self.identity()
        report = dict(schema=1, identity=identity, fingerprint=records.digest(records.canonical(identity)),
                      checks={check: 'passed' for check in records.expected_checks(True)},
                      reusable=True, measured_at='2026-11-08T00:00:00+00:00')
        changed = copy.deepcopy(identity)
        changed['code'][agent_profile.PROFILE] = 'f' * 64
        with self.assertRaises(ValueError):
            records.validate_report(report, changed)

    def test_changed_protected_profile_stops_the_gate(self):
        other = agent_profile.validate(json.loads((ROOT / agent_profile.PROFILE).read_text()) | {'display_name': 'Changed'})
        with tempfile.TemporaryDirectory(dir=test_setting('TEST_TMPDIR')) as temporary, patch.object(qualify,'ROOT',Path(temporary)), \
                patch.object(qualify,'trusted_path',side_effect=lambda path,*a,**k:Path(path)), \
                patch.object(qualify.agent_profile,'load',return_value=other), \
                patch.object(qualify,'Gate') as gate, \
                patch.object(sys,'argv',['qualify.py','qualify']), \
                patch.dict(os.environ,{'CONTAINER_HOST':'unix:///some/socket',name('NETWORK'):'offline'},clear=True):
            with self.assertRaisesRegex(qualify.GateError,'profile changed'):
                qualify.main()
            gate.assert_not_called()

    def test_unknown_policy_requalifies_and_changed_inputs_cannot_publish(self):
        identity=self.identity()
        for changed in (False, True):
            gate=unittest.mock.Mock()
            gate.deadline = time.monotonic() + 10
            snapshots=[(identity,False),(identity | {'runtime':'changed'} if changed else identity,False)]
            with tempfile.TemporaryDirectory(dir=test_setting('TEST_TMPDIR')) as temporary, patch.object(qualify,'ROOT',Path(temporary)), \
                    patch.object(qualify,'trusted_path',side_effect=lambda path,*a,**k:Path(path)), \
                    patch.object(qualify.records,'trusted_path',side_effect=lambda path,*a,**k:Path(path)), \
                    patch.object(qualify,'Gate',return_value=gate), patch.object(qualify.records,'code_files',return_value=()), \
                    patch.object(qualify.agent_profile,'load',return_value=qualify.PROFILE), \
                    patch.object(qualify.records,'fingerprint',side_effect=snapshots), \
                    patch.object(qualify.records,'read',return_value={'reusable':False}), \
                    patch.object(qualify.records,'publish') as publish, \
                    patch.object(qualify.records,'status',return_value='locally-qualified'), \
                    patch.object(sys,'argv',['qualify.py','check']), \
                    patch.dict(os.environ,{'CONTAINER_HOST':'unix:///some/socket',name('NETWORK'):'offline'},clear=True):
                if changed:
                    with self.assertRaisesRegex(qualify.GateError,'changed'):
                        qualify.main()
                    publish.assert_not_called()
                else:
                    with redirect_stdout(io.StringIO()) as output:
                        qualify.main()
                    self.assertEqual(output.getvalue(),'')
                    publish.assert_called_once()
                gate.qualify.assert_called_once_with(identity)
                self.assertTrue(gate.cleanup.called)

    def test_failed_control_cannot_publish_a_success_report(self):
        gate=unittest.mock.Mock()
        gate.qualify.side_effect=qualify.GateError('positive control unavailable')
        with tempfile.TemporaryDirectory(dir=test_setting('TEST_TMPDIR')) as temporary, patch.object(qualify,'ROOT',Path(temporary)), \
                patch.object(qualify,'trusted_path',side_effect=lambda path,*a,**k:Path(path)), \
                patch.object(qualify,'Gate',return_value=gate), patch.object(qualify.records,'code_files',return_value=()), \
                    patch.object(qualify.agent_profile,'load',return_value=qualify.PROFILE), \
                patch.object(qualify.records,'fingerprint',return_value=(self.identity(),True)), \
                patch.object(qualify.records,'publish') as publish, \
                patch.object(sys,'argv',['qualify.py','qualify']), \
                patch.dict(os.environ,{'CONTAINER_HOST':'unix:///some/socket',name('NETWORK'):'offline'},clear=True):
            with self.assertRaisesRegex(qualify.GateError,'unavailable'):
                qualify.main()
            publish.assert_not_called()
            self.assertTrue(gate.cleanup.called)
            gate.qualify.side_effect = None
            gate.cleanup.side_effect = [None, qualify.GateError('cleanup unavailable')]
            with self.assertRaisesRegex(qualify.GateError, 'cleanup unavailable'):
                qualify.main()
            publish.assert_not_called()


@unittest.skipUnless(test_setting('RUNTIME_TESTS') == '1', 'requires disposable native rootless harness')
class QualificationRuntime(unittest.TestCase):
    """The installed gate through this checkout's own wrapper and real profile.

    Launchers are per-wrapper files, so this runtime gate uses the checkout's
    profile; the gate behaves the same in every wrapper.
    """
    @classmethod
    def setUpClass(cls):
        cls.guard = tempfile.TemporaryDirectory(prefix='qualification-guard-', dir=test_setting('TEST_STATE_ROOT'))
        cls.addClassCleanup(cls.guard.cleanup)
        result = subprocess.run(['bash', str(REAL_ROOT/'network/build-guard.sh'), cls.guard.name],
            env=os.environ | {real_env('MAINTENANCE'):'1'}, capture_output=True, text=True, timeout=60)
        if result.returncode:
            raise RuntimeError(result.stderr)
        tag = REAL_PROFILE.image('proxy', 'qualification-test-' + uuid.uuid4().hex)
        cls.addClassCleanup(subprocess.run, ['podman', 'rmi', '--force', tag],
                            capture_output=True, timeout=30)
        result = subprocess.run(['podman', 'build', '--pull=never', '--tag', tag,
            '--file', str(REAL_ROOT/'network/Containerfile'), str(REAL_ROOT/'network')],
            capture_output=True, text=True, timeout=60)
        if result.returncode:
            raise RuntimeError(result.stdout + result.stderr)
        cls.proxy_image = subprocess.check_output(['podman', 'image', 'inspect',
            '--format', '{{.Id}}', tag], text=True).strip()

    def setUp(self):
        self.directory = tempfile.TemporaryDirectory(prefix='qualification-', dir=test_setting('TEST_STATE_ROOT'))
        self.addCleanup(self.directory.cleanup)
        self.base = Path(self.directory.name)
        self.install = self.base/'installed'; self.install.mkdir(mode=0o700)
        install_qualified_files(self.install)
        shutil.copytree(self.guard.name, self.install/'network/bin')
        # With the engine image prepared, the installation gets the engine's seccomp
        # profile as setup would write it, so qualification also runs the engine case.
        engine_image = os.environ.get(real_env('ENGINE_IMAGE'), REAL_PROFILE.image('engine', 'latest'))
        if subprocess.run(['podman', 'image', 'exists', engine_image], capture_output=True).returncode == 0:
            default = subprocess.run(['podman', 'info', '--format', '{{.Host.Security.SECCOMPProfilePath}}'],
                                     capture_output=True, text=True, check=True).stdout.strip()
            content = subprocess.run(['podman', 'run', '--rm', '--network=none', '--volume', default + ':/default.json:ro',
                                      '--entrypoint', 'cat', os.environ.get(real_env('IMAGE'), AGENT_IMAGE),
                                      '/default.json'], capture_output=True, check=True).stdout
            (self.base/'default-seccomp.json').write_bytes(content)
            sys.path.insert(0, str(REAL_ROOT/'setup'))
            import engine as engine_module
            engine_module.write_seccomp(self.base/'default-seccomp.json', self.install/'launcher/engine/seccomp.json')
        # A workspace name of its own: runs on one engine never share a name prefix.
        self.project=self.base/f'project-{secrets.token_hex(3)}'; self.project.mkdir()
        self.home=self.base/'home'; self.home.mkdir(mode=0o700)
        self.runtime=self.base/'egress'; self.runtime.mkdir(mode=0o700)
        self.env=dict(PATH=os.environ['PATH'], HOME=str(self.home),
            CONTAINER_HOST=os.environ['CONTAINER_HOST'])
        self.env.update({real_env('NETWORK'): 'offline', real_env('STATE_DIR'): str(self.base/'state'),
            real_env('NETWORK_RUNTIME_DIR'): str(self.runtime),
            real_env('IMAGE'): os.environ.get(real_env('IMAGE'), AGENT_IMAGE)})

    def command(self, *args, input=None, timeout=325):
        return subprocess.run(['bash', str(self.install/REAL_PROFILE.wrapper), *args],
            cwd=self.project, env=self.env, input=input, capture_output=True, text=True, timeout=timeout)

    def test_installed_mirror_qualification_requires_its_own_report(self):
        self.env.update({real_env('NETWORK'): 'mirror', real_env('EGRESS_IMAGE'): self.proxy_image})
        result = self.command('--hull-shell', input='touch agent-started\n')
        self.assertNotEqual(result.returncode, 0)
        self.assertFalse((self.project / 'agent-started').exists())
        result = self.command('--hull-qualify')
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        reports = list((self.install / 'qualification').glob('*.json'))
        self.assertEqual(len(reports), 1)
        report = json.loads(reports[0].read_text())
        self.assertEqual(report['identity']['mode'], 'mirror')
        self.assertTrue(all(report['checks'].get(name) == 'passed' for name in records.MIRROR_CHECKS))

    def test_installed_offline_qualification_missing_stale_and_unsafe_reports(self):
        result=self.command('--hull-shell', input='touch agent-started\n')
        self.assertNotEqual(result.returncode,0)
        self.assertIn('qualification',result.stderr)
        self.assertFalse((self.project/'agent-started').exists())
        result=self.command('--hull-qualify')
        self.assertEqual(result.returncode,0,result.stdout+result.stderr)
        self.assertIn('HULL_QUALIFICATION_OK',result.stdout)
        paths=list((self.install/'qualification').glob('*.json'))
        self.assertEqual(len(paths),1)
        report=json.loads(paths[0].read_text())
        self.assertEqual(report['identity']['hardening']['memory'],268435456)
        self.assertEqual(report['identity']['hardening']['agent']['pids'],1024)
        result=self.command('--hull-shell',input='printf qualified-startup-ok\n')
        self.assertEqual(result.returncode,0,result.stdout+result.stderr)
        self.assertIn('qualified-startup-ok',result.stdout)
        # An exported budget that differs from the qualified one needs requalification.
        self.env[real_env('PIDS_LIMIT')]='2048'
        result=self.command('--hull-shell',input='touch agent-started\n')
        self.assertNotEqual(result.returncode,0)
        self.assertIn('agent budgets/lifetime',result.stderr)
        self.assertFalse((self.project/'agent-started').exists())
        self.env[real_env('PIDS_LIMIT')]='1024'
        result=self.command('--hull-shell',input='printf explicit-default-ok\n')
        self.assertEqual(result.returncode,0,result.stdout+result.stderr)
        del self.env[real_env('PIDS_LIMIT')]
        helper=self.install/'network/platform_check.py'
        helper.chmod(0o666)
        result=self.command('--hull-shell',input='touch agent-started\n')
        self.assertNotEqual(result.returncode,0)
        self.assertIn('network policy preflight failed',result.stderr)
        helper.chmod(0o644)
        paths[0].chmod(0o644)
        self.assertNotEqual(self.command('--hull-shell',input='touch agent-started\n').returncode,0)
        paths[0].chmod(0o600)
        code=self.install/'network/qualification_probe.py'
        code.write_text(code.read_text()+'\n# changed enforcement fixture\n')
        self.assertNotEqual(self.command('--hull-shell',input='touch agent-started\n').returncode,0)
        self.assertFalse((self.project/'agent-started').exists())

    def test_installed_provider_qualification_and_fixed_probe_cannot_run_application(self):
        if REAL_PROFILE.auth:
            image=self.proxy_image
            policy=self.install/'policy.json'; shutil.copyfile(REAL_POLICY_FILE,policy)
            method=max(REAL_PROFILE.auth, key=lambda m: (len(REAL_PROFILE.auth[m]['hosts']), m))
            self.env.update({real_env('NETWORK'):'provider',real_env('NETWORK_PROFILE'):REAL_PROFILE.policy_profile(method),
                real_env('NETWORK_POLICY'):str(policy),real_env('EGRESS_IMAGE'):image})
            result=self.command('--hull-qualify')
            self.assertEqual(result.returncode,0,result.stdout+result.stderr)
            report=json.loads(next((self.install/'qualification').glob('*.json')).read_text())
            self.assertEqual(report['checks']['tls-mismatch-zero-bytes'],'passed')
            self.assertEqual(report['checks']['proxy-loss'],'passed')
        else:
            # NO_METHODS: provider qualification is unavailable; the fixed probe
            # must still refuse every application command in offline mode.
            result=self.command('--hull-qualify')
            self.assertEqual(result.returncode,0,result.stdout+result.stderr)
        for args in (('--hull-qualify','--hull-shell'), ('--hull-qualify-probe','touch','agent-started')):
            self.assertNotEqual(self.command(*args).returncode,0)
        result=self.command('--hull-qualify-probe')
        self.assertNotEqual(result.returncode,0)
        self.assertFalse((self.project/'agent-started').exists())
        data=dict(schema=1,token='a'*32,workspace=str(self.project),addresses=['127.0.0.1','::1'],ipv6=True,provider=bool(REAL_PROFILE.auth),tls=False)
        path=self.install/'bad-input.json'
        path.write_text(json.dumps(data | {'command':'touch agent-started'}))
        self.env[real_env('QUALIFICATION_INPUT')]=str(path)
        self.assertNotEqual(self.command('--hull-qualify-probe').returncode,0)
        path=self.project/'writable-input.json'; path.write_text(json.dumps(data))
        self.env[real_env('QUALIFICATION_INPUT')]=str(path)
        self.assertNotEqual(self.command('--hull-qualify-probe').returncode,0)
        self.assertFalse((self.project/'agent-started').exists())

    def test_ordinary_report_check_interruption_preserves_shutdown_budget(self):
        engine=shutil.which('podman')
        directory=self.base/'shim'; directory.mkdir()
        marker=self.base/'check-started'; counter=self.base/'host-query'
        script=directory/'podman'
        script.write_text("""#!/usr/bin/env python3
import os,pathlib,signal,sys,time
args=sys.argv[1:]
if args and args[0]=='info' and args[-1]=='{{json .Host}}':
 p=pathlib.Path(os.environ['QUALIFY_COUNTER'])
 if p.exists():
  signal.signal(signal.SIGTERM,signal.SIG_IGN)
  pathlib.Path(os.environ['QUALIFY_MARKER']).write_text(str(os.getpid()))
  time.sleep(300)
 p.touch()
os.execv(os.environ['QUALIFY_ENGINE'],[os.environ['QUALIFY_ENGINE'],*args])
""")
        script.chmod(0o700)
        env=self.env | dict(PATH=str(directory)+':'+self.env['PATH'], QUALIFY_ENGINE=engine,
                           QUALIFY_MARKER=str(marker),QUALIFY_COUNTER=str(counter))
        process=subprocess.Popen(['bash',str(self.install/REAL_PROFILE.wrapper),'--hull-shell'],
            env=env,cwd=self.project,stdin=subprocess.PIPE,stdout=subprocess.PIPE,stderr=subprocess.PIPE,text=True)
        try:
            deadline=time.monotonic()+20
            while not marker.exists() and process.poll() is None and time.monotonic()<deadline:
                time.sleep(.02)
            self.assertTrue(marker.exists(),'ordinary check did not reach metadata inspection')
            started=time.monotonic(); process.terminate()
            stdout,stderr=process.communicate('touch agent-started\n',timeout=23)
            self.assertEqual(process.returncode,143,stdout+stderr)
            self.assertLess(time.monotonic()-started,21)
            self.assertFalse((self.project/'agent-started').exists())
            pid=int(marker.read_text())
            self.assertTrue(process_gone_or_zombie(pid))
        finally:
            if process.poll() is None:
                process.kill(); process.communicate()

    def test_cancelled_gate_has_no_report_and_cleans_only_its_resources(self):
        process=subprocess.Popen(['bash',str(self.install/REAL_PROFILE.wrapper),'--hull-qualify'],
            cwd=self.project,env=self.env,stdin=subprocess.DEVNULL,stdout=subprocess.PIPE,stderr=subprocess.PIPE,text=True)
        try:
            deadline=time.monotonic()+30
            configs=[]
            while not configs and process.poll() is None and time.monotonic()<deadline:
                configs=list(self.base.glob(REAL_WORK_GLOB+'/shared/input.json'))
                time.sleep(.02)
            self.assertTrue(configs, 'gate did not reach owned fixture setup')
            token=json.loads(configs[0].read_text())['token']
            process.terminate()
            stdout,stderr=process.communicate(timeout=40)
            self.assertNotEqual(process.returncode,0,stdout+stderr)
            self.assertEqual(list((self.install/'qualification').glob('*.json')),[])
            result=subprocess.check_output(['podman','ps','--all','--filter',
                'label='+REAL_QUALIFICATION_LABEL+'='+token,'--format','{{.ID}}'],text=True).strip()
            self.assertEqual(result,'')
            self.assertEqual(list(self.base.glob(REAL_WORK_GLOB+'')),[])
        finally:
            if process.poll() is None:
                process.kill(); process.communicate()

    def test_cancelled_tls_gate_is_bounded_and_cleans_owned_resources(self):
        if not REAL_PROFILE.auth:
            self.skipTest(NO_METHODS + '; the controlled TLS stage runs only in provider qualification')
        image=self.proxy_image
        policy=self.install/'policy.json'; shutil.copyfile(REAL_POLICY_FILE,policy)
        self.env.update({real_env('NETWORK'):'provider',real_env('NETWORK_PROFILE'):REAL_PROFILE.policy_profile(max(REAL_PROFILE.auth, key=lambda m: (len(REAL_PROFILE.auth[m]['hosts']), m))),
            real_env('NETWORK_POLICY'):str(policy),real_env('EGRESS_IMAGE'):image})
        # Instrument only this disposable installed fixture to hold the TLS
        # subprocess open after actual matching/mismatching handshake checks.
        probe=self.install/'network/qualification_probe.py'
        source=probe.read_text()
        source=source.replace("    print('qualification-proxy-loss-ready', flush=True)",
            "    Path('/workspace/cancel-tls-ready').touch()\n    __import__('time').sleep(60)\n"
            "    print('qualification-proxy-loss-ready', flush=True)")
        probe.write_text(source)
        process=subprocess.Popen(['bash',str(self.install/REAL_PROFILE.wrapper),'--hull-qualify'],
            cwd=self.project,env=self.env,stdin=subprocess.DEVNULL,stdout=subprocess.PIPE,stderr=subprocess.PIPE,text=True)
        try:
            deadline=time.monotonic()+100; markers=[]
            while not markers and process.poll() is None and time.monotonic()<deadline:
                markers=list(self.base.glob(REAL_WORK_GLOB+'/tls/project/cancel-tls-ready'))
                time.sleep(.02)
            self.assertTrue(markers,'gate did not reach controlled TLS stage')
            config=markers[0].parents[1]/'input.json'
            token=json.loads(config.read_text())['token']
            started=time.monotonic(); process.terminate()
            stdout,stderr=process.communicate(timeout=18)
            self.assertNotEqual(process.returncode,0,stdout+stderr)
            self.assertLess(time.monotonic()-started,15)
            self.assertEqual(list((self.install/'qualification').glob('*.json')),[])
            owned=subprocess.check_output(['podman','ps','--all','--filter',
                'label='+REAL_QUALIFICATION_LABEL+'='+token,'--format','{{.ID}}'],text=True).strip()
            self.assertEqual(owned,'')
            self.assertEqual(list(self.base.glob(REAL_WORK_GLOB+'')),[])
        finally:
            if process.poll() is None:
                process.kill(); process.communicate()

    def test_concurrent_gates_publish_complete_atomic_reports(self):
        children=[subprocess.Popen(['bash',str(self.install/REAL_PROFILE.wrapper),'--hull-qualify'],
            cwd=self.project,env=self.env,stdin=subprocess.DEVNULL,stdout=subprocess.PIPE,stderr=subprocess.PIPE,text=True)
            for _ in range(2)]
        try:
            for child in children:
                stdout,stderr=child.communicate(timeout=325)
                self.assertEqual(child.returncode,0,stdout+stderr)
            reports=list((self.install/'qualification').glob('*.json'))
            self.assertEqual(len(reports),1)
            value=json.loads(reports[0].read_text())
            records.validate_report(value,value['identity'])
            self.assertEqual(list(self.base.glob(REAL_WORK_GLOB+'')),[])
        finally:
            for child in children:
                if child.poll() is None:
                    child.terminate(); child.communicate(timeout=40)

    def test_record_publication_is_atomic_and_refuses_unsafe_paths(self):
        identity=QualificationContracts().identity()
        records.publish(self.install,identity,True,[])
        path=next((self.install/'qualification').glob('*.json'))
        old=path.read_bytes()
        with patch.object(records.os,'replace',side_effect=OSError('synthetic publication failure')):
            with self.assertRaises(OSError):
                records.publish(self.install,identity,True,[])
        self.assertEqual(path.read_bytes(),old)
        self.assertEqual(list(path.parent.glob('.qualification-*')),[])
        saved=path.parent/'saved'; path.rename(saved); path.symlink_to(saved.name)
        with self.assertRaises(ValueError):
            records.read(self.install,identity,[])
        path.unlink(); saved.rename(path); path.chmod(0o644)
        with self.assertRaises(ValueError):
            records.publish(self.install,identity,True,[])
        self.assertEqual(path.stat().st_mode & 0o777,0o644)
