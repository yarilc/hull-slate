"""Copyability guard rails for the shared sandbox components.

``network/``, ``setup/`` and the shared tests are copied unchanged between
wrappers. They must not contain agent identifiers; every agent-specific value
comes from ``agent/profile.json``. The thin entry script and the shared
launcher core run every wrapper; ``agent/launcher.sh`` and the agent image stay
per agent and must agree with the profile.
"""
from pathlib import Path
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

SHARED_DIRECTORIES = ('.github', 'network', 'setup', 'launcher')
SHARED_TESTS = (
    'tests/sandbox_profile.py', 'tests/test_alignment.py', 'tests/test_agent_profile.py',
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
)
FIXTURE_FILES = 'tests/fixtures/'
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
REAL_READERS = ('tests/sandbox_profile.py', 'tests/test_alignment.py', 'tests/test_agent_profile.py',
                'tests/test_qualification.py')
REAL_NAMES = re.compile(r'\bREAL_(?:ROOT|PROFILE|WRAPPER|POLICY_FILE)\b|\breal_env\b')
NEUTRAL_NAME = re.compile(r'\bHULL_[A-Z0-9_]+')


def real_profile_readers(root):
    return [name for name in SHARED_TESTS if name.endswith('.py') and name not in REAL_READERS
            and REAL_NAMES.search((root / name).read_text())]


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


# Only an exact legacy manifest pin allows the corresponding table difference.
# Split product-specific identifiers in this shared test.
AMBER_OPEN_SPEC = ('hull-' + 'amber', 'shared_dirs', '.config/openspec')
OPAL = 'hull-' + 'opal'
QUARTZ = 'hull-' + 'quartz'
SLATE = 'hull-' + 'slate'
SLATE_CACHE = '.cache/open' + 'code'
ADOPTION_PENDING = {
    AMBER_OPEN_SPEC: 'hull-ref-12',
    (OPAL, 'shared_dirs', '.local/share/acli'): 'hull-ref-17',
    (OPAL, 'cache_dirs', '.local/share/acli'): 'hull-ref-17',
    (OPAL, 'agent_mounts', '.agents'): 'hull-ref-17',
    (QUARTZ, 'shared_dirs', '.agents'): 'hull-ref-17',
    (QUARTZ, 'agent_mounts', '.npm'): 'hull-ref-17',
    (QUARTZ, 'agent_mounts', '.gitconfig'): 'hull-ref-17',
    (SLATE, 'shared_dirs', SLATE_CACHE): 'hull-ref-17',
    (SLATE, 'cache_dirs', SLATE_CACHE): 'hull-ref-17',
    (SLATE, 'scratch_dirs', '.local/share/open' + 'code/log'): 'hull-ref-17',
    (SLATE, 'agent_mounts', '.agents'): 'hull-ref-17',
}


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

    def test_amber_exception_follows_the_legacy_pin(self):
        with tempfile.TemporaryDirectory() as directory:
            base = Path(directory)

            def checkout(name, config, shared=()):
                (base / name / 'agent').mkdir(parents=True, exist_ok=True)
                (base / name / agent_profile.PROFILE).write_text(json.dumps(
                    {'name': name, 'native': {'config_home': config, 'shared_dirs': list(shared)}}))
                (base / name / 'agent/launcher.sh').write_text(
                    'agent_mounts() {\n    agent_mount_specs=()\n}\n')

            core = 'hull-' + 'core'
            amber_name = 'hull-' + 'amber'
            amber_config = '.' + 'cla' + 'ude'
            checkout(core, '.config/' + core)
            amber = base / amber_name
            manifest = amber / 'tests/test_reference_copy.py'
            manifest.parent.mkdir(parents=True, exist_ok=True)
            table = {core: {'config': '.config/' + core, 'shared_dirs': [], 'agent_mounts': []},
                     amber_name: {'config': amber_config, 'shared_dirs': [], 'agent_mounts': []}}
            checkout(amber_name, amber_config, ['.config/openspec'])
            manifest.write_text("REFERENCE_TAG = 'hull-ref-12'\n")
            differences, _, used = family_differences(base / core, core, table, ADOPTION_PENDING)
            self.assertEqual(differences, [])
            self.assertEqual(used, {AMBER_OPEN_SPEC})
            # Once Amber adopts, the overlap and its exception both disappear.
            checkout(amber_name, amber_config)
            manifest.write_text("REFERENCE_TAG = 'hull-ref-13'\n")
            differences, _, used = family_differences(base / core, core, table, ADOPTION_PENDING)
            self.assertEqual(differences, [])
            self.assertEqual(used, set())
            self.assertFalse(product_on_legacy_pin(amber, ADOPTION_PENDING[AMBER_OPEN_SPEC]))
            # Declaring the old path after adoption is a real difference again.
            checkout(amber_name, amber_config, ['.config/openspec'])
            differences, _, _ = family_differences(base / core, core, table, ADOPTION_PENDING)
            self.assertEqual(differences, [f'{amber_name}: shared_dirs .config/openspec is declared by the checkout '
                                           f'but missing from {FAMILY_TABLE}'])

    def test_storage_migration_exceptions_follow_the_legacy_pin(self):
        table = {QUARTZ: {'config': '.test'}}
        with tempfile.TemporaryDirectory() as directory:
            checkout = Path(directory) / QUARTZ
            (checkout / 'agent').mkdir(parents=True)
            native = {'config_home': '.test', 'shared_dirs': ['.agents']}
            (checkout / agent_profile.PROFILE).write_text(json.dumps({'native': native}))
            (checkout / 'agent/launcher.sh').write_text(
                'agent_mount_specs=("tmpfs:$home/.npm:256M" "ro:/src:$home/.gitconfig")\n')
            manifest = checkout / 'tests/test_reference_copy.py'
            manifest.parent.mkdir()
            entries = {(QUARTZ, 'shared_dirs', '.agents'), (QUARTZ, 'agent_mounts', '.npm'),
                       (QUARTZ, 'agent_mounts', '.gitconfig')}
            manifest.write_text("REFERENCE_TAG = 'hull-ref-17'\n")
            self.assertEqual(family_differences(checkout, QUARTZ, table, ADOPTION_PENDING),
                             ([], [], entries))
            manifest.write_text("REFERENCE_TAG = 'hull-ref-18'\n")
            differences, _, used = family_differences(checkout, QUARTZ, table, ADOPTION_PENDING)
            self.assertEqual(used, set())
            self.assertEqual(differences, [
                f'{product}: {kind} {path} is declared by the checkout but missing from {FAMILY_TABLE}'
                for product, kind, path in sorted(entries)])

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

if __name__ == '__main__':
    unittest.main()
