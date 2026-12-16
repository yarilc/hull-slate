"""Bounded multi-process disk cache for complete dependency mirror objects."""

from contextlib import contextmanager
import fcntl
import hashlib
import json
import os
from pathlib import Path
import secrets
import stat
import time

SCHEMA_VERSION = 1
MAX_HEADER_BYTES = 16 * 1024
PERSISTENT_CAPACITY = 2 << 30
PERSISTENT_OBJECT_LIMIT = 128 << 20
PERSISTENT_ENTRIES = 4096
PERSISTENT_TTL = 7 * 86400
EPHEMERAL_CAPACITY = 128 << 20
EPHEMERAL_OBJECT_LIMIT = 32 << 20
EPHEMERAL_ENTRIES = 256
EPHEMERAL_TTL = 300
ALLOWED_HEADERS = frozenset((
    'cache-control', 'content-encoding', 'content-range', 'content-type',
    'etag', 'last-modified', 'accept-ranges',
))
O_NOFOLLOW = getattr(os, 'O_NOFOLLOW', 0)


def _key_list(key):
    if not isinstance(key, (tuple, list)) or not key or not all(isinstance(part, str) for part in key):
        raise ValueError('invalid cache key')
    return list(key)


def _key_id(key_list):
    encoded = json.dumps([SCHEMA_VERSION, *key_list], separators=(',', ':')).encode('utf-8')
    return hashlib.sha256(encoded).hexdigest()


def _ascii_printable(value):
    return isinstance(value, str) and all(32 <= ord(char) < 127 for char in value)


def _clean_headers(headers):
    if not isinstance(headers, dict):
        return None
    cleaned = {}
    for name, value in headers.items():
        if not isinstance(name, str):
            continue
        lower = name.lower()
        if lower in ALLOWED_HEADERS and _ascii_printable(value):
            cleaned[lower] = value
    return cleaned


def _safe_unlink(path):
    try:
        os.unlink(path)
    except OSError:
        pass


def _ensure_private_dir(path):
    if path.is_symlink():
        raise OSError('refusing symlink cache directory')
    path.mkdir(mode=0o700, exist_ok=True)
    info = os.lstat(path)
    if not stat.S_ISDIR(info.st_mode):
        raise OSError('cache path is not a directory')


def _read_header(fd):
    raw = os.pread(fd, MAX_HEADER_BYTES + 1, 0)
    newline = raw.find(b'\n')
    if newline < 0 or newline >= MAX_HEADER_BYTES:
        return None
    try:
        header = json.loads(raw[:newline].decode('utf-8'))
    except (UnicodeDecodeError, ValueError):
        return None
    if not isinstance(header, dict) or header.get('schema') != SCHEMA_VERSION:
        return None
    key = header.get('key')
    if not isinstance(key, list) or not key or not all(isinstance(part, str) for part in key):
        return None
    if header.get('status') != 200:
        return None
    headers = header.get('headers')
    if (not isinstance(headers, dict)
            or any(name not in ALLOWED_HEADERS or not _ascii_printable(value) for name, value in headers.items())):
        return None
    content_length = header.get('content_length')
    if type(content_length) is not int or content_length < 0:
        return None
    expires_at = header.get('expires_at')
    if isinstance(expires_at, bool) or not isinstance(expires_at, (int, float)):
        return None
    return header, newline + 1


class _BodyWriter:
    def __init__(self, handle, limit):
        self._handle = handle
        self._limit = limit
        self.written = 0
        self.overflow = False

    def write(self, data):
        length = len(data)
        if self.overflow or self.written + length > self._limit:
            self.overflow = True
            return 0
        self._handle.write(data)
        self.written += length
        return length


class Cache:
    def __init__(self, directory, *, capacity=PERSISTENT_CAPACITY, object_limit=PERSISTENT_OBJECT_LIMIT,
                 entries=PERSISTENT_ENTRIES, ttl=PERSISTENT_TTL, read_only=False):
        self.directory = Path(directory)
        self.capacity = capacity
        self.object_limit = object_limit
        self.entry_limit = entries
        self.ttl = ttl
        self.read_only = bool(read_only)
        self.pending = set()

    def _entry_path(self, key_id):
        return self.directory / 'entries' / key_id[:2] / f'{key_id}.obj'

    def _max_horizon(self):
        return max(self.ttl, PERSISTENT_TTL) + 3600

    def _touch_atime_mtime(self, fd, path):
        if self.read_only:
            return
        now_ns = time.time_ns()
        try:
            os.utime(fd, ns=(now_ns, now_ns))
        except OSError:
            try:
                os.utime(path, ns=(now_ns, now_ns))
            except OSError:
                pass

    @contextmanager
    def read(self, key):
        try:
            key_list = _key_list(key)
        except ValueError:
            yield None
            return
        key_id = _key_id(key_list)
        path = self._entry_path(key_id)
        try:
            fd = os.open(path, os.O_RDONLY | O_NOFOLLOW)
        except OSError:
            yield None
            return
        handle = None
        try:
            info = os.fstat(fd)
            if not stat.S_ISREG(info.st_mode) or info.st_uid != os.getuid():
                os.close(fd)
                fd = -1
                if not self.read_only:
                    _safe_unlink(path)
                yield None
                return
            parsed = _read_header(fd)
            now = time.time()
            if parsed is None:
                os.close(fd)
                fd = -1
                if not self.read_only:
                    _safe_unlink(path)
                yield None
                return
            header, body_offset = parsed
            valid = (header['key'] == key_list
                     and info.st_size == body_offset + header['content_length']
                     and now < header['expires_at'] <= now + self._max_horizon())
            if not valid:
                os.close(fd)
                fd = -1
                if not self.read_only:
                    _safe_unlink(path)
                yield None
                return
            self._touch_atime_mtime(fd, path)
            os.lseek(fd, body_offset, os.SEEK_SET)
            handle = os.fdopen(fd, 'rb')
            fd = -1
            response = (header['status'], header['headers'], header['content_length'], False)
            yield response, handle
        finally:
            if handle is not None:
                handle.close()
            elif fd >= 0:
                os.close(fd)

    @contextmanager
    def write(self, key, response, *, ttl=None):
        if self.read_only:
            yield None
            return
        try:
            key_list = _key_list(key)
        except ValueError:
            yield None
            return
        status, headers, size, chunked = response
        effective_ttl = self.ttl if ttl is None else min(ttl, self.ttl)
        if (status != 200 or chunked or type(size) is not int or size < 0
                or size > min(self.object_limit, self.capacity)
                or self.entry_limit <= 0 or effective_ttl <= 0):
            yield None
            return
        cleaned = _clean_headers(headers)
        if cleaned is None:
            yield None
            return
        key_id = _key_id(key_list)
        if key_id in self.pending:
            yield None
            return
        header_bytes = (json.dumps({
            'schema': SCHEMA_VERSION,
            'key': key_list,
            'status': 200,
            'headers': cleaned,
            'content_length': size,
            'expires_at': time.time() + effective_ttl,
        }, separators=(',', ':')) + '\n').encode('utf-8')
        if len(header_bytes) > MAX_HEADER_BYTES:
            yield None
            return
        entries_dir = self.directory / 'entries'
        shard_dir = entries_dir / key_id[:2]
        final = shard_dir / f'{key_id}.obj'
        try:
            _ensure_private_dir(self.directory)
            _ensure_private_dir(entries_dir)
            _ensure_private_dir(shard_dir)
        except OSError:
            yield None
            return
        self.pending.add(key_id)
        partial = None
        handle = None
        published = False
        try:
            fd = -1
            for _ in range(8):
                candidate = shard_dir / f'.partial-{os.getpid()}-{secrets.token_hex(8)}'
                try:
                    fd = os.open(candidate, os.O_CREAT | os.O_EXCL | os.O_RDWR | O_NOFOLLOW, 0o600)
                    partial = candidate
                    break
                except FileExistsError:
                    continue
            if fd < 0:
                yield None
                return
            try:
                fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
            except OSError:
                os.close(fd)
                _safe_unlink(partial)
                partial = None
                yield None
                return
            handle = os.fdopen(fd, 'wb')
            handle.write(header_bytes)
            writer = _BodyWriter(handle, size)
            yield writer
            if not writer.overflow and writer.written == size:
                handle.flush()
                if os.fstat(handle.fileno()).st_size == len(header_bytes) + size:
                    now_ns = time.time_ns()
                    try:
                        os.utime(handle.fileno(), ns=(now_ns, now_ns))
                    except OSError:
                        pass
                    os.replace(partial, final)
                    published = True
        finally:
            if handle is not None:
                handle.close()
            self.pending.discard(key_id)
            if not published and partial is not None:
                _safe_unlink(partial)
            if published:
                self.collect()

    def collect(self):
        if self.read_only:
            return
        entries_dir = self.directory / 'entries'
        if not entries_dir.is_dir() or entries_dir.is_symlink():
            return
        lock_path = self.directory / '.gc.lock'
        try:
            lock_fd = os.open(lock_path, os.O_CREAT | os.O_RDWR | O_NOFOLLOW, 0o600)
        except OSError:
            return
        try:
            try:
                fcntl.flock(lock_fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
            except OSError:
                return
            now = time.time()
            max_horizon = self._max_horizon()
            uid = os.getuid()
            live = []
            try:
                shards = list(os.scandir(entries_dir))
            except OSError:
                return
            for shard in shards:
                if shard.is_symlink():
                    _safe_unlink(shard.path)
                    continue
                if not shard.is_dir(follow_symlinks=False):
                    _safe_unlink(shard.path)
                    continue
                try:
                    items = list(os.scandir(shard.path))
                except OSError:
                    continue
                for item in items:
                    if item.is_symlink():
                        _safe_unlink(item.path)
                        continue
                    if item.name.startswith('.partial-'):
                        try:
                            pfd = os.open(item.path, os.O_RDWR | O_NOFOLLOW)
                        except OSError:
                            continue
                        try:
                            fcntl.flock(pfd, fcntl.LOCK_EX | fcntl.LOCK_NB)
                        except OSError:
                            pass
                        else:
                            _safe_unlink(item.path)
                        finally:
                            os.close(pfd)
                        continue
                    if not item.name.endswith('.obj'):
                        _safe_unlink(item.path)
                        continue
                    try:
                        ofd = os.open(item.path, os.O_RDONLY | O_NOFOLLOW)
                    except OSError:
                        continue
                    try:
                        info = os.fstat(ofd)
                        parsed = _read_header(ofd) if (stat.S_ISREG(info.st_mode) and info.st_uid == uid) else None
                    except OSError:
                        parsed = None
                    finally:
                        os.close(ofd)
                    if parsed is None:
                        _safe_unlink(item.path)
                        continue
                    header, body_offset = parsed
                    if (info.st_size != body_offset + header['content_length']
                            or header['expires_at'] <= now
                            or header['expires_at'] > now + max_horizon):
                        _safe_unlink(item.path)
                        continue
                    live.append((info.st_mtime_ns, header['content_length'], item.path))
            live.sort(key=lambda entry: entry[0])
            total = sum(size for _, size, _ in live)
            while live and (total > self.capacity or len(live) > self.entry_limit):
                _, size, victim = live.pop(0)
                _safe_unlink(victim)
                total -= size
        finally:
            os.close(lock_fd)

    def _classify_obj(self, path, uid, now, max_horizon):
        try:
            ofd = os.open(path, os.O_RDONLY | O_NOFOLLOW)
        except OSError:
            return None
        try:
            info = os.fstat(ofd)
            parsed = _read_header(ofd) if (stat.S_ISREG(info.st_mode) and info.st_uid == uid) else None
        except OSError:
            parsed = None
            info = None
        finally:
            os.close(ofd)
        if info is None:
            return None
        if parsed is None:
            return ('corrupt', info.st_size, info.st_mtime)
        header, body_offset = parsed
        if (info.st_size == body_offset + header['content_length']
                and now < header['expires_at'] <= now + max_horizon):
            return ('live', info.st_size, info.st_mtime)
        return ('expired', info.st_size, info.st_mtime)

    def inspect(self, *, now=None):
        """Read-only inspection of the mirror cache without creating files or locks."""
        if self.directory.is_symlink():
            raise OSError('refusing symlink cache directory')
        exists = self.directory.exists()
        result = {
            'exists': exists,
            'live_count': 0,
            'live_bytes': 0,
            'expired_count': 0,
            'expired_bytes': 0,
            'partial_count': 0,
            'partial_bytes': 0,
            'total_bytes': 0,
            'capacity_bytes': self.capacity,
            'entry_limit': self.entry_limit,
            'ttl_seconds': self.ttl,
        }
        if not exists:
            return result
        if not self.directory.is_dir():
            raise OSError('cache path is not a directory')
        entries_dir = self.directory / 'entries'
        if entries_dir.is_symlink():
            raise OSError('refusing symlink cache entries directory')
        if not entries_dir.is_dir():
            return result
        now = time.time() if now is None else float(now)
        max_horizon = self._max_horizon()
        uid = os.getuid()
        try:
            shards = list(os.scandir(entries_dir))
        except OSError:
            return result
        for shard in shards:
            if shard.is_symlink() or not shard.is_dir(follow_symlinks=False):
                try:
                    size = os.lstat(shard.path).st_size
                except OSError:
                    size = 0
                result['expired_count'] += 1
                result['expired_bytes'] += size
                continue
            try:
                items = list(os.scandir(shard.path))
            except OSError:
                continue
            for item in items:
                if item.is_symlink():
                    try:
                        size = os.lstat(item.path).st_size
                    except OSError:
                        size = 0
                    result['expired_count'] += 1
                    result['expired_bytes'] += size
                    continue
                if item.name.startswith('.partial-'):
                    try:
                        info = os.lstat(item.path)
                    except OSError:
                        continue
                    result['partial_count'] += 1
                    result['partial_bytes'] += info.st_size
                    continue
                if not item.name.endswith('.obj'):
                    try:
                        info = os.lstat(item.path)
                    except OSError:
                        continue
                    result['expired_count'] += 1
                    result['expired_bytes'] += info.st_size
                    continue
                classified = self._classify_obj(item.path, uid, now, max_horizon)
                if classified is None:
                    continue
                kind, size, _ = classified
                if kind == 'live':
                    result['live_count'] += 1
                    result['live_bytes'] += size
                else:
                    result['expired_count'] += 1
                    result['expired_bytes'] += size
        result['total_bytes'] = result['live_bytes'] + result['expired_bytes'] + result['partial_bytes']
        return result

    def prune(self, *, older_than_seconds=None, dry_run=False, now=None, lock_timeout=2.0):
        """Remove cached mirror entries under .gc.lock while preserving locked partials and the root directory."""
        if self.read_only and not dry_run:
            raise PermissionError('mirror cache is read-only')
        if self.directory.is_symlink():
            raise OSError('refusing symlink cache directory')
        summary = {
            'removed_count': 0,
            'removed_bytes': 0,
            'skipped_locked': 0,
            'dry_run': bool(dry_run),
        }
        if not self.directory.exists():
            return summary
        if not self.directory.is_dir():
            raise OSError('cache path is not a directory')
        entries_dir = self.directory / 'entries'
        if entries_dir.is_symlink():
            raise OSError('refusing symlink cache entries directory')
        if not entries_dir.is_dir():
            return summary
        now = time.time() if now is None else float(now)
        cutoff = None if older_than_seconds is None else now - float(older_than_seconds)
        max_horizon = self._max_horizon()
        uid = os.getuid()
        lock_fd = -1
        if not dry_run:
            lock_path = self.directory / '.gc.lock'
            lock_fd = os.open(lock_path, os.O_CREAT | os.O_RDWR | O_NOFOLLOW, 0o600)
            deadline = time.monotonic() + max(0.0, float(lock_timeout))
            acquired = False
            try:
                while True:
                    try:
                        fcntl.flock(lock_fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
                        acquired = True
                        break
                    except BlockingIOError:
                        if time.monotonic() >= deadline:
                            raise BlockingIOError('mirror cache is busy (.gc.lock held by another process)') from None
                        time.sleep(0.05)
            except BaseException:
                if not acquired:
                    os.close(lock_fd)
                    lock_fd = -1
                raise
        try:
            try:
                shards = list(os.scandir(entries_dir))
            except OSError:
                return summary
            for shard in shards:
                if shard.is_symlink() or not shard.is_dir(follow_symlinks=False):
                    try:
                        size = os.lstat(shard.path).st_size
                    except OSError:
                        size = 0
                    if not dry_run:
                        _safe_unlink(shard.path)
                    summary['removed_count'] += 1
                    summary['removed_bytes'] += size
                    continue
                try:
                    items = list(os.scandir(shard.path))
                except OSError:
                    continue
                for item in items:
                    if item.is_symlink():
                        try:
                            size = os.lstat(item.path).st_size
                        except OSError:
                            size = 0
                        if not dry_run:
                            _safe_unlink(item.path)
                        summary['removed_count'] += 1
                        summary['removed_bytes'] += size
                        continue
                    if item.name.startswith('.partial-'):
                        flags = (os.O_RDONLY if dry_run else os.O_RDWR) | O_NOFOLLOW
                        lock_op = (fcntl.LOCK_SH if dry_run else fcntl.LOCK_EX) | fcntl.LOCK_NB
                        try:
                            pfd = os.open(item.path, flags)
                        except OSError:
                            continue
                        try:
                            try:
                                fcntl.flock(pfd, lock_op)
                            except OSError:
                                summary['skipped_locked'] += 1
                                continue
                            size = os.fstat(pfd).st_size
                            if not dry_run:
                                _safe_unlink(item.path)
                            summary['removed_count'] += 1
                            summary['removed_bytes'] += size
                        finally:
                            os.close(pfd)
                        continue
                    if not item.name.endswith('.obj'):
                        try:
                            size = os.lstat(item.path).st_size
                        except OSError:
                            size = 0
                        if not dry_run:
                            _safe_unlink(item.path)
                        summary['removed_count'] += 1
                        summary['removed_bytes'] += size
                        continue
                    classified = self._classify_obj(item.path, uid, now, max_horizon)
                    if classified is None:
                        continue
                    kind, size, mtime = classified
                    eligible = (kind != 'live') or (cutoff is None) or (mtime < cutoff)
                    if eligible:
                        if not dry_run:
                            _safe_unlink(item.path)
                        summary['removed_count'] += 1
                        summary['removed_bytes'] += size
                if not dry_run:
                    try:
                        with os.scandir(shard.path) as remaining:
                            if next(remaining, None) is None:
                                os.rmdir(shard.path)
                    except OSError:
                        pass
            return summary
        finally:
            if lock_fd >= 0:
                os.close(lock_fd)

    def stats(self):
        entries_dir = self.directory / 'entries'
        if not entries_dir.is_dir() or entries_dir.is_symlink():
            return 0, 0
        now = time.time()
        max_horizon = self._max_horizon()
        uid = os.getuid()
        count = 0
        total = 0
        try:
            shards = list(os.scandir(entries_dir))
        except OSError:
            return 0, 0
        for shard in shards:
            if shard.is_symlink() or not shard.is_dir(follow_symlinks=False):
                continue
            try:
                items = list(os.scandir(shard.path))
            except OSError:
                continue
            for item in items:
                if item.is_symlink() or not item.name.endswith('.obj'):
                    continue
                try:
                    ofd = os.open(item.path, os.O_RDONLY | O_NOFOLLOW)
                except OSError:
                    continue
                try:
                    info = os.fstat(ofd)
                    parsed = _read_header(ofd) if (stat.S_ISREG(info.st_mode) and info.st_uid == uid) else None
                except OSError:
                    parsed = None
                finally:
                    os.close(ofd)
                if parsed is None:
                    continue
                header, body_offset = parsed
                if (info.st_size == body_offset + header['content_length']
                        and now < header['expires_at'] <= now + max_horizon):
                    count += 1
                    total += header['content_length']
        return count, total
