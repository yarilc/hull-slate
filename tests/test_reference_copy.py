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
REFERENCE_TAG = 'hull-ref-23'
REFERENCE_COMMIT = 'b9ec8a27b70bf455a633b19f6da928484fff8e1b'
SIBLING = ROOT.parent / 'hull-core'
# Shared directories whose complete file set is fixed by the manifest.
CLOSED_DIRECTORIES = ('.github', 'launcher', 'network', 'setup')
SKIPPED_PARTS = ('__pycache__', 'bin')
MANIFEST = {
    '.github/scripts/package_release.py': '80681f3937e7d74229b000e308bffd7c27d6d8b1986e294e827b06ba050d27b3',
    '.github/scripts/privacy.py': '0592862a6117160e707f5113e3a8d3d9492270ff15fec2b1b6ce4dca1e56214a',
    '.github/workflows/ci.yml': '1285f47648ccea4ba06274572d5782c35fcbb87410e2292ff27488c74eda1f5f',
    '.github/workflows/release.yml': '2feba27a63b3a49d02aed8699effa6c4e2a8912630bb1442d0856b19c8e29002',
    'launcher/core.sh': 'd56f0e1713db10937893b92494f1018455dec8a7f7c01796d826ae8d7992ba34',
    'launcher/engine/.containerignore': '41145317329e25d97b965c86958e771887bf4501b604b1491920ba3e220010f1',
    'launcher/engine/Containerfile': '0c4e179ea67c42227e157e1529ac82eed8fdd076d0ef449554c2e571473ff8da',
    'launcher/engine/cgroup.sh': '55d44f034c88f423b8a06c685455aa516f2932ccccec99a753be96b758870387',
    'launcher/engine/containers.conf': '9622c44cf2e3d89bf86098b88f08f02d05a8de1f6d248a87b09e0992a62e1687',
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
    'network/README.md': 'd598429bec348ab1d55c323c767bafcb49b84a449f49d9b7554aefb33c190be7',
    'network/agent_budgets.py': '316e82ece5e6cd29014fc31b4fd3d693fb91b4fb9ceba00dc462ad75fd7fdb41',
    'network/agent_profile.py': 'c4bdba7e7db0e4fc38b6f421304ff598351bacdaaf1b8be47fd000d603ef9563',
    'network/build-guard.sh': 'f38421398cff75fcca0550ecf796b9401c044a3519d5ef40e97b5d16e9a6042b',
    'network/control.py': 'ae67136e802d6be4792d6577be24a5c2bc3783d2042cc664ddec85e85440cfc9',
    'network/guard-build.Containerfile': '7b5f40051f0fa76c42d22d656aeb9016be32e13ddef7c3eb39e03bd4bf1993be',
    'network/guard.c': 'aa16d779413a6b394ee9f5fca3fed6a045bed26c6dec35e6c4f17f93063331a4',
    'network/guard_landlock.h': '570306b4eac536c778eaf5367ec965e45dcdc9fdcbe1a2a45100a4a2bb83a227',
    'network/guard_seccomp.h': '862b333b5af5268fc1217ceb2eede9789fb65c81b2f187cc69272562e8c3f4d2',
    'network/hull-fetch': '49085f23809eacfee0be8085a0069744505246a049983545d1949b466eb34326',
    'network/mirror.py': 'f319f73b1195bc90e588f8dc483412d0ba5a2cac8673f5b4a93606e3e3e1aaa5',
    'network/mirror_cache.py': 'f86936d3bbe88ecaf57f3bb8ad461b988e76416db6cb2a60c471a9947b52a021',
    'network/mirror_metadata.py': '058a6d1038306e31241dcd3b802cd522ac2ad00a4d4d6a6534f802302e0fed15',
    'network/mirror_policy.py': '10ab5d943105643ccded80d4477e92b45bd46d98b9ba14087d2b3a550474fdf9',
    'network/mirror_settings.py': 'aa45ab64747fc80a11535dbce8fb7f0f63f53f48ddf899ff1969ebc79932558c',
    'network/mux.py': '832cb309d5e546e844e5229e86b5f4a9ad5d2ee5befef07c4e6d3b3740aa2d28',
    'network/platform_check.py': 'c9a0995a31b35db520ca1c0aef7934917a1d63f2fe56b08a28f49e8c1e4b9102',
    'network/policy.py': 'd89024e21835dbedf0056650340b12c57ffaa419b73fc469ce3363aa62ff77e2',
    'network/proxy.py': 'f409c3cf6387f8954cf65dd32ab1abb52a4a14f3f7dd1ee908abc63303291336',
    'network/proxy_hardening.py': '4aa656248c0e616cbfd30ac70cf4429237c9ff7c66f3a2e906abcc909f1041cb',
    'network/qualification_peer.py': '6adf4606344265844234b61fd53073f4f968cd59fa12da1996a6386bc2b0e5b0',
    'network/qualification_probe.py': '939f8db085e11aa6386d94f053e91a4f3bfaa04fba7ee4750599866e342dc0bf',
    'network/qualification_proxy.py': '3257c57975b0a907459cdeff3cafd44ee68c71919d6f79a6dabfbf20a88c2db1',
    'network/qualification_records.py': '6e55b1a7332e5ccb902330a4814bd3598f1294454631fc4e98973a306619e95a',
    'network/qualification_runtime.py': 'ecf02012f538cb6f4230b090ca6f78d25e5a1cb61dcb09cb4fd5c232200f85a8',
    'network/qualify.py': '82d733805de1f5e73d2123abe5eda8a6da7708562e2b4d36d75c13b6c37aadad',
    'network/relay.py': '6267dda3ea36cd609edf2121e1beea5e799dc1de7add675bad930b9ad0188d2f',
    'network/release_acceptance.json': '50c7caa261f64c534af10d02d6420d5b08ffd20d1a8cc25a6321350bf186cefe',
    'network/resolv.conf': '8e40d95c29f83fe652b8a5d0dfda2ecfd94f9b51e0f406a517de1a3aa3fc6ad5',
    'network/revisions.py': '41257d6ae7449e1ac0b553e314c1e65a32b73fe2d2cebb6e55e986004b5d22cd',
    'network/session.py': '5a02d13c6550154d374b3a6a26729e140ce01b9cc096b57d2176a3a0e28be09e',
    'network/tls_client_hello.py': 'a4ce71c1710cb1dba7c9ad5889b16549b5d7ebb4a7ae7c2edbf96eab32771e80',
    'setup/acl.py': 'cd235f6ff0715d5cfcf7e4306be945106a00aa809adcc02ea2917cad0c788237',
    'setup/cache.py': 'd8a3a4805bb800baca4ce219eb9e1e281d2f9d3a997755fbaebfd54bd386eeda',
    'setup/common.py': 'a0a5fb4267301b2322f7b8f44e2fd2f3799f19550729a08d5d71b4604b19f594',
    'setup/diagnostics.py': 'd6f2a81010f115f5631c829ccc70c39ba329b1baf44b393e34a33a884a3bdc3d',
    'setup/engine.py': '4af714be02564803a53acbef7298898a3208997376ca951e368b7a44be8f0d45',
    'setup/family-paths.json': '47e711e5c3bfbb16169e360d1aca261ff03159117a5680b63ce7fc29560472b0',
    'setup/launch.py': 'c1d8ae86843a2da5ea2c9aaf234161fb8d69945f603e29befbcffdf0111954e9',
    'setup/mirrors.py': '187d82d2198e955402fb712d4a65e5c777c2320f09941ea735cbc205bc7c3cda',
    'setup/netlog.py': '60faff763f9890bc1ce247e791dc225736d9622485f24ac1852135d46e3eafed',
    'setup/setup.py': '4561a040ee5c842072fc5b05ac9a177c94e50ef89802589ec83ab0b4b2b2da4a',
    'setup/smoke.py': 'd6eaf1899877b8b3c4f8433d41e57afd557bd528629ddd0030941fe322e985ea',
    'setup/toolchains.py': '6bb585ebad23b2f435a05b42c55fe55c3ec56ec6d0fb3a473b7eaa5b84a76f82',
    'tests/common_runtime_cases.py': 'f52d9d26643fdf7c8ed66c55ab71b1cd0053a03efb1cda86894594d063aa17d2',
    'tests/engine_runtime_cases.py': '57e6b708ec89c5e93ae0abb93e66a46b9d8952989127bd529fbae94e2492b505',
    'tests/fake_podman.py': '6799b3b68d697957557cb958a7bafae780cf79ef11c1738b2af2af53ace4a956',
    'tests/fixtures/agent/help.txt': '88e49b62b113b5a2aecf07c3f3ca9184ecbf65edb04782d3a077ec3020410e85',
    'tests/fixtures/agent/help/acl.txt': 'bf032e9f471fc465af63187b97a8a668162f8e5f370d2eb04c293ae726b54314',
    'tests/fixtures/agent/help/cache.txt': 'd9df1c5e19eb5e227fa8a999f347a4002200572411539d45c632a2d459193755',
    'tests/fixtures/agent/help/main.txt': 'b5648f0e95f839130af080154b087d1856db91bb1d5897393c14662b40b9b91b',
    'tests/fixtures/agent/help/mirror.txt': 'a39dafc8c1e8bef12024f98087f0b420595a147bd997dceba2a7ffbe90386007',
    'tests/fixtures/agent/help/netlog.txt': '3627fe882c4577a69f5f81e9fec80f5a387ee67c570674abcc3e69e8690bdb70',
    'tests/fixtures/agent/help/toolchain.txt': 'cb6a0bda6ff299d8abdd4670609eb2798bde202d14126f8a7671d81e9b2b232f',
    'tests/fixtures/agent/launcher.sh': '463dea1dd93aea0c97c2bce3a6c915bd3c5fa680ac946fe315a11e346e9121df',
    'tests/fixtures/agent/policies/default.json': '4a990d9c90c90401c019faf5c7a96c083ae510b7a3507af584fec1f5bef8bb6f',
    'tests/fixtures/agent/profile.json': '08cdc5ab9e6ac4c960f2dcadbd6c69cf92164c0550d87b9abb03e2c67c2de6d9',
    'tests/fixtures/shell-agent/help.txt': 'e3b0c44298fc1c149afbf4c8996fb92427ae41e4649b934ca495991b7852b855',
    'tests/fixtures/shell-agent/help/acl.txt': 'bf032e9f471fc465af63187b97a8a668162f8e5f370d2eb04c293ae726b54314',
    'tests/fixtures/shell-agent/help/cache.txt': '7b7058b04fa87aa535ba5d2408d13b1560a1b1aafeba36406d19c170f2fc1a3f',
    'tests/fixtures/shell-agent/help/main.txt': '784d899d15c1c65c240318cb37ee003ad7e44ed7e4ddd0eff31edb38e09b7c1e',
    'tests/fixtures/shell-agent/help/mirror.txt': '79d0233228881aa4dc9ac5077aaf7e8ad50f2ddfcd2172c234269762abc8102f',
    'tests/fixtures/shell-agent/help/netlog.txt': '9ce7cdc7f8c49026181ec335ab021f9036b2ab754b2fc894e975f6865dc006c1',
    'tests/fixtures/shell-agent/help/toolchain.txt': '44c8d8d0b1c2d8f52c8c12c1a420059b46341124265ad707689c4467827ca4c5',
    'tests/fixtures/shell-agent/launcher.sh': '929ece5b9af89e66799dd4d00eefcebc95144b80d5c4d0e8fe026c4d532de2ab',
    'tests/fixtures/shell-agent/policies/default.json': 'a4a765ecaa63acb1f3aed3838b3f409a3c19dca57346ab284ce5ceda96b5f1fc',
    'tests/fixtures/shell-agent/profile.json': '1bc80a9c06c6ca9935ca46914046b7631d97908e6ab4262987b3fddca9566c6b',
    'tests/guard_bind_fixture.py': 'd6e4eb85cedb249ec9c6b4f2a026d14acbd5e1309a63ac036647be06781287cc',
    'tests/guard_mux_fixture.py': 'c641e419f5f2939c0c0af34d8a19dfcbcdf42302e0686e2d446bfad1bfc85f3d',
    'tests/guard_runtime_fixture.py': 'cc62af33f2fa432fe134b7ed3381db7125b489ce72b47eb0c1b39c0d72bafd0b',
    'tests/guard_syscall_mock.c': '09d46dd752fdbdf544c5b65e9cc03d9bd24b2badfd9a07f260f8e3050915dd6b',
    'tests/guard_terminal_probe.py': 'a4e5a6486c73c8cd3a43867e349e9cbe7b3721514e763152e2045c9cb6155f03',
    'tests/idle_mux_fixture.py': 'a85aff09892732f71f1c8436465a9d531dd027eab7cdc158c9073005d6508d58',
    'tests/mux_failure_fixture.py': 'a53da415f54bf98cceca6e546d705969c69a4d5619f5b3584cb35214353669b6',
    'tests/mux_fault_boundary.py': '0a07e27c1bb1536826aba4ca1ac1cb5ba838fbb5e1016c375f0cc981b64659ce',
    'tests/network_fixture.py': '1ca72af54ca825c4c081d04a26fd2a7deeeee9b785bd8da6aa945c2e87050786',
    'tests/proxy_budget_fixture.py': 'cde9c888d3842045752a93ec1963110749a3d9cd4d48ef76d199e0b4847fea67',
    'tests/sandbox_profile.py': 'cb17cee77c8676ec00a39c7bd18751dc3690cd4b277a76cc8127b1b025ce0265',
    'tests/spec_alignment.py': 'fee18a039b4827045456a25f07a6caac8c63bf7d32b7e8ccb82ca823c7a89269',
    'tests/systemd-sample.aarch64.Containerfile': '67201d62583ef27901507ad22414da3344b024605daa69786c07e5805c8ca3b9',
    'tests/systemd-sample.x86_64.Containerfile': '3bcc713012482af889f8ff5801fc103bc801dc4dba7a9789838edf1aa4bea297',
    'tests/test_acl.py': 'e68a8aba19a5a6a61aac8eed027d20152bfadb1033460080300cc46810975960',
    'tests/test_agent_profile.py': 'c46bb23698d5960c5e4e0fc3019474e7f708fb21b238a4322dddcc86ae1b610e',
    'tests/test_alignment.py': '37d42a068f7d2c5b3067de5c7d98295d42151063880da4b8e84e254915de5c2a',
    'tests/test_cache.py': '108f09af01ec4a8cf2146ff4732d8d1fcf190c75898084de9c0f75985eef668b',
    'tests/test_dependency_mirror.py': 'ad94e26206e8d303dea92388545df0190fa413a444f776845d7c4b7f524ccea4',
    'tests/test_engine.py': '150251acabbd0403deedbe4364073e4566b8df2e12489e015c48d6c17558bf48',
    'tests/test_guard.py': '97171af757d9a66da000eb96bfce09780ecbdcd16a1cdb89dd5ea2ef95a115d5',
    'tests/test_launcher.py': 'd3d7398e0efc4b1d862a9a0bbd4a698856859edd63e77cd1c3b030fa27c148b6',
    'tests/test_macos_launcher.py': '8fa4a88ca527acc6fd5b67bd298a3dd34e6d4a055914980a5a0b5ff398222503',
    'tests/test_mirror_profiles.py': '2c1e62f8aab237bc77d084746b444297ad23a52f4b2c80ff8869f8f50f8ad83e',
    'tests/test_mux.py': '2b238c3390f9dca5ba6ab4b78f58495ca0dcf549931ab60da183801aa3fbb5e8',
    'tests/test_netlog.py': 'ead6fdc99fd15115c770068a3e35cc999af8127b910c5384c0438ad6a52bad93',
    'tests/test_network_feasibility.py': 'a03d12f3fc512c9e1a89a9eb84d40446931e9c94266906a05c248730528338ac',
    'tests/test_network_policy.py': '73e764401a98e401123582673adcff7d99c9788653ac48931a6e6a5a91c70a71',
    'tests/test_platform.py': 'b1062436cc2685d61aef8719c7e89dea715d34ba5215cc8b4fd8cbc306728de8',
    'tests/test_qualification.py': '0f4859e2dd9531e206ac629b34d127d9e429b549dc4f009392fa6d1d25944b86',
    'tests/test_release_packaging.py': '854acdcac8f84c6640dc0b02b114775bbe2d8172db8ba632c7ec63bfde12ba56',
    'tests/test_session.py': '18d023815f245ff9e85bf34ca0b718f531648f2d48158157641f1cfc827bf238',
    'tests/test_setup.py': 'ee49f47c6dddd23d8993eb09864955011a1cca2e7e89eb01d4c5e0b26a0389b8',
    'tests/test_tls_client_hello.py': '7d8f889af0c4a8f6d40038bdbda915f3afa3adc08c47b5506a02180b595b7ccc',
    'tests/test_tls_proxy.py': 'd52af06d9d3e470f8cf42c8dfdacfe2ab24e407d14b1aae0fd4318675fe57650',
    'tests/test_toolchains.py': '4c720523f6e95bfc5c0984a893289e5098dc78dfa14c9095ff38840cf77ca4ff',
    'tests/test_windows_bootstrap.py': 'c9d473b1d9098a514276d6cec33b1159aa0ef96c29c224e87a00d394d0df33c3',
    'tests/test_windows_enter.py': '9b9c87d121c7bd29b0354030c68a51623a609b93a73ff46b1d2e91a3dadd78cb',
    'tests/tls_binding_fixture.py': '062fe63ec1fc8ad399199a5f5823515070d5d1fa4ac62607f8722a61347f3331',
    'tests/windows/shim_tests.ps1': '3482cea811c5fe3fd598340361ab22cbb26bfc208bdc9890b026dac1716c8538',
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
