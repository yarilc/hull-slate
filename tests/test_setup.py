"""Synthetic setup tests: native disposable state, fake engines, no credentials."""
import importlib.util
import io
import contextlib
import hashlib
import json
import os
from pathlib import Path
import pty
import select
import shlex
import shutil
import signal
import socket
import subprocess
import sys
import tempfile
import time
import unittest
from unittest.mock import call, patch

sys.path.insert(0, str(Path(__file__).resolve().parent))
from sandbox_profile import GUARD, PROFILE, ROOT, SHELL_FIXTURE, env as name, fixture_root, test_setting
sys.path.insert(0, str(ROOT / 'setup'))
import common
import diagnostics
import engine

WRAPPER = PROFILE.wrapper
COMMAND = PROFILE.name
CONFIG_HOME = PROFILE.config_home
CONFIG_ENV = PROFILE.config_dir_env
YOLO_ENV = PROFILE.approval_bypass_env
MAINTENANCE = name('MAINTENANCE')
# Setup proposes the profile's first method. Profiles may have only API-key
# methods, so the interactive login method is optional.
PROVIDER_METHOD = next(iter(PROFILE.auth))
LOGIN_METHOD = next((method for method, item in PROFILE.auth.items() if 'login_args' in item), None)
KEY_METHOD = next(method for method, item in PROFILE.auth.items() if 'credential_env' in item)
LOGIN_ARGS = PROFILE.auth[LOGIN_METHOD]['login_args'] if LOGIN_METHOD else None
CREDENTIAL = PROFILE.auth[KEY_METHOD]['credential_env']

spec = importlib.util.spec_from_file_location('sandbox_setup', ROOT / 'setup/setup.py')
setup = importlib.util.module_from_spec(spec)
spec.loader.exec_module(setup)


def pty_run(command, env, cwd, answers, timeout=30):
    """Wait for prompts before sending answers; never leave an interactive child.

    A None answer sends SIGTERM. Python's input() loses a signal that arrives
    between its prompt and its read, which a loaded host makes likely, so the
    signal is repeated while the child neither exits nor writes."""
    master, slave = pty.openpty()
    proc = subprocess.Popen(command, env=env, cwd=cwd, stdin=slave, stdout=slave, stderr=slave,
                            start_new_session=True)
    os.close(slave)
    output = b''
    offset = 0
    signalled_at, signalled_size = None, 0
    deadline = time.monotonic() + timeout
    try:
        for prompt, answer in answers:
            while prompt.encode() not in output[offset:]:
                if time.monotonic() >= deadline:
                    raise AssertionError('PTY prompt timeout: ' + prompt + '\n' + output.decode(errors='replace'))
                ready, _, _ = select.select([master], [], [], 0.1)
                if ready:
                    try:
                        chunk = os.read(master, 65536)
                    except OSError:
                        chunk = b''
                    if not chunk:
                        raise AssertionError('PTY closed before: ' + prompt + '\n' + output.decode(errors='replace'))
                    output += chunk
            offset = len(output)
            if answer is None:
                proc.send_signal(signal.SIGTERM)
                signalled_at, signalled_size = time.monotonic(), len(output)
            else:
                os.write(master, answer.encode() + b'\n')
        while True:
            if time.monotonic() >= deadline:
                raise AssertionError('PTY completion timeout\n' + output.decode(errors='replace'))
            ready, _, _ = select.select([master], [], [], 0.1)
            if ready:
                try:
                    chunk = os.read(master, 65536)
                except OSError:
                    chunk = b''
                if not chunk:
                    break
                output += chunk
            elif proc.poll() is not None:
                break
            elif (signalled_at is not None and len(output) == signalled_size
                  and time.monotonic() - signalled_at >= 0.5):
                proc.send_signal(signal.SIGTERM)
                signalled_at = time.monotonic()
        return proc.wait(timeout=2), output.decode(errors='replace')
    finally:
        if proc.poll() is None:
            os.killpg(proc.pid, signal.SIGKILL)
        proc.wait()
        os.close(master)


FAKE_PODMAN_TEMPLATE = r'''#!/usr/bin/env python3
import hashlib, json, os, sys
from pathlib import Path
args=sys.argv[1:]
arch={'x86_64':'amd64','aarch64':'arm64'}[os.uname().machine]
with open(os.environ['SETUP_TEST_LOG'], 'a') as output:
    output.write(json.dumps({'args':args, 'maintenance':os.environ.get('@MAINTENANCE@'),
                            'endpoint':os.environ.get('CONTAINER_HOST')})+'\n')
if os.environ.get('SETUP_TEST_FAIL') == 'query' and 'info' in args: sys.exit(125)
if 'info' in args:
    template=args[-1]
    if 'RemoteSocket.Path' in template: print('true '+os.environ.get('SETUP_TEST_SOCKET','/run/user/1000/podman/podman.sock'))
    elif 'NetworkBackend' in template: print('netavark')
    elif 'CgroupControllers' in template: print(os.environ.get('SETUP_TEST_CONTROLLERS', '[cpu memory pids]'))
    elif 'CgroupManager' in template: print(os.environ.get('SETUP_TEST_CGROUP_MANAGER', 'systemd'))
    elif 'Host.Kernel' in template: print(os.environ.get('SETUP_TEST_KERNEL', '6.6.87.2-microsoft-standard-WSL2'))
    elif 'SECCOMPProfilePath' in template: print(os.environ.get('SETUP_TEST_SECCOMP', ''))
    elif 'SELinuxEnabled' in template: print(os.environ.get('SETUP_TEST_SELINUX', 'false'))
    elif 'json .Host' in template:
        print(json.dumps({'kernel':'6.6.87.2-microsoft-standard-WSL2','arch':arch,
           'security':{'seccompEnabled':True,'selinuxEnabled':False,'apparmorEnabled':False}}))
    else: print(os.environ.get('SETUP_TEST_ENGINE','true linux '+('true' if os.environ.get('CONTAINER_HOST') else 'false')))
elif args[0]=='version': print('4.9.3')
elif args[:2]==['image','exists']:
    sys.exit(125 if os.environ.get('SETUP_TEST_FAIL')=='inspect' else 1 if os.environ.get('SETUP_TEST_MISSING')=='1' else 0)
elif args[:2]==['image','inspect']:
    if '{{.Os}} {{.Architecture}}' in args:
        print(os.environ.get('SETUP_TEST_IMAGE_PLATFORM', 'linux ' + arch))
    elif '{{json .Labels}}' in args:
        print(os.environ.get('SETUP_TEST_IMAGE_LABELS', 'null'))
    else:
        print(os.environ.get('SETUP_TEST_TAG_COUNT','1') if 'RepoTags' in args[-2] else 'sha256:'+'a'*64)
elif args[0] in ('build','pull','tag','untag'):
    if os.environ.get('SETUP_TEST_FAIL')==args[0]: sys.exit(125)
elif args[0]=='run' and os.environ.get('SETUP_TEST_GUARD_OUTPUT'):
    mounts = [args[i+1].rsplit(':', 2) for i, part in enumerate(args) if part == '--volume']
    (source, _, _), (output_dir, _, _) = mounts
    source, output_dir = Path(source), Path(output_dir)
    with open(os.environ['SETUP_TEST_GUARD_OUTPUT'], 'w') as snapshot:
        json.dump({'inputs': {path.name: hashlib.sha256(path.read_bytes()).hexdigest()
                              for path in source.iterdir()},
                   'modes': [path.stat().st_mode & 0o777 for path in (source, output_dir)]}, snapshot)
    (output_dir / 'hull-egress-guard').write_bytes(b'#!/bin/sh\n[ "$1" = --version ]\n')
elif args[0]=='run' and '--cidfile' in args:
    with open(args[args.index('--cidfile')+1], 'w') as output: output.write('d'*64+'\n')
    sys.exit(17)
elif args[0]=='rm': sys.exit(0)
else: sys.exit(125)
'''
FAKE_PODMAN = FAKE_PODMAN_TEMPLATE.replace('@MAINTENANCE@', MAINTENANCE)
# A usable systemd user manager: setup then offers every network mode, as on
# hosts where it could start the user podman.socket.
FAKE_SYSTEMCTL = '#!/bin/sh\n[ "$1 $2" = "--user show-environment" ] && exit 0\nexit 1\n'


def install_fake_systemctl(directory):
    path = Path(directory) / 'systemctl'
    path.write_text(FAKE_SYSTEMCTL)
    path.chmod(0o700)


class SetupTests(unittest.TestCase):
    def setUp(self):
        parent = test_setting('TEST_TMPDIR') or test_setting('TEST_STATE_ROOT')
        if not parent:
            parent = '/home/node' if Path('/home/node').is_dir() else str(Path.home())
        self.tmp = tempfile.TemporaryDirectory(prefix='hull-setup-', dir=parent)
        self.addCleanup(self.tmp.cleanup)
        self.base = Path(self.tmp.name)
        self.home = self.base / 'home'
        self.home.mkdir(mode=0o700)
        self.workspace = self.base / 'workspace with spaces'
        self.workspace.mkdir()
        self.bin = self.base / 'bin'
        self.bin.mkdir()
        self.log = self.base / 'calls.jsonl'
        # The engine host's default seccomp profile, from which setup derives the engine's.
        self.seccomp = self.base / 'default-seccomp.json'
        self.seccomp.write_text(json.dumps({'defaultAction': 'SCMP_ACT_ERRNO', 'syscalls': [
            {'names': ['sethostname'], 'action': 'SCMP_ACT_ALLOW', 'includes': {'caps': ['CAP_SYS_ADMIN']}}]}))
        self.env = {'PATH': str(self.bin) + ':' + os.environ['PATH'], 'HOME': str(self.home),
                    'SETUP_TEST_LOG': str(self.log), 'SETUP_TEST_SECCOMP': str(self.seccomp)}
        fake = self.bin / 'podman'
        fake.write_text(FAKE_PODMAN)
        fake.chmod(0o700)
        install_fake_systemctl(self.bin)
        self.value = common.defaults(self.base / 'installed')
        self.value.update(network='unrestricted', auth=PROVIDER_METHOD, endpoint='local',
                          command=str(self.bin / COMMAND))

    def calls(self):
        return [json.loads(line) for line in self.log.read_text().splitlines()] if self.log.exists() else []

    def release(self, name='first'):
        root = Path(self.value['installation'])
        (root / 'releases').mkdir(mode=0o700, parents=True, exist_ok=True)
        release = root / 'releases' / name
        release.mkdir(mode=0o700)
        setup.copy_inputs(release)
        common.save(release / 'setup.json', self.value)
        return root, release

    def answers(self, **changes):
        value = self.value | changes
        result = [('Protected native installation directory', value['installation']),
                  ('Network mode', value['network'])]
        if value['network'] != 'offline':
            result += [('Authentication method', value['auth'])]
        result += [('State mode', 'isolated'), ('Private isolated state directory', str(self.base / 'state')),
                   ('Enable ' + PROFILE.display_name + ' permission bypass', 'no'),
                   ('Use parent-directory worktree scope', 'no'), ('Agent memory limit', ''),
                   ('Agent CPU limit', ''), ('Agent process limit', ''), ('Session lifetime in seconds', ''),
                   ('Trust a host CA bundle', 'no'),
                   ('Managed launch command path', value['command']), ('Podman launch endpoint', value['endpoint'])]
        if value['network'] == 'provider':
            result += [('Private native egress runtime directory', str(self.base / 'egress'))]
        return result

    def test_diagnostics_reclassifies_only_complete_known_lines_at_any_chunk_boundary(self):
        for original, expected in ((b'ERRO[0074] Should restart: false\n', b'INFO[0074] Should restart: false\n'),
                                   (b'time="2026-11-07T12:11:46Z" level=error msg="Should restart: false"\n',
                                    b'time="2026-11-07T12:11:46Z" level=info msg="Should restart: false"\n')):
            for split in range(len(original) + 1):
                stream = diagnostics.Diagnostics()
                result = stream.feed(original[:split]) + stream.feed(original[split:]) + stream.finish()
                self.assertEqual(result, expected)
        stream = diagnostics.Diagnostics()
        message = b'\x1b[31mERRO\x1b[0m[0074] Should restart: false\r\n'
        result = b''.join(stream.feed(bytes([byte])) for byte in message) + stream.finish()
        self.assertEqual(result, b'\x1b[36mINFO\x1b[0m[0074] Should restart: false\r\n')

    def test_diagnostics_preserves_errors_binary_bytes_and_unterminated_records(self):
        for message in (b'ERRO[0074] Should restart: true\n', b'ERRO[0074] Should restart: false extra\n',
                        b'ERRO[0074] Failed to check if container should restart: unavailable\n',
                        b'ERRO[0074] Should restart: false', b'prefix ERRO[0074] Should restart: false\n',
                        b'time="2026-11-07T12:11:46Z" level=error msg="genuine failure"\n',
                        b'time="2026-11-07T12:11:46Z" level=error msg="Should restart: true"\n',
                        b'\0\xff\r\n', b'ERRO[' + b'9' * 10000):
            stream = diagnostics.Diagnostics()
            self.assertEqual(stream.feed(message) + stream.finish(), message)
            self.assertLess(len(stream.pending), 128)

    def test_diagnostics_forwards_interactive_prompts_without_waiting_for_newline(self):
        stream = diagnostics.Diagnostics()
        for chunk in (b'Paste code here > ', b'\xf0\x9f', b'\x98\x80', b'\r', b'prompt\n'):
            self.assertEqual(stream.feed(chunk), chunk)
        self.assertEqual(stream.finish(), b'')

    def test_questionnaire_defaults_and_retries_without_delegation(self):
        with patch.dict(os.environ, self.env, clear=True), patch.object(setup, 'SOURCE', ROOT):
            # Provider/account defaults remain selected through input retries;
            # host Podman delegation is no longer asked or saved.
            answers = iter([str(self.base / 'installed'), 'invalid', '', 'yes', '', 'shared', '',
                            'no', 'no', '', '', '', '', 'no', str(self.bin / COMMAND), 'default', ''])
            with patch('builtins.input', side_effect=lambda prompt: next(answers)), patch('builtins.print'):
                value, old = setup.questionnaire()
            self.assertIsNone(old)
            self.assertEqual(value['network'], 'provider')
            self.assertFalse(set(common.DELEGATION) & set(value))
            self.assertEqual(value['auth'], PROVIDER_METHOD)

    def test_basic_questionnaire_uses_fixed_defaults_with_saved_advanced_choices(self):
        cases = (False, True)
        for saved in cases:
            with self.subTest(saved=saved), patch.dict(os.environ, self.env, clear=True), \
                    patch.object(setup, 'SOURCE', ROOT), \
                    patch.object(setup, 'verified_endpoint', return_value='default'), \
                    patch.object(setup, 'acknowledge_network', return_value=True), \
                    patch('builtins.input', side_effect=['', '', '', 'yes', '']), patch('builtins.print'):
                if saved:
                    root, release = self.release()
                    (root / 'current').symlink_to(release.relative_to(root))
                    env = {'WRAPPER_WINDOWS_SETUP': '1', 'WRAPPER_WINDOWS_INSTALLATION': str(root)}
                    saved_value = self.value | {'memory_limit': '8g', 'cpu_limit': '3', 'pids_limit': '64',
                                                'run_timeout': '300', 'trust_ca': True,
                                                'ca_bundle': str(self.base / 'previous.pem'),
                                                'worktree': True}
                    common.save(release / 'override.json', saved_value)
                    (release / 'override.json').replace(release / 'setup.json')
                else:
                    env = {}
                with patch.dict(os.environ, env):
                    value, old = setup.questionnaire(advanced=False)
                self.assertEqual(old is not None, saved)
                self.assertEqual((value['network'], value['auth'], value['yolo']),
                                 ('provider', PROVIDER_METHOD, True))
                self.assertEqual((value['memory_limit'], value['cpu_limit'], value['pids_limit']), ('6g', '4', '1024'))
                self.assertEqual(value['run_timeout'], '300' if saved else '0')
                self.assertEqual(value['worktree'], saved)
                self.assertEqual(value['ca_bundle'], '/etc/ssl/certs/ca-certificates.crt')
                self.assertEqual([call.args[0] for call in input.call_args_list], [
                    'Agent memory limit (integer with k, m or g unit) [6g]: ',
                    'Agent CPU limit (CPUs, up to 3 decimals) [4]: ',
                    'Agent process limit [1024]: ',
                    'Trust a host CA bundle? (yes/no) [no]: ',
                    ('CA bundle file (inside the Linux Podman Machine)' if saved else 'CA bundle file')
                    + ' [/etc/ssl/certs/ca-certificates.crt]: ',
                ])

    def test_basic_provider_question_requires_a_choice_without_saved_preferences(self):
        methods = tuple(PROFILE.auth)
        selected = methods[-1]
        with patch.dict(os.environ, self.env, clear=True), \
                patch.object(setup.PROFILE, 'prompt_for_provider', True), \
                patch.object(setup, 'verified_endpoint', return_value='default'), \
                patch.object(setup, 'acknowledge_network', return_value=True) as acknowledge, \
                patch.object(setup, 'resource_and_ca_questions'), \
                patch('builtins.input', side_effect=['', 'unsupported', selected]) as answer, \
                patch('builtins.print') as printed:
            value, old = setup.questionnaire(advanced=False)
        self.assertIsNone(old)
        self.assertEqual(value['auth'], selected)
        label = 'Provider (' + ', '.join(methods) + ') []: '
        self.assertEqual([call.args[0] for call in answer.call_args_list], [label] * 3)
        self.assertEqual(printed.call_args_list.count(call('Choose one of: ' + ', '.join(methods))), 2)
        acknowledge.assert_called_once_with('provider', Path(value['installation']))

    def test_basic_provider_question_uses_active_or_recovered_method_as_default(self):
        root, release = self.release()
        changed, saved = tuple(PROFILE.auth)[:2]
        value = self.value | {'auth': saved}
        common.save(release / 'override.json', value)
        (release / 'override.json').replace(release / 'setup.json')
        pointer = root / 'current'
        pointer.symlink_to(release.relative_to(root))
        host_root = self.base / 'hull'
        host_root.mkdir(mode=0o700)
        env = self.env | {'WRAPPER_HOST_SANDBOX_DIR': str(host_root),
                          'WRAPPER_MACOS_INSTALLATION': str(root)}
        common.save_host_preferences(value, env=env)
        for restored, answer, expected in ((False, '', saved), (False, changed, changed), (True, '', saved)):
            with self.subTest(restored=restored, answer=answer), \
                    patch.dict(os.environ, env, clear=True), \
                    patch.object(setup.PROFILE, 'prompt_for_provider', True), \
                    patch.object(setup, 'verified_endpoint', return_value='default'), \
                    patch.object(setup, 'acknowledge_network', return_value=True), \
                    patch.object(setup, 'resource_and_ca_questions'), \
                    patch('builtins.input', return_value=answer) as prompt, patch('builtins.print'):
                if restored:
                    pointer.unlink()
                chosen, old = setup.questionnaire(advanced=False)
                prompt.assert_called_once_with('Provider (' + ', '.join(PROFILE.auth) + f') [{saved}]: ')
                self.assertEqual(old, None if restored else release)
                self.assertEqual(chosen['auth'], expected)

    def test_basic_provider_question_skips_profiles_with_zero_or_one_method(self):
        for auth in ({}, {method: PROFILE.auth[method] for method in tuple(PROFILE.auth)[:1]}):
            with self.subTest(auth=auth), patch.object(setup.PROFILE, 'auth', auth), \
                    patch.object(setup.PROFILE, 'prompt_for_provider', True), \
                    patch.object(setup, 'verified_endpoint', return_value='default'), \
                    patch.object(setup, 'acknowledge_network', return_value=True), \
                    patch.object(setup, 'resource_and_ca_questions'), patch('builtins.input') as prompt:
                value = setup.basic_questionnaire(self.value.copy(), self.base, '')
                prompt.assert_not_called()
                self.assertEqual(value['auth'], next(iter(auth), 'none'))
                self.assertEqual(value['network'], 'provider' if auth else 'mirror')

    def test_cancelling_basic_provider_question_precedes_acknowledgement_and_preparation(self):
        with patch.dict(os.environ, self.env, clear=True), \
                patch.object(setup.PROFILE, 'prompt_for_provider', True), \
                patch.object(setup, 'verified_endpoint', return_value='default'), \
                patch.object(setup, 'acknowledge_network') as acknowledge, \
                patch.object(setup, 'resource_and_ca_questions') as resources, \
                patch('builtins.input', side_effect=EOFError), patch('builtins.print'), \
                self.assertRaises(EOFError):
            setup.questionnaire(advanced=False)
        acknowledge.assert_not_called()
        resources.assert_not_called()
        self.assertFalse(self.calls())
        self.assertFalse((self.home / '.local').exists())

    def test_basic_rejects_an_unreadable_bundle_before_preparation(self):
        value = self.value | {'trust_ca': True, 'ca_bundle': str(self.base / 'missing.pem')}
        with patch.dict(os.environ, self.env, clear=True), patch.object(Path, 'cwd', return_value=self.workspace):
            with self.assertRaisesRegex(common.SetupError, 'CA bundle must be a readable regular file'):
                setup.planned_paths(value)
        self.assertFalse(Path(value['installation']).exists())
        self.assertFalse(self.calls())

    def test_windows_setup_reports_guest_capacity_and_global_wsl_settings(self):
        readings = (
            (12, 'MemTotal:       16777216 kB\nMemFree: 4096 kB\n', '12', '16384.0 MiB'),
            (OSError('CPU count unavailable'), 'MemTotal: 1048576 kB\n', 'unavailable', '1024.0 MiB'),
            (8, OSError('meminfo unavailable'), '8', 'unavailable'),
            (8, 'MemFree: 4096 kB\n', '8', 'unavailable'),
        )
        for advanced in (False, True):
            for cpus, meminfo, expected_cpus, expected_memory in readings:
                with self.subTest(advanced=advanced, cpus=cpus, memory=meminfo):
                    output = io.StringIO()
                    environment = self.env | {'WRAPPER_WINDOWS_SETUP': '1', 'WRAPPER_HOST_CA_TRUST': '0'}
                    with patch.dict(os.environ, environment, clear=True), \
                            patch.object(setup.os, 'sysconf', side_effect=[cpus]) as read_cpus, \
                            patch.object(setup.Path, 'read_text', autospec=True, side_effect=[meminfo]) as read_memory, \
                            patch.object(setup, 'ask', side_effect=lambda label, default: default), \
                            patch.object(setup.subprocess, 'run') as command, contextlib.redirect_stdout(output):
                        setup.resource_and_ca_questions(self.value.copy(), advanced=advanced)
                    read_cpus.assert_called_once_with('SC_NPROCESSORS_ONLN')
                    read_memory.assert_called_once_with(Path('/proc/meminfo'), encoding='ascii')
                    command.assert_not_called()
                    text = output.getvalue()
                    self.assertIn(f'Online CPUs: {expected_cpus}, total memory: {expected_memory}.', text)
                    self.assertLess(text.index('WSL 2 machine resources'), text.index('Agent containers always run'))
                    self.assertIn('processors and memory', text)
                    self.assertIn(r'%USERPROFILE%\.wslconfig', text)
                    self.assertIn('apply to all WSL 2 distributions', text)
                    self.assertIn('wsl --shutdown stops all running WSL distributions', text)

    def test_host_ca_trust_handoff_skips_double_prompt_and_resolves_bundle(self):
        bundle = self.base / 'system-ca.crt'
        bundle.write_text('-----BEGIN CERTIFICATE-----\nMIIB\n-----END CERTIFICATE-----\n')
        # Basic setup with WRAPPER_HOST_CA_TRUST=0: skips CA opt-in and bundle prompts.
        with patch.dict(os.environ, self.env | {'WRAPPER_HOST_CA_TRUST': '0'}, clear=True), \
                patch.object(setup, 'SOURCE', ROOT), \
                patch.object(setup, 'verified_endpoint', return_value='default'), \
                patch.object(setup, 'acknowledge_network', return_value=True), \
                patch('builtins.input', side_effect=['', '', '']) as mocked_input, patch('builtins.print'):
            value, _ = setup.questionnaire(advanced=False)
        self.assertFalse(value['trust_ca'])
        self.assertEqual(value['ca_bundle'], '')
        self.assertEqual(len(mocked_input.call_args_list), 3)

        # Basic setup with WRAPPER_HOST_CA_TRUST=1: auto-resolves imported bundle without asking again.
        with patch.dict(os.environ, self.env | {'WRAPPER_HOST_CA_TRUST': '1', 'WRAPPER_WINDOWS_SETUP': '1'}, clear=True), \
                patch.object(setup, 'SOURCE', ROOT), \
                patch.object(setup, 'SYSTEM_CA_BUNDLES', (str(self.base / 'absent.crt'), str(bundle))), \
                patch.object(setup, 'verified_endpoint', return_value='default'), \
                patch.object(setup, 'acknowledge_network', return_value=True), \
                patch('builtins.input', side_effect=['', '', '']) as mocked_input, patch('builtins.print'):
            value, _ = setup.questionnaire(advanced=False)
        self.assertTrue(value['trust_ca'])
        self.assertEqual(value['ca_bundle'], str(bundle))
        self.assertEqual(len(mocked_input.call_args_list), 3)

        # Advanced setup with WRAPPER_HOST_CA_TRUST=1: skips yes/no, proposes imported bundle, accepts custom path.
        custom = self.base / 'custom-ca.crt'
        custom.write_text('-----BEGIN CERTIFICATE-----\nMIIC\n-----END CERTIFICATE-----\n')
        adv_value = self.value.copy()
        with patch.dict(os.environ, self.env | {'WRAPPER_HOST_CA_TRUST': '1', 'WRAPPER_MACOS_INSTALLATION': '/opt/s'}, clear=True), \
                patch.object(setup, 'SYSTEM_CA_BUNDLES', (str(bundle),)), \
                patch('builtins.input', side_effect=['', '', '', '', str(custom)]) as mocked_input, patch('builtins.print'):
            setup.resource_and_ca_questions(adv_value, advanced=True)
        self.assertTrue(adv_value['trust_ca'])
        self.assertEqual(adv_value['ca_bundle'], str(custom))
        self.assertEqual(mocked_input.call_args_list[-1].args[0],
                         f'CA bundle file (inside the Linux Podman Machine) [{bundle}]: ')

        # Invalid WRAPPER_HOST_CA_TRUST fails closed.
        bad_value = self.value.copy()
        with patch.dict(os.environ, self.env | {'WRAPPER_HOST_CA_TRUST': 'invalid'}, clear=True), \
                patch('builtins.input', side_effect=['', '', '']), patch('builtins.print'):
            with self.assertRaisesRegex(common.SetupError, 'WRAPPER_HOST_CA_TRUST'):
                setup.resource_and_ca_questions(bad_value, advanced=False)

    def test_legacy_acknowledgements_preserve_mirror_decisions(self):
        root = Path(self.value['installation'])
        root.mkdir(mode=0o700)
        record = root / 'network-acknowledgements.json'
        for saved in ([], ['provider'], ['mirror'], ['provider', 'mirror']):
            with self.subTest(saved=saved):
                record.write_text(json.dumps(saved))
                record.chmod(0o600)
                with patch.dict(os.environ, self.env, clear=True), patch('builtins.print'), \
                        patch.object(Path, 'cwd', return_value=self.workspace), \
                        patch.object(setup, 'yes', return_value=True) as confirm:
                    self.assertTrue(setup.acknowledge_network('provider', root))
                    confirm.assert_not_called()
                    self.assertEqual(json.loads(record.read_text()), saved)
                    self.assertTrue(setup.acknowledge_network('mirror', root))
                    self.assertEqual(confirm.call_count, 0 if 'mirror' in saved else 1)
                self.assertEqual(set(setup.read_acknowledgements(root)), set(saved) | {'mirror'})
        self.assertEqual(record.stat().st_mode & 0o777, 0o600)
        (root / 'unsafe').symlink_to(record)
        (root / 'unsafe').replace(record)
        with self.assertRaisesRegex(common.SetupError, 'must not be a symlink'):
            setup.read_acknowledgements(root)
        with patch.object(setup, 'yes', side_effect=AssertionError('unexpected prompt')):
            self.assertTrue(setup.acknowledge_network('provider', root))

    def questionnaire_output(self, inputs):
        answers, printed = iter(inputs), []
        with patch.dict(os.environ, self.env, clear=True), patch.object(setup, 'SOURCE', ROOT), \
                patch('builtins.input', side_effect=lambda prompt: (printed.append(prompt), next(answers))[1]), \
                patch('builtins.print', side_effect=lambda *a, **k: printed.append(' '.join(map(str, a)))):
            value, _ = setup.questionnaire()
        self.assertRaises(StopIteration, next, answers)
        return value, '\n'.join(printed)

    def test_provider_selection_proceeds_without_acknowledgement(self):
        value, output = self.questionnaire_output([
            str(self.base / 'installed'), 'provider', '', 'shared', '', 'no', 'no', '', '', '', '', 'no',
            str(self.bin / COMMAND), '', str(self.base / 'egress')])
        self.assertEqual(value['network'], 'provider')
        self.assertEqual(output.count('Network mode ['), 1)
        self.assertNotIn('Acknowledge', output)
        self.assertNotIn('foreign credentials', output)
        self.assertFalse([key for key in value if 'ack' in key])
        self.assertEqual(set(value), set(common.defaults()))

    def test_unrestricted_selection_has_no_provider_notice(self):
        value, output = self.questionnaire_output([
            str(self.base / 'installed'), 'unrestricted', '', 'shared', '', 'no', 'no', '', '', '', '', 'no',
            str(self.bin / COMMAND), ''])
        self.assertEqual(value['network'], 'unrestricted')
        self.assertNotIn('Residual exfiltration', output)

    def test_state_explanation_names_shared_directories(self):
        for directories, expected in (
            ((), 'no other'),
            (('.local/share/fixture', '.local/state/fixture'), '.local/share/fixture, .local/state/fixture'),
        ):
            with self.subTest(directories=directories), patch.object(setup.PROFILE, 'shared_dirs', directories):
                _, output = self.questionnaire_output([
                    str(self.base / 'installed'), 'unrestricted', '', 'shared', '', 'no', 'no', '', '', '', '', 'no',
                    str(self.bin / COMMAND), ''])
                lines = output.splitlines()
                prompt = next(index for index, line in enumerate(lines) if line.startswith('State mode ['))
                self.assertEqual(lines[prompt - 1],
                                 f'shared exposes your selected host {setup.NAME} credentials and shared {expected} '
                                 'configuration. isolated starts a fresh private home; nothing is copied.')

    def test_launch_service_checks_endpoints_then_the_user_manager(self):
        runtime = str(self.base / 'runtime')
        default = 'unix://' + runtime + '/podman/podman.sock'
        saved = self.value | {'endpoint': 'unix:///saved/podman.sock'}
        env = self.env | {'CONTAINER_HOST': 'unix:///explicit/podman.sock', 'XDG_RUNTIME_DIR': runtime}
        absent = common.SetupError('absent')
        with patch.dict(os.environ, env, clear=True):
            with patch.object(setup, 'verify_socket', side_effect=absent) as verify, \
                    patch.object(setup, 'user_manager', return_value=False) as manager:
                self.assertFalse(setup.launch_service(saved))
            self.assertEqual([call.args[0] for call in verify.call_args_list],
                             ['unix:///explicit/podman.sock', 'unix:///saved/podman.sock', default])
            manager.assert_called_once()
            # The first answering endpoint settles it; the manager is not consulted.
            with patch.object(setup, 'verify_socket', side_effect=[absent, None]) as verify, \
                    patch.object(setup, 'user_manager') as manager:
                self.assertTrue(setup.launch_service(saved))
            self.assertEqual(verify.call_count, 2)
            manager.assert_not_called()
            # No endpoint answers, but a user manager could start the user socket.
            with patch.object(setup, 'verify_socket', side_effect=absent), \
                    patch.object(setup, 'user_manager', return_value=True):
                self.assertTrue(setup.launch_service(saved))
        # A saved local engine and no CONTAINER_HOST leave only the default endpoint.
        with patch.dict(os.environ, self.env | {'XDG_RUNTIME_DIR': runtime}, clear=True), \
                patch.object(setup, 'verify_socket', side_effect=absent) as verify, \
                patch.object(setup, 'user_manager', return_value=False):
            self.assertFalse(setup.launch_service(self.value))
        self.assertEqual([call.args[0] for call in verify.call_args_list], [default])
        self.assertFalse(self.calls())

    def test_user_manager_needs_a_working_systemctl_user_session(self):
        failing = self.base / 'failing-bin'
        failing.mkdir()
        (failing / 'systemctl').write_text('#!/bin/sh\nexit 1\n')
        (failing / 'systemctl').chmod(0o700)
        empty = self.base / 'empty-bin'
        empty.mkdir()
        for path, expected in ((str(self.bin), True), (str(failing), False), (str(empty), False)):
            with self.subTest(path=path), patch.dict(os.environ, self.env | {'PATH': path}, clear=True):
                self.assertEqual(setup.user_manager(os.environ.copy()), expected)

    def no_service_questionnaire(self, inputs, **env):
        answers, printed = iter(inputs), []
        with patch.dict(os.environ, self.env | env, clear=True), patch.object(setup, 'SOURCE', ROOT), \
                patch.object(setup, 'launch_service', return_value=False), \
                patch('builtins.input', side_effect=lambda prompt: (printed.append(prompt), next(answers))[1]), \
                patch('builtins.print', side_effect=lambda *a, **k: printed.append(' '.join(map(str, a)))):
            try:
                value, _ = setup.questionnaire()
            except common.SetupError as error:
                value = error
        self.assertRaises(StopIteration, next, answers)
        return value, '\n'.join(printed)

    def test_restricted_mode_proposes_a_service_endpoint_over_a_saved_local_engine(self):
        # container-setup: Restricted modes propose a service endpoint.
        self.value.update(network='unrestricted', auth='none', endpoint='local')
        root, release = self.release()
        (root / 'current').symlink_to(release.relative_to(root))
        for network, expected in (('offline', 'default'), ('', 'local')):
            with self.subTest(network=network or 'saved unrestricted'):
                printed = []

                def answer(prompt):
                    if prompt.startswith('Podman launch endpoint') and any(
                            item.startswith('Podman launch endpoint') for item in printed):
                        raise AssertionError('the proposed endpoint was refused')
                    printed.append(prompt)
                    if prompt.startswith('Protected native installation directory'):
                        return str(root)
                    return network if prompt.startswith('Network mode') else ''
                with patch.dict(os.environ, self.env, clear=True), patch.object(setup, 'SOURCE', ROOT), \
                        patch.object(setup, 'launch_service', return_value=True), \
                        patch('builtins.input', side_effect=answer), \
                        patch('builtins.print', side_effect=lambda *a, **k: printed.append(' '.join(map(str, a)))):
                    value, _ = setup.questionnaire()
                output = '\n'.join(printed)
                self.assertEqual(value['endpoint'], expected)
                self.assertIn('Podman launch endpoint [' + expected + ']', output)
                self.assertNotIn('This mode requires a same-host Unix service.', output)

    def test_without_a_launch_service_only_unrestricted_networking_is_offered(self):
        runtime = '/mnt/wslg/runtime-dir'
        value, output = self.no_service_questionnaire([
            str(self.base / 'installed'), 'yes', '', 'shared', '', 'no', 'no', '', '', '', '', 'no',
            str(self.bin / COMMAND)], XDG_RUNTIME_DIR=runtime)
        self.assertEqual((value['network'], value['endpoint']), ('unrestricted', 'local'))
        self.assertFalse(set(common.DELEGATION) & set(value))
        self.assertIn('No same-host Podman launch service answers', output)
        self.assertIn('only unrestricted networking can be prepared', output)
        self.assertIn('Continue with unrestricted networking? (yes/no) [no]', output)
        for absent in ('Network mode [', 'Delegate the host Podman API', 'Podman launch endpoint', runtime,
                       'podman.sock', 'cannot be kept'):
            self.assertNotIn(absent, output)

    def test_declined_unrestricted_networking_without_a_service_changes_nothing(self):
        error, output = self.no_service_questionnaire([str(self.base / 'installed'), 'no'])
        self.assertIsInstance(error, common.SetupError)
        for text in ('Unrestricted networking not confirmed', 'nothing was changed', 'start one',
                     'CONTAINER_HOST', 'rerun setup', 'docs/setup.md'):
            self.assertIn(text, str(error))
        self.assertFalse(Path(self.value['installation']).exists())
        self.assertFalse(self.calls())

    def test_saved_offline_mode_without_a_service_needs_explicit_confirmation(self):
        self.value.update(network='offline', auth='none', endpoint='default')
        root, release = self.release()
        (root / 'current').symlink_to(release.relative_to(root))
        value, output = self.no_service_questionnaire([
            str(root), 'yes', '', 'shared', '', 'no', 'no', '', '', '', '', 'no', str(self.bin / COMMAND)])
        self.assertEqual((value['network'], value['endpoint']), ('unrestricted', 'local'))
        self.assertIn('The saved network mode offline cannot be kept without a launch service.', output)
        self.assertNotIn('Network mode [', output)
        error, output = self.no_service_questionnaire([str(root), 'no'])
        self.assertIsInstance(error, common.SetupError)
        self.assertEqual(json.loads((release / 'setup.json').read_text())['network'], 'offline')

    def saved_delegation_release(self, **changes):
        """A release whose schema-2 preferences still enable host Podman delegation."""
        root, release = self.release()
        legacy = {key: item for key, item in self.value.items() if key not in common.ENGINE_FIELDS} | {
            'schema_version': 2, 'podman': True, 'delegation_socket': '/separate/delegated.sock'}
        (release / 'setup.json').write_text(json.dumps(legacy | changes))
        return root, release

    def test_saved_delegation_is_migrated_by_setup_with_a_notice(self):
        self.value.update(network='unrestricted', endpoint='default')
        root, release = self.saved_delegation_release()
        (root / 'current').symlink_to(release.relative_to(root))
        value, output = self.no_service_questionnaire([
            str(root), 'yes', '', 'shared', '', 'no', 'no', '', '', '', '', 'no', str(self.bin / COMMAND)])
        self.assertEqual((value['network'], value['endpoint']), ('unrestricted', 'local'))
        self.assertFalse(set(common.DELEGATION) & set(value))
        self.assertIn('The saved host Podman delegation was removed and will not be kept.', output)
        self.assertIn('--hull-toolchain add', output)

    def test_saved_delegation_stops_launches_until_setup_migrates_it(self):
        _, release = self.saved_delegation_release()
        path = release / 'setup.json'
        with self.assertRaisesRegex(common.SetupError, 'enable host Podman delegation, which was removed; rerun '
                                                       '--hull-setup'):
            common.load(path)
        migrated = common.load(path, migrate=True)
        self.assertEqual(migrated, self.value)
        # Saved preferences without delegation upgrade silently, also for launches.
        path.write_text(json.dumps({key: item for key, item in self.value.items() if key not in common.ENGINE_FIELDS}
                                   | {'schema_version': 2, 'podman': False, 'delegation_socket': ''}))
        self.assertEqual(common.load(path), self.value)

    def test_unreadable_socket_candidate_is_not_a_service(self):
        # Python before 3.12 raises from is_socket() for a socket in another user's runtime directory.
        with patch.object(setup.Path, 'is_socket', side_effect=PermissionError(13, 'Permission denied')):
            with self.assertRaisesRegex(common.SetupError, 'not accessible'):
                setup.verify_socket('unix:///run/user/0/podman/podman.sock', {})

    def test_budget_questions_defaults_retries_and_saved_values(self):
        value, output = self.questionnaire_output([
            str(self.base / 'installed'), 'unrestricted', '', 'shared', '', 'no', 'no',
            '0', 'max', '4', '8G', '0', '1.5', '-1', '1024', '1.5', '3600', 'no', str(self.bin / COMMAND), ''])
        self.assertEqual((value['memory_limit'], value['cpu_limit'], value['pids_limit'], value['run_timeout']),
                         ('8g', '1.5', '1024', '3600'))
        self.assertEqual(output.count('Invalid value: use a positive integer with unit k, m or g'), 3)
        self.assertEqual(output.count('Invalid value: use a positive number of CPUs'), 1)
        self.assertEqual(output.count('Invalid value: use a positive integer process count'), 1)
        self.assertEqual(output.count('Invalid value: use whole seconds'), 1)
        self.assertIn('Agent memory limit (integer with k, m or g unit) [6g]', output)
        self.assertIn('Session lifetime in seconds, 0 disables [0]', output)
        self.assertIn('do not limit workspace or state storage', output)
        _, release = self.release()
        common.save(release / 'saved.json', self.value | value | {'installation': self.value['installation']})
        rerun = common.load(release / 'saved.json')
        with patch.object(setup, 'current_release', return_value=release), \
                patch.object(common, 'load', return_value=rerun), patch.object(setup, 'load', return_value=rerun):
            _, output = self.questionnaire_output([
                str(self.base / 'installed'), 'unrestricted', '', 'shared', '', 'no', 'no', 'no',
                '', '', '', '', 'no', str(self.bin / COMMAND), ''])
        self.assertIn('Agent memory limit (integer with k, m or g unit) [8g]', output)
        self.assertIn('Session lifetime in seconds, 0 disables [3600]', output)

    def test_strict_engine_records_and_failed_query_stop_before_images(self):
        for response in ('false linux false', 'true windows false', '', 'true linux false\n',
                         'true linux false\r', 'true linux false\nextra'):
            with self.subTest(response=response):
                with self.assertRaises(common.SetupError):
                    setup.verify_engine(self.env | {'SETUP_TEST_ENGINE': response}, False)
        with self.assertRaisesRegex(common.SetupError, 'subuid'):
            setup.verify_engine(self.env | {'SETUP_TEST_FAIL': 'query'}, False)
        setup.verify_engine(self.env, False)
        with self.assertRaises(common.SetupError):
            setup.verify_engine(self.env, True)
        setup.verify_engine(self.env | {'CONTAINER_HOST': 'unix:///some/socket'}, True)
        self.assertTrue(all(c['args'][0] in ('info', 'version') for c in self.calls()))

    def test_missing_podman_and_unsupported_context_diagnosis(self):
        with patch.dict(os.environ, self.env, clear=True), patch.object(setup.shutil, 'which', return_value=None):
            with self.assertRaisesRegex(common.SetupError, 'Podman is required'):
                setup.check_prerequisites()
        for control in ({'CONTAINER_CONNECTION': 'named'}, {'CONTAINER_HOST': 'ssh://host'},
                        {'CONTAINER_HOST': 'unix:///'}, {'CONTAINER_HOST': 'unix://relative'}):
            with patch.dict(os.environ, self.env | control, clear=True):
                with self.assertRaises(common.SetupError):
                    setup.check_prerequisites()
        self.assertFalse(self.calls())

    def test_platform_security_mismatch_does_not_fallback(self):
        env = self.env | {'CONTAINER_HOST': 'unix:///some/socket'}
        real_run = setup.run
        def platform(command, *args, **kwargs):
            if command[-1] == '{{json .Host}}':
                host = json.loads(real_run(command, *args, **kwargs))
                host['security'] = {}
                return json.dumps(host)
            return real_run(command, *args, **kwargs)
        with patch.object(setup, 'run', side_effect=platform):
            with self.assertRaisesRegex(common.SetupError, 'Unsupported restricted platform'):
                setup.verify_engine(env, True)
        self.assertFalse(any(c['args'][0] in ('build', 'pull', 'tag') for c in self.calls()))

    def test_shared_platform_rules_admit_native_and_active_lsm_without_version_pins(self):
        env = self.env | {'CONTAINER_HOST':'unix:///some/socket'}
        arch = {'x86_64': 'amd64', 'aarch64': 'arm64'}[os.uname().machine]
        for kernel, selinux, apparmor in (('6.12-native', True, False), ('6.8-ubuntu', False, True),
                                         ('6.6.99-microsoft-standard-WSL2', False, False)):
            host = dict(kernel=kernel, arch=arch, security=dict(
                seccompEnabled=True, selinuxEnabled=selinux, apparmorEnabled=apparmor))
            def response(command, *args, **kwargs):
                return {'{{json .Host}}':json.dumps(host), '{{.Server.Version}}':'5.4.0',
                        '{{.Host.NetworkBackend}}':'netavark'}.get(command[-1], 'true linux true')
            with self.subTest(kernel=kernel), patch.object(setup, 'run', side_effect=response):
                setup.verify_engine(env, True)
        self.assertFalse(self.calls())

    def test_basic_selects_a_verified_saved_endpoint_after_an_unavailable_override(self):
        value = self.value | {'endpoint': 'unix:///saved/podman.sock'}
        with patch.dict(os.environ, self.env | {'CONTAINER_HOST': 'unix:///explicit/podman.sock'}, clear=True), \
                patch.object(setup, 'verify_socket', side_effect=[common.SetupError('unavailable'), None]) as verify:
            self.assertEqual(setup.verified_endpoint(value), value['endpoint'])
        self.assertEqual([call.args[0] for call in verify.call_args_list],
                         ['unix:///explicit/podman.sock', value['endpoint']])
        self.assertEqual(verify.call_args.args[1]['CONTAINER_HOST'], value['endpoint'])

    def test_basic_setup_never_enables_a_socket_after_verification_fails(self):
        value = self.value | {'endpoint': 'default'}
        with patch.dict(os.environ, self.env, clear=True), patch('builtins.print'), \
                patch.object(setup, 'verify_socket', side_effect=common.SetupError('socket vanished')), \
                patch.object(setup, 'user_manager', side_effect=AssertionError('user manager consulted')), \
                patch.object(setup, 'yes', side_effect=AssertionError('unexpected prompt')):
            with self.assertRaisesRegex(common.SetupError, 'No verified same-host Podman launch service'):
                setup.prepare_service(value, [], advanced=False)
        self.assertFalse(self.calls())

    def test_user_socket_activation_requires_consent_and_exact_post_verification(self):
        value = self.value | {'network': 'offline', 'endpoint': 'default'}
        changes = []
        with (patch.dict(os.environ, self.env, clear=True), patch.object(setup, 'run', return_value='') as run,
             patch.object(setup.shutil, 'which', return_value='/bin/systemctl'),
             patch.object(setup, 'verify_socket', side_effect=[common.SetupError('missing'), None]) as verify,
             patch.object(setup, 'verify_engine') as engine, patch.object(setup, 'yes', return_value=True)):
            setup.prepare_service(value, changes)
            self.assertEqual(run.call_args_list[-1].args[0], ['systemctl', '--user', 'enable', '--now', 'podman.socket'])
            self.assertEqual(verify.call_count, 2)
            self.assertEqual(verify.call_args_list[0].args[0], verify.call_args_list[1].args[0])
            self.assertTrue(engine.called)
        self.assertFalse(set(common.DELEGATION) & set(value))
        self.assertIn('podman.socket', changes[0])

    def test_no_systemd_or_declined_socket_outputs_foreground_recovery(self):
        value = self.value | {'network': 'offline', 'endpoint': 'default'}
        for available in (False, True):
            with (patch.dict(os.environ, self.env, clear=True), patch.object(setup, 'verify_socket', side_effect=common.SetupError('missing')),
                 patch.object(setup.shutil, 'which', return_value='/bin/systemctl' if available else None),
                 patch.object(setup, 'run', return_value='') as run, patch.object(setup, 'yes', return_value=False),
                 patch('builtins.print') as output):
                with self.assertRaisesRegex(common.SetupError, 'Sandbox incomplete'):
                    setup.prepare_service(value, [])
                self.assertFalse(any('enable' in call.args[0] for call in run.call_args_list))
                text = '\n'.join(str(call.args) for call in output.call_args_list)
                self.assertIn('podman system service --time=0', text)
                self.assertIn('foreground', text)

    def test_reuses_exact_endpoint_and_local_needs_no_user_service(self):
        with (patch.dict(os.environ, self.env, clear=True), patch.object(setup, 'verify_socket') as socket_check,
             patch.object(setup, 'verify_engine'), patch.object(setup, 'run') as run):
            setup.prepare_service(self.value, [])
            socket_check.assert_not_called()
            run.assert_not_called()
            value = self.value | {'endpoint': 'unix:///exact/socket'}
            setup.prepare_service(value, [])
            self.assertEqual([call.args[0] for call in socket_check.call_args_list], ['unix:///exact/socket'])
            run.assert_not_called()

    def test_socket_validation_rejects_rootful_and_cr_responses(self):
        temporary = tempfile.TemporaryDirectory(prefix='setup-sock-')
        self.addCleanup(temporary.cleanup)
        endpoint = Path(temporary.name) / 'podman.sock'
        dir_fd = os.open(temporary.name, os.O_RDONLY | os.O_DIRECTORY)
        try:
            with socket.socket(socket.AF_UNIX) as bound:
                bound.bind(f'/proc/self/fd/{dir_fd}/podman.sock')
                directory = Path(temporary.name) / 'reported-directory'
                directory.mkdir()
                regular = Path(temporary.name) / 'reported-file'
                regular.write_text('not a socket')
                for response in ('false /host/socket', 'true relative', 'true /host/socket\r', 'true /host/socket\n\n',
                                 'true unix://relative', 'true unix:///host/socket\r',
                                 # The reported path is a bind source: never the root or a visible non-socket.
                                 'true /', 'true //', 'true unix:///', f'true {directory}', f'true {regular}'):
                    with patch.object(setup, 'run', return_value=response):
                        with self.assertRaises(common.SetupError):
                            setup.verify_socket('unix://' + str(endpoint), self.env)
                setup.verify_socket('unix://' + str(endpoint), self.env)
                # A visible reported path that is the socket itself is accepted.
                with patch.object(setup, 'run', return_value=f'true {endpoint}'):
                    setup.verify_socket('unix://' + str(endpoint), self.env)
        finally:
            os.close(dir_fd)
            # Podman 5 reports the host socket as a unix:// URL.
            with patch.object(setup, 'run', return_value='true unix:///host/socket'):
                setup.verify_socket('unix://' + str(endpoint), self.env)

    def test_manifest_copies_complete_native_inputs_without_credentials(self):
        root, release = self.release()
        self.assertEqual(set(common.MANIFEST), {str(p.relative_to(release)) for p in release.rglob('*') if p.is_file()} - {'setup.json'})
        self.assertFalse((release / CONFIG_HOME).exists())
        self.assertFalse((release / '.git').exists())
        self.assertEqual((release / 'network/relay.py').stat().st_mode & 0o777, 0o644)
        self.assertEqual((release / 'network/tls_client_hello.py').read_bytes(), (ROOT / 'network/tls_client_hello.py').read_bytes())
        self.assertEqual((release / WRAPPER).stat().st_mode & 0o777, 0o700)
        # Windows launches start the release's own bootstrap and namespace
        # helper, never a checkout copy.
        for name in ('launcher/windows/bootstrap.sh', 'launcher/windows/enter.sh'):
            self.assertEqual((release / name).stat().st_mode & 0o777, 0o700)
            self.assertEqual((release / name).read_bytes(), (ROOT / name).read_bytes())
        self.assertEqual((release / 'agent/policies/default.json').stat().st_mode & 0o777, 0o600)
        with patch.dict(os.environ, self.env, clear=True):
            common.protect_mounts(self.value, common.runtime_environment(self.value, release, overrides=False))

    def test_profile_and_policy_are_installed_validated_and_bound_to_the_release(self):
        root, release = self.release()
        for item in ('agent/profile.json', 'agent/policies/default.json'):
            self.assertEqual((release / item).read_bytes(), (ROOT / item).read_bytes())
        self.assertEqual(common.agent_profile.load(release / 'agent/profile.json', writable=[]).value, PROFILE.value)
        provider = self.value | {'network': 'provider', 'runtime_dir': str(self.base / 'egress')}
        with patch.dict(os.environ, self.env, clear=True):
            env = common.runtime_environment(provider, release, overrides=False)
        self.assertEqual(env[name('NETWORK_POLICY')], str(release / 'agent/policies/default.json'))
        self.assertEqual(env[name('NETWORK_PROFILE')], PROFILE.policy_profile(PROVIDER_METHOD))
        command = Path(self.value['command'])
        setup.activate(root, release, command)
        profile = release / 'agent/profile.json'
        original = profile.read_bytes()
        for damage in ('mode', 'content'):
            with self.subTest(damage=damage):
                self.log.unlink(missing_ok=True)
                if damage == 'mode':
                    profile.chmod(0o666)
                else:
                    profile.write_text('{"schema": 1}')
                result = subprocess.run([str(command), '--version'], cwd=self.workspace, env=self.env,
                                        capture_output=True, text=True, timeout=10)
                self.assertNotEqual(result.returncode, 0)
                self.assertEqual(result.stdout, '')
                self.assertRegex(result.stderr, 'invalid or unsafe managed configuration|invalid managed installation')
                self.assertFalse(self.calls())
                profile.chmod(0o644)
                profile.write_bytes(original)

    def test_rollback_keeps_the_profile_of_the_restored_release(self):
        root, first = self.release()
        command = Path(self.value['command'])
        setup.activate(root, first, command)
        _, second = self.release('second')
        changed = json.loads((second / 'agent/profile.json').read_text()) | {'display_name': 'Changed'}
        (second / 'agent/profile.json').write_text(json.dumps(changed))
        real_replace = setup.os.replace
        def interrupted(source, target):
            if Path(target) == root / 'current':
                raise KeyboardInterrupt
            return real_replace(source, target)
        with patch.object(setup.os, 'replace', side_effect=interrupted):
            with self.assertRaises(KeyboardInterrupt):
                setup.activate(root, second, command)
        active = setup.current_release(root)
        self.assertEqual(active, first)
        self.assertEqual((active / 'agent/profile.json').read_bytes(), (ROOT / 'agent/profile.json').read_bytes())
        self.assertEqual((active / 'agent/policies/default.json').read_bytes(), (first / 'agent/policies/default.json').read_bytes())

    def test_workspace_decoy_profile_is_ignored_by_the_managed_launcher(self):
        root, release = self.release()
        command = Path(self.value['command'])
        setup.activate(root, release, command)
        decoy = json.loads((ROOT / 'agent/profile.json').read_text()) | {'env_prefix': 'DECOY_CONTAINER'}
        for base in (self.workspace, self.workspace / 'network'):
            (base / 'agent/policies').mkdir(parents=True, exist_ok=True)
            (base / 'agent/profile.json').write_text(json.dumps(decoy))
        (self.workspace / 'network/agent_profile.py').write_text('raise SystemExit("decoy loader executed")\n')
        (release / WRAPPER).write_text("""#!/bin/bash
exec python3 -c 'import json,os; print(json.dumps(sorted(k for k in os.environ if k.endswith("_NETWORK_POLICY"))))'
""")
        result = subprocess.run([str(command), '--version'], cwd=self.workspace, env=self.env,
                                capture_output=True, text=True, timeout=10)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(json.loads(result.stdout), [name('NETWORK_POLICY')])
        self.assertNotIn('decoy', result.stderr)

    def test_paths_reject_writable_ancestors_overlap_and_escaped_state(self):
        unsafe = self.base / 'unsafe'
        unsafe.mkdir(mode=0o777)
        unsafe.chmod(0o777)
        with self.assertRaises(common.SetupError):
            common.trusted(unsafe / 'installation', missing=True)
        state = self.base / 'state'
        state.mkdir(mode=0o700)
        (state / CONFIG_HOME).parent.mkdir(parents=True, exist_ok=True)
        (state / CONFIG_HOME).symlink_to(self.base / 'outside')
        with self.assertRaises(common.SetupError):
            common.writable_mounts(self.env | {name('STATE_DIR'): str(state)})
        with self.assertRaises(common.SetupError):
            common.private(self.workspace)
        self.assertEqual(self.workspace.stat().st_mode & 0o777, 0o755)
        value = self.value | {'installation': str(self.workspace / 'installed')}
        with patch.object(Path, 'cwd', return_value=self.workspace):
            with self.assertRaisesRegex(common.SetupError, 'overlaps'):
                common.protect_mounts(value, self.env)

    def test_writable_mounts_must_not_reach_the_windows_entry(self):
        projects = self.base / 'projects'
        entry, app = projects / 'checkout', projects / 'app'
        (entry / 'launcher').mkdir(parents=True)
        app.mkdir()
        state = self.base / 'state'
        refused = {
            'workspace contains the entry': (projects, False, {}),
            'workspace inside the entry': (entry / 'launcher', False, {}),
            'saved worktree parent contains the entry': (app, True, {}),
            'state inside the entry': (app, False, {name('STATE_DIR'): str(entry / 'state')}),
        }
        for case, (workspace, worktree, extra) in refused.items():
            with self.subTest(case=case):
                env = self.env | extra | {common.WINDOWS_ENTRY: str(entry)}
                with self.assertRaises(common.EntryOverlap) as raised:
                    common.protect_mounts(self.value | {'worktree': worktree}, env, workspace=workspace)
                self.assertIn('The Windows entry directory ' + str(entry), str(raised.exception))
        # A sibling project without worktree scope, and launches without the variable, are unaffected.
        unrestricted = self.env | {name('NETWORK'): 'unrestricted'}
        env = unrestricted | {common.WINDOWS_ENTRY: str(entry), name('STATE_DIR'): str(state)}
        common.protect_mounts(self.value, env, workspace=app)
        common.protect_mounts(self.value | {'worktree': True}, unrestricted, workspace=app)
        with self.assertRaisesRegex(common.SetupError, 'must be an absolute path'):
            common.protect_mounts(self.value, unrestricted | {common.WINDOWS_ENTRY: 'C:\\checkout'}, workspace=app)
        # Shared sandbox machine config/state directories are protected against direct and saved-worktree mounts.
        for env_name, sub in (('WRAPPER_WINDOWS_SANDBOX_CONFIG', 'hull-cfg'),
                              ('WRAPPER_WINDOWS_SANDBOX_STATE', 'hull-state')):
            protected = projects / sub
            with self.subTest(env_name=env_name):
                with self.assertRaises(common.EntryOverlap):
                    common.protect_mounts(self.value | {'worktree': True},
                                          unrestricted | {env_name: str(protected)}, workspace=app)

    def test_windows_entry_comparison_ignores_case_only_on_drive_mounts(self):
        mounts = [Path('/mnt/c/WORK/Wrapper-Checkout')]
        with self.assertRaises(common.EntryOverlap):
            common.protect_windows_entry('/mnt/c/Work/wrapper-checkout', mounts)
        with self.assertRaises(common.EntryOverlap):
            common.protect_windows_entry('/mnt/C/work/wrapper-checkout/sub', [Path('/mnt/c/Work')])
        common.protect_windows_entry('/mnt/c/Work/wrapper-checkout', [Path('/mnt/c/Work/wrapper-checkout-2')])
        common.protect_windows_entry('/srv/Checkout', [Path('/srv/checkout')])

    def test_managed_launch_names_the_overlapping_windows_entry(self):
        root, release = self.release()
        command = Path(self.value['command'])
        setup.activate(root, release, command)
        entry = self.workspace / 'checkout'
        entry.mkdir()
        result = subprocess.run([str(command), '--version'], cwd=self.workspace,
                                env=self.env | {common.WINDOWS_ENTRY: str(entry)},
                                capture_output=True, text=True, timeout=10)
        self.assertEqual(result.returncode, 1, result.stderr)
        self.assertIn('The Windows entry directory ' + str(entry) + ' overlaps the writable mount', result.stderr)
        self.assertFalse(self.calls())

    def test_isolated_state_must_not_overlap_the_workspace(self):
        project = self.workspace / 'project'
        (project / 'sub').mkdir(parents=True)
        (self.base / 'outer').mkdir()
        alias = self.base / 'alias'
        alias.symlink_to(project / 'sub')
        cases = {'workspace': (project, project, False), 'inside': (project / 'sub', project, False),
                 'containing': (self.workspace, project, False), 'symlink': (alias, project, False),
                 'worktree parent': (self.workspace / 'sibling', project, True)}
        for case, (state, workspace, worktree) in cases.items():
            with self.subTest(case=case), self.assertRaisesRegex(common.SetupError, 'must not overlap the workspace'):
                common.writable_mounts(self.env | {name('STATE_DIR'): str(state)}, worktree=worktree,
                                       workspace=workspace)
        state = self.base / 'outer'
        mounts = common.writable_mounts(self.env | {name('STATE_DIR'): str(state)}, workspace=project)
        self.assertEqual(mounts, [project.resolve(), state.resolve()])

    def test_private_creation_preserves_umask_and_existing_permissions(self):
        before = os.umask(0o027)
        try:
            common.private(self.base / 'private/new', create=True)
            inherited = os.umask(0o027)
            self.assertEqual(inherited, 0o027)
            self.assertEqual((self.base / 'private/new').stat().st_mode & 0o777, 0o700)
            with self.assertRaises(common.SetupError):
                common.private(self.workspace, create=True)
            self.assertEqual(self.workspace.stat().st_mode & 0o777, 0o755)
        finally:
            os.umask(before)

    def test_private_refusal_names_reason_and_fix(self):
        shared = self.base / 'host-tool-dir'
        shared.mkdir(mode=0o755)
        shared.chmod(0o755)
        with self.assertRaises(common.SetupError) as raised:
            common.private(shared)
        message = str(raised.exception)
        for text in (str(shared), 'mode 755', 'chmod 700 ' + str(shared), 'existing permissions were not changed'):
            self.assertIn(text, message)
        self.assertEqual(shared.stat().st_mode & 0o777, 0o755)
        regular = self.base / 'regular-file'
        regular.write_text('')
        with self.assertRaisesRegex(common.SetupError, 'not a directory'):
            common.private(regular)
        locked = self.base / 'locked'
        locked.mkdir(mode=0o700)
        locked.chmod(0o500)
        self.addCleanup(locked.chmod, 0o700)
        if not os.access(locked, os.W_OK):  # a caller that bypasses permission checks cannot observe this case
            with self.assertRaisesRegex(common.SetupError, 'lacks read, write or traverse access'):
                common.private(locked)
        self.assertEqual(locked.stat().st_mode & 0o777, 0o500)
        owned = self.base / 'owned'
        owned.mkdir(mode=0o700)
        with patch.object(common, 'trusted'), patch.object(common.os, 'getuid', return_value=os.getuid() + 1):
            with self.assertRaisesRegex(common.SetupError, 'belongs to UID'):
                common.private(owned)

    def test_missing_source_input_and_reserved_symlinks_are_rejected(self):
        with patch.dict(os.environ, self.env, clear=True), patch.object(setup, 'SOURCE', self.base):
            with self.assertRaisesRegex(common.SetupError, 'Installation input missing'):
                setup.planned_paths(self.value)
        root = Path(self.value['installation'])
        root.mkdir(mode=0o700)
        (root / 'current').symlink_to(self.workspace)
        with self.assertRaisesRegex(common.SetupError, 'outside'):
            setup.current_release(root)

    def test_manifest_mode_prints_the_installation_inputs(self):
        # The Windows installer reads this list (launcher/windows/install.ps1).
        result = subprocess.run([sys.executable, '-I', 'setup/common.py', '--manifest'], cwd=ROOT,
                                capture_output=True, timeout=30)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(result.stderr, b'')
        self.assertIn('VERSION', common.MANIFEST)
        self.assertEqual(result.stdout, b''.join(name.encode() + b'\0' for name in common.MANIFEST))
        refused = subprocess.run([sys.executable, '-I', 'setup/common.py'], cwd=ROOT, capture_output=True, timeout=30)
        self.assertEqual((refused.returncode, refused.stdout), (2, b''))

    def test_crlf_installation_input_is_refused_before_a_release_exists(self):
        root, release = self.release()
        (root / 'current').symlink_to(release.relative_to(root))
        source = self.base / 'source'
        for name in common.MANIFEST:
            (source / name).parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(ROOT / name, source / name)
        core = source / 'launcher/core.sh'
        core.write_bytes(core.read_bytes().replace(b'\n', b'\r\n', 1))
        with patch.dict(os.environ, self.env, clear=True), patch.object(setup, 'SOURCE', source):
            with self.assertRaises(common.SetupError) as raised:
                setup.planned_paths(self.value)
        message = str(raised.exception)
        for text in ('launcher/core.sh', 'CRLF', 'LF', '.gitattributes', 'git rm -r -q --cached . && git reset --hard'):
            self.assertIn(text, message)
        self.assertEqual([release], sorted((root / 'releases').iterdir()))
        self.assertEqual(os.readlink(root / 'current'), str(release.relative_to(root)))
        # The copy into the candidate release checks the bytes it copies again,
        # because the checkout may change after the first check.
        candidate = self.base / 'candidate'
        candidate.mkdir()
        with patch.object(setup, 'SOURCE', source):
            with self.assertRaisesRegex(common.SetupError, 'CRLF line endings: launcher/core.sh'):
                setup.copy_inputs(candidate)
        self.assertFalse((candidate / 'launcher/core.sh').exists())
        # The same checkout with LF line endings passes the input check.
        core.write_bytes(core.read_bytes().replace(b'\r\n', b'\n'))
        with patch.dict(os.environ, self.env, clear=True), patch.object(setup, 'SOURCE', source):
            setup.planned_paths(self.value)

    def test_lock_contention_and_owned_cleanup(self):
        root = Path(self.value['installation'])
        with setup.installation_lock(root):
            with self.assertRaisesRegex(common.SetupError, 'Setup busy'):
                with setup.installation_lock(root):
                    self.fail('competing setup acquired the lock')
            self.assertTrue((root / '.setup.lock').is_dir())
        self.assertFalse((root / '.setup.lock').exists())
        with self.assertRaises(KeyboardInterrupt):
            with setup.installation_lock(root):
                raise KeyboardInterrupt
        self.assertFalse((root / '.setup.lock').exists())

    def test_installation_lock_creates_missing_root_and_command_parent(self):
        root = self.base / 'new/installation'
        self.assertFalse(root.exists())
        with setup.installation_lock(root):
            self.assertEqual(root.stat().st_mode & 0o777, 0o700)
        release = root / 'releases/first'
        release.mkdir(parents=True)
        command = self.base / ('new-bin/nested/' + COMMAND)
        setup.activate(root, release, command)
        self.assertTrue(command.is_file())
        self.assertEqual(command.parent.stat().st_mode & 0o777, 0o700)

    def test_existing_protected_installation_root_does_not_require_private_mode(self):
        root = Path(self.value['installation'])
        root.mkdir(mode=0o755)
        manual = root / WRAPPER
        manual.write_text('existing manual installation')
        with setup.installation_lock(root):
            self.assertEqual(root.stat().st_mode & 0o777, 0o755)
        self.assertEqual(manual.read_text(), 'existing manual installation')
        root.chmod(0o777)
        with self.assertRaises(common.SetupError):
            with setup.installation_lock(root):
                self.fail('unprotected root accepted')
        root.chmod(0o755)
        with self.assertRaises(common.SetupError):
            common.private(root)

    def test_path_guidance_has_executable_export_without_changing_profile(self):
        directory = self.base / 'command with spaces'
        with patch.dict(os.environ, self.env, clear=True), patch('builtins.print') as output:
            setup.path_guidance(str(directory / COMMAND))
        lines = [call.args[0] for call in output.call_args_list]
        export = next(line.strip() for line in lines if line.strip().startswith('export PATH='))
        result = subprocess.run(['bash', '-c', export + '\nprintf "%s" "$PATH"'], env=self.env,
                                capture_output=True, text=True)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(result.stdout, str(directory) + ':' + self.env['PATH'])
        self.assertIn('~/.bashrc', '\n'.join(lines))
        self.assertFalse((self.home / '.bashrc').exists())
        with patch.dict(os.environ, self.env | {'PATH': str(directory)}, clear=True), patch('builtins.print') as output:
            setup.path_guidance(str(directory / COMMAND))
            output.assert_not_called()

    def test_windows_entry_marker_replaces_linux_guidance(self):
        # container-setup: Setup started by the Windows entry.
        directory = self.base / 'bin-outside-path'
        command = str(directory / COMMAND)
        for marker, windows in ((None, False), ('0', False), ('yes', False), ('1', True)):
            env = self.env | ({'WRAPPER_WINDOWS_SETUP': marker} if marker is not None else {})
            with self.subTest(marker=marker), patch.dict(os.environ, env, clear=True), \
                    patch('builtins.print') as output:
                setup.path_guidance(command)
                setup.next_steps(command)
            text = '\n'.join(str(call.args[0]) for call in output.call_args_list)
            self.assertEqual('export PATH=' in text, not windows)
            self.assertEqual('~/.bashrc' in text, not windows)
            self.assertEqual(command in text, not windows)
            self.assertEqual('Start sessions with the Windows entry' in text, windows)

    def test_macos_setup_lists_and_names_the_managed_mac_command(self):
        # install-macos-managed-command, design D3: the macOS entry passes the Mac
        # command for setup only; the plan lists it and the last step names it.
        mac = '/Users/operator name/.local/bin/' + PROFILE.name
        macos = {'WRAPPER_MACOS_INSTALLATION': str(self.base / 'installed'), 'WRAPPER_MACOS_COMMAND': mac}
        printed, _, _, _, error = self.selinux_main(selinux=False, extra_env=macos)
        self.assertIsNone(error)
        self.assertIn('  macOS command: ' + mac + ' (installed copy in ~/.local/lib/' + PROFILE.name
                      + '/current, written on the Mac after activation)', printed)
        self.assertLess(printed.index('  macOS command: ' + mac + ' (installed copy in ~/.local/lib/' + PROFILE.name
                                      + '/current, written on the Mac after activation)'),
                        # Listed before the consent, which follows the image maintenance notice.
                        next(index for index, line in enumerate(printed) if line.startswith('Missing/selected images')))
        self.assertIn('Start sessions with ' + shlex.quote(mac) + ' from a shared project directory.', printed)
        self.assertFalse([line for line in printed if 'macOS entry' in line or 'export PATH' in line])
        command = str(self.base / 'bin' / COMMAND)
        for env, expected in (({'WRAPPER_MACOS_INSTALLATION': '/guest/installation'},
                               'Start sessions with the macOS entry from a shared project directory.'),
                              ({'WRAPPER_MACOS_COMMAND': mac}, 'Launch from a workspace: ' + shlex.quote(command))):
            with self.subTest(env=env), patch.dict(os.environ, self.env | env, clear=True), \
                    patch('builtins.print') as output:
                setup.next_steps(command)
            text = [str(call.args[0]) for call in output.call_args_list]
            self.assertIn(expected, text)
            self.assertFalse([line for line in text if mac in line])
        printed, _, _, _, _ = self.selinux_main(selinux=False)
        self.assertFalse([line for line in printed if 'macOS command' in line])

    def test_activation_preserves_flat_install_and_supports_atomic_rerun(self):
        root, first = self.release()
        manual = root / WRAPPER
        manual.write_text('manual wrapper remains')
        command = Path(self.value['command'])
        setup.activate(root, first, command)
        self.assertEqual(setup.current_release(root), first)
        self.assertEqual(command.read_text(), setup.dispatcher(root))
        self.assertEqual(manual.read_text(), 'manual wrapper remains')
        second = root / 'releases/second'
        second.mkdir(mode=0o700)
        setup.activate(root, second, command)
        self.assertEqual(setup.current_release(root), second)
        self.assertTrue(first.exists())

    def test_failed_first_command_publication_rolls_back_pointer(self):
        root, release = self.release()
        command = Path(self.value['command'])
        with patch.object(setup.os, 'link', side_effect=OSError('publication failed')):
            with self.assertRaises(OSError):
                setup.activate(root, release, command)
        self.assertFalse((root / 'current').exists())
        self.assertFalse(command.exists())
        self.assertFalse(list(root.glob('.current.*')))
        self.assertFalse(list(command.parent.glob('.' + COMMAND + '.*')))

    def test_unrelated_command_and_interrupted_update_leave_previous_release(self):
        root, first = self.release()
        command = Path(self.value['command'])
        setup.activate(root, first, command)
        second = root / 'releases/second'
        second.mkdir(mode=0o700)
        real_replace = setup.os.replace
        def interrupted(source, target):
            if Path(target) == root / 'current':
                raise KeyboardInterrupt
            return real_replace(source, target)
        with patch.object(setup.os, 'replace', side_effect=interrupted):
            with self.assertRaises(KeyboardInterrupt):
                setup.activate(root, second, command)
        self.assertEqual(setup.current_release(root), first)
        command.write_text('unrelated replacement')
        with self.assertRaisesRegex(common.SetupError, 'unrelated file'):
            setup.activate(root, second, command)
        self.assertEqual(command.read_text(), 'unrelated replacement')

    def test_image_inspection_distinguishes_absence_from_engine_errors(self):
        self.assertEqual(setup.image_identity('prepared', self.env), 'sha256:' + 'a' * 64)
        self.assertEqual(setup.image_identity('absent', self.env | {'SETUP_TEST_MISSING': '1'}), '')
        with self.assertRaisesRegex(common.SetupError, 'engine errors'):
            setup.image_identity('error', self.env | {'SETUP_TEST_FAIL': 'inspect'})
        self.assertFalse(any(c['args'][0] in ('build', 'pull') for c in self.calls()))

    def test_recipe_acquisition_preserves_pins_and_build_failure(self):
        _, release = self.release()
        env = self.env | {name('MAINTENANCE'): '1'}
        with patch.object(setup, 'image_identity', side_effect=['', 'sha256:' + 'b' * 64]):
            identity = setup.build_image(release, 'network/guard-build.Containerfile', 'localhost/test:unique', env)
        self.assertEqual(identity, 'sha256:' + 'b' * 64)
        calls = self.calls()
        pull = next(c for c in calls if c['args'][0] == 'pull')
        self.assertEqual(pull['args'][1], 'docker.io/library/alpine@sha256:deacde40308b959536d03736c06b3d40e090189155a25fe244ec5c606cf9dc2e')
        build = next(c for c in calls if c['args'][0] == 'build')
        self.assertIn('--pull=never', build['args'])
        self.assertTrue(all(c['maintenance'] == '1' for c in calls))
        with patch.object(setup, 'image_identity', return_value='sha256:' + 'b' * 64):
            with self.assertRaises(common.SetupError):
                setup.build_image(release, 'Containerfile', 'localhost/test:failure', env | {'SETUP_TEST_FAIL': 'build'})

    def test_build_image_labels_shared_recipes_with_product_name(self):
        # container-setup: Per-wrapper setup image identity / Two wrappers on the same engine get distinct image IDs.
        _, release = self.release()
        env = self.env | {name('MAINTENANCE'): '1'}
        for recipe in ('launcher/engine/Containerfile', 'network/Containerfile', 'network/guard-build.Containerfile'):
            with self.subTest(recipe=recipe):
                self.log.unlink(missing_ok=True)
                with patch.object(setup, 'image_identity', return_value='sha256:' + 'b' * 64), \
                        patch.object(setup, 'require_native_image', new=lambda *_: None):
                    setup.build_image(release, recipe, 'localhost/test:labeled', env)
                build = next(c for c in self.calls() if c['args'][0] == 'build')
                index = build['args'].index('--label')
                self.assertEqual(build['args'][index + 1], f'{setup.PRODUCT_LABEL}={PROFILE.name}')
        # Two distinct profiles produce different product labels on the same shared recipe.
        labels = []
        for product in ('wrapper-alpha', 'wrapper-beta'):
            self.log.unlink(missing_ok=True)
            with patch.object(setup.PROFILE, 'name', product), \
                    patch.object(setup, 'image_identity', return_value='sha256:' + 'b' * 64), \
                    patch.object(setup, 'require_native_image', new=lambda *_: None):
                setup.build_image(release, 'launcher/engine/Containerfile', f'localhost/{product}-engine:setup-1', env)
            build = next(c for c in self.calls() if c['args'][0] == 'build')
            index = build['args'].index('--label')
            labels.append(build['args'][index + 1])
        self.assertEqual(labels, [f'{setup.PRODUCT_LABEL}=wrapper-alpha', f'{setup.PRODUCT_LABEL}=wrapper-beta'])
        self.assertNotEqual(labels[0], labels[1])

    def test_image_product_label_parses_present_missing_null_and_invalid_responses(self):
        self.assertEqual(
            setup.image_product_label('img', self.env | {'SETUP_TEST_IMAGE_LABELS': json.dumps({
                setup.PRODUCT_LABEL: PROFILE.name,
                'io.containers.capabilities': 'SETUID,SETGID,SYS_CHROOT,CHOWN',
            })}),
            PROFILE.name,
        )
        self.assertEqual(setup.image_product_label('img', self.env | {'SETUP_TEST_IMAGE_LABELS': '{}'}), '')
        self.assertEqual(setup.image_product_label('img', self.env | {'SETUP_TEST_IMAGE_LABELS': 'null'}), '')
        self.assertEqual(
            setup.image_product_label('img', self.env | {'SETUP_TEST_IMAGE_LABELS': json.dumps({
                setup.PRODUCT_LABEL: 'other-wrapper',
            })}),
            'other-wrapper',
        )
        for bad in ('not-json', '["not-a-dict"]'):
            with self.subTest(bad=bad), self.assertRaisesRegex(common.SetupError, 'image labels'):
                setup.image_product_label('img', self.env | {'SETUP_TEST_IMAGE_LABELS': bad})

    def test_advanced_setup_reuses_shared_recipe_images_only_with_matching_product_label(self):
        # container-setup: Per-wrapper setup image identity / Reuse migrates off unlabeled and accepts matching labeled.
        root, old = self.release('old-labeled')
        previous_value = self.egress_value('provider') | {
            'image': PROFILE.image('agent', 'setup-old-labeled'),
            'image_id': 'a' * 64,
            'engine_image': 'e' * 64,
            'engine_sources_sha256': engine.inputs_identity(old),
            'engine_seccomp_sha256': '1' * 64,
            'proxy_image': 'c' * 64,
            'toolchain_image': 'b' * 64,
            'guard_sources_sha256': '0' * 64,  # force guard compile so toolchain image is exercised
        }
        (old / 'setup.json').unlink()
        common.save(old / 'setup.json', previous_value)
        setup.activate(root, old, Path(previous_value['command']))
        identities = {
            previous_value['image']: 'a' * 64,
            previous_value['engine_image']: 'e' * 64,
            previous_value['toolchain_image']: 'b' * 64,
            previous_value['proxy_image']: 'c' * 64,
        }
        for case, label_value, expect_reuse in (
            ('unlabeled', '', False),
            ('foreign', 'other-wrapper', False),
            ('matching', PROFILE.name, True),
        ):
            with self.subTest(case=case), contextlib.ExitStack() as stack:
                # Reset current symlink to old before each subtest.
                pointer = root / 'current'
                if pointer.is_symlink():
                    pointer.unlink()
                os.symlink('releases/old-labeled', pointer)
                value = previous_value.copy()
                stack.enter_context(patch.object(setup.sys.stdin, 'isatty', return_value=True))
                stack.enter_context(patch.object(setup.sys.stdout, 'isatty', return_value=True))
                stack.enter_context(patch.object(setup, 'check_prerequisites', return_value=None))
                stack.enter_context(patch.object(setup, 'questionnaire', return_value=(value, old)))
                stack.enter_context(patch.object(setup, 'planned_paths', return_value=root))
                stack.enter_context(patch.object(setup, 'owned_command', return_value=None))
                stack.enter_context(patch.object(setup, 'prepare_service', return_value=self.env))
                stack.enter_context(patch.object(setup, 'image_identity',
                                                 side_effect=lambda name_, _env: identities.get(name_, '')))
                stack.enter_context(patch.object(setup, 'image_product_label', return_value=label_value))
                stack.enter_context(patch.object(setup, 'engine_delegation', return_value=([], 'systemd', '6.6')))
                stack.enter_context(patch.object(setup, 'selinux_enabled', return_value=False))
                stack.enter_context(patch.object(setup, 'yes', side_effect=[False, True]))
                stack.enter_context(patch.object(setup, 'prepare_state', return_value=[]))
                stack.enter_context(patch.object(setup, 'require_native_image', new=lambda *_: None))
                stack.enter_context(patch.object(setup, 'smoke', return_value=None))
                stack.enter_context(patch.object(setup, 'activate', return_value=None))
                stack.enter_context(patch.object(setup, 'reverify_toolchains', return_value=None))
                stack.enter_context(patch.object(setup, 'offer_toolchain_restore', return_value=None))
                stack.enter_context(patch.object(setup, 'authenticate', return_value='pending'))
                stack.enter_context(patch.object(setup, 'save_host_preferences', return_value=None))
                run_mock = stack.enter_context(patch.object(setup, 'run', return_value=''))
                build_mock = stack.enter_context(patch.object(setup, 'build_image', return_value='f' * 64))
                stack.enter_context(patch('builtins.print'))
                setup.main(advanced=True)
                built_recipes = [c.args[1] for c in build_mock.call_args_list]
                if expect_reuse:
                    self.assertEqual(built_recipes, [])
                    tagged_ids = [c.args[0][2] for c in run_mock.call_args_list if c.args[0][:2] == ['podman', 'tag']]
                    self.assertIn('e' * 64, tagged_ids)
                    self.assertIn('b' * 64, tagged_ids)
                    self.assertIn('c' * 64, tagged_ids)
                else:
                    self.assertEqual(
                        sorted(built_recipes),
                        ['launcher/engine/Containerfile', 'network/Containerfile', 'network/guard-build.Containerfile'],
                    )

    def test_setup_refuses_pinned_base_from_another_architecture_before_build(self):
        _, release = self.release()
        env = self.env | {name('MAINTENANCE'): '1', 'SETUP_TEST_IMAGE_PLATFORM': 'linux s390x'}
        with self.assertRaisesRegex(common.SetupError, 'no verified native Linux'):
            setup.build_image(release, 'Containerfile', 'localhost/test:foreign', env)
        self.assertFalse(any(call['args'][0] in ('build', 'pull') for call in self.calls()))

    def test_setup_ignores_launch_only_switches_and_installs_the_launcher(self):
        _, release = self.release()
        for relative in ('launcher/core.sh', 'agent/launcher.sh'):
            self.assertIn(relative, common.MANIFEST)
            self.assertTrue((release / relative).is_file(), relative)
        host = {name('ENV_VARS'): 'GH_TOKEN', name('READONLY_STATE'): '1'}
        with patch.dict(os.environ, host):
            smoke = common.runtime_environment(self.value, release, overrides=False)
            managed = common.runtime_environment(self.value, release)
        for variable in host:
            self.assertNotIn(variable, smoke)
            self.assertEqual(managed[variable], host[variable])

    def test_runtime_is_built_by_the_wrapper(self):
        _, release = self.release()
        env = self.env | {name('MAINTENANCE'): '1'}
        identity = 'sha256:' + 'c' * 64
        with patch.object(setup, 'build_image') as build, \
                patch.object(setup, 'run') as run, \
                patch.object(setup, 'image_identity', return_value=identity) as inspect:
            self.assertEqual(setup.build_runtime(release, 'localhost/test:wrapper', env), identity)
        build.assert_not_called()
        command, used = run.call_args.args
        self.assertEqual(command, ['bash', release / PROFILE.wrapper, '--hull-build'])
        self.assertEqual(used, env | {name('NETWORK'): 'unrestricted', name('IMAGE'): 'localhost/test:wrapper',
                                      name('TRUST_HOST_CA'): '0', name('CA_BUNDLE'): ''})
        self.assertEqual(used[name('MAINTENANCE')], '1')
        self.assertEqual(run.call_args.kwargs['input'], '')
        inspect.assert_called_once_with('localhost/test:wrapper', env)
        # The wrapper receives setup's trust selection, never an inherited one,
        # and setup adds no --secret of its own: the wrapper owns its build arguments.
        inherited = env | {name('TRUST_HOST_CA'): '1', name('CA_BUNDLE'): '/inherited.pem'}
        for bundle in ('', '/ca/bundle.pem'):
            with self.subTest(bundle=bundle), patch.object(setup, 'build_image') as build, \
                    patch.object(setup, 'run') as run, patch.object(setup, 'image_identity', return_value=identity):
                setup.build_runtime(release, 'localhost/test:wrapper', inherited, bundle)
            build.assert_not_called()
            command, used = run.call_args.args
            self.assertNotIn('--secret', command)
            self.assertEqual(used[name('TRUST_HOST_CA')], '1' if bundle else '0')
            self.assertEqual(used[name('CA_BUNDLE')], bundle)
        with patch.object(setup, 'run'), patch.object(setup, 'image_identity', return_value=''):
            with self.assertRaisesRegex(common.SetupError, 'unavailable after preparation'):
                setup.build_runtime(release, 'localhost/test:missing', env)

    @patch.object(setup, 'require_native_image', new=lambda *_: None)
    def test_runtime_build_receives_host_ca_only_when_trusted(self):
        _, release = self.release()
        bundle = self.base / 'bundle.pem'
        bundle.write_text('-----BEGIN CERTIFICATE-----\n')
        for trusted in (False, True):
            with self.subTest(trusted=trusted):
                value = self.value | {'trust_ca': trusted, 'ca_bundle': str(bundle) if trusted else ''}
                with patch.object(setup, 'run') as run, \
                        patch.object(setup, 'image_identity', return_value='sha256:' + 'b' * 64):
                    setup.prepare_artifacts(value, None, release, self.env, {'runtime': ''}, False, [])
                build = next(c for c in run.call_args_list if c.args[0][-1:] == ['--hull-build'])
                used = build.args[1]
                self.assertEqual(used[name('TRUST_HOST_CA')], '1' if trusted else '0')
                self.assertEqual(used[name('CA_BUNDLE')], str(bundle) if trusted else '')
        # The toolchain build takes the same opt-in CA; the proxy build never receives it.
        second = release.parent / 'provider-ca'
        second.mkdir(mode=0o700)
        setup.copy_inputs(second)
        value = self.value | {'network': 'provider', 'endpoint': 'default', 'trust_ca': True,
                              'ca_bundle': str(bundle), 'runtime_dir': str(self.base / 'egress')}
        with patch.object(setup, 'run'), patch.object(setup, 'image_identity', return_value='sha256:' + 'b' * 64), \
                patch.object(setup, 'build_image', return_value='b' * 64) as build:
            setup.prepare_artifacts(value, None, second, self.env, {'runtime': ''}, True, [])
        recipes = {call.args[1]: call.args[4] if len(call.args) > 4 else '' for call in build.call_args_list}
        self.assertEqual(recipes, {'network/guard-build.Containerfile': str(bundle), 'network/Containerfile': '',
                                   'launcher/engine/Containerfile': ''})
        third = release.parent / 'provider-no-ca'
        third.mkdir(mode=0o700)
        setup.copy_inputs(third)
        value = value | {'trust_ca': False, 'ca_bundle': ''}
        with patch.object(setup, 'run'), patch.object(setup, 'image_identity', return_value='sha256:' + 'b' * 64), \
                patch.object(setup, 'build_image', return_value='b' * 64) as build:
            setup.prepare_artifacts(value, None, third, self.env, {'runtime': ''}, True, [])
        self.assertEqual({call.args[4] if len(call.args) > 4 else '' for call in build.call_args_list}, {''})

    @patch.object(setup, 'require_native_image', new=lambda *_: None)
    def test_candidate_tags_are_recorded(self):
        _, release = self.release()
        for runtime in ('a' * 64, ''):
            with self.subTest(reused=bool(runtime)), patch.object(setup, 'run'), \
                    patch.object(setup, 'build_runtime', return_value='b' * 64):
                owned = []
                with patch.object(setup, 'build_image', return_value='e' * 64):
                    setup.prepare_artifacts(self.value.copy(), None, release, self.env, {'runtime': runtime}, False,
                                            [], owned)
                self.assertEqual(owned, [PROFILE.image('agent', 'setup-' + release.name),
                                         PROFILE.image('engine', 'setup-' + release.name)])

    @patch.object(setup, 'require_native_image', new=lambda *_: None)
    def test_engine_image_and_seccomp_profile_are_prepared_in_every_mode(self):
        # container-setup: Mode-specific image and guard preparation / Engine image and profile recorded.
        _, release = self.release()
        profile = release / engine.SECCOMP
        identity = engine.inputs_identity(release)
        tag = PROFILE.image('engine', 'setup-' + release.name)
        with patch.object(setup, 'run') as run, patch.object(setup, 'build_runtime', return_value='b' * 64), \
                patch.object(setup, 'build_image', return_value='e' * 64) as build:
            value = self.value.copy()
            setup.prepare_artifacts(value, None, release, self.env, {'runtime': ''}, False, [])
        build.assert_called_once()
        self.assertEqual(build.call_args.args[1:3], ('launcher/engine/Containerfile', tag))
        self.assertEqual((value['engine_image'], value['engine_sources_sha256']), ('e' * 64, identity))
        derived = json.loads(profile.read_text())
        self.assertIn({'names': ['sethostname', 'setdomainname'], 'action': 'SCMP_ACT_ALLOW'}, derived['syscalls'])
        self.assertEqual(value['engine_seccomp_sha256'], hashlib.sha256(profile.read_bytes()).hexdigest())
        common.validate(value)
        # A rerun with the same inputs reuses the engine image and only tags it.
        previous = value.copy()
        with patch.object(setup, 'run') as run, patch.object(setup, 'build_runtime', return_value='b' * 64), \
                patch.object(setup, 'build_image') as build:
            again = self.value.copy()
            setup.prepare_artifacts(again, previous, release, self.env, {'runtime': '', 'engine': 'e' * 64},
                                    False, [])
        build.assert_not_called()
        self.assertIn(['podman', 'tag', 'e' * 64, tag], [call.args[0] for call in run.call_args_list])
        self.assertEqual(again['engine_seccomp_sha256'], value['engine_seccomp_sha256'])
        # Changed engine inputs, or a refresh, build again; a changed host default regenerates the profile.
        for images, refresh, previous_value in (({'runtime': '', 'engine': 'e' * 64}, True, previous),
                                                ({'runtime': '', 'engine': 'e' * 64}, False,
                                                 previous | {'engine_sources_sha256': 'f' * 64})):
            with self.subTest(refresh=refresh), patch.object(setup, 'run'), \
                    patch.object(setup, 'build_runtime', return_value='b' * 64), \
                    patch.object(setup, 'build_image', return_value='e' * 64) as build:
                setup.prepare_artifacts(self.value.copy(), previous_value, release, self.env, images, refresh, [])
                build.assert_called_once()
        self.seccomp.write_text(json.dumps({'syscalls': [{'names': ['read'], 'action': 'SCMP_ACT_ALLOW'}]}))
        with patch.object(setup, 'run'), patch.object(setup, 'build_runtime', return_value='b' * 64), \
                patch.object(setup, 'build_image', return_value='e' * 64):
            changed = self.value.copy()
            setup.prepare_artifacts(changed, None, release, self.env, {'runtime': ''}, False, [])
        self.assertNotEqual(changed['engine_seccomp_sha256'], value['engine_seccomp_sha256'])
        # A failed engine build or an unusable default profile stops preparation.
        for env, failure in (({}, 'build failed'), ({'SETUP_TEST_SECCOMP': ''}, 'no default seccomp profile'),
                             ({'SETUP_TEST_SECCOMP': str(self.base / 'missing.json')}, 'cannot read the default')):
            with self.subTest(failure=failure), patch.object(setup, 'run'), \
                    patch.object(setup, 'build_runtime', return_value='b' * 64), \
                    patch.object(setup, 'build_image', side_effect=common.SetupError('build failed') if not env
                                 else None, return_value='e' * 64):
                with self.assertRaisesRegex(common.SetupError, failure):
                    setup.prepare_artifacts(self.value.copy(), None, release, self.env | env, {'runtime': ''},
                                            False, [])

    def test_abandoned_candidate_tags_are_removed_and_others_kept(self):
        # container-setup: Repeatable setup with owned recovery / Abandoned candidate tags.
        tag = PROFILE.image('agent', 'setup-' + 'c' * 32)
        cases = (({}, True, None), ({'SETUP_TEST_TAG_COUNT': '0'}, True, 'podman image rm sha256:'),
                 ({'SETUP_TEST_MISSING': '1'}, False, None), ({'SETUP_TEST_FAIL': 'untag'}, True, 'Could not remove'))
        for extra, untagged, note in cases:
            with self.subTest(extra=extra):
                self.log.unlink(missing_ok=True)
                changes = ['Prepared runtime image tag: ' + tag, 'Prepared or reused shared state directory: x']
                setup.release_owned_tags([tag], self.env | extra, changes)
                calls = [call['args'] for call in self.calls()]
                self.assertEqual([c for c in calls if c[0] in ('untag', 'rm', 'rmi')],
                                 [['untag', tag, tag]] if untagged else [])
                self.assertFalse(any(c[:2] == ['image', 'rm'] for c in calls))
                self.assertIn('Prepared or reused shared state directory: x', changes)
                if note:
                    self.assertTrue(any(note in change for change in changes), changes)

    def candidate_release(self, name):
        """A further release directory with the checkout's inputs, as setup stages a candidate."""
        release = Path(self.value['installation']) / 'releases' / name
        release.mkdir(mode=0o700)
        setup.copy_inputs(release)
        return release

    def egress_value(self, mode):
        return self.value | {'network': mode, 'endpoint': 'default', 'runtime_dir': str(self.base / 'egress')}

    def test_reused_proxy_image_gets_the_candidate_tag(self):
        # container-setup: Release tags on reused images / Reused proxy image.
        self.release()
        images = {'runtime': 'a' * 64, 'toolchain': 'b' * 64, 'proxy': 'c' * 64, 'engine': 'e' * 64}
        for mode in ('mirror', 'provider'):
            with self.subTest(mode=mode), patch.object(setup, 'run') as run, \
                    patch.object(setup, 'require_native_image') as native, \
                    patch.object(setup, 'build_image') as build:
                release = self.candidate_release('reuse-' + mode)
                tag = PROFILE.image('proxy', 'setup-' + release.name)
                previous = self.value | {'engine_sources_sha256': engine.inputs_identity(release)}
                value, owned, changes = self.egress_value(mode), [], []
                setup.prepare_artifacts(value, previous, release, self.env, images, False, changes, owned)
                build.assert_not_called()
                tagged = [c for c in run.call_args_list if c.args[0] == ['podman', 'tag', 'c' * 64, tag]]
                self.assertEqual(len(tagged), 1)
                self.assertEqual(tagged[0].args[1][MAINTENANCE], '1')
                native.assert_any_call('c' * 64, self.env)
                self.assertIn(tag, owned)
                self.assertIn('Prepared proxy image tag: ' + tag, changes)
                self.assertNotIn('Proxy build requested: ' + tag, changes)
                self.assertEqual(value['proxy_image'], 'c' * 64)
        # A build, because nothing is reusable or a refresh was requested, tags only
        # the new image and reports the same line.
        for proxy, refresh in (('', False), ('c' * 64, True)):
            with self.subTest(proxy=proxy, refresh=refresh), patch.object(setup, 'run') as run, \
                    patch.object(setup, 'require_native_image'), \
                    patch.object(setup, 'build_runtime', return_value='a' * 64), \
                    patch.object(setup, 'build_image', return_value='d' * 64) as build:
                release = self.candidate_release('build-' + str(refresh))
                tag = PROFILE.image('proxy', 'setup-' + release.name)
                value, owned, changes = self.egress_value('provider'), [], []
                setup.prepare_artifacts(value, None, release, self.env, images | {'proxy': proxy}, refresh,
                                        changes, owned)
                self.assertIn(call(release, 'network/Containerfile', tag, self.env | {MAINTENANCE: '1'}),
                              build.call_args_list)
                self.assertFalse(any(c.args[0][:2] == ['podman', 'tag'] and 'c' * 64 in c.args[0]
                                     for c in run.call_args_list))
                self.assertIn(tag, owned)
                self.assertIn('Proxy build requested: ' + tag, changes)
                self.assertIn('Prepared proxy image tag: ' + tag, changes)
                self.assertEqual(value['proxy_image'], 'd' * 64)
        # A reused proxy without a native variant stops preparation before it is tagged.
        release = self.candidate_release('foreign')

        def native(image, env):
            if image == 'c' * 64:
                raise common.SetupError('Image has no verified native Linux variant')

        with patch.object(setup, 'run') as run, patch.object(setup, 'require_native_image', side_effect=native), \
                patch.object(setup, 'build_image', return_value='d' * 64):
            with self.assertRaisesRegex(common.SetupError, 'native'):
                setup.prepare_artifacts(self.egress_value('mirror'), None, release, self.env, images, False, [], [])
        self.assertFalse(any('c' * 64 in c.args[0] for c in run.call_args_list))
        # Offline and unrestricted candidates have no proxy to tag.
        for mode in ('offline', 'unrestricted'):
            with self.subTest(mode=mode), patch.object(setup, 'run') as run, \
                    patch.object(setup, 'require_native_image'), \
                    patch.object(setup, 'build_image', return_value='d' * 64):
                release = self.candidate_release('no-proxy-' + mode)
                tag = PROFILE.image('proxy', 'setup-' + release.name)
                value, owned, changes = self.value | {'network': mode, 'endpoint': 'default'}, [], []
                setup.prepare_artifacts(value, None, release, self.env, images, False, changes, owned)
                self.assertFalse(any(tag in c.args[0] for c in run.call_args_list))
                self.assertNotIn(tag, owned)
                self.assertFalse(any(change.startswith('Prepared proxy image tag') for change in changes))
                self.assertEqual(value['proxy_image'], '')

    def test_existing_toolchain_image_that_compiles_the_guard_gets_the_candidate_tag(self):
        # container-setup: Release tags on reused images / Existing toolchain image compiles the guard.
        self.release()
        # main() resolves the existing toolchain to an ID: the previous release's
        # toolchain image or the :development image.
        images = {'runtime': 'a' * 64, 'toolchain': 'b' * 64, 'engine': 'e' * 64}
        release = self.candidate_release('existing-toolchain')
        tag = PROFILE.image('toolchain', 'setup-' + release.name)
        previous = self.value | {'engine_sources_sha256': engine.inputs_identity(release)}
        value, owned, changes = self.value | {'network': 'offline', 'endpoint': 'default'}, [], []
        with patch.object(setup, 'run') as run, patch.object(setup, 'require_native_image') as native, \
                patch.object(setup, 'build_image') as build:
            setup.prepare_artifacts(value, previous, release, self.env, images, False, changes, owned)
        build.assert_not_called()
        commands = [c.args[0] for c in run.call_args_list]
        compile_index = next(i for i, command in enumerate(commands) if command[0] == 'bash')
        self.assertEqual(commands.index(['podman', 'tag', 'b' * 64, tag]), compile_index - 1)
        self.assertEqual(run.call_args_list[compile_index - 1].args[1][MAINTENANCE], '1')
        native.assert_any_call('b' * 64, self.env)
        self.assertEqual(run.call_args_list[compile_index].args[1]['HULL_GUARD_TOOLCHAIN'], 'b' * 64)
        self.assertIn(tag, owned)
        self.assertIn('Prepared toolchain image tag: ' + tag, changes)
        self.assertNotIn('Toolchain build requested: ' + tag, changes)
        self.assertEqual(value['toolchain_image'], 'b' * 64)
        # A built toolchain reports the build and the same line, and tags nothing else.
        release = self.candidate_release('built-toolchain')
        tag = PROFILE.image('toolchain', 'setup-' + release.name)
        value, owned, changes = self.value | {'network': 'offline', 'endpoint': 'default'}, [], []
        with patch.object(setup, 'run') as run, patch.object(setup, 'require_native_image'), \
                patch.object(setup, 'build_runtime', return_value='a' * 64), \
                patch.object(setup, 'build_image', return_value='f' * 64):
            setup.prepare_artifacts(value, None, release, self.env, images, True, changes, owned)
        self.assertFalse(any(c.args[0][:2] == ['podman', 'tag'] and 'b' * 64 in c.args[0]
                             for c in run.call_args_list))
        self.assertIn(tag, owned)
        self.assertEqual([change for change in changes if change.endswith(tag)],
                         ['Toolchain build requested: ' + tag, 'Prepared toolchain image tag: ' + tag])
        self.assertEqual(value['toolchain_image'], 'f' * 64)

    def test_reused_guard_binary_runs_and_tags_no_toolchain_image(self):
        # container-setup: Release tags on reused images / Guard binary reused.
        _, old = self.release()
        (old / 'network/bin').mkdir(mode=0o700)
        for name_ in (GUARD, GUARD + '.sha256'):
            (old / 'network/bin' / name_).write_text('fixture')
        release = self.candidate_release('reused-guard')
        tag = PROFILE.image('toolchain', 'setup-' + release.name)
        previous = self.value | {'guard_sources_sha256': common.source_identity(old), 'toolchain_image': 'b' * 64,
                                 'engine_sources_sha256': engine.inputs_identity(release)}
        value, owned, changes = previous | {'network': 'offline', 'endpoint': 'default'}, [], []
        images = {'runtime': 'a' * 64, 'toolchain': 'b' * 64, 'engine': 'e' * 64, 'guard_release': str(old)}
        with patch.object(setup, 'run') as run, patch.object(setup, 'require_native_image'), \
                patch.object(setup, 'build_image') as build:
            setup.prepare_artifacts(value, previous, release, self.env, images, False, changes, owned)
        build.assert_not_called()
        self.assertEqual((release / 'network/bin' / GUARD).read_text(), 'fixture')
        self.assertFalse(any('b' * 64 in c.args[0] or tag in c.args[0] for c in run.call_args_list))
        self.assertNotIn(tag, owned)
        self.assertFalse(any('toolchain' in change.lower() for change in changes))
        # The inherited record names the toolchain that compiled the copied guard.
        self.assertEqual(value['toolchain_image'], 'b' * 64)

    def test_candidate_with_reused_images_that_is_not_activated_loses_only_its_tags(self):
        # container-setup: Release tags on reused images / Candidate with reused images is not activated.
        self.release()
        release = self.candidate_release('abandoned')
        previous = self.value | {'engine_sources_sha256': engine.inputs_identity(release)}
        images = {'runtime': 'a' * 64, 'toolchain': 'b' * 64, 'proxy': 'c' * 64, 'engine': 'e' * 64}
        owned, changes = [], ['Prepared or reused shared state directory: x']
        with patch.object(setup, 'run'), patch.object(setup, 'require_native_image'), \
                patch.object(setup, 'build_image') as build:
            setup.prepare_artifacts(self.egress_value('provider'), previous, release, self.env, images, False,
                                    changes, owned)
        build.assert_not_called()
        expected = [PROFILE.image(kind, 'setup-' + release.name) for kind in ('agent', 'engine', 'toolchain', 'proxy')]
        self.assertEqual(sorted(owned), sorted(expected))
        self.assertEqual(sorted(change.rsplit(': ', 1)[0] for change in changes if change.startswith('Prepared ')
                                and not change.startswith('Prepared or reused')),
                         ['Prepared engine image tag', 'Prepared proxy image tag', 'Prepared runtime image tag',
                          'Prepared toolchain image tag'])
        # The fake engine reports one remaining name for each image: its earlier tag.
        setup.release_owned_tags(owned, self.env, changes)
        calls = [c['args'] for c in self.calls()]
        self.assertEqual([c for c in calls if c[0] in ('untag', 'rm', 'rmi')], [['untag', tag, tag] for tag in owned])
        self.assertFalse(any(c[:2] == ['image', 'rm'] for c in calls))
        self.assertFalse(any(change.startswith('Prepared ') and not change.startswith('Prepared or reused')
                             for change in changes))
        self.assertFalse(any('has no name left' in change for change in changes))
        self.assertIn('Prepared or reused shared state directory: x', changes)

    def test_main_removes_only_the_tags_of_a_candidate_it_did_not_activate(self):
        root = Path(self.value['installation'])
        value = self.value.copy()

        def artifacts(value, previous, release, env, images, refresh, changes, owned_tags, *, selinux=False):
            owned_tags.append(PROFILE.image('agent', 'setup-' + release.name))
            value['image'], value['image_id'] = owned_tags[-1], 'a' * 64

        patches = dict(check_prerequisites=None, questionnaire=(value, None), planned_paths=root, owned_command=None,
                       prepare_service=self.env, image_identity='', engine_delegation=([], 'systemd', '6.6'),
                       yes=True, prepare_state=[], validate=None, authenticate='none')
        for smoke_fails in (True, False):
            with self.subTest(smoke_fails=smoke_fails), contextlib.ExitStack() as stack:
                stack.enter_context(patch.object(setup.sys.stdin, 'isatty', return_value=True))
                stack.enter_context(patch.object(setup.sys.stdout, 'isatty', return_value=True))
                for attribute, result in patches.items():
                    stack.enter_context(patch.object(setup, attribute, return_value=result))
                stack.enter_context(patch.object(setup, 'prepare_artifacts', side_effect=artifacts))
                stack.enter_context(patch.object(setup, 'smoke',
                                                 side_effect=common.SetupError('smoke failed') if smoke_fails else None))
                order = []
                stack.enter_context(patch.object(setup, 'activate', side_effect=lambda *args: order.append('activate')))
                reverify = stack.enter_context(patch.object(setup, 'reverify_toolchains',
                                                            side_effect=lambda *args: order.append('reverify')))
                release = stack.enter_context(patch.object(setup, 'release_owned_tags'))
                stack.enter_context(patch('builtins.print'))
                root.mkdir(parents=True, exist_ok=True)
                if smoke_fails:
                    with self.assertRaises(common.SetupError):
                        setup.main()
                    tags = release.call_args.args[0]
                    self.assertEqual(len(tags), 1)
                    self.assertRegex(tags[0], ':setup-[0-9a-f]{32}$')
                    # The old release stays selected: the library keeps the base it recorded.
                    reverify.assert_not_called()
                else:
                    setup.main()
                    release.assert_not_called()
                    # Toolchains are rechecked only with the selected new release.
                    self.assertEqual(order, ['activate', 'reverify'])
                    self.assertEqual(reverify.call_args.args[1].parent, root / 'releases')

    def test_main_handles_an_old_format_image_store_before_preparing_anything(self):
        # container-setup: Setup deletes an empty old-format image store / Setup stops on an
        # old-format store with image toolchains (use-native-overlay-in-session-engine, design D5).
        root = Path(self.value['installation'])
        value = self.value.copy()
        patches = dict(check_prerequisites=None, questionnaire=(value, None), planned_paths=root, owned_command=None,
                       image_identity='', engine_delegation=([], 'systemd', '6.6'), prepare_state=[], validate=None,
                       smoke=None, activate=None, reverify_toolchains=None, offer_toolchain_restore=None,
                       authenticate='none', release_owned_tags=None)
        store = self.base / 'library/.images'
        for case in ('image toolchains', 'empty old store', 'kernel format'):
            with self.subTest(case=case), contextlib.ExitStack() as stack:
                order = []
                stack.enter_context(patch.object(setup.sys.stdin, 'isatty', return_value=True))
                stack.enter_context(patch.object(setup.sys.stdout, 'isatty', return_value=True))
                for attribute, result in patches.items():
                    stack.enter_context(patch.object(setup, attribute, return_value=result))
                stack.enter_context(patch.object(setup, 'prepare_service',
                                                 side_effect=lambda *args, **kwargs: order.append('service') or self.env))
                stack.enter_context(patch.object(setup, 'yes', side_effect=lambda *args: order.append('consent') or True))
                stack.enter_context(patch.object(setup, 'prepare_artifacts',
                                                 side_effect=lambda *args, **kwargs: order.append('artifacts')))
                check = stack.enter_context(patch.object(setup.toolchains, 'old_store_check'))
                delete = stack.enter_context(patch.object(setup.toolchains, 'delete_old_store',
                                                          side_effect=lambda *args: order.append('delete') or store))
                printed = stack.enter_context(patch('builtins.print'))
                root.mkdir(parents=True, exist_ok=True)
                if case == 'image toolchains':
                    check.side_effect = common.SetupError('Installed toolchains list images in an old-format image '
                                                          'store: db. Remove the image toolchains db')
                    with self.assertRaisesRegex(common.SetupError, 'old-format image store: db'):
                        setup.main()
                    self.assertEqual(order, [])
                    delete.assert_not_called()
                    continue
                check.return_value = store if case == 'empty old store' else None
                setup.main()
                output = '\n'.join(' '.join(map(str, call.args)) for call in printed.call_args_list)
                if case == 'empty old store':
                    self.assertIn('  delete the old-format image store (written for fuse-overlayfs; no toolchain '
                                  'lists an image): ' + str(store), output)
                    self.assertIn('Deleted the old-format image store: ' + str(store), output)
                    self.assertLess(order.index('consent'), order.index('delete'))
                    self.assertLess(order.index('delete'), order.index('artifacts'))
                else:
                    self.assertNotIn('old-format image store', output)
                    delete.assert_not_called()
                self.assertLess(check.call_count, 2)

    def test_selected_basic_provider_is_activated_only_after_passing_smoke(self):
        self.value['runtime_dir'] = str(self.base / 'runtime')
        root, old = self.release()
        command = Path(self.value['command'])
        setup.activate(root, old, command)
        old_settings = (old / 'setup.json').read_bytes()
        host_root = self.base / 'hull'
        host_root.mkdir(mode=0o700)
        env = self.env | {'WRAPPER_HOST_SANDBOX_DIR': str(host_root),
                          'WRAPPER_MACOS_INSTALLATION': str(root)}
        preferences = common.save_host_preferences(self.value, env=env)
        old_preferences = preferences.read_bytes()
        profile = PROFILE.policy_profile(KEY_METHOD)

        def prepare(value, *_args, **_kwargs):
            value['proxy_image'] = 'a' * 64

        def smoke(value, release, _selinux):
            self.assertEqual(value['auth'], KEY_METHOD)
            runtime = common.runtime_environment(value, release, overrides=False)
            self.assertEqual(runtime[name('NETWORK_PROFILE')], profile)
            self.assertNotIn(CREDENTIAL, runtime)
            if smoke_fails:
                raise common.SetupError('synthetic smoke failure')

        patches = dict(check_prerequisites=None, verified_endpoint='unix:///synthetic/podman.sock',
                       acknowledge_network=True, resource_and_ca_questions=None, planned_paths=root,
                       prepare_service=env, image_identity='', engine_delegation=([], 'systemd', '6.6'),
                       prepare_state=[], selinux_enabled=False, reverify_toolchains=None, offer_toolchain_restore=None)
        for smoke_fails in (True, False):
            with self.subTest(smoke_fails=smoke_fails), contextlib.ExitStack() as stack:
                stack.enter_context(patch.dict(os.environ, env, clear=True))
                stack.enter_context(patch.object(setup.PROFILE, 'prompt_for_provider', True))
                stack.enter_context(patch.object(setup.sys.stdin, 'isatty', return_value=True))
                stack.enter_context(patch.object(setup.sys.stdout, 'isatty', return_value=True))
                for attribute, result in patches.items():
                    stack.enter_context(patch.object(setup, attribute, return_value=result))
                stack.enter_context(patch.object(setup, 'prepare_artifacts', side_effect=prepare))
                stack.enter_context(patch.object(setup, 'smoke', side_effect=smoke))
                prompt = stack.enter_context(patch('builtins.input', return_value=KEY_METHOD))
                printed = stack.enter_context(patch('builtins.print'))
                if smoke_fails:
                    with self.assertRaisesRegex(common.SetupError, 'synthetic smoke failure'):
                        setup.main(advanced=False)
                    self.assertEqual((root / 'current').resolve(), old)
                    self.assertEqual((old / 'setup.json').read_bytes(), old_settings)
                    self.assertEqual(preferences.read_bytes(), old_preferences)
                    self.assertEqual(list(old.parent.iterdir()), [old])
                else:
                    setup.main(advanced=False)
                    active = (root / 'current').resolve()
                    self.assertNotEqual(active, old)
                    saved = common.load(active / 'setup.json')
                    self.assertEqual(saved['auth'], KEY_METHOD)
                    self.assertEqual(json.loads(preferences.read_bytes())['auth'], KEY_METHOD)
                    managed = common.runtime_environment(saved, active)
                    self.assertEqual(managed[name('NETWORK_PROFILE')], profile)
                    self.assertTrue(any(f'Supply {CREDENTIAL}' in str(item.args)
                                        for item in printed.call_args_list))
                self.assertEqual(printed.call_args_list.count(call('  Remote inference uses the ' + profile + ' provider profile.')), 1)
                prompt.assert_called_once_with('Provider (' + ', '.join(PROFILE.auth) + f') [{PROVIDER_METHOD}]: ')

    # SELinux engines (support-enforcing-selinux-sessions, design D3 and D4) -----

    def selinux_main(self, *, selinux=True, consent=True, accessible=(), label=None, extra_env=None):
        """Run main() with an isolated state plan; returns (printed lines, label calls, smoke calls)."""
        root = Path(self.value['installation'])
        root.mkdir(parents=True, exist_ok=True)
        value = self.value | {'state_dir': str(self.base / 'state'), 'config_dir': ''}
        events = []
        labeled = []

        def record_label(path, *, recursive=False):
            events.append('label')
            labeled.append((Path(path), recursive))
            if label:
                label(path, recursive=recursive)

        patches = dict(check_prerequisites=None, questionnaire=(value, None), planned_paths=root, owned_command=None,
                       prepare_service=self.env, image_identity='', engine_delegation=(['cpu', 'memory', 'pids'],
                                                                                       'systemd', '6.6'),
                       prepare_state=[], validate=None, authenticate='none', prepare_artifacts=None,
                       activate=None, reverify_toolchains=None, release_owned_tags=None, selinux_enabled=selinux)
        printed = []
        with contextlib.ExitStack() as stack:
            stack.enter_context(patch.dict(os.environ, self.env | (extra_env or {}), clear=True))
            stack.enter_context(patch.object(setup.sys.stdin, 'isatty', return_value=True))
            stack.enter_context(patch.object(setup.sys.stdout, 'isatty', return_value=True))
            for attribute, result in patches.items():
                stack.enter_context(patch.object(setup, attribute, return_value=result))
            stack.enter_context(patch.object(setup, 'yes', side_effect=[False, consent]))
            stack.enter_context(patch.object(setup, 'label_for_containers', side_effect=record_label))
            stack.enter_context(patch.object(setup, 'container_accessible',
                                             side_effect=lambda path: Path(path) in accessible))
            smoke = stack.enter_context(patch.object(setup, 'smoke', side_effect=lambda *args: events.append('smoke')))
            stack.enter_context(patch('builtins.print', side_effect=lambda *args, **kwargs: printed.append(
                ' '.join(map(str, args)))))
            try:
                setup.main()
                error = None
            except common.SetupError as raised:
                error = raised
        return printed, labeled, smoke, events, error

    def test_selinux_setup_labels_wrapper_owned_directories_with_consent(self):
        state = self.base / 'state'
        library = self.home / '.local/share/hull-toolchains'
        printed, labeled, smoke, events, error = self.selinux_main()
        self.assertIsNone(error)
        for path in (state, library):
            self.assertIn('  label for container use (SELinux, container_file_t:s0, recursive): ' + str(path), printed)
            self.assertIn('  Labeled for container use (SELinux): ' + str(path), printed)
        self.assertIn('Only the listed directories get container labels; workspaces are never relabeled.', printed)
        self.assertEqual(labeled, [(state, True), (library, True)])
        # Setup creates the private library before labeling it, then labels before the smoke check.
        self.assertTrue(library.is_dir())
        self.assertEqual(library.stat().st_mode & 0o777, 0o700)
        self.assertEqual(events, ['label', 'label', 'smoke'])
        self.assertTrue(smoke.call_args.args[2])
        self.assertFalse([line for line in printed if str(self.workspace) in line or str(Path.cwd()) in line])

    def test_selinux_setup_labels_existing_toolchain_state_and_guest_project_cache(self):
        state = self.base / 'state'
        library = self.home / '.local/share/hull-toolchains'
        tc_area = self.home / '.config/hull-toolchain-state'
        tc_tool = tc_area / 'tool-a'
        tc_tool.mkdir(parents=True, mode=0o700)
        outside = self.base / 'outside-dir'
        outside.mkdir(mode=0o700)
        (tc_area / 'symlink-tool').symlink_to(outside, target_is_directory=True)
        xdg_cache = self.base / 'xdg-cache'
        project_cache = xdg_cache / 'hull/projects'
        project_cache.mkdir(parents=True, mode=0o700)
        mirror_cache = xdg_cache / 'hull/mirror'
        mirror_cache.mkdir(parents=True, mode=0o700)
        printed, labeled, smoke, events, error = self.selinux_main(
            extra_env={'XDG_CACHE_HOME': str(xdg_cache),
                       common.PROFILE.env('AGENTS_DIR'): '1'})
        self.assertIsNone(error)
        for path in (state, library, tc_tool, project_cache, mirror_cache):
            self.assertIn('  label for container use (SELinux, container_file_t:s0, recursive): ' + str(path), printed)
            self.assertIn('  Labeled for container use (SELinux): ' + str(path), printed)
        self.assertEqual(labeled, [(state, True), (library, True), (tc_tool, True),
                                   (project_cache, True), (mirror_cache, True)])
        self.assertEqual(events, ['label', 'label', 'label', 'label', 'label', 'smoke'])
        # Symlinked child in toolchain state is never listed or labeled.
        self.assertFalse([line for line in printed if 'symlink-tool' in line or str(outside) in line])
        # Already container-accessible directories are skipped.
        printed2, labeled2, _, _, error2 = self.selinux_main(
            accessible=(state, library, tc_tool, project_cache, mirror_cache),
            extra_env={'XDG_CACHE_HOME': str(xdg_cache)})
        self.assertIsNone(error2)
        self.assertEqual(labeled2, [])
        self.assertFalse([line for line in printed2 if 'label' in line.lower()])
        # With WRAPPER_HOST_SANDBOX_DIR active, toolchain state resolves under <host_root>/shared.
        host_root = self.base / 'host-sandbox'
        host_tc = host_root / 'shared/.config/hull-toolchain-state/tool-b'
        host_tc.mkdir(parents=True, mode=0o700)
        value = self.value | {'state_dir': str(host_root / common.PROFILE.name / 'state'), 'config_dir': ''}
        with patch.dict(os.environ, self.env | {'WRAPPER_HOST_SANDBOX_DIR': str(host_root),
                                                'XDG_CACHE_HOME': str(xdg_cache)}, clear=True), \
                patch.object(setup, 'container_accessible', return_value=False):
            found = setup.container_labels(value, self.base / 'install')
        self.assertIn(host_tc, found)
        self.assertIn(project_cache, found)
        self.assertIn(mirror_cache, found)
        self.assertNotIn(tc_tool, found)

    def test_selinux_setup_leaves_usable_directories_and_other_engines_unchanged(self):
        state = self.base / 'state'
        library = self.home / '.local/share/hull-toolchains'
        for case, options in (('accessible', {'accessible': (state, library)}), ('no SELinux', {'selinux': False})):
            with self.subTest(case=case):
                printed, labeled, smoke, events, error = self.selinux_main(**options)
                self.assertIsNone(error)
                self.assertEqual(labeled, [])
                self.assertFalse([line for line in printed if 'label' in line.lower()])
                self.assertEqual(smoke.call_args.args[2], case == 'accessible')
                self.assertFalse(library.exists())

    def test_selinux_setup_cancelled_or_failed_labeling_stops_before_the_smoke_check(self):
        printed, labeled, smoke, _, error = self.selinux_main(consent=False)
        self.assertIn('cancelled', str(error))
        self.assertTrue([line for line in printed if 'label for container use' in line])
        self.assertEqual(labeled, [])
        smoke.assert_not_called()
        # The real helper, with a failing chcon on the engine PATH: setup stops with its error.
        (self.bin / 'chcon').write_text('#!/bin/sh\necho "chcon: failed to change context: Operation not permitted" >&2\n'
                                        'exit 1\n')
        (self.bin / 'chcon').chmod(0o700)
        real = common.label_for_containers
        printed, labeled, smoke, _, error = self.selinux_main(label=lambda path, recursive: real(path, recursive=recursive))
        self.assertIsInstance(error, common.SetupError)
        self.assertIn('Operation not permitted', str(error))
        self.assertEqual(len(labeled), 1)
        smoke.assert_not_called()
        self.assertFalse([line for line in printed if 'Labeled for container use' in line])

    def test_selinux_smoke_labels_only_its_disposable_workspace(self):
        enforced = patch.object(setup, 'engine_enforced', return_value=['cpu', 'memory', 'pids'])
        enforced.start()
        self.addCleanup(enforced.stop)
        process = patch.object(setup, 'engine_process', return_value=('cgroup', 'systemd'))
        process.start()
        self.addCleanup(process.stop)
        _, release = self.release()
        for selinux in (True, False):
            with self.subTest(selinux=selinux), patch.dict(os.environ, self.env, clear=True), \
                    patch.object(setup, 'run', return_value='HULL_SETUP_SMOKE_OK\n') as run, \
                    patch.object(setup, 'label_for_containers') as label:
                setup.smoke(self.value, release, selinux)
                workspace = Path(run.call_args.kwargs['cwd'])
                if selinux:
                    label.assert_called_once_with(workspace.parent, recursive=True)
                else:
                    label.assert_not_called()
                self.assertFalse(workspace.parent.exists())

    def test_selinux_build_image_stages_host_ca_secret_and_cleans_up(self):
        # support-selinux-toolchains-and-ca, design D3: build_image stages a 0400
        # copy of ca_bundle in a temporary directory, labels the empty directory
        # on SELinux engines, and removes it on success or failure.
        _, release = self.release()
        bundle = self.base / 'custom-ca.pem'
        bundle.write_text('-----BEGIN CERTIFICATE-----\nsetup-ca\n-----END CERTIFICATE-----\n')
        for selinux, build_fails in ((True, False), (False, False), (True, True)):
            with self.subTest(selinux=selinux, build_fails=build_fails):
                seen = []
                labeled = []

                def fake_run(command, env, timeout=None):
                    if command[:2] == ['podman', 'build']:
                        secret = command[command.index('--secret') + 1]
                        self.assertTrue(secret.startswith('id=build-ca,src='))
                        staged = Path(secret.split('src=', 1)[1])
                        self.assertEqual(staged.name, 'build-ca.pem')
                        self.assertNotEqual(staged, bundle.resolve())
                        self.assertEqual(staged.stat().st_mode & 0o777, 0o400)
                        self.assertEqual(staged.read_text(), bundle.read_text())
                        seen.append(staged)
                        if build_fails:
                            raise common.SetupError('build failed')
                    return ''

                def fake_label(path, *, recursive=False):
                    path = Path(path)
                    self.assertFalse(recursive)
                    self.assertEqual(list(path.iterdir()), [])
                    labeled.append(path)

                with patch.object(setup, 'image_identity', return_value='sha256:' + 'b' * 64), \
                        patch.object(setup, 'require_native_image', new=lambda *_: None), \
                        patch.object(setup, 'run', side_effect=fake_run), \
                        patch.object(setup, 'container_accessible', return_value=False), \
                        patch.object(setup, 'label_for_containers', side_effect=fake_label):
                    if build_fails:
                        with self.assertRaisesRegex(common.SetupError, 'build failed'):
                            setup.build_image(release, 'network/guard-build.Containerfile', 'localhost/test:ca',
                                              self.env, str(bundle), selinux=selinux)
                    else:
                        setup.build_image(release, 'network/guard-build.Containerfile', 'localhost/test:ca',
                                          self.env, str(bundle), selinux=selinux)
                self.assertEqual(len(seen), 1)
                self.assertFalse(seen[0].parent.exists())
                if selinux:
                    self.assertEqual(labeled, [seen[0].parent])
                else:
                    self.assertEqual(labeled, [])

        # prepare_artifacts forwards selinux=True into build_image for the guard toolchain.
        value = self.value | {'network': 'mirror', 'endpoint': 'default', 'trust_ca': True,
                              'ca_bundle': str(bundle), 'runtime_dir': str(self.base / 'egress')}
        with patch.object(setup, 'run'), patch.object(setup, 'image_identity', return_value='sha256:' + 'b' * 64), \
                patch.object(setup, 'require_native_image', new=lambda *_: None), \
                patch.object(setup, 'build_image', return_value='b' * 64) as build:
            setup.prepare_artifacts(value, None, release, self.env, {'runtime': ''}, True, [], selinux=True)
        toolchain_call = next(c for c in build.call_args_list if c.args[1] == 'network/guard-build.Containerfile')
        self.assertEqual(toolchain_call.args[4], str(bundle))
        self.assertTrue(toolchain_call.kwargs.get('selinux'))

    def test_container_accessible_rule(self):
        mountinfo = self.base / 'mountinfo'
        mountinfo.write_text('1 0 8:1 / / rw,relatime shared:1 - ext4 /dev/sda1 rw,seclabel\n'
                             '2 1 0:40 / /var/share\\040x rw,relatime shared:2 - virtiofs vfs rw,'
                             'context="system_u:object_r:nfs_t:s0"\n'
                             '3 2 0:41 / /var/share\\040x/tmp rw - tmpfs tmpfs rw,seclabel\n')
        self.assertTrue(common.fixed_context('/var/share x/project', mountinfo))
        self.assertTrue(common.fixed_context('/var/share x', mountinfo))
        self.assertFalse(common.fixed_context('/var/share x/tmp/cache', mountinfo))
        self.assertFalse(common.fixed_context('/var/sharex', mountinfo))
        self.assertFalse(common.fixed_context('/var', self.base / 'missing'))
        contexts = {'shared': b'system_u:object_r:container_file_t:s0\0',
                    'private': b'system_u:object_r:container_file_t:s0:c1,c2\0',
                    'home': b'unconfined_u:object_r:default_t:s0\0'}
        for case, context in contexts.items():
            with self.subTest(case=case), patch.object(common.os, 'getxattr', return_value=context), \
                    patch.object(common, 'fixed_context', return_value=False):
                self.assertEqual(common.container_accessible(self.base), case == 'shared')
        with patch.object(common.os, 'getxattr', side_effect=OSError(95, 'unsupported')), \
                patch.object(common, 'fixed_context', return_value=True) as fixed:
            self.assertTrue(common.container_accessible(self.base / 'missing'))
            fixed.assert_called_once_with(self.base / 'missing')
        tools = self.base / 'tools'
        tools.mkdir()
        log = self.base / 'chcon.log'
        (tools / 'chcon').write_text('#!/bin/sh\necho "$@" >> "$CHCON_LOG"\n')
        (tools / 'chcon').chmod(0o700)
        with patch.dict(os.environ, {'PATH': f'{tools}:{os.environ["PATH"]}', 'CHCON_LOG': str(log)}):
            common.label_for_containers(self.base / 'a b', recursive=True)
            common.label_for_containers(self.base / 'c')
        self.assertEqual(log.read_text().splitlines(),
                         [f'-R -t container_file_t -l s0 -- {self.base}/a b', f'-t container_file_t -l s0 -- {self.base}/c'])

    def toolchain_manifests(self, **bases):
        """Installed toolchains in the default library, each verified on the given base."""
        library = self.home / '.local/share/hull-toolchains'
        library.mkdir(mode=0o700, parents=True, exist_ok=True)
        for toolchain, base in bases.items():
            (library / toolchain).mkdir()
            (library / toolchain / 'toolchain.json').write_text(json.dumps(
                {'name': toolchain, 'verified': {'base': base, 'date': '2026-11-01'}}))
        return library

    def test_setup_reverifies_toolchains_checked_on_another_base(self):
        _, release = self.release()
        current = setup.toolchains.base_reference(release)
        other = 'docker.io/library/other@sha256:' + 'e' * 64
        self.toolchain_manifests(stale=other, fresh=current, failing=other)
        calls = []

        def verify(release_dir, toolchain, env):
            calls.append((release_dir, toolchain, env.get(name('IMAGE'))))
            if toolchain == 'failing':
                return subprocess.CompletedProcess([], 1, '', 'prefix: toolchain check failed for failing (status 1): x\n')
            return subprocess.CompletedProcess([], 0, 'Verified ' + toolchain + '\n', '')
        output = io.StringIO()
        with patch.dict(os.environ, self.env, clear=True), contextlib.redirect_stdout(output), \
                patch.object(setup, 'run_toolchain_verify', side_effect=verify):
            setup.reverify_toolchains(self.value, release)
        self.assertEqual([call[1] for call in calls], ['failing', 'stale'])
        self.assertTrue(all(call[0] == release and call[2] == self.value['image'] for call in calls), calls)
        text = output.getvalue()
        self.assertIn('stale: verified on the new base', text)
        self.assertIn('failing: check failed (prefix: toolchain check failed for failing (status 1): x)', text)
        self.assertIn('--hull-toolchain verify failing succeeds', text)
        self.assertNotIn('fresh', text)

    def test_setup_runs_no_toolchain_check_when_nothing_is_stale(self):
        _, release = self.release()
        library = self.home / '.local/share/hull-toolchains'
        output = io.StringIO()
        with patch.dict(os.environ, self.env, clear=True), contextlib.redirect_stdout(output), \
                patch.object(setup, 'run_toolchain_verify') as verify:
            setup.reverify_toolchains(self.value, release)
            self.assertFalse(library.exists())
            self.toolchain_manifests(fresh=setup.toolchains.base_reference(release))
            setup.reverify_toolchains(self.value, release)
            verify.assert_not_called()
            self.assertEqual(output.getvalue(), '')
            # An unreadable library is reported, and setup goes on.
            (library / 'broken').mkdir()
            (library / 'broken/toolchain.json').write_text('{not json')
            setup.reverify_toolchains(self.value, release)
        verify.assert_not_called()
        self.assertIn('Toolchains not re-verified: Invalid toolchain manifest: broken', output.getvalue())

    def test_toolchain_verify_runs_the_release_command(self):
        _, release = self.release()
        completed = subprocess.CompletedProcess([], 0, '', '')
        with patch.object(setup.subprocess, 'run', return_value=completed) as run:
            setup.run_toolchain_verify(release, 'go', {'HOME': str(self.home)})
        self.assertEqual(run.call_args.args[0], [sys.executable, '-I', str(release / 'setup/toolchains.py'), 'verify', 'go'])
        self.assertEqual(run.call_args.kwargs['env'], {'HOME': str(self.home)})
        self.assertEqual(run.call_args.kwargs['timeout'], setup.TOOLCHAIN_VERIFY_TIMEOUT)
        with patch.object(setup.subprocess, 'run', side_effect=subprocess.TimeoutExpired('verify', 1)):
            self.assertEqual(setup.run_toolchain_verify(release, 'go', {}).returncode, 1)

    @patch.object(setup, 'require_native_image', new=lambda *_: None)
    def test_mode_specific_artifacts_and_scoped_maintenance(self):
        _, release = self.release()
        value = self.value.copy()
        # An unchanged engine image is reused, like the runtime image.
        previous = self.value | {'engine_sources_sha256': engine.inputs_identity(release)}
        with patch.object(setup, 'run') as run, patch.object(setup, 'build_image') as build:
            setup.prepare_artifacts(value, previous, release, self.env, {'runtime': 'a' * 64, 'engine': 'e' * 64},
                                    False, [])
            self.assertIn(':setup-', value['image'])
            self.assertEqual(value['image_id'], 'a' * 64)
            build.assert_not_called()
            self.assertEqual(run.call_args.args[1][name('MAINTENANCE')], '1')
            self.assertEqual(value['proxy_image'], '')
        # Compilation uses the existing packaging script and an immutable toolchain.
        second = release.parent / 'provider'
        second.mkdir(mode=0o700)
        setup.copy_inputs(second)
        value = self.value | {'network': 'provider', 'endpoint': 'default',
                              'runtime_dir': str(self.base / 'egress')}
        previous = self.value | {'engine_sources_sha256': engine.inputs_identity(second)}
        with patch.object(setup, 'run') as run, patch.object(setup, 'build_image') as build:
            setup.prepare_artifacts(value, previous, second, self.env,
                                    {'runtime': 'a' * 64, 'toolchain': 'b' * 64, 'proxy': 'c' * 64,
                                     'engine': 'e' * 64}, False, [])
            build.assert_not_called()
            compile_call = next(call for call in run.call_args_list if call.args[0][0] == 'bash')
            self.assertEqual(compile_call.args[1]['HULL_GUARD_TOOLCHAIN'], 'b' * 64)
            self.assertEqual(compile_call.args[1][name('MAINTENANCE')], '1')
            self.assertEqual(value['proxy_image'], 'c' * 64)
            self.assertEqual(value['guard_sources_sha256'], common.source_identity(second))
        env = common.runtime_environment(value, second, overrides=False)
        self.assertNotIn(name('MAINTENANCE'), env)
        self.assertNotIn(CREDENTIAL, env)
        self.assertFalse('MAINTENANCE' in json.dumps(value))

    def test_fresh_and_refresh_builds_keep_previous_runtime_tag(self):
        _, release = self.release()
        value = self.value.copy()
        original = value['image']
        for refresh, runtime in ((False, ''), (True, 'a' * 64)):
            # The runtime dispatch point covers both recipe and wrapper builds.
            with patch.object(setup, 'build_runtime', return_value='b' * 64) as build:
                setup.prepare_artifacts(value, None, release, self.env, {'runtime': runtime}, refresh, [])
                build.assert_called_once()
                self.assertNotEqual(build.call_args.args[1], original)
                self.assertEqual(value['image_id'], 'b' * 64)
        with patch.object(setup, 'build_runtime', side_effect=common.SetupError('build failed')):
            with self.assertRaises(common.SetupError):
                setup.prepare_artifacts(self.value.copy(), None, release, self.env, {'runtime': ''}, False, [])

    def test_proxy_reuse_invalidates_when_network_containerignore_changes(self):
        _, old = self.release()
        previous = self.value | {'network': 'mirror', 'proxy_image': 'c' * 64}
        self.assertIn('network/.containerignore', setup.PROXY_INPUTS)
        self.assertTrue(setup.proxy_reusable(previous, old, source=setup.SOURCE))
        ignore = old / 'network/.containerignore'
        ignore.write_text(ignore.read_text() + '\n# changed\n')
        self.assertFalse(setup.proxy_reusable(previous, old, source=setup.SOURCE))
        ignore.unlink()
        self.assertFalse(setup.proxy_reusable(previous, old, source=setup.SOURCE))

    @patch.object(setup, 'require_native_image', new=lambda *_: None)
    def test_guard_reuse_requires_preflight_and_matching_source_identity(self):
        root, old = self.release()
        (old / 'network/bin').mkdir(mode=0o700)
        for name in (GUARD, GUARD + '.sha256'):
            (old / 'network/bin' / name).write_text('fixture')
        candidate = root / 'releases/candidate'
        candidate.mkdir(mode=0o700)
        setup.copy_inputs(candidate)
        previous = self.value | {'guard_sources_sha256': common.source_identity(old)}
        value = previous | {'network': 'offline', 'endpoint': 'default'}
        images = {'runtime': 'a' * 64, 'toolchain': 'b' * 64, 'guard_release': str(old)}
        with patch.object(setup, 'run', side_effect=[None, common.SetupError('digest mismatch')]):
            with self.assertRaisesRegex(common.SetupError, 'digest mismatch'):
                setup.prepare_artifacts(value, previous, candidate, self.env, images, False, [])
        self.assertFalse((candidate / ('network/bin/' + GUARD)).exists())

    def test_preferences_schema_secrets_duplicates_and_permissions_are_rejected(self):
        _, release = self.release()
        path = release / 'setup.json'
        original = path.read_text()
        for data in (self.value | {'api_key': 'SYNTHETIC_SECRET'}, self.value | {'schema_version': 4},
                     self.value | {'schema_version': 1}, self.value | {'memory_limit': '0'},
                     self.value | {'cpu_limit': 'max'}, self.value | {'pids_limit': '-1'},
                     self.value | {'run_timeout': ''}, self.value | {'memory_limit': '4G'},
                     {k: v for k, v in self.value.items() if k != 'pids_limit'},
                     self.value | {'schema_version': True}, self.value | {'podman': 'yes'},
                     self.value | {'image_id': 'mutable:tag'}):
            path.write_text(json.dumps(data))
            with self.assertRaises(common.SetupError):
                common.load(path)
        path.write_text('{"schema_version":1,"schema_version":1}')
        with self.assertRaises(common.SetupError):
            common.load(path)
        path.write_text(original)
        path.chmod(0o644)
        with self.assertRaisesRegex(common.SetupError, 'private'):
            common.load(path)
        path.chmod(0o600)
        self.assertEqual(common.load(path), self.value)

    def test_schema_one_preferences_upgrade_with_default_budgets(self):
        _, release = self.release()
        path = release / 'setup.json'
        legacy = {k: v for k, v in self.value.items() if k not in common.BUDGETS and k not in common.ENGINE_FIELDS} | {
            'schema_version': 1, 'podman': False, 'delegation_socket': ''}
        path.write_text(json.dumps(legacy))
        upgraded = common.load(path)
        self.assertEqual(upgraded['schema_version'], common.SCHEMA_VERSION)
        self.assertFalse(set(common.DELEGATION) & set(upgraded))
        self.assertEqual({k: upgraded[k] for k in common.BUDGETS},
                         dict(memory_limit='6g', cpu_limit='4', pids_limit='1024', run_timeout='0'))
        for data in (legacy | {'memory_limit': '8g'}, legacy | {'unknown': 'x'},
                     {k: v for k, v in legacy.items() if k != 'yolo'}):
            path.write_text(json.dumps(data))
            with self.assertRaises(common.SetupError):
                common.load(path)
        saved = release / 'resaved.json'
        common.save(saved, upgraded)
        self.assertEqual(json.loads(saved.read_text())['schema_version'], common.SCHEMA_VERSION)

    def test_saved_budgets_supplied_unless_explicitly_present(self):
        value = self.value | {'memory_limit': '8g', 'cpu_limit': '1.5', 'pids_limit': '1024', 'run_timeout': '60'}
        with patch.dict(os.environ, self.env | {name('PIDS_LIMIT'): '2048', name('RUN_TIMEOUT'): ''}, clear=True):
            env = common.runtime_environment(value, self.base)
            stripped = common.runtime_environment(value, self.base, overrides=False)
        self.assertEqual((env[name('MEMORY_LIMIT')], env[name('CPU_LIMIT')]), ('8g', '1.5'))
        self.assertEqual((env[name('PIDS_LIMIT')], env[name('RUN_TIMEOUT')]), ('2048', ''))
        self.assertEqual((stripped[name('PIDS_LIMIT')], stripped[name('RUN_TIMEOUT')]), ('1024', '60'))

    def test_smoke_ignores_an_inherited_engine_opt_out(self):
        # always-start-session-engine, design D7: setup and its smoke session start the
        # default engine; managed launches still inherit the operator's opt-out.
        with patch.dict(os.environ, self.env | {name('ENGINE'): '0'}, clear=True):
            self.assertNotIn(name('ENGINE'), common.runtime_environment(self.value, self.base, overrides=False))
            self.assertEqual(common.runtime_environment(self.value, self.base)[name('ENGINE')], '0')

    def test_local_endpoint_leaves_container_host_unset(self):
        # Podman treats a set CONTAINER_HOST as a remote context even when it is empty.
        value = self.value | {'endpoint': 'local'}
        with patch.dict(os.environ, self.env, clear=True):
            self.assertNotIn('CONTAINER_HOST', common.runtime_environment(value, self.base, overrides=False))
            self.assertNotIn('CONTAINER_HOST', common.runtime_environment(value, self.base))
        with patch.dict(os.environ, self.env | {'CONTAINER_HOST': 'unix:///caller/podman.sock'}, clear=True):
            self.assertNotIn('CONTAINER_HOST', common.runtime_environment(value, self.base, overrides=False))
            self.assertEqual(common.runtime_environment(value, self.base)['CONTAINER_HOST'], 'unix:///caller/podman.sock')

    def test_runtime_defaults_respect_present_empty_overrides_and_dynamic_socket(self):
        value = self.value | {'network': 'provider', 'auth': PROVIDER_METHOD, 'endpoint': 'default',
                              'state_dir': str(self.base / 'state'), 'proxy_image': 'b' * 64}
        with patch.dict(os.environ, self.env | {'XDG_RUNTIME_DIR': '/new/session',
                         name('STATE_DIR'): '', YOLO_ENV: '',
                         name('MAINTENANCE'): '1', CREDENTIAL: 'SYNTHETIC_SECRET'}, clear=True):
            env = common.runtime_environment(value, self.base)
            self.assertEqual(env[name('STATE_DIR')], '')
            self.assertEqual(env[YOLO_ENV], '')
            self.assertEqual(env['CONTAINER_HOST'], 'unix:///new/session/podman/podman.sock')
            self.assertEqual(env[name('NETWORK_PROFILE')], PROFILE.policy_profile(PROVIDER_METHOD))
            prepared = common.runtime_environment(value, self.base, overrides=False)
            self.assertEqual(prepared[name('STATE_DIR')], value['state_dir'])
            self.assertNotIn(name('MAINTENANCE'), prepared)
            self.assertNotIn(CREDENTIAL, prepared)

    def test_managed_launcher_preserves_argv_input_cwd_status_and_explicit_build(self):
        root, release = self.release()
        command = Path(self.value['command'])
        setup.activate(root, release, command)
        # A transparent application stand-in; no engine or model is involved.
        wrapper = release / WRAPPER
        wrapper.write_text('''#!/bin/bash
exec python3 -c 'import json,os,sys; print(json.dumps({"argv":sys.argv[1:],"stdin":sys.stdin.read(),"cwd":os.getcwd(),"pid":os.getpid(),"network":os.environ.get("@NETWORK@"),"maintenance":os.environ.get("@MAINTENANCE@")})); sys.exit(int(os.environ.get("SETUP_APP_EXIT","0")))' "$@"
'''.replace('@NETWORK@', name('NETWORK')).replace('@MAINTENANCE@', MAINTENANCE))
        args = ['--hull-build', 'space value', '', '--version']
        env = self.env | {name('NETWORK'): '', name('MAINTENANCE'): '1', 'SETUP_APP_EXIT': '17'}
        proc = subprocess.Popen([str(command), *args], cwd=self.workspace, env=env,
                                stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
        output, error = proc.communicate('payload\n', timeout=10)
        self.assertEqual(proc.returncode, 17, error)
        message = json.loads(output)
        self.assertEqual(message['argv'], args)
        self.assertEqual(message['stdin'], 'payload\n')
        self.assertEqual(message['cwd'], str(self.workspace))
        self.assertEqual(message['pid'], proc.pid)
        self.assertEqual(message['network'], '')
        self.assertEqual(message['maintenance'], '1')

    def test_managed_launcher_rejects_future_worktree_and_state_conflicts(self):
        root, release = self.release()
        command = Path(self.value['command'])
        setup.activate(root, release, command)
        for cwd, args, controls in ((self.base, [], {}), (self.workspace, ['--hull-git-worktree'], {}),
                                   (self.workspace, [], {name('STATE_DIR'): str(self.base),
                                                        CONFIG_ENV: '/some/shared/config'})):
            result = subprocess.run([str(command), *args], cwd=cwd, env=self.env | controls,
                                    capture_output=True, text=True, timeout=10)
            self.assertNotEqual(result.returncode, 0)
            self.assertIn('unsafe managed configuration', result.stderr)
        self.assertFalse(self.calls())

    def test_command_migration_retires_old_dispatcher_and_protects_actual_aliases(self):
        root, first = self.release()
        old_command = Path(self.value['command'])
        setup.activate(root, first, old_command)
        self.value['command'] = str(self.base / ('new-bin/' + COMMAND))
        _, second = self.release('second')
        (second / WRAPPER).write_text('printf REACHED_WRAPPER')
        command = Path(self.value['command'])
        setup.activate(root, second, command)
        self.assertFalse(old_command.exists())
        result = subprocess.run([str(command)], cwd=old_command.parent, env=self.env,
                                capture_output=True, text=True, timeout=10)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(result.stdout, 'REACHED_WRAPPER')
        # A copied or aliased entry point must protect its own directory entry,
        # even though setup.json still points at the safe canonical command.
        alias = self.workspace / COMMAND
        alias.symlink_to(command)
        parent_alias = self.base / 'workspace-alias'
        parent_alias.symlink_to(self.workspace, target_is_directory=True)
        for argv in ([str(alias)], ['./' + COMMAND], [str(parent_alias / alias.name)]):
            result = subprocess.run(argv, cwd=self.workspace, env=self.env,
                                    capture_output=True, text=True, timeout=10)
            self.assertNotEqual(result.returncode, 0)
            self.assertNotIn('REACHED_WRAPPER', result.stdout)
        alias.unlink()
        shutil.copyfile(command, alias)
        alias.chmod(0o700)
        result = subprocess.run([str(alias)], cwd=self.workspace, env=self.env,
                                capture_output=True, text=True, timeout=10)
        self.assertNotEqual(result.returncode, 0)
        self.assertFalse(self.calls())

    def test_legacy_dispatcher_fails_closed_until_atomically_upgraded(self):
        root, first = self.release()
        command = Path(self.value['command'])
        setup.activate(root, first, command)
        command.write_text(setup.dispatcher(root, legacy=True))
        result = subprocess.run([str(command), '--version'], cwd=self.workspace, env=self.env,
                                capture_output=True, text=True, timeout=10)
        self.assertNotEqual(result.returncode, 0)
        self.assertIn('--hull-setup', result.stderr)
        _, second = self.release('second')
        (second / WRAPPER).write_text('printf UPGRADED_WRAPPER')
        setup.activate(root, second, command)
        self.assertEqual(command.read_text(), setup.dispatcher(root))
        result = subprocess.run([command.name, '--version'], cwd=self.workspace, env=self.env,
                                capture_output=True, text=True, timeout=10)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(result.stdout, 'UPGRADED_WRAPPER')

    def test_launcher_checks_every_symlink_hop_and_kernel_dotdot_semantics(self):
        root, release = self.release()
        command = Path(self.value['command'])
        setup.activate(root, release, command)
        (release / WRAPPER).write_text('printf REACHED_WRAPPER')
        inner = self.workspace / command.name
        inner.symlink_to(command)
        outer = self.base / 'outer'
        outer.symlink_to(inner)
        (self.workspace / 'sub').mkdir()
        child_alias = self.base / 'child-alias'
        child_alias.symlink_to(self.workspace / 'sub', target_is_directory=True)
        # This safe decoy would incorrectly pass if '..' were collapsed before
        # traversing child-alias (the kernel resolves it after the symlink).
        (self.base / command.name).symlink_to(command)
        for path in (outer, child_alias / '..' / command.name):
            result = subprocess.run([str(path)], cwd=self.workspace, env=self.env,
                                    capture_output=True, text=True, timeout=10)
            self.assertNotEqual(result.returncode, 0, result.stdout + result.stderr)
            self.assertNotIn('REACHED_WRAPPER', result.stdout)
        safe_inner = self.base / 'safe-inner'
        safe_inner.symlink_to(command)
        safe_outer = self.base / 'safe-outer'
        safe_outer.symlink_to('safe-inner')
        result = subprocess.run([str(safe_outer)], cwd=self.workspace, env=self.env,
                                capture_output=True, text=True, timeout=10)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(result.stdout, 'REACHED_WRAPPER')

    def test_command_path_alias_does_not_retire_the_active_directory_entry(self):
        root, first = self.release()
        command = Path(self.value['command'])
        setup.activate(root, first, command)
        (command.parent / 'sub').mkdir()
        parent_alias = self.base / 'bin-alias'
        parent_alias.symlink_to(command.parent, target_is_directory=True)
        for index, alias in enumerate((command.parent / 'sub/..' / command.name, parent_alias / command.name)):
            self.value['command'] = str(alias)
            _, release = self.release('alias-' + str(index))
            (release / WRAPPER).write_text('printf ALIAS_WRAPPER')
            setup.activate(root, release, alias)
            self.assertTrue(command.is_file())
            result = subprocess.run([str(alias)], cwd=self.workspace, env=self.env,
                                    capture_output=True, text=True, timeout=10)
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertEqual(result.stdout, 'ALIAS_WRAPPER')
        # Hardlinks share an inode but are separate entries: retire the old name
        # while keeping the new command. samefile() would miss this migration.
        linked = self.base / 'hardlinked-command'
        os.link(command, linked)
        self.value['command'] = str(linked)
        _, release = self.release('hardlink')
        (release / WRAPPER).write_text('printf HARDLINK_WRAPPER')
        setup.activate(root, release, linked)
        self.assertFalse(command.exists())
        self.assertTrue(linked.is_file())
        result = subprocess.run([str(linked)], cwd=self.workspace, env=self.env,
                                capture_output=True, text=True, timeout=10)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(result.stdout, 'HARDLINK_WRAPPER')

    def test_failed_command_retirement_rolls_back_pointer_and_command_publication(self):
        root, first = self.release()
        old_command = Path(self.value['command'])
        setup.activate(root, first, old_command)
        self.value['command'] = str(self.base / ('new-bin/' + COMMAND))
        _, second = self.release('second')
        command = Path(self.value['command'])
        real_unlink = Path.unlink
        def refuse_retirement(path, *args, **kwargs):
            if path == old_command:
                raise PermissionError('simulated retirement failure')
            return real_unlink(path, *args, **kwargs)
        for existing_legacy in (False, True):
            with self.subTest(existing_legacy=existing_legacy):
                if existing_legacy:
                    command.parent.mkdir(mode=0o700, exist_ok=True)
                    command.write_text(setup.dispatcher(root, legacy=True))
                    command.chmod(0o700)
                with patch.object(Path, 'unlink', new=refuse_retirement):
                    with self.assertRaises(PermissionError):
                        setup.activate(root, second, command)
                self.assertEqual(setup.current_release(root), first)
                self.assertEqual(old_command.read_text(), setup.dispatcher(root))
                if existing_legacy:
                    self.assertEqual(command.read_text(), setup.dispatcher(root, legacy=True))
                else:
                    self.assertFalse(command.exists())
                self.assertFalse(list(command.parent.glob('.' + COMMAND + '.*')))

    def test_saved_worktree_scope_and_tty_are_forwarded_without_a_wrapper_process(self):
        self.value['worktree'] = True
        root, release = self.release()
        command = Path(self.value['command'])
        setup.activate(root, release, command)
        project = self.base / 'projects/project'
        project.mkdir(parents=True)
        (release / WRAPPER).write_text('''#!/bin/bash
terminal=no
if [[ -t 0 && -t 1 ]]; then terminal=yes; fi
printf 'APP_TTY=%s ARGS=%s\\n' "$terminal" "$*"
''')
        code, output = pty_run([str(command), '--version'], self.env, project, [])
        self.assertEqual(code, 0, output)
        self.assertIn('APP_TTY=yes ARGS=--hull-git-worktree --version', output)

    def test_saved_worktree_scope_leaves_host_commands_first(self):
        # Host management commands must stay the first argument; sessions keep the scope.
        self.value['worktree'] = True
        self.value['runtime_dir'] = str(self.base / 'saved-runtime')
        root, release = self.release()
        command = Path(self.value['command'])
        setup.activate(root, release, command)
        project = self.base / 'projects/project'
        project.mkdir(parents=True)
        runtime_var = name('NETWORK_RUNTIME_DIR')
        (release / WRAPPER).write_text(f'#!/bin/bash\nprintf "ARGS=%s RT=%s\\n" "$*" "${{{runtime_var}:-}}"\n')
        for args, expected_args in (
            (['--hull-toolchain', 'list'], '--hull-toolchain list'),
            (['--hull-cache', 'list'], '--hull-cache list'),
            (['--hull-netlog'], '--hull-netlog'),
            (['--version'], '--hull-git-worktree --version'),
        ):
            with self.subTest(args=args):
                result = subprocess.run([str(command), *args], cwd=project, env=self.env,
                                        capture_output=True, text=True, timeout=10)
                self.assertEqual(result.returncode, 0, result.stderr)
                self.assertEqual(result.stdout.strip(),
                                 f'ARGS={expected_args} RT={self.value["runtime_dir"]}')

    def test_smoke_budgets_follow_the_enforced_controllers(self):
        import smoke
        base = Path(tempfile.mkdtemp(dir=self.base))
        def write(**values):
            for key in ('memory.max', 'pids.max', 'cpu.max'):
                (base / key).unlink(missing_ok=True)
            for key, value in values.items():
                (base / (key + '.max')).write_text(value + '\n')
        write(memory='4294967296', pids='512', cpu='200000 100000')
        smoke.budgets(4294967296, 2000000000, 512, ('cpu', 'memory', 'pids'), base)
        write(memory='4294967296', pids='512')
        smoke.budgets(4294967296, 2000000000, 512, ('memory', 'pids'), base)
        with self.assertRaises(AssertionError):
            smoke.budgets(4294967296, 2000000000, 512, ('cpu', 'memory', 'pids'), base)
        write(memory='max', pids='max', cpu='max 100000')
        smoke.budgets(4294967296, 2000000000, 512, (), base)
        write(memory='4294967296', pids='512', cpu='200000 100000')
        for enforced in (('memory', 'pids'), ('cpu', 'pids'), ('cpu', 'memory'), ()):
            with self.subTest(enforced=enforced), self.assertRaises(AssertionError):
                smoke.budgets(4294967296, 2000000000, 512, enforced, base)
        # The process rlimit fallback: no pids cgroup limit and the effective rlimit at the budget.
        limits = base / 'limits'
        def rlimit(soft, hard):
            limits.write_text('Limit Soft Limit Hard Limit Units\nMax open files 1024 1024 files\n'
                              f'Max processes {soft} {hard} processes\n')
        write(memory='4294967296', cpu='200000 100000')
        rlimit(512, 512)
        err = io.StringIO()
        with patch('sys.stderr', err):
            smoke.budgets(4294967296, 2000000000, 512, ('cpu', 'memory'), base, 'rlimit', limits)
        self.assertIn('agent process budget enforced through the process rlimit (512 tasks', err.getvalue())
        write(memory='4294967296', pids='max', cpu='200000 100000')
        smoke.budgets(4294967296, 2000000000, 512, ('cpu', 'memory'), base, 'rlimit', limits)
        rlimit('unlimited', 'unlimited')
        smoke.budgets(4294967296, 2000000000, 512, ('cpu', 'memory'), base, 'none', limits)
        for soft, hard, pids, process, enforced in ((256, 256, None, 'rlimit', ('cpu', 'memory')),
                                                    (512, 1024, None, 'rlimit', ('cpu', 'memory')),
                                                    ('unlimited', 'unlimited', None, 'rlimit', ('cpu', 'memory')),
                                                    (512, 512, '512', 'rlimit', ('cpu', 'memory')),
                                                    (512, 512, None, 'rlimit', ('cpu', 'memory', 'pids')),
                                                    (512, 512, None, 'cgroup', ('cpu', 'memory')),
                                                    (512, 512, None, 'other', ('cpu', 'memory'))):
            with self.subTest(soft=soft, hard=hard, pids=pids, process=process), self.assertRaises(AssertionError):
                write(memory='4294967296', cpu='200000 100000', **({'pids': pids} if pids else {}))
                rlimit(soft, hard)
                smoke.budgets(4294967296, 2000000000, 512, enforced, base, process, limits)
        limits.write_text('Max open files 1024 1024 files\n')
        write(memory='4294967296', cpu='200000 100000')
        with self.assertRaises(AssertionError):
            smoke.budgets(4294967296, 2000000000, 512, ('cpu', 'memory'), base, 'rlimit', limits)
        # A cgroupfs engine: no cgroup budget, the manager named in the notices.
        write()
        rlimit(512, 512)
        err = io.StringIO()
        with patch('sys.stderr', err):
            smoke.budgets(4294967296, 2000000000, 512, (), base, 'rlimit', limits, 'cgroupfs')
        manager = 'the rootless engine uses the cgroupfs cgroup manager, which applies no cgroup limits'
        for line in ('agent memory budget not enforced: ' + manager, 'agent CPU budget not enforced: ' + manager,
                     'agent process budget enforced through the process rlimit (512 tasks of the session user, '
                     'threads included): ' + manager):
            self.assertIn(line, err.getvalue())

    def test_plan_process_notices_name_the_mechanism_for_agent_and_proxy(self):
        kernel, old = '6.6.87.2-microsoft-standard-WSL2', '5.10.0-28-amd64'
        self.assertEqual(setup.process_notice('agent', 'rlimit', kernel, '512'),
                         'agent process budget enforced through the process rlimit (512 tasks of the session user, '
                         'threads included): cgroup controller pids is not delegated to the rootless engine')
        self.assertEqual(setup.process_notice('proxy', 'rlimit', kernel, 128),
                         'proxy process budget enforced through the process rlimit (128 tasks of the proxy user, '
                         'threads included): cgroup controller pids is not delegated to the rootless engine')
        for kind in ('agent', 'proxy'):
            self.assertEqual(setup.process_notice(kind, 'none', old, 1),
                             f'{kind} process budget not enforced: cgroup controller pids is not delegated to the '
                             'rootless engine; kernel 5.10.0-28-amd64 counts the process rlimit per user, not per '
                             'container (Linux 5.14 or later is required)')
            self.assertTrue(setup.process_notice(kind, 'none', '\x1b[0m', 1).endswith('; unrecognized kernel version'))
            self.assertEqual(setup.process_notice(kind, 'none', old, 1, 'cgroupfs'),
                             f'{kind} process budget not enforced: the rootless engine uses the cgroupfs cgroup '
                             'manager, which applies no cgroup limits; kernel 5.10.0-28-amd64 counts the process '
                             'rlimit per user, not per container (Linux 5.14 or later is required)')

    def test_smoke_requires_confirmed_success_and_has_no_maintenance_or_key(self):
        # Smoke queries the engine's delegated controllers; the fake engine reports all three.
        enforced = patch.object(setup, 'engine_enforced', return_value=['cpu', 'memory', 'pids'])
        enforced.start()
        self.addCleanup(enforced.stop)
        process = patch.object(setup, 'engine_process', return_value=('cgroup', 'systemd'))
        process.start()
        self.addCleanup(process.stop)
        _, release = self.release()
        for trust in (False, True):
            value = self.value | {'trust_ca': trust}
            with patch.dict(os.environ, self.env | {name('MAINTENANCE'): '1',
                             CREDENTIAL: 'SYNTHETIC_SECRET'}, clear=True), patch.object(setup, 'run', return_value='HULL_SETUP_SMOKE_OK\n') as run:
                setup.smoke(value, release)
                self.assertEqual(run.call_args.args[0][-1], '--hull-shell')
                self.assertNotIn(name('MAINTENANCE'), run.call_args.args[1])
                self.assertNotIn(CREDENTIAL, run.call_args.args[1])
                self.assertIn('unrestricted ' + ('1' if trust else '0'), run.call_args.kwargs['input'])
                self.assertIn(' 6442450944 4000000000 1024 cpu,memory,pids cgroup systemd <<', run.call_args.kwargs['input'])
                workspace = Path(run.call_args.kwargs['cwd'])
                self.assertNotEqual(workspace, Path.cwd())
                self.assertFalse(workspace.exists())
        value = self.value | {'memory_limit': '8g', 'cpu_limit': '1.5', 'pids_limit': '1024'}
        with patch.dict(os.environ, self.env | {name('MEMORY_LIMIT'): '1g'}, clear=True), \
                patch.object(setup, 'run', return_value='HULL_SETUP_SMOKE_OK\n') as run:
            setup.smoke(value, release)
            self.assertIn(' 8589934592 1500000000 1024 cpu,memory,pids cgroup systemd <<', run.call_args.kwargs['input'])
            self.assertEqual(run.call_args.args[1][name('MEMORY_LIMIT')], '8g')
        with patch.object(setup, 'run', return_value='version-only\n'):
            with self.assertRaisesRegex(common.SetupError, 'did not confirm readiness'):
                setup.smoke(self.value, release)
        with patch.object(setup, 'run', side_effect=common.SetupError('guard failed')):
            with self.assertRaises(common.SetupError):
                setup.smoke(self.value, release)

    def test_failed_smoke_shows_a_bounded_sanitized_stderr_excerpt(self):
        # Smoke queries the engine's delegated controllers; the fake engine reports all three.
        enforced = patch.object(setup, 'engine_enforced', return_value=['cpu', 'memory', 'pids'])
        enforced.start()
        self.addCleanup(enforced.stop)
        process = patch.object(setup, 'engine_process', return_value=('cgroup', 'systemd'))
        process.start()
        self.addCleanup(process.stop)
        refusal = setup.PREFIX + 'State must be private: /home/user/.shared (chmod 700)'
        program = ('printf "notice one\\n\\n%s\\n" ' + shlex.quote(refusal) + ' >&2; exit 1')
        with patch('sys.stderr', new=io.StringIO()) as err:
            with self.assertRaisesRegex(common.SetupError, 'Setup command failed'):
                setup.run(['bash', '-c', program], self.env, capture=True, excerpt=True)
        self.assertIn(setup.PREFIX + 'smoke: ' + refusal, err.getvalue())
        self.assertIn(setup.PREFIX + 'smoke: notice one', err.getvalue())
        # Without the flag, other captured commands keep their previous output.
        with patch('sys.stderr', new=io.StringIO()) as err:
            with self.assertRaises(common.SetupError):
                setup.run(['bash', '-c', program], self.env, capture=True)
        self.assertEqual(err.getvalue(), '')
        hostile = '\x1b[31mred\x1b[0m\x07bell\r\n' + ''.join('line %d\n' % index for index in range(9)) + 'x' * 5000
        excerpt = setup.stderr_excerpt(hostile.encode())
        self.assertEqual(len(excerpt), 5)
        self.assertEqual(excerpt[-1], 'x' * 2048)
        self.assertEqual(setup.stderr_excerpt('\x1b[31mred\x1b[0m\x07bell'), ['[31mred[0mbell'])
        self.assertTrue(all(char.isprintable() for line in excerpt for char in line))
        _, release = self.release()
        missing = setup.Captured('version-only\n')
        missing.stderr = setup.PREFIX + 'warning before exit\n'
        with patch.object(setup, 'run', return_value=missing) as run, patch('sys.stderr', new=io.StringIO()) as err:
            with self.assertRaisesRegex(common.SetupError, 'did not confirm readiness'):
                setup.smoke(self.value, release)
        self.assertTrue(run.call_args.kwargs['excerpt'])
        self.assertIn(setup.PREFIX + 'smoke: ' + setup.PREFIX + 'warning before exit', err.getvalue())
        ready = setup.Captured('HULL_SETUP_SMOKE_OK\n')
        ready.stderr = setup.PREFIX + 'routine notice\n'
        with patch.object(setup, 'run', return_value=ready), patch('sys.stderr', new=io.StringIO()) as err:
            setup.smoke(self.value, release)
        self.assertEqual(err.getvalue(), '')

    def test_restricted_smoke_requires_qualification_and_displays_its_status(self):
        # Smoke queries the engine's delegated controllers; the fake engine reports all three.
        enforced = patch.object(setup, 'engine_enforced', return_value=['cpu', 'memory', 'pids'])
        enforced.start()
        self.addCleanup(enforced.stop)
        process = patch.object(setup, 'engine_process', return_value=('cgroup', 'systemd'))
        process.start()
        self.addCleanup(process.stop)
        _, release = self.release()
        value = self.value | {'network':'offline','auth':'none'}
        passing='HULL_QUALIFICATION_STATUS=locally-qualified\nHULL_QUALIFICATION_OK\n'
        with patch.dict(os.environ,self.env | {CREDENTIAL:'SYNTHETIC_SECRET',
                        name('MAINTENANCE'):'1'},clear=True), \
                patch.object(setup,'run',side_effect=[passing,'HULL_SETUP_SMOKE_OK\n']) as run, \
                patch('builtins.print') as output:
            setup.smoke(value,release)
            self.assertEqual(run.call_args_list[0].args[0][-1],'--hull-qualify')
            self.assertEqual(run.call_args_list[1].args[0][-1],'--hull-shell')
            for call in run.call_args_list:
                self.assertNotIn(CREDENTIAL,call.args[1])
                self.assertNotIn(name('MAINTENANCE'),call.args[1])
            self.assertTrue(any('not release-measured' in str(call) for call in output.call_args_list))
        for result in ('version-only\n','HULL_QUALIFICATION_OK\n'):
            with patch.object(setup,'run',return_value=result) as run, self.assertRaises(common.SetupError):
                setup.smoke(value,release)
            self.assertEqual(run.call_count,1)

    def test_basic_authentication_prints_follow_up_without_a_prompt(self):
        with patch.dict(os.environ, self.env, clear=True), patch('builtins.print') as printed, \
                patch.object(setup, 'yes', side_effect=AssertionError('unexpected prompt')), \
                patch.object(setup, 'run', side_effect=AssertionError('unexpected login')):
            self.assertEqual(setup.authenticate(self.value | {'auth': LOGIN_METHOD}, ROOT, offer_login=False), 'pending')
        self.assertTrue(any('Next authentication action:' in call.args[0] for call in printed.call_args_list))

    def test_authentication_is_optional_direct_terminal_and_no_automatic_model_call(self):
        _, release = self.release()
        # The login checks apply only to profiles with an interactive login method.
        for failure in ((None, common.SetupError('login failed'), KeyboardInterrupt()) if LOGIN_METHOD else ()):
            with patch.dict(os.environ, self.env, clear=True), patch.object(setup, 'yes', return_value=True), patch.object(setup, 'run', side_effect=failure) as run, patch('builtins.print'):
                status = setup.authenticate(self.value | {'auth': LOGIN_METHOD}, release)
                self.assertEqual(run.call_args.args[0][2:], LOGIN_ARGS)
                self.assertNotIn('capture', run.call_args.kwargs)
                self.assertNotIn(CREDENTIAL, run.call_args.args[1])
                self.assertIn('verified' if failure is None else 'pending', status)
        for mode, auth, expected in (('offline', 'none', 'not applicable'), ('provider', KEY_METHOD, 'pending'),
                                     *((('provider', LOGIN_METHOD, 'pending'),) if LOGIN_METHOD else ())):
            with patch.object(setup, 'yes', return_value=False), patch.object(setup, 'run') as run, patch('builtins.print'):
                value = self.value | {'network': mode, 'auth': auth}
                self.assertEqual(setup.authenticate(value, release), expected)
                run.assert_not_called()

    def test_powershell_words_are_quoted_only_when_needed(self):
        for text, expected in (('login', 'login'), ('--provider-login', '--provider-login'), ('a b', "'a b'"), ("it's", "'it''s'"),
                               ('a,b', "'a,b'"), ('-x:y', "'-x:y'"), ('--', "'--'"), ('', "''")):
            self.assertEqual(setup.powershell_word(text), expected)

    def test_windows_entry_names_the_powershell_authentication_steps(self):
        # Setup started by the Windows entry: the pending steps name <name>.ps1 and
        # PowerShell's $env:, never the managed command in the distribution.
        _, release = self.release()
        entry = PROFILE.name + '.ps1'
        interactive = {'description': 'signs in interactively', 'policy_profile': 'interactive-test',
                       'hosts': ['login.example.com'], 'login_args': []}
        method = next(iter(PROFILE.auth))
        cases = [(KEY_METHOD, {}, 'Authentication pending. Set $env:' + CREDENTIAL + " = '...' in PowerShell before "
                  + entry + '; no key is stored by setup.'),
                 (method, {method: interactive}, 'Next authentication action: ' + entry + ' (sign in inside the interactive session')]
        if LOGIN_METHOD:
            cases.append((LOGIN_METHOD, {}, 'Next authentication action: ' + entry + ' '
                          + ' '.join(map(setup.powershell_word, LOGIN_ARGS)) + ' (or reuse'))
        for auth, methods, expected in cases:
            for windows in (True, False):
                env = self.env | ({'WRAPPER_WINDOWS_SETUP': '1'} if windows else {})
                value = self.value | {'network': 'provider', 'auth': auth}
                with self.subTest(auth=auth, windows=windows), patch.dict(setup.PROFILE.auth, methods), \
                        patch.dict(os.environ, env, clear=True), patch.object(setup, 'yes', return_value=False), \
                        patch.object(setup, 'run') as run, patch('builtins.print') as output:
                    self.assertEqual(setup.authenticate(value, release), 'pending')
                    run.assert_not_called()
                    printed = '\n'.join(' '.join(map(str, call.args)) for call in output.call_args_list)
                    if windows:
                        self.assertIn(expected, printed)
                        self.assertNotIn(value['command'], printed)
                    else:
                        self.assertNotIn(entry, printed)
                        self.assertNotIn('$env:', printed)

    def test_empty_login_arguments_start_the_interactive_agent(self):
        # A profile whose agent has no login command declares empty login_args:
        # setup offers a sign-in session through the installed wrapper itself.
        _, release = self.release()
        method = next(iter(PROFILE.auth))
        item = {'description': 'signs in interactively', 'policy_profile': 'interactive-test',
                'hosts': ['login.example.com'], 'login_args': []}
        value = self.value | {'network': 'provider', 'auth': method}
        with patch.dict(setup.PROFILE.auth, {method: item}):
            for failure in (None, common.SetupError('session failed'), KeyboardInterrupt()):
                with self.subTest(failure=failure), patch.dict(os.environ, self.env, clear=True), \
                        patch.object(setup, 'yes', return_value=True) as ask, \
                        patch.object(setup, 'run', side_effect=failure) as run, patch('builtins.print') as output:
                    status = setup.authenticate(value, release)
                    self.assertIn('interactively', ask.call_args.args[0])
                    self.assertEqual(run.call_args.args[0], ['bash', release / PROFILE.wrapper])
                    self.assertTrue(run.call_args.kwargs['terminal'])
                    self.assertIsNone(run.call_args.kwargs['timeout'])
                    self.assertNotIn('capture', run.call_args.kwargs)
                    printed = ' '.join(str(call) for call in output.call_args_list)
                    if failure is None:
                        self.assertIn('interactive sign-in session exited successfully', status)
                        self.assertNotIn('Next authentication action', printed)
                    else:
                        self.assertEqual(status, 'pending')
                        self.assertIn('sign in inside the interactive session', printed)
            with patch.object(setup, 'yes', return_value=False), patch.object(setup, 'run') as run, \
                    patch('builtins.print') as output:
                self.assertEqual(setup.authenticate(value, release), 'pending')
                run.assert_not_called()
                printed = ' '.join(str(call) for call in output.call_args_list)
                self.assertIn('Next authentication action: ' + shlex.quote(value['command'])
                              + ' (sign in inside the interactive session', printed)
            with patch.object(setup, 'yes', return_value=True), patch.object(setup, 'run') as run, \
                    patch('builtins.print'):
                run.call_args = None
                worktree = value | {'worktree': True}
                setup.authenticate(worktree, release)
                self.assertEqual(run.call_args.args[0], ['bash', release / PROFILE.wrapper, '--hull-git-worktree'])

    def test_existing_shared_directory_permissions_are_preserved(self):
        config = self.home / CONFIG_HOME
        config.parent.mkdir(parents=True, exist_ok=True)
        config.mkdir(mode=0o700)
        shared = self.home / '.config/fixture-shared'
        shared.mkdir(mode=0o755, parents=True)
        common.prepare_state(self.env, create=True)
        self.assertEqual(shared.stat().st_mode & 0o777, 0o755)
        self.assertEqual(config.stat().st_mode & 0o777, 0o700)

    def test_profile_declared_shared_directory_privacy(self):
        config = self.home / CONFIG_HOME
        config.mkdir(mode=0o700, parents=True)
        shared = self.home / '.shared-test-state'
        shared.mkdir(mode=0o755)
        shared.chmod(0o755)
        with patch.object(common.PROFILE, 'shared_dirs', ('.shared-test-state',)):
            with patch.object(common.PROFILE, 'private_shared_dirs', False):
                checked = common.prepare_state(self.env, create=True)
                self.assertEqual(checked, [(config.resolve(), True), (shared.resolve(), False)])
            with patch.object(common.PROFILE, 'private_shared_dirs', True):
                with self.assertRaises(common.SetupError) as raised:
                    common.prepare_state(self.env, create=True)
                self.assertIn(str(shared), str(raised.exception))
                self.assertIn('chmod 700', str(raised.exception))
                shared.chmod(0o700)
                checked = common.prepare_state(self.env, create=True)
                self.assertEqual(checked, [(config.resolve(), True), (shared.resolve(), True)])
        self.assertEqual(shared.stat().st_mode & 0o777, 0o700)
        self.assertEqual(self.calls(), [])

    def test_timeout_allows_owned_child_cleanup_without_killing_setup(self):
        marker = self.base / 'child-cleaned'
        program = 'trap ' + shlex.quote('touch ' + shlex.quote(str(marker)) + '; exit 0') + ' TERM; while :; do sleep 1; done'
        started = time.monotonic()
        with self.assertRaisesRegex(common.SetupError, 'timed out'):
            setup.run(['bash', '-c', program], self.env, capture=True, timeout=0.2)
        self.assertTrue(marker.exists())
        self.assertLess(time.monotonic() - started, 5)

    def assert_timeout_reaps_descendant(self, close_pipes_on_term):
        # Isolate Linux subreaper status in a helper so the test can collect its
        # orphaned descendant without depending on PID 1 or leaving zombies.
        harness = r'''
import ctypes, importlib.util, os, pathlib, shlex, signal, sys, time
assert ctypes.CDLL(None).prctl(36, 1, 0, 0, 0) == 0  # PR_SET_CHILD_SUBREAPER
root, pidfile, ready = map(pathlib.Path, sys.argv[1:4])
sys.path.insert(0, str(root / 'setup'))
spec = importlib.util.spec_from_file_location('sandbox_setup', root / 'setup/setup.py')
setup = importlib.util.module_from_spec(spec)
spec.loader.exec_module(setup)
child = 'import os,signal,time,pathlib,sys\n'
if sys.argv[4] == '1':
    child += 'def terminate(signum, frame):\n    os.close(1)\n    os.close(2)\nsignal.signal(signal.SIGTERM, terminate)\n'
child += 'pathlib.Path(sys.argv[1]).touch()\ntime.sleep(300)\n'
program = (shlex.join([sys.executable, '-I', '-c', child, str(ready)]) +
           ' & descendant=$!; printf "%s %s" "$$" "$descendant" > ' + shlex.quote(str(pidfile)) +
           '; while [[ ! -f ' + shlex.quote(str(ready)) + ' ]]; do sleep 0.01; done; exit 0')
reaped = False
try:
    started = time.monotonic()
    try:
        setup.run(['bash', '-c', program], os.environ.copy(), capture=True, timeout=0.3)
    except setup.SetupError as error:
        assert 'timed out' in str(error), str(error)
    else:
        raise AssertionError('missing timeout')
    assert ready.exists(), 'descendant did not initialize'
    leader, descendant = map(int, pidfile.read_text().split())
    deadline = time.monotonic() + 3
    while time.monotonic() < deadline:
        pid, status = os.waitpid(descendant, os.WNOHANG)
        if pid:
            reaped = True
            assert os.WIFSIGNALED(status), status
            if sys.argv[4] == '1':
                assert os.WTERMSIG(status) == signal.SIGKILL, status
            break
        time.sleep(0.01)
    assert reaped, 'owned descendant survived leader exit and timeout'
    assert time.monotonic() - started < 5
    print('DESCENDANT_REAPED')
finally:
    if not reaped and pidfile.exists():
        leader, descendant = map(int, pidfile.read_text().split())
        try: os.killpg(leader, signal.SIGKILL)
        except ProcessLookupError: pass
        try: os.waitpid(descendant, 0)
        except ChildProcessError: pass
'''
        result = subprocess.run([sys.executable, '-I', '-c', harness, str(ROOT),
                                 str(self.base / 'pids'), str(self.base / 'ready'),
                                 '1' if close_pipes_on_term else '0'],
                                env=self.env, capture_output=True, text=True, timeout=12)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertIn('DESCENDANT_REAPED', result.stdout)

    def test_timeout_kills_descendant_after_leader_has_already_exited(self):
        self.assert_timeout_reaps_descendant(False)

    def test_timeout_kills_descendant_that_closes_pipes_but_ignores_termination(self):
        self.assert_timeout_reaps_descendant(True)

    def test_managed_launcher_exec_preserves_signal_delivery(self):
        root, release = self.release()
        command = Path(self.value['command'])
        setup.activate(root, release, command)
        (release / WRAPPER).write_text('''#!/bin/bash
exec python3 -c 'import os,signal; print(os.getpid(),flush=True); signal.pause()'
''')
        proc = subprocess.Popen([str(command)], env=self.env, cwd=self.workspace,
                                stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
        try:
            self.assertTrue(select.select([proc.stdout], [], [], 5)[0])
            self.assertEqual(int(proc.stdout.readline()), proc.pid)
            proc.send_signal(signal.SIGTERM)
            proc.communicate(timeout=5)
            self.assertEqual(proc.returncode, -signal.SIGTERM)
        finally:
            if proc.poll() is None:
                proc.kill()
            proc.communicate()

    def test_guard_packaging_mounts_only_private_staging_and_publishes_digest(self):
        output = self.base / 'guard output'
        output.mkdir(mode=0o700)
        snapshot = self.base / 'compiler-inputs.json'
        env = self.env | {MAINTENANCE: '1', 'SETUP_TEST_GUARD_OUTPUT': str(snapshot)}
        result = subprocess.run(['bash', str(ROOT / 'network/build-guard.sh'), str(output)],
                                env=env, capture_output=True, text=True, timeout=10)
        self.assertEqual(result.returncode, 0, result.stderr)

        compile_args = next(call['args'] for call in self.calls() if call['args'][0] == 'run')
        for arg in ('--network=none', '--read-only', '--userns=keep-id', 'sha256:' + 'a' * 64):
            self.assertIn(arg, compile_args)
        self.assertEqual(compile_args[compile_args.index('--user') + 1], f'{os.getuid()}:{os.getgid()}')
        mounts = [compile_args[i + 1].rsplit(':', 2)
                  for i, arg in enumerate(compile_args) if arg == '--volume']
        (source, source_target, source_mode), (result_dir, result_target, result_mode) = mounts
        self.assertEqual((source_target, source_mode), ('/guard-input', 'ro,Z'))
        self.assertEqual((result_target, result_mode), ('/guard-output', 'rw,Z'))
        staging = Path(source).parent
        self.assertEqual(staging.parent, output.resolve())
        self.assertEqual(Path(result_dir).parent, staging)
        self.assertNotEqual(source, result_dir)
        self.assertEqual(json.loads(snapshot.read_text()), {
            'inputs': {name: hashlib.sha256((ROOT / 'network' / name).read_bytes()).hexdigest()
                       for name in ('guard.c', 'guard_landlock.h', 'guard_seccomp.h')},
            'modes': [0o700, 0o700],
        })

        guard = output / GUARD
        digest = output / (GUARD + '.sha256')
        self.assertEqual(set(output.iterdir()), {guard, digest})
        self.assertEqual(guard.stat().st_mode & 0o777, 0o555)
        self.assertEqual(digest.read_text(), f'{hashlib.sha256(guard.read_bytes()).hexdigest()}  {GUARD}\n')

    def test_compiler_failure_removes_only_setup_owned_container_and_artifacts(self):
        output = self.base / 'guard-output'
        output.mkdir(mode=0o700)
        cidfile = output / ('.setup-guard.' + 'f' * 32)
        env = self.env | {name('MAINTENANCE'): '1', 'HULL_GUARD_SETUP_CIDFILE': str(cidfile)}
        result = subprocess.run(['bash', str(ROOT / 'network/build-guard.sh'), str(output)],
                                env=env, capture_output=True, text=True, timeout=10)
        self.assertNotEqual(result.returncode, 0)
        self.assertEqual(list(output.iterdir()), [])
        calls = self.calls()
        compile_call = next(c for c in calls if c['args'][0] == 'run')
        self.assertIn('--network=none', compile_call['args'])
        self.assertEqual([c['args'][-1] for c in calls if c['args'][0] == 'rm'], ['d' * 64])

    def test_host_sandbox_defaults_and_writable_mounts(self):
        host_root = self.base / 'host-hull'
        host_root.mkdir(mode=0o700)
        env = self.env | {'WRAPPER_HOST_SANDBOX_DIR': str(host_root)}
        self.assertEqual(common.default_config_dir(env), host_root / PROFILE.name / 'config')
        self.assertEqual(common.default_state_dir(env), host_root / PROFILE.name / 'state')
        self.assertEqual(common.shared_dirs_base(env), host_root / 'shared')
        mounts = common.writable_mounts(env, workspace=self.workspace)
        self.assertEqual(mounts[0], self.workspace.resolve())
        self.assertEqual(mounts[1], (host_root / PROFILE.name / 'config').resolve())
        self.assertEqual(mounts[2:], [(host_root / 'shared' / item).resolve() for item in PROFILE.shared_dirs])
        isolated_state = host_root / PROFILE.name / 'state'
        isolated_mounts = common.writable_mounts(env | {name('STATE_DIR'): str(isolated_state)}, workspace=self.workspace)
        self.assertEqual(isolated_mounts, [self.workspace.resolve(), isolated_state.resolve()])

    def test_protect_mounts_host_sandbox_isolation_allowlist(self):
        host_root = self.base / 'host-hull'
        host_root.mkdir(mode=0o700)
        value = self.value | {'network': 'offline', 'auth': 'none', 'state_dir': '',
                              'config_dir': str(host_root / PROFILE.name / 'config')}
        base_env = self.env | {name('NETWORK'): 'offline', 'WRAPPER_HOST_SANDBOX_DIR': str(host_root),
                               PROFILE.config_dir_env: str(host_root / PROFILE.name / 'config')}
        # Valid shared config inside <host_root>/<wrapper>/config and shared dirs inside <host_root>/shared/...
        common.protect_mounts(value, base_env, workspace=self.workspace)
        # Valid isolated state inside <host_root>/<wrapper>/state
        iso_dir = host_root / PROFILE.name / 'state'
        iso_env = self.env | {name('NETWORK'): 'offline', 'WRAPPER_HOST_SANDBOX_DIR': str(host_root),
                              name('STATE_DIR'): str(iso_dir)}
        iso_value = value | {'state_dir': str(iso_dir), 'config_dir': ''}
        common.protect_mounts(iso_value, iso_env, workspace=self.workspace)
        # Workspace overlapping host_root is refused.
        for bad_workspace in (host_root, host_root / 'sub', self.base):
            bad_workspace.mkdir(parents=True, exist_ok=True)
            with self.subTest(bad_workspace=bad_workspace), self.assertRaises(common.EntryOverlap):
                common.protect_mounts(value, base_env, workspace=bad_workspace)
        # Control files and sibling wrappers must never be mounted as writable state.
        forbidden_configs = (
            host_root,
            host_root / PROFILE.name,
            host_root / PROFILE.name / 'preferences.json',
            host_root / 'machine.json',
            host_root / 'shared',
            host_root / 'shared' / 'mirrors',
            host_root / 'shared' / 'toolchains',
            host_root / 'other-wrapper' / 'config',
        )
        for bad_config in forbidden_configs:
            with self.subTest(bad_config=bad_config), self.assertRaises(common.EntryOverlap):
                common.protect_mounts(
                    value | {'config_dir': str(bad_config)},
                    self.env | {name('NETWORK'): 'offline', 'WRAPPER_HOST_SANDBOX_DIR': str(host_root),
                                PROFILE.config_dir_env: str(bad_config)},
                    workspace=self.workspace,
                )
        # Case-insensitive /mnt/<drive>/... overlap comparison for Windows drvfs roots.
        self.assertTrue(common.allowed_host_sandbox_mount(
            f'/mnt/C/Users/me/.config/hull/{PROFILE.name}/config',
            '/mnt/c/Users/me/.config/hull', is_shared_dir=False))
        self.assertFalse(common.allowed_host_sandbox_mount(
            '/mnt/C/Users/me/.config/hull/other/config',
            '/mnt/c/Users/me/.config/hull', is_shared_dir=False))
        self.assertFalse(common.allowed_host_sandbox_mount(
            '/mnt/C/Users/me/.config/hull/shared/Mirrors',
            '/mnt/c/Users/me/.config/hull', is_shared_dir=True))
        self.assertFalse(common.allowed_host_sandbox_mount(
            '/mnt/C/Users/me/.config/hull/shared/ACL',
            '/mnt/c/Users/me/.config/hull', is_shared_dir=True))
        self.assertFalse(common.allowed_host_sandbox_mount(
            '/mnt/C/Users/me/.config/hull/shared/.Agents',
            '/mnt/c/Users/me/.config/hull', is_shared_dir=True))
        self.assertFalse(common.allowed_host_sandbox_mount(
            '/mnt/c/Users/me/.config/hull/shared/.agents/skills',
            '/mnt/c/Users/me/.config/hull', is_shared_dir=True))
        self.assertFalse(common.allowed_host_sandbox_mount(
            '/mnt/c/Users/me/.config/hull/shared/.agents',
            '/mnt/c/Users/me/.config/hull', is_shared_dir=False))

    def test_host_verified_drvfs_privacy_admission_and_fail_closed(self):
        host_root = self.base / 'drvfs-hull'
        host_root.mkdir(mode=0o777)
        host_root.chmod(0o777)
        cfg = host_root / PROFILE.name / 'config'
        cfg.mkdir(parents=True, mode=0o777)
        cfg.chmod(0o777)
        outside = self.base / 'outside-0777'
        outside.mkdir(mode=0o777)
        outside.chmod(0o777)
        link = host_root / PROFILE.name / 'config-link'
        link.symlink_to(cfg)
        env = self.env | {'WRAPPER_HOST_SANDBOX_DIR': str(host_root), 'WRAPPER_HOST_SANDBOX_DRVFS': '1'}
        # Admitted only when confirmed drvfs/9p, strictly inside host_root, no symlink, and marker is '1'.
        for fstype in ('drvfs', '9p'):
            with self.subTest(fstype=fstype), patch.object(common, 'mount_fstype',
                                                           side_effect=lambda p, **_: fstype if common.same_or_inside(p, host_root) else 'ext4'):
                self.assertTrue(common.host_verified_drvfs(cfg, env=env))
                self.assertEqual(common.private(cfg, env=env), cfg.resolve())
                # Symlink inside host_root fails closed.
                self.assertFalse(common.host_verified_drvfs(link, env=env))
                with self.assertRaises(common.SetupError):
                    common.private(link, env=env)
                # 0777 path outside host_root fails closed.
                self.assertFalse(common.host_verified_drvfs(outside, env=env))
                with self.assertRaises(common.SetupError):
                    common.private(outside, env=env)
        # Unverified marker (unset or '0') fails closed even on drvfs.
        with patch.object(common, 'mount_fstype', return_value='drvfs'):
            for marker in ('', '0'):
                with self.assertRaises(common.SetupError):
                    common.private(cfg, env=self.env | {'WRAPPER_HOST_SANDBOX_DIR': str(host_root),
                                                        'WRAPPER_HOST_SANDBOX_DRVFS': marker})
        # Native ext4 and macOS virtiofs NEVER relax POSIX 0700 even if marker is '1'.
        for fstype in ('ext4', 'virtiofs'):
            with self.subTest(strict_fstype=fstype), patch.object(common, 'mount_fstype', return_value=fstype):
                self.assertFalse(common.host_verified_drvfs(cfg, env=env))
                with self.assertRaises(common.SetupError):
                    common.private(cfg, env=env)

    def test_portable_host_preferences_round_trip_and_rejections(self):
        host_root = self.base / 'host-prefs'
        host_root.mkdir(mode=0o700)
        env = self.env | {'WRAPPER_HOST_SANDBOX_DIR': str(host_root)}
        self.assertIsNone(common.load_host_preferences(env=env))
        saved_path = common.save_host_preferences(self.value | {'worktree': True, 'memory_limit': '8g'}, env=env)
        self.assertEqual(saved_path, (host_root / PROFILE.name / 'preferences.json').resolve())
        self.assertEqual(saved_path.stat().st_mode & 0o777, 0o600)
        loaded = common.load_host_preferences(env=env)
        self.assertEqual(loaded['schema_version'], 1)
        self.assertEqual(loaded['wrapper'], PROFILE.name)
        self.assertEqual(loaded['state_mode'], 'shared')
        self.assertTrue(loaded['worktree'])
        self.assertEqual(loaded['memory_limit'], '8g')
        self.assertNotIn('installation', loaded)
        self.assertNotIn('image_id', loaded)
        # Isolated mode saves state_mode='isolated'.
        common.save_host_preferences(self.value | {'state_dir': str(host_root / PROFILE.name / 'state'), 'config_dir': ''}, env=env)
        self.assertEqual(common.load_host_preferences(env=env)['state_mode'], 'isolated')
        # Group-readable file is rejected on POSIX.
        saved_path.chmod(0o640)
        with self.assertRaises(common.SetupError):
            common.load_host_preferences(env=env)
        # Same readable file admitted when on host-verified drvfs.
        with patch.object(common, 'mount_fstype',
                          side_effect=lambda p, **_: 'drvfs' if common.same_or_inside(p, host_root) else 'ext4'):
            self.assertEqual(common.load_host_preferences(env=env | {'WRAPPER_HOST_SANDBOX_DRVFS': '1'})['state_mode'], 'isolated')
        saved_path.chmod(0o600)
        # Unknown field, wrong schema_version, wrapper mismatch, and symlink are rejected.
        for bad in (
            loaded | {'secret': 'nope'},
            loaded | {'schema_version': 99},
            loaded | {'wrapper': 'other-wrapper'},
            loaded | {'state_mode': 'invalid'},
        ):
            saved_path.write_text(json.dumps(bad) + '\n')
            with self.assertRaises(common.SetupError):
                common.load_host_preferences(env=env)
        other = self.base / 'elsewhere.json'
        other.write_text(json.dumps(loaded) + '\n')
        other.chmod(0o600)
        saved_path.unlink()
        saved_path.symlink_to(other)
        with self.assertRaises(common.SetupError):
            common.load_host_preferences(env=env)

    def test_setup_questionnaire_host_defaults_and_fresh_vm_seeding_from_preferences_json(self):
        host_root = self.base / 'host-setup-seed'
        host_root.mkdir(mode=0o700)
        # Put a marker file in legacy guest ~/.config to prove setup never copies/imports it.
        legacy_cfg = self.home / CONFIG_HOME
        legacy_cfg.mkdir(parents=True, mode=0o700)
        (legacy_cfg / 'legacy-secret.txt').write_text('guest-only')
        env = self.env | {'WRAPPER_HOST_SANDBOX_DIR': str(host_root), 'WRAPPER_HOST_CA_TRUST': '0'}
        # 1) Fresh basic setup without preferences.json defaults config_dir to <host_root>/<wrapper>/config.
        with patch.dict(os.environ, env, clear=True), \
                patch.object(setup, 'verified_endpoint', return_value='default'), \
                patch.object(setup, 'acknowledge_network', return_value=True), \
                patch.object(setup, 'ask', side_effect=lambda _label, default='', choices=None: default), \
                patch('builtins.print'):
            chosen, old = setup.questionnaire(advanced=False)
        self.assertIsNone(old)
        self.assertEqual(chosen['config_dir'], str(host_root / PROFILE.name / 'config'))
        self.assertEqual(chosen['state_dir'], '')
        self.assertFalse((host_root / PROFILE.name / 'config' / 'legacy-secret.txt').exists())
        # 2) Seed fresh VM from portable host preferences.json (isolated mode + worktree + lifetime + memory).
        common.save_host_preferences(
            self.value | {'state_dir': str(host_root / PROFILE.name / 'state'), 'config_dir': '',
                          'worktree': True, 'memory_limit': '8g', 'run_timeout': '3600'},
            env=env,
        )
        with patch.dict(os.environ, env, clear=True), \
                patch.object(setup, 'verified_endpoint', return_value='default'), \
                patch.object(setup, 'acknowledge_network', return_value=True), \
                patch.object(setup, 'ask', side_effect=lambda _label, default='', choices=None: default), \
                patch('builtins.print'):
            seeded_basic, old = setup.questionnaire(advanced=False)
        self.assertIsNone(old)
        self.assertEqual(seeded_basic['state_dir'], str(host_root / PROFILE.name / 'state'))
        self.assertEqual(seeded_basic['config_dir'], '')
        self.assertTrue(seeded_basic['worktree'])
        self.assertEqual(seeded_basic['run_timeout'], '3600')
        self.assertEqual(seeded_basic['memory_limit'], '6g')
        self.assertFalse((host_root / PROFILE.name / 'state').exists())
        # Advanced setup proposes saved memory_limit='8g' and isolated path from preferences.json.
        with patch.dict(os.environ, env, clear=True), \
                patch.object(setup, 'launch_service', return_value=True), \
                patch.object(setup, 'choose_network', side_effect=lambda default, _root: default), \
                patch.object(setup, 'ask', side_effect=lambda _label, default='', choices=None: default), \
                patch.object(setup, 'yes', side_effect=lambda _q, default=False: default), \
                patch('builtins.print'):
            seeded_adv, _ = setup.questionnaire(advanced=True)
        self.assertEqual(seeded_adv['state_dir'], str(host_root / PROFILE.name / 'state'))
        self.assertEqual(seeded_adv['memory_limit'], '8g')
        self.assertEqual(seeded_adv['run_timeout'], '3600')
        self.assertTrue(seeded_adv['worktree'])
        # 3) Malformed preferences.json fails early naming preferences.json.
        (host_root / PROFILE.name / 'preferences.json').write_text('{"schema_version": 999}\n')
        with patch.dict(os.environ, env, clear=True), \
                patch('builtins.print'), \
                self.assertRaisesRegex(common.SetupError, 'preferences.json'):
            setup.questionnaire(advanced=False)

    def test_offer_toolchain_restore_accept_decline_failure_and_noop(self):
        host_root = self.base / 'host-restore-prompt'
        recipes = host_root / 'shared' / 'toolchains'
        recipes.mkdir(mode=0o700, parents=True)
        _, release = self.release()
        env = self.env | {'WRAPPER_HOST_SANDBOX_DIR': str(host_root)}
        # 1) No saved recipes -> no prompt.
        with patch.dict(os.environ, env, clear=True), \
                patch.object(setup, 'yes', side_effect=AssertionError('unexpected prompt')), \
                patch.object(setup, 'run_toolchain_restore', side_effect=AssertionError('unexpected restore')):
            setup.offer_toolchain_restore(self.value, release)
        # Save one recipe on host.
        recipe_file = recipes / 'go.json'
        recipe_file.write_text(json.dumps({
            'schema': 2, 'name': 'go', 'version': '1.23',
            'sources': [{'url': 'https://example.test/go.tar.gz', 'sha256': 'a' * 64}],
            'check': ['go', 'version'], 'default': True,
        }) + '\n')
        recipe_file.chmod(0o600)
        # 2) Operator accepts -> runs restore via activated release.
        with patch.dict(os.environ, env, clear=True), \
                patch.object(setup, 'yes', return_value=True) as ask, \
                patch.object(setup, 'run_toolchain_restore', return_value=subprocess.CompletedProcess([], 0)) as restore, \
                patch('builtins.print') as printed:
            setup.offer_toolchain_restore(self.value, release)
        ask.assert_called_once()
        restore.assert_called_once()
        self.assertTrue(any('go' in ' '.join(map(str, c.args)) for c in printed.call_args_list))
        # 3) Operator declines on Windows entry -> prints <name>.ps1 --hull-toolchain restore and does not run restore.
        with patch.dict(os.environ, env | {'WRAPPER_WINDOWS_SETUP': '1'}, clear=True), \
                patch.object(setup, 'yes', return_value=False), \
                patch.object(setup, 'run_toolchain_restore', side_effect=AssertionError('unexpected restore')), \
                patch('builtins.print') as printed:
            setup.offer_toolchain_restore(self.value, release)
        output = '\n'.join(' '.join(map(str, c.args)) for c in printed.call_args_list)
        self.assertIn(PROFILE.name + '.ps1 --hull-toolchain restore', output)
        # 4) Failure or KeyboardInterrupt during restore never raises or rolls back setup.
        for outcome in (subprocess.CompletedProcess([], 1), KeyboardInterrupt()):
            with self.subTest(outcome=type(outcome).__name__), \
                    patch.dict(os.environ, env, clear=True), \
                    patch.object(setup, 'yes', return_value=True), \
                    patch.object(setup, 'run_toolchain_restore', side_effect=[outcome]), \
                    patch('builtins.print') as printed:
                setup.offer_toolchain_restore(self.value, release)
            output = '\n'.join(' '.join(map(str, c.args)) for c in printed.call_args_list)
            self.assertIn('--hull-toolchain restore', output)
        # 5) Already installed in guest library -> no prompt.
        lib = self.home / '.local/share/hull-toolchains'
        (lib / 'go').mkdir(mode=0o700, parents=True)
        (lib / 'go' / 'toolchain.json').write_text(json.dumps({'name': 'go', 'version': '1.23'}))
        with patch.dict(os.environ, env, clear=True), \
                patch.object(setup, 'yes', side_effect=AssertionError('unexpected prompt')):
            setup.offer_toolchain_restore(self.value, release)


SHELL_HARNESS = r'''
import builtins, importlib.util, json, os, sys
from pathlib import Path
root = Path(sys.argv[1])
sys.path.insert(0, str(root / 'setup'))
import common
spec = importlib.util.spec_from_file_location('sandbox_setup', root / 'setup/setup.py')
setup = importlib.util.module_from_spec(spec)
spec.loader.exec_module(setup)
request = json.loads(sys.argv[2])
result = {}
value = common.defaults(Path(request['installation']))
result['defaults'] = value
result['modes'] = list(setup.NETWORK_MODES)
errors = {}
for name, change in request['invalid'].items():
    try:
        common.validate(value | change)
    except common.SetupError as error:
        errors[name] = str(error)
result['errors'] = errors
env = common.runtime_environment(value | {'network': 'unrestricted'}, root, overrides=False)
result['env'] = sorted(k for k in env if k.startswith(common.PROFILE.env_prefix + '_') or k.startswith('FIXTURE'))
answers = iter(request['answers'])
prompts = []
def ask(prompt):
    prompts.append(prompt)
    return next(answers)
builtins.input = ask
setup.SOURCE = root
printed = []
builtins.print = lambda *args, **kwargs: printed.append(' '.join(map(str, args)))
chosen, old = setup.questionnaire()
result['prompts'] = prompts
result['chosen'] = chosen
result['printed'] = printed
result['auth_status'] = setup.authenticate(chosen | {'network': 'unrestricted'}, root)
sys.stdout = sys.__stdout__
sys.__stdout__.write(json.dumps(result))
'''


class ProfileWithoutMethodsSetupTests(unittest.TestCase):
    """Setup for a profile without authentication methods or permission bypass."""
    def setUp(self):
        self.root = fixture_root(SHELL_FIXTURE)
        self.addCleanup(shutil.rmtree, self.root, True)
        self.home = self.root / 'home'
        self.home.mkdir(mode=0o700)

    def run_harness(self, answers):
        request = {'installation': str(self.root / 'installed'), 'answers': answers,
                   'invalid': {'provider': {'network': 'provider'}, 'yolo': {'yolo': True},
                               'method': {'network': 'unrestricted', 'auth': 'api'}}}
        tools = self.root / 'test-bin'
        tools.mkdir(exist_ok=True)
        install_fake_systemctl(tools)
        result = subprocess.run([sys.executable, '-I', '-c', SHELL_HARNESS, str(self.root), json.dumps(request)],
                                env={'PATH': str(tools) + ':' + os.environ['PATH'], 'HOME': str(self.home)},
                                capture_output=True, text=True, timeout=60)
        self.assertEqual(result.returncode, 0, result.stderr)
        return json.loads(result.stdout)

    def test_offline_default_without_authentication_or_bypass_questions(self):
        # installation, network (refused provider, then default), state, config dir, worktree,
        # four budgets, CA trust, command, endpoint
        # A provider answer is refused and asked again.
        answers = [str(self.root / 'installed'), 'provider', '', 'shared', '', 'no', '', '', '', '', 'no',
                   str(self.root / 'bin/command'), 'default']
        result = self.run_harness(answers)
        self.assertEqual(result['modes'], ['offline', 'mirror', 'unrestricted'])
        self.assertEqual((result['defaults']['network'], result['defaults']['auth']), ('offline', 'none'))
        self.assertEqual(result['chosen']['network'], 'offline')
        self.assertEqual(result['chosen']['auth'], 'none')
        self.assertIs(result['chosen']['yolo'], False)
        prompts = '\n'.join(result['prompts'])
        self.assertEqual(prompts.count('Network mode [offline]'), 2)
        self.assertIn('Choose one of: offline, mirror, unrestricted', result['printed'])
        for absent in ('Authentication method', 'permission bypass', 'Acknowledge', 'provider/'):
            self.assertNotIn(absent, prompts)
        self.assertTrue(any('provider mode is unavailable' in line for line in result['printed']))
        self.assertEqual(result['auth_status'], 'not applicable')

    def test_preferences_and_launch_environment(self):
        answers = [str(self.root / 'installed'), 'unrestricted', 'shared', '', 'no', 'no', '', '', '', '', 'no',
                   str(self.root / 'bin/command'), 'local']
        result = self.run_harness(answers)
        self.assertEqual(result['chosen']['network'], 'unrestricted')
        self.assertEqual(result['chosen']['auth'], 'none')
        self.assertEqual(set(result['errors']), {'provider', 'yolo', 'method'})
        for suffix in ('NETWORK_PROFILE', 'NETWORK_POLICY', 'NETWORK_RUNTIME_DIR', 'EGRESS_IMAGE', 'YOLO'):
            self.assertNotIn('FIXTURE_SHELL_' + suffix, result['env'])
        self.assertIn('FIXTURE_SHELL_NETWORK', result['env'])

    def test_removed_auth_method_migrates_for_setup_but_stays_strict_on_launch(self):
        # Saved provider preferences referencing a removed auth method fail on launch
        # (migrate=False) and reset to a valid profile default during setup (migrate=True).
        prefs = common.defaults(self.root / 'installed')
        prefs['auth'] = 'removed-legacy-auth'
        prefs['network'] = 'provider'
        prefs['endpoint'] = 'default'
        prefs['proxy_image'] = '0' * 64
        path = self.root / 'obsolete-setup.json'
        path.write_text(json.dumps(prefs))
        path.chmod(0o600)
        with self.assertRaisesRegex(common.SetupError, 'Invalid network/authentication choice'):
            common.load(path, migrate=False)
        migrated = common.load(path, migrate=True)
        self.assertEqual(migrated['auth'], next(iter(common.PROFILE.auth)))
        self.assertEqual(migrated['network'], 'provider')

        # In offline mode, a removed auth method resets to 'none'.
        prefs['network'] = 'offline'
        prefs['proxy_image'] = ''
        path.write_text(json.dumps(prefs))
        migrated_offline = common.load(path, migrate=True)
        self.assertEqual(migrated_offline['auth'], 'none')
        self.assertEqual(migrated_offline['network'], 'offline')

    def test_shell_profile_offline_supplies_saved_runtime_dir_for_cache_and_netlog_only(self):
        # Without auth methods, offline/unrestricted runtime_environment() omits NETWORK_RUNTIME_DIR,
        # so setup/launch.py must inject saved runtime_dir for --hull-cache and --hull-netlog only.
        inst = self.root / 'shell-inst'
        release = inst / 'releases' / 'r1'
        (inst / 'releases').mkdir(mode=0o700, parents=True)
        shutil.copytree(self.root / 'setup', release / 'setup')
        shutil.copytree(self.root / 'network', release / 'network')
        shutil.copytree(self.root / 'launcher', release / 'launcher')
        shutil.copytree(self.root / 'agent', release / 'agent')
        wrapper_path = release / 'fixture-shell.sh'
        wrapper_path.write_text('#!/bin/bash\nprintf "ARGS=%s RT=%s\\n" "$*" "${FIXTURE_SHELL_NETWORK_RUNTIME_DIR:-}"\n')
        wrapper_path.chmod(0o700)
        saved_rt = str(self.root / 'saved-shell-rt')
        prefs = {
            'schema_version': common.SCHEMA_VERSION,
            'installation': str(inst),
            'command': str(self.root / 'bin' / 'fixture-shell'),
            'network': 'offline',
            'auth': 'none',
            'state_dir': '',
            'config_dir': '',
            'runtime_dir': saved_rt,
            'endpoint': 'unix:///run/user/1000/podman/podman.sock',
            'yolo': False,
            'worktree': True,
            'trust_ca': False,
            'ca_bundle': '',
            'image': 'localhost/fixture-shell:latest',
            'image_id': '',
            'proxy_image': '',
            'toolchain_image': '',
            'guard_sources_sha256': '',
            'engine_image': '',
            'engine_sources_sha256': '',
            'engine_seccomp_sha256': '',
            'memory_limit': '6g',
            'cpu_limit': '4',
            'pids_limit': '1024',
            'run_timeout': '0',
        }
        (release / 'setup.json').write_text(json.dumps(prefs))
        (release / 'setup.json').chmod(0o600)
        (inst / 'current').symlink_to(release)
        cmd = self.root / 'bin' / 'fixture-shell'
        cmd.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
        cmd.write_text('#!/bin/sh\nexit 0\n')
        cmd.chmod(0o700)
        project = self.root / 'projects' / 'p'
        project.mkdir(parents=True)
        env_clean = {'PATH': os.environ['PATH'], 'HOME': str(self.home)}
        for args, expected in (
            (['--hull-cache', 'list'], f'ARGS=--hull-cache list RT={saved_rt}'),
            (['--hull-netlog'], f'ARGS=--hull-netlog RT={saved_rt}'),
            (['--hull-toolchain', 'list'], 'ARGS=--hull-toolchain list RT='),
            (['--version'], 'ARGS=--hull-git-worktree --version RT='),
        ):
            with self.subTest(args=args):
                res = subprocess.run(
                    [sys.executable, '-I', str(release / 'setup/launch.py'), '--managed-launcher', str(cmd), *args],
                    cwd=project, env=env_clean, capture_output=True, text=True, timeout=10,
                )
                self.assertEqual(res.returncode, 0, res.stderr)
                self.assertEqual(res.stdout.strip(), expected)


if __name__ == '__main__':
    unittest.main()
