"""Credential-free negative tests for the trusted network boundary."""
import copy
import importlib.util
import json
import os
from pathlib import Path
import socket
import shutil
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parent))
from sandbox_profile import (GUARD, HOST, NARROW_PROFILE, NETWORK, POLICY_FILE, PROFILE, RULES,
                             WIDE_METHOD, WIDE_PROFILE, test_setting)
import policy
import proxy
from revisions import (ELF_MACHINES, GUARD_FILTERS, GUARD_REQUIRED_ABI, GUARD_REVISION, MUX_PROTOCOL,
                       TLS_ENFORCEMENT, linux_architecture)
import mux


class PolicyTests(unittest.TestCase):
    def setUp(self):
        self.value = json.loads(POLICY_FILE.read_text())

    def test_profiles_and_normalization(self):
        policy.validate(self.value, RULES)
        self.assertEqual(policy.hostname(HOST.upper() + '.'), HOST)
        self.assertEqual(len(policy.selected(self.value, NARROW_PROFILE)['destinations']), 1)
        self.assertEqual(len(policy.selected(self.value, WIDE_PROFILE)['destinations']),
                         len(PROFILE.auth[WIDE_METHOD]['hosts']))
        with self.assertRaises(policy.PolicyError):
            policy.selected(self.value, 'missing')

    def test_reject_invalid_policy_fields_and_rules(self):
        for mutate in (
            lambda v: v.update(unknown=True),
            lambda v: v.update(schema_version=True),
            lambda v: v['profiles'][NARROW_PROFILE].update(unknown=True),
            lambda v: v['profiles'][NARROW_PROFILE].update(disable_optional_traffic=False),
            lambda v: v['profiles'][NARROW_PROFILE]['destinations'].clear(),
            lambda v: v['profiles'][NARROW_PROFILE]['destinations'].append({'host': HOST.upper() + '.', 'port': 443}),
            lambda v: v['profiles'][NARROW_PROFILE]['destinations'][0].update(port=80),
            lambda v: v['profiles'][NARROW_PROFILE]['destinations'][0].update(host='*.' + HOST.split('.', 1)[1]),
            lambda v: v['profiles'][NARROW_PROFILE]['destinations'][0].update(host=HOST + '.evil.test'),
            lambda v: v['profiles'][NARROW_PROFILE]['destinations'][0].update(port=True),
            lambda v: v['profiles'][NARROW_PROFILE]['destinations'].append({'host': 'extra.test', 'port': 443}),
            lambda v: v['profiles'][NARROW_PROFILE].update(authentication=WIDE_METHOD),
            lambda v: v['profiles'][NARROW_PROFILE].update(authentication='unknown-method'),
            lambda v: v['profiles'].update(extension={'authentication': WIDE_METHOD, 'disable_optional_traffic': True,
                                                      'destinations': [{'host': HOST, 'port': 443}]}),
        ):
            value = copy.deepcopy(self.value)
            mutate(value)
            with self.subTest(value=value), self.assertRaises(policy.PolicyError):
                policy.validate(value, RULES)

    def test_proxy_side_validation_is_structural(self):
        # The proxy image has no profile; host-side rules are applied before snapshots.
        value = copy.deepcopy(self.value)
        value['profiles'][NARROW_PROFILE]['destinations'].append({'host': 'extra.test', 'port': 443})
        policy.validate(copy.deepcopy(value))
        with self.assertRaises(policy.PolicyError):
            policy.validate(value, RULES)

    def test_authority_grammar_and_no_credentials(self):
        self.assertEqual(proxy.authority(f'CONNECT {HOST.upper()}.:443 HTTP/1.1\r\nHost: {HOST}\r\n\r\n'.encode()),
                         (HOST, 443))
        for target in (f'user:secret@{HOST}:443', f'{HOST}:0443',
                       f'{HOST}:0', f'{HOST}:65536',
                       '127.0.0.1:443', '[::1]:443', HOST.replace('.', '%2e', 1) + ':443',
                       f'{HOST}..:443', '*.' + HOST.split('.', 1)[1] + ':443',
                       f'{HOST}:443/path?token=secret', f'{HOST}:443\x00'):
            with self.subTest(target=target), self.assertRaises(proxy.Rejected) as caught:
                proxy.authority(f'CONNECT {target} HTTP/1.1\r\n\r\n'.encode())
            self.assertEqual(caught.exception.host, '')
        for request in (f'GET https://{HOST} HTTP/1.1\r\n\r\n'.encode(),
                        f'CONNECT {HOST}:443 HTTP/1.1\r\nContent-Length: 5\r\n\r\n'.encode(),
                        f'CONNECT {HOST}:443 HTTP/1.1\r\nProxy-Authorization: secret\r\n\r\n'.encode()):
            with self.assertRaises(proxy.Rejected):
                proxy.authority(request)

    def test_address_classification(self):
        for network in policy.SPECIAL_NETWORKS:
            self.assertFalse(policy.public_address(str(network.network_address)))
            self.assertFalse(policy.public_address(str(network.broadcast_address)))
        for address in ('127.0.0.1', '10.0.0.1', '172.16.0.1', '192.168.0.1',
                        '169.254.169.254', '100.64.0.1', '0.0.0.0', '192.0.2.1',
                        '224.0.0.1', '240.0.0.1', '::1', '::', 'fc00::1', 'fe80::1',
                        '2001:db8::1', 'ff02::1', '::ffff:8.8.8.8', '64:ff9b::808:808',
                        '2002:0808:0808::1'):
            with self.subTest(address=address):
                self.assertFalse(policy.public_address(address))
        self.assertTrue(policy.public_address('1.1.1.1'))
        self.assertTrue(policy.public_address('2606:4700:4700::1111'))

    def test_dns_mixed_rebinding_and_single_resolution(self):
        public = (socket.AF_INET, socket.SOCK_STREAM, socket.IPPROTO_TCP, '', ('1.1.1.1', 443))
        private = (socket.AF_INET, socket.SOCK_STREAM, socket.IPPROTO_TCP, '', ('127.0.0.1', 443))
        with patch('socket.getaddrinfo', return_value=[public]) as resolver:
            result = proxy.resolve('allowed.test', 443)
            self.assertEqual(result[0][-1], ('1.1.1.1', 443))
            self.assertEqual(resolver.call_count, 1)
        for answers in ([public, private], [private], []):
            with patch('socket.getaddrinfo', return_value=answers), self.assertRaises(proxy.Rejected):
                proxy.resolve('allowed.test', 443)
        with patch('socket.getaddrinfo', side_effect=socket.gaierror()), self.assertRaises(proxy.Rejected) as caught:
            proxy.resolve('allowed.test', 443)
        self.assertEqual(caught.exception.reason, 'dns-failure')

    def test_explicit_exception_cannot_broaden_address(self):
        profile = {'authentication': 'custom', 'disable_optional_traffic': True,
                   'destinations': [{'host': 'local.test', 'port': 8443, 'addresses': ['127.0.0.1']}]}
        self.value['profiles']['local-provider'] = profile
        policy.validate(self.value, RULES)
        local = (socket.AF_INET, socket.SOCK_STREAM, socket.IPPROTO_TCP, '', ('127.0.0.1', 8443))
        with patch('socket.getaddrinfo', return_value=[local]):
            self.assertEqual(proxy.resolve('local.test', 8443, ['127.0.0.1'])[0][-1], local[-1])
            with self.assertRaises(proxy.Rejected):
                proxy.resolve('local.test', 8443, ['127.0.0.2'])

    def test_mount_overlap(self):
        parent = Path('/workspace')
        self.assertTrue(policy.overlaps(parent, parent / 'policy.json'))
        self.assertTrue(policy.overlaps(parent / 'policy.json', parent))
        self.assertFalse(policy.overlaps(parent, Path('/workspace-other/policy.json')))

    def test_trusted_paths_and_immutable_snapshot(self):
        native = test_setting('TEST_STATE_ROOT', str(Path.home()))
        if any(p.stat().st_mode & 0o022 for p in (Path(native), *Path(native).parents)):
            self.skipTest('native protected ancestors required; run tests/run-runtime.sh --network-policy')
        with tempfile.TemporaryDirectory(prefix='policy-test-', dir=native) as directory:
            root = Path(directory)
            install = root / 'installed'
            (install / 'network').mkdir(parents=True)
            for source in list(NETWORK.glob('*.py')) + [NETWORK / 'resolv.conf']:
                shutil.copyfile(source, install / 'network' / source.name)
            (install / 'agent/policies').mkdir(parents=True)
            shutil.copyfile(NETWORK.parent / 'agent/profile.json', install / 'agent/profile.json')
            shutil.copyfile(POLICY_FILE, install / 'agent/policies/default.json')
            import hashlib, struct
            binary_dir = install / 'network/bin'
            binary_dir.mkdir()
            # Synthetic ELF metadata fixture; preflight never executes it.
            elf = bytearray(64)
            elf[:6] = b'\x7fELF\x02\x01'
            struct.pack_into('<H', elf, 18, ELF_MACHINES[linux_architecture(os.uname().machine)])
            struct.pack_into('<Q', elf, 32, 64)
            struct.pack_into('<HH', elf, 54, 56, 0)
            guard = binary_dir / GUARD
            guard.write_bytes(elf)
            guard.chmod(0o500)
            (binary_dir / (GUARD + '.sha256')).write_text(hashlib.sha256(elf).hexdigest() + '  ' + GUARD + '\n')
            (install / PROFILE.wrapper).write_text('protected fixture')
            (install / 'launcher').mkdir(mode=0o755)
            for relative in ('launcher/core.sh', 'agent/launcher.sh'):
                (install / relative).write_text('protected fixture')
            policy_file = install / 'policy.json'
            policy_file.write_text(json.dumps(self.value))
            workspace = root / 'workspace'
            workspace.mkdir()
            runtime = root / 'runtime'
            runtime.mkdir(mode=0o700)
            session = runtime / 'session'
            session.mkdir(mode=0o700)
            command = [sys.executable, '-I', str(install / 'network/control.py'), 'snapshot',
                       '--installation', str(install), '--writable', str(workspace),
                       '--policy', str(policy_file), '--profile', NARROW_PROFILE,
                       '--proxy-image', 'sha256:' + 'a' * 64,
                       '--runtime', str(runtime), '--session', str(session)]
            result = subprocess.run(command, capture_output=True, text=True)
            self.assertEqual(result.returncode, 0, result.stderr)
            manifest = json.loads((session / 'config/manifest.json').read_text())
            self.assertEqual(manifest['sha256'], hashlib.sha256(elf).hexdigest())
            self.assertEqual(manifest['protocol'], MUX_PROTOCOL)
            self.assertEqual(manifest['tls_enforcement'], TLS_ENFORCEMENT)
            self.assertEqual(manifest['session'], session.name)
            # The agent mounts the protected network/resolv.conf; no per-session copy.
            self.assertEqual(sorted(path.name for path in session.iterdir()), ['config', 'logs', 'transport'])
            # Project ACLs ride on the mirror snapshot: a validated, read-only copy
            # bound into the manifest and the policy identity (project-egress-acl).
            import mirror_policy
            acl_session = runtime / 'session-acl'
            acl_session.mkdir(mode=0o700)
            (acl_session / 'mirror.json').write_text('{"schema": 1, "profiles": {}}')
            acls = {'schema': 1, 'acls': [mirror_policy.acl_entry('https://docs.test/v2/')],
                    'tunnels': [mirror_policy.tunnel_entry('granted.test')]}
            (acl_session / 'acl.json').write_text(json.dumps(acls))
            mirror_command = [sys.executable, '-I', str(install / 'network/control.py'), 'snapshot',
                              '--installation', str(install), '--writable', str(workspace), '--mode', 'mirror',
                              '--proxy-image', 'sha256:' + 'a' * 64, '--runtime', str(runtime),
                              '--session', str(acl_session), '--mirror-config', str(acl_session / 'mirror.json'),
                              '--acl-config', str(acl_session / 'acl.json')]
            result = subprocess.run(mirror_command, capture_output=True, text=True)
            self.assertEqual(result.returncode, 0, result.stderr)
            copied = (acl_session / 'config/acl.json').read_bytes()
            self.assertEqual((acl_session / 'config/acl.json').stat().st_mode & 0o777, 0o400)
            acl_manifest = json.loads((acl_session / 'config/manifest.json').read_text())
            self.assertEqual(acl_manifest['acl'], hashlib.sha256(copied).hexdigest())
            self.assertEqual(acl_manifest['mirror_cache'], '')
            self.assertTrue(result.stdout.rstrip().endswith(' acl=' + acl_manifest['acl']), result.stdout)
            # The tunnel grants are part of the validated copy that acl=<sha> binds.
            self.assertEqual(json.loads(copied)['tunnels'], acls['tunnels'])
            # Trusted mirror cache: rw/ro manifest binding and strict overlap/permission checks.
            mirror_cache = root / 'mirror-cache'
            mirror_cache.mkdir(mode=0o700)
            for label, extra_flags, expected_mode in (
                ('session-cache-rw', ['--mirror-cache', str(mirror_cache)], 'rw'),
                ('session-cache-ro', ['--mirror-cache', str(mirror_cache), '--mirror-cache-readonly'], 'ro'),
            ):
                cache_session = runtime / label
                cache_session.mkdir(mode=0o700)
                (cache_session / 'mirror.json').write_text('{"schema": 1, "profiles": {}}')
                cache_cmd = [sys.executable, '-I', str(install / 'network/control.py'), 'snapshot',
                             '--installation', str(install), '--writable', str(workspace), '--mode', 'mirror',
                             '--proxy-image', 'sha256:' + 'a' * 64, '--runtime', str(runtime),
                             '--session', str(cache_session), '--mirror-config', str(cache_session / 'mirror.json'),
                             *extra_flags]
                res_cache = subprocess.run(cache_cmd, capture_output=True, text=True)
                self.assertEqual(res_cache.returncode, 0, res_cache.stderr)
                self.assertEqual(json.loads((cache_session / 'config/manifest.json').read_text())['mirror_cache'],
                                 expected_mode)
            loose_cache = root / 'loose-cache'
            loose_cache.mkdir(mode=0o755)
            loose_cache.chmod(0o755)
            link_cache = root / 'link-cache'
            link_cache.symlink_to(mirror_cache)
            ws_cache = workspace / 'cache'
            ws_cache.mkdir(mode=0o700)
            rt_cache = runtime / 'cache'
            rt_cache.mkdir(mode=0o700)
            mirror_preflight = [sys.executable, '-I', str(install / 'network/control.py'), 'preflight',
                                '--installation', str(install), '--writable', str(workspace), '--mode', 'mirror',
                                '--proxy-image', 'sha256:' + 'a' * 64, '--runtime', str(runtime)]
            for bad_args in (
                ['--mirror-cache', str(loose_cache)],
                ['--mirror-cache', str(link_cache)],
                ['--mirror-cache', str(ws_cache)],
                ['--mirror-cache', str(rt_cache)],
                ['--mirror-cache', str(install)],
                ['--mirror-cache-readonly'],
            ):
                rej = subprocess.run([*mirror_preflight, *bad_args], capture_output=True, text=True)
                self.assertNotEqual(rej.returncode, 0, f'expected failure for {bad_args}')
            offline_bad = subprocess.run([sys.executable, '-I', str(install / 'network/control.py'), 'preflight',
                                          '--installation', str(install), '--writable', str(workspace),
                                          '--mode', 'offline', '--mirror-cache', str(mirror_cache)],
                                         capture_output=True, text=True)
            self.assertNotEqual(offline_bad.returncode, 0)
            no_mirror_snap = runtime / 'session-cache-no-mirror'
            no_mirror_snap.mkdir(mode=0o700)
            rej_nomirror = subprocess.run([*command[:10], '--session', str(no_mirror_snap),
                                           '--mirror-cache', str(mirror_cache)],
                                          capture_output=True, text=True)
            self.assertNotEqual(rej_nomirror.returncode, 0)
            widened = {'schema': 1, 'acls': [dict(acls['acls'][0], routes=[
                {'host': 'docs.test', 'port': 443, 'prefix': '/'}])]}
            bad_tunnels = [[{'id': '00000000', 'host': 'granted.test'}],
                           [dict(acls['tunnels'][0], host='140.82.112.3')],
                           [dict(acls['tunnels'][0], port=8443)],
                           [acls['tunnels'][0], acls['tunnels'][0]], {}]
            for name, content, extra in (('session-widened', widened, ()),
                                         ('session-no-mirror', acls, ('--mirror-config',)),
                                         *((f'session-bad-tunnels-{index}', dict(acls, tunnels=value), ())
                                           for index, value in enumerate(bad_tunnels))):
                with self.subTest(case=name):
                    other = runtime / name
                    other.mkdir(mode=0o700)
                    (other / 'mirror.json').write_text('{"schema": 1, "profiles": {}}')
                    (other / 'acl.json').write_text(json.dumps(content))
                    command_copy = [str(other / Path(item).name) if item.startswith(str(acl_session) + '/') else
                                    str(other) if item == str(acl_session) else item for item in
                                    (str(part) for part in mirror_command)]
                    if extra:
                        index = command_copy.index('--mirror-config')
                        del command_copy[index:index + 2]
                    rejected = subprocess.run(command_copy, capture_output=True, text=True)
                    self.assertNotEqual(rejected.returncode, 0)
                    self.assertFalse((other / 'config/acl.json').exists())
            preflight = command.copy()
            preflight[3] = 'preflight'
            for target in ('/', '/tmp', '/tmp/child', '/run/nested', '/var/tmp/child'):
                rejected = subprocess.run([*preflight, '--mount-target', target], capture_output=True, text=True)
                self.assertNotEqual(rejected.returncode, 0, target)
                self.assertIn('reserved private IPC hierarchy', rejected.stderr)
            # The shared launcher core and the agent part must be protected files.
            for relative in ('launcher/core.sh', 'agent/launcher.sh'):
                with self.subTest(launcher_file=relative):
                    (install / relative).chmod(0o666)
                    rejected = subprocess.run(preflight, capture_output=True, text=True)
                    self.assertNotEqual(rejected.returncode, 0)
                    self.assertIn(relative, rejected.stderr)
                    (install / relative).chmod(0o644)
            guard.chmod(0o700)
            guard.write_bytes(bytes(elf) + b'tampered')
            rejected = subprocess.run(preflight, capture_output=True, text=True)
            self.assertNotEqual(rejected.returncode, 0)
            self.assertIn('bootstrap digest mismatch', rejected.stderr)
            guard.write_bytes(elf)
            original = (session / 'config/policy.json').read_bytes()
            policy_file.write_text('{}')
            self.assertEqual((session / 'config/policy.json').read_bytes(), original)
            self.assertEqual((session / 'config/policy.json').stat().st_mode & 0o777, 0o400)
            alias = workspace / 'alias.json'
            alias.symlink_to(policy_file)
            with self.assertRaises(policy.PolicyError):
                policy.trusted_path(alias, [workspace])
            for writable in (install, root, Path('/')):
                with self.assertRaises(policy.PolicyError):
                    policy.trusted_path(policy_file, [writable])
            policy_file.chmod(0o666)
            with self.assertRaises(policy.PolicyError):
                policy.trusted_path(policy_file)
            policy_file.chmod(0o600)
            install.chmod(0o777)
            with self.assertRaises(policy.PolicyError):
                policy.trusted_path(policy_file)

    def test_json_duplicate_keys_and_audit_redaction(self):
        with tempfile.TemporaryDirectory() as directory:
            file = Path(directory) / 'policy.json'
            file.write_text('{"schema_version":1,"schema_version":2}')
            with self.assertRaises(policy.PolicyError):
                policy.load(file)
            audit = proxy.Traffic(Path(directory), 'synthetic-session')
            secret_request = b'CONNECT user:secret@allowed.test:443 HTTP/1.1\r\nAuthorization: secret\r\n\r\n'
            with self.assertRaises(proxy.Rejected) as caught:
                proxy.authority(secret_request)
            audit.denied('connect', caught.exception.reason, caught.exception.host, caught.exception.port)
            for path in (audit.denials, audit.path):
                entry = path.read_text()
                self.assertNotIn('secret', entry)
                self.assertNotIn('Authorization', entry)
                self.assertEqual(path.stat().st_mode & 0o777, 0o600)
            entry = audit.denials.read_text()
            with patch.object(proxy, 'DENIAL_LIMIT', 1):
                audit.record('second-record')
            self.assertEqual(audit.denials.read_text(), entry)


class AsyncProxyTests(unittest.IsolatedAsyncioTestCase):
    async def test_invalid_transport_handshake_is_rejected_without_dns(self):
        import asyncio
        class Audit:
            def __init__(self):
                self.records = []
            def record(self, *args):
                self.records.append(args)
        audit = Audit()
        instance = proxy.Proxy({'destinations': [{'host': 'allowed.test', 'port': 443}]}, audit)
        server = await asyncio.start_server(instance.handle, '127.0.0.1', 0, limit=proxy.MAX_HEADER)
        reader, writer = await asyncio.open_connection('127.0.0.1', server.sockets[0].getsockname()[1])
        with patch('proxy.resolve') as resolver:
            writer.write(b'CONNECT allowed.test:443 HTTP/1.1\r\nX: ' + b'a' * 20000 + b'\r\n\r\n')
            await writer.drain()
            response = await asyncio.wait_for(reader.read(), 2)
            self.assertEqual(response, mux.MAGIC)
            resolver.assert_not_called()
        self.assertEqual(audit.records[0][0], 'transport-unavailable')
        writer.close()
        await writer.wait_closed()
        server.close()
        await server.wait_closed()

    async def test_unapproved_host_never_reaches_dns(self):
        instance = proxy.Proxy({'destinations': [{'host': 'allowed.test', 'port': 443}]}, None)
        for host, port in (('allowed.test.evil.test', 443), ('allowed.test', 80), ('127.0.0.1', 443)):
            with patch('proxy.resolve') as resolver, self.assertRaises(proxy.Rejected):
                await instance.connect(host, port)
            resolver.assert_not_called()

    async def test_connection_uses_validated_numeric_address(self):
        # Exercise actual socket path without contacting an external endpoint.
        import asyncio
        server = await asyncio.start_server(lambda r, w: w.close(), '127.0.0.1', 0)
        port = server.sockets[0].getsockname()[1]
        instance = proxy.Proxy({'destinations': [{'host': 'local.test', 'port': port, 'addresses': ['127.0.0.1']}]}, None)
        answers = [(socket.AF_INET, socket.SOCK_STREAM, socket.IPPROTO_TCP, ('127.0.0.1', port))]
        with patch('proxy.resolve', return_value=answers) as resolver, patch('socket.getaddrinfo', side_effect=AssertionError('second DNS lookup')):
            _, writer = await instance.connect('local.test', port)
            writer.close()
            await writer.wait_closed()
        self.assertEqual(resolver.call_count, 1)
        server.close()
        await server.wait_closed()

    async def test_unsupported_address_family_falls_through_to_next_validated_address(self):
        # Kernel without IPv6 (ipv6.disable=1): AAAA answers must not abort the tunnel.
        import asyncio
        import errno
        server = await asyncio.start_server(lambda r, w: w.close(), '127.0.0.1', 0)
        port = server.sockets[0].getsockname()[1]
        instance = proxy.Proxy({'destinations': [{'host': 'local.test', 'port': port, 'addresses': ['127.0.0.1']}]}, None)
        ipv6 = (socket.AF_INET6, socket.SOCK_STREAM, socket.IPPROTO_TCP, ('2001:db8::1', port, 0, 0))
        ipv4 = (socket.AF_INET, socket.SOCK_STREAM, socket.IPPROTO_TCP, ('127.0.0.1', port))
        real = socket.socket
        created = []
        def without_ipv6(family=socket.AF_INET, *args, **kwargs):
            created.append(family)
            if family == socket.AF_INET6:
                raise OSError(errno.EAFNOSUPPORT, 'Address family not supported by protocol')
            return real(family, *args, **kwargs)
        with patch('socket.socket', side_effect=without_ipv6), \
                patch('socket.getaddrinfo', side_effect=AssertionError('second DNS lookup')):
            with patch('proxy.resolve', return_value=[ipv6, ipv4]) as resolver:
                _, writer = await instance.connect('local.test', port)
                writer.close()
                await writer.wait_closed()
            self.assertEqual(resolver.call_count, 1)
            self.assertEqual(created[:2], [socket.AF_INET6, socket.AF_INET])
            with patch('proxy.resolve', return_value=[ipv6]), self.assertRaises(proxy.Rejected) as caught:
                await instance.connect('local.test', port)
            self.assertEqual(caught.exception.reason, 'upstream-unavailable')
        server.close()
        await server.wait_closed()


class TLSManifestTests(unittest.TestCase):
    def test_required_enforcement_identity(self):
        manifest = {'policy': 'fixture-policy', 'profile': NARROW_PROFILE, 'session': 'fixture',
                    'protocol': MUX_PROTOCOL, 'revision': GUARD_REVISION, 'required_abi': GUARD_REQUIRED_ABI,
                    'filter': GUARD_FILTERS[os.uname().machine], 'sha256': 'a' * 64,
                    'tls_enforcement': TLS_ENFORCEMENT}
        proxy.validate_manifest(manifest, 'fixture-policy', NARROW_PROFILE, 'fixture')
        for value in (None, '', 'old', True, 'tls-clienthello-sni-v1'):
            changed = manifest.copy()
            if value is None:
                del changed['tls_enforcement']
            else:
                changed['tls_enforcement'] = value
            with self.subTest(value=value), self.assertRaises(ValueError):
                proxy.validate_manifest(changed, 'fixture-policy', NARROW_PROFILE, 'fixture')

        for arch, other in (('x86_64', 'aarch64'), ('aarch64', 'x86_64')):
            with self.subTest(arch=arch), patch.object(proxy.os, 'uname') as uname:
                uname.return_value.machine = arch
                proxy.validate_manifest(manifest | {'filter': GUARD_FILTERS[arch]}, 'fixture-policy', NARROW_PROFILE, 'fixture')
                with self.assertRaises(ValueError):
                    proxy.validate_manifest(manifest | {'filter': GUARD_FILTERS[other]}, 'fixture-policy', NARROW_PROFILE, 'fixture')

    def test_ipv6_site_local_is_denied_as_public(self):
        for address in ('fec0::1', 'fec0:0:0:ffff::1', 'feff::1'):
            with self.subTest(address=address):
                self.assertFalse(policy.public_address(address))

    def test_open_mirror_cache_manifest_and_env_binding(self):
        import mirror_cache
        with tempfile.TemporaryDirectory() as raw:
            base = Path(raw)
            logs_dir = base / 'logs'
            logs_dir.mkdir(mode=0o700)
            cache_dir = base / 'cache'
            cache_dir.mkdir(mode=0o700)
            # Persistent rw mode.
            rw = proxy.open_mirror_cache({'mirror_cache': 'rw'},
                                         {'EGRESS_MIRROR_CACHE': str(cache_dir)},
                                         logs_dir=logs_dir, cache_dir=cache_dir)
            self.assertEqual(rw.directory, cache_dir)
            self.assertFalse(rw.read_only)
            self.assertEqual((rw.capacity, rw.object_limit, rw.entry_limit, rw.ttl),
                             (mirror_cache.PERSISTENT_CAPACITY, mirror_cache.PERSISTENT_OBJECT_LIMIT,
                              mirror_cache.PERSISTENT_ENTRIES, mirror_cache.PERSISTENT_TTL))
            # Persistent ro mode.
            ro = proxy.open_mirror_cache({'mirror_cache': 'ro'},
                                         {'EGRESS_MIRROR_CACHE': str(cache_dir), 'EGRESS_MIRROR_CACHE_RO': '1'},
                                         logs_dir=logs_dir, cache_dir=cache_dir)
            self.assertTrue(ro.read_only)
            # Ephemeral fallback when unset or empty.
            ephemeral = proxy.open_mirror_cache({}, {}, logs_dir=logs_dir, cache_dir=cache_dir)
            self.assertEqual(ephemeral.directory, logs_dir / 'cache')
            self.assertFalse(ephemeral.read_only)
            self.assertEqual((ephemeral.capacity, ephemeral.object_limit, ephemeral.entry_limit, ephemeral.ttl),
                             (mirror_cache.EPHEMERAL_CAPACITY, mirror_cache.EPHEMERAL_OBJECT_LIMIT,
                              mirror_cache.EPHEMERAL_ENTRIES, mirror_cache.EPHEMERAL_TTL))
            # Mismatches fail closed.
            for manifest, env in (
                ({'mirror_cache': 'rw'}, {}),
                ({'mirror_cache': 'rw'}, {'EGRESS_MIRROR_CACHE': str(cache_dir), 'EGRESS_MIRROR_CACHE_RO': '1'}),
                ({'mirror_cache': 'ro'}, {'EGRESS_MIRROR_CACHE': str(cache_dir)}),
                ({'mirror_cache': ''}, {'EGRESS_MIRROR_CACHE': str(cache_dir)}),
                ({}, {'EGRESS_MIRROR_CACHE_RO': '1'}),
                ({'mirror_cache': 'invalid'}, {'EGRESS_MIRROR_CACHE': str(cache_dir)}),
                ({'mirror_cache': 'rw'}, {'EGRESS_MIRROR_CACHE': '/wrong'}),
            ):
                with self.subTest(manifest=manifest, env=env), self.assertRaises(ValueError):
                    proxy.open_mirror_cache(manifest, env, logs_dir=logs_dir, cache_dir=cache_dir)
            # Symlink or missing cache directory fails closed.
            missing = base / 'missing'
            with self.assertRaises(ValueError):
                proxy.open_mirror_cache({'mirror_cache': 'rw'},
                                        {'EGRESS_MIRROR_CACHE': str(missing)},
                                        logs_dir=logs_dir, cache_dir=missing)
            link = base / 'link'
            link.symlink_to(cache_dir)
            with self.assertRaises(ValueError):
                proxy.open_mirror_cache({'mirror_cache': 'rw'},
                                        {'EGRESS_MIRROR_CACHE': str(link)},
                                        logs_dir=logs_dir, cache_dir=link)
