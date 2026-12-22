"""Declarative managed preferences and protected host paths (standard library only)."""
import hashlib
import json
import os
from pathlib import Path
import re
import stat
from collections import deque
import subprocess
import sys
import uuid

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'network'))
import agent_budgets  # noqa: E402
import agent_profile  # noqa: E402

# The checkout or release that contains this file selects its own profile.
PROFILE = agent_profile.load()


class SetupError(ValueError):
    pass


class EntryOverlap(SetupError):
    """A writable mount reaches the Windows entry; the message is safe to show as is."""


# Set by the Windows bootstrap to the entry's directory, translated into the distribution.
WINDOWS_ENTRY = 'WRAPPER_WINDOWS_ENTRY'
WINDOWS_SANDBOX_CONFIG = 'WRAPPER_WINDOWS_SANDBOX_CONFIG'
WINDOWS_SANDBOX_STATE = 'WRAPPER_WINDOWS_SANDBOX_STATE'
WINDOWS_SANDBOX_PATHS = (
    (WINDOWS_SANDBOX_CONFIG, 'The Windows sandbox configuration directory'),
    (WINDOWS_SANDBOX_STATE, 'The Windows sandbox state directory'),
)
# Set by the macOS or Windows host entry when host-backed persistence under
# ${HOME}/.config/hull is active. HOST_SANDBOX_DRVFS is set to '1' only
# after the Windows host verifies user-only NTFS ACLs and non-reparse-point
# safety on %USERPROFILE%\.config\hull.
HOST_SANDBOX_DIR = 'WRAPPER_HOST_SANDBOX_DIR'
HOST_SANDBOX_DRVFS = 'WRAPPER_HOST_SANDBOX_DRVFS'
DRVFS_FSTYPES = frozenset({'drvfs', '9p'})
SHARE_FSTYPES = frozenset({'drvfs', '9p', 'virtiofs'})
# WSL drive mounts (drvfs) ignore letter case.
DRIVE_MOUNT = re.compile(r'/mnt/[A-Za-z](?:/|$)')

HOST_PREFS_SCHEMA = 1
HOST_PREFS_FIELDS = {
    'schema_version', 'wrapper', 'network', 'auth', 'state_mode',
    'yolo', 'worktree', 'memory_limit', 'cpu_limit', 'pids_limit',
    'run_timeout', 'trust_ca',
}
HOST_PREFS_BOOLS = ('yolo', 'worktree', 'trust_ca')
HOST_PREFS_MAX_BYTES = 16384


MANIFEST = (
    PROFILE.wrapper, 'VERSION', 'launcher/core.sh', 'launcher/windows/bootstrap.sh', 'launcher/windows/enter.sh',
    'launcher/macos/entry.py', 'launcher/macos/guest.py', 'launcher/macos/machine.py',
    'agent/launcher.sh', 'agent/help.txt', 'help/main.txt', 'help/toolchain.txt', 'help/mirror.txt',
    'help/acl.txt', 'help/netlog.txt', 'help/cache.txt', 'Containerfile', '.containerignore', agent_profile.PROFILE, agent_profile.POLICY,
    'setup/common.py', 'setup/setup.py', 'setup/launch.py', 'setup/smoke.py', 'setup/diagnostics.py',
    'setup/toolchains.py', 'setup/family-paths.json', 'setup/mirrors.py', 'setup/acl.py', 'setup/netlog.py',
    'setup/cache.py', 'setup/engine.py', 'network/Containerfile', 'network/.containerignore',
    'launcher/engine/Containerfile', 'launcher/engine/.containerignore', 'launcher/engine/cgroup.sh',
    'launcher/engine/containers.conf', 'launcher/engine/entrypoint.sh', 'launcher/engine/resolv.conf',
    'launcher/engine/start.sh', 'launcher/engine/storage.conf',
    'network/guard-build.Containerfile', 'network/build-guard.sh',
    'network/guard.c', 'network/guard_landlock.h', 'network/guard_seccomp.h',
    'network/control.py', 'network/policy.py', 'network/mirror_policy.py', 'network/mirror.py',
    'network/mirror_cache.py', 'network/mirror_metadata.py',
    'network/agent_profile.py', 'network/session.py', 'network/mirror_settings.py', 'network/hull-fetch',
    'network/proxy.py', 'network/proxy_hardening.py', 'network/agent_budgets.py',
    'network/tls_client_hello.py', 'network/revisions.py', 'network/relay.py', 'network/mux.py', 'network/resolv.conf',
    'network/platform_check.py', 'network/qualify.py', 'network/qualification_records.py',
    'network/qualification_probe.py', 'network/qualification_runtime.py',
    'network/qualification_peer.py', 'network/qualification_proxy.py',
    'network/release_acceptance.json',
    *PROFILE.install_files,
)
GUARD_INPUTS = ('network/guard.c', 'network/guard_landlock.h',
                'network/guard_seccomp.h', 'network/build-guard.sh',
                'network/guard-build.Containerfile')
IMAGE_ID = re.compile(r'(?:sha256:)?[a-f0-9]{64}')
FIELDS = {
    'schema_version', 'installation', 'command', 'network', 'auth',
    'state_dir', 'config_dir', 'runtime_dir', 'endpoint',
    'yolo', 'worktree', 'trust_ca', 'ca_bundle', 'image', 'image_id',
    'proxy_image', 'toolchain_image', 'guard_sources_sha256',
    'engine_image', 'engine_sources_sha256', 'engine_seccomp_sha256',
    'memory_limit', 'cpu_limit', 'pids_limit', 'run_timeout',
}
# Saved agent budgets/lifetime and the wrapper variable suffix each one supplies.
BUDGETS = {'memory_limit': 'MEMORY_LIMIT', 'cpu_limit': 'CPU_LIMIT',
           'pids_limit': 'PIDS_LIMIT', 'run_timeout': 'RUN_TIMEOUT'}
SCHEMA_VERSION = 3
# Schema 2 preferences may still hold the removed host Podman delegation
# settings, and schema 1 also predates budgets; upgrade() migrates both.
DELEGATION = ('podman', 'delegation_socket')
# Schema 3 adds the session container engine image and seccomp profile.
ENGINE_FIELDS = ('engine_image', 'engine_sources_sha256', 'engine_seccomp_sha256')
FIELDS_V2 = (FIELDS - set(ENGINE_FIELDS)) | set(DELEGATION)
FIELDS_V1 = FIELDS_V2 - set(BUDGETS)
BOOLS = ('yolo', 'worktree', 'trust_ca')
PATHS = ('installation', 'command', 'state_dir', 'config_dir', 'runtime_dir', 'ca_bundle')


def overlap(left, right):
    left, right = Path(left).resolve(), Path(right).resolve()
    return left == right or left in right.parents or right in left.parents


def absolute(value):
    if value == '~' or value.startswith('~/'):
        value = os.environ['HOME'] + value[1:]
    if not value.startswith('/') or any(c in value for c in '\r\n\0:'):
        raise SetupError('Use an absolute Linux path without colons or control characters.')
    return str(Path(value).absolute())


def host_sandbox_dir(env=None):
    """Return the active host sandbox data root (${HOME}/.config/hull), or None."""
    env = os.environ if env is None else env
    raw = env.get(HOST_SANDBOX_DIR, '')
    if not raw:
        return None
    return Path(absolute(raw))


def default_config_dir(env=None):
    env = os.environ if env is None else env
    root = host_sandbox_dir(env)
    if root is not None:
        return root / PROFILE.name / 'config'
    return Path(env['HOME']) / PROFILE.config_home


def default_state_dir(env=None):
    env = os.environ if env is None else env
    root = host_sandbox_dir(env)
    if root is not None:
        return root / PROFILE.name / 'state'
    return Path(env['HOME']) / '.local/share' / PROFILE.name / 'home'


def shared_dirs_base(env=None):
    env = os.environ if env is None else env
    root = host_sandbox_dir(env)
    if root is not None:
        return root / 'shared'
    return Path(env['HOME'])


def _unescape_mount(value):
    return re.sub(r'\\([0-7]{3})', lambda match: chr(int(match.group(1), 8)), value)


def _mount_entry(path, mountinfo='/proc/self/mountinfo'):
    """Return (fstype, options) for the deepest mount holding path."""
    target = os.path.realpath(path)
    best, fstype, options = '', '', ''
    try:
        lines = Path(mountinfo).read_text().splitlines()
    except OSError:
        return '', ''
    for line in lines:
        fields = line.split(' ')
        if '-' not in fields[6:]:
            continue
        separator = fields.index('-', 6)
        point = _unescape_mount(fields[4])
        if (target == point or target.startswith(point.rstrip('/') + '/')) and len(point) >= len(best):
            best = point
            fstype = fields[separator + 1] if separator + 1 < len(fields) else ''
            options = ','.join((fields[5], *fields[separator + 3:separator + 4]))
    return fstype, options


def mount_fstype(path, mountinfo='/proc/self/mountinfo'):
    """Return the kernel filesystem type holding path, or '' if unavailable."""
    return _mount_entry(path, mountinfo=mountinfo)[0]


def host_verified_drvfs(path, env=None, *, mountinfo='/proc/self/mountinfo'):
    """Whether path is admitted under the Windows host-NTFS-ACL-verified drvfs root.

    Admits ONLY non-symlink paths strictly inside (or equal to) WRAPPER_HOST_SANDBOX_DIR
    when WRAPPER_HOST_SANDBOX_DRVFS == '1' AND the mount is confirmed drvfs/9p.
    Native Linux, macOS virtiofs, and any unverified drvfs path return False.
    """
    env = os.environ if env is None else env
    if env.get(HOST_SANDBOX_DRVFS) != '1':
        return False
    raw_root = env.get(HOST_SANDBOX_DIR, '')
    if not raw_root:
        return False
    try:
        root_lex = Path(absolute(raw_root))
        if root_lex.is_symlink():
            return False
        root_resolved, root_links = launcher_paths(root_lex)
        if any(same_or_inside(link, root_lex) or same_or_inside(link, root_resolved) for link in root_links):
            return False
        lex = Path(absolute(str(path)))
        resolved, links = launcher_paths(lex)
    except (SetupError, OSError, ValueError):
        return False
    if not (same_or_inside(resolved, root_resolved) and same_or_inside(Path(os.path.abspath(str(lex))), root_lex)):
        return False
    if any(same_or_inside(link, root_lex) or same_or_inside(link, root_resolved) for link in links):
        return False
    return (mount_fstype(root_resolved, mountinfo=mountinfo) in DRVFS_FSTYPES
            and mount_fstype(resolved, mountinfo=mountinfo) in DRVFS_FSTYPES)


def trusted(path, *, missing=False, env=None):
    """Check lexical and physical ancestors, including paths not yet created."""
    path = Path(absolute(str(path)))
    resolved = path.resolve(strict=not missing)
    drvfs_admitted = host_verified_drvfs(path, env=env)
    for item in set((path, *path.parents, resolved, *resolved.parents)):
        if not item.exists():
            if item.is_symlink() or not missing:
                raise SetupError(f'Invalid protected path: {item}')
            continue
        if drvfs_admitted and mount_fstype(item) in DRVFS_FSTYPES:
            if item.is_symlink():
                raise SetupError(f'Invalid protected path: {item}')
            continue
        info = item.stat()
        if info.st_uid not in (0, os.getuid()) or info.st_mode & 0o022:
            raise SetupError(f'Unsafe protected path: {item}; use native storage with caller/root-owned, non-writable ancestors.')
    return resolved


def private(path, *, create=False, env=None):
    path = Path(path)
    drvfs_admitted = host_verified_drvfs(path, env=env)
    trusted(path, missing=not path.exists(), env=env)
    if create:
        old = os.umask(0o077)
        try:
            path.mkdir(mode=0o700, parents=True, exist_ok=True)
        finally:
            os.umask(old)
    if path.exists():
        info = path.stat()
        reason = None
        if drvfs_admitted and path.is_symlink():
            reason = 'it is a symbolic link under the Windows sandbox root'
        elif not path.is_dir():
            reason = 'it is not a directory'
        elif not drvfs_admitted and info.st_uid != os.getuid():
            reason = f'it belongs to UID {info.st_uid}, not the calling user'
        elif not drvfs_admitted and info.st_mode & 0o077:
            reason = (f'mode {info.st_mode & 0o777:o} grants group/other access; run chmod 700 {path} '
                      'or use native Linux storage that enforces Unix permissions')
        elif not os.access(path, os.R_OK | os.W_OK | os.X_OK):
            reason = 'the calling user lacks read, write or traverse access'
        if reason:
            raise SetupError(f'Private caller-owned directory required: {path} ({reason}); '
                             'existing permissions were not changed.')
    return path.resolve()


# SELinux engines (design D2 and D3 of support-enforcing-selinux-sessions): the
# shared container label, the one Podman's z option applies, lets every session,
# the toolchain verifier and the session engine use the same host directory.
CONTAINER_FILE_TYPE = 'container_file_t'
CONTAINER_LEVEL = 's0'


def fixed_context(path, mountinfo='/proc/self/mountinfo'):
    """Whether the filesystem holding path is mounted with a fixed context= option.

    A fixed context cannot be changed; if the policy denies it, the engine
    reports the denial (a Podman machine's host share, for example).
    """
    _, options = _mount_entry(path, mountinfo=mountinfo)
    return ',context=' in ',' + options


def container_accessible(path):
    """Whether confined containers can use a host directory on an SELinux engine."""
    try:
        context = os.getxattr(path, 'security.selinux').rstrip(b'\0').decode('ascii', 'replace')
    except OSError:
        context = ''
    fields = context.split(':', 3)
    if len(fields) == 4 and fields[2] == CONTAINER_FILE_TYPE and fields[3] == CONTAINER_LEVEL:
        return True
    return fixed_context(path)


def label_for_containers(path, *, recursive=False):
    """Give a host directory the shared container label; a failure stops with chcon's error."""
    command = ['chcon', *(['-R'] if recursive else []), '-t', CONTAINER_FILE_TYPE, '-l', CONTAINER_LEVEL,
               '--', str(path)]
    try:
        result = subprocess.run(command, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                                stderr=subprocess.PIPE, text=True)
    except OSError as error:
        raise SetupError(f'Cannot give {path} the container label: {error.strerror}') from None
    if result.returncode:
        reason = result.stderr.strip()[-400:] or f'chcon exited with status {result.returncode}'
        raise SetupError(f'Cannot give {path} the container label: {reason}')


def installation_directory(path, *, create=False):
    """Installation code needs write protection; credential state needs privacy."""
    path = Path(path)
    trusted(path, missing=True)
    if create:
        old = os.umask(0o077)
        try:
            path.mkdir(mode=0o700, parents=True, exist_ok=True)
        finally:
            os.umask(old)
    if path.exists():
        trusted(path)
        if not path.is_dir() or path.stat().st_uid != os.getuid() or not os.access(path, os.R_OK | os.W_OK | os.X_OK):
            raise SetupError(f'Installation directory must be caller-owned and readable/writable/searchable: {path}; choose another path or correct its ownership/access explicitly.')
    return path.resolve()


def endpoint_url(endpoint):
    if endpoint == 'local':
        return ''
    if endpoint == 'default':
        runtime = os.environ.get('XDG_RUNTIME_DIR') or f'/run/user/{os.getuid()}'
        endpoint = 'unix://' + runtime + '/podman/podman.sock'
    if not endpoint.startswith('unix:///') or not endpoint[7:].strip('/') or any(c in endpoint for c in '\r\n\0'):
        raise SetupError('Use local, default, or an absolute same-host unix:///path/to/podman.sock endpoint.')
    return endpoint


def unique_object(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise SetupError('Duplicate preference field.')
        result[key] = value
    return result


def validate(value):
    if not isinstance(value, dict) or set(value) != FIELDS:
        raise SetupError('Invalid managed preference fields; no credentials or arbitrary environment variables are accepted.')
    if type(value['schema_version']) is not int or value['schema_version'] != SCHEMA_VERSION:
        raise SetupError('Unsupported managed preference schema.')
    for name in BOOLS:
        if type(value[name]) is not bool:
            raise SetupError('Invalid preference boolean.')
    for name in FIELDS - set(BOOLS) - {'schema_version'}:
        if not isinstance(value[name], str) or len(value[name]) > 4096 or any(c in value[name] for c in '\0\r\n'):
            raise SetupError('Invalid preference string.')
    for name in PATHS:
        if value[name]:
            absolute(value[name])
    if not value['installation'] or not value['command']:
        raise SetupError('Installation and command paths are required.')
    if value['network'] not in ('offline', 'mirror', 'provider', 'unrestricted') or value['auth'] not in ('none', *PROFILE.auth):
        raise SetupError('Invalid network/authentication choice.')
    if value['network'] == 'provider' and value['auth'] == 'none':
        raise SetupError('Provider mode requires an authentication profile.')
    if value['yolo'] and not PROFILE.approval_bypass_env:
        raise SetupError('The agent profile declares no permission bypass.')
    if value['network'] != 'unrestricted' and value['endpoint'] == 'local':
        raise SetupError('Restricted modes require a Unix service.')
    if value['state_dir'] and value['config_dir']:
        raise SetupError('Isolated state conflicts with a shared ' + PROFILE.display_name + ' configuration directory.')
    endpoint_url(value['endpoint'])
    if not re.fullmatch(r'[a-zA-Z0-9][a-zA-Z0-9./:_-]{0,254}', value['image']):
        raise SetupError('Invalid runtime image name.')
    for name in ('image_id', 'proxy_image', 'toolchain_image', 'guard_sources_sha256', *ENGINE_FIELDS):
        if value[name] and not IMAGE_ID.fullmatch(value[name]):
            raise SetupError('Invalid immutable image or source identity.')
    if value['network'] in ('mirror', 'provider') and (not value['runtime_dir'] or not value['proxy_image']):
        raise SetupError('Egress preferences require a runtime directory and immutable proxy image.')
    for name, suffix in BUDGETS.items():
        try:
            if agent_budgets.canonical(suffix, value[name]) != value[name]:
                raise agent_budgets.BudgetError(suffix)
        except agent_budgets.BudgetError:
            raise SetupError('Invalid saved agent budget or lifetime.') from None
    return value


def upgrade(value):
    """Accept exactly the older field sets: schema 1 gains the default budgets,
    and schema 1 and 2 lose the removed host Podman delegation settings."""
    if not isinstance(value, dict) or type(value.get('schema_version')) is not int:
        return value
    if value['schema_version'] == 1 and set(value) == FIELDS_V1:
        value = dict(value, schema_version=2)
        for name, suffix in BUDGETS.items():
            value[name] = agent_budgets.DEFAULTS[suffix]
    if value['schema_version'] == 2 and set(value) == FIELDS_V2:
        value = {key: item for key, item in value.items() if key not in DELEGATION}
        value.update(dict.fromkeys(ENGINE_FIELDS, ''), schema_version=SCHEMA_VERSION)
    return value


def saved_delegation(value):
    """Whether raw saved preferences enable the removed host Podman delegation."""
    return isinstance(value, dict) and value.get('podman') is True


def read_preferences(path):
    path = trusted(path)
    info = path.stat()
    if not path.is_file() or info.st_uid != os.getuid() or info.st_mode & 0o077:
        raise SetupError('Managed preferences must be a private caller-owned regular file.')
    if info.st_size > 65536:
        raise SetupError('Managed preferences exceed 64 KiB.')
    return json.loads(path.read_text(), object_pairs_hook=unique_object)


def migrate_obsolete_profile_choices(value, *, source='saved preferences'):
    """Reset auth/yolo values that the current agent profile no longer declares."""
    if not isinstance(value, dict):
        return value
    updated = dict(value)
    auth = updated.get('auth')
    if isinstance(auth, str) and auth not in ('none', *PROFILE.auth):
        replacement = ('none' if updated.get('network') in ('offline', 'mirror')
                       else next(iter(PROFILE.auth), 'none'))
        print(f'{PROFILE.message_prefix}notice: {source} references removed auth method {auth!r}; '
              f'resetting to {replacement!r}', file=sys.stderr)
        updated['auth'] = replacement
        if updated.get('network') == 'provider' and replacement == 'none':
            updated['network'] = ('mirror' if updated.get('runtime_dir') and updated.get('proxy_image')
                                  else 'offline')
    if updated.get('yolo') is True and not PROFILE.approval_bypass_env:
        print(f'{PROFILE.message_prefix}notice: {source} enables yolo without an approval bypass variable; '
              'resetting to false', file=sys.stderr)
        updated['yolo'] = False
    return updated


def load(path, *, migrate=False):
    """Validated preferences. Saved delegation stops launches; setup migrates it away."""
    value = read_preferences(path)
    if saved_delegation(value) and not migrate:
        raise SetupError('The saved preferences enable host Podman delegation, which was removed; rerun '
                         '--hull-setup to migrate them. Every session gets its own private container '
                         'engine.')
    upgraded = upgrade(value)
    if migrate:
        upgraded = migrate_obsolete_profile_choices(upgraded, source=str(path))
    return validate(upgraded)


def save(path, value):
    validate(value)
    with open(path, 'x', opener=lambda p, flags: os.open(p, flags, 0o600)) as output:
        json.dump(value, output, sort_keys=True, indent=2)
        output.write('\n')


def defaults(root=None):
    home = Path(os.environ['HOME'])
    return dict(schema_version=SCHEMA_VERSION, installation=str(root or home / '.local/lib' / PROFILE.name),
                command=str(home / '.local/bin' / PROFILE.name),
                network='provider' if PROFILE.auth else 'offline', auth=next(iter(PROFILE.auth), 'none'),
                state_dir='', config_dir='', runtime_dir=str(home / '.local/state' / PROFILE.state_name),
                endpoint='default', yolo=False,
                worktree=False, trust_ca=False, ca_bundle='',
                image=PROFILE.image('agent', 'latest'), image_id='', proxy_image='',
                toolchain_image='', guard_sources_sha256='',
                **dict.fromkeys(ENGINE_FIELDS, ''),
                **{name: agent_budgets.DEFAULTS[suffix] for name, suffix in BUDGETS.items()})


def source_identity(root):
    digest = hashlib.sha256()
    for name in GUARD_INPUTS:
        digest.update(name.encode() + b'\0' + (root / name).read_bytes())
    return digest.hexdigest()


def runtime_environment(value, release, *, overrides=True):
    env = os.environ.copy()
    name = PROFILE.env
    selected = {
        name('NETWORK'): value['network'],
        name('STATE_DIR'): value['state_dir'], PROFILE.config_dir_env: value['config_dir'],
        name('IMAGE'): value['image'], name('ENGINE_IMAGE'): value['engine_image'],
        name('TRUST_HOST_CA'): '1' if value['trust_ca'] else '0',
        name('CA_BUNDLE'): value['ca_bundle'],
        'CONTAINER_HOST': endpoint_url(value['endpoint']),
        **{name(suffix): value[key] for key, suffix in BUDGETS.items()},
    }
    if PROFILE.approval_bypass_env:
        selected[PROFILE.approval_bypass_env] = '1' if value['yolo'] else '0'
    if PROFILE.auth or value['network'] == 'mirror':
        selected.update({name('NETWORK_RUNTIME_DIR'): value['runtime_dir'], name('EGRESS_IMAGE'): value['proxy_image']})
    # Provider policy inputs exist only for a profile with authentication methods.
    if PROFILE.auth:
        selected.update({
            name('NETWORK_PROFILE'): PROFILE.policy_profile(value['auth']) if value['auth'] != 'none' else '',
            name('NETWORK_POLICY'): str(release / agent_profile.POLICY),
        })
    if not overrides:
        # Setup and smoke never inherit the launch-only forwarding, global skills and read-only switches,
        # nor the engine opt-out: the smoke session checks what every default session does
        # (always-start-session-engine, design D7).
        for name in (*selected, 'CONTAINER_CONNECTION', PROFILE.env('MAINTENANCE'), PROFILE.env('ENV_VARS'),
                     PROFILE.env('READONLY_STATE'), PROFILE.env('AGENTS_DIR'), PROFILE.env('ENGINE'),
                     *PROFILE.credential_envs):
            env.pop(name, None)
    for name, item in selected.items():
        # Podman treats a set CONTAINER_HOST as a remote context even when it
        # is empty, so the local endpoint leaves the variable unset.
        if name not in env and (item or name != 'CONTAINER_HOST'):
            env[name] = item
    return env


def writable_mounts(env, args=(), worktree=False, workspace=None):
    workspace = Path(workspace or Path.cwd()).resolve()
    if worktree or '--hull-git-worktree' in args:
        workspace = workspace.parent
    mounts = [workspace]
    state_name, config_name = PROFILE.env('STATE_DIR'), PROFILE.config_dir_env
    if env.get(state_name):
        if env.get(config_name):
            raise SetupError(state_name + ' conflicts with ' + config_name + '; unset the shared override.')
        state = Path(env[state_name]).resolve()
        # Isolated credentials and history must never land in, or contain, the workspace.
        if overlap(state, workspace):
            raise SetupError(state_name + ' must not overlap the workspace: ' + str(state) + ' and ' + str(workspace))
        for relative in (PROFILE.config_home, *PROFILE.shared_dirs):
            child = (state / relative).resolve()
            if child != state and state not in child.parents:
                raise SetupError('Isolated configuration escapes the selected state home.')
        mounts.append(state)
    else:
        config_path = Path(env[config_name]) if env.get(config_name) else default_config_dir(env)
        shared_base = shared_dirs_base(env)
        mounts += [config_path.resolve(),
                   *((shared_base / shared).resolve() for shared in PROFILE.shared_dirs)]
    return mounts


def launcher_paths(path):
    """Resolve like the kernel while retaining every mutable symlink entry."""
    remaining = deque(Path(path).absolute().parts[1:])
    current = Path('/')
    links = []
    while remaining:
        component = remaining.popleft()
        if component == '..':
            current = current.parent
            continue
        if component == '.':
            continue
        entry = current / component
        if entry.is_symlink():
            links.append(entry)
            if len(links) > 40:
                raise SetupError('Too many symlinks in the invoked managed launcher path.')
            target = Path(os.readlink(entry))
            if target.is_absolute():
                current = Path('/')
                remaining.extendleft(reversed(target.parts[1:]))
            else:
                remaining.extendleft(reversed(target.parts))
        else:
            current = entry
    return current, links


def same_or_inside(inner, outer):
    inner, outer = str(inner), str(outer)
    if DRIVE_MOUNT.match(inner) and DRIVE_MOUNT.match(outer):
        inner, outer = inner.lower(), outer.lower()
    return inner == outer or inner.startswith(outer.rstrip('/') + '/')


def _same_path(left, right):
    return same_or_inside(left, right) and same_or_inside(right, left)


def _overlaps_case_aware(left, right):
    return same_or_inside(left, right) or same_or_inside(right, left)


def _strictly_inside(inner, outer):
    return same_or_inside(inner, outer) and not _same_path(inner, outer)


def allowed_host_sandbox_mount(mount, host_root, *, is_shared_dir=False, wrapper=None):
    """Whether a state mount is isolated from control/shared/sibling paths in host_root.

    Paths that do not overlap host_root are unrestricted by this rule. Paths
    overlapping host_root must lie strictly inside <host_root>/<wrapper>/
    (excluding preferences.json) for config/state mounts, or strictly inside
    <host_root>/shared/ (excluding shared/mirrors, shared/toolchains and shared/acl) for
    declared shared directories.
    """
    target = Path(mount).resolve()
    root = Path(host_root).resolve()
    if not _overlaps_case_aware(target, root):
        return True
    if is_shared_dir:
        shared_root = root / 'shared'
        return (_strictly_inside(target, shared_root)
                and not _overlaps_case_aware(target, shared_root / 'mirrors')
                and not _overlaps_case_aware(target, shared_root / 'toolchains')
                and not _overlaps_case_aware(target, shared_root / 'acl')
                and not _overlaps_case_aware(target, shared_root / '.agents'))
    wrapper_root = root / (wrapper or PROFILE.name)
    return (_strictly_inside(target, wrapper_root)
            and not _overlaps_case_aware(target, wrapper_root / 'preferences.json'))


def protect_windows_path(raw, mounts, *, env_name, label):
    if not raw.startswith('/'):
        raise SetupError(env_name + ' must be an absolute path.')
    # drvfs paths cannot pass trusted(): the protection is that no mount reaches them.
    target = Path(raw).resolve()
    for mount in mounts:
        if _overlaps_case_aware(target, mount):
            raise EntryOverlap(label + ' ' + str(target) + ' overlaps the writable mount '
                               + str(mount) + '; launch from a project outside it, or move the entry.')


def protect_host_sandbox(raw, mounts, *, env_name, label, isolated):
    """Keep workspace outside host_root and isolate state mounts inside host_root."""
    if not raw.startswith('/'):
        raise SetupError(env_name + ' must be an absolute path.')
    target = Path(raw).resolve()
    workspace = mounts[0]
    if _overlaps_case_aware(target, workspace):
        raise EntryOverlap(label + ' ' + str(target) + ' overlaps the writable mount '
                           + str(workspace) + '; launch from a project outside it, or move the entry.')
    for index, mount in enumerate(mounts[1:]):
        is_shared_dir = (not isolated) and (index > 0)
        if not allowed_host_sandbox_mount(mount, target, is_shared_dir=is_shared_dir):
            raise EntryOverlap(label + ' control or sibling path overlaps the writable state mount '
                               + str(mount) + '; keep state inside ' + str(target / PROFILE.name)
                               + '/config or /state.')


def protect_windows_entry(entry, mounts):
    """The session must never write the Windows entry that starts the next launch."""
    protect_windows_path(entry, mounts, env_name=WINDOWS_ENTRY, label='The Windows entry directory')


def protect_mounts(value, env, args=(), *, launcher=None, workspace=None):
    mounts = writable_mounts(env, args, value['worktree'], workspace)
    isolated = bool(env.get(PROFILE.env('STATE_DIR')))
    if env.get(WINDOWS_ENTRY):
        protect_windows_entry(env[WINDOWS_ENTRY], mounts)
    if env.get(WINDOWS_SANDBOX_STATE):
        protect_windows_path(env[WINDOWS_SANDBOX_STATE], mounts,
                             env_name=WINDOWS_SANDBOX_STATE, label='The Windows sandbox state directory')
    for env_name, label in (
        (WINDOWS_SANDBOX_CONFIG, 'The Windows sandbox configuration directory'),
        (HOST_SANDBOX_DIR, 'The host sandbox configuration directory'),
    ):
        if env.get(env_name):
            protect_host_sandbox(env[env_name], mounts, env_name=env_name, label=label, isolated=isolated)
    paths = [value['installation'], value['command']]
    if launcher is not None:
        resolved, links = launcher_paths(launcher)
        paths.append(resolved)
        for entry in links:
            trusted(entry)
            # Do not resolve this entry away: even a link whose target is safe
            # can be replaced through a writable parent on the next invocation.
            if any(entry == mount or mount in entry.parents for mount in mounts):
                raise SetupError('Invoked managed launcher alias overlaps a writable workspace or state mount.')
    for path in paths:
        trusted(path, missing=True)
        lexical = Path(os.path.abspath(path))
        if any(overlap(path, mount) or lexical == mount or mount in lexical.parents
               or lexical in mount.parents for mount in mounts):
            raise SetupError('Managed installation/command overlaps a writable workspace or state mount; relocate it or choose another workspace.')
    mode = env.get(PROFILE.env('NETWORK')) or PROFILE.default_mode
    if mode in ('mirror', 'provider'):
        names = ('NETWORK_POLICY', 'NETWORK_RUNTIME_DIR') if mode == 'provider' else ('NETWORK_RUNTIME_DIR',)
        for suffix in names:
            name = PROFILE.env(suffix)
            path = env.get(name, '')
            if not path or any(overlap(path, mount) for mount in mounts):
                raise SetupError('Protected egress policy/runtime overlaps a writable mount or is missing.')
    return mounts


def prepare_state(env, *, create=False):
    """Preserve the wrapper's private-configuration/shared-directory permission contract.

    Returns (path, private) pairs; private is true only for paths that passed private().
    """
    paths = writable_mounts(env)[1:]
    isolated = env.get(PROFILE.env('STATE_DIR'))
    checked = []
    for index, path in enumerate(paths):
        if isolated or index == 0 or PROFILE.private_shared_dirs:
            private(path, create=create, env=env)
            checked.append((path, True))
        else:
            checked.append((path, False))
            # Shared tool settings are writable state, not a credential home.
            trusted(path, missing=True, env=env)
            if create:
                old = os.umask(0o077)
                try:
                    path.mkdir(mode=0o700, parents=True, exist_ok=True)
                finally:
                    os.umask(old)
            if path.exists() and (not path.is_dir() or not os.access(path, os.R_OK | os.W_OK | os.X_OK)):
                raise SetupError('Shared configuration directory is inaccessible: ' + str(path))
    if isolated:
        child = Path(isolated) / PROFILE.config_home
        if child.exists():
            private(child, env=env)
    return checked


def host_preferences_path(env=None):
    """Return <host_root>/<wrapper>/preferences.json when host persistence is active."""
    root = host_sandbox_dir(env)
    if root is None:
        return None
    return root / PROFILE.name / 'preferences.json'


def validate_host_preferences(value, *, path=None):
    location = f' ({path})' if path else ''
    if not isinstance(value, dict) or set(value) != HOST_PREFS_FIELDS:
        raise SetupError(f'Invalid host preferences fields{location}; no secrets or unknown fields are accepted.')
    if type(value['schema_version']) is not int or value['schema_version'] != HOST_PREFS_SCHEMA:
        raise SetupError(f'Unsupported host preferences schema_version{location}.')
    if value['wrapper'] != PROFILE.name:
        raise SetupError(f'Host preferences wrapper mismatch{location}: expected {PROFILE.name}.')
    for name in HOST_PREFS_BOOLS:
        if type(value[name]) is not bool:
            raise SetupError(f'Invalid host preferences boolean {name}{location}.')
    if value['network'] not in ('offline', 'mirror', 'provider', 'unrestricted') or value['auth'] not in ('none', *PROFILE.auth):
        raise SetupError(f'Invalid host preferences network/authentication choice{location}.')
    if value['network'] == 'provider' and value['auth'] == 'none':
        raise SetupError(f'Host preferences provider mode requires an authentication profile{location}.')
    if value['state_mode'] not in ('shared', 'isolated'):
        raise SetupError(f'Invalid host preferences state_mode{location}.')
    if value['yolo'] and not PROFILE.approval_bypass_env:
        raise SetupError(f'Host preferences enable permission bypass, which this profile does not declare{location}.')
    for name, suffix in BUDGETS.items():
        if not isinstance(value[name], str):
            raise SetupError(f'Invalid host preferences budget {name}{location}.')
        try:
            if agent_budgets.canonical(suffix, value[name]) != value[name]:
                raise agent_budgets.BudgetError(suffix)
        except agent_budgets.BudgetError:
            raise SetupError(f'Invalid host preferences budget or lifetime {name}{location}.') from None
    return value


def host_preferences_from_setup(value):
    return {
        'schema_version': HOST_PREFS_SCHEMA,
        'wrapper': PROFILE.name,
        'network': value['network'],
        'auth': value['auth'],
        'state_mode': 'isolated' if value['state_dir'] else 'shared',
        'yolo': value['yolo'],
        'worktree': value['worktree'],
        'trust_ca': value['trust_ca'],
        **{name: value[name] for name in BUDGETS},
    }


def load_host_preferences(env=None):
    """Read and validate portable host preferences if present, else return None."""
    env = os.environ if env is None else env
    path = host_preferences_path(env)
    if path is None or not os.path.lexists(path):
        return None
    if path.is_symlink():
        raise SetupError(f'Host preferences must be a regular file, not a symbolic link: {path}')
    resolved = trusted(path, env=env)
    drvfs_admitted = host_verified_drvfs(path, env=env)
    try:
        descriptor = os.open(resolved, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
    except OSError as error:
        raise SetupError(f'Cannot read host preferences {path}: {error.strerror}') from None
    try:
        with os.fdopen(descriptor, 'rb') as handle:
            info = os.fstat(handle.fileno())
            if not stat.S_ISREG(info.st_mode) or info.st_nlink != 1:
                raise SetupError(f'Host preferences must be a regular unlinked file: {path}')
            if not drvfs_admitted and (info.st_uid != os.getuid() or info.st_mode & 0o077):
                raise SetupError(f'Host preferences must be private (mode 0600) and caller-owned: {path}')
            if info.st_size > HOST_PREFS_MAX_BYTES:
                raise SetupError(f'Host preferences exceed {HOST_PREFS_MAX_BYTES} bytes: {path}')
            raw = handle.read(HOST_PREFS_MAX_BYTES + 1)
    except SetupError:
        raise
    except OSError as error:
        raise SetupError(f'Cannot read host preferences {path}: {error.strerror}') from None
    if len(raw) > HOST_PREFS_MAX_BYTES:
        raise SetupError(f'Host preferences exceed {HOST_PREFS_MAX_BYTES} bytes: {path}')
    try:
        data = json.loads(raw.decode('utf-8'), object_pairs_hook=unique_object)
    except (UnicodeDecodeError, json.JSONDecodeError, SetupError) as error:
        raise SetupError(f'Invalid host preferences JSON in {path}: {error}') from None
    data = migrate_obsolete_profile_choices(data, source=str(path))
    return validate_host_preferences(data, path=path)


def save_host_preferences(value, env=None):
    """Atomically write portable non-secret wrapper preferences to <host_root>/<wrapper>/preferences.json."""
    env = os.environ if env is None else env
    path = host_preferences_path(env)
    if path is None:
        return None
    payload = validate_host_preferences(host_preferences_from_setup(value), path=path)
    parent = private(path.parent, create=True, env=env)
    target = parent / 'preferences.json'
    if os.path.lexists(target) and (target.is_symlink() or target.is_dir()):
        raise SetupError(f'Unsafe host preferences path: {target}')
    temporary = parent / ('.preferences.json.' + uuid.uuid4().hex + '.new')
    try:
        descriptor = os.open(temporary, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600)
        with os.fdopen(descriptor, 'w', encoding='utf-8') as handle:
            json.dump(payload, handle, sort_keys=True, indent=2)
            handle.write('\n')
        os.replace(temporary, target)
    except OSError as error:
        if os.path.lexists(temporary):
            try:
                temporary.unlink()
            except OSError:
                pass
        raise SetupError(f'Cannot write host preferences {target}: {error.strerror}') from None
    return target


if __name__ == '__main__':
    # The Windows installer copies these files into its per-user folder
    # (launcher/windows/install.ps1); one NUL-terminated record per file.
    if sys.argv[1:] != ['--manifest']:
        print('usage: python3 -I setup/common.py --manifest', file=sys.stderr)
        sys.exit(2)
    sys.stdout.write(''.join(name + '\0' for name in MANIFEST))
