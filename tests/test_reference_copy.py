"""Per-agent check that the shared components equal the hull-core reference copy.

Complements the shared ``tests/test_alignment.py`` (identifier scan and
wrapper consistency) with a byte-identity check: ``network/``, ``setup/`` and
the shared tests must stay byte-identical to ``hull-core`` at the reference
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
REFERENCE_TAG = 'hull-ref-20'
REFERENCE_COMMIT = '1c2859840711160633d319274258df359e025ba0'
SIBLING = ROOT.parent / 'hull-core'
# Shared directories whose complete file set is fixed by the manifest.
CLOSED_DIRECTORIES = ('.github', 'launcher', 'network', 'setup')
SKIPPED_PARTS = ('__pycache__', 'bin')
MANIFEST = {
    '.github/scripts/package_release.py': 'a5db48e8976bbd2198ba3373f256e097f828be3b43f64e674b079c497debfb67',
    '.github/scripts/privacy.py': '171cd5a8f212656a8470389a1d09bdccead5743878d7283de5a40945ee66784a',
    '.github/workflows/ci.yml': '1285f47648ccea4ba06274572d5782c35fcbb87410e2292ff27488c74eda1f5f',
    '.github/workflows/release.yml': '2feba27a63b3a49d02aed8699effa6c4e2a8912630bb1442d0856b19c8e29002',
    'launcher/core.sh': '1aafb6303c1212544bf7f069da0e31d86dbf745922deecb784f5ea0c0db8a651',
    'launcher/engine/.containerignore': '41145317329e25d97b965c86958e771887bf4501b604b1491920ba3e220010f1',
    'launcher/engine/Containerfile': '0c4e179ea67c42227e157e1529ac82eed8fdd076d0ef449554c2e571473ff8da',
    'launcher/engine/cgroup.sh': '55d44f034c88f423b8a06c685455aa516f2932ccccec99a753be96b758870387',
    'launcher/engine/containers.conf': 'ab3662c9cfa81b317d36617e2b9e6e5ec4e7f783f5a14bfe274f2f739cc027fa',
    'launcher/engine/entrypoint.sh': '8aaca4242559a846e735fe80690e7fa03b497a8e789f0332d49f4d63bd893863',
    'launcher/engine/resolv.conf': '8e40d95c29f83fe652b8a5d0dfda2ecfd94f9b51e0f406a517de1a3aa3fc6ad5',
    'launcher/engine/start.sh': '71be15dfe695fe96387db6d7511f1ba939d2adce3cec6cf1e6ae8177283dfe99',
    'launcher/engine/storage.conf': '72738687ab1ce2b8277f9d08d2f797908478874eadd510d52037dd818fb21b64',
    'launcher/macos/entry.py': 'e9a99714eeaa11a31aedcc109346909b5f640fad5e61fd4e7cc3419ef7d6e1ad',
    'launcher/macos/guest.py': '4533aefcb775e992e9152b123ff5ad83e384d8753942325a5495c235366eeac2',
    'launcher/macos/machine.py': 'e50069b23804e31cf80f17837c633b41226e02985c4d6932f5944376730317f6',
    'launcher/windows/bootstrap.sh': '35fe292c4451c394ed156970eb3f1a7d686f2a1e38b6a0fce2e261859c385331',
    'launcher/windows/core.ps1': '5bcc94bd27b541502baf0e71d39ce24b044b42c9b0de3500aa8bb131f59ffe54',
    'launcher/windows/enter.sh': 'dd0d2d2bca8be8fc79917f0fcc81ec6aff9f44b48bb562fb63eaa959a2026c94',
    'launcher/windows/install.ps1': 'fe2f733afa97ad943c42e71eafb61d09bbd8c2b73cbce512c72e7f8747dadd26',
    'launcher/windows/machine.ps1': '609562d87cf14979c499459d8ade6ae8c24ce64bd87903456566de9a5b90be18',
    'launcher/windows/user-path.ps1': 'f72b1181925d8a1844d2e587ee0018f44b15ebc2b70c45df6f4e7bc912ef6458',
    'network/.containerignore': 'e5c672b142190365390c64057071e3701ee78146f800386fb851d646d5a2677f',
    'network/Containerfile': '8ee8cc127bc6342b84815a56f3b7ab14cb6a549c842134e28cf2b375092ed9f2',
    'network/README.md': 'a3d9de485049422aa8d741395d508467ea0d472512a8c29fc60fbd7876e4e164',
    'network/agent_budgets.py': '316e82ece5e6cd29014fc31b4fd3d693fb91b4fb9ceba00dc462ad75fd7fdb41',
    'network/agent_profile.py': 'c1ccef29283731a1a48cd72aed02ac4d0dd9d2bb59754c804ceb6e4a179ded4c',
    'network/build-guard.sh': 'f38421398cff75fcca0550ecf796b9401c044a3519d5ef40e97b5d16e9a6042b',
    'network/control.py': '59e4c542071816239552e216a7eab00e7a0759ad4820976398b47d23f60e4284',
    'network/guard-build.Containerfile': '7b5f40051f0fa76c42d22d656aeb9016be32e13ddef7c3eb39e03bd4bf1993be',
    'network/guard.c': 'aa16d779413a6b394ee9f5fca3fed6a045bed26c6dec35e6c4f17f93063331a4',
    'network/guard_landlock.h': '570306b4eac536c778eaf5367ec965e45dcdc9fdcbe1a2a45100a4a2bb83a227',
    'network/guard_seccomp.h': '862b333b5af5268fc1217ceb2eede9789fb65c81b2f187cc69272562e8c3f4d2',
    'network/hull-fetch': '76e6fd5af28a46d1820965dcdac5276c89c8e8e47d4c21e48709de4a5d745fd0',
    'network/mirror.py': 'f319f73b1195bc90e588f8dc483412d0ba5a2cac8673f5b4a93606e3e3e1aaa5',
    'network/mirror_cache.py': 'f86936d3bbe88ecaf57f3bb8ad461b988e76416db6cb2a60c471a9947b52a021',
    'network/mirror_metadata.py': '058a6d1038306e31241dcd3b802cd522ac2ad00a4d4d6a6534f802302e0fed15',
    'network/mirror_policy.py': '991c85175c9141af72b8ef03ed9a578cf4457dce2d7a34cc9f55ec53d4139e62',
    'network/mirror_settings.py': 'aa45ab64747fc80a11535dbce8fb7f0f63f53f48ddf899ff1969ebc79932558c',
    'network/mux.py': '832cb309d5e546e844e5229e86b5f4a9ad5d2ee5befef07c4e6d3b3740aa2d28',
    'network/platform_check.py': 'c9a0995a31b35db520ca1c0aef7934917a1d63f2fe56b08a28f49e8c1e4b9102',
    'network/policy.py': 'd89024e21835dbedf0056650340b12c57ffaa419b73fc469ce3363aa62ff77e2',
    'network/proxy.py': 'c459146bbaa57d731de4ad62be96009daf9cb4b9c88f913e84781b24dcab987b',
    'network/proxy_hardening.py': '4aa656248c0e616cbfd30ac70cf4429237c9ff7c66f3a2e906abcc909f1041cb',
    'network/qualification_peer.py': '6adf4606344265844234b61fd53073f4f968cd59fa12da1996a6386bc2b0e5b0',
    'network/qualification_probe.py': '97c7a102022b39c6cea4b964f7a5bdbfbfa5c2ee6412060f798997c7795b0d99',
    'network/qualification_proxy.py': 'bef33f887caad67611dc635e39296b0010e6809c9911c3b40d538397d122a0a6',
    'network/qualification_records.py': 'bcc24cba07b9dcae999df773fdd350da8890749f2e66a1a19e3da64d549393ea',
    'network/qualification_runtime.py': 'ecf02012f538cb6f4230b090ca6f78d25e5a1cb61dcb09cb4fd5c232200f85a8',
    'network/qualify.py': 'fb5167c99e7855bedd5b6c584219b3a970ffa7fc6876aada83e528d12445e181',
    'network/relay.py': 'c8c11d553d366cc3996515c43643c91a102ba8d7ce81eaf727554b5e0a0cf83e',
    'network/release_acceptance.json': '50c7caa261f64c534af10d02d6420d5b08ffd20d1a8cc25a6321350bf186cefe',
    'network/resolv.conf': '8e40d95c29f83fe652b8a5d0dfda2ecfd94f9b51e0f406a517de1a3aa3fc6ad5',
    'network/revisions.py': '41257d6ae7449e1ac0b553e314c1e65a32b73fe2d2cebb6e55e986004b5d22cd',
    'network/session.py': '817b846e22ec6ac1753996b248560b7bdd3b3cf2911e675bae604c21770c5206',
    'network/tls_client_hello.py': 'a4ce71c1710cb1dba7c9ad5889b16549b5d7ebb4a7ae7c2edbf96eab32771e80',
    'setup/acl.py': 'b58c5dae938472d765bf06f5081532fdc5605f9005bf7eed4cbddf1cdffff846',
    'setup/cache.py': 'd8a3a4805bb800baca4ce219eb9e1e281d2f9d3a997755fbaebfd54bd386eeda',
    'setup/common.py': '54b2f4bf9b55695a3ef947c232fc2ae94669745cc6d6e385c2018cbc4064422d',
    'setup/diagnostics.py': 'd6f2a81010f115f5631c829ccc70c39ba329b1baf44b393e34a33a884a3bdc3d',
    'setup/engine.py': '586e0bf18a3610494c428b725edec1921dbfe5057f3b711f9e1c437d90c14e6d',
    'setup/family-paths.json': '47e711e5c3bfbb16169e360d1aca261ff03159117a5680b63ce7fc29560472b0',
    'setup/launch.py': 'c1d8ae86843a2da5ea2c9aaf234161fb8d69945f603e29befbcffdf0111954e9',
    'setup/mirrors.py': '187d82d2198e955402fb712d4a65e5c777c2320f09941ea735cbc205bc7c3cda',
    'setup/netlog.py': '0fdf9834770c019bbff919b5bd7bfbb51fa6852e0229b85c5ad705d11dce1e82',
    'setup/setup.py': 'e9ab0388a76ed69f98bf9c697b9351eb8df5dc66d42c7633bdef120859d0c30a',
    'setup/smoke.py': 'd6eaf1899877b8b3c4f8433d41e57afd557bd528629ddd0030941fe322e985ea',
    'setup/toolchains.py': 'c0921d77f17fb667ab493de06d87e47161a2b401f5dd62a75fd027fb602cf316',
    'tests/fake_podman.py': 'f7bb3ee78df82ce581309f2ab58f44caca63448138b9ab5ebf85bc24f205ccd5',
    'tests/fixtures/agent/help.txt': '88e49b62b113b5a2aecf07c3f3ca9184ecbf65edb04782d3a077ec3020410e85',
    'tests/fixtures/agent/help/acl.txt': 'ef24d5dce43f28a19d3180639e9bd92037a61eed0e7d379cebb523dc14db5191',
    'tests/fixtures/agent/help/cache.txt': 'd9df1c5e19eb5e227fa8a999f347a4002200572411539d45c632a2d459193755',
    'tests/fixtures/agent/help/main.txt': '5082304fcf752465e5f95bb8888d5c2f4d076bd5a1c63c79853f7cbd1a87e58d',
    'tests/fixtures/agent/help/mirror.txt': 'a39dafc8c1e8bef12024f98087f0b420595a147bd997dceba2a7ffbe90386007',
    'tests/fixtures/agent/help/netlog.txt': '5214242ec7e35b5bfe409f58949cd2a5721996660dc47dcb0ffc664f93eed821',
    'tests/fixtures/agent/help/toolchain.txt': '2720a5895ef39cec4d492217d6ddf7a40da492dfe755e8d831bdab5ae1353a51',
    'tests/fixtures/agent/launcher.sh': '463dea1dd93aea0c97c2bce3a6c915bd3c5fa680ac946fe315a11e346e9121df',
    'tests/fixtures/agent/policies/default.json': '4a990d9c90c90401c019faf5c7a96c083ae510b7a3507af584fec1f5bef8bb6f',
    'tests/fixtures/agent/profile.json': '08cdc5ab9e6ac4c960f2dcadbd6c69cf92164c0550d87b9abb03e2c67c2de6d9',
    'tests/fixtures/shell-agent/help.txt': 'e3b0c44298fc1c149afbf4c8996fb92427ae41e4649b934ca495991b7852b855',
    'tests/fixtures/shell-agent/help/acl.txt': 'ef24d5dce43f28a19d3180639e9bd92037a61eed0e7d379cebb523dc14db5191',
    'tests/fixtures/shell-agent/help/cache.txt': '7b7058b04fa87aa535ba5d2408d13b1560a1b1aafeba36406d19c170f2fc1a3f',
    'tests/fixtures/shell-agent/help/main.txt': 'dcaeefc33c8a782bda68f865205e348c68bcf3c7b333464570de1804b71e0b7d',
    'tests/fixtures/shell-agent/help/mirror.txt': '79d0233228881aa4dc9ac5077aaf7e8ad50f2ddfcd2172c234269762abc8102f',
    'tests/fixtures/shell-agent/help/netlog.txt': 'c886e9cb34a50d8c20b26f7b4deccba7dc513c15930fb662dd488656e85934fe',
    'tests/fixtures/shell-agent/help/toolchain.txt': '163a487653dbd5ef3e1b437a88860ad8d393312550b7d823118e7f9a725a736f',
    'tests/fixtures/shell-agent/launcher.sh': '929ece5b9af89e66799dd4d00eefcebc95144b80d5c4d0e8fe026c4d532de2ab',
    'tests/fixtures/shell-agent/policies/default.json': 'a4a765ecaa63acb1f3aed3838b3f409a3c19dca57346ab284ce5ceda96b5f1fc',
    'tests/fixtures/shell-agent/profile.json': '1bc80a9c06c6ca9935ca46914046b7631d97908e6ab4262987b3fddca9566c6b',
    'tests/guard_bind_fixture.py': 'd6e4eb85cedb249ec9c6b4f2a026d14acbd5e1309a63ac036647be06781287cc',
    'tests/guard_mux_fixture.py': 'c641e419f5f2939c0c0af34d8a19dfcbcdf42302e0686e2d446bfad1bfc85f3d',
    'tests/guard_runtime_fixture.py': 'cf5e7a7742676449e2509b21708247093cfd897aad682c1794cb761650b1b6c3',
    'tests/guard_syscall_mock.c': '09d46dd752fdbdf544c5b65e9cc03d9bd24b2badfd9a07f260f8e3050915dd6b',
    'tests/guard_terminal_probe.py': 'a4e5a6486c73c8cd3a43867e349e9cbe7b3721514e763152e2045c9cb6155f03',
    'tests/idle_mux_fixture.py': 'a85aff09892732f71f1c8436465a9d531dd027eab7cdc158c9073005d6508d58',
    'tests/mux_failure_fixture.py': 'a53da415f54bf98cceca6e546d705969c69a4d5619f5b3584cb35214353669b6',
    'tests/mux_fault_boundary.py': '0a07e27c1bb1536826aba4ca1ac1cb5ba838fbb5e1016c375f0cc981b64659ce',
    'tests/network_fixture.py': '1ca72af54ca825c4c081d04a26fd2a7deeeee9b785bd8da6aa945c2e87050786',
    'tests/proxy_budget_fixture.py': 'cde9c888d3842045752a93ec1963110749a3d9cd4d48ef76d199e0b4847fea67',
    'tests/sandbox_profile.py': 'cb17cee77c8676ec00a39c7bd18751dc3690cd4b277a76cc8127b1b025ce0265',
    'tests/test_acl.py': 'c8c98265df43aa798cb8d7adaa9c6c1ddfd2be72c47e872bff8fde6e6352b705',
    'tests/test_agent_profile.py': 'c46bb23698d5960c5e4e0fc3019474e7f708fb21b238a4322dddcc86ae1b610e',
    'tests/test_alignment.py': 'a79cc6b37974e8c20e35351506517c2c8fdfba3ceb585b384971f8c0d183441a',
    'tests/test_cache.py': '108f09af01ec4a8cf2146ff4732d8d1fcf190c75898084de9c0f75985eef668b',
    'tests/test_dependency_mirror.py': 'ad94e26206e8d303dea92388545df0190fa413a444f776845d7c4b7f524ccea4',
    'tests/test_engine.py': '127808e27029512b76ace7e32e80377d1750458946ddb4bb4bf97ad13078ee25',
    'tests/test_guard.py': '6452ba46c40f9442b369b9f2b8509bfed9161f7fe3c20ac021df4402b207c818',
    'tests/test_launcher.py': 'b241454e9fe75bab44b38105299f86ee3613434e342a1d6cc565747a70eb178c',
    'tests/test_macos_launcher.py': '68792d634824014a020bdd105a4578b21f8086d477fb3415028dd0c6a95b198f',
    'tests/test_mirror_profiles.py': '2c1e62f8aab237bc77d084746b444297ad23a52f4b2c80ff8869f8f50f8ad83e',
    'tests/test_mux.py': '2b238c3390f9dca5ba6ab4b78f58495ca0dcf549931ab60da183801aa3fbb5e8',
    'tests/test_netlog.py': '98f96053da38d2592ab4614cfe0b741ca5af05eba8edb23012e265f9e11bda57',
    'tests/test_network_feasibility.py': 'a03d12f3fc512c9e1a89a9eb84d40446931e9c94266906a05c248730528338ac',
    'tests/test_network_policy.py': 'de7b49e56b5c2889f9fcd1ddd7bc6b840943dbe653120772bc8cfec2ad560397',
    'tests/test_platform.py': 'b1062436cc2685d61aef8719c7e89dea715d34ba5215cc8b4fd8cbc306728de8',
    'tests/test_qualification.py': 'c8aa3cd25454826608b0c8bdecc4fb8f2261365b5ed527e4839dd1b6b7118a84',
    'tests/test_release_packaging.py': 'd7d9809e7b5642d925ce0db80db7443a09ade353bf6b59d8dfafb47a4e07561f',
    'tests/test_session.py': '130c79e0e4839e4313d94daf580167eabda14be1f29e49cf4a21569b2da58d2c',
    'tests/test_setup.py': '62be5dc7f62fed7a94a0026dd00c31a7ce199391d8e9b0c933b298afe8b16fa8',
    'tests/test_tls_client_hello.py': '7d8f889af0c4a8f6d40038bdbda915f3afa3adc08c47b5506a02180b595b7ccc',
    'tests/test_tls_proxy.py': '5e3c3a3b629b7a0813035f0a82c071d7db12318ffb07ba19a2b7b77fb6c88ecc',
    'tests/test_toolchains.py': 'e9d2a67d54b4f98d26eebad95c0143cae5f666b8342898eab1d8e43142c5a43f',
    'tests/test_windows_bootstrap.py': 'c9d473b1d9098a514276d6cec33b1159aa0ef96c29c224e87a00d394d0df33c3',
    'tests/test_windows_enter.py': '9b9c87d121c7bd29b0354030c68a51623a609b93a73ff46b1d2e91a3dadd78cb',
    'tests/tls_binding_fixture.py': '062fe63ec1fc8ad399199a5f5823515070d5d1fa4ac62607f8722a61347f3331',
    'tests/windows/shim_tests.ps1': '78f184c26c97b068b8437b66eec2e711538fff5ac52e9cb3d98971912a7fc399',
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
        # The shared family inventory names every wrapper by design.
        if name == 'setup/family-paths.json':
            continue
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
            self.skipTest('no sibling hull-core checkout')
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
