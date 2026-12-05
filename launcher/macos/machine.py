"""Dedicated Podman Machine configuration and multi-session lifecycle for macOS."""
import contextlib
import errno
import fcntl
import json
import os
from pathlib import Path
import re
import stat
import subprocess
import sys
import uuid

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / 'setup'))
from common import SetupError  # noqa: E402

DEFAULT_MACHINE = 'sandboxes'
SCHEMA_VERSION = 1
DEFAULT_CPUS = 4
DEFAULT_MEMORY_MIB = 8192
MIN_MEMORY_MIB = 2048
DEFAULT_DISK_SIZE_GIB = 100
BASELINE_VOLUMES = ('/Users:/Users', '/Volumes:/Volumes')
MACHINE_NAME = re.compile(r'[A-Za-z0-9][A-Za-z0-9_.-]{0,62}')
CONFIG_FIELDS = frozenset({
    'schema_version', 'machine', 'import_native_ca',
    'cpus', 'memory_mib', 'disk_size_gib', 'extra_volumes',
})


def fail(message):
    raise SetupError(message)


def clean_env(env):
    return {key: value for key, value in env.items()
            if key not in ('CONTAINER_HOST', 'CONTAINER_CONNECTION', 'DOCKER_HOST')}


def config_dir(host_home):
    return Path(host_home) / '.config/sandboxes'


def config_path(host_home):
    return config_dir(host_home) / 'machine.json'


def state_root(host_home):
    return Path(host_home) / '.local/state/sandboxes'


def lock_root(host_home, name):
    validate_machine_name(name)
    return state_root(host_home) / 'machines' / name


def validate_machine_name(name):
    if not isinstance(name, str) or not MACHINE_NAME.fullmatch(name):
        fail('Invalid Podman Machine name.')
    return name


def checked_host_path(path, *, private=False):
    path = Path(path)
    if not path.is_absolute():
        fail('Podman Machine paths must be absolute.')
    physical = path.resolve(strict=True)
    for candidate in {path, *path.parents, physical, *physical.parents}:
        info = candidate.stat()
        if info.st_uid not in (0, os.getuid()) or info.st_mode & 0o022:
            fail('Use caller-owned or root-owned machine paths outside group-writable or public directories.')
    if private and (not physical.is_file() or physical.stat().st_mode & 0o077):
        fail('Machine configuration and lock files must be private regular files.')
    return physical


def trusted_location(path):
    existing = Path(path)
    while not os.path.lexists(existing):
        existing = existing.parent
    checked_host_path(existing)


def ensure_private_dir(path):
    path = Path(path)
    trusted_location(path)
    if os.path.lexists(path):
        info = path.lstat()
        if path.is_symlink() or not stat.S_ISDIR(info.st_mode) or info.st_uid != os.getuid() or info.st_mode & 0o077:
            fail(f'Path {path} must be a private directory owned by the operator.')
        return checked_host_path(path)
    old = os.umask(0o077)
    try:
        path.mkdir(mode=0o700, parents=True, exist_ok=True)
    finally:
        os.umask(old)
    return checked_host_path(path)


def host_memory_mib():
    if sys.platform == 'darwin':
        try:
            result = subprocess.run(['sysctl', '-n', 'hw.memsize'], capture_output=True, text=True,
                                    timeout=5, check=False)
            if result.returncode == 0 and result.stdout.strip().isdigit():
                return int(result.stdout.strip()) // (1024 * 1024)
        except (OSError, subprocess.SubprocessError):
            pass
    try:
        pages = os.sysconf('SC_PHYS_PAGES')
        page_size = os.sysconf('SC_PAGE_SIZE')
        if isinstance(pages, int) and isinstance(page_size, int) and pages > 0 and page_size > 0:
            return (pages * page_size) // (1024 * 1024)
    except (AttributeError, OSError, ValueError):
        pass
    return None


def default_memory_mib(host_ram_mib=None):
    ram = host_memory_mib() if host_ram_mib is None else host_ram_mib
    if ram is None or ram <= 0:
        return DEFAULT_MEMORY_MIB
    return min(DEFAULT_MEMORY_MIB, max(MIN_MEMORY_MIB, ram // 2))


def default_config(name=DEFAULT_MACHINE, *, host_ram_mib=None):
    validate_machine_name(name)
    return {
        'schema_version': SCHEMA_VERSION,
        'machine': name,
        'import_native_ca': False,
        'cpus': DEFAULT_CPUS,
        'memory_mib': default_memory_mib(host_ram_mib),
        'disk_size_gib': DEFAULT_DISK_SIZE_GIB,
        'extra_volumes': [],
    }


def _path_within(path, root):
    path = Path(path)
    root = Path(root)
    return path == root or root in path.parents


def normalize_extra_volume(entry, *, check_fs=False):
    if not isinstance(entry, str) or not entry.strip():
        fail('Extra volume path must be a non-empty absolute directory path.')
    text = entry.strip()
    if any(ch in text for ch in '\r\n\0'):
        fail('Extra volume path must not contain control characters.')
    if ':' in text:
        parts = text.split(':')
        if len(parts) != 2 or not parts[0] or parts[0] != parts[1]:
            fail('Extra volumes must use matching absolute host and guest paths (for example /opt/data:/opt/data).')
        raw = parts[0]
    else:
        raw = text
    if not raw.startswith('/') or raw == '/':
        fail('Extra volume path must be an absolute directory below /.')
    target = Path(raw)
    if check_fs:
        if not os.path.lexists(target):
            fail(f'Extra volume directory does not exist: {raw}')
        if target.is_symlink() or not target.is_dir():
            fail(f'Extra volume must be a regular directory, not a symlink: {raw}')
        resolved = checked_host_path(target)
    else:
        resolved = Path(os.path.normpath(raw))
    if resolved == Path('/') or _path_within(resolved, '/Users') or _path_within(resolved, '/Volumes'):
        fail(f'Extra volume {resolved} overlaps baseline /Users or /Volumes shares.')
    return f'{resolved}:{resolved}'


def validate_config(data, *, check_extra_paths=False):
    if not isinstance(data, dict) or set(data) != CONFIG_FIELDS:
        fail('Invalid or unsupported machine configuration schema in machine.json.')
    if type(data['schema_version']) is not int or data['schema_version'] != SCHEMA_VERSION:
        fail('Unsupported schema_version in machine.json.')
    name = validate_machine_name(data['machine'])
    if type(data['import_native_ca']) is not bool:
        fail('import_native_ca in machine.json must be a boolean.')
    cpus = data['cpus']
    if type(cpus) is not int or not 1 <= cpus <= 64:
        fail('cpus in machine.json must be an integer between 1 and 64.')
    memory_mib = data['memory_mib']
    if type(memory_mib) is not int or not 1024 <= memory_mib <= 1048576:
        fail('memory_mib in machine.json must be an integer between 1024 and 1048576.')
    disk_size_gib = data['disk_size_gib']
    if type(disk_size_gib) is not int or not 10 <= disk_size_gib <= 4096:
        fail('disk_size_gib in machine.json must be an integer between 10 and 4096.')
    raw_volumes = data['extra_volumes']
    if not isinstance(raw_volumes, list):
        fail('extra_volumes in machine.json must be a list.')
    volumes = []
    seen = set()
    for item in raw_volumes:
        normalized = normalize_extra_volume(item, check_fs=check_extra_paths)
        if normalized not in seen:
            seen.add(normalized)
            volumes.append(normalized)
    return {
        'schema_version': SCHEMA_VERSION,
        'machine': name,
        'import_native_ca': data['import_native_ca'],
        'cpus': cpus,
        'memory_mib': memory_mib,
        'disk_size_gib': disk_size_gib,
        'extra_volumes': volumes,
    }


def load_config(host_home):
    path = config_path(host_home)
    if not os.path.lexists(path):
        return None
    if path.is_symlink() or not path.is_file():
        fail(f'Unsafe machine configuration path: {path}')
    directory = config_dir(host_home)
    info = directory.lstat()
    if directory.is_symlink() or not stat.S_ISDIR(info.st_mode) or info.st_uid != os.getuid() or info.st_mode & 0o077:
        fail(f'Machine configuration directory {directory} must be private and owned by the operator.')
    checked_host_path(path, private=True)
    try:
        parsed = json.loads(path.read_text(encoding='utf-8'))
    except (OSError, ValueError) as error:
        fail(f'Cannot read machine configuration {path}: {error}')
    return validate_config(parsed)


def save_config(host_home, config):
    validated = validate_config(config)
    directory = ensure_private_dir(config_dir(host_home))
    target = directory / 'machine.json'
    if os.path.lexists(target) and (target.is_symlink() or not target.is_file()):
        fail(f'Unsafe machine configuration path: {target}')
    temporary = directory / ('.machine.json.' + uuid.uuid4().hex)
    payload = (json.dumps(validated, indent=2, sort_keys=True) + '\n').encode('utf-8')
    fd = os.open(temporary, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600)
    try:
        os.write(fd, payload)
        os.fsync(fd)
    except BaseException:
        os.close(fd)
        temporary.unlink(missing_ok=True)
        raise
    os.close(fd)
    os.replace(temporary, target)
    return validated


def effective_volumes(host_home, extra_volumes=()):
    volumes = list(BASELINE_VOLUMES)
    cfg = config_dir(host_home)
    resolved_home = Path(host_home).resolve() if Path(host_home).exists() else Path(host_home)
    resolved_cfg = resolved_home / '.config/sandboxes'
    if not (_path_within(resolved_cfg, '/Users') or _path_within(resolved_cfg, '/Volumes')):
        mount = f'{resolved_cfg}:{resolved_cfg}'
        if mount not in volumes:
            volumes.append(mount)
    for item in extra_volumes:
        normalized = normalize_extra_volume(item, check_fs=False)
        if normalized not in volumes:
            volumes.append(normalized)
    return tuple(volumes)


def run_podman(args, env, *, timeout=120):
    try:
        return subprocess.run(['podman', *args], env=clean_env(env), stdin=subprocess.DEVNULL,
                              capture_output=True, text=True, timeout=timeout, check=False)
    except FileNotFoundError:
        fail('podman CLI was not found on PATH. Install Podman via Homebrew (brew install podman) and retry.')
    except subprocess.TimeoutExpired:
        fail(f'Timed out running podman {" ".join(args[:3])}.')


def _check_import_ca_unsupported(stderr):
    lower = (stderr or '').lower()
    if 'import-native-ca' in lower and ('unknown flag' in lower or 'flag provided but not defined' in lower):
        fail('This Podman version does not support --import-native-ca. '
             'Upgrade Podman to 6.0+ (brew upgrade podman) or disable host CA trust.')


def list_machines(env):
    result = run_podman(['machine', 'list', '--format', 'json'], env, timeout=15)
    if result.returncode != 0:
        detail = (result.stderr or result.stdout or '').strip()
        fail('Cannot list Podman Machines' + (f': {detail}' if detail else '.'))
    raw = (result.stdout or '').strip()
    if not raw or raw == 'null':
        return []
    try:
        items = json.loads(raw)
    except ValueError:
        fail('Podman returned invalid JSON for machine list.')
    if not isinstance(items, list):
        fail('Podman returned unexpected machine list metadata.')
    normalized = []
    for item in items:
        if not isinstance(item, dict) or not isinstance(item.get('Name'), str):
            continue
        copy = dict(item)
        copy['Name'] = item['Name'].rstrip('*')
        normalized.append(copy)
    return normalized


def inspect_machine_raw(name, env):
    validate_machine_name(name)
    result = run_podman(['machine', 'inspect', name], env, timeout=15)
    if result.returncode != 0:
        return None
    if len(result.stdout) > 65536:
        fail('Podman returned unexpectedly large machine metadata.')
    try:
        parsed = json.loads(result.stdout)
    except ValueError:
        fail('Podman returned invalid JSON for machine inspect.')
    if not isinstance(parsed, list) or len(parsed) != 1 or not isinstance(parsed[0], dict):
        fail('Podman returned unexpected machine metadata.')
    if parsed[0].get('Name') != name:
        fail('Podman returned metadata for an unexpected machine.')
    return parsed[0]


def check_no_other_running(target_name, env):
    validate_machine_name(target_name)
    target = None
    for item in list_machines(env):
        item_name = item['Name']
        running = bool(item.get('Running')) or bool(item.get('Starting'))
        if item_name == target_name:
            target = item
        elif running:
            fail(f'Another Podman Machine ({item_name}) is currently running. '
                 f'Stop it with `podman machine stop {item_name}` and retry.')
    return target


def init_machine(name, config, host_home, env):
    validate_machine_name(name)
    ensure_private_dir(config_dir(host_home))
    cmd = [
        'machine', 'init',
        '--cpus', str(config['cpus']),
        '--memory', str(config['memory_mib']),
        '--disk-size', str(config['disk_size_gib']),
    ]
    for volume in effective_volumes(host_home, config['extra_volumes']):
        cmd.extend(['--volume', volume])
    if config['import_native_ca']:
        cmd.append('--import-native-ca')
    cmd.append(name)
    result = run_podman(cmd, env, timeout=600)
    if result.returncode != 0:
        _check_import_ca_unsupported(result.stderr)
        detail = (result.stderr or result.stdout or '').strip()
        fail(f'Failed to initialize Podman Machine {name}' + (f': {detail}' if detail else '.'))


def set_machine_ca_import(name, env, enabled):
    validate_machine_name(name)
    cmd = ['machine', 'set', '--import-native-ca=' + ('true' if enabled else 'false'), name]
    result = run_podman(cmd, env, timeout=60)
    if result.returncode != 0:
        _check_import_ca_unsupported(result.stderr)
        detail = (result.stderr or result.stdout or '').strip()
        fail(f'Failed to update Podman Machine {name}' + (f': {detail}' if detail else '.'))


def start_machine(name, env):
    validate_machine_name(name)
    result = run_podman(['machine', 'start', name], env, timeout=180)
    if result.returncode != 0:
        lower = (result.stderr or '').lower()
        if 'already running' in lower:
            return
        detail = (result.stderr or result.stdout or '').strip()
        fail(f'Failed to start Podman Machine {name}' + (f': {detail}' if detail else '.'))


def stop_machine(name, env):
    validate_machine_name(name)
    result = run_podman(['machine', 'stop', name], env, timeout=90)
    if result.returncode != 0:
        lower = (result.stderr or '').lower()
        if 'already stopped' in lower or 'not running' in lower:
            return
        detail = (result.stderr or result.stdout or '').strip()
        fail(f'Failed to stop Podman Machine {name}' + (f': {detail}' if detail else '.'))


def remove_machine(name, env):
    validate_machine_name(name)
    result = run_podman(['machine', 'rm', '-f', name], env, timeout=90)
    if result.returncode != 0:
        detail = (result.stderr or result.stdout or '').strip()
        fail(f'Failed to remove Podman Machine {name}' + (f': {detail}' if detail else '.'))


def clear_known_host(known_hosts_path, machine_name):
    path = Path(known_hosts_path)
    if not os.path.lexists(path):
        return
    if path.is_symlink() or not path.is_file():
        fail(f'Unsafe known_hosts path: {path}')
    checked_host_path(path, private=True)
    alias = 'podman-machine-' + validate_machine_name(machine_name)
    lines = path.read_text(encoding='utf-8', errors='replace').splitlines(keepends=True)
    kept = []
    changed = False
    for line in lines:
        stripped = line.strip()
        if stripped and not stripped.startswith('#'):
            hosts = stripped.split(None, 1)[0].split(',')
            if alias in hosts:
                changed = True
                continue
        kept.append(line)
    if not changed:
        return
    temporary = path.with_name('.' + path.name + '.' + uuid.uuid4().hex)
    fd = os.open(temporary, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600)
    try:
        os.write(fd, ''.join(kept).encode('utf-8'))
        os.fsync(fd)
    except BaseException:
        os.close(fd)
        temporary.unlink(missing_ok=True)
        raise
    os.close(fd)
    os.replace(temporary, path)


def _ensure_lock_dirs(host_home, name):
    base = ensure_private_dir(lock_root(host_home, name))
    sessions = ensure_private_dir(base / 'sessions')
    return base, sessions


@contextlib.contextmanager
def lifecycle_lock(host_home, name):
    base, sessions = _ensure_lock_dirs(host_home, name)
    lock_file = base / 'lifecycle.lock'
    if os.path.lexists(lock_file) and (lock_file.is_symlink() or not lock_file.is_file()):
        fail(f'Unsafe lifecycle lock file: {lock_file}')
    flags = os.O_CREAT | os.O_RDWR | getattr(os, 'O_CLOEXEC', 0)
    fd = os.open(lock_file, flags, 0o600)
    try:
        fcntl.flock(fd, fcntl.LOCK_EX)
        yield base, sessions
    finally:
        try:
            fcntl.flock(fd, fcntl.LOCK_UN)
        finally:
            os.close(fd)


def has_other_live_sessions(sessions_dir, *, ignore_name=None):
    live = False
    for candidate in sorted(Path(sessions_dir).glob('*.lock')):
        if ignore_name and candidate.name == ignore_name:
            continue
        if candidate.is_symlink() or not candidate.is_file():
            continue
        flags = os.O_RDWR | getattr(os, 'O_CLOEXEC', 0)
        try:
            fd = os.open(candidate, flags)
        except FileNotFoundError:
            continue
        except OSError:
            live = True
            continue
        try:
            try:
                fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
            except OSError as error:
                if error.errno in (errno.EAGAIN, errno.EWOULDBLOCK, errno.EACCES):
                    live = True
                    continue
                live = True
                continue
            # Lock succeeded: owner exited or crashed without removing the file.
            try:
                candidate.unlink(missing_ok=True)
            finally:
                fcntl.flock(fd, fcntl.LOCK_UN)
        finally:
            os.close(fd)
    return live


@contextlib.contextmanager
def machine_session(name, host_home, env):
    validate_machine_name(name)
    session_fd = None
    session_path = None
    with lifecycle_lock(host_home, name) as (_, sessions_dir):
        target = check_no_other_running(name, env)
        if target is None:
            fail(f'Podman Machine {name} does not exist. Run --container-setup to initialize it.')
        session_path = sessions_dir / f'{os.getpid()}-{uuid.uuid4().hex}.lock'
        flags = os.O_CREAT | os.O_EXCL | os.O_RDWR | getattr(os, 'O_CLOEXEC', 0)
        session_fd = os.open(session_path, flags, 0o600)
        try:
            fcntl.flock(session_fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
            if not target.get('Running'):
                start_machine(name, env)
        except BaseException:
            try:
                session_path.unlink(missing_ok=True)
            finally:
                try:
                    fcntl.flock(session_fd, fcntl.LOCK_UN)
                finally:
                    os.close(session_fd)
            raise
    try:
        yield session_path
    finally:
        with lifecycle_lock(host_home, name) as (_, sessions_dir):
            try:
                if session_path is not None:
                    session_path.unlink(missing_ok=True)
            finally:
                if session_fd is not None:
                    try:
                        fcntl.flock(session_fd, fcntl.LOCK_UN)
                    finally:
                        os.close(session_fd)
            if not has_other_live_sessions(sessions_dir):
                try:
                    stop_machine(name, env)
                except SetupError as error:
                    print(f'warning: {error}', file=sys.stderr)


def _prompt_int(ask_fn, label, default, minimum, maximum, *, print_fn=print):
    while True:
        answer = ask_fn(label, str(default)).strip()
        try:
            value = int(answer)
        except ValueError:
            print_fn(f'Enter an integer between {minimum} and {maximum}.')
            continue
        if not minimum <= value <= maximum:
            print_fn(f'Enter an integer between {minimum} and {maximum}.')
            continue
        return value


def _prompt_extra_volumes(ask_fn, current, *, print_fn=print):
    default = ', '.join(item.split(':', 1)[0] for item in current) if current else 'none'
    while True:
        answer = ask_fn('Extra machine volume directories (comma-separated absolute paths, or none)', default).strip()
        if not answer or answer.lower() == 'none':
            return []
        try:
            volumes = []
            seen = set()
            for part in answer.split(','):
                if not part.strip():
                    continue
                normalized = normalize_extra_volume(part, check_fs=True)
                if normalized not in seen:
                    seen.add(normalized)
                    volumes.append(normalized)
            return volumes
        except SetupError as error:
            print_fn(str(error))


def _setup_machine_resources(name, env):
    info = inspect_machine_raw(name, env)
    if info is None:
        fail(f'Cannot inspect Podman Machine {name}.')
    if info.get('Rootful') is not False:
        fail(f'Podman Machine {name} must use rootless Podman.')
    resources = info.get('Resources')
    if not isinstance(resources, dict):
        fail(f'Cannot read the CPU and memory settings of Podman Machine {name}.')
    cpus, memory, disk = resources.get('CPUs'), resources.get('Memory'), resources.get('DiskSize')
    if type(cpus) is not int or not 1 <= cpus <= 64 or type(memory) is not int or not 1024 <= memory <= 1048576:
        fail(f'Cannot read supported CPU and memory settings for Podman Machine {name}.')
    return cpus, memory, disk if type(disk) is int else None


def prepare_machine_for_setup(name, host_home, env, *, advanced, known_hosts_path,
                              ask_fn, yes_fn, print_fn=print):
    validate_machine_name(name)
    with lifecycle_lock(host_home, name):
        target = check_no_other_running(name, env)
        live_resources = _setup_machine_resources(name, env) if target is not None else None
        saved = load_config(host_home)
    same_saved = saved if (saved and saved['machine'] == name) else None
    base = dict(same_saved) if same_saved else default_config(name)
    host_ram = host_memory_mib()
    max_mem = min(1048576, host_ram - 1024) if host_ram and host_ram > MIN_MEMORY_MIB + 1024 else 1048576
    if live_resources is not None:
        base['cpus'], base['memory_mib'], _ = live_resources
        max_mem = max(max_mem, base['memory_mib'])
    print_fn(f'Dedicated macOS Podman Machine ({name}) settings (baseline mounts: /Users, /Volumes):')
    desired = dict(base)
    desired['cpus'] = _prompt_int(ask_fn, 'Podman Machine CPUs', base['cpus'], 1, 64, print_fn=print_fn)
    desired['memory_mib'] = _prompt_int(ask_fn, 'Podman Machine memory in MiB', base['memory_mib'], 1024, max_mem,
                                       print_fn=print_fn)
    if advanced:
        desired['disk_size_gib'] = _prompt_int(ask_fn, 'Podman Machine disk size in GiB', base['disk_size_gib'],
                                              10, 4096, print_fn=print_fn)
        desired['extra_volumes'] = _prompt_extra_volumes(ask_fn, base['extra_volumes'], print_fn=print_fn)
    desired['import_native_ca'] = yes_fn('Import macOS host CA certificates into the dedicated Podman Machine?',
                                         base['import_native_ca'])
    desired = validate_config(desired)

    # Inspect current machine state before deciding whether recreation needs confirmation.
    recreate_confirmed = False
    while True:
        with lifecycle_lock(host_home, name) as (_, sessions_dir):
            target = check_no_other_running(name, env)
            if target is None:
                print_fn(f'Initializing dedicated rootless Podman Machine {name} '
                         f'({desired["cpus"]} CPUs, {desired["memory_mib"]} MiB RAM, {desired["disk_size_gib"]} GiB disk)...')
                init_machine(name, desired, host_home, env)
                clear_known_host(known_hosts_path, name)
                save_config(host_home, desired)
                return desired

            ref_cpus, ref_mem, cur_disk = _setup_machine_resources(name, env)
            if (desired['cpus'], desired['memory_mib']) != (ref_cpus, ref_mem):
                option = '--container-advanced-setup' if advanced else '--container-setup'
                fail(f'Podman Machine {name} has {ref_cpus} CPUs and {ref_mem} MiB RAM. '
                     f'You requested {desired["cpus"]} CPUs and {desired["memory_mib"]} MiB RAM. '
                     f'Close active wrapper sessions and run `podman machine stop {name}` if it is running. '
                     f'Remove it with `podman machine rm {name}`, then rerun {option}. '
                     'Removing the machine deletes its guest-resident releases, images, toolchains and data.')
            ref_disk = cur_disk if cur_disk is not None else (same_saved['disk_size_gib'] if same_saved else desired['disk_size_gib'])
            ref_volumes = same_saved['extra_volumes'] if same_saved else []
            ref_ca = same_saved['import_native_ca'] if same_saved else False

            needs_recreate = advanced and (desired['disk_size_gib'] != ref_disk or desired['extra_volumes'] != ref_volumes)
            needs_set = desired['import_native_ca'] != ref_ca

            if not needs_recreate and not needs_set:
                if same_saved is None or same_saved != desired:
                    save_config(host_home, desired)
                return desired

            if has_other_live_sessions(sessions_dir):
                fail(f'Another sandbox wrapper session is currently using Podman Machine {name}. '
                     f'Close active wrapper sessions before updating machine settings.')

            if needs_recreate and not recreate_confirmed:
                # Release lock while prompting operator for confirmation.
                pass
            elif needs_recreate:
                if target.get('Running'):
                    stop_machine(name, env)
                remove_machine(name, env)
                init_machine(name, desired, host_home, env)
                clear_known_host(known_hosts_path, name)
                save_config(host_home, desired)
                return desired
            else:
                if target.get('Running'):
                    stop_machine(name, env)
                set_machine_ca_import(name, env, desired['import_native_ca'])
                save_config(host_home, desired)
                return desired

        # Prompt outside lifecycle_lock, then re-verify under lock before mutating.
        print_fn(f'Changing disk size or volume mounts on libkrun requires recreating Podman Machine {name}.')
        print_fn('Recreating the machine deletes guest-resident releases, images, toolchains, mirrors, and state.')
        if not yes_fn(f'Recreate Podman Machine {name} now?', False):
            fail('Machine recreation declined; existing machine and configuration were kept.')
        recreate_confirmed = True
