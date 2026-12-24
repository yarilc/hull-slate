"""Opt-in production-wrapper network acceptance with synthetic state."""
import json
import os
from pathlib import Path
import re
import shutil
import select
import subprocess
import sys
import tempfile
import unittest
import uuid
import time
import hashlib


ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'network'))
from revisions import TLS_ENFORCEMENT  # noqa: E402
sys.path.insert(0, str(ROOT / 'tests'))
from guard_terminal_probe import terminal_skip_reason  # noqa: E402
sys.path.insert(0, str(ROOT / 'setup'))
import engine  # noqa: E402
import qualification_records as records  # noqa: E402
IMAGE = os.environ.get('HULL_SLATE_IMAGE', 'localhost/hull-slate:latest')
ENGINE_IMAGE = os.environ.get('HULL_SLATE_ENGINE_IMAGE', 'localhost/hull-slate-engine:latest')
# The guard pair is taken from the class's guard build.
GUARD_FILES = tuple('network/bin/' + name for name in (records.GUARD, records.GUARD + '.sha256'))


def installation_files():
    """Relative path -> source of this checkout's test installation.

    Every path of the qualified shared code except the guard pair, so a file that
    joins the gate's identity is never missing; OpenCode's wrapper, agent part,
    profile and policy; the modules setup imports; the engine's build inputs from
    their one list; the whole network/ package.
    """
    names = [path for path in records.SHARED_CODE if path not in GUARD_FILES]
    names += ['hull-slate.sh', 'agent/launcher.sh', 'agent/profile.json', 'agent/policies/default.json',
              'setup/common.py', 'setup/toolchains.py', 'setup/mirrors.py', 'setup/engine.py', 'Containerfile',
              '.containerignore', 'launcher/core.sh', *engine.INPUTS, 'network/resolv.conf']
    names += ['network/' + source.name for source in (ROOT / 'network').glob('*.py')]
    return {name: ROOT / name for name in dict.fromkeys(names)}


def install(root, files):
    """Copy ``files`` below ``root`` with private directories."""
    for relative, source in files.items():
        for parent in reversed(Path(relative).parents[:-1]):
            (root / parent).mkdir(mode=0o700, exist_ok=True)
        shutil.copyfile(source, root / relative)


class NetworkRuntimeInstallation(unittest.TestCase):
    """The test installation holds every qualified file; no real engine needed."""

    def test_checkout_installation_holds_every_qualified_file(self):
        with tempfile.TemporaryDirectory(dir=os.environ.get('HULL_TEST_TMPDIR')) as directory:
            install(Path(directory), installation_files())
            missing = [path for path in records.SHARED_CODE
                       if path not in GUARD_FILES and not (Path(directory) / path).is_file()]
            self.assertEqual(missing, [])
        self.assertIn('launcher/macos/guest.py', records.SHARED_CODE)


@unittest.skipUnless(os.environ.get('HULL_RUNTIME_TESTS') == '1', 'requires real rootless engine')
class NetworkRuntime(unittest.TestCase):
    _shared_fixtures = False
    _provider_cache = None

    @classmethod
    def setUpClass(cls):
        cls._shared_fixtures = True
        cls._provider_cache = None
        cls.guard_output = tempfile.TemporaryDirectory(prefix='network-guard-', dir=os.environ.get('HULL_TEST_STATE_ROOT'))
        cls.addClassCleanup(cls.guard_output.cleanup)
        result = subprocess.run(['bash', str(ROOT / 'network/build-guard.sh'), cls.guard_output.name],
            env=os.environ | {'HULL_SLATE_MAINTENANCE': '1'}, capture_output=True, text=True, timeout=60)
        if result.returncode:
            raise RuntimeError(result.stdout + result.stderr)

    def engine_profile(self):
        """The engine seccomp profile derived once from the engine host's default, or None without an engine image."""
        cached = Path(self.guard_output.name) / 'engine-seccomp.json'
        if cached.exists():
            return cached
        if subprocess.run(['podman', 'image', 'exists', ENGINE_IMAGE], capture_output=True).returncode:
            return None
        default = subprocess.run(['podman', 'info', '--format', '{{.Host.Security.SECCOMPProfilePath}}'],
                                 capture_output=True, text=True, check=True, timeout=60).stdout.strip()
        content = subprocess.run(['podman', 'run', '--rm', '--network=none', '--volume', default + ':/default.json:ro',
                                  '--entrypoint', 'cat', IMAGE, '/default.json'], capture_output=True, check=True, timeout=60).stdout
        source = Path(self.guard_output.name) / 'default-seccomp.json'
        source.write_bytes(content)
        engine.write_seccomp(source, cached)
        return cached

    def podman(self, *args):
        result = subprocess.run(['podman', *args], capture_output=True, text=True, timeout=60)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        return result.stdout.strip()

    def setUp(self):
        self.base = Path(tempfile.mkdtemp(prefix='network-runtime-', dir=os.environ.get('HULL_TEST_STATE_ROOT')))
        self.addCleanup(shutil.rmtree, self.base)
        self.install = Path(self.guard_output.name) / 'installed' if self._shared_fixtures else self.base / 'installed'
        self.install.mkdir(mode=0o700, exist_ok=True)
        install(self.install, installation_files())
        self.wrapper = self.install / 'hull-slate.sh'
        self.wrapper.chmod(0o700)
        binary_dir = self.install / 'network/bin'
        binary_dir.mkdir(mode=0o700, exist_ok=True)
        for name in ('hull-egress-guard', 'hull-egress-guard.sha256'):
            (binary_dir / name).unlink(missing_ok=True)
            shutil.copyfile(Path(self.guard_output.name) / name, binary_dir / name)
        (binary_dir / 'hull-egress-guard').chmod(0o500)
        engine_profile = self.engine_profile()
        if engine_profile:
            shutil.copyfile(engine_profile, self.install / engine.SECCOMP)
        self.project = self.base / ('project-' + uuid.uuid4().hex[:12])
        self.project.mkdir()
        self.runtime = self.base / 'runtime'
        self.runtime.mkdir(mode=0o700)
        (self.base / 'home').mkdir(mode=0o700)
        # Sessions start without their container engine (always-start-session-engine,
        # design D8).
        self.env = {'PATH': os.environ['PATH'], 'HOME': str(self.base / 'home'),
                    'CONTAINER_HOST': os.environ['CONTAINER_HOST'], 'TMPDIR': str(self.base),
                    # Ordinary launches require explicit mode since N20.
                    'HULL_SLATE_NETWORK': 'offline',
                    'HULL_SLATE_STATE_DIR': str(self.base / 'state'),
                    'HULL_SLATE_IMAGE': IMAGE,
                    'HULL_SLATE_ENGINE': '0',
                    'HULL_SLATE_NETWORK_RUNTIME_DIR': str(self.runtime)}
        self._qualified = set()

    def ensure_qualification(self, environment):
        values = self.env | environment
        # Prepare real reports on the same protected installation. Never copy or
        # fabricate receipts; both state modes are covered by each actual gate.
        inputs = {key:value for key,value in values.items() if key.startswith('HULL_SLATE_')
                  and key not in ('HULL_SLATE_STATE_DIR','HULL_SLATE_NETWORK_RUNTIME_DIR')}
        for key in ('HULL_SLATE_NETWORK_POLICY','HULL_SLATE_CA_BUNDLE'):
            path = values.get(key)
            if path and Path(path).is_file():
                inputs[key + '_sha256'] = hashlib.sha256(Path(path).read_bytes()).hexdigest()
        token = json.dumps(inputs,sort_keys=True)
        if token in self._qualified:
            return
        clean = {key:value for key,value in values.items() if not key.startswith('NETWORK_')}
        clean['PATH'] = self.env['PATH']
        check = subprocess.run(['python3','-I',str(self.install/'network/qualify.py'),'check'],
            cwd=self.project,env=clean,capture_output=True,text=True,timeout=360)
        if check.returncode:
            result = subprocess.run([str(self.wrapper),'--hull-qualify'],cwd=self.project,
                env=clean,capture_output=True,text=True,timeout=360)
            self.assert_success(result)
        self._qualified.add(token)

    def shell(self, script, qualify=True, **environment):
        if qualify:
            self.ensure_qualification(environment)
        return subprocess.run([str(self.wrapper), '--hull-shell'], cwd=self.project,
                              env=self.env | environment, input='set -Eeuo pipefail\n' + script,
                              text=True, capture_output=True, timeout=45)

    def assert_success(self, result):
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)

    def sessions(self):
        """Session directories left in the runtime directory; retained traffic logs stay in netlog/."""
        return (path for path in self.runtime.iterdir() if path.name != 'netlog')

    def test_leftover_delegation_opt_in_and_other_values(self):
        # Host Podman delegation was removed: exact HULL_SLATE_PODMAN=1 stops
        # every launch in all modes, and other values or the old socket override are ignored.
        _, provider = self.provider_fixture()
        for mode in ('offline', 'provider', 'unrestricted'):
            # Provider mode checks its own settings first, so the grid supplies them.
            settings = provider if mode == 'provider' else {}
            for state in ('', self.env['HULL_SLATE_STATE_DIR']):
                for shell in (False, True):
                    for yolo in ('0', '1'):
                        result = subprocess.run([str(self.wrapper), *(['--hull-shell'] if shell else ['--version'])],
                            cwd=self.project, env=self.env | settings | {'HULL_SLATE_NETWORK':mode,
                                'HULL_SLATE_STATE_DIR':state, 'HULL_SLATE_YOLO':yolo,
                                'HULL_SLATE_PODMAN':'1'}, input='', capture_output=True, text=True, timeout=10)
                        self.assertEqual(result.returncode, 1)
                        self.assertIn('HULL_SLATE_PODMAN=1: host Podman delegation was removed', result.stderr)
        for mode in ('offline', 'provider'):
            for state in ('', self.env['HULL_SLATE_STATE_DIR']):
                environment = provider | {'HULL_SLATE_NETWORK':mode}
                result = self.shell('test ! -S /run/podman/podman.sock; test -z "${CONTAINER_HOST+x}${DOCKER_HOST+x}"\n',
                    **environment, HULL_SLATE_STATE_DIR=state,
                    HULL_SLATE_PODMAN='true', HULL_SLATE_PODMAN_SOCKET='/absent/disabled.sock')
                self.assert_success(result)

    def provider_fixture(self):
        if self._shared_fixtures and type(self)._provider_cache:
            context, fixture_id, value = type(self)._provider_cache
            policy_file = self.install/'test-policy.json'
            policy_file.write_text(json.dumps(value)); policy_file.chmod(0o600)
            self.policy_file = policy_file
            shutil.copyfile(context/'cert.pem',self.project/'cert.pem')
            return context, dict(HULL_SLATE_NETWORK='provider',
                HULL_SLATE_NETWORK_POLICY=str(policy_file),HULL_SLATE_NETWORK_PROFILE='controlled-test',
                HULL_SLATE_EGRESS_IMAGE=fixture_id)
        context = (Path(self.guard_output.name) if self._shared_fixtures else self.base) / 'fixture'
        context.mkdir(mode=0o700)
        # Build production proxy from the checked-out source and pin the result
        # by immutable image ID for this disposable operator policy invocation.
        proxy_tag = 'localhost/hull-slate-egress-test-' + uuid.uuid4().hex
        cleanup = type(self).addClassCleanup if self._shared_fixtures else self.addCleanup
        cleanup(self.podman, 'rmi', '--force', proxy_tag)
        self.podman('build', '--pull=never', '--tag', proxy_tag, '--file',
                    str(ROOT / 'network/Containerfile'), str(ROOT / 'network'))
        proxy_id = self.podman('image', 'inspect', '--format', '{{.Id}}', proxy_tag)
        self.podman('run', '--rm', '--network=none', '--userns=keep-id',
                    '--user', f'{os.getuid()}:{os.getgid()}', '--volume', f'{context}:/fixture:rw',
                    '--entrypoint', 'openssl', IMAGE, 'req', '-x509', '-newkey', 'rsa:2048',
                    '-nodes', '-days', '1', '-subj', '/CN=localhost.localdomain', '-addext',
                    'subjectAltName=DNS:localhost.localdomain,DNS:alternate.test,DNS:api.anthropic.com,DNS:api.openai.com,'
                    'DNS:openrouter.ai,DNS:opencode.ai,DNS:models.dev,DNS:opncd.ai,DNS:registry.npmjs.org',
                    # Strict TLS clients reject a CA certificate used as the server certificate.
                    '-addext', 'basicConstraints=critical,CA:FALSE', '-addext', 'extendedKeyUsage=serverAuth',
                    '-keyout', '/fixture/key.pem',
                    '-out', '/fixture/cert.pem')
        shutil.copyfile(ROOT / 'tests/network_tls_fixture.py', context / 'upstream.py')
        (context / 'Containerfile').write_text(f'FROM {proxy_id}\nCOPY cert.pem key.pem upstream.py /test/\nENTRYPOINT ["python3", "/test/upstream.py"]\n')
        # Synthetic key is world-readable inside only this disposable test image.
        (context / 'key.pem').chmod(0o644)
        fixture_tag = 'localhost/opencode-tls-test-' + uuid.uuid4().hex
        cleanup(self.podman, 'rmi', '--force', fixture_tag)
        self.podman('build', '--pull=never', '--tag', fixture_tag, str(context))
        fixture_id = self.podman('image', 'inspect', '--format', '{{.Id}}', fixture_tag)
        value = json.loads((ROOT / 'agent/policies/default.json').read_text())
        value['profiles']['controlled-test'] = {'authentication': 'custom', 'disable_optional_traffic': True,
            'destinations': [{'host': 'localhost.localdomain', 'port': 8443, 'addresses': ['127.0.0.1', '::1']}]}
        profile = json.loads(json.dumps(value['profiles']['opencode']))
        for destination in profile['destinations']:
            destination['addresses'] = ['127.0.0.1']
        value['profiles']['controlled-opencode'] = profile
        policy_file = self.install / 'test-policy.json'
        policy_file.write_text(json.dumps(value))
        shutil.copyfile(context / 'cert.pem', self.project / 'cert.pem')
        environment = {'HULL_SLATE_NETWORK': 'provider',
                       'HULL_SLATE_NETWORK_POLICY': str(policy_file),
                       'HULL_SLATE_NETWORK_PROFILE': 'controlled-test',
                       'HULL_SLATE_EGRESS_IMAGE': fixture_id}
        import sys
        sys.path.insert(0, str(ROOT / 'network'))
        from policy import revision
        print('controlled TLS evidence: proxy=' + proxy_id + ' fixture=' + fixture_id
              + ' enforcement=' + TLS_ENFORCEMENT + ' policy=' + revision(value), flush=True)
        self.policy_file = policy_file
        if self._shared_fixtures:
            type(self)._provider_cache = (context, fixture_id, value)
        return context, environment

    def test_tls_destination_binding_controlled_profiles(self):
        _, environment = self.provider_fixture()
        shutil.copyfile(ROOT / 'tests/tls_binding_fixture.py', self.project / 'binding.py')
        for profile, hosts in (('controlled-test', 'localhost.localdomain'),
                               ('controlled-opencode', 'api.anthropic.com api.openai.com openrouter.ai opencode.ai')):
            result = self.shell('python3 binding.py ' + hosts + '\n', **(environment | {
                'HULL_SLATE_NETWORK_PROFILE': profile}))
            self.assert_success(result)
            self.assertIn('tls-destination-binding-ok', result.stdout)
        # Optional OpenCode hosts and unlisted domains are policy denials, even
        # though the fixture resolver and certificate would still serve them.
        result = self.shell("""python3 - <<'PY'
import socket
for host in ('models.dev', 'opncd.ai', 'registry.npmjs.org'):
    connection = socket.create_connection(('127.0.0.1', 18080), 5)
    connection.sendall(('CONNECT ' + host + ':443 HTTP/1.1\\r\\n\\r\\n').encode())
    response = connection.recv(64)
    assert not response.startswith(b'HTTP/1.1 200'), response
    connection.close()
print('optional-hosts-denied')
PY
""", **(environment | {'HULL_SLATE_NETWORK_PROFILE': 'controlled-opencode'}))
        self.assert_success(result)
        self.assertIn('optional-hosts-denied', result.stdout)
        self.assertIn('policy-denied', result.stderr)
        self.assertIn('models.dev', result.stderr)

    def test_guarded_arguments_stdin_status_and_tty_both_state_modes(self):
        import pty
        context = self.base / 'invocation-fixture'
        context.mkdir()
        source = '''#!/usr/bin/python3
import errno,json,socket,sys
try: socket.socket(socket.AF_UNIX)
except OSError as error: assert error.errno==errno.EPERM
else: raise AssertionError('guard missing')
if sys.argv[1:]==['--version']:
 print('Synthetic invocation fixture'); sys.exit(0)
is_terminal=sys.stdin.isatty()
print(json.dumps({'argv':sys.argv[1:],'stdin':'' if is_terminal else sys.stdin.read(),'tty':is_terminal}),flush=True)
sys.exit(37)
'''
        (context / 'opencode-fixture').write_text(source)
        (context / 'Containerfile').write_text(f'FROM {IMAGE}\nUSER root\nRUN rm -f /usr/local/bin/opencode\nCOPY opencode-fixture /usr/local/bin/opencode\nRUN chmod 555 /usr/local/bin/opencode\n')
        tag = 'localhost/opencode-invocation-test-' + uuid.uuid4().hex
        self.addCleanup(self.podman, 'rmi', '--force', tag)
        self.podman('build', '--pull=never', '--tag', tag, str(context))
        for state in ('', self.env['HULL_SLATE_STATE_DIR']):
            environment = self.env | {'HULL_SLATE_STATE_DIR': state, 'HULL_SLATE_IMAGE': tag}
            self.ensure_qualification(environment)
            arguments = ['run', 'space value', '', '--help']
            try:
                result = subprocess.run([str(self.wrapper), *arguments], cwd=self.project, env=environment,
                    input='synthetic stdin\n', capture_output=True, text=True, timeout=30)
            except subprocess.TimeoutExpired as error:
                self.fail(f'guarded pipe timed out; isolated={bool(state)} stdout={error.stdout!r} stderr={error.stderr!r}')
            self.assertEqual(result.returncode, 37, result.stdout + result.stderr)
            self.assertEqual(json.loads(result.stdout), {'argv':['--standalone', *arguments], 'stdin':'synthetic stdin\n', 'tty':False})
            with self.subTest(terminal=True, isolated=bool(state)):
                reason = terminal_skip_reason(IMAGE)
                if reason:
                    self.skipTest(reason)
                master, slave = pty.openpty()
                proc = None
                try:
                    proc = subprocess.Popen([str(self.wrapper), '--tty-probe'], cwd=self.project, env=environment,
                        stdin=slave, stdout=slave, stderr=subprocess.PIPE)
                    os.close(slave); slave = -1
                    _, error = proc.communicate(timeout=30)
                    self.assertEqual(proc.returncode, 37, error.decode())
                    output = b''
                    while True:
                        try:
                            data = os.read(master, 65536)
                        except OSError:
                            break
                        if not data: break
                        output += data
                    records = [json.loads(line) for line in output.decode().splitlines() if line.startswith('{"argv"')]
                    self.assertEqual(records, [{'argv':['--standalone', '--tty-probe'], 'stdin':'', 'tty':True}])
                finally:
                    if proc is not None and proc.poll() is None:
                        proc.terminate()
                        try:
                            proc.communicate(timeout=25)
                        except subprocess.TimeoutExpired:
                            proc.kill()
                            proc.communicate(timeout=5)
                    if slave >= 0: os.close(slave)
                    os.close(master)

    def test_cli_credentials_permission_and_optional_controls_both_state_modes(self):
        _, environment = self.provider_fixture()
        keys = {'ANTHROPIC_API_KEY': 'synthetic-a', 'OPENAI_API_KEY': 'synthetic-o',
                'OPENROUTER_API_KEY': 'synthetic-r', 'OPENCODE_API_KEY': 'synthetic-z',
                'OPENAI_BASE_URL': 'https://elsewhere.invalid/v1', 'HTTPS_PROXY': 'http://host-proxy.invalid:3128',
                'OPENCODE_DISABLE_MODELS_FETCH': '0'}
        protected = ' '.join(f'test "${{OPENCODE_DISABLE_{flag}}}" = 1;' for flag in
                             ('AUTOUPDATE', 'MODELS_FETCH'))
        for state in ('', self.env['HULL_SLATE_STATE_DIR']):
            # The unified opencode profile forwards keys only when requested via HULL_SLATE_PROVIDER
            # or HULL_SLATE_ENV_VARS; OPENAI_BASE_URL and host proxy settings never leak in provider mode.
            for label, extra, expected in (
                ('default-none', {}, set()),
                ('provider-anthropic', {'HULL_SLATE_PROVIDER': 'anthropic'}, {'ANTHROPIC_API_KEY'}),
                ('provider-openai', {'HULL_SLATE_PROVIDER': 'openai'}, {'OPENAI_API_KEY'}),
                ('env-vars-openrouter', {'HULL_SLATE_ENV_VARS': 'OPENROUTER_API_KEY'}, {'OPENROUTER_API_KEY'}),
            ):
                with self.subTest(state=state, case=label):
                    checks = [f'test "${{{name}}}" = {value}' if name in expected else f'test -z "${{{name}+x}}"'
                              for name, value in keys.items() if name not in ('HTTPS_PROXY', 'OPENCODE_DISABLE_MODELS_FETCH')]
                    checks.append('test "$HTTPS_PROXY" = http://127.0.0.1:18080')
                    result = self.shell('\n'.join(checks) + '\n' + protected + '\n', **(environment | keys | extra | {
                        'HULL_SLATE_STATE_DIR': state, 'HULL_SLATE_NETWORK_PROFILE': 'opencode'}))
                    self.assert_success(result)
            values = self.env | environment | {'HULL_SLATE_STATE_DIR': state, 'HULL_SLATE_NETWORK_PROFILE': 'opencode'}
            for yolo in ('0', '1'):
                with self.subTest(state=state, yolo=yolo):
                    result = subprocess.run([str(self.wrapper), '--version'], cwd=self.project,
                                            env=values | {'HULL_SLATE_YOLO': yolo}, input='',
                                            text=True, capture_output=True, timeout=60)
                    self.assert_success(result)
                    cli_version = re.search(r'^ARG OPENCODE_VERSION=(\S+)$',
                                            (ROOT / 'Containerfile').read_text(), re.MULTILINE)[1]
                    self.assertEqual(result.stdout.strip(), f'opencode v{cli_version}')
            self.assertFalse(list(self.sessions()))

    def test_actual_opencode_shell_tool_with_synthetic_chat_api(self):
        context, environment = self.provider_fixture()
        # The controlled custom profile and fixture CA authorize only this local
        # synthetic API. No account state, real key or external model is involved.
        configuration = json.dumps({'providers': {'fixture': {
            'name': 'Fixture', 'package': 'aisdk:@ai-sdk/openai-compatible',
            'settings': {'baseURL': 'https://localhost.localdomain:8443/v1', 'apiKey': 'synthetic-not-a-real-key'},
            'models': {'fixture-model': {'name': 'fixture-model'}}}}})
        for state in ('', self.env['HULL_SLATE_STATE_DIR']):
            with self.subTest(state=state):
                sentinel = self.project / 'opencode-tool-sentinel'
                sentinel.unlink(missing_ok=True)
                script = ("OPENCODE_CONFIG_CONTENT='" + configuration + "' opencode run --standalone -m fixture/fixture-model "
                          "fixture-tool-operation </dev/null\n"
                          "test \"$(cat opencode-tool-sentinel)\" = actual-opencode-tool-ok\n")
                result = self.shell(script, **environment, HULL_SLATE_STATE_DIR=state, HULL_SLATE_YOLO='1',
                    HULL_SLATE_TRUST_HOST_CA='1', HULL_SLATE_CA_BUNDLE=str(context / 'cert.pem'))
                self.assert_success(result)
                self.assertIn('fixture-tool-complete', result.stdout + result.stderr)
                self.assertEqual(sentinel.read_text(), 'actual-opencode-tool-ok')

    def test_opentui_starts_and_quits_under_the_guard(self):
        import pty
        reason = terminal_skip_reason(IMAGE)
        if reason:
            self.skipTest(reason)
        for state in ('', self.env['HULL_SLATE_STATE_DIR']):
            with self.subTest(state=state):
                environment = self.env | {'HULL_SLATE_STATE_DIR': state}
                self.ensure_qualification(environment)
                master, slave = pty.openpty()
                proc = subprocess.Popen([str(self.wrapper)], cwd=self.project, env=environment | {'TERM': 'xterm-256color'},
                                        stdin=slave, stdout=slave, stderr=subprocess.PIPE)
                os.close(slave)
                output = b''
                def pump(seconds):
                    nonlocal output
                    deadline = time.monotonic() + seconds
                    while time.monotonic() < deadline:
                        ready, _, _ = select.select([master], [], [], 0.2)
                        if not ready:
                            continue
                        try:
                            data = os.read(master, 65536)
                        except OSError:
                            return
                        if not data:
                            return
                        output += data
                        if b'\x1b[6n' in data:
                            os.write(master, b'\x1b[24;1R')
                try:
                    pump(20)
                    os.write(master, b'\x03')
                    pump(2)
                    os.write(master, b'\x03')
                    _, error = proc.communicate(timeout=20)
                    pump(1)
                finally:
                    if proc.poll() is None:
                        proc.terminate()
                        try:
                            proc.communicate(timeout=25)
                        except subprocess.TimeoutExpired:
                            proc.kill()
                            proc.communicate(timeout=5)
                    os.close(master)
                self.assertEqual(proc.returncode, 0, error.decode() + output.decode(errors='replace')[-2000:])
                self.assertIn('network mode=offline', error.decode())
                self.assertGreater(len(output), 1000)
