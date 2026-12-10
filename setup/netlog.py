"""Retain and show the session traffic logs of a project on the host.

The trusted egress proxy writes ``logs/traffic.jsonl`` in the private session
directory. While a session runs, ``netlog/<key>/active/<session>`` names that
directory; at shutdown the launcher moves the log to
``netlog/<key>/<UTC-timestamp>-<session>.jsonl`` and keeps the 10 most recent.
``<key>`` is the project key of the ACL store, so a linked worktree shares the
logs of its main repository. Everything lives under the private egress runtime
directory, outside every session mount.
"""

import argparse
from contextlib import closing
import json
import os
from pathlib import Path
import re
import stat
import sys
import time

sys.path.insert(0, str(Path(__file__).resolve().parent))
from common import PROFILE, SetupError, private  # noqa: E402
from acl import project_key, project_path  # noqa: E402
from toolchains import write_atomic  # noqa: E402

KEEP = 10
POLL = 0.5
RETAINED = re.compile(r'\d{8}T\d{6}Z-session\.[A-Za-z0-9]+\.jsonl')
TOKEN = re.compile(r'session\.[A-Za-z0-9]+')
USAGE = 'usage: --hull-netlog [--follow] [--session <n>] [--json] | help'
NONE = ('no traffic log exists for this project; only mirror and provider sessions record traffic, '
        'offline and unrestricted sessions produce none')


def runtime_dir(env):
    value = env.get(PROFILE.env('NETWORK_RUNTIME_DIR'), '')
    if value:
        return Path(value)
    return Path(env['HOME']) / '.local/state' / PROFILE.state_name


def project_dir(runtime, project, *, create=False):
    root = private(Path(runtime) / 'netlog', create=create)
    return private(root / project_key(project_path(project)), create=create)


def regular(path):
    """A caller-owned regular file with a single link, opened without following links."""
    descriptor = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
    info = os.fstat(descriptor)
    if not stat.S_ISREG(info.st_mode) or info.st_nlink != 1 or info.st_uid != os.getuid():
        os.close(descriptor)
        raise SetupError(f'traffic log {path} must be a caller-owned regular file with a single link.')
    return descriptor


def session_token(session):
    session = Path(session)
    if not TOKEN.fullmatch(session.name):
        raise SetupError(f'not a session directory: {session}')
    return session.name


def activate(runtime, project, session):
    """The private pointer --hull-netlog follows while the session runs."""
    token = session_token(session)
    active = private(project_dir(runtime, project, create=True) / 'active', create=True)
    write_atomic(active / token, str(Path(session).absolute()) + '\n', mode=0o600)


def retain(runtime, project, session):
    """Move the session log into the project's retained logs, keeping the 10 most recent."""
    token = session_token(session)
    directory = project_dir(runtime, project, create=True)
    active = directory / 'active'
    source = Path(session) / 'logs' / 'traffic.jsonl'
    try:
        try:
            descriptor = regular(source)
        except FileNotFoundError:
            return None
        os.close(descriptor)
        target = directory / (time.strftime('%Y%m%dT%H%M%SZ', time.gmtime()) + '-' + token + '.jsonl')
        os.rename(source, target)
        os.chmod(target, 0o600, follow_symlinks=False)
        for old in retained(directory)[KEEP:]:
            old.unlink()
        return target
    finally:
        # A follower may still need to open the retained file when the marker disappears.
        if active.is_dir() and not active.is_symlink():
            (active / token).unlink(missing_ok=True)


def retained(directory):
    """Retained logs, most recent first."""
    return sorted((path for path in directory.iterdir() if RETAINED.fullmatch(path.name) and not path.is_symlink()),
                  key=lambda path: path.name, reverse=True)


def running(runtime, directory):
    """Session directories of running sessions, most recent first; stale pointers are removed."""
    active = directory / 'active'
    if not active.is_dir() or active.is_symlink():
        return []
    found = []
    for pointer in active.iterdir():
        if not TOKEN.fullmatch(pointer.name) or pointer.is_symlink() or not pointer.is_file():
            continue
        session = Path(pointer.read_text().strip())
        if session.parent != Path(runtime).absolute() or session.name != pointer.name or not session.is_dir():
            try:
                pointer.unlink()
            except OSError:
                pass
            continue
        found.append((pointer.stat().st_mtime, session))
    return [session for _, session in sorted(found, key=lambda item: item[0], reverse=True)]


def clean(value):
    return ''.join(char for char in str(value) if char.isprintable())


def readable(line):
    try:
        record = json.loads(line)
        if not isinstance(record, dict):
            raise ValueError
    except ValueError:
        return '(unreadable record)'
    stamp = record.get('time')
    when = time.strftime('%Y-%m-%d %H:%M:%S', time.localtime(stamp)) if isinstance(stamp, (int, float)) else '-'
    kind, outcome = clean(record.get('kind', '-')), clean(record.get('outcome', '-'))
    if kind == 'log':
        return f'{when} log {outcome} ({clean(record.get("reason", ""))})'
    target = clean(record.get('host', '')) + ':' + clean(record.get('port', ''))
    if outcome == 'denied':
        return f'{when} {kind} denied {target} ({clean(record.get("reason", ""))})'
    if kind == 'connect' and outcome == 'allowed':
        return f'{when} connect open {target}'
    parts = [when, kind, outcome]
    if kind != 'connect':
        parts.append(clean(record.get('method', '')))
    parts.append(target + clean(record.get('path', '')))
    if kind != 'connect':
        parts.append(clean(record.get('status', '')))
    parts.append(f'out={clean(record.get("bytes_out", 0))} in={clean(record.get("bytes_in", 0))} '
                 f'{clean(record.get("duration_ms", 0))}ms')
    if kind != 'connect' and record.get('id'):
        parts.append('[' + clean(record['id']) + ']')
    if record.get('reason'):
        parts.append('(' + clean(record['reason']) + ')')
    return ' '.join(parts)


class Reader:
    """Complete lines of a growing log, read from the last position."""

    def __init__(self, raw):
        self.raw = raw
        self.handle = None
        self.pending = b''

    def read(self, path):
        if self.handle is None:
            try:
                descriptor = regular(path)
            except FileNotFoundError:
                return False
            self.handle = os.fdopen(descriptor, 'rb')
        *lines, self.pending = (self.pending + self.handle.read()).split(b'\n')
        for line in lines:
            if line.strip():
                text = line.decode('utf-8', 'replace')
                print(text if self.raw else readable(text), flush=True)
        return True

    def close(self):
        if self.handle is not None:
            self.handle.close()


def show(argv, env):
    parser = argparse.ArgumentParser(prog='--hull-netlog', add_help=False)
    parser.add_argument('--follow', action='store_true')
    parser.add_argument('--session', type=int)
    parser.add_argument('--json', action='store_true')
    try:
        args = parser.parse_args(argv)
    except SystemExit:
        raise SetupError(USAGE) from None
    if args.session is not None and args.session < 1:
        raise SetupError(USAGE)
    runtime = runtime_dir(env)
    directory = runtime / 'netlog' / project_key(project_path(Path.cwd()))
    if not directory.is_dir():
        print(PROFILE.message_prefix + NONE, file=sys.stderr)
        return 1
    directory = project_dir(runtime, Path.cwd())
    session = None
    if args.session is None:
        sessions = running(runtime, directory)
        session = sessions[0] if sessions else None
    if session is not None:
        path = session / 'logs' / 'traffic.jsonl'
    else:
        logs = retained(directory)
        if not logs:
            print(PROFILE.message_prefix + NONE, file=sys.stderr)
            return 1
        index = (args.session or 1) - 1
        if index >= len(logs):
            raise SetupError(f'only {len(logs)} retained traffic log(s) exist for this project.')
        path = logs[index]
    print(PROFILE.message_prefix + ('running session ' + session.name if session else 'retained log ' + path.name),
          file=sys.stderr)
    with closing(Reader(args.json)) as reader:
        if not args.follow or session is None:
            reader.read(path)
            return 0
        try:
            reader.read(path)
            while session.is_dir() and (directory / 'active' / session.name).is_file():
                time.sleep(POLL)
                reader.read(path)
            if not reader.read(path):
                suffix = f'-{session.name}.jsonl'
                archived = next((log for log in retained(directory) if log.name.endswith(suffix)), None)
                if archived is not None:
                    reader.read(archived)
        except KeyboardInterrupt:
            return 130
    print(PROFILE.message_prefix + 'session ended', file=sys.stderr)
    return 0


def launch_command(operation, argv):
    parser = argparse.ArgumentParser(prog='traffic log ' + operation, add_help=False)
    parser.add_argument('--runtime', required=True, type=Path)
    parser.add_argument('--project', required=True, type=Path)
    parser.add_argument('--session', required=True, type=Path)
    args = parser.parse_args(argv)
    (activate if operation == 'activate' else retain)(args.runtime, args.project, args.session)
    return 0


def main(argv, env=None):
    env = os.environ if env is None else env
    if argv and argv[0] in ('activate', 'retain'):
        return launch_command(argv[0], argv[1:])
    if argv and argv[0] == 'show':
        return show(argv[1:], env)
    raise SetupError(USAGE)


if __name__ == '__main__':
    try:
        sys.exit(main(sys.argv[1:]))
    except SetupError as error:
        print(PROFILE.message_prefix + str(error), file=sys.stderr)
        sys.exit(1)
    except OSError as error:
        print(PROFILE.message_prefix + 'traffic log could not be accessed: ' + str(error.strerror), file=sys.stderr)
        sys.exit(1)
