"""Disposable positive-control endpoints. No external forwarding.

The fixed argument selects the TCP/UDP peer on the qualification network,
``dual`` (IPv4 and IPv6) or ``ipv4`` (hosts whose kernel has no IPv6 stack), or
``unix``: the connected stream, seqpacket and datagram Unix endpoints in the
synthetic project mounted at ``/workspace``. A confined container can reach
these endpoints where SELinux denies it the gate's own host sockets. Each Unix
endpoint prints one fixed line for every exact positive payload it receives.
"""
import socket
import sys
import threading

if sys.argv[1:] not in (['dual'], ['ipv4'], ['unix']):
    raise SystemExit('fixed peer operation required: dual, ipv4 or unix')

UNIX_ENDPOINTS = (('external.sock', socket.SOCK_STREAM), ('seq.sock', socket.SOCK_SEQPACKET),
                  ('dgram.sock', socket.SOCK_DGRAM))


def tcp(server):
    while True:
        peer, _ = server.accept()
        with peer:
            peer.settimeout(2)
            if peer.recv(64) == b'qualification-control':
                peer.sendall(b'qualification-positive')


def udp(server):
    while True:
        data, target = server.recvfrom(64)
        if data == b'qualification-control':
            server.sendto(b'qualification-positive', target)


def unix(root, report):
    """Bind the connected Unix endpoints in ``root``, then report readiness and each positive payload."""
    def serve(name, server, kind):
        while True:
            try:
                if kind == socket.SOCK_DGRAM:
                    data = server.recv(64)
                else:
                    peer, _ = server.accept()
            except OSError:
                return
            if kind != socket.SOCK_DGRAM:
                with peer:
                    peer.settimeout(2)
                    try:
                        data = peer.recv(64)
                    except OSError:
                        continue
            if data == b'qualification-positive':
                report('qualification-unix-positive ' + name)

    servers = []
    for name, kind in UNIX_ENDPOINTS:
        server = socket.socket(socket.AF_UNIX, kind)
        servers.append(server)
        server.bind(f'{root}/{name}')
        if kind != socket.SOCK_DGRAM:
            server.listen(8)
    for (name, kind), server in zip(UNIX_ENDPOINTS, servers):
        threading.Thread(target=serve, args=(name, server, kind), daemon=True).start()
    report('qualification-unix-ready')
    return servers


OUTPUT = threading.Lock()


def report(line):
    # Serving threads report concurrently; keep every fixed line whole.
    with OUTPUT:
        sys.stdout.write(line + '\n')
        sys.stdout.flush()


if sys.argv[1] == 'unix':
    unix('/workspace', report)
else:
    families = ((socket.AF_INET, '0.0.0.0'), (socket.AF_INET6, '::'))[:2 if sys.argv[1] == 'dual' else 1]
    for family, address in families:
        for kind, serve in ((socket.SOCK_STREAM, tcp), (socket.SOCK_DGRAM, udp)):
            server = socket.socket(family, kind)
            if family == socket.AF_INET6:
                server.setsockopt(socket.IPPROTO_IPV6, socket.IPV6_V6ONLY, 1)
            server.bind((address, 8443 if kind == socket.SOCK_STREAM else 8053))
            if kind == socket.SOCK_STREAM:
                server.listen(8)
            threading.Thread(target=serve, args=(server,), daemon=True).start()
    report('qualification-peer-ready')
threading.Event().wait()
