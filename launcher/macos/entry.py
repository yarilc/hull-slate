"""Enter the selected local Podman Machine from an Apple Silicon Mac."""
import base64
import json
import os
from pathlib import Path
import re
import selectors
import shlex
import shutil
import signal
import stat
import subprocess
import sys
import time
import unicodedata
import uuid

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(Path(__file__).resolve().parent))
sys.path.insert(0, str(ROOT / 'setup'))
from common import MANIFEST, PROFILE, SetupError, launcher_paths  # noqa: E402
import machine as mac_machine  # noqa: E402

MACHINE_NAME = re.compile(r'[A-Za-z0-9][A-Za-z0-9_.-]{0,62}')
GUEST_USER = re.compile(r'[a-z_][a-z0-9_-]{0,31}')
ENV_NAME = re.compile(r'[A-Za-z_][A-Za-z0-9_]*')
VERSION_RE = re.compile(r'^[0-9]+\.[0-9]+\.[0-9]+([+-][A-Za-z0-9.-]+)?$')
FORWARDED = {'TERM', 'COLORTERM', 'LANG', 'LC_ALL', 'HTTP_PROXY', 'HTTPS_PROXY', 'ALL_PROXY', 'NO_PROXY'}


def fail(message):
    raise SetupError(message)


def read_version(root):
    path = root / 'VERSION'
    try:
        raw = path.read_bytes()
    except OSError as error:
        fail(f'Missing or unreadable VERSION file ({path}): {error}')
    if b'\r' in raw:
        fail('VERSION must use LF line endings.')
    try:
        text = raw.decode('utf-8')
    except UnicodeDecodeError:
        fail('VERSION must be valid UTF-8.')
    version = text[:-1] if text.endswith('\n') else text
    if not version or '\n' in version or not VERSION_RE.fullmatch(version):
        fail('VERSION must contain a single semantic version line.')
    return version


def checked_host_path(path, *, private=False):
    if not path.is_absolute():
        fail('Podman Machine metadata must use absolute host paths.')
    physical = path.resolve(strict=True)
    for candidate in {path, *path.parents, physical, *physical.parents}:
        info = candidate.stat()
        if info.st_uid not in (0, os.getuid()) or info.st_mode & 0o022:
            fail('Use caller-owned or root-owned machine paths outside group-writable or public directories.')
    if private and (not physical.is_file() or physical.stat().st_mode & 0o077):
        fail('The Podman Machine SSH identity must be a private regular file.')
    return physical


def read_machine(name, env):
    if not MACHINE_NAME.fullmatch(name):
        fail('Invalid Podman Machine name.')
    # Machine inspection is local metadata, independent of the current engine
    # connection. Do not let an SSH/TCP client setting choose a different target.
    host_env = {key: value for key, value in env.items()
                if key not in ('CONTAINER_HOST', 'CONTAINER_CONNECTION', 'DOCKER_HOST')}
    record = subprocess.run(['podman', 'machine', 'inspect', name], env=host_env,
                            capture_output=True, timeout=8, check=False)
    if record.returncode or len(record.stdout) > 65536:
        fail(f'Cannot inspect Podman Machine {name}. Start the selected rootless machine and retry.')
    value = json.loads(record.stdout)
    if not isinstance(value, list) or len(value) != 1 or not isinstance(value[0], dict) or value[0].get('Name') != name:
        fail('Podman returned unexpected machine metadata.')
    machine = value[0]
    if machine.get('State') != 'running':
        fail(f'Podman Machine {name} must be running. Use podman machine start {name}.')
    if machine.get('Rootful') is not False:
        fail(f'Podman Machine {name} must use rootless Podman.')
    ssh = machine['SSHConfig']
    user, port = ssh['RemoteUsername'], ssh['Port']
    if not isinstance(user, str) or not GUEST_USER.fullmatch(user) or user == 'root':
        fail('Podman did not report a non-root guest user.')
    if type(port) is not int or not 1 <= port <= 65535:
        fail('Podman did not report a usable local SSH port.')
    identity = checked_host_path(Path(ssh['IdentityPath']), private=True)
    configuration = checked_host_path(Path(machine['ConfigDir']['Path']))
    return user, port, identity, configuration


def folded(path):
    # APFS shares may resolve equivalent spellings with different Unicode
    # normalization and case. Apply the conservative comparison on either kind.
    return tuple(unicodedata.normalize('NFD', part).casefold() for part in path.parts)


def protects_workspace(workspace, protected):
    current = folded(workspace)
    for path in protected:
        value = folded(path)
        if current == value[:len(current)] or value == current[:len(value)]:
            fail('Choose a project share outside the macOS entry and Podman Machine control paths.')


def host_overrides(env):
    prefixed = PROFILE.env_prefix + '_'
    allowed = FORWARDED | {variable.lower() for variable in FORWARDED if variable.endswith('_PROXY')}
    allowed |= {PROFILE.config_dir_env, *PROFILE.credential_envs, *PROFILE.forwarded_env_names}
    if PROFILE.approval_bypass_env:
        allowed.add(PROFILE.approval_bypass_env)
    allowed.update(env.get(PROFILE.env('ENV_VARS'), '').split())
    allowed_prefixes = (prefixed, *PROFILE.forwarded_env_prefixes)
    return {key: value for key, value in env.items()
            if ENV_NAME.fullmatch(key) and (key in allowed or key.startswith(allowed_prefixes))
            and not key.startswith(('WRAPPER_', 'LD_', 'DYLD_', 'SSH_', 'PODMAN_', 'CONTAINER_',
                                    'CONTAINERS_', 'XDG_', prefixed + 'MACOS_'))
            and key not in ('HOME', 'PATH', 'BASH_ENV', 'ENV', 'SHELL', 'SHELLOPTS', 'BASHOPTS',
                            'PS4', 'CDPATH', 'GLOBIGNORE', 'TMPDIR', 'USER', 'LOGNAME', 'IFS',
                            'PYTHONPATH', 'PYTHONHOME', 'DOCKER_HOST')}


def ssh_option_path(path):
    return '"' + str(path).replace('\\', '\\\\').replace('"', '\\"').replace('%', '%%') + '"'


def establish_state(path, setup):
    if setup:
        path.mkdir(mode=0o700, parents=True, exist_ok=True)
    if not path.exists():
        fail('No macOS machine trust state. Run --hull-setup from the checkout.')
    root = checked_host_path(path)
    if not root.is_dir() or root.stat().st_uid != os.getuid() or root.stat().st_mode & 0o077:
        fail('Use a private macOS machine trust directory owned by the operator.')
    known_hosts = root / 'known_hosts'
    if setup:
        try:
            fd = os.open(known_hosts, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600)
        except FileExistsError:
            pass
        else:
            os.close(fd)
    if not known_hosts.is_file() or known_hosts.is_symlink():
        fail('Missing or unsafe machine host key state. Run --hull-setup.')
    checked_host_path(known_hosts, private=True)
    return known_hosts


def ssh_command(name, machine, known_hosts, tty, setup):
    user, port, key, _ = machine
    return ['/usr/bin/ssh', '-F', '/dev/null', '-tt' if tty else '-T', '-e', 'none',
            '-o', 'BatchMode=yes', '-o', 'IdentitiesOnly=yes', '-o', 'IdentityAgent=none',
            '-o', 'ForwardAgent=no', '-o', 'ForwardX11=no', '-o', 'ClearAllForwardings=yes',
            '-o', 'ConnectTimeout=5', '-o', 'ServerAliveInterval=5', '-o', 'ServerAliveCountMax=2',
            '-o', 'HostKeyAlias=podman-machine-' + name,
            '-o', 'GlobalKnownHostsFile=/dev/null', '-o', 'UserKnownHostsFile=' + ssh_option_path(known_hosts),
            '-o', 'StrictHostKeyChecking=' + ('accept-new' if setup else 'yes'),
            '-p', str(port), '-i', str(key), '-l', user, '127.0.0.1']


def setup_inputs():
    """Every setup input, read once: the guest and the Mac copy get the same bytes."""
    inputs = {}
    for relative in MANIFEST:
        path = ROOT / relative
        if path.is_symlink() or not path.is_file():
            fail('Missing or symlinked setup input: ' + relative)
        inputs[relative] = path.read_bytes()
    return inputs


# The managed command on the Mac (install-macos-managed-command): a private copy
# of the setup inputs that the last completed setup installed, and the command
# that runs it. Both are fixed paths named after the profile, as on Linux.
def mac_command_paths(host_home):
    return host_home / '.local/lib' / PROFILE.name, host_home / '.local/bin' / PROFILE.name


def mac_dispatcher(installation):
    # Only the shell-quoted installation path is interpolated. The macOS bash 3.2
    # suffices: the entry script's Darwin branch goes straight to Python.
    return ('#!/bin/sh\n# Managed by ' + PROFILE.name + ' setup.\n'
            'exec /bin/bash ' + shlex.quote(str(installation / 'current' / PROFILE.wrapper)) + ' "$@"\n')


def trusted_location(path):
    """The nearest existing ancestor must be caller- or root-owned and not group/other writable."""
    existing = path
    while not os.path.lexists(existing):
        existing = existing.parent
    checked_host_path(existing)


def check_host_sandbox_dir(path):
    """Verify ~/.config/hull is caller-owned, non-symlink, and private (0700) when present."""
    trusted_location(path.parent)
    if os.path.lexists(path):
        info = path.lstat()
        if path.is_symlink() or not stat.S_ISDIR(info.st_mode):
            fail(f'The macOS sandbox data directory {path} must be a directory, not a symbolic link.')
        if info.st_uid != os.getuid() or info.st_mode & 0o077:
            fail(f'The macOS sandbox data directory {path} must be caller-owned and private (chmod 700 {path}); '
                 'existing permissions were not changed.')
    return path


def check_mac_command(installation, command):
    """Refuse an unrelated command or installation before the guest is contacted."""
    trusted_location(command.parent)
    if os.path.lexists(command):
        info = command.lstat()
        if (command.is_symlink() or not stat.S_ISREG(info.st_mode) or info.st_uid != os.getuid()
                or command.read_bytes() != mac_dispatcher(installation).encode()):
            fail(f'An unrelated file occupies the macOS command path {command}; move it away and rerun setup.')
    if os.path.lexists(installation):
        info = installation.lstat()
        if (installation.is_symlink() or not stat.S_ISDIR(info.st_mode) or info.st_uid != os.getuid()
                or info.st_mode & 0o077):
            fail(f'The macOS installation {installation} must be a private directory owned by the operator.')
    trusted_location(installation)


def install_mac_command(inputs, installation, command):
    """Install the copy and the command after the guest setup completed."""
    current = installation / 'current'
    if ROOT.resolve() != current.resolve():
        installation.mkdir(mode=0o700, parents=True, exist_ok=True)
        releases = installation / 'releases'
        releases.mkdir(mode=0o700, exist_ok=True)
        release = releases / uuid.uuid4().hex
        release.mkdir(mode=0o700)
        link = installation / ('.current-' + release.name)
        try:
            for relative, data in inputs.items():
                # The guest setup has accepted these exact bytes, carriage-return check included.
                target = release / relative
                target.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
                target.write_bytes(data)
                target.chmod(0o700 if relative.endswith('.sh') else 0o600 if relative.endswith('default.json') else 0o644)
            link.symlink_to(Path('releases') / release.name)
            os.replace(link, current)
        except BaseException:
            # The previous copy stays selected; drop the incomplete one.
            if os.path.lexists(link):
                link.unlink()
            shutil.rmtree(release, ignore_errors=True)
            raise
    content = mac_dispatcher(installation).encode()
    if not command.is_file() or command.read_bytes() != content:
        command.parent.mkdir(parents=True, exist_ok=True)
        temporary = command.with_name('.' + command.name + '.' + uuid.uuid4().hex)
        temporary.write_bytes(content)
        temporary.chmod(0o700)
        os.replace(temporary, command)


def mac_path_guidance(command, env):
    print('macOS command: ' + str(command))
    directory = command.parent.resolve()
    entries = {Path(item).expanduser().resolve() for item in env.get('PATH', '').split(':') if item.startswith(('/', '~'))}
    if directory not in entries:
        print('The managed command directory is not on PATH. Use the absolute command or run:')
        print('  export PATH="$HOME/.local/bin:$PATH"')
        print('For future terminals, add that export line to ~/.zshrc (the default macOS shell). Setup does not edit it.')


def ready(control):
    # Use one byte line and exact response. The control process keeps its input
    # open as a lease until the run SSH process exits or the Mac disconnects.
    with selectors.DefaultSelector() as selector:
        selector.register(control.stdout, selectors.EVENT_READ)
        if not selector.select(timeout=15):
            fail('Timed out waiting for the guest launch handoff.')
        if control.stdout.readline(128) != b'ready\n':
            fail('The guest did not accept the launch request.')


def send_request(control, payload):
    remaining = memoryview(payload + b'\n')
    deadline = time.monotonic() + 15
    descriptor = control.stdin.fileno()
    os.set_blocking(descriptor, False)
    with selectors.DefaultSelector() as selector:
        selector.register(descriptor, selectors.EVENT_WRITE)
        while remaining:
            if not selector.select(timeout=max(0, deadline - time.monotonic())):
                fail('Timed out sending the private launch request.')
            try:
                written = os.write(descriptor, remaining)
            except BlockingIOError:
                continue
            remaining = remaining[written:]


def stop_control(process):
    try:
        process.stdin.close()
    except BrokenPipeError:
        pass
    try:
        process.wait(timeout=12)
    except subprocess.TimeoutExpired:
        process.terminate()
        try:
            process.wait(timeout=2)
        except subprocess.TimeoutExpired:
            process.kill()
            process.wait()
    process.stdout.close()


def invoke(transport, payload, token, guest, tty):
    prepare = shlex.join(['python3', '-IB', '-c', guest, 'prepare', token])
    consume = shlex.join(['python3', '-IB', '-c', guest, 'run', token])
    control = subprocess.Popen([*transport(False), prepare], stdin=subprocess.PIPE, stdout=subprocess.PIPE)
    child = None
    def interrupt(signum, _frame):
        # Closing the independent lease lets the guest forward the signal and
        # reap the owning launcher even for a pipe without an SSH pseudo-terminal.
        if child is not None and child.poll() is None:
            child.terminate()
        raise SystemExit(128 + signum)
    previous = {sig: signal.signal(sig, interrupt) for sig in (signal.SIGTERM, signal.SIGHUP)}
    try:
        send_request(control, payload)
        ready(control)
        child = subprocess.Popen([*transport(tty), consume], start_new_session=not tty)
        status = child.wait()
        return status if status >= 0 else 128 - status
    except KeyboardInterrupt:
        if child is not None and child.poll() is None:
            child.terminate()
        return 130
    finally:
        stop_control(control)
        if child is not None and child.poll() is None:
            try:
                child.wait(timeout=2)
            except subprocess.TimeoutExpired:
                child.kill()
                child.wait()
        for sig, handler in previous.items():
            signal.signal(sig, handler)


def prompt_ask(label, default=''):
    suffix = f' [{default}]' if default != '' else ''
    answer = input(f'{label}{suffix}: ').strip()
    return answer if answer != '' else default


def prompt_yes(question, default=False):
    hint = 'yes' if default else 'no'
    while True:
        answer = input(f'{question} (yes/no) [{hint}]: ').strip().lower()
        if not answer:
            return default
        if answer in ('y', 'yes'):
            return True
        if answer in ('n', 'no'):
            return False
        print('Please answer yes or no.')


HELP_TOPICS = {'--hull-toolchain': 'toolchain', '--hull-mirror': 'mirror',
               '--hull-acl': 'acl', '--hull-netlog': 'netlog', '--hull-cache': 'cache'}


def help_text(root, topic):
    """A rendered help file of the checkout or installed copy; it needs no machine or Podman."""
    path = root / 'help' / (topic + '.txt')
    try:
        return path.read_bytes().decode('utf-8')
    except (OSError, UnicodeDecodeError):
        fail(f'help file missing: {path}; reinstall or run setup')


def main(entry, args, env):
    if '--hull-help' in args:
        text = help_text(ROOT, 'main')
        print(f'{PROFILE.name} on macOS uses the dedicated rootless Apple Silicon Podman Machine '
              f'(default: {mac_machine.DEFAULT_MACHINE}).')
        print(f'Set {PROFILE.env("MACOS_MACHINE")} to select another local machine; the wrapper starts and stops it automatically.')
        print(f'Set {PROFILE.env("MACOS_INSTALL_DIR")} to the absolute guest installation directory.')
        print(f'Run {PROFILE.wrapper} --hull-setup from its checkout in an interactive terminal.')
        print(f'Use {PROFILE.wrapper} --hull-advanced-setup for machine and installation choices.')
        print()
        sys.stdout.write(text)
        return 0
    if len(args) == 2 and args[0] in HELP_TOPICS and args[1] in ('help', '--help'):
        sys.stdout.write(help_text(ROOT, HELP_TOPICS[args[0]]))
        return 0
    if '--hull-version' in args:
        print(f'{PROFILE.name} {read_version(ROOT)}')
        return 0
    if sys.platform != 'darwin' or os.uname().machine != 'arm64':
        fail('Run the macOS launcher natively on Apple Silicon.')
    setup_option = next((arg for arg in args if arg in ('--hull-setup', '--hull-advanced-setup')), None)
    setup = setup_option is not None
    if setup and len(args) != 1:
        fail(setup_option + ' must be its own invocation.')
    tty = sys.stdin.isatty() and sys.stdout.isatty()
    if setup and not tty:
        fail(setup_option + ' requires an interactive terminal.')
    machine_name = mac_machine.validate_machine_name(env.get(PROFILE.env('MACOS_MACHINE')) or mac_machine.DEFAULT_MACHINE)
    directory = Path.cwd().resolve()
    host_home = Path.home().resolve()
    state = host_home / '.local/state' / PROFILE.name / 'macos'
    resolved_entry, links = launcher_paths(entry)
    installation, command = mac_command_paths(host_home)
    shared_config = mac_machine.config_dir(host_home)
    shared_state = mac_machine.state_root(host_home)
    early_protected = {resolved_entry.parent, *(link.parent for link in links), state,
                       host_home / '.ssh', host_home / '.config/containers',
                       host_home / '.local/share/containers/podman/machine', host_home / 'Library/LaunchAgents',
                       installation, installation / 'current', command, shared_config, shared_state}
    scope = directory.parent if '--hull-git-worktree' in args else directory
    if not setup:
        protects_workspace(scope, early_protected)
    if directory in (Path('/'), Path('/Users'), host_home):
        fail('Select a shared project directory below the macOS home.')
    check_host_sandbox_dir(shared_config)
    inputs = {}
    machine_cfg = None
    if setup:
        check_mac_command(installation, command)
        inputs = setup_inputs()
        machine_cfg = mac_machine.prepare_machine_for_setup(
            machine_name, host_home, env,
            advanced=(setup_option == '--hull-advanced-setup'),
            known_hosts_path=state / 'known_hosts',
            ask_fn=prompt_ask, yes_fn=prompt_yes,
        )
    with mac_machine.machine_session(machine_name, host_home, env):
        machine = read_machine(machine_name, env)
        protected = early_protected | {machine[2], machine[3], state.resolve()}
        if not setup:
            protects_workspace(scope, protected)
        known_hosts = establish_state(state, setup)
        # Setup lists the Mac command in its plan, under the same consent, and
        # forwards the host CA choice so guest setup does not prompt twice.
        request_env = host_overrides(env)
        request_env['WRAPPER_HOST_SANDBOX_DIR'] = str(shared_config)
        if setup:
            request_env['WRAPPER_MACOS_COMMAND'] = str(command)
            request_env['WRAPPER_HOST_CA_TRUST'] = '1' if machine_cfg['import_native_ca'] else '0'
        files = {name: base64.b64encode(data).decode('ascii') for name, data in inputs.items()}
        payload = json.dumps({'wrapper': PROFILE.name, 'directory': str(directory), 'args': args,
                              'installation': env.get(PROFILE.env('MACOS_INSTALL_DIR'), ''),
                              'env': request_env, 'paths': [str(path) for path in sorted(protected)],
                              'files': files}).encode('ascii')
        token = uuid.uuid4().hex
        guest = (Path(__file__).resolve().parent / 'guest.py').read_text()
        probe = directory / ('.hull-macos-share-' + token)
        # A disposable marker proves the guest sees this Mac directory. It only
        # contains a public constant and is separate from the private request.
        with probe.open('xb') as handle:
            handle.write(b'hull-macos-share\n')
        try:
            status = invoke(lambda interactive: ssh_command(machine_name, machine, known_hosts, interactive, setup),
                            payload, token, guest, tty)
        finally:
            probe.unlink(missing_ok=True)
    if not setup or status != 0:
        return status
    # Only a completed guest setup changes the Mac.
    try:
        install_mac_command(inputs, installation, command)
    except (OSError, SetupError) as error:
        reason = str(error) if isinstance(error, SetupError) else (error.strerror or type(error).__name__)
        print(PROFILE.message_prefix + 'the guest release is active, but the macOS command was not updated: '
              + reason + '; rerun --hull-setup', file=sys.stderr)
        return 1
    mac_path_guidance(command, env)
    return 0


if __name__ == '__main__':
    try:
        sys.exit(main(Path(sys.argv[1]), sys.argv[2:], os.environ))
    except (OSError, ValueError, KeyError, TypeError, subprocess.SubprocessError) as error:
        # Transport payloads and environment values never appear in diagnostics.
        reason = str(error) if isinstance(error, SetupError) else 'cannot prepare the selected Podman Machine'
        print(PROFILE.message_prefix + reason, file=sys.stderr)
        sys.exit(1)
