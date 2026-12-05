"""Per-agent setup checks through this checkout's own wrapper.

These tests launch the wrapper or its managed launcher, so they use the
checkout's real profile and variable names. Wrappers differ in how they admit a
missing network mode (this wrapper defaults to provider and needs the saved
provider settings), so this file is per-agent and not part of the shared set;
module-level setup checks live in the shared tests/test_setup.py.
"""
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parent))
from sandbox_profile import REAL_PROFILE as PROFILE, REAL_ROOT as ROOT, REAL_WRAPPER as WRAPPER, \
    real_env as name, test_setting
from test_setup import FAKE_PODMAN_TEMPLATE, install_fake_systemctl, pty_run

COMMAND = PROFILE.name
CONFIG_HOME = PROFILE.config_home
PROVIDER_METHOD = next(iter(PROFILE.auth), 'none')
FAKE_PODMAN = FAKE_PODMAN_TEMPLATE.replace('@MAINTENANCE@', name('MAINTENANCE'))
# The checkout's own setup modules run in a separate process: this test process
# has already imported the shared modules of the fixture profile.
HARNESS = r'''
import importlib.util, json, sys
from pathlib import Path
root = Path(sys.argv[1])
sys.path.insert(0, str(root / 'setup'))
import common
spec = importlib.util.spec_from_file_location('sandbox_setup', root / 'setup/setup.py')
setup = importlib.util.module_from_spec(spec)
spec.loader.exec_module(setup)
request = json.loads(sys.argv[2])
if request['op'] == 'defaults':
    print(json.dumps(common.defaults(Path(request['installation']))))
elif request['op'] == 'basic':
    # Keep the questionnaire and release transaction while stubbing engine work.
    setup.verify_socket = lambda *args: None
    setup.verify_engine = lambda *args: None
    setup.reverify_toolchains = lambda *args: None
    if 'source' in request:
        setup.SOURCE = Path(request['source'])
    if 'ca_bundle' in request:
        setup.system_ca_bundle = lambda: request['ca_bundle']
    def prepare(value, previous, release, env, images, refresh, *args, **kwargs):
        assert refresh and images['runtime']
        if request.get('fail_refresh'):
            assert previous
            print('Injected refresh failure after selecting a candidate')
            raise SystemExit(19)
        value['proxy_image'] = 'a' * 64
    def smoke(value, release, selinux):
        assert common.load(release / 'setup.json') == value
        if request.get('fail_smoke'):
            raise setup.SetupError('synthetic candidate smoke failure')
    setup.prepare_artifacts = prepare
    setup.smoke = smoke
    setup.main(advanced=False)
else:
    value = request['value']
    install = Path(value['installation'])
    (install / 'releases').mkdir(mode=0o700, parents=True, exist_ok=True)
    release = install / 'releases' / request['name']
    release.mkdir(mode=0o700)
    setup.copy_inputs(release)
    common.save(release / 'setup.json', value)
    setup.activate(install, release, Path(value['command']))
    print(json.dumps(str(release)))
'''


class SetupWrapperTests(unittest.TestCase):
    def setUp(self):
        parent = test_setting('TEST_TMPDIR') or test_setting('TEST_STATE_ROOT')
        if not parent:
            parent = '/home/node' if Path('/home/node').is_dir() else str(Path.home())
        self.tmp = tempfile.TemporaryDirectory(prefix='sandbox-setup-wrapper-', dir=parent)
        self.addCleanup(self.tmp.cleanup)
        self.base = Path(self.tmp.name)
        self.home = self.base / 'home'
        self.home.mkdir(mode=0o700)
        self.workspace = self.base / 'workspace with spaces'
        self.workspace.mkdir()
        self.bin = self.base / 'bin'
        self.bin.mkdir()
        self.log = self.base / 'calls.jsonl'
        runtime = self.base / 'runtime'
        runtime.mkdir(mode=0o700)
        self.env = {'PATH': str(self.bin) + ':' + os.environ['PATH'], 'HOME': str(self.home),
                    'SETUP_TEST_LOG': str(self.log), 'XDG_RUNTIME_DIR': str(runtime)}
        fake = self.bin / 'podman'
        fake.write_text(FAKE_PODMAN)
        fake.chmod(0o700)
        install_fake_systemctl(self.bin)
        self.value = self.harness(op='defaults', installation=str(self.base / 'installed'))
        self.value.update(network='unrestricted', auth=PROVIDER_METHOD, endpoint='local',
                          command=str(self.bin / COMMAND))

    def harness(self, **request):
        result = subprocess.run([sys.executable, '-I', '-c', HARNESS, str(ROOT), json.dumps(request)],
                                env=self.env, capture_output=True, text=True, timeout=60)
        self.assertEqual(result.returncode, 0, result.stderr)
        return json.loads(result.stdout)

    def calls(self):
        return [json.loads(line) for line in self.log.read_text().splitlines()] if self.log.exists() else []

    def release(self, name='first'):
        """Install and activate a release of this checkout with the current preferences."""
        return Path(self.harness(op='release', name=name, value=self.value))

    def answers(self, **changes):
        value = self.value | changes
        result = [('Protected native installation directory', value['installation']),
                  ('Network mode', value['network'])]
        if value['network'] == 'provider':
            result += [('Acknowledge that allowed provider hosts', 'yes')]
        elif value['network'] == 'mirror':
            result += [('Acknowledge that approved mirror upstreams', 'yes')]
        if value['network'] not in ('offline', 'mirror') and PROFILE.auth:
            result += [('Authentication method', value['auth'])]
        result += [('State mode', 'isolated'), ('Private isolated state directory', str(self.base / 'state'))]
        if PROFILE.approval_bypass_env:
            result += [('Enable ' + PROFILE.display_name + ' permission bypass', 'no')]
        result += [('Use parent-directory worktree scope', 'no'), ('Agent memory limit', ''),
                   ('Agent CPU limit', ''), ('Agent process limit', ''), ('Session lifetime in seconds', ''),
                   ('Trust a host CA bundle', 'no'),
                   ('Managed launch command path', value['command']), ('Podman launch endpoint', value['endpoint'])]
        if value['network'] in ('provider', 'mirror'):
            result += [('Private native egress runtime directory', str(self.base / 'egress'))]
        return result

    BASIC_QUESTIONS = [('Agent memory limit', ''), ('Agent CPU limit', ''),
                       ('Agent process limit', ''), ('Trust a host CA bundle', '')]
    PROVIDER_QUESTION = 'Provider (' + ', '.join(PROFILE.auth) + ')'
    PROVIDER_NOTICE = 'Acknowledge that allowed provider hosts'

    def test_setup_entry_rejects_pipes_and_mixed_arguments_but_help_is_independent(self):
        for args in (['--container-setup'], ['--container-setup', '--version'],
                     ['--container-shell', '--container-setup']):
            result = subprocess.run(['bash', str(WRAPPER), *args],
                                    env=self.env, capture_output=True, text=True, cwd=self.workspace)
            self.assertNotEqual(result.returncode, 0)
        for args in (['--container-setup', '--container-help'], ['--container-help', '--container-setup']):
            result = subprocess.run(['bash', str(WRAPPER), *args], env=self.env | {
                name('NETWORK'): 'invalid'}, capture_output=True, text=True)
            self.assertEqual(result.returncode, 0)
            self.assertIn('--container-setup', result.stdout)
        self.assertFalse(self.calls())
        self.assertEqual(list(self.home.iterdir()), [])

    def test_missing_mode_keeps_help_setup_and_fixed_qualification_dispatch(self):
        cases = (
            (['--container-setup'], 'requires an interactive terminal'),
            (['--container-setup', '--version'], 'must be used alone'),
            (['--container-qualify'], 'qualification requires an explicit same-host Unix endpoint'),
            (['--container-qualify', 'application'], 'must be used alone'),
            (['--container-qualify-probe', 'application'], 'must be used alone'),
            (['--container-qualify-probe'], 'setup required:'),
        )
        for mode in (None, ''):
            env = self.env.copy()
            if mode is not None:
                env[name('NETWORK')] = mode
            for args, message in cases:
                with self.subTest(mode=mode, args=args):
                    result = subprocess.run(['/bin/bash', str(WRAPPER), *args],
                                            cwd=self.workspace, env=env, text=True,
                                            capture_output=True, timeout=10)
                    self.assertNotEqual(result.returncode, 0)
                    self.assertIn(message, result.stderr)
                    self.assertEqual(result.stdout, '')
                    if args != ['--container-qualify-probe']:
                        self.assertNotIn('setup required:', result.stderr)
            result = subprocess.run(['/bin/bash', str(WRAPPER),
                                     '--container-setup', '--container-qualify', '--container-help'],
                                    cwd=self.workspace, env=env | {PROFILE.approval_bypass_env: 'invalid'},
                                    text=True, capture_output=True, timeout=5)
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertIn('Container options:', result.stdout)
            code, output = pty_run(['/bin/bash', str(WRAPPER)],
                                   env, self.workspace, [])
            self.assertEqual(code, 1, output)
            self.assertIn('setup required:', output)
        self.assertFalse(self.calls())
        self.assertEqual(list(self.home.iterdir()), [])

    def test_podman_machine_basic_setup_restores_opencode_zen_preferences_and_keeps_them_on_failed_smoke(self):
        installation = self.home / '.local/lib' / PROFILE.name
        project = self.workspace / 'worktree'
        project.mkdir()
        host_root = self.base / 'sandboxes'
        wrapper_data = host_root / PROFILE.name
        host_root.mkdir(mode=0o700)
        wrapper_data.mkdir(mode=0o700)
        preferences = wrapper_data / 'preferences.json'
        preferences.write_text(json.dumps({
            'schema_version': 1, 'wrapper': PROFILE.name, 'network': 'provider', 'auth': 'opencode-zen',
            'state_mode': 'isolated', 'yolo': False, 'worktree': True, 'trust_ca': False,
            'memory_limit': '8g', 'cpu_limit': '3', 'pids_limit': '1024', 'run_timeout': '30',
        }))
        preferences.chmod(0o600)
        bundle = self.base / 'guest-ca.crt'
        bundle.write_text('synthetic guest CA bundle')
        env = self.env | {'WRAPPER_HOST_SANDBOX_DIR': str(host_root), 'WRAPPER_HOST_CA_TRUST': '1'}
        questions = self.BASIC_QUESTIONS[:-1]
        command = [sys.executable, '-I', '-c', HARNESS, str(ROOT)]
        request = {'op': 'basic', 'ca_bundle': str(bundle)}

        code, output = pty_run(command + [json.dumps(request)], env, project,
                               [(self.PROVIDER_QUESTION + ' [opencode-zen]', ''),
                                (self.PROVIDER_NOTICE, 'yes'), *questions])
        self.assertEqual(code, 0, output)
        for line in ('Loaded portable wrapper preferences', 'protected profile: opencode-zen',
                     'Host CA trust (from Podman Machine setup): enabled.',
                     'enforced agent budgets: cpu, memory, pids', 'Sandbox: ready'):
            self.assertIn(line, output)
        for prompt in ('Authentication method', 'Trust a host CA bundle?', 'CA bundle file'):
            self.assertNotIn(prompt, output)
        current = (installation / 'current').resolve(strict=True)
        setup_json = current / 'setup.json'
        settings = setup_json.read_bytes()
        value = json.loads(settings)
        self.assertEqual((value['network'], value['auth']), ('provider', 'opencode-zen'))
        self.assertEqual(value['state_dir'], str(wrapper_data / 'state'))
        self.assertTrue(value['worktree'])
        self.assertTrue(value['yolo'])
        self.assertEqual(value['run_timeout'], '30')
        self.assertEqual((value['memory_limit'], value['cpu_limit'], value['pids_limit']), ('6g', '4', '1024'))
        self.assertEqual((value['trust_ca'], value['ca_bundle']), (True, str(bundle)))
        saved = preferences.read_bytes()
        self.assertEqual(json.loads(saved)['auth'], 'opencode-zen')
        self.assertNotIn('ca_bundle', json.loads(saved))
        releases = set(current.parent.iterdir())
        record = installation / 'network-acknowledgements.json'
        self.assertEqual(json.loads(record.read_text()), ['provider'])

        changed_budgets = [(self.PROVIDER_QUESTION + ' [opencode-zen]', 'openai'),
                           ('Agent memory limit', '7g'), ('Agent CPU limit', '1'), ('Agent process limit', '256')]
        code, output = pty_run(command + [json.dumps(request | {'fail_smoke': True})],
                               env, project, changed_budgets)
        self.assertEqual(code, 1, output)
        for line in ('protected profile: openai-api', 'memory_limit: 7g', 'cpu_limit: 1', 'pids_limit: 256', 'synthetic candidate smoke failure'):
            self.assertIn(line, output)
        self.assertNotIn(self.PROVIDER_NOTICE, output)
        self.assertEqual((installation / 'current').resolve(strict=True), current)
        self.assertEqual(set(current.parent.iterdir()), releases)
        self.assertEqual(setup_json.read_bytes(), settings)
        self.assertEqual(preferences.read_bytes(), saved)

    def test_basic_provider_selection_requires_a_first_choice(self):
        command = [sys.executable, '-I', '-c', HARNESS, str(ROOT), json.dumps({'op': 'basic'})]
        methods = (
            ('anthropic', 'anthropic-api', 'ANTHROPIC_API_KEY'),
            ('openai', 'openai-api', 'OPENAI_API_KEY'),
            ('openrouter', 'openrouter-api', 'OPENROUTER_API_KEY'),
            ('opencode-zen', 'opencode-zen', 'OPENCODE_API_KEY'),
        )
        question = 'Provider (anthropic, openai, openrouter, opencode-zen) []'
        for method, policy, credential in methods:
            with self.subTest(method=method):
                home = self.base / method
                home.mkdir(mode=0o700)
                install = home / '.local/lib' / PROFILE.name
                code, output = pty_run(command, self.env | {'HOME': str(home)}, self.workspace,
                                       [(question, ''), (question, 'invalid-provider'), (question, method),
                                        (self.PROVIDER_NOTICE, 'yes'), *self.BASIC_QUESTIONS])
                self.assertEqual(code, 0, output)
                self.assertEqual(output.count('Choose one of:'), 2)
                self.assertIn('protected profile: ' + policy, output)
                self.assertIn('Authentication pending. Supply ' + credential, output)
                saved = json.loads((install / 'current/setup.json').read_text())
                self.assertEqual((saved['auth'], saved['memory_limit'], saved['cpu_limit'], saved['pids_limit']),
                                 (method, '6g', '4', '1024'))

    def test_pty_questionnaire_before_invalid_provider_runtime_and_missing_image(self):
        env = self.env | {name('NETWORK'): 'provider', 'SETUP_TEST_MISSING': '1',
                          'SETUP_TEST_ENGINE': 'true linux false'}
        answers = self.answers() + [('Refresh prepared images', 'no'), ('Apply this installation', 'no')]
        code, output = pty_run(['bash', str(WRAPPER), '--container-advanced-setup'], env,
                               self.workspace, answers)
        self.assertEqual(code, 1, output)
        self.assertIn('prepare/build missing image', output)
        self.assertIn('cancelled before', output)
        self.assertFalse(Path(self.value['installation']).exists())
        self.assertFalse(any(c['args'][0] in ('build', 'pull', 'tag') for c in self.calls()))

    def test_setup_plan_names_unenforced_budgets_without_a_question(self):
        rlimit = ('agent process budget enforced through the process rlimit (1024 tasks of the session user, '
                  'threads included): cgroup controller pids is not delegated')
        for controllers, kernel, notices in (
                ('[memory pids]', None, ['agent CPU budget not enforced: cgroup controller cpu']),
                ('[cpu pids]', None, ['agent memory budget not enforced: cgroup controller memory']),
                ('[cpu memory]', None, [rlimit]),
                ('[cpu memory]', '5.10.0-28-amd64', ['agent process budget not enforced: cgroup controller pids',
                                                     'kernel 5.10.0-28-amd64 counts the process rlimit per user']),
                ('[cpu memory pids]', None, []),
                ('[cpuset cpu io memory hugetlb pids rdma]', 'cgroupfs',
                 ['enforced agent budgets: none',
                  'agent memory budget not enforced: the rootless engine uses the cgroupfs cgroup manager',
                  'agent CPU budget not enforced: the rootless engine uses the cgroupfs cgroup manager',
                  'agent process budget enforced through the process rlimit (1024 tasks of the session user, '
                  'threads included): the rootless engine uses the cgroupfs cgroup manager'])):
            with self.subTest(controllers=controllers, kernel=kernel):
                env = self.env | {name('NETWORK'): 'provider', 'SETUP_TEST_MISSING': '1',
                                  'SETUP_TEST_ENGINE': 'true linux false', 'SETUP_TEST_CONTROLLERS': controllers}
                if kernel == 'cgroupfs':
                    env['SETUP_TEST_CGROUP_MANAGER'] = kernel
                elif kernel:
                    env['SETUP_TEST_KERNEL'] = kernel
                answers = self.answers() + [('Refresh prepared images', 'no'), ('Apply this installation', 'no')]
                code, output = pty_run(['bash', str(WRAPPER), '--container-advanced-setup'], env,
                                       self.workspace, answers)
                self.assertEqual(code, 1, output)
                if kernel != 'cgroupfs':
                    self.assertIn('enforced agent budgets: ' + ', '.join(controllers[1:-1].split()), output)
                for notice in notices:
                    self.assertIn(notice, output)
                if not notices:
                    self.assertNotIn('budget not enforced', output)
                    self.assertNotIn('process rlimit', output)
                # This questionnaire selects unrestricted mode, which has no proxy.
                self.assertNotIn('proxy memory budget', output)
                self.assertNotIn('proxy process budget', output)
                self.assertIn('cancelled before', output)

    def test_setup_without_a_launch_service_offers_only_unrestricted_networking(self):
        # As in a Podman machine distribution: no socket and a failing user manager.
        (self.bin / 'systemctl').write_text('#!/bin/sh\nexit 1\n')
        runtime = str(self.base / 'wslg-runtime-dir')
        env = self.env | {'XDG_RUNTIME_DIR': runtime, 'SETUP_TEST_MISSING': '1'}
        answers = [('Protected native installation directory', self.value['installation']),
                   ('Continue with unrestricted networking', 'yes')]
        if PROFILE.auth:
            answers += [('Authentication method', PROVIDER_METHOD)]
        answers += [('State mode', 'isolated'), ('Private isolated state directory', str(self.base / 'state'))]
        if PROFILE.approval_bypass_env:
            answers += [('Enable ' + PROFILE.display_name + ' permission bypass', 'no')]
        answers += [('Use parent-directory worktree scope', 'no'), ('Agent memory limit', ''),
                    ('Agent CPU limit', ''), ('Agent process limit', ''), ('Session lifetime in seconds', ''),
                    ('Trust a host CA bundle', 'no'), ('Managed launch command path', self.value['command']),
                    ('Refresh prepared images', 'no'), ('Apply this installation', 'no')]
        code, output = pty_run(['bash', str(WRAPPER), '--container-advanced-setup'], env, self.workspace, answers)
        self.assertEqual(code, 1, output)
        for text in ('No same-host Podman launch service answers', 'network: unrestricted', 'endpoint: local',
                     'cancelled before'):
            self.assertIn(text, output)
        for text in ('Network mode [', 'Delegate the host Podman API', 'Podman launch endpoint', runtime):
            self.assertNotIn(text, output)
        self.assertFalse(Path(self.value['installation']).exists())
        # Declining ends setup before any engine query or installation change.
        self.log.unlink(missing_ok=True)
        code, output = pty_run(['bash', str(WRAPPER), '--container-advanced-setup'], env, self.workspace,
                               answers[:1] + [('Continue with unrestricted networking', 'no')])
        self.assertEqual(code, 1, output)
        self.assertIn('Unrestricted networking not confirmed', output)
        self.assertIn('CONTAINER_HOST', output)
        self.assertFalse(self.calls())
        self.assertFalse(Path(self.value['installation']).exists())

    def test_questionnaire_cancellation_has_no_mutation(self):
        code, output = pty_run(['bash', str(WRAPPER), '--container-advanced-setup'],
                               self.env, self.workspace, [('Protected native installation directory', None)])
        self.assertEqual(code, 130, output)
        self.assertFalse(self.calls())
        self.assertEqual(list(self.home.iterdir()), [])

    def test_managed_real_wrapper_admits_saved_modes_and_preserves_network_overrides(self):
        release = self.release()
        initial = json.loads((release / 'setup.json').read_text())
        self.assertEqual(initial['schema_version'], 3)
        self.assertNotIn('podman', initial)
        self.assertNotIn('delegation_socket', initial)
        self.assertIn('engine_image', initial)
        command = Path(self.value['command'])
        # Only the presence of the guard manifest is checked before the engine;
        # the shared helper validates the installation later.
        (release / 'network/bin').mkdir(mode=0o700, exist_ok=True)
        (release / 'network/bin/guard.sha256').write_text('c' * 64 + '\n')
        for mode in ('offline', 'mirror', 'provider', 'unrestricted'):
            saved = self.value | {'network': mode, 'auth': 'none' if mode in ('offline', 'mirror') else PROVIDER_METHOD,
                                 'endpoint': 'default' if mode != 'unrestricted' else 'local',
                                 'state_dir': str(self.base / 'state'),
                                 'runtime_dir': str(self.base / 'egress'),
                                 'proxy_image': 'sha256:' + 'b' * 64}
            (release / 'setup.json').write_text(json.dumps(saved))
            for override in (None, '', 'unrestricted', 'invalid'):
                with self.subTest(saved_mode=mode, override=override):
                    self.log.unlink(missing_ok=True)
                    env = self.env | {'SETUP_TEST_FAIL': 'query'}
                    if override is not None:
                        env[name('NETWORK')] = override
                    result = subprocess.run([str(command), '--version'], cwd=self.workspace,
                                            env=env, capture_output=True, text=True, timeout=10)
                    self.assertEqual(result.returncode, 1, result.stderr)
                    self.assertEqual(result.stdout, '')
                    # The empty override selects the provider default, never the saved mode;
                    # saved offline and mirror modes have no provider settings, so that needs setup.
                    if override == '' and mode in ('offline', 'mirror'):
                        self.assertIn('setup required: provider sessions', result.stderr)
                        self.assertFalse(self.calls())
                    elif override == 'invalid':
                        self.assertIn('must be offline, mirror, provider, or unrestricted', result.stderr)
                        self.assertFalse(self.calls())
                    else:
                        # Deliberately fail the first engine query: reaching it
                        # proves admission without faking restricted readiness.
                        self.assertIn('cannot query Podman', result.stderr)
                        self.assertEqual(len(self.calls()), 1)
                        self.assertEqual(self.calls()[0]['args'][0], 'info')
                        endpoint = self.calls()[0]['endpoint']
                        self.assertEqual(bool(endpoint), mode != 'unrestricted')
                    self.assertFalse((self.base / 'state').exists())
                    self.assertFalse((self.home / CONFIG_HOME).exists())
        # Without the guard manifest the provider default gives setup guidance.
        (release / 'network/bin/guard.sha256').unlink()
        self.log.unlink(missing_ok=True)
        result = subprocess.run([str(command), '--version'], cwd=self.workspace, env=self.env | {name('NETWORK'): ''},
                                capture_output=True, text=True, timeout=10)
        self.assertEqual(result.returncode, 1)
        self.assertIn('setup required: provider sessions need a protected installation', result.stderr)
        self.assertFalse(self.calls())

    def test_managed_help_bypasses_corrupt_json_python_and_podman(self):
        release = self.release()
        command = Path(self.value['command'])
        (release / 'setup.json').write_text('invalid preferences')
        help_bin = self.base / 'help-bin'
        help_bin.mkdir()
        (help_bin / 'cat').symlink_to(shutil.which('cat'))
        result = subprocess.run(['/bin/bash', str(command), '--container-setup', '--container-help'],
                                env={'PATH': str(help_bin), 'HOME': str(self.home)}, capture_output=True, text=True)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn('--container-setup', result.stdout)
        self.assertFalse(self.calls())

    def test_managed_rerun_reviews_saved_defaults_without_inheriting_launch_values(self):
        release = self.release()
        command = Path(self.value['command'])
        for mode in ('unrestricted', 'offline'):
            with self.subTest(mode=mode):
                saved = self.value | {'network': mode, 'auth': 'none' if mode == 'offline' else PROVIDER_METHOD,
                                      'endpoint': 'default' if mode == 'offline' else 'local'}
                (release / 'setup.json').write_text(json.dumps(saved))
                code, output = pty_run([str(command), '--container-advanced-setup'],
                                       self.env | {name('NETWORK'): 'invalid'}, self.workspace,
                                       [('Protected native installation directory', ''), ('Network mode', None)])
                self.assertEqual(code, 130, output)
                self.assertIn('Network mode [' + mode + ']', output)
        self.assertFalse(self.calls())


if __name__ == '__main__':
    unittest.main()
