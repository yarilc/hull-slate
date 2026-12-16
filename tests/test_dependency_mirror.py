"""Controlled upstream tests of the dependency mirror HTTP boundary."""

import asyncio
import base64
from contextlib import asynccontextmanager
import hashlib
import io
import json
import os
from pathlib import Path
import shutil
import socket
import ssl
import subprocess
import tarfile
import tempfile
import time
import unittest
from unittest.mock import patch
from urllib.parse import urljoin
from xml.etree import ElementTree

from sandbox_profile import ROOT  # noqa: F401  (loads the shared network modules from a fixture)
import mirror
from mirror import (CHUNK, Client, HEADER_LIMIT, MAX_OBJECT, Rejected, Request, forward_response, index_data,
                    parse_request, parse_response, rewrite_index, route, upstream_request)
from mirror_cache import Cache
from mirror_policy import acl_entry, profile
from mirror_settings import settings
from policy import PolicyError, resolved_addresses
from proxy import Proxy
import relay


PROFILES = {'rocky': profile({
    'schema': 1, 'name': 'rocky', 'revision': '1', 'default': False,
    'upstreams': [{'id': 'os', 'ecosystem': 'rpm', 'base_url': 'https://repo.test/releases/os/'}],
})}
TARGET = '/mirror/rocky/os/repodata/repomd.xml'


def request(method='GET', target=TARGET, fields=()):
    lines = [f'{method} {target} HTTP/1.1', 'Host: 127.0.0.1:18081', *fields]
    return ('\r\n'.join(lines) + '\r\n\r\n').encode('ascii')


class RequestTests(unittest.TestCase):
    def test_maven_plugin_metadata_and_checksums_use_selected_url(self):
        value = profile(PROFILES['rocky'] | {'name': 'central', 'upstreams': [
            {'id': 'maven', 'ecosystem': 'maven', 'base_url': 'https://repo.test/maven2/'},
        ]})
        profiles = {'central': value}
        prefix = '/mirror/central/maven/'
        for path in ('org/example/plugin/1/plugin-1.jar', 'org/example/plugin/maven-metadata.xml',
                     'org/example/plugin/1/plugin-1.pom.sha1'):
            with self.subTest(path=path):
                self.assertEqual(route(prefix + path, profiles).url, 'https://repo.test/maven2/' + path)
        with self.assertRaises(Rejected):
            route(prefix + 'account/api/credentials', profiles)
        with tempfile.TemporaryDirectory() as root:
            env = settings(Path(root), profiles)
            config = ElementTree.parse(Path(root) / 'maven-settings.xml')
        self.assertIn('maven-settings.xml', env['MAVEN_ARGS'])
        self.assertEqual(config.findtext('./mirrors/mirror/mirrorOf'), '*')
        self.assertEqual(config.findtext('./mirrors/mirror/url'), 'http://127.0.0.1:18081' + prefix)

    def test_pypi_html_and_json_preserve_hashes_and_prune_unknown_origins(self):
        value = profile(PROFILES['rocky'] | {'name': 'python', 'upstreams': [
            {'id': 'index', 'ecosystem': 'pypi', 'base_url': 'https://repo.test/',
             'artifact_bases': [{'base_url': 'https://artifacts.test/packages/'}]},
        ]})
        profiles = {'python': value}
        destination = route('/mirror/python/index/simple/demo/', profiles)
        raw = 'https://artifacts.test/packages/demo-1.0-py3-none-any.whl'
        data = (f'<a href="{raw}#sha256=abc123" data-requires-python="&gt;=3.9">demo.whl</a>'
                '<a href="https://other.test/demo.whl">other</a>').encode()
        rewritten = rewrite_index(data, {}, destination)
        self.assertIn(b'/mirror/python/index/artifacts/1/demo-1.0-py3-none-any.whl#sha256=abc123', rewritten)
        self.assertIn(b'data-requires-python="&gt;=3.9"', rewritten)
        self.assertNotIn(b'other.test', rewritten)
        source = {'meta': {'api-version': '1.0'}, 'files': [{'url': raw, 'hashes': {'sha256': 'abc123'}}]}
        index = json.loads(rewrite_index(json.dumps(source).encode(), {'content-type': 'application/json'}, destination))
        self.assertEqual(index['files'][0]['hashes'], source['files'][0]['hashes'])
        self.assertEqual(route(index['files'][0]['url'], profiles).url, raw)
        with self.assertRaises(Rejected):
            route('/mirror/python/index/artifacts/2/demo.whl', profiles)

    def test_npm_scoped_metadata_and_integrity(self):
        value = profile(PROFILES['rocky'] | {'name': 'javascript', 'upstreams': [
            {'id': 'index', 'ecosystem': 'npm', 'base_url': 'https://repo.test/',
             'artifact_bases': [{'base_url': 'https://files.test/packages/'}]},
        ]})
        profiles = {'javascript': value}
        destination = route('/mirror/javascript/index/@scope%2fdemo', profiles)
        self.assertEqual(destination.url, 'https://repo.test/@scope%2fdemo')
        origin = 'https://files.test/packages/@scope/demo/-/demo-1.0.0.tgz'
        source = {'versions': {'1.0.0': {'dist': {'tarball': origin, 'integrity': 'sha512-fixture'}},
                               '2.0.0': {'dist': {'tarball': 'https://other.test/demo-2.tgz'}}}}
        data = json.loads(rewrite_index(json.dumps(source).encode(), {'content-type': 'application/json'}, destination))
        self.assertEqual(set(data['versions']), {'1.0.0'})
        dist = data['versions']['1.0.0']['dist']
        self.assertEqual(dist['integrity'], 'sha512-fixture')
        self.assertEqual(route(dist['tarball'].removeprefix('http://127.0.0.1:18081'), profiles).url, origin)
        with self.assertRaises(Rejected):
            route('/mirror/javascript/index/-/npm/v1/security/audits', profiles)

    def test_cargo_sparse_config_rewrites_download_and_preserves_index_route(self):
        value = profile(PROFILES['rocky'] | {'name': 'rust', 'upstreams': [
            {'id': 'index', 'ecosystem': 'cargo', 'base_url': 'https://repo.test/sparse/',
             'artifact_bases': [{'base_url': 'https://crates.test/files/'}]},
        ]})
        profiles = {'rust': value}
        prefix = '/mirror/rust/index/'
        self.assertEqual(route(prefix + 'se/rd/serde', profiles).url, 'https://repo.test/sparse/se/rd/serde')
        config = route(prefix + 'config.json', profiles)
        data = rewrite_index(b'{"dl":"https://crates.test/files/{crate}/{crate}-{version}.crate","api":"https://repo.test/write"}',
                             {'content-type': 'application/json'}, config)
        body = json.loads(data)
        self.assertEqual(set(body), {'dl'})
        path = body['dl'].removeprefix('http://127.0.0.1:18081').replace('{crate}', 'serde').replace('{version}', '1.2.3')
        self.assertEqual(route(path, profiles).url, 'https://crates.test/files/serde/serde-1.2.3.crate')
        with self.assertRaises(Rejected):
            route(prefix + 'wrong/serde', profiles)
        with self.assertRaises(Rejected):
            rewrite_index(b'{"dl":"https://elsewhere.test/"}', {}, config)
        with tempfile.TemporaryDirectory() as root:
            settings(Path(root), profiles)
            cargo = (Path(root) / 'cargo.toml').read_text()
        self.assertIn('replace-with = "hull-mirror"', cargo)
        self.assertIn('sparse+http://127.0.0.1:18081' + prefix, cargo)

    def test_go_versions_and_checksum_lookups_require_an_approved_module(self):
        value = profile(PROFILES['rocky'] | {'name': 'modules', 'upstreams': [
            {'id': 'proxy', 'ecosystem': 'go', 'base_url': 'https://proxy.test/',
             'module_prefixes': ['example.test/Team']},
        ]})
        profiles = {'modules': value}
        prefix = '/mirror/modules/proxy/'
        for path in ('example.test/!team/demo/@v/list', 'example.test/!team/demo/@v/v1.2.3.zip',
                     'example.test/!team/demo/@latest', 'sumdb/sum.golang.org/supported',
                     'sumdb/sum.golang.org/lookup/example.test/!team/demo@v1.2.3',
                     'sumdb/sum.golang.org/tile/8/0/x001/000.p/8'):
            with self.subTest(path=path):
                self.assertEqual(route(prefix + path, profiles).url, 'https://proxy.test/' + path)
        for path in ('example.test/!teamother/demo/@v/list', 'another.test/!team/@v/list',
                     'sumdb/sum.golang.org/lookup/another.test/demo@v1.2.3',
                     'sumdb/another.test/lookup/example.test/!team/demo@v1.2.3'):
            with self.subTest(path=path), self.assertRaises(Rejected):
                route(prefix + path, profiles)
        with tempfile.TemporaryDirectory() as root:
            values = settings(Path(root), profiles)
        self.assertEqual(values['GOPROXY'], 'http://127.0.0.1:18081' + prefix)
        self.assertEqual(values['GOSUMDB'], 'sum.golang.org')

    def test_go_separate_sumdb_origin_and_redirects(self):
        value = profile(PROFILES['rocky'] | {'name': 'modules', 'upstreams': [
            {'id': 'proxy', 'ecosystem': 'go', 'base_url': 'https://proxy.test/',
             'module_prefixes': ['example.test/Team'],
             'sumdb': {'base_url': 'https://sumdb.test/'}},
        ]})
        profiles = {'modules': value}
        prefix = '/mirror/modules/proxy/'
        supported = route(prefix + 'sumdb/sum.golang.org/supported', profiles)
        self.assertEqual(supported.local_status, 200)
        for suffix in ('latest', 'lookup/example.test/!team/demo@v1.2.3', 'tile/8/0/x001/000.p/8'):
            with self.subTest(suffix=suffix):
                dest = route(prefix + 'sumdb/sum.golang.org/' + suffix, profiles)
                self.assertIsNone(dest.local_status)
                self.assertEqual(dest.url, 'https://sumdb.test/' + suffix)
                self.assertTrue(dest.upstream.get('sumdb_origin'))
        self.assertEqual(mirror.redirect_route(dest, '/tile/8/0/x001/001').url, 'https://sumdb.test/tile/8/0/x001/001')
        for bad_redir in ('https://elsewhere.test/latest', '/supported', '/lookup/another.test/demo@v1.2.3'):
            with self.subTest(bad_redir=bad_redir), self.assertRaises(Rejected):
                mirror.redirect_route(dest, bad_redir)
        with self.assertRaisesRegex(Rejected, 'go-module-denied'):
            route(prefix + 'sumdb/sum.golang.org/lookup/another.test/demo@v1.2.3', profiles)

    def test_go_strict_ancestor_discovery_probes_return_local_404(self):
        value = profile(PROFILES['rocky'] | {'name': 'modules', 'upstreams': [
            {'id': 'proxy', 'ecosystem': 'go', 'base_url': 'https://proxy.test/',
             'module_prefixes': ['golang.org/x/text']},
        ]})
        profiles = {'modules': value}
        prefix = '/mirror/modules/proxy/'
        for probe in ('golang.org/@v/list', 'golang.org/@latest', 'golang.org/x/@v/list', 'golang.org/x/@latest'):
            with self.subTest(probe=probe):
                dest = route(prefix + probe, profiles)
                self.assertEqual(dest.local_status, 404)
        approved = route(prefix + 'golang.org/x/text/@v/list', profiles)
        self.assertIsNone(approved.local_status)
        self.assertEqual(approved.url, 'https://proxy.test/golang.org/x/text/@v/list')
        for denied in ('golang.org/@v/v1.0.0.zip', 'golang.org/x/@v/v1.0.0.info', 'golang.org/x/@v/v1.0.0.mod',
                       'sumdb/sum.golang.org/lookup/golang.org/x@v1.0.0', 'golang.org/x/sys/@v/list',
                       'golang.org/y/@v/list', 'other.test/@v/list'):
            with self.subTest(denied=denied), self.assertRaisesRegex(Rejected, 'go-module-denied'):
                route(prefix + denied, profiles)

    def test_invalid_methods_and_body_framing(self):
        for data in (request('POST'), request('CONNECT'), request(fields=('Content-Length: 1',)),
                     request(fields=('Transfer-Encoding: chunked',)),
                     request(fields=('Content-Length: 0', 'Content-Length: 0')),
                     request(fields=('Expect: 100-continue',)), request(fields=('Host: repo.test',)),
                     request(fields=('X: ' + 'a' * HEADER_LIMIT,))):
            with self.subTest(data=data[:80]), self.assertRaises(Rejected):
                parse_request(data)

    def test_paths_remain_inside_the_active_rpm_base(self):
        for path in ('https://repo.test/releases/os/repodata/repomd.xml', '//repo.test/test.rpm',
                     '/mirror/rocky/os/../other.rpm', '/mirror/rocky/os/%2Fother.rpm',
                     '/mirror/rocky/os/repodata/repomd.xml?other=1', '/mirror/other/os/test.rpm',
                     '/mirror/rocky/deleted/test.rpm', '/mirror/rocky/os/repodata/anything.php'):
            with self.subTest(path=path), self.assertRaises(Rejected):
                route(path, PROFILES)
        for path in ('repodata/2ff-primary.xml.gz', 'repodata/repomd.xml.asc', 'Packages/a/abc.rpm'):
            with self.subTest(path=path):
                self.assertEqual(route('/mirror/rocky/os/' + path, PROFILES).url,
                                 'https://repo.test/releases/os/' + path)

    def test_al2023_relative_links_route_to_the_approved_artifact_prefix(self):
        base = '/al2023/core/guids/' + 'a' * 64 + '/x86_64/'
        cdn = 'https://cdn.amazonlinux.com'
        value = {'al2023': profile(PROFILES['rocky'] | {'name': 'al2023', 'upstreams': [
            {'id': 'core', 'ecosystem': 'rpm', 'base_url': cdn + base, 'layout': 'al2023-cdn',
             'artifact_bases': [{'base_url': cdn + '/al2023/blobstore/'}]},
        ]})}
        local = '/mirror/al2023/core'
        artifact = 'b' * 64 + '/fixture-1.0-1.amzn2023.x86_64.rpm'
        normalized = urljoin(local + base, '../../../../blobstore/' + artifact)
        self.assertEqual(normalized, local + '/al2023/blobstore/' + artifact)
        self.assertEqual(route(normalized + '?instance_id=none', value).url, cdn + '/al2023/blobstore/' + artifact)
        for suffix in ('repodata/repomd.xml', 'repodata/repomd.xml.asc', 'repodata/primary.xml.gz'):
            self.assertEqual(route(local + base + suffix, value).url, cdn + base + suffix)
        for denied in (local + '/al2023/blobstore/unapproved.rpm', local + '/al2023/blobstore/index.html',
                       local + base + 'repodata/repomd.xml?instance_id=opaque',
                       local + '/another/blobstore/' + artifact):
            with self.subTest(denied=denied), self.assertRaises(Rejected):
                route(denied, value)

    def test_bounds_and_rejects_ambiguous_upstream_headers(self):
        for fields in (f'Content-Length: {MAX_OBJECT + 1}', 'Content-Length: 1\r\nContent-Length: 1',
                       'Content-Length: 1\r\nTransfer-Encoding: chunked', 'Transfer-Encoding: gzip',
                       'Transfer-Encoding:'):
            with self.subTest(fields=fields), self.assertRaises(Rejected):
                parse_response(f'HTTP/1.1 200 OK\r\n{fields}\r\n\r\n'.encode('ascii'))

    def test_address_scope_checks_all_responses(self):
        def answer(ip):
            return (socket.AF_INET, socket.SOCK_STREAM, socket.IPPROTO_TCP, '', (ip, 443))

        public, private = answer('93.184.216.34'), answer('192.168.2.3')
        for records, scope, allowed in (([public], None, True), ([public, private], None, False),
                                        ([private], ['192.168.2.3'], True),
                                        ([public, private], ['192.168.2.3'], False)):
            with self.subTest(records=records, scope=scope), patch('policy.socket.getaddrinfo', return_value=records):
                if allowed:
                    self.assertEqual(resolved_addresses('repo.test', 443, scope)[0][-1], records[0][-1])
                else:
                    with self.assertRaisesRegex(PolicyError, 'unsafe-address'):
                        resolved_addresses('repo.test', 443, scope)


class UpstreamTests(unittest.IsolatedAsyncioTestCase):
    async def exchange(self, method, reply, target=TARGET, profiles=PROFILES):
        observed = []

        async def serve(reader, writer):
            try:
                observed.append(await reader.readuntil(b'\r\n\r\n'))
                writer.write(reply)
                await writer.drain()
            finally:
                writer.close()
                await writer.wait_closed()

        server = await asyncio.start_server(serve, '127.0.0.1', 0, limit=HEADER_LIMIT)
        async with server:
            reader, writer = await asyncio.open_connection('127.0.0.1', server.sockets[0].getsockname()[1],
                                                           limit=HEADER_LIMIT)
            try:
                value = parse_request(request(method, target, fields=('Authorization: dummy', 'Cookie: dummy',
                                                              'X-Api-Key: dummy', 'Accept: application/xml')))
                writer.write(upstream_request(value, route(value.target, profiles)))
                await writer.drain()
                chunks = []

                async def sink(chunk):
                    chunks.append(chunk)

                await forward_response(value, reader, sink)
            finally:
                writer.close()
                await writer.wait_closed()
        return observed[0], b''.join(chunks)

    async def test_only_allowed_fields_reach_upstream(self):
        received, returned = await self.exchange('GET', b'HTTP/1.1 200 OK\r\nTransfer-Encoding: chunked\r\n'
                                                 b'Set-Cookie: dummy\r\n\r\n3\r\nrpm\r\n0\r\n\r\n')
        self.assertEqual(received, b'GET /releases/os/repodata/repomd.xml HTTP/1.1\r\nHost: repo.test\r\n'
                                   b'Connection: close\r\nAccept-Encoding: identity\r\naccept: application/xml\r\n\r\n')
        self.assertEqual(returned, b'HTTP/1.1 200 Mirror response\r\nConnection: close\r\n'
                                   b'Transfer-Encoding: chunked\r\n\r\n3\r\nrpm\r\n0\r\n\r\n')

    async def test_head_returns_no_body(self):
        received, returned = await self.exchange('HEAD', b'HTTP/1.1 200 OK\r\nContent-Length: 3\r\n\r\n')
        self.assertTrue(received.startswith(b'HEAD '))
        self.assertTrue(returned.endswith(b'Content-Length: 3\r\n\r\n'))

    async def test_cargo_index_and_go_checksum_bytes_pass_through(self):
        for ecosystem, path, suffix, payload, fields in (
            ('cargo', 'se/rd/serde', '/se/rd/serde', b'{"cksum":"fixture"}\n', {}),
            ('go', 'sumdb/sum.golang.org/lookup/example.test/team/demo@v1.2.3',
             '/sumdb/sum.golang.org/lookup/example.test/team/demo@v1.2.3', b'fixture checksum record\n',
             {'module_prefixes': ['example.test/team']}),
        ):
            with self.subTest(ecosystem=ecosystem):
                configured = profile(PROFILES['rocky'] | {'name': 'configured', 'upstreams': [
                    {'id': 'index', 'ecosystem': ecosystem, 'base_url': 'https://repo.test/', **fields},
                ]})
                response = f'HTTP/1.1 200 OK\r\nContent-Length: {len(payload)}\r\n\r\n'.encode() + payload
                received, returned = await self.exchange('GET', response, '/mirror/configured/index/' + path,
                                                          {'configured': configured})
                self.assertTrue(received.startswith(f'GET {suffix} HTTP/1.1\r\n'.encode()))
                self.assertEqual(returned.split(b'\r\n\r\n', 1)[1], payload)

    async def test_go_local_responses_avoid_upstream_connections(self):
        configured = profile(PROFILES['rocky'] | {'name': 'gomod', 'upstreams': [
            {'id': 'proxy', 'ecosystem': 'go', 'base_url': 'https://proxy.test/',
             'module_prefixes': ['golang.org/x/text'],
             'sumdb': {'base_url': 'https://sumdb.test/'}},
        ]})

        def fail_resolver(*_args):
            raise AssertionError('local mirror response must not resolve upstream')

        client = Client(resolver=fail_resolver)
        for path, expected in (('sumdb/sum.golang.org/supported', b'HTTP/1.1 200 Mirror response'),
                               ('golang.org/@v/list', b'HTTP/1.1 404 Mirror response'),
                               ('golang.org/x/@latest', b'HTTP/1.1 404 Mirror response')):
            with self.subTest(path=path):
                dest = route('/mirror/gomod/proxy/' + path, {'gomod': configured})
                chunks = []

                async def sink(chunk):
                    chunks.append(chunk)

                await client.transfer(parse_request(request('GET', '/mirror/gomod/proxy/' + path)), dest, sink)
                reply = b''.join(chunks)
                self.assertTrue(reply.startswith(expected), reply)
                self.assertIn(b'Content-Length: 0\r\n', reply)


class VerifiedUpstreamTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        asyncio.get_running_loop().set_debug(False)
        if not shutil.which('openssl'):
            self.skipTest('openssl unavailable for the controlled HTTPS fixture')
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.cert = Path(directory.name) / 'cert.pem'
        key = Path(directory.name) / 'key.pem'
        subprocess.run(['openssl', 'req', '-x509', '-newkey', 'ec', '-pkeyopt', 'ec_paramgen_curve:P-256',
                        '-nodes', '-keyout', str(key), '-out', str(self.cert), '-days', '1',
                        '-subj', '/CN=repo.test', '-addext', 'subjectAltName=DNS:repo.test'],
                       capture_output=True, check=True, timeout=10)
        context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
        context.load_cert_chain(self.cert, key)
        self.observed = []
        self.redirect = '/releases/os/repodata/actual.xml'
        server = await asyncio.start_server(self.handle, '127.0.0.1', 0, ssl=context)
        self.addAsyncCleanup(server.wait_closed)
        self.addCleanup(server.close)
        self.port = server.sockets[0].getsockname()[1]

    async def handle(self, reader, writer):
        try:
            data = await reader.readuntil(b'\r\n\r\n')
            target = data.split(b' ', 2)[1].decode('ascii')
            self.observed.append(target)
            if target.endswith('/repomd.xml'):
                response = f'HTTP/1.1 302 Moved\r\nLocation: {self.redirect}\r\nContent-Length: 0\r\n\r\n'.encode()
            elif target.endswith('/@v/list'):
                body = b'v0.20.0\nv0.21.0\n'
                response = f'HTTP/1.1 200 OK\r\nContent-Length: {len(body)}\r\n\r\n'.encode() + body
            elif target.endswith('/sumdb/latest'):
                body = getattr(self, 'sumdb_body', 'go.sum database tree\n100\nabc=\n\n\u2014 sum.golang.org sig\n'.encode('utf-8'))
                status = getattr(self, 'sumdb_status', 200)
                response = f'HTTP/1.1 {status} OK\r\nContent-Length: {len(body)}\r\n\r\n'.encode() + body
            else:
                index = b'<repomd xmlns="http://linux.duke.edu/metadata/repo"/>'
                response = f'HTTP/1.1 200 OK\r\nContent-Length: {len(index)}\r\n\r\n'.encode() + index
            writer.write(response)
            await writer.drain()
        finally:
            writer.close()

    def resolve(self, host, port, scope):
        self.assertEqual((host, port, scope), ('repo.test', 443, None))
        return [(socket.AF_INET, socket.SOCK_STREAM, socket.IPPROTO_TCP, ('127.0.0.1', self.port))]

    async def test_verifies_index_and_validates_redirect_again(self):
        client = Client(self.cert, resolver=self.resolve)
        value = PROFILES['rocky']
        await client.verify(value, value['upstreams'][0])
        self.assertEqual(self.observed, ['/releases/os/repodata/repomd.xml', '/releases/os/repodata/actual.xml'])
        self.redirect = '/releases/other/repodata/actual.xml'
        with self.assertRaisesRegex(Rejected, 'redirect-denied'):
            await client.verify(value, value['upstreams'][0])
        self.assertEqual(self.observed[-1], '/releases/os/repodata/repomd.xml')

    async def test_verify_go_with_separate_sumdb_origin(self):
        client = Client(self.cert, resolver=self.resolve)
        go_profile = profile(PROFILES['rocky'] | {'name': 'gomod', 'upstreams': [
            {'id': 'proxy', 'ecosystem': 'go', 'base_url': 'https://repo.test/',
             'module_prefixes': ['golang.org/x/text'],
             'sumdb': {'base_url': 'https://repo.test/sumdb/'}},
        ]})
        await client.verify(go_profile, go_profile['upstreams'][0])
        self.assertEqual(self.observed, ['/golang.org/x/text/@v/list', '/sumdb/latest'])
        self.sumdb_body = b'not-a-sumdb-tree\n'
        with self.assertRaisesRegex(Rejected, 'invalid-go-sumdb-index'):
            await client.verify(go_profile, go_profile['upstreams'][0])
        self.sumdb_status = 500
        with self.assertRaisesRegex(Rejected, 'mirror-sumdb-http-500'):
            await client.verify(go_profile, go_profile['upstreams'][0])

    async def test_untrusted_certificate_sends_no_http_request(self):
        client = Client(resolver=self.resolve)
        value = PROFILES['rocky']
        with self.assertRaisesRegex(Rejected, 'certificate-rejected'):
            await client.verify(value, value['upstreams'][0])
        self.assertEqual(self.observed, [])

    async def test_verify_omits_python311_ssl_shutdown_timeout_and_bounds_timeouts(self):
        client = Client(self.cert, resolver=self.resolve)
        value = PROFILES['rocky']
        seen_kwargs = []
        real_open = mirror.asyncio.open_connection

        async def recording_open(*args, **kwargs):
            seen_kwargs.append(dict(kwargs))
            return await real_open(*args, **kwargs)

        with patch.object(mirror.asyncio, 'open_connection', recording_open):
            with patch.object(mirror.sys, 'version_info', (3, 9, 25)):
                await client.verify(value, value['upstreams'][0])
            self.assertTrue(seen_kwargs)
            self.assertTrue(all('ssl_shutdown_timeout' not in item for item in seen_kwargs))
            seen_kwargs.clear()
            if mirror.sys.version_info >= (3, 11):
                await client.verify(value, value['upstreams'][0])
                self.assertTrue(seen_kwargs)
                self.assertTrue(all(item.get('ssl_shutdown_timeout') == 1 for item in seen_kwargs))

        stalled = asyncio.StreamReader()
        with patch.object(mirror, 'INDEX_TIMEOUT', 0.05), self.assertRaises(asyncio.TimeoutError):
            await index_data(stalled, (200, {}, 10, False))

        async def sink(_chunk):
            pass

        with patch.object(mirror, 'BODY_TIMEOUT', 0.05), self.assertRaises(asyncio.TimeoutError):
            await forward_response(Request('GET', TARGET, {}), stalled, sink, (200, {}, 10, False))

        closed = []

        class SlowSocket:
            def setblocking(self, _flag):
                pass

            def close(self):
                closed.append(True)

        async def never_connect(_sock, _address):
            await asyncio.sleep(10)

        loop = asyncio.get_running_loop()
        destination = route(TARGET, PROFILES)
        with patch.object(mirror, 'CONNECT_TIMEOUT', 0.05), \
             patch.object(mirror.socket, 'socket', return_value=SlowSocket()), \
             patch.object(loop, 'sock_connect', never_connect), \
             self.assertRaises(asyncio.TimeoutError):
            await client.connect(destination)
        self.assertEqual(closed, [True])


class CacheTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.directory = Path(directory.name)
        self.cache = Cache(self.directory, capacity=4 * CHUNK, object_limit=2 * CHUNK, entries=1)
        self.client = Client()
        self.calls = []
        self.data = b'package'

        @asynccontextmanager
        async def upstream(request, destination):
            self.calls.append((destination.url, request.headers))
            reader = asyncio.StreamReader()
            reader.feed_data(self.data)
            reader.feed_eof()
            yield reader, (200, {'content-type': 'application/octet-stream'}, len(self.data), False)

        self.client.fetch = upstream

    async def transfer(self, suffix, *, profiles=PROFILES, fields=(), cache=None):
        target = '/mirror/rocky/os/' + suffix
        chunks = []

        async def sink(chunk):
            chunks.append(chunk)

        await self.client.transfer(parse_request(request(target=target, fields=fields)), route(target, profiles),
                                   sink, self.cache if cache is None else cache)
        return b''.join(chunks)

    async def test_cached_download_is_complete_cross_instance_and_bound_to_policy(self):
        one = await self.transfer('a.rpm')
        second_instance = Cache(self.directory, capacity=4 * CHUNK, object_limit=2 * CHUNK, entries=1)
        self.assertEqual(await self.transfer('a.rpm', cache=second_instance), one)
        self.assertEqual(len(self.calls), 1)
        changed = {'rocky': PROFILES['rocky'] | {'revision': '2'}}
        self.data = b'other'
        self.assertTrue((await self.transfer('a.rpm', profiles=changed)).endswith(b'other'))
        self.assertEqual(self.cache.stats(), (1, len(self.data)))
        self.assertEqual(len(list((self.directory / 'entries').rglob('*.obj'))), 1)

    async def test_indexes_and_ranges_always_reach_upstream(self):
        for _ in range(2):
            await self.transfer('repodata/repomd.xml')
            await self.transfer('a.rpm', fields=('Range: bytes=0-2',))
        self.assertEqual(len(self.calls), 4)
        self.assertEqual(self.cache.stats(), (0, 0))

    async def test_oversized_objects_still_stream_and_expired_objects_refetch(self):
        self.data = b'a' * (2 * CHUNK + 1)
        self.assertTrue((await self.transfer('large.rpm')).endswith(self.data))
        self.assertEqual(self.cache.stats(), (0, 0))
        self.data = b'ordinary'
        self.cache.ttl = 0
        await self.transfer('a.rpm')
        await self.transfer('a.rpm')
        self.assertEqual(len(self.calls), 3)
        self.assertEqual(self.cache.stats(), (0, 0))

    async def test_cancelled_transfer_removes_partial_and_releases_reservation(self):
        self.data = b'a' * (CHUNK + 1)
        started = asyncio.Event()

        async def sink(chunk):
            if len(chunk) == CHUNK:
                started.set()
                await asyncio.Event().wait()

        request_value = parse_request(request(target='/mirror/rocky/os/a.rpm'))
        task = asyncio.create_task(self.client.transfer(request_value, route(request_value.target, PROFILES),
                                                        sink, self.cache))
        await asyncio.wait_for(started.wait(), 2)
        await self.transfer('a.rpm')
        self.assertEqual(self.cache.stats(), (0, 0))
        task.cancel()
        with self.assertRaises(asyncio.CancelledError):
            await task
        self.assertEqual(self.cache.stats(), (0, 0))
        self.assertFalse(list((self.directory / 'entries').rglob('.partial-*')))
        self.assertFalse(list((self.directory / 'entries').rglob('*.obj')))

    def test_lru_eviction_concurrent_reader_and_partial_reclamation(self):
        import fcntl
        cache_a = Cache(self.directory, capacity=1024, object_limit=512, entries=2, ttl=60)
        cache_b = Cache(self.directory, capacity=1024, object_limit=512, entries=2, ttl=60)
        k1 = ('p', 'r1', '', 'https://repo.test/1.rpm', '')
        k2 = ('p', 'r1', '', 'https://repo.test/2.rpm', '')
        k3 = ('p', 'r1', '', 'https://repo.test/3.rpm', '')
        with cache_a.write(k1, (200, {'content-type': 'application/x-rpm'}, 4, False)) as w:
            w.write(b'one!')
        with cache_a.write(k2, (200, {'content-type': 'application/x-rpm'}, 4, False)) as w:
            w.write(b'two!')
        # Refresh k1 via a read so k2 becomes the LRU victim; hold k2 open while k3 evicts it.
        with cache_b.read(k1) as hit:
            self.assertIsNotNone(hit)
            self.assertEqual(hit[1].read(), b'one!')
        with cache_b.read(k2) as open_hit:
            self.assertIsNotNone(open_hit)
            # Re-touch k1 so k2 stays oldest before k3 triggers eviction.
            with cache_a.read(k1) as refresh_hit:
                self.assertIsNotNone(refresh_hit)
            with cache_a.write(k3, (200, {'content-type': 'application/x-rpm'}, 6, False)) as w:
                w.write(b'three!')
            # Open reader on evicted k2 finishes reading intact bytes via POSIX open FD.
            self.assertEqual(open_hit[1].read(), b'two!')
        with cache_b.read(k2) as gone:
            self.assertIsNone(gone)
        with cache_b.read(k1) as kept:
            self.assertIsNotNone(kept)
            self.assertEqual(kept[1].read(), b'one!')
        # Dead unlocked partial is reclaimed while flock-held live partial survives collect().
        shard = next((self.directory / 'entries').iterdir())
        dead = shard / '.partial-99999-dead'
        dead.write_bytes(b'incomplete')
        live = shard / '.partial-99999-live'
        live_fd = os.open(live, os.O_CREAT | os.O_EXCL | os.O_RDWR, 0o600)
        try:
            fcntl.flock(live_fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
            cache_a.collect()
            self.assertFalse(dead.exists())
            self.assertTrue(live.exists())
        finally:
            os.close(live_fd)
        cache_a.collect()
        self.assertFalse(live.exists())

    def test_corrupt_expired_and_readonly_cache_behavior(self):
        cache_rw = Cache(self.directory, capacity=1024, object_limit=512, entries=4, ttl=60)
        cache_ro = Cache(self.directory, capacity=1024, object_limit=512, entries=4, ttl=60, read_only=True)
        key = ('p', 'r1', '', 'https://repo.test/a.rpm', '')
        with cache_rw.write(key, (200, {'etag': '"1"'}, 5, False)) as w:
            w.write(b'hello')
        obj = next((self.directory / 'entries').rglob('*.obj'))
        before_mtime = obj.stat().st_mtime_ns
        # Read-only cache serves warm hits without updating mtime or writing new keys.
        with cache_ro.read(key) as hit:
            self.assertIsNotNone(hit)
            self.assertEqual(hit[0][1], {'etag': '"1"'})
            self.assertEqual(hit[1].read(), b'hello')
        self.assertEqual(obj.stat().st_mtime_ns, before_mtime)
        other = ('p', 'r1', '', 'https://repo.test/b.rpm', '')
        with cache_ro.write(other, (200, {}, 3, False)) as w:
            self.assertIsNone(w)
        self.assertEqual(cache_rw.stats(), (1, 5))
        # Implausible far-future expires_at or truncated body fails closed and is unlinked by rw.
        obj.write_bytes(b'not-json\nhello')
        with cache_ro.read(key) as miss_ro:
            self.assertIsNone(miss_ro)
        self.assertTrue(obj.exists())
        with cache_rw.read(key) as miss_rw:
            self.assertIsNone(miss_rw)
        self.assertFalse(obj.exists())
        # Byte-capacity eviction trims oldest entries until total payload <= capacity.
        tiny = Cache(self.directory, capacity=10, object_limit=8, entries=10, ttl=60)
        for index in range(3):
            k = ('p', 'r1', '', f'https://repo.test/{index}.rpm', '')
            with tiny.write(k, (200, {}, 5, False)) as w:
                w.write(b'12345')
        self.assertEqual(tiny.stats(), (2, 10))

    async def test_ca_identity_isolates_cached_entries(self):
        client_a = Client(ca_identity='a' * 64)
        client_b = Client(ca_identity='b' * 64)
        calls = []
        payloads = [b'from-ca-a', b'from-ca-b']

        @asynccontextmanager
        async def fetch(req, dest):
            body = payloads[len(calls)]
            calls.append((dest.url, body))
            reader = asyncio.StreamReader()
            reader.feed_data(body)
            reader.feed_eof()
            yield reader, (200, {'cache-control': 'public, max-age=3600'}, len(body), False)

        client_a.fetch = fetch
        client_b.fetch = fetch
        shared = Cache(self.directory, capacity=1024, object_limit=512, entries=4, ttl=86400)
        target = '/mirror/rocky/os/pkg.rpm'
        req = parse_request(request(target=target))
        dest = route(target, PROFILES)

        async def run(client):
            out = []
            async def sink(chunk):
                out.append(chunk)
            await client.transfer(req, dest, sink, shared)
            return b''.join(out)

        self.assertTrue((await run(client_a)).endswith(b'from-ca-a'))
        self.assertTrue((await run(client_a)).endswith(b'from-ca-a'))
        self.assertEqual(len(calls), 1)
        self.assertTrue((await run(client_b)).endswith(b'from-ca-b'))
        self.assertEqual(len(calls), 2)
        self.assertTrue((await run(client_b)).endswith(b'from-ca-b'))
        self.assertEqual(len(calls), 2)

    def test_http_cache_control_vary_maven_snapshot_and_go_keys(self):
        # Cache-Control max-age / s-maxage clamping and rejection.
        self.assertEqual(mirror.cache_ttl((200, {'cache-control': 'public, max-age=3600'}, 10, False), 86400), 3600)
        self.assertEqual(mirror.cache_ttl((200, {'cache-control': 'public, max-age=999999'}, 10, False), 300), 300)
        self.assertEqual(mirror.cache_ttl((200, {'cache-control': 's-maxage=600, max-age=3600'}, 10, False), 86400), 600)
        self.assertEqual(mirror.cache_ttl((200, {'cache-control': 'public, max-age="120"'}, 10, False), 86400), 120)
        for bad_cc in ('no-store', 'private, max-age=60', 'no-cache', 'must-revalidate, max-age=60',
                       'max-age=0', 's-maxage=0', 'max-age=-5', 'max-age=abc', 'max-age=',
                       'public, max-age="60', 'max-age=60, no-store'):
            self.assertIsNone(mirror.cache_ttl((200, {'cache-control': bad_cc}, 10, False), 86400), bad_cc)
            self.assertFalse(mirror.cacheable((200, {'cache-control': bad_cc}, 10, False)), bad_cc)
        # Safe vs unsafe Vary headers, including combined duplicate Vary lines.
        self.assertTrue(mirror.cacheable((200, {'vary': 'Accept-Encoding'}, 10, False)))
        self.assertTrue(mirror.cacheable((200, {'vary': 'Accept, Accept-Encoding'}, 10, False)))
        for bad_vary in ('*', 'Origin', 'Accept-Encoding, Cookie', 'Accept-Encoding, *', ''):
            self.assertFalse(mirror.cacheable((200, {'vary': bad_vary}, 10, False)), bad_vary)
        _, dup_vary = mirror.header_lines(
            b'HTTP/1.1 200 OK\r\nVary: Accept-Encoding\r\nVary: Cookie\r\nContent-Length: 5\r\n\r\n'
        )
        self.assertEqual(dup_vary['vary'], 'Accept-Encoding, Cookie')
        self.assertFalse(mirror.cacheable((200, dup_vary, 5, False)))
        # Maven release artifacts cache; Maven -SNAPSHOT and maven-metadata.xml never cache.
        mvn_profiles = {'mvn': profile(PROFILES['rocky'] | {'name': 'mvn', 'upstreams': [
            {'id': 'central', 'ecosystem': 'maven', 'base_url': 'https://repo.test/m2/'},
        ]})}
        req = Request('GET', '', {})
        for cached_path in ('com/example/app/1.0.0/app-1.0.0.jar',
                            'com/example/app/1.0.0/app-1.0.0.pom',
                            'com/example/app/1.0.0/app-1.0.0.jar.sha1'):
            dest = route('/mirror/mvn/central/' + cached_path, mvn_profiles)
            self.assertIsNotNone(mirror.cache_key(req, dest, ca_identity='c' * 64), cached_path)
        for uncached_path in ('com/example/app/1.0-SNAPSHOT/app-1.0-SNAPSHOT.jar',
                              'com/example/app/1.0-SNAPSHOT/app-1.0-20261215.120000-1.jar',
                              'com/example/app/maven-metadata.xml'):
            dest = route('/mirror/mvn/central/' + uncached_path, mvn_profiles)
            self.assertIsNone(mirror.cache_key(req, dest, ca_identity='c' * 64), uncached_path)
        # Go immutable @v/{info,mod,zip} cache; @v/list, @latest, and sumdb/* do not.
        go_profiles = {'gomod': profile(PROFILES['rocky'] | {'name': 'gomod', 'upstreams': [
            {'id': 'proxy', 'ecosystem': 'go', 'base_url': 'https://proxy.test/',
             'module_prefixes': ['golang.org/x/text'],
             'sumdb': {'base_url': 'https://sumdb.test/'}},
        ]})}
        for cached_go in ('golang.org/x/text/@v/v0.14.0.info',
                          'golang.org/x/text/@v/v0.14.0.mod',
                          'golang.org/x/text/@v/v0.14.0.zip'):
            dest = route('/mirror/gomod/proxy/' + cached_go, go_profiles)
            self.assertIsNotNone(mirror.cache_key(req, dest), cached_go)
        for uncached_go in ('golang.org/x/text/@v/list',
                            'golang.org/x/text/@latest',
                            'sumdb/sum.golang.org/latest',
                            'sumdb/sum.golang.org/lookup/golang.org/x/text@v0.14.0'):
            dest = route('/mirror/gomod/proxy/' + uncached_go, go_profiles)
            self.assertIsNone(mirror.cache_key(req, dest), uncached_go)

    def test_inspect_and_prune_respect_age_dry_run_locks_and_symlinks(self):
        import fcntl
        absent = Cache(self.directory / 'absent', capacity=1024, object_limit=512, entries=4, ttl=60)
        empty = absent.inspect()
        self.assertFalse(empty['exists'])
        self.assertEqual((empty['live_count'], empty['total_bytes']), (0, 0))
        self.assertFalse((self.directory / 'absent').exists())
        self.assertEqual(absent.prune(dry_run=True)['removed_count'], 0)
        self.assertFalse((self.directory / 'absent').exists())

        cache = Cache(self.directory / 'managed', capacity=4096, object_limit=512, entries=8, ttl=3600)
        k_old = ('p', 'r1', '', 'https://repo.test/old.rpm', '')
        k_new = ('p', 'r1', '', 'https://repo.test/new.rpm', '')
        k_exp = ('p', 'r1', '', 'https://repo.test/exp.rpm', '')
        with cache.write(k_old, (200, {}, 4, False), ttl=3600) as w:
            w.write(b'old!')
        with cache.write(k_new, (200, {}, 4, False), ttl=3600) as w:
            w.write(b'new!')
        with cache.write(k_exp, (200, {}, 4, False), ttl=1) as w:
            w.write(b'exp!')
        entries_dir = cache.directory / 'entries'
        old_obj = cache._entry_path(mirror_cache_key_id(k_old))
        new_obj = cache._entry_path(mirror_cache_key_id(k_new))
        exp_obj = cache._entry_path(mirror_cache_key_id(k_exp))
        now = time.time() + 10
        os.utime(old_obj, (now - 10 * 86400, now - 10 * 86400))
        os.utime(new_obj, (now - 60, now - 60))
        shard = old_obj.parent
        dead_partial = shard / '.partial-1-dead'
        dead_partial.write_bytes(b'dead')
        live_partial = shard / '.partial-1-live'
        live_fd = os.open(live_partial, os.O_CREAT | os.O_EXCL | os.O_RDWR, 0o600)
        try:
            fcntl.flock(live_fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
            os.write(live_fd, b'live')
            info = cache.inspect(now=now)
            self.assertTrue(info['exists'])
            self.assertEqual(info['live_count'], 2)
            self.assertEqual(info['expired_count'], 1)
            self.assertEqual(info['partial_count'], 2)
            self.assertEqual(info['total_bytes'], info['live_bytes'] + info['expired_bytes'] + info['partial_bytes'])

            preview = cache.prune(older_than_seconds=5 * 86400, dry_run=True, now=now)
            self.assertTrue(preview['dry_run'])
            self.assertEqual(preview['removed_count'], 3)  # old_obj, exp_obj, dead_partial
            self.assertEqual(preview['skipped_locked'], 1)
            self.assertTrue(old_obj.exists() and exp_obj.exists() and dead_partial.exists() and live_partial.exists())

            aged = cache.prune(older_than_seconds=5 * 86400, dry_run=False, now=now)
            self.assertFalse(aged['dry_run'])
            self.assertEqual(aged['removed_count'], 3)
            self.assertEqual(aged['skipped_locked'], 1)
            self.assertFalse(old_obj.exists())
            self.assertFalse(exp_obj.exists())
            self.assertFalse(dead_partial.exists())
            self.assertTrue(new_obj.exists())
            self.assertTrue(live_partial.exists())

            # Busy .gc.lock raises BlockingIOError without unlinking remaining entries.
            gc_fd = os.open(cache.directory / '.gc.lock', os.O_RDWR | os.O_NOFOLLOW)
            try:
                fcntl.flock(gc_fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
                with self.assertRaises(BlockingIOError):
                    cache.prune(dry_run=False, now=now, lock_timeout=0.05)
                self.assertTrue(new_obj.exists())
            finally:
                os.close(gc_fd)

            # Full prune clears remaining live object while keeping locked partial and root dir.
            cleared = cache.prune(dry_run=False, now=now)
            self.assertEqual(cleared['removed_count'], 1)
            self.assertEqual(cleared['skipped_locked'], 1)
            self.assertFalse(new_obj.exists())
            self.assertTrue(live_partial.exists())
            self.assertTrue(cache.directory.is_dir())
        finally:
            os.close(live_fd)
        final = cache.prune(dry_run=False, now=now)
        self.assertEqual(final['removed_count'], 1)
        self.assertFalse(live_partial.exists())
        self.assertEqual(list(entries_dir.iterdir()), [])
        self.assertTrue(cache.directory.is_dir())

        # Symlinked cache root is refused on both inspect() and prune().
        link = self.directory / 'symlinked'
        link.symlink_to(cache.directory)
        with self.assertRaises(OSError):
            Cache(link).inspect()
        with self.assertRaises(OSError):
            Cache(link).prune(dry_run=True)


def mirror_cache_key_id(key):
    import mirror_cache
    return mirror_cache._key_id(list(key))


class ConfinedTransportTests(unittest.IsolatedAsyncioTestCase):
    @unittest.skipUnless(shutil.which('npm'), 'npm client unavailable')
    async def test_npm_install_uses_rewritten_tarball_in_a_fresh_cache(self):
        asyncio.get_running_loop().set_debug(False)
        package = {'name': '@scope/demo', 'version': '1.0.0'}
        content = json.dumps(package).encode()
        output = io.BytesIO()
        with tarfile.open(fileobj=output, mode='w:gz') as archive:
            item = tarfile.TarInfo('package/package.json')
            item.size = len(content)
            archive.addfile(item, io.BytesIO(content))
        tarball = output.getvalue()
        integrity = 'sha512-' + base64.b64encode(hashlib.sha512(tarball).digest()).decode()
        artifact = 'https://files.test/packages/@scope/demo/-/demo-1.0.0.tgz'
        packument = package | {'dist-tags': {'latest': '1.0.0'}, 'versions': {
            '1.0.0': package | {'dist': {'tarball': artifact, 'integrity': integrity}},
        }}
        selected = profile(PROFILES['rocky'] | {'name': 'javascript', 'upstreams': [
            {'id': 'npm', 'ecosystem': 'npm', 'base_url': 'https://repo.test/',
             'artifact_bases': [{'base_url': 'https://files.test/packages/'}]},
        ]})
        fixture = Client()
        seen = []

        @asynccontextmanager
        async def fetch(value, destination):
            seen.append(destination.url)
            payload = tarball if destination.url == artifact else json.dumps(packument).encode()
            reader = asyncio.StreamReader()
            reader.feed_data(payload)
            reader.feed_eof()
            yield reader, (200, {'content-type': 'application/gzip' if destination.url == artifact
                                else 'application/json'}, len(payload), False)

        fixture.fetch = fetch
        from proxy import Traffic
        with tempfile.TemporaryDirectory(prefix='mirror-npm-') as directory:
            root = Path(directory)
            trusted = Proxy(None, Traffic(root, 'npm-fixture'),
                            mirror_profiles={'javascript': selected}, mirror_client=fixture)
            left, right = socket.socketpair()
            left.setblocking(False)
            right.setblocking(False)
            reader, writer = await asyncio.open_connection(sock=right)
            peer = asyncio.create_task(trusted.handle(reader, writer))
            read_ready, write_ready = os.pipe()
            adapter = asyncio.create_task(relay.run(left, write_ready, provider=False, dependency=True))
            try:
                self.assertEqual(await asyncio.wait_for(asyncio.to_thread(os.read, read_ready, 1), 3), b'1')
                env = dict(PATH=os.environ['PATH'], HOME=directory, NO_PROXY='127.0.0.1')
                result = await asyncio.to_thread(subprocess.run, [
                    'npm', 'install', '--ignore-scripts', '--no-audit', '--no-fund', '--no-package-lock', '--fetch-retries=0',
                    '--registry=http://127.0.0.1:18081/mirror/javascript/npm/', '--cache', str(root / 'cache'), '@scope/demo'],
                    cwd=directory, env=env, capture_output=True, text=True, timeout=30)
                self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
                self.assertEqual(json.loads((root / 'node_modules/@scope/demo/package.json').read_text()), package)
                self.assertIn(artifact, seen)
            finally:
                os.close(read_ready)
                writer.close()
                adapter.cancel()
                await asyncio.gather(peer, adapter, return_exceptions=True)

    async def test_trusted_mirror_transport_authorizes_and_drains_the_response(self):
        asyncio.get_running_loop().set_debug(False)
        observed = []
        length = 300_000

        class Upstream:
            async def transfer(self, value, destination, sink, cache):
                observed.append((value.method, destination.url, value.headers))
                await sink(f'HTTP/1.1 200 OK\r\nContent-Length: {length}\r\n\r\n'.encode())
                await sink(b'a' * length)

        class Audit:
            def __getattr__(self, _name):
                return lambda *_args, **_options: None

        proxy = Proxy(None, Audit(), mirror_profiles=PROFILES, mirror_client=Upstream())
        left, right = socket.socketpair()
        left.setblocking(False)
        right.setblocking(False)
        peer_reader, peer_writer = await asyncio.open_connection(sock=right)
        peer = asyncio.create_task(proxy.handle(peer_reader, peer_writer))
        ready_read, ready_write = os.pipe()
        self.addCleanup(os.close, ready_read)
        start_server = asyncio.start_server
        addresses = []

        async def ephemeral(handler, host, port, **kwargs):
            self.assertEqual((host, port), ('127.0.0.1', 18081))
            listener = await start_server(handler, host, 0, **kwargs)
            addresses.append(listener.sockets[0].getsockname())
            return listener

        with patch.object(relay.asyncio, 'start_server', ephemeral):
            running = asyncio.create_task(relay.run(left, ready_write, provider=False, dependency=True))
            try:
                self.assertEqual(await asyncio.wait_for(asyncio.to_thread(os.read, ready_read, 1), 2), b'1')
                for method in ('POST', 'GET'):
                    reader, writer = await asyncio.open_connection(*addresses[0])
                    try:
                        writer.write(request(method, fields=('Authorization: fixture', 'Cookie: fixture')))
                        await writer.drain()
                        response = await asyncio.wait_for(reader.read(), 5)
                        if method == 'POST':
                            self.assertTrue(response.startswith(b'HTTP/1.1 403'))
                        else:
                            self.assertEqual(response.split(b'\r\n\r\n', 1)[1], b'a' * length)
                    finally:
                        writer.close()
                self.assertEqual(observed, [('GET', 'https://repo.test/releases/os/repodata/repomd.xml', {})])
                peer_writer.close()
                await asyncio.wait_for(running, 3)
                with self.assertRaises(ConnectionRefusedError):
                    await asyncio.open_connection(*addresses[0])
            finally:
                peer_writer.close()
                running.cancel()
                await asyncio.gather(running, peer, return_exceptions=True)

    async def test_go_separate_sumdb_and_parent_probes_over_confined_transport(self):
        asyncio.get_running_loop().set_debug(False)
        selected = profile(PROFILES['rocky'] | {'name': 'gomod', 'upstreams': [
            {'id': 'proxy', 'ecosystem': 'go', 'base_url': 'https://proxy.test/',
             'module_prefixes': ['golang.org/x/text'],
             'sumdb': {'base_url': 'https://sumdb.test/'}},
        ]})
        seen = []
        fixture = Client()

        @asynccontextmanager
        async def fetch(_value, destination):
            seen.append(destination.url)
            payload = b'sumdb-record\n'
            reader = asyncio.StreamReader()
            reader.feed_data(payload)
            reader.feed_eof()
            yield reader, (200, {'content-type': 'text/plain'}, len(payload), False)

        fixture.fetch = fetch

        class Audit:
            def __getattr__(self, _name):
                return lambda *_args, **_options: None

        proxy = Proxy(None, Audit(), mirror_profiles={'gomod': selected}, mirror_client=fixture)
        left, right = socket.socketpair()
        left.setblocking(False)
        right.setblocking(False)
        peer_reader, peer_writer = await asyncio.open_connection(sock=right)
        peer = asyncio.create_task(proxy.handle(peer_reader, peer_writer))
        ready_read, ready_write = os.pipe()
        self.addCleanup(os.close, ready_read)
        start_server = asyncio.start_server
        addresses = []

        async def ephemeral(handler, host, port, **kwargs):
            listener = await start_server(handler, host, 0, **kwargs)
            addresses.append(listener.sockets[0].getsockname())
            return listener

        with patch.object(relay.asyncio, 'start_server', ephemeral):
            running = asyncio.create_task(relay.run(left, ready_write, provider=False, dependency=True))
            try:
                self.assertEqual(await asyncio.wait_for(asyncio.to_thread(os.read, ready_read, 1), 2), b'1')
                cases = (
                    ('/mirror/gomod/proxy/sumdb/sum.golang.org/supported', b'HTTP/1.1 200'),
                    ('/mirror/gomod/proxy/golang.org/@v/list', b'HTTP/1.1 404'),
                    ('/mirror/gomod/proxy/golang.org/@v/v1.0.0.zip', b'HTTP/1.1 403'),
                    ('/mirror/gomod/proxy/sumdb/sum.golang.org/lookup/golang.org/x/text@v0.21.0', b'HTTP/1.1 200'),
                )
                for target, prefix in cases:
                    reader, writer = await asyncio.open_connection(*addresses[0])
                    try:
                        writer.write(request('GET', target))
                        await writer.drain()
                        reply = await asyncio.wait_for(reader.read(), 5)
                        self.assertTrue(reply.startswith(prefix), (target, reply))
                    finally:
                        writer.close()
                self.assertEqual(seen, ['https://sumdb.test/lookup/golang.org/x/text@v0.21.0'])
            finally:
                peer_writer.close()
                running.cancel()
                await asyncio.gather(running, peer, return_exceptions=True)

    def test_mirror_header_combining_go_dotdot_npm_tgz_and_rewrite_semaphore(self):
        # Duplicate Cache-Control headers are combined so no-store on the second disables caching.
        _, headers = mirror.header_lines(b'HTTP/1.1 200 OK\r\nCache-Control: public\r\nCache-Control: no-store\r\n\r\n')
        self.assertIn('no-store', headers['cache-control'])
        self.assertFalse(mirror.cacheable((200, headers, 10, False)))
        # go_route rejects '..@v1.0.0' in sumdb lookup.
        upstream = {'ecosystem': 'go', 'module_prefixes': ['github.com/example']}
        with self.assertRaises(mirror.Rejected):
            mirror.go_route(['sumdb', 'sum.golang.org', 'lookup', '..@v1.0.0'], upstream)
        # npm package named foo.tgz is NOT treated as a tarball artifact unless under /-/.
        npm_up = {'ecosystem': 'npm', 'base_url': 'https://registry.npmjs.org/'}
        pkg_route = mirror.Route('p', 'r', npm_up, 'foo.tgz')
        tar_route = mirror.Route('p', 'r', npm_up, 'foo/-/foo-1.0.0.tgz')
        self.assertFalse(mirror.is_npm_tarball(pkg_route))
        self.assertTrue(mirror.is_npm_tarball(tar_route))
        self.assertEqual(mirror.Client().rewrite_limit._value, mirror.MAX_CONCURRENT_REWRITES)


ACLS = [acl_entry('https://docs.test/v2/'), acl_entry('github.com/octo-org/docs-site'),
        acl_entry('https://files.test:8443/archive/')]
ACL_TARGET = '/acl/docs.test/v2/guide/index.html'


class AclRouteTests(unittest.TestCase):
    def test_approved_reads_map_to_exact_https_origins(self):
        cases = {
            ACL_TARGET: 'https://docs.test/v2/guide/index.html',
            '/acl/docs.test/v2': 'https://docs.test/v2',
            '/acl/DOCS.test/v2/': 'https://docs.test/v2/',
            '/acl/raw.githubusercontent.com/octo-org/docs-site/main/README.md':
                'https://raw.githubusercontent.com/octo-org/docs-site/main/README.md',
            '/acl/files.test:8443/archive/a%20b.tar.gz': 'https://files.test:8443/archive/a%20b.tar.gz',
        }
        for target, url in cases.items():
            with self.subTest(target=target):
                destination = mirror.acl_route(target, ACLS)
                self.assertEqual(destination.url, url)
                self.assertEqual(destination.profile, 'acl')
                self.assertEqual(destination.upstream['ecosystem'], 'web')
                self.assertIsNone(destination.upstream['addresses'])

    def test_unapproved_targets_are_refused(self):
        cases = {
            '/acl/docs.test/v1/index.html': 'acl-path-denied',
            '/acl/docs.test/v2-beta/index.html': 'acl-path-denied',
            '/acl/raw.githubusercontent.com/octo-org/docs-site-evil/main/README.md': 'acl-path-denied',
            '/acl/github.com/octo-org/docs-site/pulls': 'acl-path-denied',
            '/acl/api.github.com/repos/octo-org/docs-site': 'acl-path-denied',
            '/acl/docs.test:8443/v2/index.html': 'acl-path-denied',
            '/acl/files.test/archive/x.tar.gz': 'acl-path-denied',
            '/acl/docs.test/v2/index.html?token=secret': 'acl-query-denied',
            '/acl/docs.test/v2/index.html?': 'acl-query-denied',
            '/acl/docs.test/v2/index.html#top': 'acl-query-denied',
            '/acl/docs.test/v2/../v1/index.html': 'acl-path-invalid',
            '/acl/docs.test/v2/%2e%2e/v1/': 'acl-path-invalid',
            '/acl/docs.test/v2/a%2Fb': 'acl-path-invalid',
            '/acl/docs.test/v2//x': 'acl-path-invalid',
            '/acl/docs.test/v2/%0d%0aX:%20y': 'acl-path-invalid',
            '/acl/127.0.0.1/v2/': 'acl-route-denied',
            '/acl/user@docs.test/v2/': 'acl-route-denied',
            '/acl/*.test/v2/': 'acl-route-denied',
            '/acl/': 'acl-route-denied',
            '/acl/docs.test/' + 'a' * 4096: 'acl-route-denied',
        }
        for target, reason in cases.items():
            with self.subTest(target=target[:80]), self.assertRaisesRegex(Rejected, reason):
                mirror.acl_route(target, ACLS)
        with self.assertRaisesRegex(Rejected, 'acl-path-denied'):
            mirror.acl_route(ACL_TARGET, [])

    def test_write_methods_and_bodies_never_reach_an_acl_route(self):
        for data in (request('POST', ACL_TARGET), request('PUT', ACL_TARGET), request('DELETE', ACL_TARGET),
                     request('GET', ACL_TARGET, fields=('Content-Length: 4',))):
            with self.subTest(data=data[:40]), self.assertRaises(Rejected):
                parse_request(data)

    def test_redirects_stay_inside_the_active_acl_set(self):
        archive = mirror.acl_route('/acl/github.com/octo-org/docs-site/archive/refs/heads/main.tar.gz', ACLS)
        followed = mirror.acl_redirect(
            archive, 'https://codeload.github.com/octo-org/docs-site/tar.gz/refs/heads/main')
        self.assertEqual(followed.url, 'https://codeload.github.com/octo-org/docs-site/tar.gz/refs/heads/main')
        relative = mirror.acl_redirect(mirror.acl_route(ACL_TARGET, ACLS), '../other.html')
        self.assertEqual(relative.url, 'https://docs.test/v2/other.html')
        for location in ('https://codeload.github.com/other/repo/tar.gz/main',
                         'https://codeload.github.com/octo-org/docs-site/tar.gz/main?token=x',
                         'http://codeload.github.com/octo-org/docs-site/tar.gz/main',
                         'https://objects.githubusercontent.com/x', '/octo-org/docs-site/settings',
                         'https://127.0.0.1/octo-org/docs-site/', 'https://user@codeload.github.com/octo-org/docs-site/',
                         '//codeload.github.com/octo-org/docs-site/a#b', '', None, 'https://docs.test/v2/é'):
            with self.subTest(location=location), self.assertRaisesRegex(Rejected, 'acl-redirect-denied'):
                mirror.acl_redirect(archive, location)

    def test_acl_responses_are_never_cached(self):
        destination = mirror.acl_route('/acl/files.test:8443/archive/x.zip', ACLS)
        self.assertIsNone(mirror.cache_key(Request('GET', '', {}), destination))

    def test_acl_destination_reports_only_normalized_hosts(self):
        self.assertEqual(mirror.acl_destination('/acl/DOCS.test:8443/x'), ('docs.test', 8443))
        for target in ('/acl/bad host/x', '/acl/127.0.0.1/x', '/mirror/x', '/acl/a\r\nb.test/x'):
            with self.subTest(target=target):
                self.assertEqual(mirror.acl_destination(target), ('', 0))


class AclVerifiedUpstreamTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        asyncio.get_running_loop().set_debug(False)
        if not shutil.which('openssl'):
            self.skipTest('openssl unavailable for the controlled HTTPS fixture')
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.cert = Path(directory.name) / 'cert.pem'
        key = Path(directory.name) / 'key.pem'
        subprocess.run(['openssl', 'req', '-x509', '-newkey', 'ec', '-pkeyopt', 'ec_paramgen_curve:P-256',
                        '-nodes', '-keyout', str(key), '-out', str(self.cert), '-days', '1',
                        '-subj', '/CN=docs.test', '-addext', 'subjectAltName=DNS:docs.test,DNS:files.test'],
                       capture_output=True, check=True, timeout=10)
        context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
        context.load_cert_chain(self.cert, key)
        self.observed = []
        self.location = None
        server = await asyncio.start_server(self.handle, '127.0.0.1', 0, ssl=context)
        self.addAsyncCleanup(server.wait_closed)
        self.addCleanup(server.close)
        self.port = server.sockets[0].getsockname()[1]

    async def handle(self, reader, writer):
        try:
            data = await reader.readuntil(b'\r\n\r\n')
            self.observed.append(data)
            target = data.split(b' ', 2)[1].decode('ascii')
            if target.endswith('/moved.html') and self.location:
                response = f'HTTP/1.1 302 Found\r\nLocation: {self.location}\r\nContent-Length: 0\r\n\r\n'.encode()
            else:
                body = b'acl body ' + target.encode()
                response = f'HTTP/1.1 200 OK\r\nContent-Length: {len(body)}\r\nSet-Cookie: x\r\n\r\n'.encode() + body
            writer.write(response)
            await writer.drain()
        finally:
            writer.close()

    def resolve(self, host, port, scope):
        self.assertIn((host, port, scope), (('docs.test', 443, None), ('files.test', 8443, None)))
        return [(socket.AF_INET, socket.SOCK_STREAM, socket.IPPROTO_TCP, ('127.0.0.1', self.port))]

    async def transfer(self, target, method='GET', fields=()):
        client = Client(self.cert, resolver=self.resolve)
        value = parse_request(request(method, target, fields=fields))
        chunks = []

        async def sink(chunk):
            chunks.append(chunk)

        await client.transfer(value, mirror.acl_route(value.target, ACLS), sink)
        return b''.join(chunks)

    async def test_approved_read_strips_credentials_over_verified_https(self):
        reply = await self.transfer(ACL_TARGET, fields=('Authorization: secret', 'Cookie: secret',
                                                        'Proxy-Authorization: secret', 'Accept: text/html'))
        self.assertEqual(self.observed, [b'GET /v2/guide/index.html HTTP/1.1\r\nHost: docs.test\r\n'
                                         b'Connection: close\r\nAccept-Encoding: identity\r\naccept: text/html\r\n\r\n'])
        self.assertTrue(reply.startswith(b'HTTP/1.1 200 Mirror response\r\n'))
        self.assertNotIn(b'Set-Cookie', reply)
        self.assertTrue(reply.endswith(b'acl body /v2/guide/index.html'))
        head = await self.transfer(ACL_TARGET, method='HEAD')
        self.assertTrue(head.endswith(b'\r\n\r\n'))

    async def test_redirect_inside_the_acl_set_is_followed(self):
        self.location = 'https://files.test:8443/archive/real.tar.gz'
        reply = await self.transfer('/acl/docs.test/v2/moved.html')
        self.assertTrue(reply.endswith(b'acl body /archive/real.tar.gz'))
        self.assertEqual([item.split(b'\r\n')[1] for item in self.observed],
                         [b'Host: docs.test', b'Host: files.test:8443'])

    async def test_redirect_outside_the_acl_set_is_refused(self):
        for location in ('https://files.test:8443/private/x', 'https://docs.test/v2/x?token=1',
                         'https://docs.test/v1/'):
            with self.subTest(location=location):
                self.observed.clear()
                self.location = location
                with self.assertRaisesRegex(Rejected, 'acl-redirect-denied'):
                    await self.transfer('/acl/docs.test/v2/moved.html')
                self.assertEqual(len(self.observed), 1)

    async def test_untrusted_certificate_sends_no_request(self):
        client = Client(resolver=self.resolve)
        with self.assertRaisesRegex(Rejected, 'certificate-rejected'):
            await client.transfer(parse_request(request('GET', ACL_TARGET)), mirror.acl_route(ACL_TARGET, ACLS),
                                  AsyncSink())
        self.assertEqual(self.observed, [])


class AsyncSink:
    async def __call__(self, _data):
        pass


class AclConfinedTransportTests(unittest.IsolatedAsyncioTestCase):
    async def test_proxy_serves_only_approved_acl_reads(self):
        asyncio.get_running_loop().set_debug(False)
        observed = []

        class Upstream:
            async def transfer(self, value, destination, sink, cache):
                observed.append((value.method, destination.url, value.headers))
                await sink(b'HTTP/1.1 200 OK\r\nContent-Length: 2\r\n\r\nok')

        class Audit:
            def __getattr__(self, _name):
                return lambda *_args, **_options: None

        proxy = Proxy(None, Audit(), mirror_profiles={}, mirror_client=Upstream(), acls=ACLS)
        left, right = socket.socketpair()
        left.setblocking(False)
        right.setblocking(False)
        peer_reader, peer_writer = await asyncio.open_connection(sock=right)
        peer = asyncio.create_task(proxy.handle(peer_reader, peer_writer))
        ready_read, ready_write = os.pipe()
        self.addCleanup(os.close, ready_read)
        start_server = asyncio.start_server
        addresses = []

        async def ephemeral(handler, host, port, **kwargs):
            listener = await start_server(handler, host, 0, **kwargs)
            addresses.append(listener.sockets[0].getsockname())
            return listener

        with patch.object(relay.asyncio, 'start_server', ephemeral):
            running = asyncio.create_task(relay.run(left, ready_write, provider=False, dependency=True))
            try:
                self.assertEqual(await asyncio.wait_for(asyncio.to_thread(os.read, ready_read, 1), 2), b'1')
                for method, target, allowed in (
                        ('POST', ACL_TARGET, False), ('GET', '/acl/docs.test/v1/index.html', False),
                        ('GET', '/acl/raw.githubusercontent.com/octo-org/docs-site-evil/x', False),
                        ('GET', ACL_TARGET + '?token=secret', False), ('GET', ACL_TARGET, True)):
                    reader, writer = await asyncio.open_connection(*addresses[0])
                    try:
                        writer.write(request(method, target, fields=('Authorization: fixture',)))
                        await writer.drain()
                        response = await asyncio.wait_for(reader.read(), 5)
                        if allowed:
                            self.assertTrue(response.endswith(b'ok'), response)
                        else:
                            self.assertTrue(response.startswith(b'HTTP/1.1 403'), (target, response))
                    finally:
                        writer.close()
                self.assertEqual(observed, [('GET', 'https://docs.test/v2/guide/index.html', {})])
            finally:
                peer_writer.close()
                running.cancel()
                await asyncio.gather(running, peer, return_exceptions=True)


class TrafficLogTests(unittest.IsolatedAsyncioTestCase):
    """The trusted proxy's session traffic log for mirror and ACL requests."""

    async def asyncSetUp(self):
        asyncio.get_running_loop().set_debug(False)
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.root = Path(directory.name)

    async def run_requests(self, raws, traffic, fail=False):
        class Upstream:
            async def transfer(self, value, destination, sink, cache):
                if fail:
                    raise Rejected('acl-redirect-denied')
                await sink(b'HTTP/1.1 200 Mirror response\r\nContent-Length: 2\r\n\r\nok')

        proxy = Proxy(None, traffic, mirror_profiles=PROFILES, mirror_client=Upstream(), acls=ACLS)
        left, right = socket.socketpair()
        left.setblocking(False)
        right.setblocking(False)
        peer_reader, peer_writer = await asyncio.open_connection(sock=right)
        peer = asyncio.create_task(proxy.handle(peer_reader, peer_writer))
        ready_read, ready_write = os.pipe()
        self.addCleanup(os.close, ready_read)
        start_server = asyncio.start_server
        addresses = []

        async def ephemeral(handler, host, port, **kwargs):
            listener = await start_server(handler, host, 0, **kwargs)
            addresses.append(listener.sockets[0].getsockname())
            return listener

        with patch.object(relay.asyncio, 'start_server', ephemeral):
            running = asyncio.create_task(relay.run(left, ready_write, provider=False, dependency=True))
            try:
                self.assertEqual(await asyncio.wait_for(asyncio.to_thread(os.read, ready_read, 1), 2), b'1')
                for raw in raws:
                    reader, writer = await asyncio.open_connection(*addresses[0])
                    try:
                        writer.write(raw)
                        await writer.drain()
                        await asyncio.wait_for(reader.read(), 5)
                    finally:
                        writer.close()
            finally:
                peer_writer.close()
                running.cancel()
                await asyncio.gather(running, peer, return_exceptions=True)
        return [json.loads(line) for line in traffic.path.read_text().splitlines()]

    async def test_allowed_and_denied_reads_are_recorded_without_raw_input(self):
        traffic = mirror_proxy_traffic(self.root)
        entries = await self.run_requests([
            request('GET', ACL_TARGET, fields=('Authorization: secret-token', 'Cookie: secret-cookie')),
            request('HEAD', TARGET),
            request('GET', '/acl/docs.test/v1/private-path?token=secret-query'),
            request('GET', '/acl/docs.test/v2/x%0d%0aInjected:%20secret-header'),
            request('POST', ACL_TARGET),
            request('GET', '/mirror/unknown/os/secret-path'),
            b'GET /acl/docs.test/v2/a\x01b HTTP/1.1\r\nHost: 127.0.0.1:18081\r\n\r\n',
        ], traffic)
        allowed, mirrored, *denied = entries
        self.assertEqual({key: allowed[key] for key in ('kind', 'id', 'method', 'host', 'port', 'path', 'outcome',
                                                      'status', 'bytes_in', 'reason')},
                         {'kind': 'acl', 'id': ACLS[0]['id'], 'method': 'GET', 'host': 'docs.test', 'port': 443,
                          'path': '/v2/guide/index.html', 'outcome': 'allowed', 'status': 200,
                          'bytes_in': len(b'HTTP/1.1 200 Mirror response\r\nContent-Length: 2\r\n\r\nok'),
                          'reason': ''})
        self.assertGreater(allowed['bytes_out'], 0)
        self.assertEqual((mirrored['kind'], mirrored['id'], mirrored['path'], mirrored['method']),
                         ('mirror', 'rocky/os', '/releases/os/repodata/repomd.xml', 'HEAD'))
        self.assertEqual([(entry['kind'], entry['host'], entry['port'], entry['reason']) for entry in denied], [
            ('acl', 'docs.test', 443, 'acl-query-denied'), ('acl', 'docs.test', 443, 'acl-path-invalid'),
            ('acl', 'docs.test', 443, 'invalid-request-line'), ('mirror', '', 0, 'mirror-profile-unavailable'),
            ('acl', 'docs.test', 443, 'acl-path-invalid')])
        for entry in denied:
            self.assertEqual(set(entry), {'time', 'session', 'kind', 'outcome', 'host', 'port', 'reason'})
            self.assertEqual(entry['outcome'], 'denied')
        text = traffic.path.read_text()
        self.assertEqual(len(text.splitlines()), 7)
        for secret in ('secret', 'Injected', 'private-path', 'token', '\\u0001', 'Authorization'):
            self.assertNotIn(secret, text)
        self.assertEqual(traffic.path.stat().st_mode & 0o777, 0o600)
        reasons = [json.loads(line)['reason'] for line in traffic.denials.read_text().splitlines()]
        self.assertEqual(reasons[:5], [entry['reason'] for entry in denied])

    async def test_failed_reads_keep_the_admitted_route_and_reason(self):
        traffic = mirror_proxy_traffic(self.root)
        [entry] = await self.run_requests([request('GET', ACL_TARGET)], traffic, fail=True)
        self.assertEqual((entry['outcome'], entry['status'], entry['reason'], entry['path']),
                         ('failed', 502, 'acl-redirect-denied', '/v2/guide/index.html'))

    def test_size_limit_ends_with_one_truncation_marker(self):
        from proxy import Traffic
        traffic = Traffic(self.root, 'synthetic-session', limit=400)
        for _ in range(10):
            traffic.denied('acl', 'acl-path-denied', 'docs.test', 443)
        lines = [json.loads(line) for line in traffic.path.read_text().splitlines()]
        self.assertEqual(lines[-1]['outcome'], 'truncated')
        self.assertEqual(lines[-1]['reason'], 'traffic-log-limit')
        self.assertEqual(sum(line['outcome'] == 'truncated' for line in lines), 1)
        self.assertLessEqual(traffic.path.stat().st_size, 400 + 200)
        self.assertEqual(len(traffic.denials.read_text().splitlines()), 10)
        reopened = Traffic(self.root, 'synthetic-session', limit=400)
        reopened.denied('acl', 'acl-path-denied', 'docs.test', 443)
        self.assertEqual(len(traffic.path.read_text().splitlines()), len(lines) + 1)
        self.assertEqual(json.loads(traffic.path.read_text().splitlines()[-1])['outcome'], 'truncated')

    def test_unknown_reasons_and_paths_are_bounded(self):
        from proxy import Traffic, clean_path, reason_code
        self.assertEqual(reason_code('Bad Reason\n'), 'rejected')
        self.assertEqual(reason_code('mirror-index-http-404'), 'mirror-index-http-404')
        self.assertEqual(clean_path('/a\nb?token=x'), '/ab')
        self.assertEqual(len(clean_path('/' + 'a' * 5000)), 512)
        traffic = Traffic(self.root, 'synthetic-session')
        traffic.record('Bad\nReason', 'docs.test', 443)
        self.assertIn('"reason": "rejected"', traffic.denials.read_text())


def mirror_proxy_traffic(root):
    from proxy import Traffic
    return Traffic(root, 'synthetic-session')
