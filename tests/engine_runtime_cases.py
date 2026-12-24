"""Shared session container engine runtime cases, run by every product.

The cases launch the checkout's own wrapper through the real profile, with
the product's variable names and images, against one real rootless engine.
"""
import hashlib
import json
import os
from pathlib import Path
import platform
import secrets
import select
import shutil
import subprocess
import sys
import tempfile
import time
import unittest
import uuid

sys.path.insert(0, str(Path(__file__).resolve().parent))
from sandbox_profile import REAL_PROFILE, REAL_ROOT, REAL_WRAPPER, real_env  # noqa: E402
sys.path.insert(0, str(REAL_ROOT / 'network'))
import agent_budgets  # noqa: E402

# A small local image the library copies into its store (pinned, already in the engine).
DEFAULT_SAMPLES = {
    'x86_64': 'docker.io/library/alpine@sha256:4982316723c1242097cdb63f1362899011d8f95168da8a619a774453b7d9e1c1',
    'aarch64': 'docker.io/library/alpine@sha256:b5ac4df5e99669dffdfe70f57cf3002dc86c84de66424814811c8c035428ed4a',
    'arm64': 'docker.io/library/alpine@sha256:b5ac4df5e99669dffdfe70f57cf3002dc86c84de66424814811c8c035428ed4a',
}
SAMPLE = os.environ.get('HULL_TEST_ENGINE_SAMPLE',
                        DEFAULT_SAMPLES.get(platform.machine(), DEFAULT_SAMPLES['x86_64']))
# The systemd cases' image (support-nested-systemd-containers, design D6): an image that starts
# /sbin/init, else the fixture built from its recipe on the pinned Rocky Linux 9 init image.
SYSTEMD_SAMPLE = os.environ.get('HULL_TEST_SYSTEMD_SAMPLE', '')
# The launch notice of an ineligible engine.
INELIGIBLE = 'systemd containers and explicit limits for nested containers are unavailable'
# Write each limit file of the cgroup namespace root back with its own value (never cgroup.kill
# or cgroup.freeze), as the session-engine qualification probe does.
LIMIT_PROBE = ('for f in memory.max memory.high pids.max cpu.max cgroup.max.descendants cgroup.max.depth; do '
               '[ -e /sys/fs/cgroup/$f ] || continue; v=$(cat /sys/fs/cgroup/$f); '
               'if { printf "%s\\n" "$v" > /sys/fs/cgroup/$f; } 2>/dev/null; then echo "limit=$f:writable"; '
               'else echo "limit=$f:denied"; fi; done')
IMAGE = os.environ.get(real_env('IMAGE'), REAL_PROFILE.image('agent', 'latest'))
ENGINE_IMAGE = os.environ.get(real_env('ENGINE_IMAGE'), REAL_PROFILE.image('engine', 'latest'))
ENABLED = os.environ.get('HULL_RUNTIME_TESTS') == '1'


def systemd_sample(test):
    """The systemd image of the runtime cases: the override, else the fixture built offline."""
    def exists(image):
        return not subprocess.run(['podman', 'image', 'exists', image], capture_output=True).returncode
    if SYSTEMD_SAMPLE:
        if not exists(SYSTEMD_SAMPLE):
            test.skipTest('prepare ' + SYSTEMD_SAMPLE + ' in the engine first')
        return SYSTEMD_SAMPLE
    arch = platform.machine()
    recipe_arch = {'x86_64': 'x86_64', 'aarch64': 'aarch64', 'arm64': 'aarch64'}.get(arch)
    if recipe_arch is None:
        test.skipTest('no systemd sample recipe for ' + arch)
    recipe_path = REAL_ROOT / 'tests' / f'systemd-sample.{recipe_arch}.Containerfile'
    recipe = recipe_path.read_bytes()
    tag = 'localhost/hull-test-systemd-sample:' + hashlib.sha256(recipe).hexdigest()[:16]
    if exists(tag):
        return tag
    base = next(line.split()[1] for line in recipe.decode().splitlines() if line.startswith('FROM '))
    if '@sha256:' not in base:
        test.skipTest('pin the base of ' + recipe_path.name + ' by digest (maintenance procedure in docs/validation.md)')
    if not exists(base):
        test.skipTest('prepare ' + base + ' in the engine first (maintenance procedure in docs/validation.md)')
    # No build step: an empty context and no network.
    with tempfile.TemporaryDirectory(dir=os.environ.get('HULL_TEST_STATE_ROOT')) as context:
        subprocess.run(['podman', 'build', '--pull=never', '--network=none', '--quiet', '--file', str(recipe_path),
                        '--tag', tag, context], check=True, capture_output=True, text=True, timeout=300)
    return tag


def engine_budgets(env):
    """Delegated controllers and process mechanism of the engine, by the launcher's rule."""
    def info(template):
        return subprocess.run(['podman', 'info', '--format', template], env=env, check=True,
                              capture_output=True, text=True, timeout=60).stdout.strip()
    delegated = agent_budgets.delegated(info('{{.Host.CgroupControllers}}'), info('{{.Host.CgroupManager}}'))
    return delegated, agent_budgets.process_mechanism(delegated, info('{{.Host.Kernel}}'))


def start_crowd(test, env, count):
    """A container of the caller holding count sleeping processes, removed at cleanup."""
    name = 'hull-test-crowd-' + uuid.uuid4().hex[:12]
    test.addCleanup(subprocess.run, ['podman', 'rm', '--force', '--time', '0', '--ignore', name],
                    env=env, capture_output=True, timeout=60)
    subprocess.run(['podman', 'run', '--detach', '--rm', '--name', name, '--userns=keep-id',
                    '--user', f'{os.getuid()}:{os.getgid()}', '--network=none', '--entrypoint', '/bin/sh', IMAGE,
                    '-c', f'i=0; while [ $i -lt {count} ]; do sleep 600 & i=$((i + 1)); done; wait'],
                   env=env, check=True, capture_output=True, text=True, timeout=60)
    deadline = time.monotonic() + 60
    while True:
        top = subprocess.run(['podman', 'top', name, 'pid'], env=env, capture_output=True, text=True, timeout=30)
        # The header line, the shell and its sleeping children.
        if len(top.stdout.splitlines()) >= count + 2 or time.monotonic() > deadline:
            break
        time.sleep(0.5)
    test.assertGreaterEqual(len(top.stdout.splitlines()), count + 2, top.stdout + top.stderr)
    return name


@unittest.skipUnless(ENABLED, 'set HULL_RUNTIME_TESTS=1 to use a real rootless engine')
class SessionEngineTests(unittest.TestCase):
    """The session container engine on a real rootless engine (session-container-engine)."""

    @classmethod
    def setUpClass(cls):
        for image in (ENGINE_IMAGE, SAMPLE):
            if subprocess.run(['podman', 'image', 'exists', image], capture_output=True).returncode:
                raise unittest.SkipTest('prepare ' + image + ' in the engine first')
        cls.sample_id = subprocess.run(['podman', 'image', 'inspect', '--format', '{{.Id}}', SAMPLE],
                                       capture_output=True, text=True, check=True).stdout.strip()

    def setUp(self):
        workspace_root = Path(os.environ.get('HULL_TEST_STATE_ROOT', str(REAL_ROOT / '.test-state')))
        workspace_root.mkdir(parents=True, exist_ok=True)
        self.base = Path(tempfile.mkdtemp(prefix='engine-', dir=workspace_root)).resolve()
        self.addCleanup(shutil.rmtree, self.base, True)
        self.project = self.base / f'project-{secrets.token_hex(3)}'
        self.project.mkdir()
        # Bind sources (the session's hosts file, the store) must exist at the same
        # path for the engine service: the disposable runner supplies a native volume.
        self.native = Path(tempfile.mkdtemp(prefix='hull-engine-', dir=os.environ.get('HULL_TEST_STATE_ROOT'))).resolve()
        self.addCleanup(shutil.rmtree, self.native, True)
        self.host_home = self.native / 'home'
        self.host_home.mkdir(mode=0o700)
        self.env = {'PATH': os.environ['PATH'], 'HOME': str(self.host_home), 'TMPDIR': str(self.native),
                    real_env('NETWORK'): 'unrestricted', real_env('MAINTENANCE'): '1',
                    real_env('IMAGE'): IMAGE, real_env('ENGINE_IMAGE'): ENGINE_IMAGE,
                    real_env('STATE_DIR'): str(self.native / 'state')}
        for key in ('CONTAINER_HOST', 'XDG_RUNTIME_DIR'):
            if os.environ.get(key):
                self.env[key] = os.environ[key]
        self.add_image('sample', 'localhost/hull-test-sample:1')

    def toolchain(self, *args):
        # Operator recipes stay outside the directory the command runs from.
        result = subprocess.run([sys.executable, '-I', str(REAL_ROOT / 'setup/toolchains.py'), *args], env=self.env,
                                cwd=self.project, capture_output=True, text=True, timeout=300)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        return result

    def add_image(self, name, reference, image_id=None):
        recipe = self.native / (name + '.json')
        image_id = image_id or self.sample_id
        recipe.write_text(json.dumps({
            'schema': 2, 'name': name, 'version': '1', 'default': False,
            'images': [{'local': 'sha256:' + image_id.removeprefix('sha256:'), 'name': reference}],
            'check': ['podman', 'run', '--rm', '--network=none', reference, 'true']}))
        self.toolchain('add', str(recipe))
        self.addCleanup(subprocess.run, [sys.executable, '-I', str(REAL_ROOT / 'setup/toolchains.py'), 'remove', name],
                        env=self.env, cwd=self.project, capture_output=True, timeout=300)

    def shell(self, script, timeout=180, **overrides):
        return subprocess.run(['bash', str(REAL_WRAPPER), '--hull-shell'], cwd=self.project, env=self.env | overrides,
                              input='set -Eeuo pipefail\n' + script, text=True, capture_output=True, timeout=timeout)

    def assert_success(self, result):
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)

    def engines(self):
        listing = subprocess.run(['podman', 'ps', '--all', '--filter', 'label=hull-engine.owner',
                                  '--format', '{{.Names}}'], env=self.env,
                                 capture_output=True, text=True, check=True).stdout
        return [name for name in listing.split() if name.startswith(self.project.name + '-engine-')]

    def test_session_engine_runs_library_images_inside_the_session_boundaries(self):
        # session-container-engine: Loopback endpoint / Library images run offline from a read-only store /
        # Nested containers have private process and host-name views / Engine mounts only the workspace /
        # Engine carries no secrets / Session-owned engine storage.
        result = self.shell(r"""
test "$CONTAINER_HOST" = tcp://127.0.0.1:2375
test "$DOCKER_HOST" = tcp://127.0.0.1:2375
test ! -S /run/podman/podman.sock
test "$(podman info --format '{{.Host.Security.Rootless}}')" = true
view=$(podman run --rm --network=none localhost/hull-test-sample:1 sh -c \
  'echo "$(cat /proc/1/comm) $(ls /proc | grep -c "^[0-9]") $(cat /proc/sys/kernel/hostname) $(ls -A /run/secrets 2>/dev/null | wc -l)"')
set -- $view
test "$1" = sh && test "$2" -le 4 && test "$3" != "$(cat /proc/sys/kernel/hostname)" && test "$4" = 0
echo "NESTED_VIEW $view"
podman run --rm --network=none -v "$PWD:$PWD" -w "$PWD" localhost/hull-test-sample:1 sh -c 'echo nested > nested-file'
test "$(stat -c %u nested-file)" = "$(id -u)"
podman run --rm --network=none -v /etc:/outside:ro localhost/hull-test-sample:1 grep -q k8s-file /outside/containers/containers.conf
! podman rmi localhost/hull-test-sample:1
podman image exists localhost/hull-test-sample:1
# Builds and the extraction of new layers (pull, load) chroot (design D4).
mkdir .build-context && printf 'FROM localhost/hull-test-sample:1\nRUN echo built > /built\n' > .build-context/Containerfile
podman build --quiet --pull=never --tag localhost/hull-test-built:1 .build-context >/dev/null
test "$(podman run --rm --network=none localhost/hull-test-built:1 cat /built)" = built
podman save --quiet --output .built.tar localhost/hull-test-built:1
podman rmi localhost/hull-test-built:1 >/dev/null
podman load --quiet --input .built.tar >/dev/null
podman image exists localhost/hull-test-built:1
rm -rf .build-context .built.tar
echo ENGINE_SESSION_OK
""")
        self.assert_success(result)
        self.assertIn('ENGINE_SESSION_OK', result.stdout)
        self.assertEqual((self.project / 'nested-file').stat().st_uid, os.getuid())
        self.assertEqual(self.engines(), [])

    def test_exec_sessions_release_their_engine_tasks(self):
        # session-container-engine: Prompt cleanup of finished exec sessions.
        result = self.shell(r"""
sample=localhost/hull-test-sample:1
podman run --detach --name exec-target --network=none "$sample" sleep 300 >/dev/null
trap 'podman rm --force --time 0 exec-target >/dev/null' EXIT

count_conmon() {
    # Each probe includes its own monitor. The target stays up across the counts.
    podman run --rm --network=none --pid=host "$sample" sh -c \
        'grep -l -x conmon /proc/[0-9]*/comm 2>/dev/null | wc -l'
}
before=$(count_conmon)
test "$before" -ge 2
echo "CONMON_BASELINE $before"

status=0
podman exec exec-target sh -c 'exit 3' || status=$?
echo "EXEC_STATUS $status"
test "$status" -eq 3
for ((i = 0; i < 40; i++)); do
    podman exec exec-target true
done

deadline=$((SECONDS + 30))
while ((SECONDS < deadline)); do
    after=$(count_conmon)
    if ((after <= before)); then
        echo "CONMON_RELEASED $after"
        exit 0
    fi
    sleep 1
done
echo "conmon count stayed at $after (baseline $before)" >&2
exit 1
""")
        self.assert_success(result)
        self.assertIn('EXEC_STATUS 3\n', result.stdout)
        self.assertIn('CONMON_RELEASED ', result.stdout)
        self.assertEqual(self.engines(), [])

    def test_engine_process_rlimit_counts_per_container(self):
        # set-process-limits-inside-containers, design D4: on the rlimit fallback, an engine
        # session starts and runs a nested container beside a container holding more
        # processes than its budget. A limit applied at creation would count that container.
        if engine_budgets(self.env)[1] != 'rlimit':
            self.skipTest('the engine does not use the process rlimit fallback')
        start_crowd(self, self.env, 520)
        result = self.shell('test "$(grep "^Max processes" /proc/self/limits | tr -s " " | cut -d" " -f3,4)" = "512 512"\n'
                            'podman run --rm --network=none localhost/hull-test-sample:1 true\n'
                            'echo NESTED_BESIDE_CROWD_OK\n', **{real_env('PIDS_LIMIT'): '512'})
        self.assert_success(result)
        self.assertIn('NESTED_BESIDE_CROWD_OK', result.stdout)
        self.assertIn('container engine process budget enforced through the process rlimit (460 tasks', result.stderr)
        self.assertEqual(self.engines(), [])

    def test_engine_without_library_images(self):
        # session-container-engine: Library without images / Empty image store at launch.
        self.toolchain('remove', 'sample')
        result = self.shell('test "$CONTAINER_HOST" = tcp://127.0.0.1:2375\n'
                            'test "$DOCKER_HOST" = tcp://127.0.0.1:2375\n'
                            'test -z "$(podman images --quiet)"\necho ENGINE_WITHOUT_IMAGES_OK\n')
        self.assert_success(result)
        self.assertIn('ENGINE_WITHOUT_IMAGES_OK', result.stdout)
        self.assertEqual(self.engines(), [])

    def test_first_image_added_during_a_session(self):
        # session-container-engine: First image added during a session / New library.
        self.env[real_env('TOOLCHAINS_DIR')] = str(self.native / 'new-library')
        marker = self.project / '.image-added'
        session = subprocess.Popen(['bash', str(REAL_WRAPPER), '--hull-shell'], cwd=self.project, env=self.env,
                                   stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
        self.addCleanup(lambda: session.poll() is None and session.kill())
        session.stdin.write(r"""set -Eeuo pipefail
test -z "$(podman images --quiet)"
echo EMPTY_STORE_READY
while [ ! -e .image-added ]; do sleep 0.2; done
podman run --rm --network=none localhost/hull-test-first:1 true
echo FIRST_IMAGE_OK
""")
        session.stdin.close()
        session.stdin = None
        self.assertEqual(session.stdout.readline().strip(), 'EMPTY_STORE_READY',
                         session.stderr.read() if session.poll() is not None else '')
        self.assertTrue((self.native / 'new-library/.images/storage/overlay-images/images.lock').is_file())
        self.add_image('first', 'localhost/hull-test-first:1')
        marker.touch()
        stdout, stderr = session.communicate(timeout=180)
        self.assertEqual(session.returncode, 0, stdout + stderr)
        self.assertIn('FIRST_IMAGE_OK', stdout)
        self.assertEqual(self.engines(), [])

    def test_engine_without_the_library(self):
        # session-container-engine: Library mount disabled / Engine without the library.
        result = self.shell('test ! -e /toolchains\n'
                            'test "$CONTAINER_HOST" = tcp://127.0.0.1:2375\n'
                            '! podman image exists localhost/hull-test-sample:1\n'
                            'test -z "$(podman images --quiet)"\necho ENGINE_WITHOUT_LIBRARY_OK\n',
                            **{real_env('TOOLCHAINS'): '0'})
        self.assert_success(result)
        self.assertIn('ENGINE_WITHOUT_LIBRARY_OK', result.stdout)
        self.assertEqual(self.engines(), [])

    def test_no_engine_when_disabled(self):
        # session-container-engine: Engine disabled for one launch.
        session = subprocess.Popen(['bash', str(REAL_WRAPPER), '--hull-shell'], cwd=self.project,
                                   env=self.env | {real_env('ENGINE'): '0'}, stdin=subprocess.PIPE,
                                   stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
        self.addCleanup(lambda: session.poll() is None and session.kill())
        session.stdin.write('set -Eeuo pipefail\ntest -z "${CONTAINER_HOST+x}${DOCKER_HOST+x}"\n'
                            'echo NO_ENGINE_READY\nread -r _\necho NO_ENGINE_OK\n')
        session.stdin.flush()
        self.assertEqual(session.stdout.readline().strip(), 'NO_ENGINE_READY',
                         session.stderr.read() if session.poll() is not None else '')
        self.assertEqual(self.engines(), [])
        stdout, stderr = session.communicate('\n', timeout=180)
        self.assertEqual(session.returncode, 0, stdout + stderr)
        self.assertIn('NO_ENGINE_OK', stdout)
        self.assertNotIn('container engine', stderr)

    def eligibility(self):
        """The engine's delegation as a session launch reports it: None when delegated, else the reason."""
        result = self.shell('echo ELIGIBILITY_PROBE\n')
        self.assert_success(result)
        notice = next((line for line in result.stderr.splitlines() if INELIGIBLE in line), None)
        return None if notice is None else notice.split(INELIGIBLE + ': ', 1)[-1]

    def test_systemd_runs_in_nested_containers(self):
        # support-nested-systemd-containers: Systemd in nested containers / Unit and journal; the
        # README's systemd commands, as written, with the sample image.
        sample = systemd_sample(self)
        reason = self.eligibility()
        if reason is not None:
            self.skipTest('the engine is ineligible: ' + reason)
        image_id = subprocess.run(['podman', 'image', 'inspect', '--format', '{{.Id}}', sample],
                                  capture_output=True, text=True, check=True).stdout.strip()
        self.add_image('systemd', 'localhost/hull-test-systemd:1', image_id)
        result = self.shell(r"""
podman run --detach --name target --systemd=always localhost/hull-test-systemd:1 >/dev/null
# The README's wait: is-system-running --wait needs D-Bus, which an init image may lack.
if ! podman exec target timeout 120 sh -c 'until systemctl is-system-running | grep -qE "^(running|degraded)$"; do sleep 1; done'; then
  echo "SYSTEM_STATE $(podman exec target systemctl is-system-running || true)"
  podman exec target systemctl --failed --no-pager || true
  exit 1
fi
echo "SYSTEM_STATE $(podman exec target systemctl is-system-running || true)"
podman exec target systemd-run --unit=probe --property=Type=oneshot /bin/true
podman exec target systemd-run --unit=journaled --property=Type=oneshot --property=RemainAfterExit=yes \
  /bin/sh -c 'echo journaled-output'
test "$(podman exec target systemctl is-active journaled)" = active
podman exec target journalctl -u journaled --no-pager -o cat | grep -q journaled-output
podman rm --force --time 0 target >/dev/null
echo SYSTEMD_OK
""", timeout=300)
        self.assert_success(result)
        self.assertIn('SYSTEMD_OK', result.stdout)
        self.assertNotIn(INELIGIBLE, result.stderr)
        self.assertEqual(self.engines(), [])

    def test_engine_cgroup_delegation_in_sessions(self):
        # support-nested-systemd-containers: Delegated engine cgroup subtree / Explicit limits for
        # nested containers / Engine startup step / Ineligible engines are announced.
        # align-nested-task-limit: Nested containers have no default task limit.
        reason = self.eligibility()
        if reason is not None:
            # An ineligible engine: the session starts, and nested limits fail.
            result = self.shell('! podman run --rm --network=none --memory=64m localhost/hull-test-sample:1 true\n'
                                'echo INELIGIBLE_SESSION_OK\n')
            self.assert_success(result)
            self.assertIn('INELIGIBLE_SESSION_OK', result.stdout)
            self.skipTest('the engine is ineligible: ' + reason)
        controllers = engine_budgets(self.env)[0]
        limited = 'memory' in controllers and 'pids' in controllers
        marker = self.project / '.inspected'
        session = subprocess.Popen(['bash', str(REAL_WRAPPER), '--hull-shell'], cwd=self.project, env=self.env,
                                   stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)

        def stop_session():
            if session.poll() is None:
                session.terminate()
                try:
                    session.wait(timeout=25)
                except subprocess.TimeoutExpired:
                    session.kill()
            session.communicate()
        self.addCleanup(stop_session)
        session.stdin.write(r"""set -Eeuo pipefail
own=$(podman run --rm --network=none --cgroupns=host localhost/hull-test-sample:1 cat /proc/self/cgroup)
case $own in 0::/engine|0::/) echo "NESTED_AT $own"; exit 1 ;; 0::/?*) echo "NESTED_OWN_CGROUP $own" ;; *) exit 1 ;; esac
podman run --rm --network=none --cgroupns=host --security-opt=unmask=ALL localhost/hull-test-sample:1 \
  sh -c '""" + LIMIT_PROBE.replace("'", "'\\''") + r"""' | sed 's/^/NESTED_/'
if limits=$(podman run --rm --network=none --memory=64m --pids-limit=32 localhost/hull-test-sample:1 \
    sh -c 'echo "$(cat /sys/fs/cgroup/memory.max) $(cat /sys/fs/cgroup/pids.max)"' 2>&1); then
  echo "NESTED_LIMITS $limits"
else
  echo "NESTED_LIMITS refused"
fi
podman run --rm --network=none localhost/hull-test-sample:1 \
  sh -c 'if [ -e /sys/fs/cgroup/pids.max ]; then echo "NESTED_DEFAULT_PIDS $(cat /sys/fs/cgroup/pids.max)"; else echo "NESTED_DEFAULT_PIDS absent"; fi'
echo SESSION_READY
while [ ! -e .inspected ]; do sleep 0.2; done
echo DELEGATION_SESSION_OK
""")
        session.stdin.close()
        session.stdin = None
        ready = []
        for line in session.stdout:
            ready.append(line.strip())
            if line.strip() == 'SESSION_READY':
                break
        self.assertIn('SESSION_READY', ready, '\n'.join(ready) + (session.stderr.read() if session.poll() else ''))
        # No engine process runs as root, and none holds CHOWN outside its bounding set in the
        # engine's user namespace. Rootless Podman re-executes some of its processes in a user
        # namespace of its own, where they hold every capability of that namespace only.
        engine = self.engines()
        self.assertEqual(len(engine), 1, engine)
        listing = subprocess.run(['podman', 'exec', '--user', 'podman', engine[0], 'sh', '-c',
                                  'init=$(readlink /proc/1/ns/user); for p in /proc/[0-9]*; do '
                                  '[ "$(readlink "$p/ns/user" 2>/dev/null)" = "$init" ] || continue; '
                                  'grep -E "^(Uid|CapPrm|CapEff|CapAmb):" "$p/status" 2>/dev/null '
                                  '| tr -s "\t" " " | tr "\n" " "; echo; done'],
                                 env=self.env, capture_output=True, text=True, timeout=60)
        self.assertEqual(listing.returncode, 0, listing.stderr)
        processes = [line.split() for line in listing.stdout.splitlines() if line.strip()]
        self.assertTrue(processes)
        for fields in processes:
            with self.subTest(process=' '.join(fields)):
                self.assertNotEqual(fields[fields.index('Uid:') + 1], '0')
                for name in ('CapPrm:', 'CapEff:', 'CapAmb:'):
                    self.assertFalse(int(fields[fields.index(name) + 1], 16) & 1, 'CAP_CHOWN in ' + name)
        marker.touch()
        stdout, stderr = session.communicate(timeout=180)
        self.assertEqual(session.returncode, 0, stdout + stderr)
        output = '\n'.join(ready) + '\n' + stdout
        self.assertIn('DELEGATION_SESSION_OK', output)
        self.assertNotIn(INELIGIBLE, stderr)
        self.assertIn('NESTED_OWN_CGROUP 0::/', output)
        nested = [line[len('NESTED_limit='):] for line in output.splitlines() if line.startswith('NESTED_limit=')]
        self.assertGreaterEqual(len(nested), 2, output)
        self.assertTrue(all(result.endswith(':denied') for result in nested), nested)
        self.assertIn('NESTED_LIMITS 67108864 32' if limited else 'NESTED_LIMITS refused', output)
        self.assertIn('NESTED_DEFAULT_PIDS max' if 'pids' in controllers else 'NESTED_DEFAULT_PIDS absent', output)
        self.assertEqual(self.engines(), [])

    def test_live_image_and_isolated_concurrent_sessions(self):
        # session-container-engine: Image added during a session / Two sessions.
        marker = self.project / '.image-added'
        first = subprocess.Popen(['bash', str(REAL_WRAPPER), '--hull-shell'], cwd=self.project, env=self.env,
                                 stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)

        def stop_first():
            if first.poll() is None:
                first.terminate()
                try:
                    first.wait(timeout=25)
                except subprocess.TimeoutExpired:
                    first.kill()
            first.communicate()
        self.addCleanup(stop_first)
        first.stdin.write(r"""set -Eeuo pipefail
podman run -d --name first-session-marker --network=none localhost/hull-test-sample:1 sleep 120 >/dev/null
echo FIRST_READY
while [ ! -e .image-added ]; do sleep 0.2; done
podman run --rm --network=none localhost/hull-test-live:1 true
echo LIVE_IMAGE_OK
podman rm -f -t 0 first-session-marker >/dev/null
""")
        first.stdin.close()
        first.stdin = None
        ready, _, _ = select.select([first.stdout], [], [], 60)
        self.assertTrue(ready, 'first session did not report readiness')
        self.assertEqual(first.stdout.readline().strip(), 'FIRST_READY',
                         first.stderr.read() if first.poll() is not None else '')
        second = self.shell('! podman container exists first-session-marker\n'
                            'test -z "$(podman ps --all --quiet)"\necho SECOND_ISOLATED\n')
        self.assert_success(second)
        self.add_image('live', 'localhost/hull-test-live:1')
        marker.touch()
        stdout, stderr = first.communicate(timeout=180)
        self.assertEqual(first.returncode, 0, stdout + stderr)
        self.assertIn('LIVE_IMAGE_OK', stdout)
        self.assertEqual(self.engines(), [])
