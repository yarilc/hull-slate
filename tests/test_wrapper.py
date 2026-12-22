"""OpenCode-specific launcher checks: the real entry script with OpenCode's agent part.

The launcher behavior is tested once, for every wrapper, by the shared
tests/test_launcher.py against fixture agent parts. These cases cover what only
OpenCode's own profile and agent part show: the hooks (help, provider variable
sets, native variables, the system configuration opt-in, YOLO), the core's
read-only skills opt-in, the guest cache and scratch directories, the fixed XDG
bases and restricted switches, and the provider key that follows the selected
policy profile.
"""
import itertools
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
WRAPPER = ROOT / 'hull-slate.sh'
FAKE = (ROOT / 'tests/fake_podman.py').read_text()
sys.path.insert(0, str(ROOT / 'tests'))
from test_launcher import build_inputs_hash, synthetic_install  # noqa: E402

EXEC = '/usr/local/bin/opencode'
RELAY = ['/usr/bin/python3', '-I', '/opt/hull-egress/relay.py']
LABEL_HASH = build_inputs_hash(ROOT)
BYPASS = 'OPENCODE_CONFIG_CONTENT={"permissions":[{"action":"*","resource":"*","effect":"allow"}]}'
TRUE = ('1', 'true', 'TrUe', 'yes', 'YES')
FALSE = ('', '0', 'false', 'FaLsE', 'no', 'nO')
KEYS = ('ANTHROPIC_API_KEY', 'OPENAI_API_KEY', 'OPENROUTER_API_KEY', 'OPENCODE_API_KEY',
        'GROQ_API_KEY', 'XAI_API_KEY', 'DEEPSEEK_API_KEY')
SAMPLE_HOSTS = ('api.anthropic.com', 'api.openai.com', 'openrouter.ai', 'opencode.ai',
                'generativelanguage.googleapis.com', 'api.groq.com', 'api.x.ai', 'api.deepseek.com')
PROVIDERS = {
    'anthropic': ['ANTHROPIC_API_KEY'],
    'openai': ['OPENAI_API_KEY', 'OPENAI_BASE_URL'],
    'google': ['GOOGLE_API_KEY', 'GOOGLE_GENERATIVE_AI_API_KEY', 'GEMINI_API_KEY'],
    'xai': ['XAI_API_KEY'],
    'deepseek': ['DEEPSEEK_API_KEY'],
    'mistral': ['MISTRAL_API_KEY'],
    'cohere': ['COHERE_API_KEY'],
    'opencode': ['OPENCODE_API_KEY'],
    'openrouter': ['OPENROUTER_API_KEY'],
    'vercel': ['AI_GATEWAY_API_KEY'],
    'helicone': ['HELICONE_API_KEY'],
    'huggingface': ['HF_TOKEN'],
    'llmgateway': ['LLMGATEWAY_API_KEY'],
    'zenmux': ['ZENMUX_API_KEY'],
    'groq': ['GROQ_API_KEY'],
    'cerebras': ['CEREBRAS_API_KEY'],
    'fireworks': ['FIREWORKS_API_KEY'],
    'together': ['TOGETHER_API_KEY'],
    'deepinfra': ['DEEPINFRA_API_KEY'],
    'nvidia': ['NVIDIA_API_KEY'],
    'baseten': ['BASETEN_API_KEY'],
    'nebius': ['NEBIUS_API_KEY'],
    'modal': ['MODAL_PROXY_TOKEN'],
    'venice': ['VENICE_API_KEY'],
    'ollama-cloud': ['OLLAMA_API_KEY'],
    'moonshot': ['MOONSHOT_API_KEY'],
    'minimax': ['MINIMAX_API_KEY'],
    'zai': ['ZHIPU_API_KEY'],
    'scaleway': ['SCALEWAY_API_KEY'],
    'ovhcloud': ['OVHCLOUD_API_KEY'],
    'stackit': ['STACKIT_API_KEY'],
    'amazon-bedrock': ['AWS_ACCESS_KEY_ID', 'AWS_SECRET_ACCESS_KEY', 'AWS_SESSION_TOKEN', 'AWS_REGION',
                       'AWS_BEARER_TOKEN_BEDROCK'],
    'azure': ['AZURE_RESOURCE_NAME', 'AZURE_API_KEY'],
    'none': [],
}
ALL_PROVIDER_NAMES = sorted({name for names in PROVIDERS.values() for name in names} | {'GH_TOKEN', 'GITHUB_TOKEN'})
NATIVE = ('OPENCODE_CONFIG', 'OPENCODE_CONFIG_DIR', 'OPENCODE_CONFIG_CONTENT',
          'OPENCODE_CLI_CONFIG_CONTENT', 'OPENCODE_SERVER_PASSWORD')
SWITCHES = ('OPENCODE_DISABLE_AUTOUPDATE', 'OPENCODE_DISABLE_MODELS_FETCH', 'OPENCODE_DISABLE_FREE_MODELS')
RESTRICTED = ('OPENCODE_DISABLE_AUTOUPDATE=1', 'OPENCODE_DISABLE_MODELS_FETCH=1')
REMOVED_V1 = ('OPENCODE_PERMISSION', 'OPENCODE_SERVER_USERNAME', 'OPENCODE_DISABLE_DEFAULT_PLUGINS',
              'OPENCODE_DISABLE_LSP_DOWNLOAD', 'OPENCODE_DISABLE_SHARE')
XDG = ('XDG_CONFIG_HOME=/hull-home/.config', 'XDG_DATA_HOME=/hull-home/.local/share',
       'XDG_CACHE_HOME=/hull-home/.cache', 'XDG_STATE_HOME=/hull-home/.local/state')


class WrapperTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(prefix='opencode-agent-', dir=os.environ.get('HULL_TEST_TMPDIR'))
        self.addCleanup(self.tmp.cleanup)
        self.base = Path(self.tmp.name)
        self.bin = self.base / 'bin'
        self.bin.mkdir()
        podman = self.bin / 'podman'
        podman.write_text(FAKE)
        podman.chmod(0o755)
        self.project = self.base / 'parent with spaces' / 'my project'
        self.project.mkdir(parents=True)
        self.log = self.base / 'calls.jsonl'
        self.home = self.base / 'host-home'
        self.home.mkdir()
        self.library = self.home / '.local/share/hull-toolchains'
        # The shared launcher tests cover the session container engine; these
        # checks start without it (always-start-session-engine, design D8).
        self.env = {'PATH': str(self.bin) + ':' + os.environ['PATH'], 'HOME': str(self.home),
                    'HULL_SLATE_NETWORK': 'unrestricted', 'HULL_SLATE_MAINTENANCE': '1', 'HULL_SLATE_ENGINE': '0',
                    'FAKE_LABEL_HASH': LABEL_HASH, 'FAKE_LOG': str(self.log)}
        fstype = subprocess.run(['findmnt', '-n', '-o', 'FSTYPE', '-T', str(self.base)],
                                text=True, capture_output=True).stdout.strip()
        if fstype in ('virtiofs', 'drvfs', '9p', 'vboxsf', 'fuse.osxfs'):
            # The core keeps guest cache and scratch off host shares, as the reference's test_wrapper.py does.
            native_tmp = tempfile.TemporaryDirectory(prefix='hull-slate-native-')
            self.addCleanup(native_tmp.cleanup)
            native_base = Path(native_tmp.name)
            (native_base / 'cache').mkdir(mode=0o700)
            (native_base / 'state').mkdir(mode=0o700)
            self.env['XDG_CACHE_HOME'] = str(native_base / 'cache')
            self.env['XDG_STATE_HOME'] = str(native_base / 'state')

    def run_wrapper(self, *args, wrapper=WRAPPER, **env):
        self.log.unlink(missing_ok=True)
        return subprocess.run([str(wrapper), *args], cwd=self.project, env=self.env | env, input='input payload',
                              text=True, capture_output=True, timeout=30)

    def calls(self):
        return [json.loads(s) for s in self.log.read_text().splitlines()] if self.log.exists() else []

    def engine_calls(self):
        return [c for c in self.calls() if not c[0].endswith('.py')]

    def agent_create(self):
        return next(c for c in self.calls() if c[0] == 'create' and not any('.egress=' in a for a in c))

    @staticmethod
    def environment(create):
        return [create[i + 1] for i, arg in enumerate(create) if arg == '--env']

    @staticmethod
    def options(create, flag):
        return [create[i + 1] for i, arg in enumerate(create) if arg == flag]

    @staticmethod
    def stable(create):
        """The engine arguments without per-session values and without the bypass setting."""
        # Per-session guest scratch paths (the home, /hull-scratch and the log directory) differ between launches.
        out = [a for a in create if '.cid' not in a and '.session=' not in a and '/scratch/session.' not in a]
        while BYPASS in out:
            i = out.index(BYPASS)
            del out[i - 1:i + 1]
        return out

    def toolchain_index(self, entries):
        sys.path.insert(0, str(ROOT / 'setup'))
        import toolchains
        base = toolchains.base_reference(ROOT)
        self.library.mkdir(parents=True, mode=0o700, exist_ok=True)
        entry = {'version': '1', 'default': True, 'commands': ['tool'], 'requires': [], 'notes': [],
                 'check': ['tool'], 'source': {}, 'verified': {'base': base, 'date': '2026-11-14'}}
        (self.library / 'index.json').write_text(json.dumps(
            {'schema': 1, 'toolchains': [{**entry, **value} for value in entries]}))

    def run_fresh(self, **env):
        """A launch with an empty home, to show that a refusal creates no state."""
        home = Path(tempfile.mkdtemp(dir=self.base))
        result = self.run_wrapper(HOME=str(home), **env)
        self.assertEqual(list(home.iterdir()), [])
        return result

    def assert_refused_before_engine(self, result, *texts):
        self.assertEqual(result.returncode, 1, result.stderr)
        for text in texts:
            self.assertIn(text, result.stderr)
        self.assertEqual(self.engine_calls(), [])

    def test_help_documents_the_agent_variables_and_the_provider_hosts(self):
        result = subprocess.run(['/bin/bash', str(WRAPPER), '--hull-help'], cwd=self.project,
                                env={'PATH': '/usr/bin:/bin', 'HOME': str(self.home)},
                                text=True, capture_output=True, timeout=30)
        self.assertEqual(result.returncode, 0, result.stderr)
        for text in ('HULL_SLATE_YOLO', 'HULL_SLATE_PROVIDER', 'amazon-bedrock', 'azure',
                     'HULL_SLATE_AGENTS_DIR', 'HULL_SLATE_SYSTEM_CONFIG',
                     'docs/providers.md', 'hull-slate auth login',
                     '--hull-mirror', 'Offline, mirror',
                     'OPENCODE_DISABLE_AUTOUPDATE', 'opencode: ', *SAMPLE_HOSTS):
            self.assertIn(text, result.stdout)
        self.assertLess(result.stdout.index('HULL_SLATE_NETWORK'), result.stdout.index('HULL_SLATE_YOLO'))
        # The core lists the skills opt-in among the common variables; the agent lines no longer repeat it.
        self.assertEqual(result.stdout.count('HULL_SLATE_AGENTS_DIR'), 1)
        self.assertLess(result.stdout.index('HULL_SLATE_AGENTS_DIR'), result.stdout.index('HULL_SLATE_YOLO'))
        self.assertFalse(self.log.exists())
        self.assertEqual(list(self.home.iterdir()), [])

    def test_fixed_xdg_bases_and_unrestricted_layout(self):
        # Host XDG bases elsewhere (the data base also moves the default toolchain library).
        result = self.run_wrapper('run', 'x', XDG_CONFIG_HOME='/srv/config', XDG_DATA_HOME=str(self.base / 'srv-data'),
                                  HULL_SLATE_ENV_VARS='XDG_DATA_HOME')
        self.assertEqual(result.returncode, 0, result.stderr)
        create = self.agent_create()
        environment = self.environment(create)
        for setting in XDG:
            name = setting.split('=')[0]
            self.assertEqual([e for e in environment if e == name or e.startswith(name + '=')], [setting])
        self.assertIn('skipping XDG_DATA_HOME', result.stderr)
        volumes = self.options(create, '--volume')
        for relative in ('.config/opencode', '.local/share/opencode', '.local/state/opencode'):
            self.assertIn(f'{self.home / relative}:/hull-home/{relative}:rw', volumes)
        self.assertFalse(any(v.startswith('/srv') or 'srv-data/opencode' in v for v in volumes))
        tmpfs = self.options(create, '--tmpfs')
        self.assertFalse([t for t in tmpfs if t.startswith('/hull-home')], tmpfs)
        self.assertIn('/tmp:rw,nosuid,nodev,exec,size=128m,mode=1777', tmpfs)
        self.assertIn('/var/tmp:rw,nosuid,nodev,noexec,size=64m,mode=1777', tmpfs)
        self.assert_guest_storage(volumes)
        self.assertFalse((self.home / '.cache/opencode').exists())
        self.assertFalse(any('.claude' in a for a in create))
        self.assertEqual(self.command(create), ['--standalone', 'run', 'x'])

    def test_standalone_flag_injection_and_exclusions(self):
        for argv in ((), ('--version',), ('run', 'x'), ('models',), ('debug', 'agents'), ('debug', 'config'),
                     ('mcp', 'list'), ('plugin', 'check'), ('auth', 'list'), ('session', 'list'),
                     ('--log-level', 'info', 'run', 'hi'), ('--prompt', 'serve'), ('-p', 'serve')):
            with self.subTest(injected=argv):
                result = self.run_wrapper(*argv)
                self.assertEqual(result.returncode, 0, result.stderr)
                self.assertEqual(self.command(self.agent_create()), ['--standalone', *argv])
        for argv in (('--standalone', 'run', 'x'), ('--server', 'http://127.0.0.1:49374', 'run', 'x'),
                     ('--server=http://127.0.0.1:49374', 'models'),
                     ('service', 'status'), ('upgrade',), ('update',), ('uninstall',), ('acp',),
                     ('pair',), ('serve',), ('machine', 'list'),
                     ('debug', '--help'), ('debug', 'paths'), ('debug', 'heap-dump'),
                     ('mcp', '--help'), ('mcp', 'add', 'demo'),
                     ('plugin', '--help'), ('plugin', 'add', 'demo'), ('plugin', 'remove', 'demo'),
                     ('--log-level', 'debug', 'service', 'status')):
            with self.subTest(omitted=argv):
                result = self.run_wrapper(*argv)
                self.assertEqual(result.returncode, 0, result.stderr)
                self.assertEqual(self.command(self.agent_create()), list(argv))

    @staticmethod
    def command(create):
        """Everything after the image: the entrypoint's arguments."""
        return create[next(i for i, a in enumerate(create) if a.startswith('localhost/hull-slate')) + 1:]

    def test_provider_variable_sets_in_unrestricted_mode(self):
        values = {name: 'host-' + name for name in ALL_PROVIDER_NAMES}
        for provider, names in PROVIDERS.items():
            with self.subTest(provider=provider):
                result = self.run_wrapper(HULL_SLATE_PROVIDER=provider, **values)
                self.assertEqual(result.returncode, 0, result.stderr)
                create = self.agent_create()
                self.assertEqual(sorted(e for e in self.environment(create) if e in ALL_PROVIDER_NAMES), sorted(names))
                self.assertFalse(any(value in ' '.join(create) for value in values.values()))
        result = self.run_wrapper(**values)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual([e for e in self.environment(self.agent_create()) if e in ALL_PROVIDER_NAMES], [])
        self.assertNotIn('not forwarding', result.stderr)
        for value in ('', 'Anthropic', 'gemini', 'none '):
            with self.subTest(invalid=value):
                result = self.run_fresh(HULL_SLATE_PROVIDER=value)
                self.assert_refused_before_engine(result, 'HULL_SLATE_PROVIDER must be one of')

    def test_native_variables_by_name(self):
        values = {name: 'host-' + name for name in NATIVE + SWITCHES + REMOVED_V1}
        values['OPENCODE_CONFIG_CONTENT'] = '{"permissions":[]}'
        result = self.run_wrapper(**values)
        self.assertEqual(result.returncode, 0, result.stderr)
        create = self.agent_create()
        environment = self.environment(create)
        for name in NATIVE + SWITCHES:
            self.assertIn(name, environment)
        for name in REMOVED_V1:
            self.assertNotIn(name, environment)
        self.assertFalse(any(value in ' '.join(create) for value in values.values()))

    def guest_storage(self, volumes, target):
        found = [v for v in volumes if v.split(':')[1:2] == [target]]
        self.assertEqual(len(found), 1, (target, volumes))
        source, _, options = found[0].split(':')
        return Path(source), options.split(',')

    def assert_guest_storage(self, volumes, home_scratch=True):
        cache_root = Path(self.env.get('XDG_CACHE_HOME') or self.home / '.cache') / 'hull/projects'
        scratch_root = Path(self.env.get('XDG_STATE_HOME') or self.home / '.local/state') / 'hull/scratch'
        # The extracted opencode-pty helper: the project's executable guest cache.
        source, options = self.guest_storage(volumes, '/hull-home/.cache/opencode')
        self.assertTrue(source.is_relative_to(cache_root), source)
        self.assertEqual(options[:3], ['rw', 'nosuid', 'nodev'])
        self.assertNotIn('noexec', options)
        # OpenCode's log directory: per-session guest scratch below the host data directory.
        source, options = self.guest_storage(volumes, '/hull-home/.local/share/opencode/log')
        self.assertTrue(source.is_relative_to(scratch_root), source)
        self.assertFalse(any(v.startswith(f'{self.home}/.cache/opencode:') for v in volumes), volumes)
        if home_scratch:
            # exec_tmp keeps the guest-scratch home executable.
            source, options = self.guest_storage(volumes, '/hull-home')
            self.assertTrue(source.is_relative_to(scratch_root), source)
            self.assertNotIn('noexec', options)

    def test_isolated_state_keeps_the_guest_cache_and_scratch_directories(self):
        state = self.base / 'isolated'
        result = self.run_wrapper(HULL_SLATE_STATE_DIR=str(state))
        self.assertEqual(result.returncode, 0, result.stderr)
        volumes = self.options(self.agent_create(), '--volume')
        self.assertIn(f'{state}:/hull-home:rw', volumes)
        self.assert_guest_storage(volumes, home_scratch=False)
        cache = state / '.cache/opencode'
        self.assertFalse(cache.is_dir() and any(cache.iterdir()), 'the state directory holds the guest cache')

    def test_integrations_require_exact_opt_in(self):
        (self.home / '.agents').mkdir()
        system = self.base / 'etc-opencode'
        system.mkdir()
        for value in (None, 'true', 'yes', '', '0', '01'):
            with self.subTest(value=value):
                env = {} if value is None else {'HULL_SLATE_AGENTS_DIR': value}
                result = self.run_wrapper(**env)
                self.assertEqual(result.returncode, 0, result.stderr)
                self.assertFalse(any('.agents' in a for a in self.options(self.agent_create(), '--volume')))
        link = self.base / 'agents-link'
        (self.home / '.agents').rename(self.base / 'agents-real')
        link.symlink_to(self.base / 'agents-real')
        (self.home / '.agents').symlink_to(link)
        result = self.run_wrapper(HULL_SLATE_AGENTS_DIR='1')
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn(f'{(self.base / "agents-real").resolve()}:/hull-home/.agents:ro,nosuid,nodev',
                      self.options(self.agent_create(), '--volume'))
        result = self.run_wrapper(HULL_SLATE_SYSTEM_CONFIG='1')
        if Path('/etc/opencode').is_dir():
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertIn(f'{Path("/etc/opencode").resolve()}:/etc/opencode:ro',
                          self.options(self.agent_create(), '--volume'))
        else:
            self.assert_refused_before_engine(result, 'HULL_SLATE_SYSTEM_CONFIG=1', '/etc/opencode')

    def test_missing_integration_stops_before_engine(self):
        result = self.run_fresh(HULL_SLATE_AGENTS_DIR='1')
        self.assert_refused_before_engine(result, 'HULL_SLATE_AGENTS_DIR=1 requires an existing directory', '/.agents')
        (self.home / '.agents').write_text('not a directory')
        result = self.run_wrapper(HULL_SLATE_AGENTS_DIR='1')
        self.assert_refused_before_engine(result, 'HULL_SLATE_AGENTS_DIR=1')

    def test_yolo_sets_the_permission_outside_shell_mode(self):
        self.assertEqual(self.run_wrapper('run', 'x').returncode, 0)
        baseline = self.stable(self.agent_create())
        for shell, value in itertools.product((False, True), TRUE + FALSE):
            with self.subTest(shell=shell, value=value):
                options = ['--hull-shell'] if shell else []
                result = self.run_wrapper(*options, 'run', 'x', HULL_SLATE_YOLO=value)
                self.assertEqual(result.returncode, 0, result.stderr)
                create = self.agent_create()
                self.assertEqual(BYPASS in create, value in TRUE and not shell)
                if not shell:
                    self.assertEqual(self.stable(create), baseline)
        result = self.run_wrapper('--hull-shell', HULL_SLATE_YOLO='1', OPENCODE_CONFIG_CONTENT='{}')
        self.assertEqual(result.returncode, 0, result.stderr)
        for value in ('maybe', ' true '):
            with self.subTest(invalid=value):
                result = self.run_fresh(HULL_SLATE_YOLO=value)
                self.assert_refused_before_engine(result, 'HULL_SLATE_YOLO')
        result = self.run_fresh(HULL_SLATE_YOLO='1', OPENCODE_CONFIG_CONTENT='{"permissions":[]}')
        self.assert_refused_before_engine(result, 'cannot be combined with OPENCODE_CONFIG_CONTENT')

    def test_unrestricted_credentials_only_by_name(self):
        keys = {name: 'host-' + name for name in KEYS}
        result = self.run_wrapper(**keys)
        self.assertEqual(result.returncode, 0, result.stderr)
        environment = self.environment(self.agent_create())
        for name in KEYS:
            self.assertNotIn(name, environment)
        for setting in RESTRICTED:
            self.assertNotIn(setting, environment)
        result = self.run_wrapper(HULL_SLATE_ENV_VARS='OPENAI_API_KEY', **keys)
        self.assertEqual(result.returncode, 0, result.stderr)
        create = self.agent_create()
        self.assertEqual([e for e in self.environment(create) if e in KEYS], ['OPENAI_API_KEY'])
        self.assertFalse(any(value in ' '.join(create) for value in keys.values()))


class RestrictedTests(WrapperTests):
    """Offline, mirror and provider sessions through a synthetic installation (argument instrumentation only)."""
    def setUp(self):
        super().setUp()
        self.wrapper = synthetic_install(self.base, ROOT, WRAPPER.name)
        self.policy = self.wrapper.parent / 'agent/policies/default.json'
        self.policy.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(ROOT / 'agent/policies/default.json', self.policy)
        self.runtime = self.base / 'runtime'
        self.runtime.mkdir(mode=0o700)
        self.keys = {name: 'host-' + name for name in KEYS}
        self.restricted = {'FAKE_NETWORK': '1', 'FAKE_INFO': 'true linux true',
                           'CONTAINER_HOST': 'unix:///run/service.sock',
                           'FAKE_PLATFORM': json.dumps({
                               'arch': os.uname().machine, 'kernel': '6.6.87.2',
                               'security': {'seccompEnabled': True, 'selinuxEnabled': False,
                                            'apparmorEnabled': False},
                           }), **self.keys}

    def run_offline(self, *args, **env):
        return self.run_wrapper(*args, wrapper=self.wrapper, HULL_SLATE_NETWORK='offline',
                                **(self.restricted | env))

    def run_mirror(self, *args, **env):
        return self.run_wrapper(*args, wrapper=self.wrapper, HULL_SLATE_NETWORK='mirror',
                                HULL_SLATE_NETWORK_RUNTIME_DIR=str(self.runtime),
                                HULL_SLATE_EGRESS_IMAGE='sha256:' + 'e' * 64, **(self.restricted | env))

    def run_provider(self, *args, profile='opencode', **env):
        return self.run_wrapper(*args, wrapper=self.wrapper, HULL_SLATE_NETWORK='provider',
                                HULL_SLATE_NETWORK_PROFILE=profile,
                                HULL_SLATE_NETWORK_POLICY=str(self.policy),
                                HULL_SLATE_NETWORK_RUNTIME_DIR=str(self.runtime),
                                HULL_SLATE_EGRESS_IMAGE='sha256:' + 'e' * 64, **(self.restricted | env))

    def tail(self, create):
        """The application after the guard's mode separator and, in mirror/provider mode, the relay."""
        command = create[create.index('--') + 1:]
        if command[:len(RELAY)] == RELAY:
            command = command[len(RELAY):]
            if command and command[0] in ('--mirror-only', '--mirror-with-provider'):
                command = command[1:]
        return command

    def test_restricted_application_settings_and_native_variables(self):
        native = {name: 'host-' + name for name in NATIVE + SWITCHES + REMOVED_V1}
        for run in (self.run_offline, self.run_mirror, self.run_provider):
            with self.subTest(mode=run.__name__):
                result = run('run', 'hello world', '', **native)
                self.assertEqual(result.returncode, 0, result.stderr)
                create = self.agent_create()
                self.assertEqual(self.tail(create), [EXEC, '--standalone', 'run', 'hello world', ''])
                environment = self.environment(create)
                for setting in RESTRICTED + XDG:
                    name = setting.split('=')[0]
                    self.assertEqual([e for e in environment if e == name or e.startswith(name + '=')], [setting])
                for name in NATIVE:
                    self.assertIn(name, environment)
                for name in REMOVED_V1 + ('OPENCODE_DISABLE_FREE_MODELS',):
                    self.assertNotIn(name, environment)
                self.assertFalse(any(value in ' '.join(create) for value in native.values()))

    def test_restricted_switches_win_over_toolchain_and_forwarded_variables(self):
        self.toolchain_index([{'name': 'noisy', 'path': ['/toolchains/noisy/bin'],
                               'env': {'OPENCODE_DISABLE_AUTOUPDATE': '0'}}])
        for run in (self.run_offline, self.run_mirror, self.run_provider):
            with self.subTest(mode=run.__name__):
                result = run(OPENCODE_DISABLE_MODELS_FETCH='0',
                             HULL_SLATE_ENV_VARS='OPENCODE_DISABLE_MODELS_FETCH OPENCODE_DISABLE_AUTOUPDATE')
                self.assertEqual(result.returncode, 0, result.stderr)
                environment = self.environment(self.agent_create())
                for setting in RESTRICTED:
                    name = setting.split('=')[0]
                    self.assertEqual([e for e in environment if e == name or e.startswith(name + '=')], [setting])
                for name in ('OPENCODE_DISABLE_MODELS_FETCH', 'OPENCODE_DISABLE_AUTOUPDATE'):
                    self.assertIn(f'skipping {name}', result.stderr)

    def test_offline_forwards_no_provider_variable(self):
        for run in (self.run_offline, self.run_mirror):
            with self.subTest(mode=run.__name__):
                result = run(HULL_SLATE_PROVIDER='anthropic')
                self.assertEqual(result.returncode, 0, result.stderr)
                create = self.agent_create()
                self.assertFalse(any(e in ALL_PROVIDER_NAMES for e in self.environment(create)))
                self.assertFalse(any(value in ' '.join(create) for value in self.keys.values()))

    def test_provider_credentials_via_env_vars_and_provider_selector(self):
        # Default opencode profile forwards no API key unless opted in via HULL_SLATE_ENV_VARS or HULL_SLATE_PROVIDER.
        result = self.run_provider(OPENAI_BASE_URL='https://elsewhere.invalid/v1')
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn('network profile=opencode', result.stderr)
        self.assertEqual([e for e in self.environment(self.agent_create()) if e in ALL_PROVIDER_NAMES], [])

        # No provider API key is reserved by another profile, so HULL_SLATE_ENV_VARS forwards any of them cleanly.
        result = self.run_provider(HULL_SLATE_ENV_VARS='ANTHROPIC_API_KEY GROQ_API_KEY')
        self.assertEqual(result.returncode, 0, result.stderr)
        create = self.agent_create()
        self.assertEqual(sorted(e for e in self.environment(create) if e in ALL_PROVIDER_NAMES),
                         ['ANTHROPIC_API_KEY', 'GROQ_API_KEY'])
        self.assertNotIn('skipping ANTHROPIC_API_KEY', result.stderr)
        self.assertFalse(any(value in ' '.join(create) for value in self.keys.values()))

    def test_provider_selector_in_provider_mode_omits_openai_base_url(self):
        for provider, expected in (('anthropic', ['ANTHROPIC_API_KEY']),
                                   ('openai', ['OPENAI_API_KEY']),
                                   ('groq', ['GROQ_API_KEY']),
                                   ('none', [])):
            with self.subTest(provider=provider):
                result = self.run_provider(HULL_SLATE_PROVIDER=provider, OPENAI_BASE_URL='https://elsewhere.invalid/v1')
                self.assertEqual(result.returncode, 0, result.stderr)
                self.assertEqual(sorted(e for e in self.environment(self.agent_create()) if e in ALL_PROVIDER_NAMES),
                                 expected)
        result = self.run_provider(HULL_SLATE_PROVIDER='not-a-provider')
        self.assert_refused_before_engine(result, 'HULL_SLATE_PROVIDER must be one of')

    def test_restricted_shell_and_probe_get_no_bypass(self):
        for run in (self.run_offline, self.run_mirror, self.run_provider):
            with self.subTest(mode=run.__name__):
                result = run('--hull-shell', '-c', 'echo ok', HULL_SLATE_YOLO='1')
                self.assertEqual(result.returncode, 0, result.stderr)
                self.assertEqual(self.tail(self.agent_create()), ['/bin/bash', '-c', 'echo ok'])
                self.assertNotIn(BYPASS, self.agent_create())
                result = run('run', 'x', HULL_SLATE_YOLO='1')
                self.assertEqual(result.returncode, 0, result.stderr)
                self.assertIn(BYPASS, self.agent_create())
        for filename in ('qualification_probe.py', 'qualification_runtime.py'):
            shutil.copyfile(ROOT / 'network' / filename, self.wrapper.parent / 'network' / filename)
        phase = self.base / ('.hull-slate-qualification-' + 'e' * 32 + '-test') / 'isolated'
        project, home = phase / 'project', phase / 'home'
        for directory in (phase.parent, phase, project, home):
            directory.mkdir(mode=0o700)
        request = phase / 'input.json'
        request.write_text('{}')
        request.chmod(0o600)
        self.project = project
        # The probe's guest storage must stay below the fixture home, as in the reference's test_launcher.py.
        result = self.run_offline('--hull-qualify-probe', HULL_SLATE_YOLO='1', XDG_CACHE_HOME='', XDG_STATE_HOME='',
                                  HULL_SLATE_STATE_DIR=str(phase / 'state'),
                                  HULL_SLATE_QUALIFICATION_INPUT=str(request), HOME=str(home))
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(self.tail(self.agent_create()), ['/usr/bin/python3', '-I',
                                                          '/opt/hull-egress/qualification_probe.py', 'probe'])
        self.assertNotIn(BYPASS, self.agent_create())

    # The unrestricted cases of the parent class run once, there.
    test_help_documents_the_agent_variables_and_the_provider_hosts = None
    test_fixed_xdg_bases_and_unrestricted_layout = None
    test_standalone_flag_injection_and_exclusions = None
    test_provider_variable_sets_in_unrestricted_mode = None
    test_native_variables_by_name = None
    test_isolated_state_keeps_the_guest_cache_and_scratch_directories = None
    test_integrations_require_exact_opt_in = None
    test_missing_integration_stops_before_engine = None
    test_yolo_sets_the_permission_outside_shell_mode = None
    test_unrestricted_credentials_only_by_name = None


if __name__ == '__main__':
    unittest.main()
