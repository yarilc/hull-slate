"""Copyability guard rails for the shared sandbox components.

``network/``, ``setup/`` and the shared tests are copied unchanged between
wrappers. They must not contain agent identifiers; every agent-specific value
comes from ``agent/profile.json``. The thin entry script and the shared
launcher core run every wrapper; ``agent/launcher.sh`` and the agent image stay
per agent and must agree with the profile.
"""
from pathlib import Path
import ast
import re
import json
import shutil
import subprocess
import sys
import tempfile
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parent))
# Alignment checks the checkout itself: its shared files, its wrapper and its image.
from sandbox_profile import PROFILE as FIXTURE_PROFILE, REAL_PROFILE as PROFILE, REAL_ROOT as ROOT
import agent_profile
import spec_alignment

SHARED_DIRECTORIES = ('.github', 'network', 'setup', 'launcher')
SHARED_TESTS = (
    'tests/sandbox_profile.py', 'tests/engine_runtime_cases.py', 'tests/common_runtime_cases.py', 'tests/test_alignment.py', 'tests/spec_alignment.py', 'tests/test_agent_profile.py',
    'tests/test_network_policy.py', 'tests/test_mux.py', 'tests/test_tls_client_hello.py',
    'tests/test_tls_proxy.py', 'tests/test_platform.py', 'tests/test_qualification.py',
    'tests/test_guard.py', 'tests/test_setup.py', 'tests/test_network_feasibility.py',
    'tests/guard_bind_fixture.py', 'tests/guard_mux_fixture.py', 'tests/guard_runtime_fixture.py',
    'tests/guard_terminal_probe.py', 'tests/guard_syscall_mock.c', 'tests/idle_mux_fixture.py', 'tests/mux_failure_fixture.py',
    'tests/mux_fault_boundary.py', 'tests/network_fixture.py', 'tests/proxy_budget_fixture.py',
    'tests/tls_binding_fixture.py', 'tests/test_session.py', 'tests/test_toolchains.py', 'tests/test_engine.py',
    'tests/test_mirror_profiles.py', 'tests/test_dependency_mirror.py', 'tests/test_acl.py', 'tests/test_netlog.py',
    'tests/test_cache.py',
    'tests/fixtures/agent/profile.json', 'tests/fixtures/agent/policies/default.json',
    'tests/fixtures/shell-agent/profile.json', 'tests/fixtures/shell-agent/policies/default.json',
    'tests/fixtures/agent/launcher.sh', 'tests/fixtures/shell-agent/launcher.sh', 'tests/fake_podman.py',
    # The fixtures' agent help and its rendered files: a wrapper has no renderer to produce them.
    # Enumerated literally so tools/propagate.py can read this inventory from a tag
    # with ast.literal_eval; a comprehension here breaks shared_set on that tag.
    'tests/fixtures/agent/help.txt',
    'tests/fixtures/agent/help/main.txt', 'tests/fixtures/agent/help/toolchain.txt',
    'tests/fixtures/agent/help/mirror.txt', 'tests/fixtures/agent/help/acl.txt',
    'tests/fixtures/agent/help/netlog.txt', 'tests/fixtures/agent/help/cache.txt',
    'tests/fixtures/shell-agent/help.txt',
    'tests/fixtures/shell-agent/help/main.txt', 'tests/fixtures/shell-agent/help/toolchain.txt',
    'tests/fixtures/shell-agent/help/mirror.txt', 'tests/fixtures/shell-agent/help/acl.txt',
    'tests/fixtures/shell-agent/help/netlog.txt', 'tests/fixtures/shell-agent/help/cache.txt',
    'tests/test_launcher.py', 'tests/test_windows_bootstrap.py', 'tests/test_windows_enter.py',
    'tests/test_macos_launcher.py', 'tests/test_release_packaging.py',
    'tests/windows/shim_tests.ps1',
    'tests/systemd-sample.x86_64.Containerfile', 'tests/systemd-sample.aarch64.Containerfile',
)
FIXTURE_FILES = 'tests/fixtures/'
MANIFEST_FILE = 'openspec/reference-requirements.json'
EXCEPTIONS_FILE = 'openspec/reference-exceptions.json'
REFERENCE_COPY = 'tests/test_reference_copy.py'
CLASSES_FILE = 'tools/spec-classes.json'
SKIPPED_PARTS = ('__pycache__', 'bin')
# The privacy policy must exclude the family guidance file named by the
# packaging contract. Allow only the reviewed declaration in that checker.
ALLOWED = frozenset({
    ('.github/scripts/privacy.py',
     'REPOSITORY_RECORDS = frozenset({"docs/validation.md", "AGENTS.md", "CL'
     'AUDE.md", "release-smoke.json"})'),
})
# The family reserved-path table (toolchain-state, design D6) must name every
# product and its home paths, which are agent identifiers. It is the one shared
# file the identifier scan skips; FamilyTableAlignment guards its content.
FAMILY_TABLE = 'setup/family-paths.json'
UNSCANNED = frozenset({FAMILY_TABLE})
NEUTRAL = ('/opt/hull-egress', '/run/hull-egress', 'hull-egress-guard')
HELPER_OPERATIONS = ('prepare', 'start', 'agent-args', 'stop')
# In-line restricted lifecycle that belongs to network/session.py, never to a wrapper.
INLINE_LIFECYCLE = (
    r'network/control\.py', r'network/platform_check\.py', r'proxy_hardening\.py',
    r'hull-egress-guard', r'/opt/hull-egress', r'/run/hull-egress',
    r'--pids-limit=128', r'transport/ready', r'EGRESS_PROFILE=',
)


def inline_lifecycle(text):
    return [pattern for pattern in INLINE_LIFECYCLE if re.search(pattern, text)]


def shared_files(root):
    for directory in SHARED_DIRECTORIES:
        for path in sorted((root / directory).rglob('*')):
            if path.is_file() and not any(part in SKIPPED_PARTS for part in path.relative_to(root).parts):
                yield path
    for name in SHARED_TESTS:
        yield root / name


def sibling_identifiers(root):
    """Identifiers of the wrapper checkouts next to this one, which shared files must not name either."""
    identifiers = set()
    for path in sorted(root.parent.glob('*/' + agent_profile.PROFILE)):
        if path.parent.parent.resolve() != root.resolve():
            # Only the identifiers: a sibling on another tag may not validate against this checkout's rules.
            identifiers.update(json.loads(path.read_text())['identifiers'])
    return sorted(identifiers)


def violations(root, identifiers):
    pattern = re.compile('|'.join(map(re.escape, identifiers)), re.IGNORECASE)
    found = []
    for path in shared_files(root):
        relative = str(path.relative_to(root))
        if relative in UNSCANNED:
            continue
        for number, line in enumerate(path.read_text(errors='replace').splitlines(), 1):
            if pattern.search(line) and (relative, line.strip()) not in ALLOWED:
                found.append(f'{relative}:{number}: {line.strip()[:120]}')
    return found


# Shared tests that may read the checkout's own profile: the profile view
# itself, the checkout checks, and the qualification gate run through the
# checkout's wrapper. Every other shared test uses the fixture profile.
REAL_READERS = ('tests/sandbox_profile.py', 'tests/engine_runtime_cases.py', 'tests/common_runtime_cases.py',
                'tests/test_alignment.py', 'tests/test_agent_profile.py', 'tests/test_qualification.py')
REAL_NAMES = re.compile(r'\bREAL_(?:ROOT|PROFILE|WRAPPER|POLICY_FILE)\b|\breal_env\b')
NEUTRAL_NAME = re.compile(r'\bHULL_[A-Z0-9_]+')


def real_profile_readers(root):
    return [name for name in SHARED_TESTS if name.endswith('.py') and name not in REAL_READERS
            and REAL_NAMES.search((root / name).read_text())]


def runtime_case_problems(root, module, class_name):
    """The checkout's test_runtime.py imports the shared case class and defines none."""
    name = 'tests/test_runtime.py'
    path = root / name
    try:
        tree = ast.parse(path.read_text())
    except (OSError, SyntaxError) as error:
        return [f'{name}: cannot read the shared {class_name} import: {error}']
    problems = []
    imported = any(isinstance(node, ast.ImportFrom) and node.level == 0
                   and node.module == module
                   and any(alias.name == class_name and alias.asname is None for alias in node.names)
                   for node in tree.body)
    if not imported:
        problems.append(f'{name} must import {class_name} from {module}')
    if any(isinstance(node, ast.ClassDef) and node.name == class_name for node in ast.walk(tree)):
        problems.append(f'{name} must not define its own {class_name}; import the shared class')
    return problems


def engine_runtime_case_problems(root):
    """The checkout's test_runtime.py imports the shared engine cases and defines none."""
    return runtime_case_problems(root, 'engine_runtime_cases', 'SessionEngineTests')


def common_runtime_case_problems(root):
    """The checkout's test_runtime.py imports the shared common cases and defines none."""
    return runtime_case_problems(root, 'common_runtime_cases', 'CommonRuntimeTests')


def neutral_collisions(root, prefix):
    """Neutral HULL_ names in shared files that fall inside the wrapper's own prefix."""
    names = {name for path in shared_files(root) for name in NEUTRAL_NAME.findall(path.read_text(errors='replace'))}
    return sorted(name for name in names if name.startswith(prefix + '_'))


def repository_files(root):
    """Tracked and new unignored files of a Git checkout, or every file of a plain copy."""
    listing = subprocess.run(['git', '-C', str(root), 'ls-files', '-z', '--cached', '--others', '--exclude-standard'],
                             capture_output=True, check=False)
    if listing.returncode == 0:
        return sorted(root / name for name in listing.stdout.decode().split('\0') if name and (root / name).is_file())
    return sorted(path for path in root.rglob('*') if path.is_file()
                  and not {'.git', '__pycache__'} & set(path.relative_to(root).parts))


def carriage_returns(root):
    """Text files with a carriage return; a file with a NUL byte counts as binary."""
    found = []
    for path in repository_files(root):
        data = path.read_bytes()
        if b'\r' in data and b'\0' not in data:
            found.append(str(path.relative_to(root)))
    return found


# Map (product, kind, path) to the exact reference tag that allows the difference.
# Remove the entry when the product adopts a later tag.
ADOPTION_PENDING = {}


def product_on_legacy_pin(checkout, pin):
    manifest = checkout / 'tests/test_reference_copy.py'
    if not manifest.is_file():
        return False
    match = re.search(r"^REFERENCE_TAG = '([^']+)'$", manifest.read_text(), re.M)
    return bool(match and match.group(1) == pin)


MOUNT_DESTINATION = re.compile(r'\$\{?(?:home|AGENT_HOME)\}?/([^:"\s}]+)')


def product_paths(root):
    """The (kind, home path) pairs a wrapper checkout declares: profile paths and agent_mounts destinations."""
    native = json.loads((root / agent_profile.PROFILE).read_text())['native']
    found = {('config', native['config_home'])} | {('shared_dirs', path) for path in native['shared_dirs']}
    found |= {('cache_dirs', item['path']) for item in native.get('cache_dirs', ())}
    found |= {('scratch_dirs', path) for path in native.get('scratch_dirs', ())}
    for line in (root / 'agent/launcher.sh').read_text().splitlines():
        if 'agent_mount_specs' in line:
            found |= {('agent_mounts', path) for path in MOUNT_DESTINATION.findall(line)}
    return found


def checkout_spec_problems(root, profile):
    """Problems of the checkout's spec alignment: a wrapper's manifest comparison or the reference's titles."""
    root = Path(root)
    if (root / REFERENCE_COPY).is_file():
        manifest_path = root / MANIFEST_FILE
        if not manifest_path.is_file():
            return [f'{root.name}: {MANIFEST_FILE} is missing']
        try:
            manifest = spec_alignment.load_manifest(manifest_path)
            exceptions = spec_alignment.load_exceptions(root / EXCEPTIONS_FILE)
            departures = spec_alignment.compare_checkout(root, profile, manifest, exceptions)
        except spec_alignment.SpecAlignmentError as error:
            return [f'{root.name}: {error}']
        problems = []
        for departure in departures:
            subject = departure.capability + (f': {departure.requirement}' if departure.requirement else '')
            problems.append(f'{root.name}: {departure.kind}: {subject}')
        return problems
    try:
        classes = spec_alignment.parse_classes(json.loads((root / CLASSES_FILE).read_text()))
        specs = spec_alignment.read_specs(root / 'openspec/specs')
    except (OSError, ValueError, spec_alignment.SpecAlignmentError) as error:
        return [f'{root.name}: {CLASSES_FILE}: {error}']
    problems = []
    for capability in sorted(capability for capability, kind in classes.items() if kind == 'product'):
        if capability not in specs:
            problems.append(f'{root.name}: {capability}: no main spec')
            continue
        _, duplicates = spec_alignment.normalized_requirements(specs[capability], profile)
        for title in sorted(set(duplicates)):
            problems.append(f'{root.name}: {capability}: duplicate requirement title {title!r}')
    return problems


def family_differences(root, own_name, table, pending):
    """Compare the family table with the checkouts beside root.

    Returns (differences, skipped products, pending entries in use).
    """
    differences, skipped, used = [], [], set()
    for product, listed in sorted(table.items()):
        checkout = root if product == own_name else root.parent / product
        if not (checkout / agent_profile.PROFILE).is_file():
            skipped.append(product)
            continue
        expected = {('config', listed['config'])} | {
            (kind, path) for kind in ('shared_dirs', 'cache_dirs', 'scratch_dirs', 'agent_mounts')
            for path in listed.get(kind, ())
        }
        declared = product_paths(checkout)
        for kind, path in sorted(expected ^ declared):
            entry = (product, kind, path)
            if entry in pending and product_on_legacy_pin(checkout, pending[entry]):
                used.add(entry)
                continue
            where = 'declared by the checkout but missing from' if (kind, path) in declared else \
                'listed in but not declared by the checkout, compared with'
            differences.append(f'{product}: {kind} {path} is {where} {FAMILY_TABLE}')
    # A Hull sibling with a valid profile must be in the table: otherwise a new
    # wrapper's reserved paths silently escape toolchain conflict detection.
    for path in sorted(root.parent.glob('*/' + agent_profile.PROFILE)):
        name = path.parents[1].name
        if name in table or name == own_name:
            continue
        try:
            profile = json.loads(path.read_text())
            # A checkout beside this one is a family product only when its
            # profile names the directory: excluded are release copies and
            # other directories that happen to hold a profile.
            if profile.get('name') != name or not isinstance(profile.get('native', {}).get('config_home'), str):
                continue
        except (OSError, ValueError, KeyError, TypeError):
            continue
        differences.append(f'{name} has a profile but is missing from {FAMILY_TABLE}')
    if own_name not in table:
        differences.append(f'{own_name} is missing from {FAMILY_TABLE}')
    return differences, skipped, used


class FamilyTableAlignment(unittest.TestCase):
    """toolchain-state, "Family reserved-path table": the table matches every product checkout present."""

    def test_family_table_matches_the_products(self):
        table = json.loads((ROOT / FAMILY_TABLE).read_text())['products']
        differences, skipped, used = family_differences(ROOT, PROFILE.name, table, ADOPTION_PENDING)
        for product in skipped:
            print(f'{FAMILY_TABLE}: skipped {product}, no checkout beside this one', file=sys.stderr)
        for entry in sorted(used):
            print(f'{FAMILY_TABLE}: pending for {entry[0]}: {entry[2]} ({ADOPTION_PENDING[entry]})', file=sys.stderr)
        self.assertEqual(differences, [])
        # Only the reference publishes the table, so only there a stale entry fails.
        if (ROOT / 'tools/propagate.py').is_file():
            stale = sorted(entry for entry in ADOPTION_PENDING
                           if entry not in used and entry[0] not in skipped and
                           product_on_legacy_pin(ROOT.parent / entry[0], ADOPTION_PENDING[entry]))
            self.assertEqual(stale, [], 'remove these ADOPTION_PENDING entries: the products no longer need them')

    def test_family_differences_are_reported(self):
        with tempfile.TemporaryDirectory() as directory:
            base = Path(directory)

            def checkout(name, config, shared=(), mounts=(), cache=(), scratch=()):
                (base / name / 'agent').mkdir(parents=True, exist_ok=True)
                native = {'config_home': config, 'shared_dirs': list(shared)}
                if cache:
                    native['cache_dirs'] = [{'path': item, 'exec': False} for item in cache]
                if scratch:
                    native['scratch_dirs'] = list(scratch)
                (base / name / agent_profile.PROFILE).write_text(json.dumps({'name': name, 'native': native}))
                specs = ' '.join(f'"ro:/src:$home/{path}"' for path in mounts)
                (base / name / 'agent/launcher.sh').write_text(f'agent_mounts() {{\n    agent_mount_specs=({specs})\n}}\n')
            table = {'one': {'config': '.one', 'shared_dirs': ['.cache/one'], 'cache_dirs': ['.local/share/one-cache'],
                             'scratch_dirs': ['.local/share/one/log'], 'agent_mounts': ['.npm']},
                     'two': {'config': '.two', 'shared_dirs': [], 'cache_dirs': [], 'scratch_dirs': [], 'agent_mounts': []},
                     'three': {'config': '.three', 'shared_dirs': [], 'cache_dirs': [], 'scratch_dirs': [], 'agent_mounts': []}}
            checkout('one', '.one', ['.cache/one'], ['.npm'], ['.local/share/one-cache'], ['.local/share/one/log'])
            checkout('two', '.two', ['.local/share/two'])
            differences, skipped, used = family_differences(base / 'one', 'one', table, {})
            self.assertEqual(skipped, ['three'])
            self.assertEqual(differences, [f'two: shared_dirs .local/share/two is declared by the checkout but '
                                           f'missing from {FAMILY_TABLE}'])
            self.assertEqual(used, set())
            pending = {('two', 'shared_dirs', '.local/share/two'): 'hull-ref-1'}
            (base / 'two/tests').mkdir()
            (base / 'two/tests/test_reference_copy.py').write_text("REFERENCE_TAG = 'hull-ref-1'\n")
            self.assertEqual(family_differences(base / 'one', 'one', table, pending)[0::2],
                             ([], set(pending)))
            checkout('two', '.two', ['.local/share/two'], cache=['.cache/two'], scratch=['.local/state/two-tmp'])
            guest_diffs = family_differences(base / 'one', 'one', table, pending)[0]
            self.assertEqual(guest_diffs, [
                f'two: cache_dirs .cache/two is declared by the checkout but missing from {FAMILY_TABLE}',
                f'two: scratch_dirs .local/state/two-tmp is declared by the checkout but missing from {FAMILY_TABLE}',
            ])
            checkout('two', '.two', ['.local/share/two'])
            table['one']['agent_mounts'] = []
            self.assertIn('one: agent_mounts .npm is declared by the checkout',
                          family_differences(base / 'one', 'one', table, pending)[0][0])
            table['one']['agent_mounts'] = ['.npm', '.gitconfig']
            self.assertIn('one: agent_mounts .gitconfig is listed in but not declared',
                          family_differences(base / 'one', 'one', table, pending)[0][0])
            self.assertEqual(family_differences(base / 'one', 'four', table, pending)[0][-1],
                             f'four is missing from {FAMILY_TABLE}')

    def test_unlisted_sibling_is_reported(self):
        with tempfile.TemporaryDirectory() as directory:
            base = Path(directory)

            def checkout(name, config):
                (base / name / 'agent').mkdir(parents=True, exist_ok=True)
                (base / name / agent_profile.PROFILE).write_text(json.dumps(
                    {'name': name, 'native': {'config_home': config, 'shared_dirs': []}}))
                (base / name / 'agent/launcher.sh').write_text(
                    'agent_mounts() {\n    agent_mount_specs=()\n}\n')

            checkout('one', '.one')
            checkout('two', '.two')
            table = {'one': {'config': '.one', 'shared_dirs': [], 'agent_mounts': []}}
            differences, _, _ = family_differences(base / 'one', 'one', table, {})
            self.assertEqual(differences, [f'two has a profile but is missing from {FAMILY_TABLE}'])

    def test_pending_exception_follows_the_legacy_pin(self):
        table = {'one': {'config': '.one'}}
        pending = {
            ('one', 'shared_dirs', '.local/share/one'): 'hull-ref-1',
            ('one', 'agent_mounts', '.cache/one'): 'hull-ref-1',
        }
        with tempfile.TemporaryDirectory() as directory:
            checkout = Path(directory) / 'one'
            (checkout / 'agent').mkdir(parents=True)
            native = {'config_home': '.one', 'shared_dirs': ['.local/share/one']}
            (checkout / agent_profile.PROFILE).write_text(json.dumps({'name': 'one', 'native': native}))
            (checkout / 'agent/launcher.sh').write_text('agent_mount_specs=("ro:/src:$home/.cache/one")\n')
            manifest = checkout / 'tests/test_reference_copy.py'
            manifest.parent.mkdir()
            manifest.write_text("REFERENCE_TAG = 'hull-ref-1'\n")
            self.assertEqual(family_differences(checkout, 'one', table, pending),
                             ([], [], set(pending)))

            expected = [
                f'one: agent_mounts .cache/one is declared by the checkout but missing from {FAMILY_TABLE}',
                f'one: shared_dirs .local/share/one is declared by the checkout but missing from {FAMILY_TABLE}',
            ]
            manifest.write_text("REFERENCE_TAG = 'hull-ref-2'\n")
            self.assertEqual(family_differences(checkout, 'one', table, pending), (expected, [], set()))

            manifest.unlink()
            self.assertFalse(product_on_legacy_pin(checkout, 'hull-ref-1'))
            self.assertEqual(family_differences(checkout, 'one', table, pending), (expected, [], set()))

    def test_opal_paths_conflict_from_another_wrapper(self):
        # Build the sibling's names from parts: shared files contain no agent identifier.
        opal = 'hull-' + 'opal'
        config = '.' + 'rovo' + 'dev'
        shared = '.config/acli'
        cache = '.local/share/acli'
        table = json.loads((ROOT / FAMILY_TABLE).read_text())['products']
        self.assertEqual(table[opal], {'config': config, 'shared_dirs': [shared], 'cache_dirs': [cache],
                                       'scratch_dirs': [], 'agent_mounts': []})
        setup_dir = str(ROOT / 'setup')
        sys.path.insert(0, setup_dir)
        try:
            import toolchains
        finally:
            sys.path.remove(setup_dir)
        reserved = toolchains.family_paths()
        for path, owner in ((config, 'the configuration directory of ' + opal),
                            (shared, 'a shared directory of ' + opal),
                            (cache, 'a guest cache directory of ' + opal),
                            ('.agents', 'the reserved global skills mount (.agents)')):
            with self.subTest(path=path):
                recipe = {'name': 'kit', 'version': '1', 'state': [path + '/child']}
                conflicts = toolchains.state_conflicts(recipe, reserved=reserved)
                self.assertIn((path + '/child', path, owner), conflicts)
                with self.assertRaisesRegex(Exception, re.escape(owner)):
                    toolchains.refuse_conflicts(recipe, conflicts)

    def test_family_table_is_the_only_unscanned_file(self):
        self.assertEqual(UNSCANNED, {FAMILY_TABLE})
        with tempfile.TemporaryDirectory() as directory:
            copy = Path(directory)
            (copy / 'setup').mkdir()
            (copy / FAMILY_TABLE).write_text('{"products": {"agentname": {}}}\n')
            (copy / 'setup/other.json').write_text('{"products": {"agentname": {}}}\n')
            for name in SHARED_TESTS:
                (copy / name).parent.mkdir(parents=True, exist_ok=True)
                (copy / name).write_text('')
            self.assertEqual(violations(copy, ['agentname']), ['setup/other.json:1: {"products": {"agentname": {}}}'])


class LineEndings(unittest.TestCase):
    """Scripts also run from Windows checkouts, where Git may convert LF to CRLF."""

    def test_repository_text_files_have_no_carriage_return(self):
        self.assertEqual([], carriage_returns(ROOT))

    def test_carriage_return_is_detected(self):
        with tempfile.TemporaryDirectory() as directory:
            copy = Path(directory)
            (copy / 'launcher').mkdir()
            (copy / 'launcher/core.sh').write_bytes(b'set -e\r\ntrue\n')
            (copy / 'image.bin').write_bytes(b'\0\r\n')
            (copy / 'README.md').write_bytes(b'text\n')
            self.assertEqual(['launcher/core.sh'], carriage_returns(copy))


class SharedComponentAlignment(unittest.TestCase):
    def test_neutral_names_stay_outside_the_wrapper_prefix(self):
        self.assertEqual(neutral_collisions(ROOT, PROFILE.env_prefix), [])

    def test_neutral_collision_is_detected(self):
        with tempfile.TemporaryDirectory() as directory:
            copy = Path(directory)
            for name in (*SHARED_DIRECTORIES, 'tests'):
                shutil.copytree(ROOT / name, copy / name, ignore=shutil.ignore_patterns('__pycache__'))
            target = copy / 'network/control.py'
            prefix = 'HULL' + '_COLLIDING'  # kept apart so this file does not collide itself
            self.assertEqual(neutral_collisions(copy, prefix), [])
            target.write_text(target.read_text() + '\n# ' + prefix + '_CASE\n')
            self.assertEqual(neutral_collisions(copy, prefix), [prefix + '_CASE'])

    def test_shared_tests_do_not_read_the_checkout_profile(self):
        self.assertEqual(real_profile_readers(ROOT), [])

    def test_checkout_imports_the_shared_engine_cases(self):
        self.assertEqual(engine_runtime_case_problems(ROOT), [])

    def test_checkout_engine_case_definition_is_detected(self):
        with tempfile.TemporaryDirectory() as directory:
            copy = Path(directory)
            (copy / 'tests').mkdir()
            original = (ROOT / 'tests/test_runtime.py').read_text()
            target = copy / 'tests/test_runtime.py'
            target.write_text(original)
            self.assertEqual(engine_runtime_case_problems(copy), [])
            import_line = 'from engine_runtime_cases import SessionEngineTests'
            self.assertIn(import_line, original)
            target.write_text(original.replace(import_line, '# removed', 1))
            problems = engine_runtime_case_problems(copy)
            self.assertEqual(len(problems), 1, problems)
            self.assertIn('tests/test_runtime.py', problems[0])
            target.write_text(original + '\nclass SessionEngineTests(unittest.TestCase):\n    pass\n')
            problems = engine_runtime_case_problems(copy)
            self.assertEqual(len(problems), 1, problems)
            self.assertIn('tests/test_runtime.py', problems[0])

    def test_checkout_imports_the_shared_common_runtime_cases(self):
        self.assertEqual(common_runtime_case_problems(ROOT), [])

    def test_checkout_common_runtime_case_definition_is_detected(self):
        with tempfile.TemporaryDirectory() as directory:
            copy = Path(directory)
            (copy / 'tests').mkdir()
            original = (ROOT / 'tests/test_runtime.py').read_text()
            target = copy / 'tests/test_runtime.py'
            target.write_text(original)
            self.assertEqual(common_runtime_case_problems(copy), [])
            import_line = 'from common_runtime_cases import CommonRuntimeTests'
            self.assertIn(import_line, original)
            target.write_text(original.replace(import_line, '# removed', 1))
            problems = common_runtime_case_problems(copy)
            self.assertEqual(len(problems), 1, problems)
            self.assertIn('tests/test_runtime.py', problems[0])
            target.write_text(original + '\nclass CommonRuntimeTests(unittest.TestCase):\n    pass\n')
            problems = common_runtime_case_problems(copy)
            self.assertEqual(len(problems), 1, problems)
            self.assertIn('tests/test_runtime.py', problems[0])

    def test_checkout_profile_reader_is_detected(self):
        with tempfile.TemporaryDirectory() as directory:
            copy = Path(directory)
            shutil.copytree(ROOT / 'tests', copy / 'tests', ignore=shutil.ignore_patterns('__pycache__'))
            target = copy / 'tests/test_session.py'
            target.write_text(target.read_text() + '\nfrom sandbox_profile import REAL_PROFILE\n')
            self.assertEqual(real_profile_readers(copy), ['tests/test_session.py'])

    def test_shared_components_contain_no_agent_identifiers(self):
        self.assertEqual(violations(ROOT, PROFILE.identifiers), [])

    def test_shared_components_contain_no_sibling_identifiers(self):
        identifiers = sibling_identifiers(ROOT)
        if not identifiers:
            self.skipTest('no sibling wrapper checkout next to this one')
        self.assertEqual(violations(ROOT, identifiers), [])

    def test_scan_detects_an_injected_identifier(self):
        for name in ('network/control.py', 'launcher/windows/core.ps1', 'launcher/windows/bootstrap.sh',
                     'launcher/windows/enter.sh',
                     'launcher/windows/install.ps1', 'launcher/windows/user-path.ps1', 'tests/windows/shim_tests.ps1'):
            with self.subTest(file=name), tempfile.TemporaryDirectory() as directory:
                copy = Path(directory)
                for shared in (*SHARED_DIRECTORIES, 'tests'):
                    shutil.copytree(ROOT / shared, copy / shared, ignore=shutil.ignore_patterns('__pycache__'))
                target = copy / name
                target.write_text(target.read_text() + '\n# ' + PROFILE.identifiers[0].title() + ' literal\n')
                found = violations(copy, PROFILE.identifiers)
                self.assertEqual(len(found), 1)
                self.assertTrue(found[0].startswith(name + ':'))

    def test_fixture_identifiers_stay_in_the_fixtures(self):
        found = [line for line in violations(ROOT, FIXTURE_PROFILE.identifiers)
                 if not line.startswith(FIXTURE_FILES)]
        self.assertEqual(found, [])

    def test_shared_test_inventory_exists(self):
        for name in SHARED_TESTS:
            self.assertTrue((ROOT / name).is_file(), name)


# Derived variables that shared code reads itself; the launcher only documents them.
SHARED_READ = ('TOOLCHAINS_DIR',)
MACOS_ONLY = ('MACOS_MACHINE', 'MACOS_INSTALL_DIR')
# Derived variables set by setup for the launcher, never by the operator.
INTERNAL = ('QUALIFICATION_INPUT', 'ENGINE_IMAGE')
# Derived variables that only provider mode reads; a profile without
# authentication methods has no provider mode, so its help need not name them.
PROVIDER_ONLY = ('NETWORK_PROFILE', 'NETWORK_POLICY', 'NETWORK_RUNTIME_DIR', 'EGRESS_IMAGE')
ENTRY_SOURCE = 'source "$wrapper_dir/launcher/core.sh" "$wrapper_dir/agent/launcher.sh" "$@"'
# The thin PowerShell entry <name>.ps1: the same text in every wrapper.
POWERSHELL_ENTRY = '''# Thin Windows entry: identical in every wrapper. The shared shim
# (launcher/windows/core.ps1) does everything with this wrapper's profile;
# see docs/launcher-contract.md (Windows entry).
Set-StrictMode -Version 3
$ErrorActionPreference = 'Stop'
& ([IO.Path]::Combine($PSScriptRoot, 'launcher', 'windows', 'core.ps1')) -EntryDirectory $PSScriptRoot -Arguments $args -PipelineInput:$MyInvocation.ExpectingInput
exit $LASTEXITCODE
'''
# PowerShell files that Windows PowerShell 5.1 reads: ASCII only (no BOM needed).
POWERSHELL_SHARED = ('launcher/windows/core.ps1', 'launcher/windows/install.ps1', 'launcher/windows/user-path.ps1',
                     'tests/windows/shim_tests.ps1')
SCALARS = ('AGENT_NAME', 'AGENT_DISPLAY_NAME', 'AGENT_WRAPPER', 'AGENT_ENV_PREFIX', 'AGENT_LABEL_NAMESPACE',
           'AGENT_IMAGE', 'AGENT_PROXY_IMAGE', 'AGENT_HOME', 'AGENT_COMMAND', 'AGENT_EXEC', 'AGENT_CONFIG_DIR_ENV',
           'AGENT_CONFIG_HOME', 'AGENT_PRIVATE_SHARED_DIRS', 'AGENT_APPROVAL_BYPASS_ENV', 'AGENT_EXEC_TMP')
ARRAYS = ('AGENT_SHARED_DIRS', 'AGENT_CACHE_DIRS', 'AGENT_SCRATCH_DIRS', 'AGENT_INSTALL_FILES',
          'AGENT_CREDENTIALS', 'AGENT_POLICY_HOSTS', 'AGENT_SESSION_ENV', 'AGENT_RESTRICTED_ENV',
          'AGENT_PROVIDER_ENV', 'AGENT_UNSET_ENV', 'AGENT_RESERVED_ENV')
DUMP = (r'''source "$1"; for name in ''' + ' '.join(SCALARS) + r'''; do printf '%s=%s\n' "$name" "${!name}"; done
for name in ''' + ' '.join(ARRAYS) + r'''; do declare -n items=$name; printf '%s=' "$name"
for item in "${items[@]}"; do printf '%s\037' "$item"; done; printf '\n'; unset -n items; done''')


def agent_part(path):
    """Values an agent launcher part declares, read by Bash itself."""
    result = subprocess.run(['bash', '-c', DUMP, 'dump', str(path)], capture_output=True, text=True, check=True)
    values = dict(line.split('=', 1) for line in result.stdout.splitlines())
    return {key: (value.split('\037')[:-1] if key in ARRAYS else value) for key, value in values.items()}


def expected_agent_part(profile, policy):
    credentials = sorted(name + '=' + profile.auth.get(item['authentication'], {}).get('credential_env', '')
                         for name, item in json.loads(policy.read_text())['profiles'].items())
    return {'AGENT_NAME': profile.name, 'AGENT_DISPLAY_NAME': profile.display_name, 'AGENT_WRAPPER': profile.wrapper,
            'AGENT_ENV_PREFIX': profile.env_prefix, 'AGENT_LABEL_NAMESPACE': profile.label_namespace,
            'AGENT_IMAGE': profile.images['agent'], 'AGENT_PROXY_IMAGE': profile.images['proxy'],
            'AGENT_HOME': profile.home, 'AGENT_COMMAND': profile.command, 'AGENT_EXEC': profile.exec,
            'AGENT_CONFIG_DIR_ENV': profile.config_dir_env, 'AGENT_CONFIG_HOME': profile.config_home,
            'AGENT_PRIVATE_SHARED_DIRS': '1' if profile.private_shared_dirs else '0',
            'AGENT_APPROVAL_BYPASS_ENV': profile.approval_bypass_env or '',
            'AGENT_EXEC_TMP': '1' if profile.exec_tmp else '0',
            'AGENT_SHARED_DIRS': list(profile.shared_dirs),
            'AGENT_CACHE_DIRS': [item['path'] + (':exec' if item['exec'] else ':noexec') for item in profile.cache_dirs],
            'AGENT_SCRATCH_DIRS': list(profile.scratch_dirs),
            'AGENT_INSTALL_FILES': list(profile.install_files),
            'AGENT_CREDENTIALS': credentials,
            'AGENT_POLICY_HOSTS': sorted(item['policy_profile'] + '=' + ' '.join(item['hosts'])
                                         for item in profile.auth.values())}


def agent_part_mismatches(root):
    profile = agent_profile.load(root / agent_profile.PROFILE)
    declared = agent_part(root / 'agent/launcher.sh')
    for name in ('AGENT_CREDENTIALS', 'AGENT_POLICY_HOSTS'):
        declared[name] = sorted(declared.get(name, []))
    expected = expected_agent_part(profile, root / agent_profile.POLICY)
    missing = [name for name in SCALARS + ARRAYS if name not in declared]
    return missing + [name for name, value in expected.items() if declared.get(name) != value]


def core_code(core):
    """The core's code; its help text is rendered into the per-wrapper `help/` files, not kept here."""
    return core


HELP_TOPICS = ('main', 'toolchain', 'mirror', 'acl', 'netlog', 'cache')
AGENT_HELP_HOOK = re.compile(r'^\s*(?:function\s+)?agent_help\b\s*(?:\(\s*\))?\s*\{?', re.M)


def leftover_help_hooks(root):
    """The agent part still defines the removed `agent_help` hook: its text belongs in `agent/help.txt`."""
    return [f'{root / "agent/launcher.sh"}: agent_help is removed; move its text to agent/help.txt'
            for _ in AGENT_HELP_HOOK.findall((root / 'agent/launcher.sh').read_text())][:1]


def missing_help_files(root):
    """Per-wrapper help files that a checkout, a fixture root or an installation must hold."""
    names = ['agent/help.txt', *(f'help/{topic}.txt' for topic in HELP_TOPICS)]
    return [name for name in names if not (root / name).is_file()]


def unread_settings(core):
    unused = SHARED_READ + MACOS_ONLY + (() if PROFILE.auth else PROVIDER_ONLY)
    code = core_code(core)
    return [suffix for suffix in agent_profile.SUFFIXES if suffix not in unused
            and not re.search(r'\bcfg_' + suffix + r'(?![A-Z_])', code)]


class LauncherConsistency(unittest.TestCase):
    def setUp(self):
        self.entry = (ROOT / PROFILE.wrapper).read_text()
        self.core = (ROOT / 'launcher/core.sh').read_text()
        self.image = (ROOT / 'Containerfile').read_text()

    def test_entry_script_is_thin_and_agent_neutral(self):
        self.assertIn(ENTRY_SOURCE, self.entry)
        for value in (PROFILE.name, PROFILE.env_prefix, PROFILE.home):
            self.assertNotIn(value, self.entry)
        code = [line for line in self.entry.splitlines() if line.strip() and not line.lstrip().startswith('#')]
        self.assertLessEqual(len(code), 18)
        self.assertIn('launcher/macos/entry.py', self.entry)

    def test_powershell_entry_is_the_fixed_thin_entry(self):
        self.assertEqual(sorted(path.name for path in ROOT.glob('*.ps1')), [PROFILE.name + '.ps1'])
        self.assertEqual((ROOT / (PROFILE.name + '.ps1')).read_text(), POWERSHELL_ENTRY)
        for value in (PROFILE.name, PROFILE.env_prefix, PROFILE.home):
            self.assertNotIn(value, POWERSHELL_ENTRY)
        code = [line for line in POWERSHELL_ENTRY.splitlines() if line.strip() and not line.startswith('#')]
        self.assertLessEqual(len(code), 4)

    def test_powershell_files_are_ascii(self):
        for name in (PROFILE.name + '.ps1', *POWERSHELL_SHARED):
            with self.subTest(file=name):
                self.assertTrue((ROOT / name).read_bytes().isascii())

    def test_agent_parts_match_their_profiles(self):
        from sandbox_profile import AGENT_FIXTURE, SHELL_FIXTURE
        self.assertEqual(agent_part_mismatches(ROOT), [])
        for fixture in (AGENT_FIXTURE, SHELL_FIXTURE):
            with self.subTest(fixture=fixture.name), tempfile.TemporaryDirectory() as directory:
                shutil.copytree(fixture, Path(directory) / 'agent')
                self.assertEqual(agent_part_mismatches(Path(directory)), [])

    def test_help_files_are_per_wrapper_files(self):
        from sandbox_profile import AGENT_FIXTURE, SHELL_FIXTURE
        self.assertEqual(missing_help_files(ROOT), [])
        for fixture in (AGENT_FIXTURE, SHELL_FIXTURE):
            with self.subTest(fixture=fixture.name):
                self.assertTrue((fixture / 'help.txt').is_file())
                self.assertEqual(sorted(path.name for path in (fixture / 'help').iterdir()),
                                 sorted(topic + '.txt' for topic in HELP_TOPICS))
        # They are rendered per wrapper, so they are never part of the shared directories.
        self.assertNotIn('help', SHARED_DIRECTORIES)
        self.assertFalse([path for path in shared_files(ROOT) if path.relative_to(ROOT).parts[0] == 'help'])
        with tempfile.TemporaryDirectory() as directory:
            copy = Path(directory)
            (copy / 'agent').mkdir()
            self.assertEqual(missing_help_files(copy), ['agent/help.txt', *(f'help/{t}.txt' for t in HELP_TOPICS)])

    def test_agent_parts_define_no_help_hook(self):
        from sandbox_profile import AGENT_FIXTURE, SHELL_FIXTURE
        self.assertEqual(leftover_help_hooks(ROOT), [])
        for fixture in (AGENT_FIXTURE, SHELL_FIXTURE):
            with self.subTest(fixture=fixture.name), tempfile.TemporaryDirectory() as directory:
                copy = Path(directory)
                shutil.copytree(fixture, copy / 'agent')
                self.assertEqual(leftover_help_hooks(copy), [])
        # A leftover hook is reported and names the file that replaces it, whatever its spelling.
        for definition in ('agent_help() {\n    printf x\n}\n', 'function agent_help {\n    printf x\n}\n',
                           'agent_help () { printf x; }\n'):
            with self.subTest(definition=definition), tempfile.TemporaryDirectory() as directory:
                copy = Path(directory)
                shutil.copytree(ROOT / 'agent', copy / 'agent')
                with (copy / 'agent/launcher.sh').open('a') as part:
                    part.write(definition)
                problems = leftover_help_hooks(copy)
                self.assertEqual(len(problems), 1)
                self.assertIn('agent/help.txt', problems[0])
        # A comment or a longer function name is not the hook.
        with tempfile.TemporaryDirectory() as directory:
            copy = Path(directory)
            shutil.copytree(ROOT / 'agent', copy / 'agent')
            with (copy / 'agent/launcher.sh').open('a') as part:
                part.write('# agent_help moved to agent/help.txt\nagent_help_text() { :; }\n')
            self.assertEqual(leftover_help_hooks(copy), [])

    def test_core_calls_no_help_hook(self):
        self.assertNotIn('agent_help', self.core)

    def test_agent_part_mismatch_is_detected(self):
        with tempfile.TemporaryDirectory() as directory:
            copy = Path(directory)
            shutil.copytree(ROOT / 'agent', copy / 'agent')
            part = copy / 'agent/launcher.sh'
            part.write_text(part.read_text().replace('AGENT_HOME=' + PROFILE.home, 'AGENT_HOME=/elsewhere'))
            self.assertEqual(agent_part_mismatches(copy), ['AGENT_HOME'])
        # Guest cache_dirs (including exec flag) and scratch_dirs must also match profile.json.
        with tempfile.TemporaryDirectory() as directory:
            copy = Path(directory)
            shutil.copytree(ROOT / 'agent', copy / 'agent')
            profile_path = copy / agent_profile.PROFILE
            raw = json.loads(profile_path.read_text())
            raw['native']['cache_dirs'] = [{'path': '.local/share/tool', 'exec': True}, {'path': '.cache/tool-data'}]
            raw['native']['scratch_dirs'] = ['.local/state/tool-log']
            profile_path.write_text(json.dumps(raw))
            self.assertEqual(sorted(agent_part_mismatches(copy)), ['AGENT_CACHE_DIRS', 'AGENT_SCRATCH_DIRS'])
            part = copy / 'agent/launcher.sh'
            # Replace the whole declarations: a wrapper profile may already declare guest directories.
            text = re.sub(r'^AGENT_CACHE_DIRS=\(.*\)$', 'AGENT_CACHE_DIRS=(.local/share/tool:exec .cache/tool-data:noexec)',
                          part.read_text(), count=1, flags=re.M)
            text = re.sub(r'^AGENT_SCRATCH_DIRS=\(.*\)$', 'AGENT_SCRATCH_DIRS=(.local/state/tool-log)', text,
                          count=1, flags=re.M)
            part.write_text(text)
            self.assertEqual(agent_part_mismatches(copy), [])
            part.write_text(part.read_text().replace('.local/share/tool:exec', '.local/share/tool:noexec'))
            self.assertEqual(agent_part_mismatches(copy), ['AGENT_CACHE_DIRS'])

    def test_core_reads_every_profile_setting(self):
        self.assertEqual(unread_settings(self.core), [])
        renamed = self.core.replace('cfg_MEMORY_LIMIT', 'cfg_MEMORY_RENAMED')
        self.assertEqual(unread_settings(renamed), ['MEMORY_LIMIT'])
        macos = (ROOT / 'launcher/macos/entry.py').read_text()
        for suffix in MACOS_ONLY:
            self.assertIn(f"PROFILE.env('{suffix}')", macos)

    def test_help_documents_every_operator_setting(self):
        result = subprocess.run(['bash', str(ROOT / PROFILE.wrapper), '--hull-help'],
                                capture_output=True, text=True, env={'PATH': '/usr/bin:/bin', 'HOME': '/nonexistent'})
        self.assertEqual(result.returncode, 0, result.stderr)
        hidden = INTERNAL + (() if PROFILE.auth else PROVIDER_ONLY)
        documented = [PROFILE.env(suffix) for suffix in agent_profile.SUFFIXES if suffix not in hidden]
        self.assertEqual([name for name in documented if name not in result.stdout], [])

    def test_core_delegates_the_restricted_session_to_the_shared_helper(self):
        self.assertIn('network/session.py', self.core)
        # start and stop manage the provider proxy, which needs authentication methods.
        operations = HELPER_OPERATIONS if PROFILE.auth else ('prepare', 'agent-args')
        for operation in operations:
            self.assertRegex(self.core, r'"\$\{session_helper\[@\]\}" ' + operation + r'\b')
        self.assertEqual(inline_lifecycle(self.core), [])

    def test_inline_lifecycle_detection_detects_a_reintroduced_call(self):
        changed = self.core + '\npython3 -I "$script_dir/network/control.py" snapshot\n'
        self.assertEqual(inline_lifecycle(changed), [r'network/control\.py'])

    def test_image_and_helper_use_neutral_internal_paths(self):
        helper = (ROOT / 'network/session.py').read_text()
        for path in NEUTRAL:
            self.assertIn(path, helper)
        self.assertIn('/opt/hull-egress/', self.image)
        legacy = re.compile(r'/(?:opt|run)/(?!hull-egress)[a-z0-9-]+-egress\b|\b(?!hull-)[a-z0-9]+-egress-guard\b')
        self.assertEqual(legacy.findall(self.core), [])
        self.assertEqual(legacy.findall(self.image), [])

class SpecAlignmentMechanics(unittest.TestCase):
    """wrapper-spec-alignment, comparison mechanics on fixture profiles and synthetic specs."""

    CAPABILITY = 'sample-capability'
    FAMILY = 'sample-family'
    OWN = 'sample-own'

    def setUp(self):
        self.profile = FIXTURE_PROFILE
        self.other_profile = agent_profile.load(ROOT / 'tests/fixtures/shell-agent/profile.json')

    @staticmethod
    def requirement(title, text='The reference rule.', then='the check passes'):
        return (f'### Requirement: {title}\n{text}\n\n'
                f'#### Scenario: Check\n- **WHEN** the check runs\n- **THEN** {then}\n')

    @staticmethod
    def spec(*blocks):
        return '# Capability\n\n' + '\n'.join(block.rstrip('\n') + '\n\n' for block in blocks)

    def manifest_of(self, specs, classes=None, tag='hull-ref-2', commit='a' * 40):
        classes = classes or {capability: 'product' for capability in specs}
        return spec_alignment.build_manifest(specs, self.profile, classes, tag, commit)

    @staticmethod
    def exception(capability, requirement, kind, reference, reason='Reviewed departure.'):
        return {'capability': capability, 'requirement': requirement, 'kind': kind,
                'reference': reference, 'reason': reason}

    def exceptions(self, *entries):
        return spec_alignment.parse_exceptions({'schema': 1, 'exceptions': list(entries)})

    def test_requirement_blocks_stop_at_the_next_requirement_or_section(self):
        text = ('# Capability\n\n### Requirement: First\nFirst text.\n\n#### Scenario: A\n- **WHEN** x\n\n'
                '### Requirement: Second\nSecond text.\n\n#### Scenario: B\n- **THEN** y\n\n'
                '## Notes\nOut of scope.\n')
        requirements = spec_alignment.parse_requirements(text)
        self.assertEqual([requirement.title for requirement in requirements], ['First', 'Second'])
        self.assertIn('First text.', requirements[0].block)
        self.assertNotIn('Second text.', requirements[0].block)
        self.assertIn('Second text.', requirements[1].block)
        self.assertNotIn('Out of scope.', requirements[1].block)

    def test_profile_values_become_placeholders_and_generic_prefix_does_too(self):
        profile = self.profile
        text = (f'{profile.label_namespace} {profile.env_prefix}_NETWORK {profile.wrapper} '
                f'{profile.name} {profile.display_name} {profile.name.title()} <P>_CA')
        self.assertEqual(spec_alignment.normalize(text, profile),
                         '<LABELS> <PREFIX>_NETWORK <WRAPPER> <NAME> <DISPLAY> <TITLE> <PREFIX>_CA')

    def test_same_rule_under_another_products_names_and_wrapping_has_one_digest(self):
        agent = self.profile
        shell = self.other_profile
        agent_text = (f'### Requirement: Rule for {agent.name}\n'
                      f'{agent.name} uses {agent.env_prefix}_NETWORK and {agent.display_name}.\n\n'
                      f'#### Scenario: Start\n'
                      f'- **WHEN** {agent.env_prefix} launches {agent.wrapper}\n'
                      f'- **THEN** {agent.name} stays ready.\n')
        shell_text = (f'### Requirement: Rule for {shell.name}\n'
                      f'{shell.name} uses {shell.env_prefix}_NETWORK and {shell.display_name}.\n\n'
                      f'#### Scenario: Start\n'
                      f'- **WHEN** {shell.env_prefix} launches {shell.wrapper}\n'
                      f'- **THEN** {shell.name} stays ready.\n')
        wrapped = agent_text.replace('uses ', 'uses\n  ').replace(' and ', '\n and\n\n')
        normalized = spec_alignment.normalize(agent_text, agent)
        self.assertEqual(normalized, spec_alignment.normalize(shell_text, shell))
        self.assertEqual(normalized, spec_alignment.normalize(wrapped, agent))
        self.assertEqual(spec_alignment.digest(normalized),
                         spec_alignment.digest(spec_alignment.normalize(shell_text, shell)))

    def test_product_name_inside_a_longer_word_is_kept(self):
        display = self.profile.display_name
        prefix = self.profile.env_prefix
        self.assertEqual(spec_alignment.normalize(
            f'Pipeline {display}ware x{display} Pre{display} {display}', self.profile),
            f'Pipeline {display}ware x{display} Pre{display} <DISPLAY>')
        self.assertEqual(spec_alignment.normalize(f'x{prefix} {prefix}_NETWORK', self.profile),
                         f'x{prefix} <PREFIX>_NETWORK')

    def test_digest_is_the_sha256_of_the_normalized_block(self):
        self.assertEqual(spec_alignment.NORMALIZATION, 1)
        self.assertEqual(spec_alignment.digest('abc'),
                         'ba7816bf8f01cfea414140de5dae2223b00361a396177a9cb410ff61f20015ad')

    def test_changed_scenario_changes_the_digest_and_is_reported_different(self):
        reference = self.spec(self.requirement('Rule'))
        changed = self.spec(self.requirement('Rule', then='the scenario changed'))
        manifest = self.manifest_of({self.CAPABILITY: reference})
        changed_block = spec_alignment.normalize(
            spec_alignment.parse_requirements(changed)[0].block, self.profile)
        self.assertNotEqual(manifest['product'][self.CAPABILITY]['Rule'],
                            spec_alignment.digest(changed_block))
        self.assertEqual(spec_alignment.compare_specs({self.CAPABILITY: changed}, self.profile, manifest),
                         [spec_alignment.Departure(self.CAPABILITY, 'Rule', 'different')])

    def test_manifest_builder_and_writer_are_sorted_and_deterministic(self):
        specs = {
            'cap-b': self.spec(self.requirement('Zeta')),
            'cap-a': self.spec(self.requirement('Beta'), self.requirement('Alpha')),
            self.FAMILY: self.spec(self.requirement('Family rule')),
        }
        classes = {'cap-b': 'product', 'cap-a': 'product', self.FAMILY: 'family'}
        manifest = spec_alignment.build_manifest(specs, self.profile, classes, 'hull-ref-9', 'c' * 40)
        self.assertEqual(list(manifest), ['schema', 'normalization', 'tag', 'commit', 'family', 'product'])
        self.assertEqual(manifest['family'], [self.FAMILY])
        self.assertEqual(list(manifest['product']), ['cap-a', 'cap-b'])
        self.assertEqual(list(manifest['product']['cap-a']), ['Alpha', 'Beta'])
        self.assertEqual(manifest['product']['cap-a']['Alpha'],
                         spec_alignment.digest(spec_alignment.normalize(
                             self.requirement('Alpha'), self.profile)))
        text = spec_alignment.manifest_text(manifest)
        self.assertTrue(text.endswith('\n'))
        parsed = spec_alignment.parse_manifest(json.loads(text))
        self.assertEqual(parsed, manifest)
        self.assertEqual(spec_alignment.manifest_text(parsed), text)

    def test_read_specs_and_compare_checkout_use_the_specs_directory(self):
        specs = {self.CAPABILITY: self.spec(self.requirement('Rule'))}
        manifest = self.manifest_of(specs)
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            spec = root / 'openspec/specs' / self.CAPABILITY / 'spec.md'
            spec.parent.mkdir(parents=True)
            spec.write_text(specs[self.CAPABILITY])
            self.assertEqual(spec_alignment.read_specs(root / 'openspec/specs'), specs)
            self.assertEqual(spec_alignment.compare_checkout(root, self.profile, manifest), [])
            self.assertEqual(spec_alignment.read_specs(root / 'missing'), {})

    def test_reviewed_variant_is_accepted_with_its_manifest_digest(self):
        reference = {self.CAPABILITY: self.spec(self.requirement('Rule'))}
        manifest = self.manifest_of(reference)
        reference_digest = manifest['product'][self.CAPABILITY]['Rule']
        wrapper = {self.CAPABILITY: self.spec(self.requirement('Rule', text='Its own text.'))}
        self.assertEqual(spec_alignment.compare_specs(wrapper, self.profile, manifest),
                         [spec_alignment.Departure(self.CAPABILITY, 'Rule', 'different')])
        entries = self.exceptions(self.exception(self.CAPABILITY, 'Rule', 'variant', reference_digest))
        self.assertEqual(spec_alignment.compare_specs(wrapper, self.profile, manifest, entries), [])

    def test_reference_text_changed_after_review_makes_the_exception_stale(self):
        reference = {self.CAPABILITY: self.spec(self.requirement('Rule'))}
        manifest = self.manifest_of(reference)
        reviewed = manifest['product'][self.CAPABILITY]['Rule']
        entries = self.exceptions(self.exception(self.CAPABILITY, 'Rule', 'variant', reviewed))
        wrapper = {self.CAPABILITY: self.spec(self.requirement('Rule', text='Its own text.'))}
        changed = self.manifest_of({self.CAPABILITY: self.spec(self.requirement('Rule', text='New rule.'))})
        departures = spec_alignment.compare_specs(wrapper, self.profile, changed, entries)
        self.assertIn(spec_alignment.Departure(self.CAPABILITY, 'Rule', 'stale-exception'), departures)
        self.assertIn(spec_alignment.Departure(self.CAPABILITY, 'Rule', 'different'), departures)

    def test_omitted_exception_accepts_absence_and_refuses_a_carried_requirement(self):
        reference = {self.CAPABILITY: self.spec(
            self.requirement('Kept'), self.requirement('Omitted'))}
        manifest = self.manifest_of(reference)
        digest_of_omitted = manifest['product'][self.CAPABILITY]['Omitted']
        wrapper = {self.CAPABILITY: self.spec(self.requirement('Kept'))}
        self.assertEqual(spec_alignment.compare_specs(wrapper, self.profile, manifest),
                         [spec_alignment.Departure(self.CAPABILITY, 'Omitted', 'missing')])
        entries = self.exceptions(self.exception(self.CAPABILITY, 'Omitted', 'omitted', digest_of_omitted))
        self.assertEqual(spec_alignment.compare_specs(wrapper, self.profile, manifest, entries), [])
        carried = {self.CAPABILITY: self.spec(self.requirement('Kept'), self.requirement('Omitted'))}
        self.assertIn(spec_alignment.Departure(self.CAPABILITY, 'Omitted', 'omitted-present'),
                      spec_alignment.compare_specs(carried, self.profile, manifest, entries))

    def test_wrapper_check_reports_missing_different_and_extra_requirements(self):
        reference = {self.CAPABILITY: self.spec(
            self.requirement('Kept'), self.requirement('Missing'), self.requirement('Different'))}
        manifest = self.manifest_of(reference)
        wrapper = {self.CAPABILITY: self.spec(
            self.requirement('Kept'), self.requirement('Different', text='Changed wrapper text.'),
            self.requirement('Extra'))}
        departures = spec_alignment.compare_specs(wrapper, self.profile, manifest)
        for departure in (spec_alignment.Departure(self.CAPABILITY, 'Missing', 'missing'),
                          spec_alignment.Departure(self.CAPABILITY, 'Different', 'different'),
                          spec_alignment.Departure(self.CAPABILITY, 'Extra', 'extra')):
            self.assertIn(departure, departures)
        self.assertEqual(len(departures), 3)

    def test_wrapper_check_reports_missing_product_and_family_capabilities(self):
        reference = {self.CAPABILITY: self.spec(self.requirement('Rule')),
                     self.FAMILY: self.spec(self.requirement('Family rule'))}
        manifest = self.manifest_of(reference, {self.CAPABILITY: 'product', self.FAMILY: 'family'})
        wrapper = {self.FAMILY: self.spec(self.requirement('Family rule'))}
        self.assertEqual(spec_alignment.compare_specs(wrapper, self.profile, manifest), [
            spec_alignment.Departure(self.CAPABILITY, None, 'missing-capability'),
            spec_alignment.Departure(self.FAMILY, None, 'family-capability'),
        ])

    def test_wrapper_own_capability_is_not_compared(self):
        reference = {self.CAPABILITY: self.spec(self.requirement('Rule'))}
        manifest = self.manifest_of(reference)
        wrapper = {self.CAPABILITY: reference[self.CAPABILITY],
                   self.OWN: self.spec(self.requirement('Own rule'))}
        self.assertEqual(spec_alignment.compare_specs(wrapper, self.profile, manifest), [])

    def test_stale_and_unknown_exceptions_are_reported(self):
        reference = {self.CAPABILITY: self.spec(self.requirement('Rule'))}
        manifest = self.manifest_of(reference)
        entries = self.exceptions(
            self.exception(self.CAPABILITY, 'Rule', 'variant', '0' * 64),
            self.exception(self.CAPABILITY, 'Ghost', 'omitted', '0' * 64),
        )
        departures = spec_alignment.compare_specs(reference, self.profile, manifest, entries)
        self.assertIn(spec_alignment.Departure(self.CAPABILITY, 'Rule', 'stale-exception'), departures)
        self.assertIn(spec_alignment.Departure(self.CAPABILITY, 'Ghost', 'unknown-exception'), departures)

    def test_unneeded_variant_exception_is_reported(self):
        reference = {self.CAPABILITY: self.spec(self.requirement('Rule'))}
        manifest = self.manifest_of(reference)
        entries = self.exceptions(self.exception(
            self.CAPABILITY, 'Rule', 'variant', manifest['product'][self.CAPABILITY]['Rule']))
        self.assertEqual(spec_alignment.compare_specs(reference, self.profile, manifest, entries),
                         [spec_alignment.Departure(self.CAPABILITY, 'Rule', 'unneeded-exception')])

    def test_manifest_of_another_normalization_is_refused_with_both_versions(self):
        manifest = self.manifest_of({self.CAPABILITY: self.spec(self.requirement('Rule'))})
        manifest['normalization'] = 2
        with self.assertRaisesRegex(spec_alignment.SpecAlignmentError, r'2.*1'):
            spec_alignment.compare_specs({self.CAPABILITY: self.spec(self.requirement('Rule'))},
                                         self.profile, manifest)

    def test_malformed_exception_file_is_refused_and_names_the_entry(self):
        with self.assertRaisesRegex(spec_alignment.SpecAlignmentError, r'lacks a non-empty reason'):
            spec_alignment.parse_exceptions({'schema': 1, 'exceptions': [
                {'capability': self.CAPABILITY, 'requirement': 'Rule', 'kind': 'variant',
                 'reference': 'a' * 64, 'reason': '  '}]})
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            self.assertEqual(spec_alignment.load_exceptions(root / 'missing.json'), [])
            malformed = root / 'reference-exceptions.json'
            malformed.write_text('{not json')
            with self.assertRaisesRegex(spec_alignment.SpecAlignmentError, 'reference-exceptions.json'):
                spec_alignment.load_exceptions(malformed)
            malformed.write_text(json.dumps({'schema': 1, 'exceptions': [
                self.exception(self.CAPABILITY, 'Rule', 'variant', 'a' * 64, reason='')]}))
            with self.assertRaisesRegex(spec_alignment.SpecAlignmentError, r'Rule.*lacks a non-empty reason'):
                spec_alignment.load_exceptions(malformed)


    def test_wrapper_checkout_requires_manifest_and_lists_departures(self):
        spec = self.spec(self.requirement('Rule'))
        manifest = self.manifest_of({self.CAPABILITY: spec})
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            (root / REFERENCE_COPY).parent.mkdir()
            (root / REFERENCE_COPY).write_text('# wrapper reference copy manifest\n')
            problems = checkout_spec_problems(root, self.profile)
            self.assertEqual(len(problems), 1, problems)
            self.assertIn(MANIFEST_FILE + ' is missing', problems[0])

            spec_path = root / 'openspec/specs' / self.CAPABILITY / 'spec.md'
            spec_path.parent.mkdir(parents=True)
            spec_path.write_text(spec)
            (root / MANIFEST_FILE).write_text(spec_alignment.manifest_text(manifest))
            self.assertEqual(checkout_spec_problems(root, self.profile), [])

            spec_path.write_text(self.spec(self.requirement('Rule', text='Wrapper text.')))
            problems = checkout_spec_problems(root, self.profile)
            self.assertEqual(len(problems), 1, problems)
            for text in ('different', self.CAPABILITY, 'Rule'):
                self.assertIn(text, problems[0])

            spec_path.write_text(spec)
            (root / EXCEPTIONS_FILE).write_text('{not json')
            problems = checkout_spec_problems(root, self.profile)
            self.assertEqual(len(problems), 1, problems)
            self.assertIn(EXCEPTIONS_FILE, problems[0])

            (root / EXCEPTIONS_FILE).unlink()
            manifest['normalization'] = 2
            (root / MANIFEST_FILE).write_text(spec_alignment.manifest_text(manifest))
            problems = checkout_spec_problems(root, self.profile)
            self.assertEqual(len(problems), 1, problems)
            for text in ('2', '1', 'normalization'):
                self.assertIn(text, problems[0])

    def test_reference_checkout_requires_unique_titles_in_product_capabilities(self):
        duplicate = self.spec(self.requirement('Rule'), self.requirement('Rule'))
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            (root / 'tools').mkdir()
            (root / CLASSES_FILE).write_text(json.dumps({
                'schema': 1, 'product': [self.CAPABILITY, 'missing-capability'], 'family': [self.FAMILY]}))
            for capability in (self.CAPABILITY, self.FAMILY):
                path = root / 'openspec/specs' / capability / 'spec.md'
                path.parent.mkdir(parents=True)
                path.write_text(duplicate)
            problems = checkout_spec_problems(root, self.profile)
            self.assertTrue(any(self.CAPABILITY in problem and 'duplicate requirement title' in problem
                                and 'Rule' in problem for problem in problems), problems)
            self.assertTrue(any('missing-capability' in problem and 'no main spec' in problem
                                for problem in problems), problems)
            self.assertFalse([problem for problem in problems if self.FAMILY in problem])


class SpecAlignmentCheckout(unittest.TestCase):
    """The checkout spec check run by test_alignment in the reference and in a wrapper."""

    def test_checkout_specs_are_aligned(self):
        problems = checkout_spec_problems(ROOT, PROFILE)
        self.assertEqual(problems, [], '\n'.join(problems))


if __name__ == '__main__':
    unittest.main()
