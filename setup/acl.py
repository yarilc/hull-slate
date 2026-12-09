"""Manage operator-approved, read-only project egress ACLs on the host.

ACLs live in a private host store, one file per project, keyed by the SHA-256
of the canonical project path. They are never read from the workspace: a
session could otherwise broaden the grants of the next launch.
"""

import argparse
import hashlib
import json
import os
from pathlib import Path
import stat
import sys

sys.path.insert(0, str(Path(__file__).resolve().parent))
from common import (PROFILE, SetupError, host_sandbox_dir, host_verified_drvfs,  # noqa: E402
                    launcher_paths, private, same_or_inside, trusted, writable_mounts)
from mirrors import library_lock  # noqa: E402
from toolchains import saved_worktree_scope, write_atomic  # noqa: E402
import mirror_policy  # noqa: E402
from policy import PolicyError, fields  # noqa: E402

STORE = 'hull-acl'
SCHEMA = 1
MAX_FILE = 262144
USAGE = 'usage: --hull-acl add <rule> | list | remove <id> | help'


def store_path(env):
    host_root = host_sandbox_dir(env)
    if host_root is not None:
        return host_root / 'shared' / 'acl'
    data = Path(env.get('XDG_DATA_HOME', ''))
    if not data.is_absolute():
        data = Path(env['HOME']) / '.local/share'
    return data / STORE


def outside_mounts(path, mounts, *, env=None):
    physical, links = launcher_paths(path)
    for candidate in (Path(os.path.abspath(path)), physical, *links):
        if any(same_or_inside(candidate, mount) or same_or_inside(mount, candidate) for mount in mounts):
            raise SetupError(f'ACL store {candidate} overlaps a writable workspace or state mount.')
    for link in links:
        trusted(link, env=env)
    return physical


def open_store(env, mounts, *, create=False):
    store = store_path(env)
    if store.is_symlink():
        raise SetupError(f'ACL store {store} must not be a symbolic link; existing paths were not changed.')
    outside_mounts(store, mounts, env=env)
    return private(store, create=create, env=env)


def _read_line(path, limit=4096):
    """One line of a Git metadata file, without following a final symlink."""
    descriptor = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
    with os.fdopen(descriptor, 'rb') as handle:
        if not stat.S_ISREG(os.fstat(handle.fileno()).st_mode):
            raise OSError('not a regular file')
        data = handle.read(limit + 1)
    if len(data) > limit:
        raise OSError('oversized Git metadata')
    return data.decode('utf-8').strip()


def main_repository(directory):
    """For a linked Git worktree, its main repository's top level and the relative path.

    The worktree's ``.git`` file names its administrative directory, and that
    directory must name the worktree back; otherwise a session could repoint
    its ``.git`` file at another project and inherit that project's ACLs. Git
    is never run, so no repository configuration can execute.
    """
    for top in (directory, *directory.parents):
        marker = top / '.git'
        if marker.is_symlink() or not marker.exists():
            continue
        if marker.is_dir():
            return None
        try:
            line = _read_line(marker)
            if not line.startswith('gitdir: '):
                return None
            admin = Path(line[len('gitdir: '):])
            admin = (admin if admin.is_absolute() else top / admin).resolve()
            back = Path(_read_line(admin / 'gitdir'))
            common = Path(_read_line(admin / 'commondir'))
        except (OSError, UnicodeError):
            return None
        common = (common if common.is_absolute() else admin / common).resolve()
        if back.resolve() != marker.resolve() or common.name != '.git' or admin.parent != common / 'worktrees':
            return None
        return common.parent, directory.relative_to(top)
    return None


def project_path(directory):
    """The canonical project path: a linked worktree resolves to its main repository."""
    directory = Path(directory).resolve()
    main = main_repository(directory)
    if main is not None:
        root, relative = main
        return root / relative if str(relative) != '.' else root
    return directory


def project_key(project):
    return hashlib.sha256(str(project).encode('utf-8')).hexdigest()


def load_file(path, env=None):
    descriptor = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
    with os.fdopen(descriptor, 'rb') as handle:
        info = os.fstat(handle.fileno())
        if not stat.S_ISREG(info.st_mode) or info.st_nlink != 1:
            raise SetupError(f'ACL file {path} must be a regular file with a single link.')
        if not host_verified_drvfs(path, env=env):
            if info.st_uid != os.getuid():
                raise SetupError(f'ACL file {path} belongs to UID {info.st_uid}, not the calling user; '
                                 'existing permissions were not changed.')
            if info.st_mode & 0o077:
                raise SetupError(f'ACL file {path} grants group/other access (mode {info.st_mode & 0o777:o}); '
                                 f'run chmod 600 {path}. Existing permissions were not changed.')
        data = handle.read(MAX_FILE + 1)
    value = mirror_policy.decode(data, MAX_FILE)
    fields(value, ('schema', 'project', 'acls'))
    if type(value['schema']) is not int or value['schema'] != SCHEMA or not isinstance(value['project'], str) \
            or not value['project'].startswith('/'):
        raise SetupError(f'ACL file {path} has an unsupported schema or project path.')
    if path.stem != project_key(value['project']):
        raise SetupError(f'ACL file {path} does not match its project path.')
    return {'schema': SCHEMA, 'project': value['project'], 'acls': mirror_policy.acl_list(value['acls'])}


def project_file(store, project):
    return store / (project_key(project) + '.json')


def read_project(store, project, env=None):
    path = project_file(store, project)
    if path.is_symlink():
        raise SetupError(f'ACL file {path} must not be a symbolic link.')
    if not path.exists():
        return []
    value = load_file(path, env=env)
    if value['project'] != str(project):
        raise SetupError(f'ACL file {path} does not match its project path.')
    return value['acls']


def write_project(store, project, acls):
    path = project_file(store, project)
    if path.is_symlink():
        raise SetupError(f'ACL file {path} must not be a symbolic link.')
    if not acls:
        path.unlink(missing_ok=True)
        return
    value = {'schema': SCHEMA, 'project': str(project), 'acls': acls}
    write_atomic(path, json.dumps(value, indent=2) + '\n', mode=0o600)


def stored_projects(store, env=None):
    """Every stored ACL file as (path, value or error message)."""
    found = []
    for path in sorted(store.glob('*.json')):
        try:
            if path.is_symlink():
                raise SetupError(f'ACL file {path} must not be a symbolic link.')
            found.append((path, load_file(path, env=env)))
        except (SetupError, PolicyError, OSError) as error:
            found.append((path, str(error)))
    return found


def project_acls(project, mounts, env):
    store = open_store(env, mounts)
    if not store.is_dir():
        return []
    with library_lock(store, env=env):
        return read_project(store, project, env=env)


def describe_routes(entry):
    return [f"  https://{mirror_policy.acl_origin(item['host'], item['port'])}{item['prefix']}"
            for item in entry['routes']]


def add(rule, project, mounts, env):
    entry = mirror_policy.acl_entry(rule)
    print(f"ACL {entry['id']} {entry['rule']} grants read-only GET/HEAD under:")
    print('\n'.join(describe_routes(entry)))
    store = open_store(env, mounts, create=True)
    with library_lock(store, env=env):
        acls = read_project(store, project, env=env)
        if any(item['id'] == entry['id'] for item in acls):
            raise SetupError(f"ACL {entry['rule']} is already stored for {project}.")
        if len(acls) >= mirror_policy.MAX_ACLS:
            raise SetupError(f'A project holds at most {mirror_policy.MAX_ACLS} ACLs; remove one first.')
        write_project(store, project, [*acls, entry])
    print(f"Added ACL {entry['id']} for {project} in {store}")
    print('It applies to the next mirror-enabled launch; run hull-fetch <https-url> in the session.')


def list_acls(project, mounts, env):
    store = open_store(env, mounts)
    print(f'ACL store: {store}')
    print(f'Project: {project}')
    acls = project_acls(project, mounts, env)
    if not acls:
        print('No ACLs are stored for this project.')
    for entry in acls:
        print(f"{entry['id']}\t{entry['rule']}")
        print('\n'.join(describe_routes(entry)))
    if store.is_dir():
        with library_lock(store, env=env):
            stored = stored_projects(store, env=env)
        for path, value in stored:
            if isinstance(value, str):
                print(f'unreadable\t{path.name}\t{value}')
            elif not Path(value['project']).exists():
                count = len(value['acls'])
                print(f"orphaned\t{value['project']}\t{count} ACL{'s' if count != 1 else ''}\t{path.name}")


def remove(identifier, project, mounts, env):
    if not mirror_policy.ACL_ID.fullmatch(identifier):
        raise SetupError(USAGE)
    store = open_store(env, mounts)
    if not store.is_dir():
        raise SetupError(f'No ACL {identifier} is stored for {project}.')
    with library_lock(store, env=env):
        acls = read_project(store, project, env=env)
        remaining = [entry for entry in acls if entry['id'] != identifier]
        if len(remaining) == len(acls):
            raise SetupError(f'No ACL {identifier} is stored for {project}.')
        write_project(store, project, remaining)
    print(f'Removed ACL {identifier} for {project}')


def banner(acls):
    prefix = PROFILE.message_prefix
    if not acls:
        print(prefix + 'project ACLs: none (add one on the host with --hull-acl add <rule>)', file=sys.stderr)
        return
    print(prefix + f'project ACLs ({len(acls)}):', file=sys.stderr)
    for entry in acls:
        count = len(entry['routes'])
        print(prefix + f"  {entry['rule']} ({count} route{'s' if count != 1 else ''})", file=sys.stderr)


def launch_command(operation, argv, env):
    parser = argparse.ArgumentParser(prog='project ACL ' + operation, add_help=False)
    parser.add_argument('--project', required=True, type=Path)
    parser.add_argument('--writable', action='append', type=Path, default=[])
    args = parser.parse_args(argv)
    project = project_path(args.project)
    acls = project_acls(project, args.writable, env)
    if operation == 'count':
        print(len(acls))
        return 0
    banner(acls)
    print(json.dumps({'schema': 1, 'acls': acls}, separators=(',', ':')))
    return 0


def main(argv, env=None):
    env = os.environ if env is None else env
    if not argv:
        raise SetupError(USAGE)
    operation, *args = argv
    if operation in ('snapshot', 'count'):
        return launch_command(operation, args, env)
    mounts = writable_mounts(env, worktree=saved_worktree_scope())
    project = project_path(Path.cwd())
    if operation == 'add' and len(args) == 1:
        add(args[0], project, mounts, env)
    elif operation == 'list' and not args:
        list_acls(project, mounts, env)
    elif operation == 'remove' and len(args) == 1:
        remove(args[0], project, mounts, env)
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
        print(PROFILE.message_prefix + 'ACL store could not be accessed: ' + str(error.strerror), file=sys.stderr)
        sys.exit(1)
