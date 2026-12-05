"""Manage and select operator-approved dependency mirror profiles."""

import argparse
import asyncio
import contextlib
import fcntl
import hashlib
import json
import os
from pathlib import Path
import stat
import sys

sys.path.insert(0, str(Path(__file__).resolve().parent))
from common import (PROFILE, SHARE_FSTYPES, WINDOWS_ENTRY, SetupError, host_sandbox_dir,  # noqa: E402
                    launcher_paths, mount_fstype, private, same_or_inside, trusted, writable_mounts)
import toolchains  # noqa: E402
from toolchains import (WINDOWS_DRIVE, host_ca_bundle, locked,  # noqa: E402
                        saved_worktree_scope, windows_path, write_atomic)
import mirror_policy  # noqa: E402
from mirror import Client, Rejected  # noqa: E402
from policy import PolicyError, fields, revision  # noqa: E402

LIBRARY = 'sandbox-mirrors'
SELECTION = '.sandbox-mirrors.json'
USAGE = 'usage: --container-mirror add <profile.json> | list | remove <name> | verify [<name>]'


def library_path(env):
    host_root = host_sandbox_dir(env)
    if host_root is not None:
        return host_root / 'shared' / 'mirrors'
    data = Path(env.get('XDG_DATA_HOME', ''))
    if not data.is_absolute():
        data = Path(env['HOME']) / '.local/share'
    return data / LIBRARY


def runtime_lock_path(library, env=None):
    """Guest-local lockfile path for mirror libraries residing on host shares."""
    env = os.environ if env is None else env
    digest = hashlib.sha256(str(Path(library).resolve()).encode('utf-8')).hexdigest()[:16]
    candidates = []
    if env.get('XDG_RUNTIME_DIR'):
        candidates.append(Path(env['XDG_RUNTIME_DIR']))
    candidates.append(Path(f'/run/user/{os.getuid()}'))
    for directory in candidates:
        if directory.is_dir() and not directory.is_symlink() and os.access(directory, os.R_OK | os.W_OK | os.X_OK):
            return directory / f'{LIBRARY}-{digest}.lock'
    fallback = Path(env['HOME']) / '.local/state'
    old = os.umask(0o077)
    try:
        fallback.mkdir(mode=0o700, parents=True, exist_ok=True)
    finally:
        os.umask(old)
    return fallback / f'{LIBRARY}-{digest}.lock'


@contextlib.contextmanager
def library_lock(library, env=None):
    """Serialize mirror library access, using guest-local flock for host shares."""
    if mount_fstype(library) in SHARE_FSTYPES:
        lock_file = runtime_lock_path(library, env=env)
        descriptor = os.open(lock_file, os.O_CREAT | os.O_RDWR | os.O_NOFOLLOW, 0o600)
        with os.fdopen(descriptor, 'r+b') as handle:
            fcntl.flock(handle.fileno(), fcntl.LOCK_EX)
            yield
        return
    with locked(library):
        yield


def check_outside_mounts(path, mounts):
    physical, links = launcher_paths(path)
    for candidate in (Path(os.path.abspath(path)), physical, *links):
        if any(same_or_inside(candidate, mount) or same_or_inside(mount, candidate) for mount in mounts):
            raise SetupError(f'Mirror path {candidate} overlaps a writable workspace or state mount.')
    return physical, links


def outside_mounts(path, mounts, *, env=None):
    physical, links = check_outside_mounts(path, mounts)
    for link in links:
        trusted(link, env=env)
    return physical


def windows_drive_input(path, env):
    if not env.get(WINDOWS_ENTRY):
        return False
    return any(same_or_inside(path, Path(mount)) for mount in toolchains.drive_mounts().values())


def read_json(path, limit, *, protected=False):
    descriptor = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
    with os.fdopen(descriptor, 'rb') as handle:
        info = os.fstat(handle.fileno())
        if not stat.S_ISREG(info.st_mode) or (protected and info.st_nlink != 1):
            raise SetupError('Mirror input must be a regular file with a protected path.')
        return mirror_policy.decode(handle.read(limit + 1), limit)


def load_profile(path, *, verify_trusted=True, env=None):
    if verify_trusted:
        path = trusted(path, env=env)
    data = read_json(path, mirror_policy.MAX_PROFILE, protected=True)
    return mirror_policy.profile(data)


def profiles(directory, *, env=None):
    found = {}
    for path in sorted(directory.glob('*.json')):
        if not mirror_policy.is_name(path.stem):
            raise SetupError('Invalid mirror profile filename.')
        if path.is_symlink():
            raise SetupError(f'Mirror profile {path.stem} must be stored as a regular file.')
        value = load_profile(path, env=env)
        if value['name'] != path.stem:
            raise SetupError(f'Mirror profile filename does not match its name: {path.stem}')
        found[value['name']] = value
    return found


def resolve_profile(argument, env, mounts):
    if env.get(WINDOWS_ENTRY) and (WINDOWS_DRIVE.match(argument) or argument.startswith(('\\\\', '//'))):
        argument = windows_path(argument)
    path = Path(argument).absolute()
    protected_mounts = list(mounts)
    if env.get(WINDOWS_ENTRY):
        entry = env[WINDOWS_ENTRY]
        if not entry.startswith('/'):
            raise SetupError(WINDOWS_ENTRY + ' must be an absolute path.')
        protected_mounts.append(Path(entry).resolve())
    physical, links = check_outside_mounts(path, protected_mounts)
    if windows_drive_input(physical, env):
        if links:
            raise SetupError('Mirror input must be a regular file with a protected path.')
        return load_profile(physical, verify_trusted=False, env=env)
    for link in links:
        trusted(link, env=env)
    return load_profile(physical, env=env)


def open_library(env, mounts, *, create=False):
    library = library_path(env)
    outside_mounts(library, mounts, env=env)
    return private(library, create=create, env=env)


def installed_profiles(library, env=None):
    if not library.is_dir():
        return {}
    with library_lock(library, env=env):
        return profiles(library, env=env)


def workspace_selection(workspace):
    try:
        value = read_json(Path(workspace) / SELECTION, mirror_policy.MAX_SELECTION)
        fields(value, ('profiles',))
        return mirror_policy.names(value['profiles'])
    except FileNotFoundError:
        return []
    except (OSError, PolicyError, SetupError):
        raise SetupError(f'{SELECTION} must be a bounded, regular JSON file containing only profile names.') from None


def selection_snapshot(workspace, mounts, toolchains, env):
    requested = workspace_selection(workspace)
    installed = installed_profiles(open_library(env, mounts), env=env)
    defaults = [name for name, value in installed.items() if value['default']]
    selected = {}
    for name in dict.fromkeys([*defaults, *requested]):
        if name not in installed:
            print(PROFILE.message_prefix + f'Mirror profile {name} is not installed.', file=sys.stderr)
            continue
        value = installed[name]
        selected[name] = value
        print(PROFILE.message_prefix + f'mirror profile={name} revision={revision(value)}', file=sys.stderr)
    for name in dict.fromkeys(toolchains):
        if name in selected or name not in installed:
            continue
        value = installed[name]
        selected[name] = value
        print(PROFILE.message_prefix + f'mirror profile={name} revision={revision(value)}', file=sys.stderr)
    return {'schema': 1, 'profiles': selected}


def snapshot_command(argv, env):
    parser = argparse.ArgumentParser(prog='mirror profile selection', add_help=False)
    parser.add_argument('--workspace', required=True, type=Path)
    parser.add_argument('--writable', action='append', type=Path, default=[])
    parser.add_argument('--toolchain', action='append', default=[])
    args = parser.parse_args(argv)
    toolchains = mirror_policy.names(args.toolchain)
    snapshot = selection_snapshot(args.workspace, args.writable, toolchains, env)
    print(json.dumps(snapshot, separators=(',', ':')))
    return 0


async def verify_profiles(installed, name, client):
    if name is not None and name not in installed:
        raise SetupError('Mirror profile is not installed.')
    selected = installed.values() if name is None else (installed[name],)
    status = 0
    for value in selected:
        for upstream in value['upstreams']:
            identifier = f"{value['name']} {upstream['id']}"
            try:
                await client.verify(value, upstream)
            except Rejected as error:
                print(f'{identifier} failed {error}')
                status = 1
            except (OSError, asyncio.TimeoutError, asyncio.IncompleteReadError, asyncio.LimitOverrunError):
                print(f'{identifier} failed upstream unavailable')
                status = 1
            else:
                print(f'{identifier} verified')
    return status


def main(argv, env=None):
    env = os.environ if env is None else env
    if not argv:
        raise SetupError(USAGE)
    operation, *args = argv
    if operation == 'snapshot':
        return snapshot_command(args, env)
    mounts = writable_mounts(env, worktree=saved_worktree_scope())
    if operation == 'add' and len(args) == 1:
        value = resolve_profile(args[0], env, mounts)
        library = open_library(env, mounts, create=True)
        with library_lock(library, env=env):
            write_atomic(library / (value['name'] + '.json'), json.dumps(value, indent=2) + '\n')
        print(f"Added mirror profile {value['name']} to {library}")
    elif operation == 'list' and not args:
        library = open_library(env, mounts)
        installed = installed_profiles(library, env=env)
        print(f'Mirror library: {library}')
        if not installed:
            print('No mirror profiles are installed.')
        for name, value in installed.items():
            default = 'yes' if value['default'] else 'no'
            print(f"{name}\t{value['revision']}\tdefault={default}\tinstalled")
    elif operation == 'remove' and len(args) == 1 and mirror_policy.is_name(args[0]):
        library = open_library(env, mounts)
        if not library.is_dir():
            raise SetupError('Mirror profile is not installed.')
        with library_lock(library, env=env):
            path = library / (args[0] + '.json')
            if not path.is_file():
                raise SetupError('Mirror profile is not installed.')
            path.unlink()
        print(f'Removed mirror profile {args[0]}')
    elif operation == 'verify' and (not args or (len(args) == 1 and mirror_policy.is_name(args[0]))):
        library = open_library(env, mounts)
        bundle = host_ca_bundle(env)
        if bundle:
            bundle = trusted(outside_mounts(bundle, mounts, env=env), env=env)
        return asyncio.run(verify_profiles(installed_profiles(library, env=env),
                                           args[0] if args else None, Client(bundle or None)))
    else:
        raise SetupError(USAGE)
    return 0


if __name__ == '__main__':
    try:
        sys.exit(main(sys.argv[1:]))
    except (SetupError, PolicyError) as error:
        print(PROFILE.message_prefix + str(error), file=sys.stderr)
        sys.exit(1)
    except OSError as error:
        print(PROFILE.message_prefix + 'Mirror input or library could not be accessed: ' +
              str(error.strerror), file=sys.stderr)
        sys.exit(1)
