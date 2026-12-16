"""Inspect and safely prune Hull-managed native Linux guest storage.

Manages the four Hull-owned guest storage buckets without touching Podman
images, layers, or builder cache:
  - projects: ${XDG_CACHE_HOME:-~/.cache}/hull/projects/<hash>/<scope>/
  - mirror:   ${XDG_CACHE_HOME:-~/.cache}/hull/mirror/
  - scratch:  ${XDG_STATE_HOME:-~/.local/state}/hull/scratch/session.<token>/
  - netlog:   ${<P>_NETWORK_RUNTIME_DIR:-~/.local/state/<state_name>}/netlog/
"""

import argparse
import json
import os
from pathlib import Path
import re
import stat
import subprocess
import sys
import time

sys.path.insert(0, str(Path(__file__).resolve().parent))
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'network'))
from acl import project_key, project_path  # noqa: E402
from common import PROFILE, SetupError  # noqa: E402
import mirror_cache  # noqa: E402
import netlog  # noqa: E402

SCHEMA = 1
HOST_SHARE_FSTYPES = frozenset(('virtiofs', 'drvfs', '9p', 'vboxsf', 'fuse.osxfs'))
O_NOFOLLOW = getattr(os, 'O_NOFOLLOW', 0)
PROJECT_HASH_RE = re.compile(r'^[0-9a-f]{64}$')
SCOPE_RE = re.compile(r'^(?:shared|isolated-[0-9a-f]{64})$')
OWNER_RE = re.compile(r'^([0-9]+)-([0-9]+)(?:-([0-9]+))?$')
PIDNS_RE = re.compile(r'^pid:\[([0-9]+)\]$')
CACHE_REF_RE = re.compile(r'^([0-9a-f]{64}) (shared|isolated-[0-9a-f]{64})$')
SESSION_PREFIX = 'session.'
OWNERLESS_GRACE_SECONDS = 60
MAX_META_BYTES = 8192
USAGE = 'usage: --hull-cache list [--json] | prune [--project] [--all-projects] [--orphaned] [--mirror] [--scratch] [--netlog] [--all] [--older-than <days>] [--dry-run] [--json] | help'


def _format_bytes(value):
    size = float(max(0, int(value)))
    for unit in ('B', 'KiB', 'MiB', 'GiB', 'TiB'):
        if size < 1024.0 or unit == 'TiB':
            if unit == 'B':
                return f'{int(size)} B'
            return f'{size:.1f} {unit}'
        size /= 1024.0
    return f'{int(value)} B'


def _format_age(timestamp, now):
    if timestamp is None:
        return 'unknown'
    delta = max(0, int(now - timestamp))
    if delta < 60:
        return f'{delta}s ago'
    if delta < 3600:
        return f'{delta // 60}m ago'
    if delta < 86400:
        return f'{delta // 3600}h ago'
    return f'{delta // 86400}d ago'


def _xdg_base(env, var, default_rel):
    raw = env.get(var, '')
    if raw:
        if not raw.startswith('/') or any(char in raw for char in (':', '\n', '\r', '\0')):
            raise SetupError(f'{var} must be an absolute path without forbidden delimiter characters: {raw}')
        return Path(raw.rstrip('/') or '/')
    home = env.get('HOME', '')
    if not home or not home.startswith('/'):
        raise SetupError('HOME must be an absolute path.')
    return Path(home) / default_rel


def _unescape_mountinfo(value):
    return (value.replace('\\040', ' ')
                 .replace('\\011', '\t')
                 .replace('\\012', '\n')
                 .replace('\\134', '\\'))


def _deepest_existing(path):
    current = Path(os.path.abspath(str(path)))
    while not os.path.lexists(current) and current != current.parent:
        current = current.parent
    return current


def _fstype_from_mountinfo(target, mountinfo='/proc/self/mountinfo'):
    resolved = os.path.realpath(str(target))
    best_len = -1
    best_fstype = None
    try:
        text = Path(mountinfo).read_text(encoding='utf-8', errors='replace')
    except OSError:
        return None
    for line in text.splitlines():
        if ' - ' not in line:
            continue
        left, right = line.split(' - ', 1)
        left_parts = left.split(' ')
        right_parts = right.split(' ')
        if len(left_parts) < 5 or not right_parts:
            continue
        mountpoint = _unescape_mountinfo(left_parts[4]).rstrip('/') or '/'
        if resolved == mountpoint or mountpoint == '/' or resolved.startswith(mountpoint + '/'):
            if len(mountpoint) > best_len:
                best_len = len(mountpoint)
                best_fstype = right_parts[0]
    return best_fstype


def _path_fstype(path):
    ancestor = _deepest_existing(path)
    try:
        result = subprocess.run(
            ['findmnt', '--json', '--list', '--target', str(ancestor), '--output', 'FSTYPE'],
            capture_output=True, text=True, timeout=5,
        )
        if result.returncode == 0 and result.stdout:
            data = json.loads(result.stdout)
            filesystems = data.get('filesystems') or []
            if filesystems and isinstance(filesystems[0].get('fstype'), str):
                return filesystems[0]['fstype']
    except (OSError, ValueError, subprocess.SubprocessError):
        pass
    return _fstype_from_mountinfo(ancestor)


def _require_native_guest_path(path, label):
    fstype = _path_fstype(path)
    if fstype in HOST_SHARE_FSTYPES:
        raise SetupError(f'{label} must reside on native Linux guest storage, not host share ({fstype}): {path}')


def _validate_private_dir(path, label):
    st = os.lstat(path)
    if stat.S_ISLNK(st.st_mode):
        raise SetupError(f'{label} must not be a symbolic link: {path}')
    if not stat.S_ISDIR(st.st_mode):
        raise SetupError(f'{label} is not a directory: {path}')
    if st.st_uid != os.getuid():
        raise SetupError(f'{label} must belong to the calling user: {path}')
    if st.st_mode & 0o077:
        mode = stat.S_IMODE(st.st_mode)
        raise SetupError(
            f'{label} must be private: {path} (mode {mode:03o}; chmod 700 or use native Linux storage)'
        )
    if not os.access(path, os.R_OK | os.X_OK):
        raise SetupError(f'{label} is not accessible: {path}')


def _validate_existing_chain(base, parts, label, *, require_native=True):
    if os.path.lexists(base):
        st = os.lstat(base)
        if stat.S_ISLNK(st.st_mode):
            raise SetupError(f'{label} base must not be a symbolic link: {base}')
        if not stat.S_ISDIR(st.st_mode):
            raise SetupError(f'{label} base is not a directory: {base}')
    current = Path(base)
    deepest = current
    for part in parts:
        current = current / part
        if os.path.lexists(current):
            _validate_private_dir(current, label)
            deepest = current
        else:
            break
    if require_native:
        _require_native_guest_path(deepest, label)
    return Path(base).joinpath(*parts)


def _read_private_small_file(path, limit=MAX_META_BYTES):
    try:
        fd = os.open(path, os.O_RDONLY | O_NOFOLLOW | os.O_NONBLOCK)
    except OSError:
        return None
    try:
        info = os.fstat(fd)
        if not stat.S_ISREG(info.st_mode) or info.st_uid != os.getuid() or info.st_size > limit:
            return None
        with os.fdopen(fd, 'rb') as handle:
            fd = -1
            raw = handle.read(limit + 1)
        if len(raw) > limit:
            return None
        return raw.decode('utf-8')
    except (OSError, UnicodeDecodeError):
        return None
    finally:
        if fd >= 0:
            os.close(fd)


def _dir_usage_fd(dir_fd, seen_inodes):
    total = 0
    files = 0
    try:
        names = os.listdir(dir_fd)
    except OSError:
        return 0, 0
    for name in names:
        try:
            st = os.lstat(name, dir_fd=dir_fd)
        except OSError:
            continue
        mode = st.st_mode
        if stat.S_ISLNK(mode):
            files += 1
            continue
        if stat.S_ISDIR(mode):
            try:
                child_fd = os.open(name, os.O_RDONLY | os.O_DIRECTORY | O_NOFOLLOW, dir_fd=dir_fd)
            except OSError:
                continue
            try:
                sub_bytes, sub_files = _dir_usage_fd(child_fd, seen_inodes)
                total += sub_bytes
                files += sub_files
            finally:
                os.close(child_fd)
            continue
        if stat.S_ISREG(mode):
            key = (st.st_dev, st.st_ino)
            if key not in seen_inodes:
                seen_inodes.add(key)
                total += st.st_size
            files += 1
    return total, files


def _path_usage(path):
    try:
        fd = os.open(path, os.O_RDONLY | os.O_DIRECTORY | O_NOFOLLOW)
    except OSError:
        return 0, 0
    try:
        return _dir_usage_fd(fd, set())
    finally:
        os.close(fd)


def _safe_rmtree_fd(parent_fd, name):
    try:
        st = os.lstat(name, dir_fd=parent_fd)
    except FileNotFoundError:
        return
    if not stat.S_ISDIR(st.st_mode):
        try:
            os.unlink(name, dir_fd=parent_fd)
        except FileNotFoundError:
            pass
        return
    try:
        child_fd = os.open(name, os.O_RDONLY | os.O_DIRECTORY | O_NOFOLLOW, dir_fd=parent_fd)
    except FileNotFoundError:
        return
    try:
        info = os.fstat(child_fd)
        if (info.st_mode & 0o700) != 0o700:
            os.fchmod(child_fd, stat.S_IMODE(info.st_mode) | 0o700)
        for entry in os.listdir(child_fd):
            _safe_rmtree_fd(child_fd, entry)
    finally:
        os.close(child_fd)
    try:
        os.rmdir(name, dir_fd=parent_fd)
    except FileNotFoundError:
        pass


def _safe_rmtree_path(path):
    parent_fd = os.open(path.parent, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
    try:
        _safe_rmtree_fd(parent_fd, path.name)
    finally:
        os.close(parent_fd)


def _proc_pidns(pid_str='self', proc='/proc'):
    try:
        target = os.readlink(f'{proc}/{pid_str}/ns/pid')
    except OSError:
        return ''
    match = PIDNS_RE.match(target)
    return match.group(1) if match else ''


def _launcher_identity(pid, proc='/proc'):
    try:
        raw = Path(f'{proc}/{pid}/stat').read_text(encoding='utf-8', errors='replace')
    except OSError:
        return ''
    pos = raw.rfind(')')
    if pos < 0:
        return ''
    fields = raw[pos + 1:].split()
    if len(fields) <= 19 or not fields[19].isdigit():
        return ''
    start = fields[19]
    pidns = _proc_pidns(str(pid), proc=proc)
    return f'{pid}-{start}-{pidns}' if pidns else f'{pid}-{start}'


def _parse_cache_ref(session_dir):
    raw = _read_private_small_file(session_dir / 'cache-ref', limit=256)
    if raw is None:
        return None
    line = raw.strip()
    match = CACHE_REF_RE.fullmatch(line)
    if not match:
        return None
    return (match.group(1), match.group(2))


def _classify_scratch_session(entry_path, self_ns, now, proc='/proc'):
    owner_path = entry_path / 'owner'
    if os.path.lexists(owner_path):
        if os.path.islink(owner_path):
            return 'live', None
        raw = _read_private_small_file(owner_path, limit=128)
        if raw is None:
            return 'live', None
        owner = raw.strip()
        match = OWNER_RE.fullmatch(owner)
        if not match:
            return 'live', owner
        owner_pid = match.group(1)
        owner_ns = match.group(3) or ''
        if owner_ns and self_ns and owner_ns != self_ns:
            return 'foreign', owner
        live = _launcher_identity(owner_pid, proc=proc)
        if owner_ns:
            if live == owner:
                return 'live', owner
        else:
            if live == owner or live.startswith(owner + '-'):
                return 'live', owner
        return 'orphaned', owner
    try:
        mtime = os.lstat(entry_path).st_mtime
    except OSError:
        return 'live', None
    if now - mtime <= OWNERLESS_GRACE_SECONDS:
        return 'live', None
    return 'orphaned', None


def _inspect_scratch(scratch_root, *, now, proc='/proc'):
    exists = os.path.isdir(scratch_root) and not os.path.islink(scratch_root)
    result = {
        'exists': exists,
        'path': str(scratch_root),
        'sessions': [],
        'live_count': 0,
        'live_bytes': 0,
        'orphaned_count': 0,
        'orphaned_bytes': 0,
        'foreign_count': 0,
        'foreign_bytes': 0,
        'total_bytes': 0,
    }
    active_refs = set()
    if not exists:
        return result, active_refs
    self_ns = _proc_pidns('self', proc=proc)
    try:
        entries = sorted(os.scandir(scratch_root), key=lambda item: item.name)
    except OSError:
        return result, active_refs
    for entry in entries:
        if not entry.name.startswith(SESSION_PREFIX):
            continue
        if entry.is_symlink() or not entry.is_dir(follow_symlinks=False):
            continue
        entry_path = Path(entry.path)
        status, owner = _classify_scratch_session(entry_path, self_ns, now, proc=proc)
        size, file_count = _path_usage(entry_path)
        cache_ref = _parse_cache_ref(entry_path)
        if status in ('live', 'foreign') and cache_ref is not None:
            active_refs.add(cache_ref)
        result['sessions'].append({
            'name': entry.name,
            'status': status,
            'owner': owner,
            'cache_ref': list(cache_ref) if cache_ref is not None else None,
            'bytes': size,
            'files': file_count,
        })
        result[f'{status}_count'] += 1
        result[f'{status}_bytes'] += size
        result['total_bytes'] += size
    return result, active_refs


def _read_project_meta(project_dir):
    raw = _read_private_small_file(project_dir / '.project', limit=MAX_META_BYTES)
    if raw is None:
        return None, None
    lines = raw.splitlines()
    if len(lines) < 2:
        return None, None
    ts_raw, path_raw = lines[0].strip(), lines[1]
    if not ts_raw.isdigit():
        return None, None
    if not path_raw.startswith('/') or any(char in path_raw for char in ('\0', '\r', '\n')):
        return None, None
    return int(ts_raw), path_raw


def _inspect_projects(projects_root, *, current_key, active_refs):
    exists = os.path.isdir(projects_root) and not os.path.islink(projects_root)
    result = {
        'exists': exists,
        'path': str(projects_root),
        'count': 0,
        'active_count': 0,
        'orphaned_count': 0,
        'total_bytes': 0,
        'entries': [],
    }
    if not exists:
        return result
    try:
        candidates = sorted(os.scandir(projects_root), key=lambda item: item.name)
    except OSError:
        return result
    for candidate in candidates:
        if candidate.is_symlink() or not candidate.is_dir(follow_symlinks=False):
            continue
        if not PROJECT_HASH_RE.fullmatch(candidate.name):
            continue
        proj_dir = Path(candidate.path)
        recorded_at, recorded_path = _read_project_meta(proj_dir)
        try:
            fallback_mtime = os.lstat(proj_dir).st_mtime
        except OSError:
            fallback_mtime = 0.0
        scopes = []
        proj_bytes = 0
        proj_files = 0
        max_mtime = fallback_mtime
        try:
            children = sorted(os.scandir(proj_dir), key=lambda item: item.name)
        except OSError:
            children = []
        for child in children:
            if child.name == '.project':
                continue
            if child.is_symlink() or not child.is_dir(follow_symlinks=False):
                continue
            if not SCOPE_RE.fullmatch(child.name):
                continue
            child_path = Path(child.path)
            size, file_count = _path_usage(child_path)
            try:
                child_mtime = os.lstat(child_path).st_mtime
            except OSError:
                child_mtime = 0.0
            if child_mtime > max_mtime:
                max_mtime = child_mtime
            is_active = (candidate.name, child.name) in active_refs
            scopes.append({
                'name': child.name,
                'bytes': size,
                'files': file_count,
                'active': is_active,
            })
            proj_bytes += size
            proj_files += file_count
        last_used = float(recorded_at) if (recorded_at is not None and recorded_at > 0) else max_mtime
        is_current = (current_key is not None and candidate.name == current_key)
        is_active = any(scope['active'] for scope in scopes)
        is_orphaned = (recorded_path is not None and not is_active and not os.path.exists(recorded_path))
        result['entries'].append({
            'key': candidate.name,
            'path': recorded_path,
            'last_used': int(last_used) if last_used > 0 else None,
            'bytes': proj_bytes,
            'files': proj_files,
            'current': is_current,
            'active': is_active,
            'orphaned': is_orphaned,
            'scopes': scopes,
        })
        result['count'] += 1
        if is_active:
            result['active_count'] += 1
        if is_orphaned:
            result['orphaned_count'] += 1
        result['total_bytes'] += proj_bytes
    result['entries'].sort(key=lambda item: (-item['bytes'], item['key']))
    return result


def _inspect_netlog(netlog_root):
    exists = os.path.isdir(netlog_root) and not os.path.islink(netlog_root)
    result = {
        'exists': exists,
        'path': str(netlog_root),
        'project_count': 0,
        'retained_count': 0,
        'retained_bytes': 0,
        'active_count': 0,
        'total_bytes': 0,
        'projects': [],
    }
    if not exists:
        return result
    try:
        entries = sorted(os.scandir(netlog_root), key=lambda item: item.name)
    except OSError:
        return result
    for entry in entries:
        if entry.is_symlink() or not entry.is_dir(follow_symlinks=False):
            continue
        if not PROJECT_HASH_RE.fullmatch(entry.name):
            continue
        proj_dir = Path(entry.path)
        retained_count = 0
        retained_bytes = 0
        active_count = 0
        try:
            items = list(os.scandir(proj_dir))
        except OSError:
            items = []
        for item in items:
            if item.is_symlink():
                continue
            if item.name == 'active' and item.is_dir(follow_symlinks=False):
                try:
                    for ptr in os.scandir(item.path):
                        if (not ptr.is_symlink() and ptr.is_file(follow_symlinks=False)
                                and netlog.TOKEN.fullmatch(ptr.name)):
                            active_count += 1
                except OSError:
                    pass
                continue
            if netlog.RETAINED.fullmatch(item.name) and item.is_file(follow_symlinks=False):
                try:
                    size = os.lstat(item.path).st_size
                except OSError:
                    continue
                retained_count += 1
                retained_bytes += size
        if retained_count or active_count:
            result['projects'].append({
                'key': entry.name,
                'retained_count': retained_count,
                'retained_bytes': retained_bytes,
                'active_count': active_count,
            })
            result['project_count'] += 1
            result['retained_count'] += retained_count
            result['retained_bytes'] += retained_bytes
            result['active_count'] += active_count
    result['total_bytes'] = result['retained_bytes']
    return result


def _resolve_roots(env):
    cache_base = _xdg_base(env, 'XDG_CACHE_HOME', '.cache')
    state_base = _xdg_base(env, 'XDG_STATE_HOME', '.local/state')
    projects_root = _validate_existing_chain(cache_base, ('hull', 'projects'), 'guest cache directory',
                                             require_native=True)
    mirror_root = _validate_existing_chain(cache_base, ('hull', 'mirror'), 'trusted mirror cache directory',
                                           require_native=True)
    scratch_root = _validate_existing_chain(state_base, ('hull', 'scratch'), 'guest scratch directory',
                                            require_native=True)
    runtime = netlog.runtime_dir(env)
    netlog_root = runtime / 'netlog'
    if os.path.lexists(runtime):
        st = os.lstat(runtime)
        if stat.S_ISLNK(st.st_mode):
            raise SetupError(f'egress runtime directory must not be a symbolic link: {runtime}')
        if not stat.S_ISDIR(st.st_mode):
            raise SetupError(f'egress runtime directory is not a directory: {runtime}')
    if os.path.lexists(netlog_root):
        _validate_private_dir(netlog_root, 'traffic log directory')
    return {
        'projects': projects_root,
        'mirror': mirror_root,
        'scratch': scratch_root,
        'netlog': netlog_root,
    }


def _current_project_key(cwd=None):
    try:
        target = Path.cwd() if cwd is None else Path(cwd)
        return project_key(project_path(target))
    except (OSError, SetupError):
        return None


def inspect_storage(env, *, cwd=None, now=None, proc='/proc'):
    now = time.time() if now is None else float(now)
    roots = _resolve_roots(env)
    current_key = _current_project_key(cwd)
    scratch_info, active_refs = _inspect_scratch(roots['scratch'], now=now, proc=proc)
    projects_info = _inspect_projects(roots['projects'], current_key=current_key, active_refs=active_refs)
    mirror_raw = mirror_cache.Cache(roots['mirror']).inspect(now=now)
    mirror_info = {'path': str(roots['mirror']), **mirror_raw}
    netlog_info = _inspect_netlog(roots['netlog'])
    total_bytes = (projects_info['total_bytes'] + mirror_info['total_bytes']
                   + scratch_info['total_bytes'] + netlog_info['total_bytes'])
    return {
        'schema': SCHEMA,
        'generated_at': int(now),
        'current_project_key': current_key,
        'buckets': {
            'projects': projects_info,
            'mirror': mirror_info,
            'scratch': scratch_info,
            'netlog': netlog_info,
        },
        'total_bytes': total_bytes,
    }, active_refs, roots


def _print_list(report, now):
    buckets = report['buckets']
    projects = buckets['projects']
    mirror = buckets['mirror']
    scratch = buckets['scratch']
    logs = buckets['netlog']
    print('Hull guest storage usage:')
    print(f"  projects: {_format_bytes(projects['total_bytes'])} "
          f"({projects['count']} project(s), {projects['active_count']} active, "
          f"{projects['orphaned_count']} orphaned) [{projects['path']}]")
    for entry in projects['entries']:
        flags = []
        if entry['current']:
            flags.append('current')
        if entry['active']:
            flags.append('active')
        if entry['orphaned']:
            flags.append('orphaned')
        flag_text = (' [' + ', '.join(flags) + ']') if flags else ''
        display_path = entry['path'] if entry['path'] is not None else '(unknown)'
        age = _format_age(entry['last_used'], now)
        print(f"    {entry['key'][:12]}  {_format_bytes(entry['bytes']):>10}  {age:>10}  "
              f"{len(entry['scopes'])} scope(s)  {display_path}{flag_text}")
    print(f"  mirror:   {_format_bytes(mirror['total_bytes'])} "
          f"({mirror['live_count']} live, {mirror['expired_count']} expired/corrupt, "
          f"{mirror['partial_count']} partial; cap {_format_bytes(mirror['capacity_bytes'])} / "
          f"{mirror['entry_limit']} entries / {mirror['ttl_seconds'] // 86400}d TTL) [{mirror['path']}]")
    print(f"  scratch:  {_format_bytes(scratch['total_bytes'])} "
          f"({scratch['live_count']} live, {scratch['orphaned_count']} orphaned, "
          f"{scratch['foreign_count']} foreign) [{scratch['path']}]")
    print(f"  netlog:   {_format_bytes(logs['total_bytes'])} "
          f"({logs['retained_count']} retained log(s) across {logs['project_count']} project(s), "
          f"{logs['active_count']} active) [{logs['path']}]")
    print(f"Total: {_format_bytes(report['total_bytes'])}")


def _parse_positive_days(raw):
    if not re.fullmatch(r'[0-9]+', str(raw)):
        raise SetupError('--older-than requires a positive integer number of days.')
    value = int(raw)
    if value <= 0:
        raise SetupError('--older-than requires a positive integer number of days (>= 1).')
    return value


class _Parser(argparse.ArgumentParser):
    def error(self, message):
        raise SetupError(USAGE)


def _parse_list_args(argv):
    parser = _Parser(prog='--hull-cache list', add_help=False)
    parser.add_argument('--json', action='store_true')
    return parser.parse_args(argv)


def _parse_prune_args(argv):
    parser = _Parser(prog='--hull-cache prune', add_help=False)
    parser.add_argument('--project', action='store_true')
    parser.add_argument('--all-projects', action='store_true')
    parser.add_argument('--orphaned', action='store_true')
    parser.add_argument('--mirror', action='store_true')
    parser.add_argument('--scratch', action='store_true')
    parser.add_argument('--netlog', action='store_true')
    parser.add_argument('--all', action='store_true')
    parser.add_argument('--older-than', default=None)
    parser.add_argument('--dry-run', action='store_true')
    parser.add_argument('--json', action='store_true')
    args = parser.parse_args(argv)
    days = _parse_positive_days(args.older_than) if args.older_than is not None else None
    has_target = any((args.project, args.all_projects, args.orphaned,
                      args.mirror, args.scratch, args.netlog, args.all))
    if not has_target and days is None:
        raise SetupError(USAGE)
    if args.all and any((args.project, args.all_projects, args.orphaned)):
        raise SetupError('--all already selects every project cache and cannot be combined with '
                         '--project, --all-projects, or --orphaned.')
    if not has_target and days is not None:
        args.all_projects = True
    if args.all:
        args.all_projects = True
        args.mirror = True
        args.scratch = True
        args.netlog = True
    args.older_than_days = days
    return args


def _prune_projects(projects_root, projects_info, active_refs, *, select_all, select_current,
                    select_orphaned, cutoff, dry_run):
    summary = {
        'removed_scopes': 0,
        'removed_projects': 0,
        'reclaimed_bytes': 0,
        'skipped_active': [],
        'entries': [],
    }
    if not projects_info['exists'] or not (select_all or select_current or select_orphaned):
        return summary
    for entry in projects_info['entries']:
        matched = (
            select_all
            or (select_current and entry['current'])
            or (select_orphaned and entry['orphaned'])
        )
        if not matched:
            continue
        if cutoff is not None:
            if entry['last_used'] is None or entry['last_used'] >= cutoff:
                continue
        proj_dir = projects_root / entry['key']
        removed_scopes = []
        skipped_scopes = []
        reclaimed = 0
        for scope in entry['scopes']:
            if (entry['key'], scope['name']) in active_refs:
                skipped_scopes.append(scope['name'])
                summary['skipped_active'].append({
                    'bucket': 'projects',
                    'key': entry['key'],
                    'scope': scope['name'],
                    'path': entry['path'],
                    'reason': 'active-session',
                })
                continue
            if not dry_run:
                _safe_rmtree_path(proj_dir / scope['name'])
            removed_scopes.append(scope['name'])
            reclaimed += scope['bytes']
            summary['removed_scopes'] += 1
        # Remove empty project directory and its .project metadata only when no scope stays active.
        removed_project = False
        if not skipped_scopes:
            removed_project = True
            if not dry_run:
                meta = proj_dir / '.project'
                if os.path.lexists(meta) and not os.path.isdir(meta):
                    try:
                        os.unlink(meta)
                    except OSError:
                        pass
                try:
                    if not os.listdir(proj_dir):
                        os.rmdir(proj_dir)
                except OSError:
                    removed_project = False
            if removed_project:
                summary['removed_projects'] += 1
        if removed_scopes or removed_project:
            summary['reclaimed_bytes'] += reclaimed
            summary['entries'].append({
                'key': entry['key'],
                'path': entry['path'],
                'scopes': removed_scopes,
                'removed_project': removed_project,
                'bytes': reclaimed,
            })
    return summary


def _prune_scratch(scratch_root, scratch_info, *, dry_run):
    summary = {
        'removed_count': 0,
        'reclaimed_bytes': 0,
        'skipped_active': [],
        'entries': [],
    }
    if not scratch_info['exists']:
        return summary
    for session in scratch_info['sessions']:
        if session['status'] != 'orphaned':
            summary['skipped_active'].append({
                'bucket': 'scratch',
                'name': session['name'],
                'reason': 'foreign-pid-namespace' if session['status'] == 'foreign' else 'active-session',
            })
            continue
        if not dry_run:
            _safe_rmtree_path(scratch_root / session['name'])
        summary['removed_count'] += 1
        summary['reclaimed_bytes'] += session['bytes']
        summary['entries'].append({'name': session['name'], 'bytes': session['bytes']})
    return summary


def _prune_netlog(netlog_root, netlog_info, *, current_key, scope_to_project, cutoff, dry_run):
    summary = {
        'removed_count': 0,
        'reclaimed_bytes': 0,
        'preserved_active': netlog_info['active_count'],
    }
    if not netlog_info['exists']:
        return summary
    for proj in netlog_info['projects']:
        if scope_to_project and proj['key'] != current_key:
            continue
        proj_dir = netlog_root / proj['key']
        try:
            items = sorted(os.scandir(proj_dir), key=lambda item: item.name)
        except OSError:
            continue
        for item in items:
            if item.is_symlink() or not item.is_file(follow_symlinks=False):
                continue
            if not netlog.RETAINED.fullmatch(item.name):
                continue
            try:
                st = os.lstat(item.path)
            except OSError:
                continue
            if cutoff is not None and st.st_mtime >= cutoff:
                continue
            if not dry_run:
                try:
                    os.unlink(item.path)
                except FileNotFoundError:
                    continue
            summary['removed_count'] += 1
            summary['reclaimed_bytes'] += st.st_size
        if not dry_run:
            try:
                if not os.listdir(proj_dir):
                    os.rmdir(proj_dir)
            except OSError:
                pass
    return summary


def _print_prune(summary):
    prefix = 'Dry run (no files removed):' if summary['dry_run'] else 'Pruned Hull guest storage:'
    print(prefix)
    buckets = summary['buckets']
    if 'projects' in buckets:
        p = buckets['projects']
        print(f"  projects: {p['removed_scopes']} scope(s), {p['removed_projects']} project(s), "
              f"{_format_bytes(p['reclaimed_bytes'])}")
        for item in p['entries']:
            display = item['path'] if item['path'] is not None else '(unknown)'
            print(f"    {item['key'][:12]}  {_format_bytes(item['bytes']):>10}  {display}")
    if 'mirror' in buckets:
        m = buckets['mirror']
        extra = f", {m['skipped_locked']} locked partial(s) skipped" if m['skipped_locked'] else ''
        print(f"  mirror:   {m['removed_count']} entry(s), {_format_bytes(m['removed_bytes'])}{extra}")
    if 'scratch' in buckets:
        s = buckets['scratch']
        print(f"  scratch:  {s['removed_count']} orphaned session(s), {_format_bytes(s['reclaimed_bytes'])}")
    if 'netlog' in buckets:
        n = buckets['netlog']
        extra = f" ({n['preserved_active']} active preserved)" if n['preserved_active'] else ''
        print(f"  netlog:   {n['removed_count']} retained log(s), {_format_bytes(n['reclaimed_bytes'])}{extra}")
    for skipped in summary['skipped_active']:
        if skipped['bucket'] == 'projects':
            display = skipped.get('path') or skipped['key'][:12]
            print(f"  skipped (active session): project {skipped['key'][:12]} ({skipped['scope']}) {display}")
        else:
            print(f"  skipped ({skipped['reason']}): scratch {skipped['name']}")
    verb = 'Would reclaim' if summary['dry_run'] else 'Reclaimed'
    print(f"{verb}: {_format_bytes(summary['reclaimed_bytes'])}")


def cmd_list(argv, env, *, cwd=None, now=None, proc='/proc'):
    args = _parse_list_args(argv)
    now = time.time() if now is None else float(now)
    report, _, _ = inspect_storage(env, cwd=cwd, now=now, proc=proc)
    if args.json:
        print(json.dumps(report, separators=(',', ':')))
    else:
        _print_list(report, now)
    return 0


def cmd_prune(argv, env, *, cwd=None, now=None, proc='/proc', lock_timeout=2.0):
    args = _parse_prune_args(argv)
    now = time.time() if now is None else float(now)
    cutoff = None if args.older_than_days is None else now - args.older_than_days * 86400
    report, active_refs, roots = inspect_storage(env, cwd=cwd, now=now, proc=proc)
    if args.project and report['current_project_key'] is None:
        raise SetupError('cannot identify the current project directory for --project.')
    result_buckets = {}
    skipped_active = []
    reclaimed_bytes = 0
    if args.all_projects or args.project or args.orphaned:
        p = _prune_projects(
            roots['projects'], report['buckets']['projects'], active_refs,
            select_all=args.all_projects, select_current=args.project,
            select_orphaned=args.orphaned, cutoff=cutoff, dry_run=args.dry_run,
        )
        result_buckets['projects'] = p
        skipped_active.extend(p['skipped_active'])
        reclaimed_bytes += p['reclaimed_bytes']
    if args.mirror:
        older_sec = None if args.older_than_days is None else args.older_than_days * 86400
        try:
            m = mirror_cache.Cache(roots['mirror']).prune(
                older_than_seconds=older_sec, dry_run=args.dry_run, now=now, lock_timeout=lock_timeout,
            )
        except BlockingIOError as error:
            raise SetupError(str(error)) from None
        result_buckets['mirror'] = m
        reclaimed_bytes += m['removed_bytes']
    if args.scratch:
        s = _prune_scratch(roots['scratch'], report['buckets']['scratch'], dry_run=args.dry_run)
        result_buckets['scratch'] = s
        skipped_active.extend(s['skipped_active'])
        reclaimed_bytes += s['reclaimed_bytes']
    if args.netlog:
        scope_to_project = bool(args.project and not args.all_projects)
        n = _prune_netlog(
            roots['netlog'], report['buckets']['netlog'],
            current_key=report['current_project_key'],
            scope_to_project=scope_to_project,
            cutoff=cutoff, dry_run=args.dry_run,
        )
        result_buckets['netlog'] = n
        reclaimed_bytes += n['reclaimed_bytes']
    summary = {
        'schema': SCHEMA,
        'dry_run': bool(args.dry_run),
        'reclaimed_bytes': reclaimed_bytes,
        'skipped_active': skipped_active,
        'buckets': result_buckets,
    }
    if args.json:
        print(json.dumps(summary, separators=(',', ':')))
    else:
        _print_prune(summary)
    return 0


def main(argv, env=None, *, cwd=None, now=None, proc='/proc'):
    env = os.environ if env is None else env
    if not argv:
        raise SetupError(USAGE)
    subcommand, *rest = argv
    if subcommand == 'list':
        return cmd_list(rest, env, cwd=cwd, now=now, proc=proc)
    if subcommand == 'prune':
        return cmd_prune(rest, env, cwd=cwd, now=now, proc=proc)
    raise SetupError(USAGE)


if __name__ == '__main__':
    try:
        sys.exit(main(sys.argv[1:]))
    except SetupError as error:
        print(PROFILE.message_prefix + str(error), file=sys.stderr)
        sys.exit(1)
    except OSError as error:
        print(PROFILE.message_prefix + 'guest cache could not be accessed: ' + str(error.strerror or error),
              file=sys.stderr)
        sys.exit(1)
