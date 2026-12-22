"""Shared restricted-session helper for every wrapper.

Wrappers call fixed operations as separate processes (see network/README.md):

  prepare     preflight, platform check, guard probe, fixed qualification input
  start       policy snapshot, proxy create/start, readiness, effective hardening
  agent-args  restricted container options, staged release files and the
              guard/relay entrypoint
  stop        bounded, ownership-confirmed proxy removal and diagnostics

Agent-specific names come from the protected agent profile. The wrapper owns
the session directory, its shutdown budget and the agent container.
"""
import argparse
import hashlib
import json
import os
from pathlib import Path
import re
import signal
import stat
import subprocess
import sys
import tempfile
import time

NETWORK = Path(__file__).resolve().parent
sys.path.insert(0, str(NETWORK))
from policy import PolicyError, trusted_path  # noqa: E402
import agent_budgets  # noqa: E402
import agent_profile  # noqa: E402
import mirror_policy  # noqa: E402
import mirror_settings  # noqa: E402
from proxy_hardening import PIDS_LIMIT as PROXY_PIDS_LIMIT  # noqa: E402
from revisions import GUARD_FILTERS, MUX_PROTOCOL, TLS_ENFORCEMENT as TLS, linux_architecture  # noqa: E402

GUARD = 'hull-egress-guard'
EGRESS = '/opt/hull-egress'
TRANSPORT = '/run/hull-egress'
RELAY = ['/usr/bin/python3', '-I', EGRESS + '/relay.py']
PROBE = ['/usr/bin/python3', '-I', EGRESS + '/qualification_probe.py', 'probe']
PROXY_URL = 'http://127.0.0.1:18080'
LOCAL = 'localhost,127.0.0.1,::1'
PROXY_VARIABLES = ('HTTP_PROXY', 'HTTPS_PROXY', 'NO_PROXY', 'ALL_PROXY',
                   'http_proxy', 'https_proxy', 'no_proxy', 'all_proxy')
READY_SECONDS = 10
CHECK_SECONDS = 5
# Proxy startup diagnostics (design D4 of support-selinux-egress-sessions).
STATE_INTERVAL = 0.5
EXITED = ('exited', 'stopped', 'dead')
OUTPUT_LINES = 20
OUTPUT_LINE = 300
OUTPUT_LIMIT = 2048
QUALIFICATION_TARGETS = ('/workspace', '/shared-state', '/isolated-home', '/worktree-parent')
IDENTITY = re.compile(r'[a-f0-9]{64}')
PYTHON = sys.executable or 'python3'

try:
    PROFILE = agent_profile.load()
except PolicyError as error:
    print('hull-egress: ' + str(error), file=sys.stderr)
    sys.exit(1)
PREFIX = PROFILE.message_prefix


class Exit(Exception):
    """Stop with an exact status; the message, if any, is already actionable."""

    def __init__(self, status, message=''):
        super().__init__(message)
        self.status = status
        self.message = message


def die(message):
    raise Exit(1, message)


def note(message):
    print(PREFIX + message, file=sys.stderr, flush=True)


def run(command, **kwargs):
    """Run a fixed command; a failure stops with that command's status."""
    result = subprocess.run([str(part) for part in command], **kwargs)
    if result.returncode:
        raise Exit(result.returncode)
    return result


def bounded(command, seconds, output):
    """Like ``timeout --signal=TERM --kill-after=1s``; returns the exit status."""
    process = subprocess.Popen([str(part) for part in command], stdout=output)
    try:
        return process.wait(seconds)
    except subprocess.TimeoutExpired:
        process.terminate()
        try:
            process.wait(1)
        except subprocess.TimeoutExpired:
            process.kill()
            process.wait()
        return 124


def read(path):
    """Shell ``$(<file)`` semantics: trailing newlines removed."""
    return Path(path).read_text().rstrip('\n')


def control_command(installation, operation, args, *extra):
    command = [PYTHON, '-I', Path(installation) / 'network/control.py', operation,
               '--installation', installation]
    for path in args.writable:
        command += ['--writable', path]
    for target in args.mount_target:
        command += ['--mount-target', target]
    if args.mode in ('mirror', 'provider'):
        command += ['--mode', args.mode, '--proxy-image', args.proxy_image, '--runtime', args.runtime]
    if args.policy:
        command += ['--policy', args.policy, '--profile', args.profile]
    if args.ca_bundle:
        command += ['--ca-bundle', args.ca_bundle]
    if getattr(args, 'mirror_cache', ''):
        command += ['--mirror-cache', args.mirror_cache]
    if getattr(args, 'mirror_cache_readonly', False):
        command += ['--mirror-cache-readonly']
    return command + list(extra)


def guard_digest(installation):
    return read(Path(installation) / 'network/bin' / (GUARD + '.sha256')).split(' ', 1)[0]


def offline_fixture_phase(args, token):
    input_path = Path(args.qualification_input)
    phase = input_path.parent
    gate = phase.parent
    project = phase / 'project'
    if (gate.parent != Path(args.installation).resolve().parent
            or not gate.name.startswith(f'.{PROFILE.name}-qualification-{token}-')
            or phase.name not in ('shared', 'isolated') or input_path.name != 'input.json'
            or Path(args.workspace) != project):
        die('invalid offline qualification scratch paths')
    for path in (gate, phase, project, input_path):
        resolved = trusted_path(path, directory=path != input_path)
        info = resolved.stat()
        if (resolved != path or info.st_uid != os.getuid() or info.st_mode & 0o077
                or (path == input_path and info.st_nlink != 1)):
            die('offline qualification scratch paths must be private caller-owned files and directories')
    return phase


def offline_fixture_state(phase, writable):
    home = phase / 'home'
    state = [phase / 'state'] if phase.name == 'isolated' else [
        home / name for name in (PROFILE.config_home, *PROFILE.shared_dirs)]
    expected_prefix = [str(path) for path in (phase / 'project', *state)]
    if len(writable) < len(expected_prefix) or writable[:len(expected_prefix)] != expected_prefix:
        die('offline qualification state must belong to the current fixture')
    extra = writable[len(expected_prefix):]
    if len(set(extra)) != len(extra):
        die('offline qualification state must not contain duplicate guest paths')
    cache_root = home / '.cache' / 'hull' / 'projects'
    scratch_root = home / '.local' / 'state' / 'hull' / 'scratch'
    guest_dirs = []
    for raw in extra:
        candidate = Path(raw)
        if not ((candidate != cache_root and cache_root in candidate.parents)
                or (candidate != scratch_root and scratch_root in candidate.parents)):
            die('offline qualification state must belong to the current fixture')
        if trusted_path(candidate, directory=True) != candidate:
            die('offline qualification state must use canonical scratch paths')
        current = candidate
        while current != home:
            info = current.lstat()
            if not stat.S_ISDIR(info.st_mode) or info.st_uid != os.getuid() or info.st_mode & 0o077:
                die('offline qualification state must contain only fresh private directories')
            current = current.parent
        guest_dirs.append(candidate)
    for directory in (*state, *guest_dirs):
        if trusted_path(directory, directory=True) != directory:
            die('offline qualification state must use canonical scratch paths')
        for path in (directory, *directory.rglob('*')):
            info = path.lstat()
            if not stat.S_ISDIR(info.st_mode) or info.st_uid != os.getuid() or info.st_mode & 0o077:
                die('offline qualification state must contain only fresh private directories')


def staged_mounts(stage, sources, digest, purpose):
    """Copy fixed inputs into a private stage and mount each copy with a private label.

    The sources keep their own labels, so a release that confined containers
    cannot map or read still runs; the guard copy must match the preflight digest.
    """
    options = []
    for source, target, mode in sources:
        data = trusted_path(source).read_bytes()
        if source.name == GUARD and hashlib.sha256(data).hexdigest() != digest:
            die(purpose + ' guard digest changed after preflight')
        staged = stage / source.name
        staged.write_bytes(data)
        staged.chmod(mode)
        options += ['--volume', f'{staged}:{target}:ro,Z']
    return options


def offline_probe_mounts(args):
    phase = offline_fixture_phase(args, args.token)
    stage = Path(tempfile.mkdtemp(prefix='probe-', dir=phase))
    network = Path(args.installation) / 'network'
    sources = (
        (Path(args.qualification_input), EGRESS + '/qualification.json', 0o400),
        (network / 'qualification_probe.py', EGRESS + '/qualification_probe.py', 0o400),
        (network / 'qualification_runtime.py', EGRESS + '/qualification_runtime.py', 0o400),
        (network / 'bin' / GUARD, EGRESS + '/guard', 0o500),
        (network / 'resolv.conf', '/etc/resolv.conf', 0o400),
    )
    return staged_mounts(stage, sources, args.guard_digest, 'qualification')


def release_stage(args):
    """The launch's fresh private stage directory beside the installation.

    It shares the release's filesystem, where the host has just run the guard
    probe: a rootless bind mount keeps its source's noexec, so a copy in the
    session directory (in TMPDIR for offline sessions) might not execute.
    """
    stage = Path(args.stage)
    if (not stage.is_absolute() or stage.parent != Path(args.installation).resolve().parent
            or not re.fullmatch(r'\.' + re.escape(PROFILE.name) + r'-session\.[A-Za-z0-9]{12}', stage.name)):
        die('invalid release stage directory')
    resolved = trusted_path(stage, directory=True)
    info = resolved.stat()
    if resolved != stage or info.st_uid != os.getuid() or info.st_mode & 0o077 or any(resolved.iterdir()):
        die('the release stage must be a fresh private caller-owned directory')
    return stage


def probe_guard(installation):
    """Query the guard ABI through pipes and relay the output to stderr.

    The guard exits 78 without writing when its stderr is not a terminal, file,
    pipe or null device (for example a journald socket), so never let it
    inherit the caller's descriptors.
    """
    result = subprocess.run([str(Path(installation) / 'network/bin' / GUARD), '--probe'],
                            stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
    sys.stderr.buffer.write(result.stdout + result.stderr)
    sys.stderr.flush()
    if result.returncode:
        raise Exit(result.returncode, f'sandbox egress guard probe failed (status {result.returncode}): '
                   'requires Landlock ABI >= 3 and ordinary standard I/O; '
                   'rerun from a terminal or see network/README.md')


def prepare(args):
    run(control_command(args.installation, 'preflight', args))
    platform = sys.stdin.buffer.read()
    run([PYTHON, '-I', Path(args.installation) / 'network/platform_check.py',
         '--server-version', args.server_version, '--backend', args.backend,
         '--endpoint', args.endpoint, '--engine', args.engine],
        input=platform, stdout=subprocess.DEVNULL)
    digest = guard_digest(args.installation)
    probe_guard(args.installation)
    record = [digest]
    if args.probe:
        output = run(control_command(args.installation, 'qualification-input', args,
                                     '--input', args.qualification_input or '',
                                     '--workspace', args.workspace, '--mode', args.mode),
                     stdout=subprocess.PIPE, text=True).stdout.rstrip('\n')
        fields = output.split(' ')
        if (len(fields) != 2 or not re.fullmatch(r'[a-f0-9]{32}', fields[0])
                or fields[1] not in ('0', '1')):
            die('invalid fixed qualification input')
        if args.mode == 'offline':
            phase = offline_fixture_phase(args, fields[0])
            offline_fixture_state(phase, args.writable)
        record += fields
    print(' '.join(record))
    # The guest directory of the client files (hull-fetch), for the agent PATH.
    print(mirror_settings.GUEST)


def image_program(image):
    """An image's entrypoint and default command, which it runs without --entrypoint."""
    output = run(['podman', 'image', 'inspect', '--format', '[{{json .Config.Entrypoint}},{{json .Config.Cmd}}]', image],
                 stdout=subprocess.PIPE, text=True).stdout
    try:
        configured = json.loads(output)
        fields = [field or [] for field in configured] if type(configured) is list and len(configured) == 2 else []
        program = [*fields[0], *fields[1]] if all(type(field) is list for field in fields) else []
    except (ValueError, TypeError, IndexError):
        program = []
    if not program or any(type(part) is not str or not part or '\0' in part for part in program):
        die('cannot read the program of the proxy image; agent not started')
    return program


def bounded_query(command):
    """A read-only engine query bounded like the others; None when it fails."""
    try:
        result = subprocess.run([str(part) for part in command], stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                                stderr=subprocess.STDOUT if command[1] == 'logs' else subprocess.DEVNULL,
                                timeout=CHECK_SECONDS)
    except (OSError, subprocess.TimeoutExpired):
        return None
    return result.stdout.decode(errors='replace') if result.returncode == 0 else None


def proxy_state(proxy_id):
    """The proxy container's (status, exit code), or None when it cannot be read."""
    output = bounded_query(['podman', 'inspect', '--type', 'container', '--format',
                            '{{.State.Status}} {{.State.ExitCode}}', proxy_id])
    fields = (output or '').split()
    return tuple(fields) if len(fields) == 2 and re.fullmatch(r'-?[0-9]+', fields[1]) else None


def proxy_output(proxy_id):
    """The last lines of the proxy's output, on one record without control characters."""
    output = bounded_query(['podman', 'logs', '--tail', str(OUTPUT_LINES), proxy_id])
    if output is None:
        return 'unavailable'
    lines = []
    for line in output.splitlines()[-OUTPUT_LINES:]:
        line = ''.join(char for char in line if char.isprintable()).strip()
        if line:
            lines.append(line[:OUTPUT_LINE])
    return (' | '.join(lines) or 'none')[:OUTPUT_LIMIT]


def start(args):
    # Own process group: the wrapper terminates this operation and every engine
    # client it started as one unit, then recovers ownership with ``stop``.
    os.setpgrp()
    try:
        platform = run(['podman', 'image', 'inspect', '--format', '{{.Os}} {{.Architecture}}', args.proxy_image],
                       stdout=subprocess.PIPE, text=True, timeout=CHECK_SECONDS).stdout
    except subprocess.TimeoutExpired:
        die('timed out verifying the immutable proxy image architecture')
    expected_arch = linux_architecture(os.uname().machine)
    if not expected_arch or platform not in ({'x86_64': ('linux amd64\n', 'linux x86_64\n'),
                                               'aarch64': ('linux arm64\n', 'linux aarch64\n')}[expected_arch]):
        die('the immutable proxy image must match the verified native Linux architecture')
    session = Path(args.session)
    token = session.name
    if args.probe:
        profiles = {}
        qualification = trusted_path(args.qualification_input, args.writable) if args.tls else None
        mirror_probe = qualification is not None and json.loads(qualification.read_text()).get('mirror') is True
        if mirror_probe:
            profiles['qualification'] = {
                'schema': 1, 'name': 'qualification', 'revision': '1', 'default': False,
                'upstreams': [{'id': 'repo', 'ecosystem': 'rpm', 'base_url': 'https://qualification.invalid:8443/rpm/'}],
            }
            args.ca_bundle = str(qualification.parent / 'cert.pem')
            if args.mode == 'mirror':
                # The gate's isolated CONNECT fixture destination, read only by the
                # qualification proxy; a production mirror session accepts no policy file.
                trusted_path(qualification.parent / 'connect.json', args.writable)
        if args.mode == 'mirror' or mirror_probe:
            with (session / 'mirror.json').open('x') as handle:
                json.dump({'schema': 1, 'profiles': profiles}, handle)
    snapshot = ['--session', session]
    if (session / 'mirror.json').is_file():
        snapshot += ['--mirror-config', session / 'mirror.json']
        if (session / 'acl.json').is_file():
            snapshot += ['--acl-config', session / 'acl.json']
    policy_identity = run(control_command(args.installation, 'snapshot', args, *snapshot),
                          stdout=subprocess.PIPE, text=True).stdout.rstrip('\n')
    note(f'network profile={args.profile} policy={policy_identity}')
    note(f'egress session={token} diagnostics={session}/logs/denials.jsonl')
    # The proxy program: the proxy image's own (read below when needed), or the TLS
    # qualification fixture's.
    fixture, entry, command, program = [], [], [], []
    if args.probe:
        fixture += ['--label', PROFILE.label('qualification') + '=' + args.token]
        if args.tls:
            # A staged copy, as for every release file a container runs (design D3
            # of support-selinux-egress-sessions); the session directory is private.
            fixture += staged_mounts(session, ((Path(args.installation) / 'network/qualification_proxy.py',
                                                '/qualification-proxy.py', 0o400),), args.guard_digest, 'qualification')
            fixture += ['--volume', f'{Path(args.qualification_input).parent}:/qualification:ro']
            entry, command = ['--entrypoint', 'python3'], ['-I', '/qualification-proxy.py']
            program = ['python3', *command]
    # Proxy budgets are enforced only when the engine delegates their controller;
    # unenforced ones are announced and verified absent (never half-applied).
    controllers = run(['podman', 'info', '--format', '{{.Host.CgroupControllers}}'],
                      stdout=subprocess.PIPE, text=True).stdout.rstrip('\n')
    # Without pids, the process budget falls back to the process rlimit when the
    # engine kernel counts it per container (the same rule as the agent's).
    kernel = run(['podman', 'info', '--format', '{{.Host.Kernel}}'],
                 stdout=subprocess.PIPE, text=True).stdout.rstrip('\n')
    # Only the systemd cgroup manager applies rootless cgroup limits.
    manager = run(['podman', 'info', '--format', '{{.Host.CgroupManager}}'],
                  stdout=subprocess.PIPE, text=True).stdout.rstrip('\n')
    try:
        delegated = agent_budgets.delegated(controllers, manager)
        enforced = agent_budgets.enforced(delegated, 'proxy')
        process = agent_budgets.process_mechanism(delegated, kernel)
    except agent_budgets.ControllerError:
        die('unverifiable cgroup controller list or cgroup manager from the Podman engine; agent not started')
    limit = PROXY_PIDS_LIMIT
    budgets = ['--memory=256m' if 'memory' in enforced else None,
               f'--pids-limit={limit}' if process == 'cgroup' else '--pids-limit=-1']
    if 'memory' not in enforced:
        note('proxy memory budget not enforced: ' + agent_budgets.cgroup_reason('memory', manager))
    if process == 'rlimit':
        # The proxy's first process sets the limit, never the engine: a limit
        # applied at creation is shared by every container of the user. The step
        # then executes what the immutable proxy image would run by itself.
        program = program or image_program(args.proxy_image)
        entry, command = ['--entrypoint', '/bin/sh'], [*agent_budgets.process_step(limit), *program]
        note(f'proxy process budget enforced through the process rlimit ({limit} tasks of the proxy user, '
             'threads included): ' + agent_budgets.cgroup_reason('pids', manager))
    elif process == 'none':
        note('proxy process budget not enforced: ' + agent_budgets.cgroup_reason('pids', manager) + '; '
             + agent_budgets.fallback_reason(kernel))
    cache_mounts = []
    if not args.probe and args.mirror_cache:
        cache_mode = 'ro' if args.mirror_cache_readonly else 'rw'
        cache_mounts += ['--volume', f'{args.mirror_cache}:/cache:{cache_mode},nosuid,nodev,noexec',
                         '--env', 'EGRESS_MIRROR_CACHE=/cache']
        if args.mirror_cache_readonly:
            cache_mounts += ['--env', 'EGRESS_MIRROR_CACHE_RO=1']
    (session / 'proxy.pending').touch()
    with open(session / 'proxy.stdout', 'w') as output:
        run(['podman', 'create', '--name', PROFILE.state_name + '-' + token,
             '--cidfile', session / 'proxy.cid',
             '--label', PROFILE.label('egress') + '=' + token, '--read-only', '--read-only-tmpfs=false',
             '--userns=keep-id', '--user', f'{os.getuid()}:{os.getgid()}',
             '--cap-drop=all', '--security-opt=no-new-privileges',
             *[flag for flag in budgets if flag],
             # Mask engine default /run/secrets mounts (e.g. RHEL subscription secrets).
             '--mount', 'type=tmpfs,destination=/run/secrets,ro=true',
             '--volume', f'{session}/config:/config:ro',
             '--volume', f'{session}/transport:/transport:rw',
             '--volume', f'{session}/logs:/logs:rw',
             '--env', 'EGRESS_PROFILE=' + args.profile, '--env', 'EGRESS_SESSION=' + token,
             '--env', 'EGRESS_MODE=' + args.mode,
             *cache_mounts,
             *fixture, *entry, args.proxy_image, *command], stdout=output)
    proxy_id = read(session / 'proxy.stdout')
    if not IDENTITY.fullmatch(proxy_id):
        die('invalid egress proxy container ID')
    (session / 'proxy.id').write_text(proxy_id + '\n')
    (session / 'proxy.pending').unlink()
    with open(session / 'proxy.start', 'w') as output:
        run(['podman', 'start', proxy_id], stdout=output)
    deadline = time.monotonic() + READY_SECONDS
    next_check = time.monotonic() + STATE_INTERVAL
    while not (session / 'transport/ready').is_file() or not (session / 'transport/proxy.sock').is_socket():
        now = time.monotonic()
        if now >= deadline:
            die('egress proxy unavailable: readiness deadline expired; check immutable image and policy')
        if now >= next_check:
            # A proxy that dies during startup is reported at once, with its own error.
            next_check = now + STATE_INTERVAL
            state = proxy_state(proxy_id)
            if state and state[0] in EXITED:
                die(f'egress proxy exited before readiness (status {state[1]}); last output: '
                    + proxy_output(proxy_id))
        time.sleep(0.05)
    expected_filter = GUARD_FILTERS[expected_arch]
    expected_ready = f'{policy_identity} guard={args.guard_digest} mux={MUX_PROTOCOL} tls={TLS} filter={expected_filter}'
    if read(session / 'transport/ready') != expected_ready:
        die('egress proxy policy/bootstrap/protocol identity mismatch')
    # Bounded checks in the actual proxy cgroup; engine flags alone do not
    # prove that rootless controllers applied their limits.
    with open(session / 'proxy.config', 'w') as output:
        if bounded(['podman', 'inspect', '--type', 'container', '--format', '{{json .HostConfig}}', proxy_id],
                   CHECK_SECONDS, output):
            die('cannot inspect proxy resource budgets; agent not started')
    records = [session / 'proxy.config', session / 'proxy.effective']
    if process == 'rlimit':
        # The created command, which must start with the step that sets the limit.
        records.append(session / 'proxy.command')
        with open(records[-1], 'w') as output:
            if bounded(['podman', 'inspect', '--type', 'container', '--format', '[{{json .Path}},{{json .Args}}]',
                        proxy_id], CHECK_SECONDS, output):
                die('cannot inspect the proxy command; agent not started')
    hardening = Path(args.installation) / 'network/proxy_hardening.py'
    with open(session / 'proxy.effective', 'w') as output:
        if bounded(['podman', 'exec', proxy_id, 'python3', '-I', '-c', hardening.read_text(), 'probe'],
                   CHECK_SECONDS, output):
            die('cannot verify effective proxy hardening; check rootless cgroup v2 memory/pids controllers '
                'and proxy image; agent not started')
    run([PYTHON, '-I', hardening, 'verify', *records[:2], ','.join(enforced), process, *records[2:]])
    print(policy_identity)


def acl_client_lists(path):
    """The session's read ACL routes ('host port prefix' lines) and tunnel-granted hosts, from the snapshot."""
    if not path.is_file():
        return '', ''
    with path.open('rb') as handle:
        data = handle.read(mirror_policy.MAX_ACL_SNAPSHOT + 1)
    snapshot = mirror_policy.acl_snapshot(mirror_policy.decode(data, mirror_policy.MAX_ACL_SNAPSHOT))
    routes = ''.join(f"{route['host']} {route['port']} {route['prefix']}\n"
                     for entry in snapshot['acls'] for route in entry['routes'])
    return routes, ''.join(entry['host'] + '\n' for entry in snapshot['tunnels'])


def client_files(directory, network, snapshot):
    """Stage the read-only route and tunnel lists and the hull-fetch helper (project-egress-acl).

    The lists only shape hull-fetch's messages; the trusted proxy enforces every request.
    """
    routes, tunnels = acl_client_lists(snapshot)
    for name, text in (('acl-routes', routes), ('acl-tunnels', tunnels)):
        (directory / name).write_text(text)
        (directory / name).chmod(0o400)
    (directory / 'hull-fetch').write_bytes(trusted_path(network / 'hull-fetch').read_bytes())
    (directory / 'hull-fetch').chmod(0o500)


def agent_args(args):
    network = Path(args.installation) / 'network'
    stage = release_stage(args)

    def release(*sources):
        # Release files are mounted from staged copies only (see release_stage).
        return staged_mounts(stage, sources, args.guard_digest, 'session')

    options = []
    offline_probe = args.probe and args.mode == 'offline'
    if args.probe:
        options += ['--label', PROFILE.label('qualification') + '=' + args.token]
        if offline_probe:
            options += offline_probe_mounts(args)
        else:
            options += ['--volume', f'{args.qualification_input}:{EGRESS}/qualification.json:ro']
            options += release(
                (network / 'qualification_probe.py', EGRESS + '/qualification_probe.py', 0o400),
                (network / 'qualification_runtime.py', EGRESS + '/qualification_runtime.py', 0o400))
        for target in QUALIFICATION_TARGETS:
            options += ['--volume', f'{args.workspace}:{target}:rw']
        if args.tls:
            options += ['--volume', f'{Path(args.qualification_input).parent / "cert.pem"}:{EGRESS}/qualification-cert.pem:ro']
    options += ['--network=none', '--pid=private', '--ipc=private',
                '--cap-drop=all', '--security-opt=no-new-privileges']
    if not offline_probe:
        options += release((network / 'bin' / GUARD, EGRESS + '/guard', 0o500),
                           (network / 'resolv.conf', '/etc/resolv.conf', 0o400))
    for variable in PROXY_VARIABLES:
        options += ['--unsetenv', variable]
    application = PROBE if args.probe else args.command
    if not application:
        die('restricted sessions require an application command')
    if args.mode in ('mirror', 'provider'):
        options += ['--volume', f'{args.session}/transport:{TRANSPORT}:ro']
        options += release(*((network / name, f'{EGRESS}/{name}', 0o400)
                             for name in ('relay.py', 'mux.py', 'revisions.py')))
        # Every mirror-enabled session runs the CONNECT frontend (design D3 of
        # add-acl-tunnel-grants): in mirror mode the proxy denies and records any
        # destination outside the project's tunnel grants. The loopback bypass
        # keeps the mirror routes and hull-fetch on the local endpoint.
        for variable in ('HTTP_PROXY', 'HTTPS_PROXY', 'http_proxy', 'https_proxy'):
            options += ['--env', f'{variable}={PROXY_URL}']
        options += ['--env', 'NO_PROXY=' + LOCAL, '--env', 'no_proxy=' + LOCAL]
        switch = []
        if args.mode == 'mirror' or (Path(args.session) / 'mirror.json').is_file():
            switch = ['--mirror-with-provider']
        if switch:
            path = Path(args.session) / 'mirror.json'
            limit = mirror_policy.MAX_PROFILE * mirror_policy.MAX_NAMES
            with path.open('rb') as handle:
                value = mirror_policy.snapshot(mirror_policy.decode(handle.read(limit + 1), limit))
            # The client files live in the release stage, whose filesystem runs
            # the guard, so the hull-fetch helper can execute from its mount.
            directory = stage / 'client'
            directory.mkdir(mode=0o700)
            values = mirror_settings.settings(directory, value['profiles'])
            client_files(directory, network, Path(args.session) / 'acl.json')
            options += ['--volume', f'{directory}:{mirror_settings.GUEST}:ro,Z']
            for key, value in values.items():
                options += ['--env', f'{key}={value}']
        command = ['--' + args.mode, '--', *RELAY, *switch, *application]
    else:
        command = ['--offline', '--', *application]
    options += ['--entrypoint', EGRESS + '/guard']
    guard_filter = GUARD_FILTERS[linux_architecture(os.uname().machine)]
    note(f'guard={args.guard_digest} abi-min=3 filter={guard_filter} mux={MUX_PROTOCOL}')
    records = [str(len(options)), *options, *command]
    if any('\0' in record for record in records):
        die('restricted arguments cannot contain NUL bytes')
    sys.stdout.write(''.join(record + '\0' for record in records))


def stop(args):
    session = Path(args.session)
    token = session.name
    deadline = time.monotonic() + max(0, args.deadline)
    state = {'proxy': ''}

    def warning(text):
        print(f'{PREFIX}cleanup {text} (container={args.container} proxy={state["proxy"] or "unknown"} '
              f'session={token}); inspect the Podman engine for remaining session containers', file=sys.stderr)

    def control(*command):
        # Same slicing as the wrapper's control(): reserve time for local clients.
        remaining = deadline - time.monotonic() - 2
        if remaining < 2:
            warning('deadline exhausted before ' + command[0])
            return None
        with open(os.devnull, 'w') as sink:
            capture = subprocess.PIPE if command[0] in ('ps', 'inspect') else sink
            process = subprocess.Popen(['podman', *command], stdout=capture, text=True)
            try:
                output, _ = process.communicate(timeout=min(2, remaining - 1))
            except subprocess.TimeoutExpired:
                process.terminate()
                try:
                    output, _ = process.communicate(timeout=1)
                except subprocess.TimeoutExpired:
                    process.kill()
                    output, _ = process.communicate()
                warning(f'{command[0]} failed or timed out (status 124)')
                return None
        if process.returncode:
            warning(f'{command[0]} failed or timed out (status {process.returncode})')
            return None
        return (output or '').rstrip('\n')

    def recover():
        label = PROFILE.label('egress')
        candidate = ''
        for name in ('proxy.cid', 'proxy.stdout'):
            path = session / name
            if path.is_file() and path.stat().st_size:
                candidate = read(path)
                break
        if not IDENTITY.fullmatch(candidate):
            candidate = control('ps', '--all', '--no-trunc', '--filter', f'label={label}={token}',
                                '--format', '{{.ID}}')
            if candidate is None:
                return ''
        if not candidate:
            return ''
        if not IDENTITY.fullmatch(candidate):
            warning('invalid recovered proxy identity')
            return ''
        owner = control('inspect', '--type', 'container', '--format',
                        '{{index .Config.Labels "' + label + '"}}', candidate)
        if owner != token:
            warning('could not confirm recovered proxy ownership')
            return ''
        return candidate

    status = 0
    if (session / 'proxy.id').is_file():
        state['proxy'] = read(session / 'proxy.id')
    elif (session / 'proxy.pending').exists():
        state['proxy'] = recover()
    if state['proxy'] and control('rm', '--force', '--time', '0', '--ignore', state['proxy']) is None:
        status = 1
    denials = session / 'logs/denials.jsonl'
    if denials.is_file():
        print(PREFIX + 'recent protected egress diagnostics (sanitized)', file=sys.stderr)
        sys.stderr.write(''.join(denials.read_text(errors='replace').splitlines(keepends=True)[-20:]))
        sys.stderr.flush()
    if status:
        raise Exit(status)


def parser():
    root = argparse.ArgumentParser(prog='session.py', add_help=False)
    operations = root.add_subparsers(dest='operation', required=True)

    def network(command):
        command.add_argument('--installation', required=True)
        command.add_argument('--writable', action='append', default=[])
        command.add_argument('--mount-target', action='append', default=[])
        command.add_argument('--policy', default='')
        command.add_argument('--profile', default='')
        command.add_argument('--proxy-image', default='')
        command.add_argument('--runtime', default='')
        command.add_argument('--ca-bundle', default='')
        command.add_argument('--mirror-cache', default='')
        command.add_argument('--mirror-cache-readonly', action='store_true')

    def probe(command):
        command.add_argument('--probe', action='store_true')
        command.add_argument('--qualification-input', default='')
        command.add_argument('--workspace', default='')
        command.add_argument('--token', default='')
        command.add_argument('--tls', action='store_true')

    command = operations.add_parser('prepare', add_help=False)
    network(command)
    probe(command)
    command.add_argument('--mode', required=True, choices=('offline', 'mirror', 'provider'))
    for name in ('--server-version', '--backend', '--endpoint', '--engine'):
        command.add_argument(name, required=True)

    command = operations.add_parser('start', add_help=False)
    network(command)
    probe(command)
    command.add_argument('--mode', choices=('mirror', 'provider'), default='provider')
    command.add_argument('--session', required=True)
    command.add_argument('--guard-digest', required=True)

    command = operations.add_parser('agent-args', add_help=False)
    probe(command)
    command.add_argument('--installation', required=True)
    command.add_argument('--mode', required=True, choices=('offline', 'mirror', 'provider'))
    command.add_argument('--session', required=True)
    command.add_argument('--stage', required=True)
    command.add_argument('--guard-digest', required=True)

    command = operations.add_parser('stop', add_help=False)
    command.add_argument('--session', required=True)
    command.add_argument('--deadline', type=int, required=True)
    command.add_argument('--container', default='unknown')
    return root


def validate(args):
    if not PROFILE.auth and (getattr(args, 'mode', None) == 'provider' or getattr(args, 'policy', None)):
        die(agent_profile.NO_METHODS)
    if getattr(args, 'guard_digest', None) is not None and not IDENTITY.fullmatch(args.guard_digest):
        die('invalid guard identity')
    if args.operation in ('prepare', 'start'):
        if args.mode == 'provider' and not all((args.policy, args.profile, args.proxy_image, args.runtime)):
            die('provider mode requires the policy, profile, proxy image and runtime directory')
        if args.mode == 'mirror' and (args.policy or args.profile or not args.proxy_image or not args.runtime):
            die('mirror mode requires a runtime directory and immutable egress image without provider policy')
    if getattr(args, 'probe', False) and args.operation != 'prepare' and not re.fullmatch(r'[a-f0-9]{32}', args.token):
        die('invalid fixed qualification input')
    if getattr(args, 'tls', False) and not args.probe:
        die('controlled TLS fixtures require the fixed qualification probe')
    if getattr(args, 'mirror_cache_readonly', False) and not getattr(args, 'mirror_cache', ''):
        die('read-only mirror cache requires --mirror-cache')
    if getattr(args, 'mirror_cache', ''):
        if getattr(args, 'probe', False):
            die('qualification probes must not mount the persistent mirror cache')
        if getattr(args, 'mode', None) not in ('mirror', 'provider'):
            die('trusted mirror cache requires mirror or provider mode')


def main(argv=None):
    argv = list(sys.argv[1:] if argv is None else argv)
    application = []
    if argv[:1] == ['agent-args']:
        # Everything after the first ``--`` is the application command, verbatim.
        if '--' not in argv:
            die('agent-args requires -- followed by the application command')
        split = argv.index('--')
        argv, application = argv[:split], argv[split + 1:]
    args = parser().parse_args(argv)
    if args.operation == 'agent-args':
        args.command = application
    validate(args)
    {'prepare': prepare, 'start': start, 'agent-args': agent_args, 'stop': stop}[args.operation](args)


if __name__ == '__main__':
    try:
        main()
    except Exit as error:
        if error.message:
            note(error.message)
        sys.exit(error.status)
    except (OSError, ValueError, KeyError) as error:
        note('restricted session operation failed: ' + type(error).__name__)
        sys.exit(1)
