"""Project egress ACL rules and the host ACL store with synthetic inputs."""

from contextlib import redirect_stderr, redirect_stdout
import io
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
import unittest.mock

from sandbox_profile import ROOT, env as setting, test_setting

sys.path.insert(0, str(ROOT / 'setup'))
import acl  # noqa: E402
import common  # noqa: E402
from common import SetupError  # noqa: E402
import mirror_policy  # noqa: E402
from mirror_policy import acl_entry, acl_match, acl_snapshot, tunnel_entry  # noqa: E402
from policy import PolicyError  # noqa: E402


class RuleTests(unittest.TestCase):
    def test_rejected_rule_shapes_name_the_violated_rule(self):
        cases = {
            '*.github.com': 'wildcard',
            'https://*.github.com/': 'wildcard',
            'https://github.com/a*/': 'wildcard',
            'http://example.org/': 'https',
            'ftp://example.org/': 'https',
            'example.org/docs/': 'https://',
            'https://10.0.0.1/': 'IP literal',
            'https://[::1]/': 'IP literal',
            'https://[2001:db8::1]:8443/': 'IP literal',
            'https://1.2.3/': 'IP literal',
            'https://user@example.org/a?b': 'credentials',
            'https://user:secret@example.org/': 'credentials',
            'https://example.org/a?b': 'query',
            'https://example.org/a?': 'query',
            'https://example.org/a#b': 'fragment',
            'https://example.org/a/./b/': 'dot segment',
            'https://example.org/a/../b/': 'dot segment',
            'https://example.org/a/%2e%2e/b/': 'percent-encoding',
            'https://example.org/a/%2F/': 'percent-encoding',
            'https://example.org/a/%41/': 'percent-encoding',
            'https://example.org/a/%0a/': 'percent-encoding',
            'https://example.org/a/%0A/': 'percent-encoding',
            'https://example.org/a/%zz/': 'percent-encoding',
            'https://example.org/a//b/': 'empty segments',
            'https://example.org/a\\b/': 'backslash',
            'https://example.org/a b/': 'spaces',
            'https://example.org/café/': 'ASCII',
            'https://example.org:0/': 'port',
            'https://example.org:65536/': 'port',
            'https://example.org:08/': 'port',
            'https://localhost/': 'DNS host',
            'https://exa_mple.org/': 'DNS host',
            'github.com/owner': 'https://',
            'github.com/owner/repo/extra': 'https://',
            'github.com/-owner/repo': 'GitHub preset',
            'github.com/owner/..': 'GitHub preset',
            '': 'printable ASCII',
            'https://example.org/' + 'a' * 1100: 'printable ASCII',
        }
        for rule, message in cases.items():
            with self.subTest(rule=rule), self.assertRaisesRegex(PolicyError, message):
                acl_entry(rule)

    def test_canonical_rules_and_routes(self):
        self.assertEqual(acl_entry('https://Docs.Example.org/v2')['routes'],
                         [{'host': 'docs.example.org', 'port': 443, 'prefix': '/v2/'}])
        self.assertEqual(acl_entry('https://docs.example.org:443/v2/')['rule'], 'https://docs.example.org/v2/')
        entry = acl_entry('https://docs.example.org:8443/a%20b/')
        self.assertEqual(entry['rule'], 'https://docs.example.org:8443/a%20b/')
        self.assertEqual(entry['routes'], [{'host': 'docs.example.org', 'port': 8443, 'prefix': '/a%20b/'}])
        self.assertEqual(acl_entry('https://docs.example.org')['routes'][0]['prefix'], '/')
        self.assertRegex(entry['id'], '^[a-f0-9]{8}$')
        self.assertEqual(entry['id'], acl_entry('HTTPS://docs.example.org:8443/a%20b')['id'])

    def test_github_preset_expands_to_exactly_three_repository_routes(self):
        entry = acl_entry('github.com/octo-org/docs-site')
        self.assertEqual(entry['rule'], 'github.com/octo-org/docs-site')
        self.assertEqual(entry['routes'], [
            {'host': 'raw.githubusercontent.com', 'port': 443, 'prefix': '/octo-org/docs-site/'},
            {'host': 'github.com', 'port': 443, 'prefix': '/octo-org/docs-site/archive/'},
            {'host': 'codeload.github.com', 'port': 443, 'prefix': '/octo-org/docs-site/'},
        ])
        acls = [entry]
        self.assertIsNone(acl_match(acls, 'api.github.com', 443, '/repos/octo-org/docs-site'))
        self.assertIsNone(acl_match(acls, 'github.com', 443, '/octo-org/docs-site/pulls'))
        self.assertIsNone(acl_match(acls, 'github.com', 443, '/octo-org/docs-site/releases/download/v1/x'))
        self.assertIsNotNone(acl_match(acls, 'github.com', 443, '/octo-org/docs-site/archive/refs/heads/main.tar.gz'))

    def test_prefix_matches_on_segment_boundaries_only(self):
        acls = [acl_entry('https://raw.githubusercontent.com/octo-org/docs-site/')]
        host = 'raw.githubusercontent.com'
        self.assertIsNotNone(acl_match(acls, host, 443, '/octo-org/docs-site/main/README.md'))
        self.assertIsNotNone(acl_match(acls, host, 443, '/octo-org/docs-site'))
        self.assertIsNone(acl_match(acls, host, 443, '/octo-org/docs-site-evil/main/README.md'))
        self.assertIsNone(acl_match(acls, host, 8443, '/octo-org/docs-site/main/README.md'))
        self.assertIsNone(acl_match(acls, 'githubusercontent.com', 443, '/octo-org/docs-site/x'))

    def test_snapshot_entries_must_match_their_rules(self):
        entry = acl_entry('https://docs.example.org/v2/')
        self.assertEqual(acl_snapshot({'schema': 1, 'acls': [entry]})['acls'], [entry])
        widened = dict(entry, routes=[{'host': 'docs.example.org', 'port': 443, 'prefix': '/'}])
        for value in ({'schema': 1, 'acls': [widened]}, {'schema': 2, 'acls': []},
                      {'schema': 1, 'acls': [entry, entry]}, {'schema': 1, 'acls': [dict(entry, id='00000000')]},
                      {'schema': 1, 'acls': [entry], 'extra': 1}):
            with self.subTest(value=str(value)[:80]), self.assertRaises(PolicyError):
                acl_snapshot(value)


class TunnelRuleTests(unittest.TestCase):
    def test_rejected_tunnel_shapes_name_the_violated_rule(self):
        cases = {
            'https://github.com': 'not a URL; remove the scheme',
            'github.com:8443': 'port 443; give the host without a port',
            'github.com:443': 'port 443; give the host without a port',
            '*.github.com': 'wildcards are not allowed',
            '140.82.112.3': 'not an IP literal',
            '1.2.3': 'not an IP literal',
            '[::1]': 'not an IP literal',
            '2001:db8::1': 'not an IP literal',
            'github.com/owner': 'paths, queries and fragments',
            'github.com?x': 'paths, queries and fragments',
            'user@github.com': r'credentials \(userinfo\)',
            'localhost': 'valid DNS host with at least one dot',
            'exa_mple.org': 'valid DNS host',
            'café.example.org': 'printable ASCII',
            'git hub.com': 'printable ASCII',
            '': 'printable ASCII',
            'a' * 255: 'printable ASCII',
        }
        for host, message in cases.items():
            with self.subTest(host=host), self.assertRaisesRegex(PolicyError, message):
                tunnel_entry(host)

    def test_host_is_normalized_and_its_id_differs_from_read_rules(self):
        entry = tunnel_entry('GitHub.com.')
        self.assertEqual(entry, {'id': mirror_policy.acl_id('tunnel:github.com'), 'host': 'github.com'})
        self.assertEqual(entry, tunnel_entry('github.com'))
        self.assertRegex(entry['id'], '^[a-f0-9]{8}$')
        self.assertNotIn(entry['id'], {acl_entry(rule)['id'] for rule in (
            'https://github.com/', 'github.com/octo-org/docs-site')})

    def test_snapshot_tunnels_are_validated(self):
        read, tunnel = acl_entry('https://github.com/'), tunnel_entry('github.com')
        self.assertEqual(acl_snapshot({'schema': 1, 'acls': [read], 'tunnels': [tunnel]}),
                         {'schema': 1, 'acls': [read], 'tunnels': [tunnel]})
        self.assertEqual(acl_snapshot({'schema': 1, 'acls': [read]})['tunnels'], [])
        for value in ({'schema': 1, 'acls': [], 'tunnels': [dict(tunnel, host='api.github.com')]},
                      {'schema': 1, 'acls': [], 'tunnels': [dict(tunnel, port=443)]},
                      {'schema': 1, 'acls': [], 'tunnels': [tunnel, tunnel]},
                      {'schema': 1, 'acls': [], 'tunnels': [{'id': tunnel['id'], 'host': '140.82.112.3'}]},
                      {'schema': 1, 'acls': [], 'tunnels': {}}):
            with self.subTest(value=str(value)[:80]), self.assertRaises(PolicyError):
                acl_snapshot(value)

    def test_snapshot_at_both_capacity_limits_fits_the_byte_limit(self):
        reads, tunnels = [], []
        for index in range(64):
            host = '.'.join((f'h{index:02d}' + 'a' * 60, 'b' * 63, 'c' * 63, 'd' * 61))
            prefix = f'https://{host}:65535/'
            rule = prefix + 'a' * (mirror_policy.MAX_RULE - len(prefix) - 1) + '/'
            reads.append(acl_entry(rule))
            tunnels.append(tunnel_entry(host + '.'))
        value = {'schema': 1, 'acls': reads, 'tunnels': tunnels}
        data = json.dumps(value, separators=(',', ':')).encode('ascii')
        self.assertLessEqual(len(data), mirror_policy.MAX_ACL_SNAPSHOT)
        self.assertEqual(acl_snapshot(mirror_policy.decode(data, mirror_policy.MAX_ACL_SNAPSHOT)), value)

    def test_snapshot_rejects_more_than_64_entries_of_either_kind(self):
        reads = [acl_entry(f'https://h{index}.example.org/') for index in range(65)]
        tunnels = [tunnel_entry(f't{index}.example.org') for index in range(65)]
        with self.assertRaisesRegex(PolicyError, 'at most 64 read ACLs'):
            acl_snapshot({'schema': 1, 'acls': reads, 'tunnels': tunnels[:64]})
        with self.assertRaisesRegex(PolicyError, 'at most 64 tunnel grants'):
            acl_snapshot({'schema': 1, 'acls': reads[:64], 'tunnels': tunnels})

    def test_snapshot_rejects_duplicate_ids_across_kinds(self):
        with unittest.mock.patch.object(mirror_policy, 'acl_id', return_value='1234abcd'):
            read, tunnel = acl_entry('https://example.org/'), tunnel_entry('example.org')
            with self.assertRaisesRegex(PolicyError, 'duplicate ACL entry'):
                acl_snapshot({'schema': 1, 'acls': [read], 'tunnels': [tunnel]})


class StoreTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(dir=test_setting('TEST_TMPDIR'))
        self.addCleanup(self.tmp.cleanup)
        self.base = Path(self.tmp.name).resolve()
        self.project = self.base / 'work' / 'project'
        self.project.mkdir(parents=True)
        self.state = self.base / 'state'
        self.state.mkdir()
        self.env = {'HOME': str(self.base / 'home'), 'XDG_DATA_HOME': str(self.base / 'data'),
                    setting('STATE_DIR'): str(self.state)}
        self.store = acl.store_path(self.env)
        previous = Path.cwd()
        os.chdir(self.project)
        self.addCleanup(os.chdir, previous)

    def run_command(self, *args):
        with redirect_stdout(io.StringIO()) as output:
            self.assertEqual(acl.main(list(args), self.env), 0)
        return output.getvalue()

    def launch(self, operation, project=None):
        with redirect_stdout(io.StringIO()) as output, redirect_stderr(io.StringIO()) as error:
            self.assertEqual(acl.main([operation, '--project', str(project or self.project),
                                       '--writable', str(project or self.project)], self.env), 0)
        return output.getvalue(), error.getvalue()

    def test_store_location_follows_the_host_root(self):
        self.assertEqual(self.store, self.base / 'data' / 'hull-acl')
        self.assertEqual(acl.store_path({'HOME': '/home/u'}), Path('/home/u/.local/share/hull-acl'))
        self.assertEqual(acl.store_path({'HOME': '/home/u', 'WRAPPER_HOST_SANDBOX_DIR': '/Users/u/.config/hull'}),
                         Path('/Users/u/.config/hull/shared/acl'))

    def test_host_backed_store_is_never_a_writable_shared_directory(self):
        host_root = self.base / 'host-root'
        for path in (host_root / 'shared' / 'acl', host_root / 'shared' / 'acl' / 'nested', host_root / 'shared'):
            with self.subTest(path=path):
                self.assertFalse(common.allowed_host_sandbox_mount(path, host_root, is_shared_dir=True))
        self.assertTrue(common.allowed_host_sandbox_mount(host_root / 'shared' / 'aclx', host_root,
                                                          is_shared_dir=True))

    def test_add_lists_granted_routes_then_list_and_remove(self):
        output = self.run_command('add', 'github.com/octo-org/docs-site')
        entry = acl_entry('github.com/octo-org/docs-site')
        self.assertIn(f"ACL {entry['id']} github.com/octo-org/docs-site grants read-only GET/HEAD under:", output)
        for route in ('https://raw.githubusercontent.com/octo-org/docs-site/',
                      'https://github.com/octo-org/docs-site/archive/',
                      'https://codeload.github.com/octo-org/docs-site/'):
            self.assertIn('  ' + route + '\n', output)
        self.assertEqual(self.store.stat().st_mode & 0o777, 0o700)
        stored = self.store / (acl.project_key(self.project) + '.json')
        self.assertEqual(stored.stat().st_mode & 0o777, 0o600)
        self.assertEqual(json.loads(stored.read_text())['project'], str(self.project))
        listing = self.run_command('list')
        self.assertIn(f"{entry['id']}\tread\tgithub.com/octo-org/docs-site\n", listing)
        self.assertIn('  https://codeload.github.com/octo-org/docs-site/\n', listing)
        with self.assertRaisesRegex(SetupError, 'already stored'):
            self.run_command('add', 'github.com/octo-org/docs-site')
        self.assertIn(f"Removed ACL {entry['id']}", self.run_command('remove', entry['id']))
        self.assertIn('No ACLs are stored for this project.', self.run_command('list'))
        self.assertFalse(stored.exists())
        with self.assertRaisesRegex(SetupError, 'No ACL'):
            self.run_command('remove', entry['id'])

    def test_invalid_rule_stores_nothing(self):
        for rule in ('*.github.com', 'http://example.org/', 'https://10.0.0.1/', 'https://user@example.org/a?b'):
            with self.subTest(rule=rule), self.assertRaises(PolicyError):
                self.run_command('add', rule)
        self.assertFalse(self.store.exists())

    def test_usage_errors(self):
        for args in ((), ('add',), ('remove', 'BAD'), ('list', 'x'), ('unknown',), ('add', '--tunnel'),
                     ('add', '--tunnel', 'a.example.org', 'b.example.org'), ('add', '--other', 'github.com'),
                     ('add', '--help')):
            with self.subTest(args=args), self.assertRaisesRegex(SetupError, 'usage: --hull-acl'):
                self.run_command(*args)

    def test_full_read_acl_store_can_still_add_tunnel_grants(self):
        self.store.mkdir(mode=0o700, parents=True)
        acls = [acl_entry(f'https://h{index}.example.org/') for index in range(64)]
        acl.write_project(self.store, self.project, acls)
        with self.assertRaisesRegex(SetupError, 'at most 64 read ACLs'):
            self.run_command('add', 'https://more.example.org/')
        tunnels = [tunnel_entry(f't{index}.example.org') for index in range(64)]
        acl.write_tunnels(self.store, self.project, tunnels[:-1])
        self.run_command('add', '--tunnel', tunnels[-1]['host'])
        self.assertEqual(acl_snapshot(json.loads(self.launch('snapshot')[0])),
                         {'schema': 1, 'acls': acls, 'tunnels': tunnels})

    def test_projects_are_separate_and_orphans_are_reported(self):
        self.run_command('add', 'https://docs.example.org/v2/')
        other = self.base / 'work' / 'moved'
        other.mkdir()
        os.chdir(other)
        self.assertIn('No ACLs are stored for this project.', self.run_command('list'))
        self.run_command('add', 'https://other.example.org/')
        os.chdir(self.project)
        other.rmdir()
        listing = self.run_command('list')
        key = acl.project_key(other)
        self.assertIn(f'orphaned\t{other}\t1 ACL\t{key}.json', listing)
        self.assertTrue((self.store / f'{key}.json').exists())
        self.assertNotIn(f'orphaned\t{self.project}', listing)

    def test_unsafe_store_and_files_are_refused_without_repair(self):
        self.run_command('add', 'https://docs.example.org/')
        stored = self.store / (acl.project_key(self.project) + '.json')
        stored.chmod(0o644)
        with self.assertRaisesRegex(SetupError, 'group/other access'):
            self.run_command('add', 'https://other.example.org/')
        with self.assertRaisesRegex(SetupError, 'group/other access'):
            self.launch('snapshot')
        self.assertEqual(stored.stat().st_mode & 0o777, 0o644)
        stored.chmod(0o600)
        self.store.chmod(0o755)
        with self.assertRaisesRegex(SetupError, 'Private caller-owned directory'):
            self.run_command('list')
        self.assertEqual(self.store.stat().st_mode & 0o777, 0o755)
        self.store.chmod(0o700)
        target = self.base / 'elsewhere.json'
        stored.rename(target)
        stored.symlink_to(target)
        with self.assertRaisesRegex(SetupError, 'symbolic link'):
            self.run_command('add', 'https://other.example.org/')
        stored.unlink()
        os.link(target, stored)
        with self.assertRaisesRegex(SetupError, 'single link'):
            self.launch('count')

    def test_symlinked_store_is_refused(self):
        real = self.base / 'real-store'
        real.mkdir(mode=0o700)
        self.store.parent.mkdir(parents=True)
        self.store.symlink_to(real)
        with self.assertRaises(SetupError):
            self.run_command('add', 'https://docs.example.org/')
        self.assertEqual(list(real.iterdir()), [])

    def test_store_inside_a_writable_mount_is_refused(self):
        self.env['XDG_DATA_HOME'] = str(self.project)
        with self.assertRaisesRegex(SetupError, 'writable workspace or state'):
            self.run_command('add', 'https://docs.example.org/')
        self.assertFalse(acl.store_path(self.env).exists())

    def test_tampered_file_is_refused(self):
        self.run_command('add', 'https://docs.example.org/v2/')
        stored = self.store / (acl.project_key(self.project) + '.json')
        value = json.loads(stored.read_text())
        value['acls'][0]['routes'][0]['prefix'] = '/'
        stored.write_text(json.dumps(value))
        with self.assertRaisesRegex(PolicyError, 'does not match its rule'):
            self.launch('snapshot')

    def test_snapshot_and_count_for_launches(self):
        output, error = self.launch('snapshot')
        self.assertEqual(json.loads(output), {'schema': 1, 'acls': [], 'tunnels': []})
        self.assertIn('project ACLs: none', error)
        self.assertEqual(self.launch('count')[0], '0\n')
        self.run_command('add', 'github.com/octo-org/docs-site')
        self.run_command('add', 'https://docs.example.org/v2/')
        output, error = self.launch('snapshot')
        snapshot = acl_snapshot(json.loads(output))
        self.assertEqual([entry['rule'] for entry in snapshot['acls']],
                         ['github.com/octo-org/docs-site', 'https://docs.example.org/v2/'])
        self.assertIn('project ACLs (2):', error)
        self.assertIn('  github.com/octo-org/docs-site (3 routes)', error)
        self.assertIn('  https://docs.example.org/v2/ (1 route)', error)
        self.assertNotIn(str(self.project), output)
        self.assertEqual(self.launch('count')[0], '2\n')

    def tunnel_path(self, project=None):
        return self.store / 'tunnel' / (acl.project_key(project or self.project) + '.json')

    def test_add_tunnel_prints_the_destination_and_disclosure_before_storing(self):
        entry = tunnel_entry('github.com')
        printed = []
        write = acl.write_tunnels

        def recording(*args, **kwargs):
            printed.append(output.getvalue())
            return write(*args, **kwargs)

        with redirect_stdout(io.StringIO()) as output, unittest.mock.patch.object(acl, 'write_tunnels', recording):
            self.assertEqual(acl.main(['add', '--tunnel', 'GitHub.com.'], self.env), 0)
        # The destination and the whole disclosure precede the write.
        [before] = printed
        self.assertIn('github.com:443', before)
        self.assertIn('can receive session data', before)
        self.assertNotIn('Added', before)
        output = output.getvalue()
        self.assertIn(f"Tunnel grant {entry['id']} opens CONNECT tunnels to github.com:443 with full access:", output)
        for text in ('two-way channel to everything github.com serves',
                     'methods, paths and bodies inside the tunnel are not inspected',
                     'client credentials are not removed',
                     'github.com and the services it carries can receive session data'):
            self.assertIn(text, output)
        self.assertEqual((self.store / 'tunnel').stat().st_mode & 0o777, 0o700)
        self.assertEqual(self.tunnel_path().stat().st_mode & 0o777, 0o600)
        self.assertEqual(json.loads(self.tunnel_path().read_text()),
                         {'schema': 1, 'project': str(self.project), 'tunnels': [entry]})
        self.assertFalse((self.store / (acl.project_key(self.project) + '.json')).exists())

    def test_invalid_tunnel_stores_nothing(self):
        for host in ('https://github.com', 'github.com:8443', '*.github.com', '140.82.112.3', 'github.com/owner',
                     'user@github.com'):
            with self.subTest(host=host), self.assertRaises(PolicyError):
                self.run_command('add', '--tunnel', host)
        self.assertFalse(self.store.exists())

    def test_read_acl_and_tunnel_grant_for_one_host_are_separate(self):
        self.run_command('add', 'https://github.com/')
        self.run_command('add', '--tunnel', 'github.com')
        read, tunnel = acl_entry('https://github.com/'), tunnel_entry('github.com')
        self.assertNotEqual(read['id'], tunnel['id'])
        with self.assertRaisesRegex(SetupError, 'already stored'):
            self.run_command('add', '--tunnel', 'GITHUB.com')
        self.assertEqual(json.loads(self.tunnel_path().read_text())['tunnels'], [tunnel])
        self.assertIn(f"Removed tunnel grant {tunnel['id']}", self.run_command('remove', tunnel['id']))
        # The last grant removes its file; the read ACL stays.
        self.assertFalse(self.tunnel_path().exists())
        self.assertEqual(self.launch('count')[0], '1\n')
        self.run_command('add', '--tunnel', 'github.com')
        self.assertIn(f"Removed ACL {read['id']}", self.run_command('remove', read['id']))
        self.assertEqual(self.launch('count')[0], '1\n')
        self.assertTrue(self.tunnel_path().exists())

    def test_list_prints_kinds_and_orphans_of_both_files(self):
        self.run_command('add', 'github.com/octo-org/docs-site')
        self.run_command('add', '--tunnel', 'github.com')
        listing = self.run_command('list')
        preset, tunnel = acl_entry('github.com/octo-org/docs-site'), tunnel_entry('github.com')
        self.assertIn(f"{preset['id']}\tread\tgithub.com/octo-org/docs-site\n", listing)
        self.assertEqual(listing.count('  https://'), 3)
        self.assertIn(f"{tunnel['id']}\ttunnel\tgithub.com:443 (full access", listing)
        other = self.base / 'work' / 'moved'
        other.mkdir()
        os.chdir(other)
        self.run_command('add', '--tunnel', 'api.example.org')
        self.run_command('add', '--tunnel', 'b.example.org')
        os.chdir(self.project)
        other.rmdir()
        listing = self.run_command('list')
        key = acl.project_key(other)
        self.assertIn(f'orphaned\t{other}\t2 tunnel grants\ttunnel/{key}.json', listing)
        self.assertTrue(self.tunnel_path(other).exists())
        self.assertNotIn(f'orphaned\t{self.project}', listing)

    def test_full_tunnel_grant_store_can_still_add_read_acls(self):
        self.store.mkdir(mode=0o700, parents=True)
        tunnels = [tunnel_entry(f't{index}.example.org') for index in range(64)]
        acl.write_tunnels(self.store, self.project, tunnels)
        with self.assertRaisesRegex(SetupError, 'at most 64 tunnel grants'):
            self.run_command('add', '--tunnel', 'more.example.org')
        acls = [acl_entry(f'https://h{index}.example.org/') for index in range(64)]
        acl.write_project(self.store, self.project, acls[:-1])
        self.run_command('add', acls[-1]['rule'])
        self.assertEqual(acl_snapshot(json.loads(self.launch('snapshot')[0])),
                         {'schema': 1, 'acls': acls, 'tunnels': tunnels})

    def test_snapshot_and_count_accept_a_mixed_version_store(self):
        self.run_command('add', '--tunnel', 'github.com')
        # An older wrapper can fill the read ACL file without seeing the tunnel file.
        acls = [acl_entry(f'https://h{index}.example.org/') for index in range(64)]
        acl.write_project(self.store, self.project, acls)
        output, error = self.launch('snapshot')
        self.assertEqual(acl_snapshot(json.loads(output)),
                         {'schema': 1, 'acls': acls, 'tunnels': [tunnel_entry('github.com')]})
        self.assertIn('project ACLs (65):', error)
        self.assertEqual(self.launch('count')[0], '65\n')

    def test_add_refuses_duplicate_ids_across_kinds(self):
        rule, host = 'https://example.org/', 'example.org'
        with unittest.mock.patch.object(mirror_policy, 'acl_id', return_value='1234abcd'):
            self.run_command('add', rule)
            with self.assertRaisesRegex(SetupError, 'already stored'):
                self.run_command('add', '--tunnel', host)
            self.assertFalse(self.tunnel_path().exists())
            self.run_command('remove', '1234abcd')
            self.run_command('add', '--tunnel', host)
            with self.assertRaisesRegex(SetupError, 'already stored'):
                self.run_command('add', rule)
            self.assertEqual(self.launch('count')[0], '1\n')

    def test_unsafe_tunnel_files_are_refused_without_repair(self):
        self.run_command('add', '--tunnel', 'github.com')
        stored = self.tunnel_path()
        stored.chmod(0o644)
        for args in (('add', '--tunnel', 'api.github.com'), ('add', 'https://docs.example.org/')):
            with self.subTest(args=args), self.assertRaisesRegex(SetupError, 'group/other access'):
                self.run_command(*args)
        with self.assertRaisesRegex(SetupError, 'group/other access'):
            self.launch('snapshot')
        self.assertEqual(stored.stat().st_mode & 0o777, 0o644)
        stored.chmod(0o600)
        (self.store / 'tunnel').chmod(0o755)
        with self.assertRaisesRegex(SetupError, 'Private caller-owned directory'):
            self.launch('count')
        self.assertEqual((self.store / 'tunnel').stat().st_mode & 0o777, 0o755)
        (self.store / 'tunnel').chmod(0o700)
        value = json.loads(stored.read_text())
        value['tunnels'][0]['host'] = 'api.github.com'
        stored.write_text(json.dumps(value))
        with self.assertRaisesRegex(PolicyError, 'does not match its host'):
            self.launch('snapshot')

    def test_symlinked_tunnel_file_or_directory_is_refused(self):
        self.run_command('add', '--tunnel', 'github.com')
        stored = self.tunnel_path()
        target = self.base / 'elsewhere.json'
        stored.rename(target)
        stored.symlink_to(target)
        with self.assertRaisesRegex(SetupError, 'symbolic link'):
            self.run_command('add', '--tunnel', 'api.github.com')
        with self.assertRaisesRegex(SetupError, 'symbolic link'):
            self.launch('snapshot')
        stored.unlink()
        directory = self.store / 'tunnel'
        directory.rmdir()
        real = self.base / 'real-tunnels'
        real.mkdir(mode=0o700)
        directory.symlink_to(real)
        for args in (('add', '--tunnel', 'api.github.com'), ('remove', '00000000'), ('list',)):
            with self.subTest(args=args), self.assertRaisesRegex(SetupError, 'symbolic link'):
                self.run_command(*args)
        with self.assertRaisesRegex(SetupError, 'symbolic link'):
            self.launch('count')
        self.assertEqual(list(real.iterdir()), [])
        # The orphan scan reports a symlinked directory instead of reading through it.
        found = acl.stored_projects(self.store, env=self.env)
        self.assertEqual([(path.name, 'symbolic link' in value) for path, value in found if isinstance(value, str)],
                         [('tunnel', True)])

    def test_older_release_glob_never_yields_a_tunnel_file(self):
        self.run_command('add', 'https://docs.example.org/')
        self.run_command('add', '--tunnel', 'github.com')
        # Releases before tunnel grants read only <store>/*.json, each as a read ACL file.
        found = sorted(self.store.glob('*.json'))
        self.assertEqual(found, [self.store / (acl.project_key(self.project) + '.json')])
        self.assertEqual(acl.load_file(found[0], env=self.env)['acls'], [acl_entry('https://docs.example.org/')])

    def test_tunnel_snapshot_and_banner(self):
        self.run_command('add', 'github.com/octo-org/docs-site')
        self.run_command('add', '--tunnel', 'github.com')
        output, error = self.launch('snapshot')
        snapshot = acl_snapshot(json.loads(output))
        self.assertEqual(json.loads(output), snapshot)
        self.assertEqual(snapshot['tunnels'], [tunnel_entry('github.com')])
        self.assertIn('project ACLs (2):', error)
        self.assertIn('  github.com/octo-org/docs-site (3 routes)', error)
        self.assertIn('  tunnel github.com:443 (full access: methods, paths and bodies not inspected)', error)
        self.assertIn('client credentials are not removed', error)
        self.assertLess(error.index('docs-site (3 routes)'), error.index('tunnel github.com:443'))
        self.assertEqual(self.launch('count')[0], '2\n')

    def test_tunnel_grants_follow_the_worktree_key(self):
        (self.project / '.git').mkdir()
        tree = self.make_worktree(self.project, 'feature')
        os.chdir(tree)
        self.run_command('add', '--tunnel', 'github.com')
        self.assertTrue(self.tunnel_path().exists())
        self.assertEqual(json.loads(self.launch('snapshot', tree)[0])['tunnels'], [tunnel_entry('github.com')])

    def make_worktree(self, main, name, *, back=None):
        (main / '.git' / 'worktrees' / name).mkdir(parents=True)
        tree = self.base / 'work' / name
        tree.mkdir()
        admin = main / '.git' / 'worktrees' / name
        (tree / '.git').write_text(f'gitdir: {admin}\n')
        (admin / 'gitdir').write_text(f'{back or tree / ".git"}\n')
        (admin / 'commondir').write_text('../..\n')
        return tree

    def test_linked_worktree_uses_the_main_repository_key(self):
        (self.project / '.git').mkdir()
        tree = self.make_worktree(self.project, 'feature')
        (tree / 'sub').mkdir()
        self.assertEqual(acl.project_path(tree), self.project)
        self.assertEqual(acl.project_path(tree / 'sub'), self.project / 'sub')
        self.assertEqual(acl.project_path(self.project), self.project)
        self.run_command('add', 'https://docs.example.org/')
        self.assertEqual(self.launch('count', tree)[0], '1\n')
        os.chdir(tree)
        self.assertIn(f'Project: {self.project}', self.run_command('list'))

    def test_worktree_without_a_matching_back_link_keeps_its_own_key(self):
        (self.project / '.git').mkdir()
        self.run_command('add', 'https://docs.example.org/')
        other = self.base / 'work' / 'other'
        other.mkdir()
        tree = self.make_worktree(self.project, 'forged', back=other / '.git')
        self.assertEqual(acl.project_path(tree), tree)
        self.assertEqual(self.launch('count', tree)[0], '0\n')


if __name__ == '__main__':
    unittest.main()


class HullFetchTests(unittest.TestCase):
    """The in-session helper: URL rewriting and refusal guidance, with a recording curl."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(dir=test_setting('TEST_TMPDIR'))
        self.addCleanup(self.tmp.cleanup)
        base = Path(self.tmp.name)
        self.client = base / 'client'
        self.client.mkdir()
        self.helper = self.client / 'hull-fetch'
        self.helper.write_bytes((ROOT / 'network/hull-fetch').read_bytes())
        self.helper.chmod(0o500)
        (self.client / 'acl-routes').write_text(
            'raw.githubusercontent.com 443 /octo-org/docs-site/\n'
            'github.com 443 /octo-org/docs-site/archive/\n'
            'docs.test 8443 /v2/\n')
        bin_dir = base / 'bin'
        bin_dir.mkdir()
        curl = bin_dir / 'curl'
        curl.write_text('#!/bin/sh\nfor arg in "$@"; do printf "<%s>" "$arg"; done\nprintf "\\n"\n')
        curl.chmod(0o755)
        self.path = f'{bin_dir}:/usr/bin:/bin'

    def fetch(self, *args, path=None):
        return subprocess.run(['/bin/sh', str(self.helper), *args], capture_output=True, text=True,
                              env={'PATH': path or self.path}, timeout=10)

    def test_approved_urls_rewrite_to_the_gateway_route(self):
        cases = {
            'https://raw.githubusercontent.com/octo-org/docs-site/main/README.md':
                'http://127.0.0.1:18081/acl/raw.githubusercontent.com/octo-org/docs-site/main/README.md',
            'https://GitHub.com/octo-org/docs-site/archive/refs/heads/main.tar.gz':
                'http://127.0.0.1:18081/acl/github.com/octo-org/docs-site/archive/refs/heads/main.tar.gz',
            'https://docs.test:8443/v2/a%20b.html': 'http://127.0.0.1:18081/acl/docs.test:8443/v2/a%20b.html',
            'https://docs.test:08443/v2': 'http://127.0.0.1:18081/acl/docs.test:8443/v2',
            'https://raw.githubusercontent.com:443/octo-org/docs-site/':
                'http://127.0.0.1:18081/acl/raw.githubusercontent.com/octo-org/docs-site/',
        }
        for url, local in cases.items():
            with self.subTest(url=url):
                result = self.fetch(url, '--output', 'file name')
                self.assertEqual(result.returncode, 0, result.stderr)
                self.assertEqual(result.stdout, '<--silent><--show-error><--fail><--noproxy><*>'
                                                f'<--output><file name><--url><{local}>\n')

    def test_unapproved_urls_name_the_host_command_and_make_no_request(self):
        for url in ('https://example.com/', 'https://raw.githubusercontent.com/octo-org/docs-site-evil/x',
                    'https://docs.test/v2/x', 'https://github.com/octo-org/docs-site/pulls'):
            with self.subTest(url=url):
                result = self.fetch(url)
                self.assertEqual(result.returncode, 3)
                self.assertEqual(result.stdout, '')
                self.assertIn('is outside every active project ACL', result.stderr)
                self.assertIn('--hull-acl add <rule>', result.stderr)

    def test_malformed_urls_are_refused(self):
        cases = {'http://docs.test/v2/x': 'only https://', 'ftp://docs.test/': 'only https://',
                 'https://docs.test:8443/v2/x?token=secret': 'query strings',
                 'https://docs.test:8443/v2/x#top': 'fragments',
                 'https://user@docs.test:8443/v2/': 'credentials',
                 'https://docs.test:8443/v2/a b': 'percent-encode', 'https:///v2/': 'no host',
                 'https://docs.test:x/v2/': 'port must be a number', 'https://docs.test:99999/v2/': '1 to 65535',
                 'https://docs.test:0/v2/': '1 to 65535'}
        for url, message in cases.items():
            with self.subTest(url=url):
                result = self.fetch(url)
                self.assertEqual(result.returncode, 2)
                self.assertIn(message, result.stderr)
                self.assertEqual(result.stdout, '')
        result = self.fetch()
        self.assertEqual(result.returncode, 2)
        self.assertIn('usage: hull-fetch <https-url> [curl options]', result.stderr)

    def test_tunnel_granted_host_gets_direct_use_guidance_without_a_request(self):
        (self.client / 'acl-tunnels').write_text('github.com\napi.example.org\n')
        for url in ('https://github.com/octo-org/docs-site', 'https://GitHub.com/octo-org/other/pulls',
                    'https://api.example.org/v1/items'):
            with self.subTest(url=url):
                result = self.fetch(url)
                self.assertEqual(result.returncode, 3)
                self.assertEqual(result.stdout, '')
                self.assertIn('outside every read ACL', result.stderr)
                self.assertIn('has a tunnel grant: use the URL directly', result.stderr)
                self.assertNotIn('--hull-acl add', result.stderr)
        # A read route still wins for a granted host, and other ports or hosts keep the add guidance.
        result = self.fetch('https://github.com/octo-org/docs-site/archive/refs/heads/main.tar.gz')
        self.assertEqual(result.returncode, 0, result.stderr)
        for url in ('https://github.com:8443/octo-org/docs-site', 'https://raw.github.com/x',
                    'https://example.com/'):
            with self.subTest(url=url):
                result = self.fetch(url)
                self.assertEqual(result.returncode, 3)
                self.assertIn('--hull-acl add <rule>', result.stderr)
                self.assertNotIn('tunnel grant', result.stderr)

    def test_missing_route_list_refuses_every_url(self):
        (self.client / 'acl-routes').unlink()
        result = self.fetch('https://docs.test:8443/v2/x')
        self.assertEqual(result.returncode, 3)
        self.assertIn('outside every active project ACL', result.stderr)
