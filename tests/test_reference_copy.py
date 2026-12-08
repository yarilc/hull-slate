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
REFERENCE_TAG = 'hull-ref-12'
REFERENCE_COMMIT = '48fa126e3ee389b7012e8659591aa3aa975ce750'
SIBLING = ROOT.parent / 'hull-core'
# Shared directories whose complete file set is fixed by the manifest.
CLOSED_DIRECTORIES = ('.github', 'launcher', 'network', 'setup')
SKIPPED_PARTS = ('__pycache__', 'bin')
MANIFEST = {
    '.github/scripts/package_release.py': '4a68d8b57c45be540220ac825f1aea798eb2a62ce4bb890a5d4d956d7e64212c',
    '.github/workflows/ci.yml': 'a80ed8b47ec72d7cc77b8098f50eb9fdaf78f2614fb80e89948f7b508f9fa3ad',
    '.github/workflows/release.yml': '0696d15d536e44c27f4aeecb28dea1d57b906ae84c6de363bbdbdc21ea124444',
    'launcher/core.sh': '5a97a4a68b0d4f02e7ea0f8391d9a8587945b3fd761dc3760b6912c5258066ef',
    'launcher/engine/.containerignore': '41145317329e25d97b965c86958e771887bf4501b604b1491920ba3e220010f1',
    'launcher/engine/Containerfile': '87d0977942cb68a8cab5384321a6270a4ec8b61dbca2fc49a82b9ab537b597bf',
    'launcher/engine/cgroup.sh': '55d44f034c88f423b8a06c685455aa516f2932ccccec99a753be96b758870387',
    'launcher/engine/containers.conf': 'ab3662c9cfa81b317d36617e2b9e6e5ec4e7f783f5a14bfe274f2f739cc027fa',
    'launcher/engine/entrypoint.sh': '8aaca4242559a846e735fe80690e7fa03b497a8e789f0332d49f4d63bd893863',
    'launcher/engine/resolv.conf': '8e40d95c29f83fe652b8a5d0dfda2ecfd94f9b51e0f406a517de1a3aa3fc6ad5',
    'launcher/engine/start.sh': '71be15dfe695fe96387db6d7511f1ba939d2adce3cec6cf1e6ae8177283dfe99',
    'launcher/engine/storage.conf': '6840d833cd823f2dfff9906b732ea889f5c046118a2acf3063f25c921d85108a',
    'launcher/macos/entry.py': '5bfa9bb5de01e32843db10089d6aeea1c57009423de8be547562d2d289848874',
    'launcher/macos/guest.py': '10b038d3e3ffc2b21878644966b200e4b2840e4d11d0a69286e3c0564b1cf446',
    'launcher/macos/machine.py': 'e50069b23804e31cf80f17837c633b41226e02985c4d6932f5944376730317f6',
    'launcher/windows/bootstrap.sh': '35fe292c4451c394ed156970eb3f1a7d686f2a1e38b6a0fce2e261859c385331',
    'launcher/windows/core.ps1': 'd3b877b1adbc8d454f16a70a5c0d309786e3e1d252ee8b64aeeb5f53cc08d32f',
    'launcher/windows/enter.sh': 'dd0d2d2bca8be8fc79917f0fcc81ec6aff9f44b48bb562fb63eaa959a2026c94',
    'launcher/windows/install.ps1': 'fe2f733afa97ad943c42e71eafb61d09bbd8c2b73cbce512c72e7f8747dadd26',
    'launcher/windows/machine.ps1': '609562d87cf14979c499459d8ade6ae8c24ce64bd87903456566de9a5b90be18',
    'launcher/windows/user-path.ps1': 'f72b1181925d8a1844d2e587ee0018f44b15ebc2b70c45df6f4e7bc912ef6458',
    'network/.containerignore': 'e5c672b142190365390c64057071e3701ee78146f800386fb851d646d5a2677f',
    'network/Containerfile': '5fc77ed50f8d9daa3da79ec3f5e6d93edea3472c516831c8c6ec15d3b1ff60d2',
    'network/README.md': 'ec1ac3194679de93bb71f0e7149436124366cd7442de8944d11d40ba943c76ab',
    'network/agent_budgets.py': '316e82ece5e6cd29014fc31b4fd3d693fb91b4fb9ceba00dc462ad75fd7fdb41',
    'network/agent_profile.py': 'fcf6828dcb8e023a714bcf9cc4fd9684cb87a83827dcfc45e364bb77511c1b84',
    'network/build-guard.sh': 'f38421398cff75fcca0550ecf796b9401c044a3519d5ef40e97b5d16e9a6042b',
    'network/control.py': '2697d965f48099d5fc75f4a2396827016c427d28c0e440fc4b6133bf1359a449',
    'network/guard-build.Containerfile': 'a3b35facaa2ff3b2d16ad1b22f2e778df82532e47425ab7fe1e66d7bf1d70d2a',
    'network/guard.c': 'aa16d779413a6b394ee9f5fca3fed6a045bed26c6dec35e6c4f17f93063331a4',
    'network/guard_landlock.h': '570306b4eac536c778eaf5367ec965e45dcdc9fdcbe1a2a45100a4a2bb83a227',
    'network/guard_seccomp.h': '862b333b5af5268fc1217ceb2eede9789fb65c81b2f187cc69272562e8c3f4d2',
    'network/mirror.py': '0f8b4f18a1a38de03c3bf3f07411725cec01a1285237a71a0730e4eaa7b5364a',
    'network/mirror_cache.py': 'a80e731a4267a2767804afdc2cd3279c8d096618f238d80468b8262c6ec34056',
    'network/mirror_metadata.py': '058a6d1038306e31241dcd3b802cd522ac2ad00a4d4d6a6534f802302e0fed15',
    'network/mirror_policy.py': '09a7a44c6a914419f892af63309f7ea405b817dffc53e48a4926a5b37911f0dc',
    'network/mirror_settings.py': 'aa45ab64747fc80a11535dbce8fb7f0f63f53f48ddf899ff1969ebc79932558c',
    'network/mux.py': '832cb309d5e546e844e5229e86b5f4a9ad5d2ee5befef07c4e6d3b3740aa2d28',
    'network/platform_check.py': 'c9a0995a31b35db520ca1c0aef7934917a1d63f2fe56b08a28f49e8c1e4b9102',
    'network/policy.py': 'd89024e21835dbedf0056650340b12c57ffaa419b73fc469ce3363aa62ff77e2',
    'network/proxy.py': 'cdf0bbf52ccb0f69e7050902c385b38c88d4b0e68025eebfd4f06464dd38ae19',
    'network/proxy_hardening.py': '4aa656248c0e616cbfd30ac70cf4429237c9ff7c66f3a2e906abcc909f1041cb',
    'network/qualification_peer.py': '6adf4606344265844234b61fd53073f4f968cd59fa12da1996a6386bc2b0e5b0',
    'network/qualification_probe.py': '97c7a102022b39c6cea4b964f7a5bdbfbfa5c2ee6412060f798997c7795b0d99',
    'network/qualification_proxy.py': 'bef33f887caad67611dc635e39296b0010e6809c9911c3b40d538397d122a0a6',
    'network/qualification_records.py': 'a1e99775bbdc4f1bd95147527daf852270d1799eda610adcdc7920a1e6f00bb3',
    'network/qualification_runtime.py': 'ecf02012f538cb6f4230b090ca6f78d25e5a1cb61dcb09cb4fd5c232200f85a8',
    'network/qualify.py': 'd2fb37c123e1b882e05f1d2cf17ee0049d0fcdd85f8710ab3b9795fad18a2a98',
    'network/relay.py': 'c8c11d553d366cc3996515c43643c91a102ba8d7ce81eaf727554b5e0a0cf83e',
    'network/release_acceptance.json': '50c7caa261f64c534af10d02d6420d5b08ffd20d1a8cc25a6321350bf186cefe',
    'network/resolv.conf': '8e40d95c29f83fe652b8a5d0dfda2ecfd94f9b51e0f406a517de1a3aa3fc6ad5',
    'network/revisions.py': '41257d6ae7449e1ac0b553e314c1e65a32b73fe2d2cebb6e55e986004b5d22cd',
    'network/session.py': '0c3e204381fd365a322435ba6c990ef610e0b911ef41214d13b721f410afe819',
    'network/tls_client_hello.py': 'a4ce71c1710cb1dba7c9ad5889b16549b5d7ebb4a7ae7c2edbf96eab32771e80',
    'setup/common.py': 'faff31c9c544b667856c44fdde8dd1ec3184e66eb29f7bad42294acaed5e7a8a',
    'setup/diagnostics.py': 'd6f2a81010f115f5631c829ccc70c39ba329b1baf44b393e34a33a884a3bdc3d',
    'setup/engine.py': '1ab0a875632e741ea7e3b3f3a74f4072cef44c034c5233c58fe7012a88eb8e91',
    'setup/launch.py': '0bd47fb23b18a38a5feb514840a88c39c192b7ce20e11f504577e83aab13698d',
    'setup/mirrors.py': '5f245963b9d4c62d4888db29dc51d25dca46849f73dfa2ce533b1350c4d823b3',
    'setup/setup.py': 'bc97ebd9b650860afe10888278edcce56cf14c8589ab3678bbad882ca84da98c',
    'setup/smoke.py': 'd6eaf1899877b8b3c4f8433d41e57afd557bd528629ddd0030941fe322e985ea',
    'setup/toolchains.py': '3a4e61882c0f78152b9aa5598b2a3cae3632ffaf17f0efc5a6cdf25c9ced0638',
    'tests/fake_podman.py': '23346f14dfb0db107aa589ca640c10b9ac6c4766a7fccf8630d09ee137ed1b4c',
    'tests/fixtures/agent/launcher.sh': 'd1093748a8d2b54150c3abf72461921798f00b56fe6349caf4b64fbe881ce3f4',
    'tests/fixtures/agent/policies/default.json': '4a990d9c90c90401c019faf5c7a96c083ae510b7a3507af584fec1f5bef8bb6f',
    'tests/fixtures/agent/profile.json': '4e7db1c90b7639b0b795c84d09cad204c63936a709b905f966454985d29f0d5b',
    'tests/fixtures/shell-agent/launcher.sh': '0374bdeb8fec096a0b2b8eac9686eb85c8a2bb8b8e222744f877a89af1f4073b',
    'tests/fixtures/shell-agent/policies/default.json': 'a4a765ecaa63acb1f3aed3838b3f409a3c19dca57346ab284ce5ceda96b5f1fc',
    'tests/fixtures/shell-agent/profile.json': 'd254b6c0fdc5531c7fef98de074b206a753f4313394c4bfb2f0217134072376b',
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
    'tests/sandbox_profile.py': 'aa899eee754c8f9838f13f6ee1b8b91016db25d182563a4abe8abe484e051ad2',
    'tests/test_agent_profile.py': '7a3e0a2f75538c1f1e0901ac472ad3ea7f8c6712b3d8fa97f336a709df65282e',
    'tests/test_alignment.py': '9470be92b3e16814c3e2e556b020e114bd5895db6afcc41368eb256ab5273654',
    'tests/test_dependency_mirror.py': 'bb86efa6ed32c78ab9d005a49bc601d0285d7c2040329a5a84126f0afbddc444',
    'tests/test_engine.py': '743debd9ab77292a178123caf584b6599f4cb2dbc61cd9a63e2e47e46e433860',
    'tests/test_guard.py': '69110e057e3233541930e0220435a6da37890fe800a222bc1c268b257fc9a671',
    'tests/test_launcher.py': '7385509f1f5016fa3222d64eed116a3dd5f1ea8948c126a2a8502553a4ad7dde',
    'tests/test_macos_launcher.py': 'fa7e5cd30fa2c2caf6c56ad1037681092c3df68dff56efa32feafe8ab34cb6d4',
    'tests/test_mirror_profiles.py': 'f9d2d51c952264f756110f052856bbd858b48e742ad77a1b9831d8237a88d555',
    'tests/test_mux.py': '2b238c3390f9dca5ba6ab4b78f58495ca0dcf549931ab60da183801aa3fbb5e8',
    'tests/test_network_feasibility.py': 'a03d12f3fc512c9e1a89a9eb84d40446931e9c94266906a05c248730528338ac',
    'tests/test_network_policy.py': '2c6e860662875b504cf59295e67f373ab2038e7f75ef4ed7f4cf77d2399154a2',
    'tests/test_platform.py': '76206a3039d7e668c0fd55323e26997fd58ad9092f9ec015ae0aff9ccd53ad82',
    'tests/test_qualification.py': 'ff8296f591e2ab1b1cfc6836bca071e7d1cc8f31632515eb5fd46360f3e21b9a',
    'tests/test_release_packaging.py': '09a54ec626386980cf87ce271fde4c4e990c463719dd8273d600ad533a103620',
    'tests/test_session.py': '09bb6d2ffaf26ed16acfa19260d72e85bb38b722b34e461bfdfa3642097bfeb9',
    'tests/test_setup.py': '7b54b5c17591bf23f461a386aef5555a2a343262089314fedbe7fb2086548c78',
    'tests/test_tls_client_hello.py': '7d8f889af0c4a8f6d40038bdbda915f3afa3adc08c47b5506a02180b595b7ccc',
    'tests/test_tls_proxy.py': '77f9dda900a8ee28ef76d018d862bd0475193f5b90840fd29005a04fe4403e83',
    'tests/test_toolchains.py': 'f11094c01539735b38f4aec9ca8ddd9fd21606aa668ae66b0192d9ca5cee32ef',
    'tests/test_windows_bootstrap.py': '3003c67534c080dce9ab00a7dfc8aebf1474882aae5d74762d624a06cb40d62d',
    'tests/test_windows_enter.py': '9b9c87d121c7bd29b0354030c68a51623a609b93a73ff46b1d2e91a3dadd78cb',
    'tests/tls_binding_fixture.py': '062fe63ec1fc8ad399199a5f5823515070d5d1fa4ac62607f8722a61347f3331',
    'tests/windows/shim_tests.ps1': 'b246dd740994b3def290d83b8c6a817d52eca87e5836a248c72c5dda8267a14a',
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
