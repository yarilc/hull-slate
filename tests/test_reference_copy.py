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
REFERENCE_TAG = 'hull-ref-15'
REFERENCE_COMMIT = 'c16ab0d4b013739314ed63e83b72dedc8f7f7211'
SIBLING = ROOT.parent / 'hull-core'
# Shared directories whose complete file set is fixed by the manifest.
CLOSED_DIRECTORIES = ('.github', 'launcher', 'network', 'setup')
SKIPPED_PARTS = ('__pycache__', 'bin')
MANIFEST = {
    '.github/scripts/package_release.py': '06be1a0639672667336c001112be5e710aef72b626daaba341889cc19f209291',
    '.github/workflows/ci.yml': '5159cf8871a111942176a100b0affb4e4e8fde919457bd549523a51f851c8da0',
    '.github/workflows/release.yml': '0696d15d536e44c27f4aeecb28dea1d57b906ae84c6de363bbdbdc21ea124444',
    'launcher/core.sh': '0631ae6b51470c0af42e4af130a8c747b4294239d6ca5263cbcec642ff588df1',
    'launcher/engine/.containerignore': '41145317329e25d97b965c86958e771887bf4501b604b1491920ba3e220010f1',
    'launcher/engine/Containerfile': '87d0977942cb68a8cab5384321a6270a4ec8b61dbca2fc49a82b9ab537b597bf',
    'launcher/engine/cgroup.sh': '55d44f034c88f423b8a06c685455aa516f2932ccccec99a753be96b758870387',
    'launcher/engine/containers.conf': 'ab3662c9cfa81b317d36617e2b9e6e5ec4e7f783f5a14bfe274f2f739cc027fa',
    'launcher/engine/entrypoint.sh': '8aaca4242559a846e735fe80690e7fa03b497a8e789f0332d49f4d63bd893863',
    'launcher/engine/resolv.conf': '8e40d95c29f83fe652b8a5d0dfda2ecfd94f9b51e0f406a517de1a3aa3fc6ad5',
    'launcher/engine/start.sh': '71be15dfe695fe96387db6d7511f1ba939d2adce3cec6cf1e6ae8177283dfe99',
    'launcher/engine/storage.conf': '6840d833cd823f2dfff9906b732ea889f5c046118a2acf3063f25c921d85108a',
    'launcher/macos/entry.py': '6cecd4fe9bdaf3f2c303167bc598f55157e56c6c0598802eac3359e670286976',
    'launcher/macos/guest.py': '10b038d3e3ffc2b21878644966b200e4b2840e4d11d0a69286e3c0564b1cf446',
    'launcher/macos/machine.py': 'e50069b23804e31cf80f17837c633b41226e02985c4d6932f5944376730317f6',
    'launcher/windows/bootstrap.sh': '35fe292c4451c394ed156970eb3f1a7d686f2a1e38b6a0fce2e261859c385331',
    'launcher/windows/core.ps1': '6c5c577b3969b97cf7132254ed513af00b8fbc40aa1b51ebd159ee7a97341ada',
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
    'network/control.py': '1a5b22a685e860eac8ccd112f868f8636a95525eb697f579264d5a1c49d14235',
    'network/guard-build.Containerfile': 'a3b35facaa2ff3b2d16ad1b22f2e778df82532e47425ab7fe1e66d7bf1d70d2a',
    'network/guard.c': 'aa16d779413a6b394ee9f5fca3fed6a045bed26c6dec35e6c4f17f93063331a4',
    'network/guard_landlock.h': '570306b4eac536c778eaf5367ec965e45dcdc9fdcbe1a2a45100a4a2bb83a227',
    'network/guard_seccomp.h': '862b333b5af5268fc1217ceb2eede9789fb65c81b2f187cc69272562e8c3f4d2',
    'network/hull-fetch': '76e6fd5af28a46d1820965dcdac5276c89c8e8e47d4c21e48709de4a5d745fd0',
    'network/mirror.py': '946dfc573d0a0565b73256147e4e579db3db9ca6edfdd3d5e7d60f6a2449572d',
    'network/mirror_cache.py': 'a80e731a4267a2767804afdc2cd3279c8d096618f238d80468b8262c6ec34056',
    'network/mirror_metadata.py': '058a6d1038306e31241dcd3b802cd522ac2ad00a4d4d6a6534f802302e0fed15',
    'network/mirror_policy.py': '991c85175c9141af72b8ef03ed9a578cf4457dce2d7a34cc9f55ec53d4139e62',
    'network/mirror_settings.py': 'aa45ab64747fc80a11535dbce8fb7f0f63f53f48ddf899ff1969ebc79932558c',
    'network/mux.py': '832cb309d5e546e844e5229e86b5f4a9ad5d2ee5befef07c4e6d3b3740aa2d28',
    'network/platform_check.py': 'c9a0995a31b35db520ca1c0aef7934917a1d63f2fe56b08a28f49e8c1e4b9102',
    'network/policy.py': 'd89024e21835dbedf0056650340b12c57ffaa419b73fc469ce3363aa62ff77e2',
    'network/proxy.py': '34ea5c6036d27892c52d159eedef76751d5a3a9aed851b4f89e7bea8ac57a32b',
    'network/proxy_hardening.py': '4aa656248c0e616cbfd30ac70cf4429237c9ff7c66f3a2e906abcc909f1041cb',
    'network/qualification_peer.py': '6adf4606344265844234b61fd53073f4f968cd59fa12da1996a6386bc2b0e5b0',
    'network/qualification_probe.py': '97c7a102022b39c6cea4b964f7a5bdbfbfa5c2ee6412060f798997c7795b0d99',
    'network/qualification_proxy.py': 'bef33f887caad67611dc635e39296b0010e6809c9911c3b40d538397d122a0a6',
    'network/qualification_records.py': '91489ab01b4255413b08f505325b422f3557e48372daef50a06a371299c07d00',
    'network/qualification_runtime.py': 'ecf02012f538cb6f4230b090ca6f78d25e5a1cb61dcb09cb4fd5c232200f85a8',
    'network/qualify.py': 'd2fb37c123e1b882e05f1d2cf17ee0049d0fcdd85f8710ab3b9795fad18a2a98',
    'network/relay.py': 'c8c11d553d366cc3996515c43643c91a102ba8d7ce81eaf727554b5e0a0cf83e',
    'network/release_acceptance.json': '50c7caa261f64c534af10d02d6420d5b08ffd20d1a8cc25a6321350bf186cefe',
    'network/resolv.conf': '8e40d95c29f83fe652b8a5d0dfda2ecfd94f9b51e0f406a517de1a3aa3fc6ad5',
    'network/revisions.py': '41257d6ae7449e1ac0b553e314c1e65a32b73fe2d2cebb6e55e986004b5d22cd',
    'network/session.py': '36eff649e985deabdd8ae94a599a675638ca1fe3849a8b6de44171cf7a3cea90',
    'network/tls_client_hello.py': 'a4ce71c1710cb1dba7c9ad5889b16549b5d7ebb4a7ae7c2edbf96eab32771e80',
    'setup/acl.py': 'b58c5dae938472d765bf06f5081532fdc5605f9005bf7eed4cbddf1cdffff846',
    'setup/common.py': '4be68b8e5b5e9313eff7286666929d6ec60845eba97498255ee7e60bca7656c9',
    'setup/diagnostics.py': 'd6f2a81010f115f5631c829ccc70c39ba329b1baf44b393e34a33a884a3bdc3d',
    'setup/engine.py': '1ab0a875632e741ea7e3b3f3a74f4072cef44c034c5233c58fe7012a88eb8e91',
    'setup/family-paths.json': '79d94cd87efb49f647c82734cb1a943ffa9466e0215b534e03379b5dd3eb678a',
    'setup/launch.py': '5a909a85bba50409ddbd14b9727e67e3d068fb1da9255b2b41533e8c4ba99a91',
    'setup/mirrors.py': '187d82d2198e955402fb712d4a65e5c777c2320f09941ea735cbc205bc7c3cda',
    'setup/netlog.py': '0fdf9834770c019bbff919b5bd7bfbb51fa6852e0229b85c5ad705d11dce1e82',
    'setup/setup.py': 'bc97ebd9b650860afe10888278edcce56cf14c8589ab3678bbad882ca84da98c',
    'setup/smoke.py': 'd6eaf1899877b8b3c4f8433d41e57afd557bd528629ddd0030941fe322e985ea',
    'setup/toolchains.py': '654bca86737fe35632bb44a798dee35a50a6de9ac3bb361873ae111536d4158f',
    'tests/fake_podman.py': '07b2326d60a4452d6fcb638b4702e140fca35ff461a22862b4c0ef43bdb08d70',
    'tests/fixtures/agent/help.txt': '88e49b62b113b5a2aecf07c3f3ca9184ecbf65edb04782d3a077ec3020410e85',
    'tests/fixtures/agent/help/acl.txt': 'ef24d5dce43f28a19d3180639e9bd92037a61eed0e7d379cebb523dc14db5191',
    'tests/fixtures/agent/help/main.txt': '465e1861d01e2d80c10434ceb73574bf5c05f89a74758c97c327505a78ebe8fa',
    'tests/fixtures/agent/help/mirror.txt': 'a39dafc8c1e8bef12024f98087f0b420595a147bd997dceba2a7ffbe90386007',
    'tests/fixtures/agent/help/netlog.txt': '5214242ec7e35b5bfe409f58949cd2a5721996660dc47dcb0ffc664f93eed821',
    'tests/fixtures/agent/help/toolchain.txt': '2720a5895ef39cec4d492217d6ddf7a40da492dfe755e8d831bdab5ae1353a51',
    'tests/fixtures/agent/launcher.sh': '2a377acee8fc15337e483dbc598b3efe02fad5ea00a3288d4c545af074c90e1e',
    'tests/fixtures/agent/policies/default.json': '4a990d9c90c90401c019faf5c7a96c083ae510b7a3507af584fec1f5bef8bb6f',
    'tests/fixtures/agent/profile.json': '08cdc5ab9e6ac4c960f2dcadbd6c69cf92164c0550d87b9abb03e2c67c2de6d9',
    'tests/fixtures/shell-agent/help.txt': 'e3b0c44298fc1c149afbf4c8996fb92427ae41e4649b934ca495991b7852b855',
    'tests/fixtures/shell-agent/help/acl.txt': 'ef24d5dce43f28a19d3180639e9bd92037a61eed0e7d379cebb523dc14db5191',
    'tests/fixtures/shell-agent/help/main.txt': 'f51303612216fd539da9f11d56089cbbe6a1eac215ce462d674687c9507a9712',
    'tests/fixtures/shell-agent/help/mirror.txt': '79d0233228881aa4dc9ac5077aaf7e8ad50f2ddfcd2172c234269762abc8102f',
    'tests/fixtures/shell-agent/help/netlog.txt': 'c886e9cb34a50d8c20b26f7b4deccba7dc513c15930fb662dd488656e85934fe',
    'tests/fixtures/shell-agent/help/toolchain.txt': '163a487653dbd5ef3e1b437a88860ad8d393312550b7d823118e7f9a725a736f',
    'tests/fixtures/shell-agent/launcher.sh': '58a5ab75541dc95990460d2965510a988c56761a58cd6cf0402f216a30522c5c',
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
    'tests/test_agent_profile.py': '7a3e0a2f75538c1f1e0901ac472ad3ea7f8c6712b3d8fa97f336a709df65282e',
    'tests/test_alignment.py': 'b5a639057ed37d4a52326e9f9e06e01c0e8e8b104705185a4a5f89ec3aab2455',
    'tests/test_dependency_mirror.py': 'a79bad5f0cc3591fb9e1aa083f0a10e8ab16b333e9e19f3109875cc15ac4fd59',
    'tests/test_engine.py': '743debd9ab77292a178123caf584b6599f4cb2dbc61cd9a63e2e47e46e433860',
    'tests/test_guard.py': '69110e057e3233541930e0220435a6da37890fe800a222bc1c268b257fc9a671',
    'tests/test_launcher.py': 'e1829e4d14124a425a9cb737d8209ed62577a25c53d1f636587ee941c79551b7',
    'tests/test_macos_launcher.py': 'bb141bcaaa3bfc4396c4248f64f664f0144b0439cf535af2ac728b663df263d7',
    'tests/test_mirror_profiles.py': '2c1e62f8aab237bc77d084746b444297ad23a52f4b2c80ff8869f8f50f8ad83e',
    'tests/test_mux.py': '2b238c3390f9dca5ba6ab4b78f58495ca0dcf549931ab60da183801aa3fbb5e8',
    'tests/test_netlog.py': '98f96053da38d2592ab4614cfe0b741ca5af05eba8edb23012e265f9e11bda57',
    'tests/test_network_feasibility.py': 'a03d12f3fc512c9e1a89a9eb84d40446931e9c94266906a05c248730528338ac',
    'tests/test_network_policy.py': 'e61d45a0ea019d4e397c00f3a492e849ea36d1ed545ba6a32c2ce2db077eea4d',
    'tests/test_platform.py': '76206a3039d7e668c0fd55323e26997fd58ad9092f9ec015ae0aff9ccd53ad82',
    'tests/test_qualification.py': 'ff8296f591e2ab1b1cfc6836bca071e7d1cc8f31632515eb5fd46360f3e21b9a',
    'tests/test_release_packaging.py': 'dc6cbdca412defba72bea9ebdabde56231cd1ba9ca216d96863a60a3c8cd601d',
    'tests/test_session.py': '49161e9ecfd7a5d4d168f18a4dca2432de21b9f686a7c5b5360340a4632eee97',
    'tests/test_setup.py': 'f3d97f02a38d701efd367f5e464cad1a268b9fe6aafbef4985f2b6682f4d8d53',
    'tests/test_tls_client_hello.py': '7d8f889af0c4a8f6d40038bdbda915f3afa3adc08c47b5506a02180b595b7ccc',
    'tests/test_tls_proxy.py': '5e3c3a3b629b7a0813035f0a82c071d7db12318ffb07ba19a2b7b77fb6c88ecc',
    'tests/test_toolchains.py': '193bb22d3850922bee272f5a651447f6f9ef3886219a101b274c07bc3b5be4bb',
    'tests/test_windows_bootstrap.py': '3003c67534c080dce9ab00a7dfc8aebf1474882aae5d74762d624a06cb40d62d',
    'tests/test_windows_enter.py': '9b9c87d121c7bd29b0354030c68a51623a609b93a73ff46b1d2e91a3dadd78cb',
    'tests/tls_binding_fixture.py': '062fe63ec1fc8ad399199a5f5823515070d5d1fa4ac62607f8722a61347f3331',
    'tests/windows/shim_tests.ps1': 'd0f2dc5be1019ba2c5b7eb97380d40a862e7413d4a0408d02dab3ff41e7c163d',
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
