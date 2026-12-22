"""Session-owned CONNECT proxy. Only this process can resolve upstreams."""
import asyncio
import hashlib
import json
import os
from pathlib import Path
import re
import socket
import sys
import time
from urllib.parse import urlsplit

from mux import (Channel, CLOSE_TIMEOUT, IDLE_TIMEOUT as STREAM_IDLE, MAX_DATA, OPEN_OK, OPEN_ERR,
                 StreamClosed, ProtocolError, bridge, bounded)
import mirror
from mirror_cache import (Cache, EPHEMERAL_CAPACITY, EPHEMERAL_ENTRIES, EPHEMERAL_OBJECT_LIMIT,
                          EPHEMERAL_TTL)
import mirror_policy
from policy import PolicyError, hostname, load, resolved_addresses, revision, selected
from revisions import (GUARD_FILTERS, GUARD_REQUIRED_ABI, GUARD_REVISION, MUX_PROTOCOL,
                       TLS_ENFORCEMENT as ENFORCEMENT, linux_architecture)
from tls_client_hello import ClientHello, ServerHello, TLSRejected, STORAGE, INSPECTION_TIMEOUT, NO_RETRY, RETRY


MAX_HEADER = 8192
MAX_CONNECTIONS = 64
IDLE_TIMEOUT = 300
MAX_LIFETIME = 12 * 60 * 60


class Rejected(Exception):
    def __init__(self, reason, host='', port=0):
        self.reason, self.host, self.port = reason, host, port


def authority(request):
    try:
        lines = request.decode('ascii').split('\r\n')
        first = lines[0].split(' ')
        if len(first) != 3 or first[0] != 'CONNECT' or first[2] not in ('HTTP/1.0', 'HTTP/1.1'):
            raise ValueError()
        raw_host, raw_port = first[1].split(':')
        host = hostname(raw_host)
        if not re.fullmatch(r'[1-9][0-9]{0,4}', raw_port):
            raise ValueError()
        port = int(raw_port)
        if port > 65535 or not request.endswith(b'\r\n\r\n'):
            raise ValueError()
        for line in lines[1:-2]:
            key, value = line.split(':', 1)
            if not re.fullmatch(r'[A-Za-z0-9-]+', key) or any(ord(c) < 32 or ord(c) == 127 for c in value):
                raise ValueError()
            if key.lower() in ('content-length', 'transfer-encoding', 'upgrade', 'proxy-authorization'):
                raise ValueError()
        return host, port
    except (ValueError, PolicyError, UnicodeError):
        raise Rejected('invalid-request') from None


def resolve(host, port, exception=None):
    try:
        return resolved_addresses(host, port, exception)
    except PolicyError as error:
        raise Rejected(str(error), host, port) from None


TRAFFIC_LIMIT = 5 * 1024 * 1024
DENIAL_LIMIT = 1024 * 1024
MAX_PATH = 512
REASON = re.compile(r'[a-z0-9][a-z0-9-]{0,63}')


def append(path, entry):
    fd = os.open(path, os.O_WRONLY | os.O_APPEND | os.O_CREAT | os.O_NOFOLLOW, 0o600)
    with os.fdopen(fd, 'a') as log:
        log.write(entry)


def size_of(path):
    try:
        return os.stat(path, follow_symlinks=False).st_size
    except FileNotFoundError:
        return 0


def reason_code(value):
    """Fixed reason codes only; anything else is reported as one generic code."""
    return value if isinstance(value, str) and REASON.fullmatch(value) else 'rejected'


def clean_path(value):
    """A normalized route path, bounded and free of control characters and queries."""
    value = value.split('?', 1)[0].split('#', 1)[0]
    value = ''.join(char for char in value if 32 < ord(char) < 127)
    return value[:MAX_PATH]


class Traffic:
    """The session traffic log written by the trusted proxy (egress-traffic-log).

    One append-only ``traffic.jsonl`` holds a record per mirror or ACL request
    and per CONNECT open and close. Only normalized hostnames, ports, route
    paths of admitted reads and fixed reason codes reach a record; headers,
    credentials, queries, bodies and raw rejected input never do. Denials are
    also written to ``denials.jsonl``, the denial-only view diagnostics read.
    """

    def __init__(self, directory, session, *, limit=TRAFFIC_LIMIT):
        directory = Path(directory)
        self.path, self.denials, self.session = directory / 'traffic.jsonl', directory / 'denials.jsonl', session
        self.limit = limit
        self.size = size_of(self.path)
        self.truncated = False

    def write(self, value):
        if self.truncated:
            return
        entry = json.dumps({'time': round(time.time(), 3), 'session': self.session, **value},
                           separators=(',', ':')) + '\n'
        if self.size + len(entry) > self.limit:
            # One marker, then nothing: the session continues without records.
            self.truncated = True
            entry = json.dumps({'time': round(time.time(), 3), 'session': self.session, 'kind': 'log',
                                'outcome': 'truncated', 'reason': 'traffic-log-limit'},
                               separators=(',', ':')) + '\n'
        self.size += len(entry)
        append(self.path, entry)

    def record(self, reason, host='', port=0):
        """A denial or transport event, in the denial-only view."""
        # Only normalized hostnames reach this point. Never use raw request data.
        if size_of(self.denials) >= DENIAL_LIMIT:
            return
        append(self.denials, json.dumps({'session': self.session, 'reason': reason_code(reason),
                                         'host': host[:253], 'port': port, 'time': int(time.time())}) + '\n')

    def denied(self, kind, reason, host='', port=0):
        """A refused request: destination, port, session and reason only, never its path."""
        self.record(reason, host, port)
        self.write({'kind': kind, 'outcome': 'denied', 'host': host[:253], 'port': port,
                    'reason': reason_code(reason)})

    def request(self, kind, *, ident, method, host, port, path, outcome, status, received, sent, started,
                reason=''):
        """An admitted request or tunnel event, with its normalized route path."""
        self.write({'kind': kind, 'id': ident, 'method': method, 'host': host[:253], 'port': port,
                    'path': clean_path(path), 'outcome': outcome, 'status': status, 'bytes_out': received,
                    'bytes_in': sent, 'duration_ms': int((time.monotonic() - started) * 1000),
                    'reason': reason_code(reason) if reason else ''})


class Counted:
    """Counts the bytes of an upstream connection in each direction for the close record."""

    def __init__(self, reader, writer):
        self.reader, self.writer = reader, writer
        self.received = self.sent = 0

    async def read(self, size=-1):
        data = await self.reader.read(size)
        self.received += len(data)
        return data

    def write(self, data):
        self.sent += len(data)
        self.writer.write(data)

    def __getattr__(self, name):
        return getattr(self.writer, name)


class Proxy:
    def __init__(self, profile, audit, *, mirror_profiles=None, mirror_client=None, mirror_cache=None, acls=(),
                 tunnels=()):
        # Every provider or mirror-enabled session accepts CONNECT (design D3 of
        # add-acl-tunnel-grants); a mirror session without tunnel grants has an
        # empty allowlist, so each CONNECT is denied and recorded.
        self.provider = profile is not None or mirror_profiles is not None
        self.rules = {(d['host'], d['port']): d.get('addresses') for d in (profile or {}).get('destinations', ())}
        # A tunnel grant adds its host on port 443 without an address exception,
        # so every special-range denial applies. A destination the provider
        # profile already holds keeps its entry and stays a provider tunnel (D4).
        self.grants = {}
        for entry in tunnels:
            destination = (entry['host'], mirror_policy.TUNNEL_PORT)
            if destination not in self.rules:
                self.rules[destination] = None
                self.grants[destination] = entry['id']
        self.audit = audit
        self.active = 0
        self.dns_pending = 0
        self.inspection_storage = 0
        self.mirror_profiles = mirror_profiles
        self.mirror_client = mirror_client
        self.mirror_cache = mirror_cache
        self.acls = list(acls)

    def reserve(self):
        if self.inspection_storage + STORAGE > STORAGE * MAX_CONNECTIONS:
            raise TLSRejected('tls-overflow')
        self.inspection_storage += STORAGE

    async def inspect(self, stream, writer, host):
        """Forward only the validated initial ClientHello; later bytes stay held in the parser."""
        parser = ClientHello(host)
        try:
            async with asyncio.timeout(INSPECTION_TIMEOUT):
                while not parser.done:
                    data = await stream.read()
                    if not data:
                        parser.finish()
                    parser.feed(data)
        except asyncio.TimeoutError:
            raise TLSRejected('tls-timeout') from None
        writer.write(parser.original())
        await asyncio.wait_for(writer.drain(), 30)
        return parser

    async def retry_gate(self, stream, reader, writer, parser):
        """Bind a TLS 1.3 retried ClientHello to the authorized host (RFC 8446 section 4.1.4).

        Client bytes after the initial ClientHello are held until the upstream's
        first handshake message shows whether it is a HelloRetryRequest. Upstream
        bytes are classified before they are relayed, so the client can never
        answer a retry the proxy has not seen. Without a retry, held bytes are
        forwarded unchanged and the tunnel continues opaquely.
        """
        observer = ServerHello()
        decided = asyncio.Event()
        state = {'reading': False, 'stop': False}

        async def upstream():
            while not state['stop']:
                state['reading'] = True
                data = await bounded(reader.read(MAX_DATA), STREAM_IDLE)
                state['reading'] = False
                if not data:
                    observer.eof()
                    decided.set()
                    return
                if observer.feed(data):
                    decided.set()
                await stream.send(data)

        relay = asyncio.create_task(upstream())
        decision = asyncio.create_task(decided.wait())
        waiter = None
        succeeded = False
        try:
            async with asyncio.timeout(INSPECTION_TIMEOUT):
                retrying = False
                while observer.decision != NO_RETRY and not (retrying and parser.done):
                    if observer.decision == RETRY and not retrying:
                        # Everything held so far must form the retried ClientHello.
                        retrying = True
                        parser.next_hello()
                        continue
                    if relay.done() and relay.exception():
                        raise relay.exception()
                    waiter = waiter or asyncio.create_task(stream.readable())
                    pending = {waiter} | {task for task in (relay, decision) if not task.done()}
                    await asyncio.wait(pending, return_when=asyncio.FIRST_COMPLETED)
                    if waiter.done():
                        waiter.result()
                        waiter = None
                        data = await stream.read()
                        if not data or (retrying and parser.done):
                            raise TLSRejected('tls-malformed')
                        if retrying:
                            parser.feed(data)
                        else:
                            parser.hold(data)
            succeeded = True
        except asyncio.TimeoutError:
            raise TLSRejected('tls-timeout') from None
        except TLSRejected as error:
            if str(error) == 'tls-identity':
                raise TLSRejected('tls-retry-identity') from None
            raise
        finally:
            for task in (waiter, decision):
                if task:
                    task.cancel()
            state['stop'] = True
            # On clean exit, let an in-flight relay send finish; on failure or while reading, cancel promptly.
            if state['reading'] or not succeeded:
                relay.cancel()
            await asyncio.gather(relay, return_exceptions=True)
        writer.write(parser.held() if retrying else parser.surplus())
        await asyncio.wait_for(writer.drain(), 30)

    async def connect(self, host, port):
        if (host, port) not in self.rules:
            raise Rejected('policy-denied', host, port)
        loop = asyncio.get_running_loop()
        # A timeout cannot cancel getaddrinfo in a worker thread. Keep its slot
        # occupied until the worker actually returns, preventing queue growth.
        if self.dns_pending >= 16:
            raise Rejected('dns-unavailable', host, port)
        self.dns_pending += 1
        future = loop.run_in_executor(None, resolve, host, port, self.rules[(host, port)])
        def released(_):
            self.dns_pending -= 1
        future.add_done_callback(released)
        addresses = await asyncio.wait_for(asyncio.shield(future), 10)
        for family, kind, proto, address in addresses:
            try:
                # A kernel without the family (EAFNOSUPPORT, e.g. ipv6.disable=1)
                # moves on to the next validated address.
                upstream = socket.socket(family, kind, proto)
            except OSError:
                continue
            upstream.setblocking(False)
            try:
                # sock_connect receives a numeric sockaddr; never resolve again.
                await asyncio.wait_for(loop.sock_connect(upstream, address), 5)
                return await asyncio.open_connection(sock=upstream)
            except OSError:
                upstream.close()
            except BaseException:
                upstream.close()
                raise
        raise Rejected('upstream-unavailable', host, port)

    async def tunnel(self, stream, raw_authority):
        upstream_writer = None
        counted = None
        host, port = '', 0
        started = time.monotonic()
        try:
            if not re.fullmatch(rb'[A-Za-z0-9.-]+:[1-9][0-9]{0,4}', raw_authority):
                raise Rejected('invalid-request')
            host, port = authority(b'CONNECT ' + raw_authority + b' HTTP/1.1\r\n\r\n')
            upstream_reader, upstream_writer = await self.connect(host, port)
            if stream.closed:
                return
            stream.opened = True
            await stream.channel.frame(OPEN_OK, stream.ident)
            counted = Counted(upstream_reader, upstream_writer)
            upstream_reader = upstream_writer = counted
            # A tunnel admitted only by a grant names it (egress-traffic-log); denials stay unchanged.
            self.audit.request('connect', ident=self.grants.get((host, port), ''), method='CONNECT', host=host,
                               port=port, path='', outcome='allowed', status='open', received=0, sent=0,
                               started=started)
            self.reserve()
            try:
                parser = await self.inspect(stream, upstream_writer, host)
                await self.retry_gate(stream, upstream_reader, upstream_writer, parser)
            finally:
                parser = None
                self.inspection_storage -= STORAGE
            await bridge(stream, upstream_reader, upstream_writer)
        except TLSRejected as error:
            self.audit.denied('connect', str(error), host, port)
        except Rejected as error:
            self.audit.denied('connect', error.reason, error.host, error.port)
            if not stream.closed:
                reason = b'denied' if error.reason in ('policy-denied', 'invalid-request', 'unsafe-address') else b'unavailable'
                await stream.channel.frame(OPEN_ERR, stream.ident, reason)
        except (OSError, asyncio.TimeoutError):
            self.audit.denied('connect', 'connection-failure', host, port)
            if not stream.opened and not stream.closed:
                await stream.channel.frame(OPEN_ERR, stream.ident, b'unavailable')
        finally:
            if upstream_writer:
                upstream_writer.close()
            if counted is not None:
                self.audit.request('connect', ident=self.grants.get((host, port), ''), method='CONNECT', host=host,
                                   port=port, path='', outcome='closed', status='closed', received=counted.sent,
                                   sent=counted.received, started=started)

    async def dependency(self, stream, data):
        began = time.monotonic()
        # The request line's target only selects the record kind and, for an
        # ACL request, its normalized destination; it is never recorded itself.
        first = data.split(b'\r\n', 1)[0].split(b' ')
        target = first[1].decode('ascii', 'replace') if len(first) == 3 else ''
        kind = 'acl' if target.startswith(mirror.ACL_PREFIX) else 'mirror'
        try:
            request = mirror.parse_request(data)
            if request.target.startswith(mirror.ACL_PREFIX):
                destination = mirror.acl_route(request.target, self.acls)
            else:
                destination = mirror.route(request.target, self.mirror_profiles)
        except mirror.Rejected as error:
            host, port = mirror.acl_destination(target) if kind == 'acl' else ('', 0)
            self.audit.denied(kind, str(error), host, port)
            await stream.channel.frame(OPEN_ERR, stream.ident, b'denied')
            return
        stream.opened = True
        await stream.channel.frame(OPEN_OK, stream.ident)
        started = False
        status = ''
        sent = 0

        async def sink(data):
            nonlocal started, status, sent
            if not started:
                match = re.match(rb'HTTP/1\.1 ([0-9]{3}) ', data)
                status = int(match[1]) if match else ''
            started = True
            sent += len(data)
            await stream.send(data)

        url = urlsplit(destination.url)
        ident = (destination.revision if kind == 'acl'
                 else f"{destination.profile}/{destination.upstream.get('id', '')}")
        outcome, reason = 'allowed', ''
        try:
            await self.mirror_client.transfer(request, destination, sink, self.mirror_cache)
        except (mirror.Rejected, OSError, asyncio.TimeoutError, asyncio.IncompleteReadError, asyncio.LimitOverrunError) as error:
            reason = str(error) if isinstance(error, mirror.Rejected) else 'mirror-upstream-failure'
            outcome = 'failed'
            self.audit.record(reason)
            if not started:
                await sink(mirror.response_head((502, {}, 0, False)))
        self.audit.request(kind, ident=ident, method=request.method, host=url.hostname or '', port=url.port or 443,
                           path=url.path, outcome=outcome, status=status, received=len(data), sent=sent,
                           started=began, reason=reason)
        await stream.eof()
        # The relay acknowledges after draining the response to the HTTP client.
        await bounded(stream.remote_done.wait(), CLOSE_TIMEOUT)

    async def handle(self, reader, writer):
        # The proxy is session-owned. Only the single bootstrap channel is used;
        # no channel reconnect or protocol administration is supported.
        if self.active:
            writer.close()
            return
        self.active += 1
        channel = Channel(reader, writer, on_open=self.tunnel if self.provider else None, audit=self.audit,
                          on_mirror=self.dependency if self.mirror_profiles is not None else None)
        try:
            await channel.start()
            await channel.receiver
        except (OSError, ProtocolError, asyncio.TimeoutError, asyncio.IncompleteReadError):
            self.audit.record('transport-unavailable')
        finally:
            await channel.close()
            # Do not accept a replacement channel after the bootstrap disconnects.



def validate_manifest(manifest, policy_identity, profile, session):
    expected_filter = GUARD_FILTERS.get(linux_architecture(os.uname().machine))
    if (not expected_filter or manifest.get('filter') != expected_filter or
            manifest.get('policy') != policy_identity or manifest.get('profile') != profile or
            manifest.get('session') != session or manifest.get('protocol') != MUX_PROTOCOL or
            manifest.get('tls_enforcement') != ENFORCEMENT or
            manifest.get('revision') != GUARD_REVISION or manifest.get('required_abi') != GUARD_REQUIRED_ABI or
            not re.fullmatch(r'[a-f0-9]{64}', manifest.get('sha256', ''))):
        raise ValueError('invalid protected session manifest')


def open_mirror_cache(manifest, env=None, *, logs_dir=Path('/logs'), cache_dir=Path('/cache')):
    environ = os.environ if env is None else env
    mode = manifest.get('mirror_cache', '')
    env_cache = environ.get('EGRESS_MIRROR_CACHE', '')
    env_ro = environ.get('EGRESS_MIRROR_CACHE_RO', '')
    if mode not in ('', 'rw', 'ro') or env_ro not in ('', '1'):
        raise ValueError('invalid protected mirror cache configuration')
    if mode in ('rw', 'ro'):
        if env_cache != str(cache_dir) or (env_ro == '1') != (mode == 'ro'):
            raise ValueError('invalid protected mirror cache configuration')
        if cache_dir.is_symlink() or not cache_dir.is_dir():
            raise ValueError('invalid protected mirror cache directory')
        return Cache(cache_dir, read_only=(mode == 'ro'))
    if env_cache or env_ro:
        raise ValueError('invalid protected mirror cache configuration')
    directory = logs_dir / 'cache'
    directory.mkdir(mode=0o700, exist_ok=True)
    return Cache(directory, capacity=EPHEMERAL_CAPACITY, object_limit=EPHEMERAL_OBJECT_LIMIT,
                 entries=EPHEMERAL_ENTRIES, ttl=EPHEMERAL_TTL)


async def main(*, mirror_resolver=None, connect_fixture=None):
    manifest = json.loads(Path('/config/manifest.json').read_text())
    mode = manifest.get('mode', 'provider')
    if mode not in ('provider', 'mirror') or mode != os.environ.get('EGRESS_MODE', 'provider'):
        raise ValueError('invalid protected egress mode')
    profile, policy_identity = None, 'mirror'
    if mode == 'provider':
        policy = load('/config/policy.json')
        profile, policy_identity = selected(policy, os.environ['EGRESS_PROFILE']), revision(policy)
    validate_manifest(manifest, policy_identity, os.environ['EGRESS_PROFILE'], os.environ['EGRESS_SESSION'])
    if connect_fixture is not None:
        # Only the qualification fixture entrypoint passes this (design D5 of
        # add-acl-tunnel-grants): its isolated destination as the mirror session's
        # allowlist. The production entrypoint passes none and reads no policy.
        if mode != 'mirror':
            raise ValueError('the qualification CONNECT fixture requires mirror mode')
        profile = {'destinations': connect_fixture}
    profiles = client = cache = None
    acls, tunnels = [], []
    os.umask(0o077)
    if 'mirror' in manifest:
        content = Path('/config/mirror.json').read_bytes()
        if hashlib.sha256(content).hexdigest() != manifest['mirror']:
            raise ValueError('invalid protected mirror identity')
        limit = mirror_policy.MAX_PROFILE * mirror_policy.MAX_NAMES
        profiles = mirror_policy.snapshot(mirror_policy.decode(content, limit))['profiles']
        ca = Path('/config/ca.pem')
        ca_identity = hashlib.sha256(ca.read_bytes()).hexdigest() if ca.is_file() else ''
        if ca_identity != manifest['ca']:
            raise ValueError('invalid protected mirror CA identity')
        client = mirror.Client(ca if ca_identity else None, ca_identity=ca_identity,
                               **({'resolver': mirror_resolver} if mirror_resolver else {}))
        cache = open_mirror_cache(manifest)
        policy_identity += f" mirror={manifest['mirror']} mode={mode} ca={ca_identity}"
        if 'acl' in manifest:
            content = Path('/config/acl.json').read_bytes()
            if hashlib.sha256(content).hexdigest() != manifest['acl']:
                raise ValueError('invalid protected ACL identity')
            snapshot = mirror_policy.acl_snapshot(mirror_policy.decode(content, mirror_policy.MAX_ACL_SNAPSHOT))
            acls, tunnels = snapshot['acls'], snapshot['tunnels']
            policy_identity += f" acl={manifest['acl']}"
    elif mode == 'mirror':
        raise ValueError('missing protected mirror snapshot')
    elif os.environ.get('EGRESS_MIRROR_CACHE') or os.environ.get('EGRESS_MIRROR_CACHE_RO'):
        raise ValueError('invalid protected mirror cache configuration')
    proxy = Proxy(profile, Traffic('/logs', os.environ['EGRESS_SESSION']),
                  mirror_profiles=profiles, mirror_client=client, mirror_cache=cache, acls=acls, tunnels=tunnels)
    server = await asyncio.start_unix_server(proxy.handle, '/transport/proxy.sock', limit=MAX_HEADER)
    Path('/transport/ready').write_text(
        f"{policy_identity} guard={manifest['sha256']} mux={MUX_PROTOCOL} tls={ENFORCEMENT} filter={manifest['filter']}\n")
    async with server:
        await server.serve_forever()


if __name__ == '__main__':
    asyncio.run(main())
