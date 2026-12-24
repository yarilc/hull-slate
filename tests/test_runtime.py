"""Opt-in real rootless Podman checks using disposable state and no credentials."""
import errno
import os
from pathlib import Path
import pty
import re
import select
import shlex
import shutil
import signal
import subprocess
import sys
import tempfile
import termios
import time
import unittest
import uuid

sys.path.insert(0, str(Path(__file__).resolve().parent))
from engine_runtime_cases import SessionEngineTests  # noqa: F401  (shared session engine cases)
from common_runtime_cases import CommonRuntimeTests  # noqa: F401  (shared runtime cases)

ROOT = Path(__file__).resolve().parents[1]
OPENCODE_VERSION = re.search(r'^ARG OPENCODE_VERSION=(\S+)$',
                             (ROOT / 'Containerfile').read_text(), re.MULTILINE)[1]
WRAPPER = ROOT / 'hull-slate.sh'
IMAGE = os.environ.get('HULL_SLATE_IMAGE', 'localhost/hull-slate:latest')
ENABLED = os.environ.get('HULL_RUNTIME_TESTS') == '1'


@unittest.skipUnless(ENABLED, 'set HULL_RUNTIME_TESTS=1 for real rootless checks')
class RuntimeTests(unittest.TestCase):


    def setUp(self):
        root = ROOT / '.test-state'
        root.mkdir(exist_ok=True)
        self.base = Path(tempfile.mkdtemp(prefix='opencode-runtime-', dir=root)).resolve()
        self.addCleanup(shutil.rmtree, self.base)
        state_root = os.environ.get('HULL_TEST_STATE_ROOT')
        self.home = Path(tempfile.mkdtemp(prefix='opencode-home-', dir=state_root)).resolve()
        self.addCleanup(shutil.rmtree, self.home)
        self.assertEqual(self.home.stat().st_mode & 0o777, 0o700, 'Use tests/run-runtime.sh for native Linux state')
        self.project = self.base / ('project with spaces,commas ' + uuid.uuid4().hex[:12])
        self.project.mkdir()
        native_tmp = self.home / 'tmp'
        native_tmp.mkdir(mode=0o700)
        self.env = {'PATH': os.environ['PATH'], 'HOME': str(self.home), 'LANG': 'C.UTF-8',
                    'TMPDIR': str(native_tmp),
                    'HULL_SLATE_NETWORK': 'unrestricted',
                    'HULL_SLATE_MAINTENANCE': '1',
                    'HULL_SLATE_IMAGE': IMAGE,
                    # Sessions start without their container engine, which SessionEngineTests
                    # covers (always-start-session-engine, design D8).
                    'HULL_SLATE_ENGINE': '0'}
        if os.environ.get('CONTAINER_HOST'): self.env['CONTAINER_HOST'] = os.environ['CONTAINER_HOST']

    def shell(self, script, *options, **env):
        return subprocess.run([str(WRAPPER), '--hull-shell', *options],
                              input='set -euo pipefail\n'+script+'\n', capture_output=True, text=True,
                              cwd=self.project, env=self.env|env, timeout=90)

    def test_mounts_state_identity_and_entrypoint(self):
        (self.home/'.claude').mkdir()
        (self.home/'.claude/sentinel').write_text('readonly')
        # ~/.claude is never mounted.
        self.assert_success(self.shell('test ! -e "$HOME/.claude"'))
        self.assert_success(self.shell("""
test "$HOME" = /hull-home
test ! -e "$HOME/.claude"
""",HULL_SLATE_AGENTS_DIR='1'))
        # By-name forwarding delivers only the selected provider and listed names.
        self.assert_success(self.shell("""
test "$OPENAI_API_KEY" = synthetic-acceptance
test "$DATABASE_URL" = synthetic-extra
test -z "${ANTHROPIC_API_KEY+x}"
test -z "${GH_TOKEN+x}"
test -z "${UNLISTED_SECRET+x}"
""",HULL_SLATE_PROVIDER='openai',HULL_SLATE_ENV_VARS='DATABASE_URL',
            OPENAI_API_KEY='synthetic-acceptance',ANTHROPIC_API_KEY='synthetic-other',
            GH_TOKEN='synthetic-github',DATABASE_URL='synthetic-extra',UNLISTED_SECRET='not-forwarded'))
        result=self.shell('test -z "${OPENAI_API_KEY+x}"',OPENAI_API_KEY='synthetic-acceptance')
        self.assert_success(result)
        self.assertNotIn('synthetic-acceptance',result.stderr)
        shutil.copyfile(ROOT/'tests/image-smoke.sh',self.project/'image-smoke.sh')
        result = self.shell(f'EXPECTED_UID={os.getuid()} EXPECTED_GID={os.getgid()} '
                            f'EXPECTED_OPENCODE_VERSION={shlex.quote(OPENCODE_VERSION)} bash -x ./image-smoke.sh')
        self.assert_success(result)
        for relative in ('.config','.local/share','.local/state'):
            self.assertEqual((self.home/relative/'opencode/sentinel').read_text(),'persistent')
        self.assert_success(self.shell("""
for path in /tmp/opencode-ephemeral /var/tmp/opencode-ephemeral; do test ! -e "$path"; done
for name in XDG_CONFIG_HOME XDG_DATA_HOME XDG_CACHE_HOME XDG_STATE_HOME; do
    eval 'base=$'"$name"
    test "$(cat "$base/opencode/sentinel")" = persistent
done
"""))

    @classmethod
    def setUpClass(cls):
        # Explicit opt-in failures remain failures, not skipped verification.
        info = subprocess.run(['podman', 'info', '--format',
                               '{{.Host.Security.Rootless}} {{.Host.OS}}'],
                              capture_output=True, text=True, timeout=20)
        if info.returncode or info.stdout.strip() != 'true linux':
            raise AssertionError('Real Linux rootless Podman is required:\n' + info.stdout + info.stderr)
        image = subprocess.run(['podman', 'image', 'exists', IMAGE], timeout=20)
        if image.returncode:
            raise AssertionError('Build the runtime image before opting into tests: ' + IMAGE)

    def assert_success(self, result):
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)

    def engine(self, *args, **kwargs):
        if args and args[0] in ('create','run'):
            args=(args[0],'--label','io.hull-slate.acceptance='+self.base.name,*args[1:])
        return subprocess.run(['podman', *args], capture_output=True, text=True,
                              timeout=kwargs.pop('timeout', 30), **kwargs)

    def session_names(self):
        listing = self.engine('ps', '--all', '--format', '{{.Names}}')
        self.assertEqual(listing.returncode, 0, listing.stderr)
        return [name for name in listing.stdout.splitlines()
                if name.startswith(self.project.name + '-')]

    def resolved_permissions(self, **env):
        result=subprocess.run([str(WRAPPER),'debug','agents'],env=self.env|{'OPENCODE_DISABLE_AUTOUPDATE':'1',
                              'OPENCODE_DISABLE_MODELS_FETCH':'1'}|env,
                              cwd=self.project,capture_output=True,text=True,timeout=120)
        self.assert_success(result)
        import json
        agents=json.loads(result.stdout[result.stdout.index('['):])
        return next(a for a in agents if a['id']=='build')['permissions']

    def test_tools_without_capabilities(self):
        result=self.shell('''git init -q repo && git -C repo -c user.name=t -c user.email=t@example.invalid commit -q --allow-empty -m x
! command -v openspec >/dev/null
bwrap --ro-bind / / --dev /dev --proc /proc --unshare-all true && echo BWRAP_OK
''')
        self.assert_success(result)
        self.assertIn('BWRAP_OK',result.stdout)

    def test_build_context(self):
        context=self.base/'context';context.mkdir()
        shutil.copyfile(ROOT/'.containerignore',context/'.containerignore')
        for name in ('unknown','.env','.git/config','auth.json','.local/state/token','opencode-entrypoint',
                     'nested/Containerfile','nested/opencode-entrypoint','nested/.containerignore',
                     'network/relay.py','network/mux.py','network/revisions.py','network/proxy.py',
                     'network/bin/hull-egress-guard','nested/network/relay.py'):
            path=context/name;path.parent.mkdir(parents=True,exist_ok=True);path.write_text('SYNTHETIC')
        recipe=context/'Containerfile'
        recipe.write_text('FROM '+IMAGE+'\nUSER root\nCOPY . /context\n'
                          'RUN test "$(find /context -type f | wc -l)" = 5 && test -f /context/Containerfile '
                          '&& test -f /context/.containerignore && test -f /context/network/relay.py '
                          '&& test -f /context/network/mux.py && test -f /context/network/revisions.py\n')
        iid=self.base/'context-iid'
        try:
            self.assert_success(self.engine('build','--no-cache','--iidfile',str(iid),str(context),timeout=180))
        finally:
            if iid.exists():self.engine('rmi','--force',iid.read_text().strip())
        recipe.write_text('FROM '+IMAGE+'\nCOPY opencode-entrypoint /must-not-exist\n')
        self.assertNotEqual(self.engine('build',str(context),timeout=90).returncode,0)

    def test_version(self):
        result=subprocess.run([str(WRAPPER),'--version'],env=self.env,cwd=self.project,
                              capture_output=True,text=True,timeout=60)
        self.assert_success(result)
        self.assertEqual(result.stdout.strip(), f'opencode v{OPENCODE_VERSION}')

    def test_yolo_resolved_permission(self):
        # The pinned OpenCode merges OPENCODE_CONFIG_CONTENT permissions after user rules.
        import json
        cfg=self.project/'opencode.json'
        cfg.write_text(json.dumps({'permissions':[
            {'action':'read','resource':'*','effect':'ask'},
            {'action':'shell','resource':'*','effect':'deny'},
        ]}))
        self.addCleanup(cfg.unlink, missing_ok=True)
        allow={'action':'*','resource':'*','effect':'allow'}
        deny={'action':'shell','resource':'*','effect':'deny'}
        with_yolo=self.resolved_permissions(HULL_SLATE_YOLO='1')
        without_yolo=self.resolved_permissions()
        self.assertGreater(len(with_yolo) - 1 - with_yolo[::-1].index(allow),
                           len(with_yolo) - 1 - with_yolo[::-1].index(deny))
        self.assertLess(len(without_yolo) - 1 - without_yolo[::-1].index(allow),
                        len(without_yolo) - 1 - without_yolo[::-1].index(deny))

    def test_opentui_renderer(self):
        env=self.env|{'TERM':'xterm-256color','OPENCODE_DISABLE_AUTOUPDATE':'1',
                      'OPENCODE_DISABLE_MODELS_FETCH':'1'}
        master,slave=pty.openpty()
        import fcntl, struct
        fcntl.ioctl(slave,termios.TIOCSWINSZ,struct.pack('HHHH',30,110,0,0))
        process=subprocess.Popen([str(WRAPPER)],cwd=self.project,env=env,
                                 stdin=slave,stdout=slave,stderr=slave,start_new_session=True)
        os.close(slave)
        output=bytearray(); deadline=time.monotonic()+20
        try:
            while time.monotonic()<deadline and process.poll() is None:
                if select.select([master],[],[],0.1)[0]:
                    try: chunk=os.read(master,65536)
                    except OSError as exc:
                        if exc.errno==errno.EIO:break
                        raise
                    output.extend(chunk)
                    if b'\x1b[6n' in chunk: os.write(master,b'\x1b[1;1R')
                    if b'\x1b[c' in chunk: os.write(master,b'\x1b[?1;2c')
            # Quit through the terminal, then let wrapper cleanup finish.
            if process.poll() is None:
                os.write(master,b'\x03');time.sleep(0.5);os.write(master,b'\x03')
            process.wait(timeout=24)
            self.assertIn(process.returncode,(0,130))
            transcript=output.decode(errors='replace')
            (ROOT/'.test-state/renderer-last.txt').write_text(transcript)
            self.assertIn('\x1b[',transcript,transcript)
            self.assertNotIn('Permission denied',transcript)
            self.assertNotIn('Failed to load',transcript)
            # OpenTUI draws its welcome prompt after initializing its renderer.
            self.assertIn('Ask anything',transcript,transcript[-12000:])
            self.assertIn('commands',transcript)
            print('OpenTUI welcome prompt observed; terminal quit status:',process.returncode)
            self.assertEqual(self.session_names(),[])
        finally:
            if process.poll() is None:
                process.send_signal(signal.SIGTERM);process.wait(timeout=24)
            os.close(master)


if __name__ == '__main__':
    unittest.main()
