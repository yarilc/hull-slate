"""Per-agent check that the shared components equal the sandbox-container reference copy.

Complements the shared ``tests/test_alignment.py`` (identifier scan and
wrapper consistency) with a byte-identity check: ``network/``, ``setup/`` and
the shared tests must stay byte-identical to ``sandbox-container`` at the reference
tag; a defect is fixed there first and copied afterwards.
"""
import hashlib
import json
from pathlib import Path
import re
import shutil
import subprocess
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
REFERENCE_TAG = 'sandbox-ref-59'
REFERENCE_COMMIT = '413bca58abcb01c87d5c9d28a5608884f1cbec02'
SIBLING = ROOT.parent / 'sandbox-container'
# Shared directories whose complete file set is fixed by the manifest.
CLOSED_DIRECTORIES = ('launcher', 'network', 'setup')
SKIPPED_PARTS = ('__pycache__', 'bin')
MANIFEST = {
    'launcher/core.sh': '225e72d25b6500a62ea02d1b2e646331d680abbe5827a52e3e6e2176d80ba060',
    'launcher/engine/.containerignore': '41145317329e25d97b965c86958e771887bf4501b604b1491920ba3e220010f1',
    'launcher/engine/Containerfile': 'd537b5121ef12a442c85da99ce75f915d511de73541a3c3d74346b428575aa58',
    'launcher/engine/cgroup.sh': 'a6848773b126e1a6c01f8008ac51e29b4bda8a8eddef37244ff006a9a0a94d08',
    'launcher/engine/containers.conf': '9bdd1c5bcb58dfb84fa9366b18808c61ac8c962d56fa994e4acb7e0ace11453b',
    'launcher/engine/entrypoint.sh': '2dd2501a69b672e3e616a9e73881308e08e1b87ead06ecf621c7cdb0d1afe474',
    'launcher/engine/resolv.conf': '8e40d95c29f83fe652b8a5d0dfda2ecfd94f9b51e0f406a517de1a3aa3fc6ad5',
    'launcher/engine/start.sh': 'db8a86adf238138aec7ae822818c68fe855b2072d79ec9f17d4d87d234cb54ea',
    'launcher/engine/storage.conf': '79b646bc37a283ced2525bb278deebb0afe664f8fa92ed408c1d66034b2db9d3',
    'launcher/macos/entry.py': '3d24218405d3fecf7b61be3a410d848284ff25498123a68e3f5ddc0331b73425',
    'launcher/macos/guest.py': '185c45b58abe508e55be6db79b32a141f35c5511e29dc96507c317902b08e08b',
    'launcher/macos/machine.py': 'c99a71402e5af27699a2b3444730c6cf5b0ee34979d909edf02b3eaa094bb5ad',
    'launcher/windows/bootstrap.sh': '7f90b12123d77a701f2fcd3138a5f9834d77d6c2ad83412e91fa764c8fa64c31',
    'launcher/windows/core.ps1': 'ab1979b8e328894fba2821f2a122adf9f1cf18792203c09f8db9ff2a1fd4ff77',
    'launcher/windows/enter.sh': 'dd0d2d2bca8be8fc79917f0fcc81ec6aff9f44b48bb562fb63eaa959a2026c94',
    'launcher/windows/install.ps1': 'd1d3764a02d9d6d0ef08e9ecdbcd63b5534ab22633f5a1ce2c1ac31f45b391fc',
    'launcher/windows/machine.ps1': '5498acf1d0e145f4955f12fe045d0f5994a2c822b34a07b458e393527d790941',
    'launcher/windows/user-path.ps1': 'f72b1181925d8a1844d2e587ee0018f44b15ebc2b70c45df6f4e7bc912ef6458',
    'network/.containerignore': 'e5c672b142190365390c64057071e3701ee78146f800386fb851d646d5a2677f',
    'network/Containerfile': '4c3235e75d686364005c09bad7deee38b3168f29a76c0467fe3153cf10111049',
    'network/README.md': '05728ae77e5c5a38484e58077eb0755e9ec9f9fee98e072ffb4cbfb44d434f46',
    'network/agent_budgets.py': '316e82ece5e6cd29014fc31b4fd3d693fb91b4fb9ceba00dc462ad75fd7fdb41',
    'network/agent_profile.py': '5ee8ec9519bf05a7d20eca6e3c05f819821cccd79eb9639050238a918f38a683',
    'network/build-guard.sh': 'd2d0501141ca6209ab483b61a88d405ff31224891fa5aef59f8cc09e29b6e9fa',
    'network/control.py': '48d276b491fe7e9e4fdd41b1622f85d4ea9169891c5a8b6ba195ccd0b1e380c4',
    'network/guard-build.Containerfile': 'a3b35facaa2ff3b2d16ad1b22f2e778df82532e47425ab7fe1e66d7bf1d70d2a',
    'network/guard.c': 'b297239e5bc789ebe27b224efd0021bd4c2319b67743c34cacde7285a90a1f6d',
    'network/guard_landlock.h': '8d490d342fa3b037f494cb32578c204302bbb8208c20ee74f5486388110744d0',
    'network/guard_seccomp.h': 'b212e69a0d7fbbfbbb81d62b68e642429a7f05a5a084b62554a78957c86d4fd2',
    'network/mirror.py': '394b848c5e96e717c532527ef02ff1bc63344d25badff127a18568917642e1a2',
    'network/mirror_cache.py': 'a80e731a4267a2767804afdc2cd3279c8d096618f238d80468b8262c6ec34056',
    'network/mirror_metadata.py': '058a6d1038306e31241dcd3b802cd522ac2ad00a4d4d6a6534f802302e0fed15',
    'network/mirror_policy.py': '09a7a44c6a914419f892af63309f7ea405b817dffc53e48a4926a5b37911f0dc',
    'network/mirror_settings.py': '493c5ca9a657485cbc02cc996f64ece914fd6e325ac1f48a857715ea12116be8',
    'network/mux.py': '7f1fb734a44fcc21fac6ea1279e860e97c91290ea7c76b599654d75916754e86',
    'network/platform_check.py': '12924ac8cca286f06d8c2d1bdb8ef9e811974192d4dc7e6f137942375a0ddd2a',
    'network/policy.py': '685913d429adf63c0c28845bdbf823d272ddefc1d92ac65fef2028801c7ea8dd',
    'network/proxy.py': '4a17e486e37e0c0b5080359fd9a090755c9c8d7f0c824f71e02020eee3ecf613',
    'network/proxy_hardening.py': 'f528ba746a459586f490e266920c7def794139bda53a42db75894b2943b7a579',
    'network/qualification_peer.py': '6adf4606344265844234b61fd53073f4f968cd59fa12da1996a6386bc2b0e5b0',
    'network/qualification_probe.py': '3fd24667020e1528eb6f4730752737a8db5aca00ed1a242cf67be39ce86c1cf3',
    'network/qualification_proxy.py': '0fa0a98eb36a56c0fb234b7b01def025f6a38caf789fe5488dc8a1eec1511e92',
    'network/qualification_records.py': '5152dbfcb97018fc958d3c064a5014e8b2280a1fac61b6ee5d2aa6f7bd8d5637',
    'network/qualification_runtime.py': 'fd4e0702fa816f9598a7c379a0c8563c14eed1488d1a8321ea4b72ee8b792fa1',
    'network/qualify.py': '6f3616891e123fc4660f312226ac80bba656d4e7ff03a312477ece6d14761b66',
    'network/relay.py': 'bdc45050c39dbe999264e126360dfe8213632a4f69bcff69af312ccad5cc5e9e',
    'network/release_acceptance.json': '50c7caa261f64c534af10d02d6420d5b08ffd20d1a8cc25a6321350bf186cefe',
    'network/resolv.conf': '8e40d95c29f83fe652b8a5d0dfda2ecfd94f9b51e0f406a517de1a3aa3fc6ad5',
    'network/revisions.py': '41257d6ae7449e1ac0b553e314c1e65a32b73fe2d2cebb6e55e986004b5d22cd',
    'network/session.py': '38ecbfa250377bb28896ac8ebade27204510c0786a22d879f0564891d164bae5',
    'network/tls_client_hello.py': 'a4ce71c1710cb1dba7c9ad5889b16549b5d7ebb4a7ae7c2edbf96eab32771e80',
    'setup/common.py': '4798a594cf9e1e0f3f26d689b84b70c1b0efbf54b5f1b0f7d5444663fdf89268',
    'setup/diagnostics.py': 'd6f2a81010f115f5631c829ccc70c39ba329b1baf44b393e34a33a884a3bdc3d',
    'setup/engine.py': 'cd5bb27485b913fe620516c07c0b36cb53883b5dc8d3637df0ab85c9d7278606',
    'setup/launch.py': 'd324f0fff643683eed78f99ea70e0d97bbce31666729da32e83bcd9096af1395',
    'setup/mirrors.py': '8b4a177d42005ae88416061c68a0c4c4f5f6511314522944695b40e85ae90ae4',
    'setup/setup.py': '9b3f861a59857729de429f7996297194ef7b7f53b4448f59ad5be7f3c6f42f64',
    'setup/smoke.py': '8b2675e5a817dd0d8c6a6a294c5da589f81b29574f5fc07e78939b5ca9f721d3',
    'setup/toolchains.py': '0a8c81cf9f25f59814603c616c5c6a8df9de6854fd0077ef482f1d422c8bb789',
    'tests/fake_podman.py': '238a44f9da515f1242c1b0af62844659f4cdab9c43f44c41fa0bf1f3a3621f92',
    'tests/fixtures/agent/launcher.sh': 'd1093748a8d2b54150c3abf72461921798f00b56fe6349caf4b64fbe881ce3f4',
    'tests/fixtures/agent/policies/default.json': '4a990d9c90c90401c019faf5c7a96c083ae510b7a3507af584fec1f5bef8bb6f',
    'tests/fixtures/agent/profile.json': '25ea638dc7104e955b56b1c6663366c1a2d7280f92a04cb0997aece4b7d66d04',
    'tests/fixtures/shell-agent/launcher.sh': '0374bdeb8fec096a0b2b8eac9686eb85c8a2bb8b8e222744f877a89af1f4073b',
    'tests/fixtures/shell-agent/policies/default.json': 'a4a765ecaa63acb1f3aed3838b3f409a3c19dca57346ab284ce5ceda96b5f1fc',
    'tests/fixtures/shell-agent/profile.json': 'd254b6c0fdc5531c7fef98de074b206a753f4313394c4bfb2f0217134072376b',
    'tests/guard_bind_fixture.py': 'd6e4eb85cedb249ec9c6b4f2a026d14acbd5e1309a63ac036647be06781287cc',
    'tests/guard_mux_fixture.py': 'c641e419f5f2939c0c0af34d8a19dfcbcdf42302e0686e2d446bfad1bfc85f3d',
    'tests/guard_runtime_fixture.py': '6b41803115d149891213e6aa9940549ee91c10daf1ec066094cf3f9ab290905c',
    'tests/guard_syscall_mock.c': '56ba41dcf49c0f07b40dff43b5527b697f5682beb3f6ed14827230f8d7c86670',
    'tests/guard_terminal_probe.py': 'a4e5a6486c73c8cd3a43867e349e9cbe7b3721514e763152e2045c9cb6155f03',
    'tests/idle_mux_fixture.py': 'a85aff09892732f71f1c8436465a9d531dd027eab7cdc158c9073005d6508d58',
    'tests/mux_failure_fixture.py': 'a53da415f54bf98cceca6e546d705969c69a4d5619f5b3584cb35214353669b6',
    'tests/mux_fault_boundary.py': '159c120fd0fbd379217618181b03cc13b22fdb48efe4ed91565b80907195d37a',
    'tests/network_fixture.py': '1ca72af54ca825c4c081d04a26fd2a7deeeee9b785bd8da6aa945c2e87050786',
    'tests/proxy_budget_fixture.py': 'cde9c888d3842045752a93ec1963110749a3d9cd4d48ef76d199e0b4847fea67',
    'tests/sandbox_profile.py': 'ca73c66b3dc2e814197ca714b4dbe8ce7c3c4063b8dfd48b864a6869a563b87f',
    'tests/test_agent_profile.py': '7fdd9070cc96fe6d388df02e10443ac172a80d2458d06299c1d508d02b042606',
    'tests/test_alignment.py': '21b0c7b5ffc2f3cad3054e66a894b0c0ffb2e0b8145a19766470d6e9022812b7',
    'tests/test_dependency_mirror.py': '5e6eac4cd0ce67a9f961922c289fd9838eb0b79573f015a910d5c683a94cc0c4',
    'tests/test_engine.py': '47512b490d5a6f789eb0097cda6590f0a45bd41cc2e0a69262a38f9d42fb8304',
    'tests/test_guard.py': 'a754b73b70c290d3aa5e402d686e76fd81d360ba6c70e0e065543619946da8a4',
    'tests/test_launcher.py': 'dbf1908f960b2e4a49e41a277423bc1995640b109f27c7b01a7bdcc8b4224647',
    'tests/test_macos_launcher.py': 'd4ef120a168a6a6c208ac02a1bbc257e38b3c84130c3cb0908321559a70ef1d4',
    'tests/test_mirror_profiles.py': '231d268a01010fd61f94d3b956851d07f37b9f06a0644b022d2d5d634c6494e7',
    'tests/test_mux.py': '2b238c3390f9dca5ba6ab4b78f58495ca0dcf549931ab60da183801aa3fbb5e8',
    'tests/test_network_feasibility.py': '9d17c308598e4c51739f9a9b4f171b59d521acf19acd109fa2fdcab64fe0b1c7',
    'tests/test_network_policy.py': '420630a7d741e9bab56b4f36fe6355695950b8dedecd6971198793fde7465519',
    'tests/test_platform.py': '3ba44f1d77b50fbcff62d584bf07995b2662e10b7350f1c3fe0066314865cf5f',
    'tests/test_qualification.py': '4cb71d3af08c46ff3a802c5900b2f78977826e49d8b81ebccfee0ac76fe348ac',
    'tests/test_session.py': '8367352f0840f390287fb9a3397d706f42af58984009f05ff56983e7017ed38f',
    'tests/test_setup.py': 'f03ed6d582ad7837f8e1298e1069b582bbfc14d8c35a7111536bfbe3afb5bf0d',
    'tests/test_tls_client_hello.py': '7d8f889af0c4a8f6d40038bdbda915f3afa3adc08c47b5506a02180b595b7ccc',
    'tests/test_tls_proxy.py': '77f9dda900a8ee28ef76d018d862bd0475193f5b90840fd29005a04fe4403e83',
    'tests/test_toolchains.py': '94b8e5cc7e4ed26e4746603f16b4fa89ec8183a5bd16d939bb3b31cbf9cff0f3',
    'tests/test_windows_bootstrap.py': '914e03534f0406d498f2982638ee083b42fb593f5cf87b2be016db94bb58e132',
    'tests/test_windows_enter.py': '81512bfb3e5d1b7ac14928a0a05fc68d98cca8a7bc3dba63823a8c86e789ae5b',
    'tests/tls_binding_fixture.py': '062fe63ec1fc8ad399199a5f5823515070d5d1fa4ac62607f8722a61347f3331',
    'tests/windows/shim_tests.ps1': '47c58d3e5df41c5b8c52a4c37968833efab1a5349fcd425fd3175b880114e20b',
}


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def differences(root):
    """Changed, missing and extra shared files below ``root``."""
    found = []
    for name, expected in sorted(MANIFEST.items()):
        path = root / name
        if not path.is_file():
            found.append('missing ' + name)
        elif digest(path) != expected:
            found.append('changed ' + name)
    for directory in CLOSED_DIRECTORIES:
        for path in sorted((root / directory).rglob('*')):
            relative = path.relative_to(root)
            if path.is_file() and not any(part in SKIPPED_PARTS for part in relative.parts) \
                    and str(relative) not in MANIFEST:
                found.append('extra ' + str(relative))
    return found


def identifiers(root):
    return json.loads((root / 'agent/profile.json').read_text())['identifiers']


def literals(root, names):
    pattern = re.compile('|'.join(map(re.escape, names)), re.IGNORECASE)
    found = []
    for name in sorted(MANIFEST):
        for number, line in enumerate((root / name).read_text(errors='replace').splitlines(), 1):
            if pattern.search(line):
                found.append(f'{name}:{number}: {line.strip()[:120]}')
    return found


def scratch_copy(directory):
    copy = Path(directory)
    for name in (*CLOSED_DIRECTORIES, 'tests', 'agent'):
        if (ROOT / name).is_dir():
            shutil.copytree(ROOT / name, copy / name, ignore=shutil.ignore_patterns(*SKIPPED_PARTS))
    return copy


class ReferenceCopy(unittest.TestCase):
    def test_shared_files_match_the_reference_manifest(self):
        self.assertEqual(differences(ROOT), [])

    def test_manifest_detects_changed_missing_and_extra_files(self):
        with tempfile.TemporaryDirectory() as directory:
            copy = scratch_copy(directory)
            target = copy / 'network/control.py'
            target.write_bytes(target.read_bytes() + b' ')
            setup = copy / 'setup/common.py'
            setup.write_bytes(setup.read_bytes() + b' ')
            (copy / 'network/mux.py').unlink()
            (copy / 'network/local.py').write_text('')
            self.assertEqual(differences(copy), [
                'changed network/control.py', 'missing network/mux.py', 'changed setup/common.py',
                'extra network/local.py'])

    @unittest.skipUnless((ROOT / 'agent/profile.json').is_file(), 'agent profile not written yet')
    def test_shared_files_contain_no_agent_identifiers(self):
        self.assertEqual(literals(ROOT, identifiers(ROOT)), [])

    @unittest.skipUnless((ROOT / 'agent/profile.json').is_file(), 'agent profile not written yet')
    def test_scan_detects_an_injected_identifier(self):
        with tempfile.TemporaryDirectory() as directory:
            copy = scratch_copy(directory)
            target = copy / 'network/control.py'
            target.write_text(target.read_text() + '\n# ' + identifiers(ROOT)[0].title() + ' literal\n')
            found = literals(copy, identifiers(ROOT))
            self.assertEqual(len(found), 1)
            self.assertTrue(found[0].startswith('network/control.py:'))

    def test_sibling_checkout_at_the_reference_tag_matches(self):
        if not (SIBLING / '.git').exists():
            self.skipTest('no sibling sandbox-container checkout')
        commit = subprocess.run(['git', '-C', str(SIBLING), 'rev-parse', '--verify', '-q',
                                 REFERENCE_TAG + '^{commit}'], capture_output=True, text=True)
        if commit.returncode:
            self.skipTest('sibling checkout has no ' + REFERENCE_TAG)
        self.assertEqual(commit.stdout.strip(), REFERENCE_COMMIT)
        with tempfile.TemporaryDirectory() as directory:
            archive = subprocess.run(['git', '-C', str(SIBLING), 'archive', REFERENCE_TAG, *sorted(MANIFEST)],
                                     capture_output=True, check=True).stdout
            subprocess.run(['tar', '-x', '-C', directory], input=archive, check=True)
            self.assertEqual(differences(Path(directory)), [])
            result = subprocess.run(['diff', '-r', '-x', '__pycache__', '-x', 'bin', directory + '/network',
                                     str(ROOT / 'network')], capture_output=True, text=True)
            self.assertEqual(result.returncode, 0, result.stdout + result.stderr)


if __name__ == '__main__':
    unittest.main()
