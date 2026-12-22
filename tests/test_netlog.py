"""Session traffic log retention and the --hull-netlog command with synthetic logs."""

from contextlib import redirect_stderr, redirect_stdout
import io
import json
import os
from pathlib import Path
import sys
import tempfile
import threading
import time
import unittest
from unittest.mock import patch

from sandbox_profile import ROOT, env as setting, test_setting

sys.path.insert(0, str(ROOT / 'setup'))
import netlog  # noqa: E402
from acl import project_key  # noqa: E402
from common import SetupError  # noqa: E402

ALLOWED = {'time': 1796738782.5, 'session': 's', 'kind': 'acl', 'id': '0a1b2c3d', 'method': 'GET',
           'host': 'docs.test', 'port': 443, 'path': '/v2/guide/index.html', 'outcome': 'allowed', 'status': 200,
           'bytes_out': 80, 'bytes_in': 52, 'duration_ms': 7, 'reason': ''}
DENIED = {'time': 1796738783, 'session': 's', 'kind': 'acl', 'outcome': 'denied', 'host': 'docs.test',
          'port': 443, 'reason': 'acl-path-denied'}


class NetlogTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(dir=test_setting('TEST_TMPDIR'))
        self.addCleanup(self.tmp.cleanup)
        self.base = Path(self.tmp.name).resolve()
        self.addCleanup(os.umask, os.umask(0o077))
        self.project = self.base / 'work' / 'project'
        self.project.mkdir(parents=True)
        self.runtime = self.base / 'runtime'
        self.runtime.mkdir(mode=0o700)
        self.env = {'HOME': str(self.base / 'home'), setting('NETWORK_RUNTIME_DIR'): str(self.runtime)}
        self.logs = self.runtime / 'netlog' / project_key(self.project)
        previous = Path.cwd()
        os.chdir(self.project)
        self.addCleanup(os.chdir, previous)

    def session(self, name='session.Ab12Cd34Ef56', records=(ALLOWED, DENIED)):
        session = self.runtime / name
        (session / 'logs').mkdir(parents=True, mode=0o700)
        if records is not None:
            (session / 'logs' / 'traffic.jsonl').write_text(''.join(json.dumps(item) + '\n' for item in records))
        return session

    def launch(self, operation, session):
        return netlog.main([operation, '--runtime', str(self.runtime), '--project', str(self.project),
                            '--session', str(session)], self.env)

    def show(self, *args, status=0):
        with redirect_stdout(io.StringIO()) as output, redirect_stderr(io.StringIO()) as error:
            self.assertEqual(netlog.main(['show', *args], self.env), status)
        return output.getvalue(), error.getvalue()

    def test_retention_moves_the_log_privately_and_clears_the_pointer(self):
        session = self.session()
        self.launch('activate', session)
        pointer = self.logs / 'active' / session.name
        self.assertEqual(pointer.read_text(), str(session) + '\n')
        self.assertEqual(pointer.stat().st_mode & 0o777, 0o600)
        self.assertEqual(self.logs.stat().st_mode & 0o777, 0o700)
        rename = os.rename

        def move_log(source, target):
            self.assertTrue(pointer.is_file())
            rename(source, target)
            self.assertTrue(pointer.is_file())

        with patch.object(netlog.os, 'rename', side_effect=move_log):
            self.launch('retain', session)
        self.assertFalse(pointer.exists())
        [retained] = netlog.retained(self.logs)
        self.assertRegex(retained.name, r'^\d{8}T\d{6}Z-session\.Ab12Cd34Ef56\.jsonl$')
        self.assertEqual(retained.stat().st_mode & 0o777, 0o600)
        self.assertFalse((session / 'logs' / 'traffic.jsonl').exists())

    def test_a_session_without_records_retains_nothing(self):
        session = self.session(records=None)
        self.launch('activate', session)
        self.launch('retain', session)
        self.assertEqual(netlog.retained(self.logs), [])
        self.assertEqual(list((self.logs / 'active').iterdir()), [])

    def test_retention_failure_clears_the_pointer(self):
        session = self.session()
        self.launch('activate', session)
        with patch.object(netlog.os, 'rename', side_effect=PermissionError('cannot retain log')):
            with self.assertRaisesRegex(PermissionError, 'cannot retain log'):
                self.launch('retain', session)
        self.assertFalse((self.logs / 'active' / session.name).exists())
        self.assertTrue((session / 'logs' / 'traffic.jsonl').is_file())

    def test_the_eleventh_session_removes_the_oldest_log(self):
        self.logs.mkdir(parents=True, mode=0o700)
        for day in range(1, 11):
            (self.logs / f'202601{day:02d}T000000Z-session.old{day:02d}.jsonl').write_text('{}\n')
        self.launch('retain', self.session())
        names = [path.name for path in netlog.retained(self.logs)]
        self.assertEqual(len(names), 10)
        self.assertNotIn('20260101T000000Z-session.old01.jsonl', names)
        self.assertIn('20260102T000000Z-session.old02.jsonl', names)
        self.assertTrue(names[0].endswith('-session.Ab12Cd34Ef56.jsonl'))

    def test_linked_or_foreign_logs_are_refused(self):
        session = self.session(records=None)
        outside = self.base / 'outside.jsonl'
        outside.write_text('{}\n')
        (session / 'logs' / 'traffic.jsonl').symlink_to(outside)
        with self.assertRaises(OSError):
            self.launch('retain', session)
        self.assertTrue(outside.exists())
        with self.assertRaisesRegex(SetupError, 'not a session directory'):
            self.launch('retain', self.base / 'elsewhere')

    def test_no_log_names_the_modes_that_record_traffic(self):
        output, error = self.show(status=1)
        self.assertEqual(output, '')
        self.assertIn('no traffic log exists for this project', error)
        self.assertIn('offline and unrestricted sessions produce none', error)
        self.logs.mkdir(parents=True, mode=0o700)
        self.assertIn('no traffic log exists', self.show(status=1)[1])

    def test_retained_logs_print_readable_lines_or_raw_records(self):
        self.launch('retain', self.session())
        output, error = self.show()
        self.assertIn('retained log', error)
        allowed, denied = output.splitlines()
        self.assertRegex(allowed, r'^\d{4}-\d\d-\d\d \d\d:\d\d:\d\d acl allowed GET docs.test:443/v2/guide/index.html '
                                  r'200 out=80 in=52 7ms \[0a1b2c3d\]$')
        self.assertRegex(denied, r' acl denied docs.test:443 \(acl-path-denied\)$')
        output, _ = self.show('--json')
        self.assertEqual([json.loads(line) for line in output.splitlines()], [ALLOWED, DENIED])

    def test_session_selects_the_nth_most_recent_retained_log(self):
        with patch.object(netlog.time, 'strftime', return_value='20261201T000000Z'):
            self.launch('retain', self.session('session.first', [ALLOWED]))
        self.launch('retain', self.session('session.second', [DENIED]))
        self.assertIn('denied', self.show()[0])
        self.assertIn('allowed', self.show('--session', '2')[0])
        with self.assertRaisesRegex(SetupError, 'only 2 retained'):
            self.show('--session', '3')
        for args in (['--session', '0'], ['--session', 'x'], ['--bogus'], ['extra']):
            with self.subTest(args=args), self.assertRaisesRegex(SetupError, 'usage: --hull-netlog'):
                self.show(*args)
        with self.assertRaisesRegex(SetupError, 'usage'):
            netlog.main([], self.env)

    def test_running_session_is_preferred_and_stale_pointers_are_ignored(self):
        self.launch('retain', self.session('session.done', [DENIED]))
        stale = self.session('session.stale', [DENIED])
        self.launch('activate', stale)
        os.rename(stale, self.base / 'moved')
        running = self.session('session.live', [ALLOWED])
        self.launch('activate', running)
        output, error = self.show()
        self.assertIn('running session session.live', error)
        self.assertIn('allowed', output)
        self.assertFalse((self.logs / 'active' / 'session.stale').exists())
        self.assertIn('denied', self.show('--session', '1')[0])

    def test_follow_streams_records_until_the_session_ends(self):
        session = self.session(records=[ALLOWED])
        self.launch('activate', session)
        log = session / 'logs' / 'traffic.jsonl'

        def session_activity():
            time.sleep(.1)
            with log.open('a') as handle:
                handle.write(json.dumps(DENIED)[:20])
                handle.flush()
                time.sleep(.1)
                handle.write(json.dumps(DENIED)[20:] + '\n')
            time.sleep(.1)
            self.launch('retain', session)

        worker = threading.Thread(target=session_activity)
        with patch.object(netlog, 'POLL', .02):
            worker.start()
            output, error = self.show('--follow')
        worker.join()
        self.assertEqual([line.split(' ')[3] for line in output.splitlines()], ['allowed', 'denied'])
        self.assertIn('session ended', error)

    def test_follow_drains_the_retained_tail_once(self):
        closed = {'kind': 'connect', 'outcome': 'closed', 'host': 'docs.test', 'port': 443}
        partial = json.dumps(DENIED)
        for raw in (False, True):
            with self.subTest(raw=raw):
                session = self.session(f'session.mode{int(raw)}', [ALLOWED])
                self.launch('activate', session)
                log = session / 'logs' / 'traffic.jsonl'
                with log.open('a') as handle:
                    handle.write(partial[:20])
                records = [json.dumps(record) for record in (ALLOWED, DENIED, closed)]
                expected = records if raw else [netlog.readable(record) for record in records]
                output = io.StringIO()

                def finish_session(_interval):
                    self.assertEqual(output.getvalue().splitlines()[-1], expected[0])
                    with log.open('a') as handle:
                        handle.write(partial[20:] + '\n' + records[-1] + '\n')
                    self.launch('retain', session)

                args = ['show', '--follow'] + (['--json'] if raw else [])
                with patch.object(netlog.time, 'sleep', side_effect=finish_session), \
                        redirect_stdout(output), redirect_stderr(output):
                    self.assertEqual(netlog.main(args, self.env), 0)
                self.assertEqual(output.getvalue().splitlines(), [
                    netlog.PROFILE.message_prefix + f'running session {session.name}',
                    *expected,
                    netlog.PROFILE.message_prefix + 'session ended',
                ])

    def test_follow_closes_the_log_on_completion_and_interrupt(self):
        for interrupted in (False, True):
            with self.subTest(interrupted=interrupted):
                session = self.session(f'session.stop{int(interrupted)}')
                self.launch('activate', session)
                log = session / 'logs' / 'traffic.jsonl'
                pointer = self.logs / 'active' / session.name

                with log.open('rb') as handle:
                    def stop_following(_interval):
                        self.assertFalse(handle.closed)
                        if interrupted:
                            raise KeyboardInterrupt
                        pointer.unlink()

                    with patch.object(netlog, 'regular', return_value=handle.fileno()) as open_log, \
                            patch.object(netlog.os, 'fdopen', return_value=handle), \
                            patch.object(netlog.time, 'sleep', side_effect=stop_following):
                        _, error = self.show('--follow', status=130 if interrupted else 0)
                    open_log.assert_called_once_with(log)
                    self.assertTrue(handle.closed)
                self.assertEqual('session ended' in error, not interrupted)

    def test_follow_opens_the_selected_retained_log_if_it_missed_the_live_file(self):
        session = self.session('session.selected', records=None)
        self.launch('activate', session)
        record = json.dumps(ALLOWED) + '\n'

        def finish_sessions(_interval):
            (session / 'logs' / 'traffic.jsonl').write_text(record)
            with patch.object(netlog.time, 'strftime', return_value='20261201T000000Z'):
                self.launch('retain', session)
            with patch.object(netlog.time, 'strftime', return_value='20261202T000000Z'):
                self.launch('retain', self.session('session.newer', [DENIED]))

        with patch.object(netlog.time, 'sleep', side_effect=finish_sessions):
            output, error = self.show('--follow', '--json')
        self.assertEqual(output, record)
        self.assertIn('running session session.selected', error)
        self.assertIn('session ended', error)
        self.assertEqual(self.show('--json')[0], json.dumps(DENIED) + '\n')
        self.assertEqual(self.show('--session', '2', '--json')[0], record)

    def test_follow_ends_without_records_when_the_selected_session_has_no_log(self):
        self.launch('retain', self.session('session.other'))
        session = self.session(records=None)
        self.launch('activate', session)
        with patch.object(netlog.time, 'sleep', side_effect=lambda _: self.launch('retain', session)):
            output, error = self.show('--follow', '--json')
        self.assertEqual(output, '')
        self.assertIn('session ended', error)

    def test_readable_lines_cover_tunnels_markers_and_hostile_values(self):
        opened = {'time': 1, 'kind': 'connect', 'method': 'CONNECT', 'host': 'api.test', 'port': 443, 'path': '',
                  'outcome': 'allowed', 'status': 'open'}
        closed = {**opened, 'outcome': 'closed', 'bytes_out': 10, 'bytes_in': 20, 'duration_ms': 5}
        self.assertTrue(netlog.readable(json.dumps(opened)).endswith(' connect open api.test:443'))
        self.assertTrue(netlog.readable(json.dumps(closed)).endswith(' connect closed api.test:443 out=10 in=20 5ms'))
        marker = {'time': 1, 'kind': 'log', 'outcome': 'truncated', 'reason': 'traffic-log-limit'}
        self.assertTrue(netlog.readable(json.dumps(marker)).endswith(' log truncated (traffic-log-limit)'))
        hostile = netlog.readable(json.dumps({**ALLOWED, 'path': '/a\nb\x1b[2J', 'id': 'x\ry'}))
        self.assertNotIn('\n', hostile)
        self.assertNotIn('\x1b', hostile)
        self.assertNotIn('\r', hostile)
        self.assertEqual(netlog.readable('not json'), '(unreadable record)')
        self.assertEqual(netlog.readable('[1]'), '(unreadable record)')

    def connect_denial(self, host, port=443, reason='policy-denied', stamp=1796738790):
        return {'time': stamp, 'session': 's', 'kind': 'connect', 'outcome': 'denied', 'host': host, 'port': port,
                'reason': reason}

    def retained_log(self, records):
        self.logs.mkdir(parents=True, mode=0o700, exist_ok=True)
        path = self.logs / '20261220T100000Z-session.Ret41n3d.jsonl'
        path.write_text(''.join(json.dumps(item) + '\n' for item in records))
        return path

    def denied_groups(self, *args):
        output, error = self.show('--denied', '--json', *args)
        return [json.loads(line) for line in output.splitlines()], error

    def grant(self, host):
        import acl
        env = self.env | {'XDG_DATA_HOME': str(self.base / 'data')}
        with redirect_stdout(io.StringIO()):
            acl.main(['add', '--tunnel', host], env)
        return env

    def test_denied_summary_groups_policy_denials_with_the_grant_command(self):
        records = [self.connect_denial('github.com', stamp=1796738790 + index) for index in range(14)]
        self.retained_log([ALLOWED, *records, DENIED, self.connect_denial('api.github.com')])
        output, error = self.show('--denied')
        self.assertIn('retained log 20261220T100000Z-session.Ret41n3d.jsonl', error)
        lines = output.splitlines()
        first, last = (time.strftime('%Y-%m-%d %H:%M:%S', time.localtime(1796738790 + offset)) for offset in (0, 13))
        self.assertEqual(lines[0], f'connect github.com:443 count=14 first={first} last={last} reasons=policy-denied')
        self.assertEqual(lines[1], f'  {netlog.PROFILE.name} --hull-acl add --tunnel github.com')
        self.assertTrue(lines[2].startswith('connect api.github.com:443 count=1 '))
        self.assertEqual(lines[3], f'  {netlog.PROFILE.name} --hull-acl add --tunnel api.github.com')
        self.assertTrue(lines[4].startswith('acl docs.test:443 count=1 '))
        self.assertEqual(lines[5], '  ' + netlog.ROUTE)
        self.assertEqual(len(lines), 6)

    def test_denials_a_tunnel_grant_cannot_admit_state_why(self):
        self.retained_log([self.connect_denial('internal.example.org', reason='unsafe-address'),
                           self.connect_denial('example.org', 8443),
                           self.connect_denial('github.com', reason='tls-identity'),
                           self.connect_denial('slow.example.org', reason='upstream-unavailable'),
                           self.connect_denial('nodns.example.org', reason='dns-failure'),
                           self.connect_denial('', 0, reason='invalid-request'),
                           self.connect_denial('odd.example.org', reason='new-code'),
                           {'time': 1796738791, 'session': 's', 'kind': 'mirror', 'outcome': 'denied', 'host': '',
                            'port': 0, 'reason': 'mirror-route-denied'}])
        groups, _ = self.denied_groups()
        found = {(group['host'], group['port']): group for group in groups if group['kind'] == 'connect'}
        expected = {('internal.example.org', 443): 'private or special address',
                    ('example.org', 8443): 'port 443 only',
                    ('github.com', 443): 'TLS rejection',
                    ('slow.example.org', 443): 'upstream unavailable',
                    ('nodns.example.org', 443): 'upstream unavailable',
                    ('', 0): 'invalid or IP-literal authority',
                    ('odd.example.org', 443): 'unclassified'}
        for key, text in expected.items():
            with self.subTest(destination=key):
                self.assertIn(text, found[key]['explanation'])
                self.assertIsNone(found[key]['command'])
        self.assertEqual([group['explanation'] for group in groups if group['kind'] == 'mirror'], [netlog.ROUTE])
        self.assertFalse([group for group in groups if group['command']])
        output, _ = self.show('--denied')
        self.assertNotIn('--tunnel', output)

    def test_host_granted_after_the_session_is_marked_without_a_command(self):
        self.retained_log([self.connect_denial('github.com'), self.connect_denial('api.github.com')])
        self.env = self.grant('github.com')
        before = sorted(path.relative_to(self.base) for path in (self.base / 'data').rglob('*'))
        groups, error = self.denied_groups()
        self.assertNotIn('warning', error)
        found = {group['host']: group for group in groups}
        self.assertEqual((found['github.com']['granted'], found['github.com']['command']), (True, None))
        self.assertEqual(found['api.github.com']['granted'], False)
        self.assertTrue(found['api.github.com']['command'].endswith('--hull-acl add --tunnel api.github.com'))
        output, _ = self.show('--denied')
        self.assertIn("  granted: the project's tunnel grants hold github.com", output)
        # The summary changes no ACL.
        self.assertEqual(sorted(path.relative_to(self.base) for path in (self.base / 'data').rglob('*')), before)

    def test_log_without_denials_succeeds_with_a_statement(self):
        self.retained_log([ALLOWED])
        output, error = self.show('--denied')
        self.assertEqual(output, '')
        self.assertIn('the log has no denials', error)

    def test_machine_readable_summary_prints_one_object_per_group(self):
        self.retained_log([self.connect_denial('github.com', stamp=1796738790),
                           self.connect_denial('github.com', reason='tls-timeout', stamp=1796738795),
                           self.connect_denial('example.org', 8443, stamp=1796738792)])
        groups, _ = self.denied_groups()
        self.assertEqual(groups[0], {'kind': 'connect', 'host': 'github.com', 'port': 443, 'count': 2,
                                     'first': 1796738790, 'last': 1796738795,
                                     'reasons': ['policy-denied', 'tls-timeout'], 'granted': False,
                                     'command': f'{netlog.PROFILE.name} --hull-acl add --tunnel github.com',
                                     'explanation': None})
        self.assertEqual({key: groups[1][key] for key in ('host', 'port', 'count', 'command')},
                         {'host': 'example.org', 'port': 8443, 'count': 1, 'command': None})
        self.assertEqual(groups[1]['explanation'], netlog.NOT_PORT)

    def test_follow_is_refused_without_reading_a_log(self):
        self.retained_log([self.connect_denial('github.com')])
        with patch.object(netlog, 'regular', side_effect=AssertionError('read a log')):
            for args in (('--denied', '--follow'), ('--follow', '--denied', '--json')):
                with self.subTest(args=args), self.assertRaisesRegex(SetupError, 'usage: --hull-netlog'):
                    self.show(*args)

    def test_denied_summary_of_a_running_session_reads_complete_lines_only(self):
        session = self.session(records=())
        (session / 'logs' / 'traffic.jsonl').write_text(
            json.dumps(self.connect_denial('github.com')) + '\n' + '{"kind": "connect", "outcome": "den')
        self.launch('activate', session)
        groups, error = self.denied_groups()
        self.assertIn('running session ' + session.name, error)
        self.assertEqual([(group['host'], group['count']) for group in groups], [('github.com', 1)])
        # --session selects a retained log, as in the record view.
        self.retained_log([self.connect_denial('example.org')])
        groups, error = self.denied_groups('--session', '1')
        self.assertIn('retained log', error)
        self.assertEqual([group['host'] for group in groups], ['example.org'])

    def test_denied_summary_of_a_truncated_log_says_denials_are_missing(self):
        marker = {'time': 1796738799, 'session': 's', 'kind': 'log', 'outcome': 'truncated',
                  'reason': 'traffic-log-limit'}
        self.retained_log([self.connect_denial('github.com'), marker])
        groups, error = self.denied_groups()
        self.assertIn('truncated; later denials are missing', error)
        self.assertEqual([group['host'] for group in groups], ['github.com'])

    def test_hostile_records_cannot_forge_a_command(self):
        self.retained_log([self.connect_denial('evil.example.org; rm -rf ~'), self.connect_denial('10.0.0.1'),
                           self.connect_denial('gith\x1bub.com'), {'outcome': 'denied', 'kind': 'connect'},
                           'not an object', self.connect_denial('ok.example.org', port='443')])
        groups, _ = self.denied_groups()
        self.assertFalse([group for group in groups if group['command']])
        self.assertTrue(all(group['explanation'].startswith('not grantable') for group in groups))
        for group in groups:
            self.assertNotIn('\x1b', group['host'])

    def test_readable_tunnel_records_name_their_grant(self):
        opened = {'time': 1, 'kind': 'connect', 'id': '0a1b2c3d', 'method': 'CONNECT', 'host': 'github.com',
                  'port': 443, 'path': '', 'outcome': 'allowed', 'status': 'open'}
        closed = {**opened, 'outcome': 'closed', 'bytes_out': 1, 'bytes_in': 2, 'duration_ms': 3}
        self.assertTrue(netlog.readable(json.dumps(opened)).endswith(' connect open github.com:443 [0a1b2c3d]'))
        self.assertTrue(netlog.readable(json.dumps(closed)).endswith(' github.com:443 out=1 in=2 3ms [0a1b2c3d]'))

    def test_runtime_directory_defaults_to_the_setup_location(self):
        self.assertEqual(netlog.runtime_dir({'HOME': '/home/u'}),
                         Path('/home/u/.local/state') / netlog.PROFILE.state_name)
        self.assertEqual(netlog.runtime_dir(self.env), self.runtime)


if __name__ == '__main__':
    unittest.main()
