"""Transfer a one-use launch from macOS to its managed Linux guest."""
import base64
from contextlib import contextmanager
import fcntl
import json
import os
from pathlib import Path
import re
import selectors
import shutil
import signal
import stat
import subprocess
import sys
import unicodedata

REQUEST_LIMIT = 8 * 1024 * 1024
SHARES = {'virtiofs', '9p'}
NATIVE = {'btrfs', 'ext4', 'xfs', 'tmpfs'}
TOKEN = re.compile(r'[a-f0-9]{32}')
WRAPPER = re.compile(r'[a-z][a-z0-9]*(?:-[a-z0-9]+)*')
VARIABLE = re.compile(r'[A-Za-z_][A-Za-z0-9_]*')


class GuestError(ValueError):
    pass


def trusted(path, *, missing=False):
    path = Path(path)
    if not path.is_absolute():
        raise GuestError('Protected guest paths must be absolute.')
    resolved = path.resolve(strict=not missing)
    for candidate in {path, *path.parents, resolved, *resolved.parents}:
        if missing and not candidate.exists():
            continue
        info = candidate.stat()
        if info.st_uid not in (0, os.getuid()) or info.st_mode & 0o022:
            raise GuestError('Use native guest paths with protected ownership and permissions.')
    return resolved


def mount_at(path):
    current = Path(path).resolve()
    while not current.exists() and current != current.parent:
        current = current.parent
    result = subprocess.run(['findmnt', '--json', '--list', '--target', str(current),
                             '--output', 'TARGET,FSTYPE,OPTIONS'], capture_output=True,
                            check=True, timeout=5)
    output = json.loads(result.stdout)['filesystems']
    if len(output) != 1 or not output[0]['fstype']:
        raise GuestError('Cannot identify the guest filesystem.')
    return output[0]


def native_path(path):
    result = trusted(path, missing=True)
    if mount_at(result)['fstype'] not in NATIVE:
        raise GuestError('Use native guest storage for installation, state, credentials and policy.')
    return result


def host_sandbox_root(raw):
    directory = Path(raw)
    if not directory.is_absolute() or any(c in raw for c in ('\0', '\n', '\r', ':')):
        raise GuestError('Invalid host sandbox data directory.')
    if directory.is_symlink():
        raise GuestError('Host sandbox data directory must not be a symbolic link.')
    resolved = trusted(directory, missing=True)
    mounted = mount_at(resolved)
    if mounted['fstype'] not in SHARES or 'rw' not in mounted['options'].split(','):
        raise GuestError('Host sandbox data directory must reside on a writable Podman Machine share.')
    return resolved


def shared_project(path):
    directory = Path(path)
    if not directory.is_absolute() or directory.resolve() != directory or not directory.is_dir():
        raise GuestError('Use a project shared with Podman Machine at the same absolute path.')
    mounted = mount_at(directory)
    if (mounted['fstype'] not in SHARES or 'rw' not in mounted['options'].split(',')
            or not os.access(directory, os.R_OK | os.W_OK | os.X_OK)):
        raise GuestError('Use a writable project shared with Podman Machine at the same absolute path.')
    return directory


def verify_share_marker(workspace, directory, *, remove=False):
    token = directory.name.rsplit('-', 1)[-1]
    marker = workspace / ('.hull-macos-share-' + token)
    try:
        descriptor = os.open(marker, os.O_RDONLY | os.O_NONBLOCK | os.O_NOFOLLOW)
        with os.fdopen(descriptor, 'rb') as handle:
            if stat.S_ISREG(os.fstat(handle.fileno()).st_mode) and handle.read(64) == b'hull-macos-share\n':
                if remove:
                    try:
                        marker.unlink()
                    except FileNotFoundError:
                        pass
                return
    except OSError:
        pass
    raise GuestError('The guest path does not map to the Mac project directory.')


def workspace_scope(workspace, scope):
    checked = shared_project(scope)
    if checked != workspace and mount_at(checked)['target'] != mount_at(workspace)['target']:
        raise GuestError('Share the project and its Git worktree parent in the same machine mount.')
    return checked


def inside(left, right):
    return left == right or right in left.parents


def folded(path):
    return Path(*(unicodedata.normalize('NFD', part).casefold() for part in Path(path).parts))


def protect_mac_scope(workspace, paths):
    workspace = folded(workspace)
    for raw in paths:
        path = folded(raw)
        if inside(workspace, path) or inside(path, workspace):
            raise GuestError('The workspace overlaps the macOS entry or Podman Machine control paths.')


def require_guest(root):
    kernel = os.uname()
    if kernel.sysname != 'Linux' or kernel.machine != 'aarch64' or os.getuid() == 0:
        raise GuestError('The selected machine must run a native Linux aarch64 guest as a non-root user.')
    actual = native_path(root)
    if not actual.is_dir() or actual.stat().st_uid != os.getuid() or actual.stat().st_mode & 0o077:
        raise GuestError('The guest runtime directory must be private and owned by the guest user.')
    result = subprocess.run(['podman', 'info', '--format', '{{.Host.Security.Rootless}} {{.Host.OS}} {{.Host.Arch}} {{.Host.ServiceIsRemote}}'],
                            capture_output=True, check=True, timeout=8, env=guest_environment(root))
    if result.stdout not in (b'true linux arm64 false\n', b'true linux aarch64 false\n'):
        raise GuestError('Cannot verify native Linux aarch64 rootless Podman inside the selected machine.')


def guest_environment(runtime):
    return {'HOME': str(Path.home()), 'PATH': '/usr/local/bin:/usr/bin:/bin',
            'XDG_RUNTIME_DIR': str(runtime), 'DBUS_SESSION_BUS_ADDRESS': 'unix:path=' + str(runtime / 'bus')}


def read_payload(data):
    if not data or len(data) > REQUEST_LIMIT:
        raise GuestError('The guest launch request is missing or too large.')
    value = json.loads(data)
    if not isinstance(value, dict) or set(value) != {'wrapper', 'directory', 'installation', 'args', 'env', 'paths', 'files'}:
        raise GuestError('Invalid guest launch request.')
    if not WRAPPER.fullmatch(value['wrapper']):
        raise GuestError('Invalid guest wrapper name.')
    for key in ('directory', 'installation'):
        if not isinstance(value[key], str) or any(c in value[key] for c in ('\0', '\n', '\r', ':')):
            raise GuestError('Invalid guest path.')
    for key in ('args', 'paths'):
        if not isinstance(value[key], list) or any(not isinstance(item, str) or '\0' in item for item in value[key]):
            raise GuestError('Invalid guest launch records.')
    if not isinstance(value['env'], dict) or any(not VARIABLE.fullmatch(key) or not isinstance(val, str) or '\0' in val
                                                 for key, val in value['env'].items()):
        raise GuestError('Invalid guest environment records.')
    setup_options = ('--hull-setup', '--hull-advanced-setup')
    setup = any(arg in setup_options for arg in value['args'])
    if (setup and len(value['args']) != 1
            or not isinstance(value['files'], dict) or bool(value['files']) != setup):
        raise GuestError('Invalid guest setup inputs.')
    return value


def copy_inputs(source, files):
    source.mkdir(mode=0o700)
    for name, encoded in files.items():
        parts = name.split('/')
        if (len(parts) > 5 or any(not re.fullmatch(r'[A-Za-z0-9_.-]+', part) or part in ('.', '..') for part in parts)):
            raise GuestError('Invalid guest installation input path.')
        destination = source.joinpath(*parts)
        destination.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
        with destination.open('xb') as handle:
            handle.write(base64.b64decode(encoded, validate=True))


@contextmanager
def locked(directory):
    with (directory / 'lock').open('rb') as guard:
        fcntl.flock(guard, fcntl.LOCK_EX)
        yield


def proc_stamp(pid):
    fields = Path(f'/proc/{pid}/stat').read_text().rsplit(')', 1)[1].split()
    return fields[19]


def cancel_owner(directory):
    owner = directory / 'owner'
    if not owner.exists():
        return
    raw_pid, start = owner.read_text().split()
    pid = int(raw_pid)
    try:
        descriptor = os.pidfd_open(pid)
    except ProcessLookupError:
        return
    try:
        if proc_stamp(pid) == start:
            signal.pidfd_send_signal(descriptor, signal.SIGHUP)
            with selectors.DefaultSelector() as selector:
                selector.register(descriptor, selectors.EVENT_READ)
                if not selector.select(timeout=10):
                    raise GuestError('Guest launch cleanup exceeded its deadline.')
    except (FileNotFoundError, ProcessLookupError):
        pass
    finally:
        os.close(descriptor)


def prepare(directory):
    require_guest(directory.parent)
    raw = sys.stdin.buffer.readline(REQUEST_LIMIT + 1)
    value = read_payload(raw)
    workspace = shared_project(value['directory'])
    verify_share_marker(workspace, directory)
    if not value['files']:
        scope = workspace.parent if '--hull-git-worktree' in value['args'] else workspace
        protect_mac_scope(workspace_scope(workspace, scope), value['paths'])
    os.umask(0o077)
    directory.mkdir(mode=0o700)
    try:
        (directory / 'lock').touch()
        with (directory / 'request').open('xb') as request:
            request.write(raw)
        if value['files']:
            copy_inputs(directory / 'source', value['files'])
        sys.stdout.buffer.write(b'ready\n')
        sys.stdout.buffer.flush()
        sys.stdin.buffer.read(1)
        with locked(directory):
            (directory / 'closed').touch()
        cancel_owner(directory)
    finally:
        shutil.rmtree(directory)


def selected_root(value):
    default = Path.home() / '.local/lib' / value['wrapper']
    return native_path(value['installation'] or default)


def run(directory):
    with locked(directory):
        if (directory / 'closed').exists() or (directory / 'owner').exists():
            raise GuestError('The guest launch request has expired or was already consumed.')
        request = directory / 'request'
        value = read_payload(request.read_bytes())
        root = selected_root(value)
        source = directory / 'source'
        if not value['files']:
            try:
                release = trusted(root / 'current')
                if release.parent != root / 'releases':
                    raise GuestError('The installed release points outside its installation.')
                source = release
            except FileNotFoundError as error:
                raise GuestError('No managed release in the guest. Run --hull-setup from the checkout.') from error
        bootstrap = trusted(source / 'launcher/macos/guest.py')
        pid = os.getpid()
        (directory / 'owner').write_text(f'{pid} {proc_stamp(pid)}\n')
    os.execve(sys.executable, [sys.executable, '-IB', str(bootstrap), 'consume', str(directory)],
              guest_environment(directory.parent))


def consume(directory):
    # This file is now executing from the native staged checkout or selected
    # installed release. Read the one-use request from the same private lease.
    request = directory / 'request'
    value = read_payload(request.read_bytes())
    request.unlink()
    source = Path(__file__).resolve().parents[2]
    sys.path.insert(0, str(source / 'setup'))
    from common import PROFILE, MANIFEST, allowed_host_sandbox_mount, load, runtime_environment, writable_mounts
    if PROFILE.name != value['wrapper']:
        raise GuestError('The installed profile does not match the selected wrapper.')
    workspace = shared_project(value['directory'])
    verify_share_marker(workspace, directory, remove=True)
    os.chdir(workspace)
    root = selected_root(value)
    blocked_names = {'CONTAINER_HOST', 'CONTAINER_CONNECTION', 'BASH_ENV', 'ENV', 'SSH_AUTH_SOCK',
                     'SHELLOPTS', 'BASHOPTS', 'PS4', 'CDPATH', 'GLOBIGNORE', 'TMPDIR'}
    blocked_prefixes = ('LD_', 'DYLD_', 'CONTAINERS_', 'PODMAN_', 'CONTAINER_')
    filtered_env = {k: v for k, v in value['env'].items()
                    if k not in blocked_names and not k.startswith(blocked_prefixes)}
    env = filtered_env | guest_environment(directory.parent)
    env['WRAPPER_MACOS_INSTALLATION'] = str(root)
    host_root = None
    raw_host_root = value['env'].get('WRAPPER_HOST_SANDBOX_DIR', '')
    if raw_host_root:
        host_root = host_sandbox_root(raw_host_root)
        protect_mac_scope(workspace, [str(host_root)])
        env['WRAPPER_HOST_SANDBOX_DIR'] = str(host_root)
    if value['files']:
        if set(MANIFEST) != set(value['files']):
            raise GuestError('Staged setup inputs do not match the installation manifest.')
        os.execve('/bin/bash', ['bash', str(source / PROFILE.wrapper), *value['args']], env)
    saved = load(source / 'setup.json')
    derived = runtime_environment(saved, source)
    derived.update(env)
    mounts = writable_mounts(derived, value['args'], saved['worktree'], workspace=workspace)
    protect_mac_scope(workspace_scope(workspace, mounts[0]), value['paths'])
    isolated = bool(derived.get(PROFILE.env('STATE_DIR')))
    for index, path in enumerate(mounts[1:]):
        if not path:
            continue
        resolved_mount = Path(path).resolve()
        overlaps_host = (host_root is not None
                         and (inside(folded(resolved_mount), folded(host_root))
                              or inside(folded(host_root), folded(resolved_mount))))
        if overlaps_host:
            is_shared_dir = (not isolated) and (index > 0)
            if not allowed_host_sandbox_mount(resolved_mount, host_root, is_shared_dir=is_shared_dir,
                                              wrapper=PROFILE.name):
                raise GuestError('Writable state mount overlaps protected host sandbox control or sibling paths.')
            trusted(path, missing=True)
            mounted = mount_at(path)
            if mounted['fstype'] not in SHARES or 'rw' not in mounted['options'].split(','):
                raise GuestError('Host-backed state mount must reside on a writable Podman Machine share.')
        else:
            native_path(path)
    protected = ('NETWORK_RUNTIME_DIR', 'NETWORK_POLICY', 'CA_BUNDLE', 'TOOLCHAINS_DIR')
    for path in [saved['command'], *(derived.get(PROFILE.env(k)) for k in protected)]:
        if path:
            native_path(path)
    guest_cache_base = Path(derived.get('XDG_CACHE_HOME') or Path.home() / '.cache')
    guest_cache = guest_cache_base / 'hull' / 'projects'
    guest_mirror_cache = guest_cache_base / 'hull' / 'mirror'
    guest_scratch = Path(derived.get('XDG_STATE_HOME') or Path.home() / '.local/state') / 'hull' / 'scratch'
    for path in (guest_cache, guest_mirror_cache, guest_scratch):
        native_path(path)
    command = trusted(saved['command'])
    launch = trusted(source / 'setup/launch.py')
    os.execve(sys.executable,
              [sys.executable, '-IB', str(launch), '--managed-launcher', str(command), *value['args']], env)


def main(args):
    method, value = args
    if method == 'consume' and __file__ != '<string>':
        return consume(Path(value))
    if not TOKEN.fullmatch(value):
        raise GuestError('Invalid guest launch reference.')
    runtime = Path('/run/user') / str(os.getuid())
    if method == 'prepare':
        return prepare(runtime / ('hull-macos-' + value))
    if method == 'run':
        return run(runtime / ('hull-macos-' + value))
    raise GuestError('Invalid guest launcher operation.')


if __name__ == '__main__':
    try:
        main(sys.argv[1:])
    except (OSError, ValueError, TypeError, KeyError, subprocess.SubprocessError) as error:
        print(str(error) if isinstance(error, GuestError) else 'Invalid or unavailable guest launch input.',
              file=sys.stderr)
        sys.exit(1)
