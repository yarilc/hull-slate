"""Bounded installation qualification. Never runs a supplied application command."""
from contextlib import ExitStack, contextmanager
import fcntl
import importlib.util
import json
import os
from pathlib import Path
import re
import select
import signal
import socket
import stat
import subprocess
import sys
import tempfile
import threading
import time
import uuid

ROOT = Path(__file__).resolve().parents[1]
ACTIVE_GATE = None
# Connected Unix positive-control endpoints served by the confined fixture.
UNIX_CONTROLS = ('external.sock', 'seq.sock', 'dgram.sock')
# The controlled TLS peer of the TLS phase: the provider fixture policy's only
# destination, and the mirror fixture proxy's session allowlist (connect.json).
FIXTURE_DESTINATION = {'host': 'qualification.invalid', 'port': 8443, 'addresses': ['127.0.0.1']}
sys.path.insert(0, str(ROOT / 'network'))
from policy import PolicyError, canonical, load, trusted_path
import agent_budgets
import agent_profile
import qualification_records as records

# Diagnostics before validation use the unverified name; every decision below
# uses the profile loaded through the protected-path check in main().
try:
    PROFILE = agent_profile.load()
except PolicyError as error:
    print('hull-egress: status=qualification-required: ' + str(error), file=sys.stderr)
    sys.exit(1)
PREFIX = PROFILE.message_prefix
module = importlib.util.spec_from_file_location('sandbox_platform', ROOT / 'network/platform_check.py')
platform = importlib.util.module_from_spec(module)
module.loader.exec_module(platform)
module = importlib.util.spec_from_file_location('sandbox_engine', ROOT / 'setup/engine.py')
engine_module = importlib.util.module_from_spec(module)
module.loader.exec_module(engine_module)
module = importlib.util.spec_from_file_location('sandbox_common', ROOT / 'setup/common.py')
common_module = importlib.util.module_from_spec(module)
module.loader.exec_module(common_module)
# Fixed probes of the session engine (design D10): its effective hardening, and a
# nested container's views and network reach. They admit no application command.
# PID 1 is the engine's init (catatonit) after the startup program's hand-over: the engine user,
# with the ownership-change capability in its bounding set only, and no root process in the engine
# (support-nested-systemd-containers, design D5). No FUSE device: nested containers run on kernel
# overlay (use-native-overlay-in-session-engine, design D2).
ENGINE_STATE = (r'''grep -E '^(Uid|CapPrm|CapEff|CapBnd|CapAmb|NoNewPrivs|Seccomp):' /proc/1/status | tr -s '\t' ' ' && '''
                r'''echo "root=$(grep -l '^Uid:[[:space:]]*0[[:space:]]' /proc/[0-9]*/status 2>/dev/null | wc -l)" && '''
                r'''echo "uid=$(id -u)" && '''
                r'''echo "map=$(tr -s ' ' < /proc/self/uid_map | grep '^ 1000 ' | tr ' ' ':' | cut -c2-)" && '''
                r'''echo "fuse=$(test -e /dev/fuse && echo present || echo absent) tun=$(stat -c %A /dev/net/tun | cut -c1)" && '''
                r'''{ touch /var/lib/shared/qualification-write 2>/dev/null && echo store=writable || echo store=read-only; }''')
NESTED_PROBE = (r'''echo "pid1=$(cat /proc/1/comm)"; echo "procs=$(ls /proc | grep -c '^[0-9]')"; '''
                r'''echo "host=$(cat /proc/sys/kernel/hostname)"; echo "secrets=$(ls -A /run/secrets 2>/dev/null | wc -l)"; '''
                r'''echo "routes=$(tail -n +2 /proc/net/route | wc -l)"; '''
                r'''if timeout 3 bash -c 'exec 3<>/dev/tcp/1.1.1.1/443' 2>/dev/null; then echo tcp=open; else echo tcp=closed; fi''')


# Write each limit file of the engine's cgroup namespace root back with its own value; never
# cgroup.kill or cgroup.freeze. Every write must fail: the kernel's nsdelegate rule protects the
# session budgets, whoever owns the files (support-nested-systemd-containers, design D5).
LIMIT_PROBE = (r'''for f in memory.max memory.high pids.max cpu.max cgroup.max.descendants cgroup.max.depth; do '''
               r'''[ -e /sys/fs/cgroup/$f ] || continue; v=$(cat /sys/fs/cgroup/$f); '''
               r'''if { printf '%s\n' "$v" > /sys/fs/cgroup/$f; } 2>/dev/null; then echo "limit=$f:writable"; '''
               r'''else echo "limit=$f:denied"; fi; done''')
# A nested container in the engine's cgroup namespace: its own cgroup, then the limit probe.
NESTED_CGROUP_PROBE = r'''echo "cgroup=$(cat /proc/self/cgroup)"; ''' + LIMIT_PROBE


def limits_denied(output):
    """Whether every limit file probe line reports a denied write, with at least the two of any cgroup."""
    results = [line.split('=', 1)[1] for line in output.splitlines() if line.startswith('limit=')]
    return len(results) >= 2 and all(re.fullmatch(r'[a-z.]+:denied', result) for result in results)


class GateError(ValueError):
    pass


def stop(process, grace=1):
    # Keep ownership of the group even if the leader has exited while its
    # descendants still hold pipes. Never kill a group selected by user input.
    try:
        os.killpg(process.pid, signal.SIGTERM)
    except ProcessLookupError:
        pass
    try:
        process.communicate(timeout=grace)
    except subprocess.TimeoutExpired:
        pass
    try:
        os.killpg(process.pid, signal.SIGKILL)
    except ProcessLookupError:
        pass
    process.communicate(timeout=2)


class Gate:
    def __init__(self, env):
        self.env = env.copy()
        self.deadline = time.monotonic() + 300
        self.token = uuid.uuid4().hex
        self.process = None
        self.cancelled = False
        # The engine's cgroup delegation state, recorded with its checks.
        self.engine_cgroup = None

    def run(self, command, *, env=None, timeout=30, input=None, cwd=None, merge_stderr=False):
        remaining = min(timeout, self.deadline - time.monotonic())
        if remaining <= 0:
            raise GateError('qualification deadline expired')
        process = subprocess.Popen([str(value) for value in command], env=env or self.env, cwd=cwd,
            stdin=subprocess.PIPE if input is not None else subprocess.DEVNULL,
            stdout=subprocess.PIPE, stderr=subprocess.STDOUT if merge_stderr else subprocess.PIPE,
            text=True, start_new_session=True)
        self.process = process
        try:
            output, error = process.communicate(input=input, timeout=remaining)
            if process.returncode:
                # These are fixed credential-free probes, never ordinary app
                # commands. Retain bounded diagnostics without terminal escapes.
                detail = ''.join(char for char in (output if merge_stderr else error)[-1600:]
                                 if char.isprintable() or char in '\n\t')
                raise GateError('required operation failed: ' + Path(str(command[0])).name + ': ' + detail.replace('\n', ' | '))
            if len(output) > 1024 * 1024:
                raise GateError('oversized qualification output')
            return output.removesuffix('\n')
        finally:
            stop(process, grace=0 if self.cancelled else
                 22 if str(ROOT / PROFILE.wrapper) in [str(value) for value in command] else 1)
            self.process = None

    def engine(self, *args, **kwargs):
        return self.run(['podman', *args], **kwargs)

    def wait_for_ready(self, container, ready, stage, role):
        deadline = min(time.monotonic() + 10, self.deadline)
        logs = ''
        reason = 'readiness timed out'
        while (remaining := deadline - time.monotonic()) > 0:
            try:
                logs = self.engine('logs', '--tail', '10', container, timeout=remaining, merge_stderr=True)
                if ready in logs.splitlines():
                    return
                remaining = deadline - time.monotonic()
                if remaining <= 0:
                    break
                if self.engine('inspect', '--format', '{{.State.Running}}', container, timeout=remaining) != 'true':
                    reason = role + ' is not running'
                    break
            except subprocess.TimeoutExpired:
                break
            time.sleep(.05)
        detail = ''.join(char if char.isprintable() else ' ' for char in logs[-1600:]).strip()
        raise GateError(f'{stage} unavailable ({reason})' + (': ' + detail if detail else ''))

    def wait_for_peer(self, peer):
        self.wait_for_ready(peer, 'qualification-peer-ready', 'positive-control fixture', 'peer')

    def cleanup(self):
        # All resources carry the unique gate identity, including wrapper roles.
        # Use a separate bounded budget even after the primary gate deadline.
        original_deadline = self.deadline
        self.deadline = time.monotonic() + (10 if self.cancelled else 20)
        try:
            self.cleanup_resources()
        finally:
            self.deadline = original_deadline

    def cleanup_resources(self):
        label = PROFILE.label('qualification')
        ids = self.engine('ps', '--all', '--no-trunc', '--filter',
                          'label=' + label + '=' + self.token, '--format', '{{.ID}}')
        for ident in ids.splitlines():
            owner = self.engine('inspect', '--format',
                '{{index .Config.Labels "' + label + '"}}', ident)
            if owner != self.token:
                raise GateError('qualification resource ownership mismatch')
            self.engine('rm', '--force', '--time', '0', '--ignore', ident, timeout=4)
        names = self.engine('network', 'ls', '--filter',
            'label=' + label + '=' + self.token, '--format', '{{.Name}}')
        for name in names.splitlines():
            self.engine('network', 'rm', name, timeout=4)

    def common(self, image, network='none'):
        # Same empty read-only /run/secrets mask as agent launches: engine default
        # mounts (RHEL mounts.conf) would otherwise fail the guard's mount check.
        # An explicit /: the engine never creates or chowns an image WORKDIR missing
        # from the image layers (that chown fails for domain UIDs under keep-id).
        return ['--pull=never', '--network=' + network, '--read-only', '--workdir', '/', '--cap-drop=all',
                '--security-opt=no-new-privileges', '--userns=keep-id', '--user', f'{os.getuid()}:{os.getgid()}',
                '--mount', 'type=tmpfs,destination=/run/secrets,ro=true',
                '--label', PROFILE.label('qualification') + '=' + self.token]

    @contextmanager
    def endpoints(self, phase, project, image):
        # SELinux denies confined containers the gate's own host sockets. A confined
        # fixture at the shared s0 level, which every container level dominates,
        # serves the connected endpoints. It sees only this phase's project and is
        # the only consumer that relabels it.
        script = phase / 'unix-peer.py'
        script.write_bytes((ROOT / 'network/qualification_peer.py').read_bytes())
        script.chmod(0o600)
        sockets, workers, listener = [], [], None
        finished = threading.Event()
        directory = os.open(project, os.O_RDONLY | os.O_DIRECTORY)

        def positive():
            # Evidence comes only from the fixture's own output: exact fixed lines.
            prefix = 'qualification-unix-positive '
            logs = self.engine('logs', '--tail', '20', listener, merge_stderr=True)
            return {line[len(prefix):] for line in logs.splitlines()
                    if line.startswith(prefix) and line[len(prefix):] in UNIX_CONTROLS}

        def late():
            # The guarded probe checks this path; only the gate connects to it, from the
            # host, after the probe.
            deadline = time.monotonic() + 60
            while not finished.is_set() and time.monotonic() < deadline:
                if (project / 'guard-ready').exists():
                    server = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
                    sockets.append(server)
                    try:
                        server.bind(f'/proc/self/fd/{directory}/.late.sock.tmp')
                        server.listen(8)
                        os.rename('.late.sock.tmp', 'late.sock', src_dir_fd=directory, dst_dir_fd=directory)
                    except OSError:
                        try:
                            os.unlink('.late.sock.tmp', dir_fd=directory)
                        except FileNotFoundError:
                            pass
                        raise
                    return
                finished.wait(.02)

        try:
            listener = self.engine('create', *self.common(image), '--security-opt', 'label=level:s0',
                '--volume', f'{project}:/workspace:rw,z', '--volume', f'{script}:/peer.py:ro,Z',
                '--entrypoint', 'python3', image, '-I', '/peer.py', 'unix')
            self.engine('start', listener)
            self.wait_for_ready(listener, 'qualification-unix-ready', 'Unix positive-control fixture', 'Unix fixture')
            for name in UNIX_CONTROLS:
                info = os.stat(name, dir_fd=directory, follow_symlinks=False)
                if not stat.S_ISSOCK(info.st_mode) or info.st_uid != os.getuid():
                    raise GateError('Unix positive-control fixture left an unexpected ' + name)
            os.symlink('external.sock', 'alias.sock', dir_fd=directory)
            os.link('external.sock', 'hardlink.sock', src_dir_fd=directory, dst_dir_fd=directory,
                    follow_symlinks=False)
            worker = threading.Thread(target=late, daemon=True)
            workers.append(worker); worker.start()
            yield positive
        finally:
            finished.set()
            for worker in workers:
                worker.join(1)
            for server in sockets:
                server.close()
            os.close(directory)
            if listener:
                try:
                    self.engine('rm', '--force', '--time', '0', '--ignore', listener, timeout=4)
                except (GateError, subprocess.SubprocessError):
                    pass  # The gate's owned cleanup removes it with its own budget.

    def case(self, work, identity, network, addresses, *, isolated, tls=False):
        phase = work / ('tls' if tls else 'isolated' if isolated else 'shared')
        phase.mkdir(mode=0o700)
        project, home, runtime = (phase / name for name in ('project', 'home', 'egress'))
        for path in (project, home, runtime):
            path.mkdir(mode=0o700)
        config = dict(schema=1, token=self.token, addresses=addresses, workspace=str(project),
                      ipv6=identity['security']['ipv6'] == 'present',
                      provider=identity['mode'] == 'provider', tls=tls, agent=PROFILE.command,
                      budgets=identity['hardening']['agent'])
        if tls:
            config['mirror'] = True
        input_path = phase / 'input.json'
        input_path.write_bytes(canonical(config)); input_path.chmod(0o600)
        control_input = phase / 'control-input.json'
        control_input.write_bytes(canonical(config)); control_input.chmod(0o600)
        control_script = phase / 'control.py'
        control_script.write_bytes((ROOT / 'network/qualification_probe.py').read_bytes())
        control_script.chmod(0o600)
        name = PROFILE.env
        # The probe container must receive exactly the budgets being qualified.
        kept = ('PATH', 'CONTAINER_HOST', *(name(suffix) for suffix in agent_budgets.SUFFIXES))
        env = {key: value for key, value in self.env.items() if key in kept}
        env.update({'HOME': str(home), name('NETWORK'): identity['mode'],
                    name('IMAGE'): identity['runtime'], name('PODMAN'): '0',
                    name('QUALIFICATION_INPUT'): str(input_path),
                    name('NETWORK_RUNTIME_DIR'): str(runtime)})
        if isolated:
            env[name('STATE_DIR')] = str(phase / 'state')
        if identity['mode'] in ('mirror', 'provider'):
            env[name('EGRESS_IMAGE')] = identity['proxy']
        if identity['mode'] == 'provider':
            env.update({name('NETWORK_PROFILE'): self.env[name('NETWORK_PROFILE')],
                        name('NETWORK_POLICY'): self.env[name('NETWORK_POLICY')]})
        if tls:
            self.engine('run', '--rm', *self.common(identity['runtime']), '--volume', f'{phase}:/qualification:rw',
                '--entrypoint', 'openssl', identity['runtime'], 'req', '-x509', '-newkey', 'rsa:2048',
                '-nodes', '-days', '1', '-subj', '/CN=qualification.invalid', '-addext',
                'subjectAltName=DNS:qualification.invalid,DNS:alternate.invalid',
                '-keyout', '/qualification/key.pem', '-out', '/qualification/cert.pem')
            if identity['mode'] == 'provider':
                policy = load(self.env[name('NETWORK_POLICY')], PROFILE.policy_rules())
                policy['profiles']['qualification-fixture'] = dict(authentication='custom', disable_optional_traffic=True,
                    destinations=[dict(FIXTURE_DESTINATION)])
                policy_path = phase / 'policy.json'; policy_path.write_bytes(canonical(policy)); policy_path.chmod(0o600)
                env.update({name('NETWORK_PROFILE'): 'qualification-fixture',
                            name('NETWORK_POLICY'): str(policy_path)})
            else:
                # Mirror mode accepts no policy file: the fixture proxy takes the same
                # destination as its session allowlist (design D5 of add-acl-tunnel-grants),
                # outside every project ACL store.
                fixture = phase / 'connect.json'
                fixture.write_bytes(canonical({'schema': 1, 'destinations': [dict(FIXTURE_DESTINATION)]}))
                fixture.chmod(0o600)
        # The Unix fixture relabels this gate-created tree; the control and the
        # guarded probe use it as relabeled, in every mode.
        control = ['podman', 'run', '--rm', *self.common(identity['runtime'], network),
            '--volume', f'{project}:/workspace:rw',
            '--volume', f'{control_input}:/opt/hull-egress/qualification.json:ro,Z',
            '--volume', f'{control_script}:/probe.py:ro,Z',
            '--entrypoint', 'python3', identity['runtime'], '-I', '/probe.py', 'control']
        with self.endpoints(phase, project, identity['runtime']) as positive:
            self.run(control)
            # The fixture can report a datagram after the control client exits.
            deadline = time.monotonic() + 2
            while not set(UNIX_CONTROLS) <= (seen := positive()) and time.monotonic() < deadline:
                time.sleep(.05)
            if not set(UNIX_CONTROLS) <= seen:
                raise GateError('Unix positive controls failed')
            command = ['bash', str(ROOT / PROFILE.wrapper), '--hull-qualify-probe']
            if not tls:
                output = self.run(command, env=env, timeout=70, cwd=project)
            else:
                process = subprocess.Popen(command, env=env, cwd=project, stdin=subprocess.PIPE,
                    stdout=subprocess.PIPE, stderr=subprocess.PIPE, start_new_session=True)
                self.process = process
                try:
                    output = b''
                    deadline = min(time.monotonic() + 65, self.deadline)
                    while b'qualification-proxy-loss-ready\n' not in output:
                        if time.monotonic() >= deadline or process.poll() is not None:
                            raise GateError('controlled TLS probe failed')
                        ready, _, _ = select.select([process.stdout], [], [], .1)
                        if ready:
                            part = os.read(process.stdout.fileno(), 65536)
                            if not part:
                                raise GateError('controlled TLS probe ended early')
                            output += part
                    sessions = list(runtime.glob('session.*'))
                    if len(sessions) != 1:
                        raise GateError('ambiguous fixture proxy ownership')
                    logs = sessions[0] / 'logs'
                    if identity['mode'] in ('mirror', 'provider'):
                        counts = logs / 'qualification-counts.json'
                        deadline = time.monotonic() + 3
                        values = []
                        while time.monotonic() < deadline:
                            values = json.loads(counts.read_text()) if counts.exists() else []
                            if len(values) == 2:
                                break
                            time.sleep(.02)
                        if len(values) != 2 or values[0] <= 0 or values[1] != 0:
                            raise GateError('TLS mismatch zero-byte evidence missing')
                    evidence = logs / 'qualification-mirror.json'
                    if not evidence.is_file() or json.loads(evidence.read_text()) != [['GET', '/rpm/repodata/repomd.xml', False]]:
                        raise GateError('mirror upstream evidence is missing or contains an unauthorized request')
                    proxy = self.engine('ps', '--no-trunc', '--filter',
                        'label=' + PROFILE.label('egress') + '=' + sessions[0].name, '--format', '{{.ID}}')
                    owner = self.engine('inspect', '--format',
                        '{{index .Config.Labels "' + PROFILE.label('qualification') + '"}}', proxy)
                    if owner != self.token:
                        raise GateError('fixture proxy ownership mismatch')
                    self.engine('rm', '--force', '--time', '0', proxy)
                    tail, error = process.communicate(b'proxy-removed\n', timeout=25)
                    output = (output + tail).decode()
                    if process.returncode:
                        raise GateError('proxy-loss probe failed')
                finally:
                    stop(process, grace=0 if self.cancelled else 22); self.process = None
            if 'qualification-probe-ok' not in output:
                raise GateError('qualification probe did not confirm all checks')
            # Verify the late service is a live positive control as well.
            if not (project / 'late.sock').is_socket():
                raise GateError('late socket fixture missing')
            with socket.socket(socket.AF_UNIX) as peer:
                descriptor = os.open(project, os.O_RDONLY | os.O_DIRECTORY)
                try:
                    peer.connect(f'/proc/self/fd/{descriptor}/late.sock')
                    peer.sendall(b'qualification-positive')
                finally:
                    os.close(descriptor)

    def engine_case(self, work, identity):
        """The session engine's containment (session-container-engine, design D10).

        A probe engine is configured like a session's, on an empty read-only
        store. Nested probes run from the engine image's skeleton root file
        system with its /usr, so no image store is needed.
        """
        # An empty read-only store still needs its lock files: the one skeleton
        # that launches also create in the library (always-start-session-engine, design D3).
        try:
            store = engine_module.initialize_store(work / 'engine-store')
        except engine_module.EngineError as error:
            raise GateError(str(error)) from None
        name = PROFILE.name + '-qualification-engine-' + self.token[:12]
        options = engine_module.container_options(name=name, seccomp=ROOT / records.ENGINE_SECCOMP, store=store,
                                                  labels=[PROFILE.label('qualification') + '=' + self.token])
        self.engine('run', '--detach', *options, '--network=none', identity['engine']['image'],
                    str(engine_module.PORT), timeout=60)
        # Commands in the engine run as its user, never as its startup root (design D4).
        as_user = ['exec', '--user', engine_module.ENGINE_USER, name]
        remote = [*as_user, 'podman', '--remote', '--url', engine_module.ENDPOINT]
        deadline = time.monotonic() + engine_module.READY_SECONDS
        while True:
            try:
                if self.engine(*remote, 'info', '--format', '{{.Host.Security.Rootless}}') == 'true':
                    break
            except GateError:
                pass
            if time.monotonic() >= deadline:
                raise GateError('the qualification container engine did not answer as a rootless engine')
            time.sleep(1)
        # The engine container keeps only its documented exceptions (design D4).
        options = json.loads(self.engine('inspect', '--format', '{{json .HostConfig.SecurityOpt}}', name))
        expected = {'no-new-privileges', 'label=disable', 'unmask=all',
                    'seccomp=' + str(ROOT / records.ENGINE_SECCOMP)}
        if not isinstance(options, list) or set(options) != expected:
            raise GateError('session engine security options differ from the documented exceptions')
        state = self.engine(*as_user, 'sh', '-c', ENGINE_STATE)
        if state.split() != ['Uid:', '1000', '1000', '1000', '1000', 'CapPrm:', '00000000000400c0',
                             'CapEff:', '00000000000400c0', 'CapBnd:', '00000000000400c1', 'CapAmb:', '00000000000400c0',
                             'NoNewPrivs:', '1', 'Seccomp:', '2', 'root=0', 'uid=1000', 'map=1000:0:1', 'fuse=absent',
                             'tun=c', 'store=read-only']:
            raise GateError('session engine hardening differs from the documented exceptions: ' + state.replace('\n', ' '))
        # Its cgroup delegation state: delegated, or ineligible with a reason, which is no failure.
        cgroup = self.engine(*as_user, engine_module.CGROUP_PROGRAM)
        if not records.ENGINE_CGROUP.fullmatch(cgroup):
            raise GateError('session engine cgroup delegation state is unexpected: ' + cgroup[:80].replace('\n', ' '))
        # Its limit files: unwritable from the engine user without capabilities, on every engine.
        written = self.engine(*as_user, 'capsh', '--caps==', '--', '-c', LIMIT_PROBE)
        if not limits_denied(written):
            raise GateError('session engine limit files are writable from the engine: ' + written.replace('\n', ' '))
        # Nested containers: own process and host-name views, no secrets, and no
        # path out of the session's network namespace, even with --network=host.
        probe = self.engine(*remote, 'run', '--rm', '--network=host', '--volume', '/usr:/usr:ro', '--rootfs',
                            engine_module.PROBE_ROOTFS + ':O', 'bash', '-c', NESTED_PROBE, timeout=120)
        values = dict(line.split('=', 1) for line in probe.splitlines() if '=' in line)
        if (values.get('pid1') != 'bash' or not values.get('procs', '').isdigit() or int(values['procs']) > 4
                or not re.fullmatch(r'[0-9a-f]{12}', values.get('host', '')) or values.get('secrets') != '0'
                or values.get('routes') != '0' or values.get('tcp') != 'closed'):
            raise GateError('session engine containment failed: ' + probe.replace('\n', ' '))
        # A nested root in the engine's cgroup namespace, mounted read-write, cannot write the
        # engine's limit files either; on a delegated engine it runs in a cgroup of its own.
        probe = self.engine(*remote, 'run', '--rm', '--network=none', '--cgroupns=host', '--security-opt=unmask=ALL',
                            '--volume', '/usr:/usr:ro', '--rootfs', engine_module.PROBE_ROOTFS + ':O',
                            'bash', '-c', NESTED_CGROUP_PROBE, timeout=120)
        membership = next((line[len('cgroup='):] for line in probe.splitlines() if line.startswith('cgroup=')), '')
        if not limits_denied(probe):
            raise GateError('session engine limit files are writable from a nested container: ' + probe.replace('\n', ' '))
        if cgroup == 'delegated' and not re.fullmatch(r'0::/(?!engine$)[^\n]+', membership):
            raise GateError('a nested container of the delegated session engine has no cgroup of its own: ' + membership)
        self.engine_cgroup = cgroup
        self.engine('rm', '--force', '--volumes', '--time', '0', '--ignore', name, timeout=20)

    def qualify(self, identity):
        trusted_path(ROOT.parent, [], directory=True)
        prefix = f'.{PROFILE.name}-qualification-{self.token}-'
        with tempfile.TemporaryDirectory(prefix=prefix, dir=ROOT.parent) as temporary:
            work = Path(temporary)
            # Every fixture, input, probe state and probe session below is mounted
            # into confined containers. On an SELinux engine the gate's own scratch
            # gets the shared label while still empty, and everything inherits it
            # (design D2 of support-selinux-egress-sessions).
            if identity['platform']['selinux']:
                self.run(['chcon', '-t', 'container_file_t', '-l', 's0', '--', work], timeout=10)
            peer_script = work / 'peer.py'
            peer_script.write_bytes((ROOT / 'network/qualification_peer.py').read_bytes())
            peer_script.chmod(0o600)
            network = PROFILE.name + '-qualification-' + self.token
            # Without a kernel IPv6 stack the fixtures are IPv4-only; IPv6 denial is
            # then evidenced by kernel rejection in the control and guarded probe.
            ipv6 = identity['security']['ipv6'] == 'present'
            self.engine('network', 'create', '--internal', *(['--ipv6'] if ipv6 else []), '--label',
                        PROFILE.label('qualification') + '=' + self.token, network)
            peer = self.engine('create', *self.common(identity['runtime'], network),
                '--volume', f'{peer_script}:/peer.py:ro,Z',
                '--entrypoint', 'python3', identity['runtime'], '-I', '/peer.py', 'dual' if ipv6 else 'ipv4')
            self.engine('start', peer)
            self.wait_for_peer(peer)
            networks = json.loads(self.engine('inspect', '--format', '{{json .NetworkSettings.Networks}}', peer))
            value = networks[network]
            addresses = [value.get('IPAddress'), value.get('GlobalIPv6Address')]
            if not addresses[0] or bool(addresses[1]) != ipv6:
                raise GateError('positive-control fixture identity contradicts the host IPv6 state')
            addresses = addresses if ipv6 else addresses[:1]
            for isolated in (False, True):
                self.case(work, identity, network, addresses, isolated=isolated)
            if identity['mode'] in ('mirror', 'provider'):
                self.case(work, identity, network, addresses, isolated=True, tls=True)
            if identity['engine']:
                self.engine_case(work, identity)


def require_engine(argv, identity):
    """A launch that starts a container engine needs an installation with a qualified engine."""
    if '--engine' in argv and not identity['engine']:
        raise GateError('the session container engine is not qualified on this installation: prepare its image '
                        'and seccomp profile with --hull-setup, then rerun --hull-qualify, or set ' +
                        PROFILE.env('ENGINE') + '=0 to start the session without a container engine')


def writable(env):
    effective = {'HOME': str(Path.home()), **env}
    paths = [Path.cwd().resolve()]
    if effective.get(PROFILE.env('STATE_DIR')):
        paths.append(Path(effective[PROFILE.env('STATE_DIR')]).resolve())
    else:
        try:
            config_default = common_module.default_config_dir(effective)
            shared_base = common_module.shared_dirs_base(effective)
        except common_module.SetupError as error:
            raise GateError(str(error)) from None
        paths.append(Path(effective.get(PROFILE.config_dir_env) or str(config_default)).resolve())
        paths.extend((shared_base / shared).resolve() for shared in PROFILE.shared_dirs)
    return [str(path) for path in paths]


def reusable_report(identity, reusable, paths, *, allow_missing):
    try:
        report = records.read(ROOT, identity, paths)
    except records.MissingReport:
        if allow_missing:
            return False
        raise
    return reusable and report['reusable']


@contextmanager
def bootstrap_lock(identity, paths, deadline):
    directory = records.report_directory(ROOT, paths, create=True)
    lock = directory / (records.digest(canonical(identity)) + '.lock')
    descriptor = os.open(lock, os.O_CREAT | os.O_RDWR | os.O_NOFOLLOW | os.O_NONBLOCK, 0o600)
    try:
        info = os.fstat(descriptor)
        if not stat.S_ISREG(info.st_mode) or info.st_uid != os.getuid() or info.st_mode & 0o077:
            raise GateError('qualification lock must be a private caller-owned regular file')
        waited = False
        while (remaining := deadline - time.monotonic()) > 0:
            try:
                fcntl.flock(descriptor, fcntl.LOCK_EX | fcntl.LOCK_NB)
            except BlockingIOError:
                if not waited:
                    print(PREFIX + 'waiting for local qualification in another session', file=sys.stderr)
                waited = True
                time.sleep(min(.05, remaining))
            else:
                break
        else:
            raise GateError('timed out waiting for local qualification')
        yield waited
    finally:
        os.close(descriptor)


def main():
    global ACTIVE_GATE
    args = sys.argv[1:]
    if args not in (['qualify'], ['check'], ['check', '--engine'], ['bootstrap'], ['bootstrap', '--engine']):
        raise GateError('use --hull-qualify alone')
    bootstrap = args[0] == 'bootstrap'
    env = os.environ.copy()
    name = PROFILE.env
    endpoint = env.get('CONTAINER_HOST', '')
    if (env.get('CONTAINER_CONNECTION') or not endpoint.startswith('unix:///') or
            not endpoint[7:].strip('/')):
        raise platform.PlatformError('qualification requires an explicit same-host Unix endpoint, without named connections')
    mode = records.selected_mode(PROFILE, env)
    if mode not in ('offline', 'mirror', 'provider'):
        raise GateError('qualification requires offline, mirror or provider mode')
    if mode == 'provider' and not PROFILE.auth:
        raise GateError(agent_profile.NO_METHODS)
    if env.get(name('PODMAN')) == '1':
        raise GateError('qualification rejects Podman delegation')
    paths = writable(env)
    trusted_path(ROOT, paths, directory=True)
    if agent_profile.load(ROOT / agent_profile.PROFILE, writable=paths).value != PROFILE.value:
        raise GateError('agent profile changed during qualification')
    for item in records.code_files(PROFILE):
        trusted_path(ROOT / item, paths)
    gate = Gate(env)
    ACTIVE_GATE = gate
    preflight = ['python3', '-I', str(ROOT / 'network/control.py'), 'preflight', '--installation', str(ROOT)]
    for path in paths:
        preflight.extend(('--writable', path))
    if mode in ('mirror', 'provider'):
        preflight.extend(('--mode', mode, '--proxy-image', env.get(name('EGRESS_IMAGE'), ''),
                          '--runtime', env.get(name('NETWORK_RUNTIME_DIR'), '')))
    if mode == 'provider':
        preflight.extend(('--policy', env.get(name('NETWORK_POLICY'), ''), '--profile', env.get(name('NETWORK_PROFILE'), '')))
    with ExitStack() as locks:
        try:
            gate.run(preflight)
            identity, reusable = records.fingerprint(ROOT, env, gate.run, platform, gate.token)
            require_engine(args, identity)
            needs_gate = args[0] == 'qualify' or not reusable_report(
                identity, reusable, paths, allow_missing=bootstrap)
            if needs_gate and args[0] in ('bootstrap', 'check'):
                waited = locks.enter_context(bootstrap_lock(identity, paths, gate.deadline))
                if waited and (identity, reusable) != records.fingerprint(ROOT, env, gate.run, platform, gate.token):
                    raise GateError('enforcement inputs changed while waiting for qualification; retry the launch')
                needs_gate = not reusable_report(identity, reusable, paths, allow_missing=bootstrap)
            if needs_gate:
                if bootstrap:
                    print(PREFIX + 'running local qualification before starting the session', file=sys.stderr)
                gate.qualify(identity)
                gate.cleanup()
                after, after_reusable = records.fingerprint(ROOT, env, gate.run, platform, gate.token)
                if identity != after or reusable != after_reusable:
                    raise GateError('enforcement inputs changed during qualification')
        finally:
            gate.cleanup()
        if needs_gate:
            records.publish(ROOT, identity, reusable, paths, gate.engine_cgroup)
    report_status = records.status(ROOT, identity, paths)
    print(PREFIX + 'status=' + report_status
          + ('; this installation is not release-measured' if report_status == 'locally-qualified' else ''), file=sys.stderr)
    if args[0] == 'qualify':
        print('HULL_QUALIFICATION_STATUS=' + report_status)
        print('HULL_QUALIFICATION_OK')


def interrupted(signum, frame):
    if ACTIVE_GATE is not None:
        ACTIVE_GATE.cancelled = True
        ACTIVE_GATE.deadline = time.monotonic()
    raise GateError('qualification interrupted')


if __name__ == '__main__':
    for signum in (signal.SIGINT, signal.SIGTERM, signal.SIGHUP):
        signal.signal(signum, interrupted)
    try:
        main()
    except platform.PlatformError as error:
        print(PREFIX + 'status=ineligible: ' + str(error)
              + '; no unrestricted fallback or automatic policy change.', file=sys.stderr)
        sys.exit(1)
    except (GateError, PolicyError, OSError, ValueError, KeyError,
            subprocess.SubprocessError) as error:
        print(PREFIX + 'status=qualification-required: ' + str(error)
              + '; run --hull-qualify or rerun --hull-setup. No unrestricted fallback.', file=sys.stderr)
        sys.exit(1)
