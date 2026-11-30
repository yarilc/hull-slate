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
REFERENCE_TAG = 'sandbox-ref-38'
REFERENCE_COMMIT = '8f5495a6a12b4698e106ebdf0103dafed30811a4'
SIBLING = ROOT.parent / 'sandbox-container'
# Shared directories whose complete file set is fixed by the manifest.
CLOSED_DIRECTORIES = ('launcher', 'network', 'setup')
SKIPPED_PARTS = ('__pycache__', 'bin')
MANIFEST = {
    'launcher/core.sh': 'dfa34622a9b72114b377256aaf79dd43e2683886ab51c2eb370a0c9be4f045e6',
    'launcher/engine/.containerignore': '41145317329e25d97b965c86958e771887bf4501b604b1491920ba3e220010f1',
    'launcher/engine/Containerfile': 'd537b5121ef12a442c85da99ce75f915d511de73541a3c3d74346b428575aa58',
    'launcher/engine/cgroup.sh': 'a6848773b126e1a6c01f8008ac51e29b4bda8a8eddef37244ff006a9a0a94d08',
    'launcher/engine/containers.conf': '5e265f551762c9c327866c7374b5afa3ed84e296e6366b402eaed1e2247c5a79',
    'launcher/engine/entrypoint.sh': '2dd2501a69b672e3e616a9e73881308e08e1b87ead06ecf621c7cdb0d1afe474',
    'launcher/engine/resolv.conf': '8e40d95c29f83fe652b8a5d0dfda2ecfd94f9b51e0f406a517de1a3aa3fc6ad5',
    'launcher/engine/start.sh': 'db8a86adf238138aec7ae822818c68fe855b2072d79ec9f17d4d87d234cb54ea',
    'launcher/engine/storage.conf': '79b646bc37a283ced2525bb278deebb0afe664f8fa92ed408c1d66034b2db9d3',
    'launcher/windows/bootstrap.sh': '2074ccfc72ddf9923375ec2d812d0e77d98283b4bbdef82952afcb8d479aa5a2',
    'launcher/windows/core.ps1': 'df44f4a61b7300d3ff0fa2211d9d11e1575d32e794717800d93a63e69c60722e',
    'launcher/windows/enter.sh': '12c7844fddf9cf724b1f7fe3290e2e2b01de8459c1d9ceeb43901a5d53cada3f',
    'launcher/windows/install.ps1': 'fdb938da5a08059e1eb9760f3c7fc20fab68daddddd588d1566bb02a568e18b5',
    'launcher/windows/user-path.ps1': 'f72b1181925d8a1844d2e587ee0018f44b15ebc2b70c45df6f4e7bc912ef6458',
    'network/.containerignore': 'e5c672b142190365390c64057071e3701ee78146f800386fb851d646d5a2677f',
    'network/Containerfile': '07365240aaf9574baf1dbd0f2835deb53f72976031785be1cd64b77852161890',
    'network/README.md': '1f24283d2f4753bfa6ef43f08e818488c5b5303d66b147b5f602115b4a4a4ed7',
    'network/agent_budgets.py': '96164f336b5a1b90098f00444612f9d45ae8a08c526f46abbfc75d7ac815d435',
    'network/agent_profile.py': 'f50069524f890d5c404644f2c3f0d1c87eb283a7408c5dea1069c59a7802ff17',
    'network/build-guard.sh': 'e0cc2fce71feb01c447dcb4daf5194f65f098b8a4c9837f756de7e12345cc611',
    'network/control.py': 'ecace729b9a4e1059d9deda960836e93089a43a274dd99472b44463804409288',
    'network/guard-build.Containerfile': '7c882fff4fe515aa07219392388a084fd972188d549e47be416730f9153f60ad',
    'network/guard.c': '4299720a3bccef106e18a8768d01064d82947127bf1a4382ee41279e293d680f',
    'network/guard_landlock.h': '8d490d342fa3b037f494cb32578c204302bbb8208c20ee74f5486388110744d0',
    'network/guard_seccomp.h': 'c158d67589d1ba5e3b0e5188974865d881e31bd2eee19ec9a08f1993f4ca4e16',
    'network/mirror.py': '394b848c5e96e717c532527ef02ff1bc63344d25badff127a18568917642e1a2',
    'network/mirror_cache.py': 'a80e731a4267a2767804afdc2cd3279c8d096618f238d80468b8262c6ec34056',
    'network/mirror_metadata.py': '058a6d1038306e31241dcd3b802cd522ac2ad00a4d4d6a6534f802302e0fed15',
    'network/mirror_policy.py': '9530817b70fbe317d15984142c0ea45f51b66a6a0bbb22771bcb2d6069dc31f1',
    'network/mirror_settings.py': '493c5ca9a657485cbc02cc996f64ece914fd6e325ac1f48a857715ea12116be8',
    'network/mux.py': '7f1fb734a44fcc21fac6ea1279e860e97c91290ea7c76b599654d75916754e86',
    'network/platform_check.py': 'c8372fdf47e7036f3d34190074678a17d33dc68e21384a0571db5fc00185f4cd',
    'network/policy.py': '685913d429adf63c0c28845bdbf823d272ddefc1d92ac65fef2028801c7ea8dd',
    'network/proxy.py': '5f10545f4dec976aaa8051bd74db4489af90a97d91daa717c0159647f4fd6349',
    'network/proxy_hardening.py': 'f528ba746a459586f490e266920c7def794139bda53a42db75894b2943b7a579',
    'network/qualification_peer.py': 'eaea202213ca9466dd8c904732b8a635bcfd20dcbcfcd5fe0a031cb9dd4dca0c',
    'network/qualification_probe.py': '3fd24667020e1528eb6f4730752737a8db5aca00ed1a242cf67be39ce86c1cf3',
    'network/qualification_proxy.py': '0fa0a98eb36a56c0fb234b7b01def025f6a38caf789fe5488dc8a1eec1511e92',
    'network/qualification_records.py': 'ea259222a6acd09be342482801fdc6d35c54696673fe898cb749ebdbe2acce95',
    'network/qualification_runtime.py': 'a9395438a6ee7c3dcdcc74d366ca3f00b92c5c55c248687e25c96ac735b37ada',
    'network/qualify.py': '2b2a2167d39fc9377296ea44f277f7c5cac02f6b569b28e0834e039683710efc',
    'network/relay.py': 'bdc45050c39dbe999264e126360dfe8213632a4f69bcff69af312ccad5cc5e9e',
    'network/release_acceptance.json': '50c7caa261f64c534af10d02d6420d5b08ffd20d1a8cc25a6321350bf186cefe',
    'network/resolv.conf': '8e40d95c29f83fe652b8a5d0dfda2ecfd94f9b51e0f406a517de1a3aa3fc6ad5',
    'network/revisions.py': 'ef54e7bf30a0f3e739d2e0ae217355e662073403c8bd239bb3bb5d7b42eb9f7e',
    'network/session.py': '181f7f1a76ba1801180b9f6694aea9b7cf83d44db82c1fc600d205efdd8cefb8',
    'network/tls_client_hello.py': 'a4ce71c1710cb1dba7c9ad5889b16549b5d7ebb4a7ae7c2edbf96eab32771e80',
    'setup/common.py': '030deedf1f442909cc8908e1053a3bc31f7cc3660cbee5050bdba8bdc53ab91a',
    'setup/diagnostics.py': 'd6f2a81010f115f5631c829ccc70c39ba329b1baf44b393e34a33a884a3bdc3d',
    'setup/engine.py': 'cd5bb27485b913fe620516c07c0b36cb53883b5dc8d3637df0ab85c9d7278606',
    'setup/launch.py': 'dc6e8c12e9e1e0af29e985a5586ad893257160f0c938764afb69c69ba2bf54b6',
    'setup/mirror-catalog/al2023.json': '409ebfe2c09fafc7827816ce040a082d9f867db2d240389bc49771f21713e623',
    'setup/mirror-catalog/crates-io.json': '332460e247ea77d215f94f553b2a63060ff625cd80ebbd48611d0d25b459f262',
    'setup/mirror-catalog/maven-central.json': 'eb6e5829b2faf9de36ce1d6f8246768a53bcf2c4cba4f03d4969fa60054da2ca',
    'setup/mirror-catalog/npm.json': '055da8f1cb11b751d24b3b39433cdc462d4d39bb31473181ab358c9a5f2914fe',
    'setup/mirror-catalog/pypi.json': '3607e7fbe2d54a1ae073fea0bb6a6331a3d3251020769ae2c1ce9531f0d7d009',
    'setup/mirror-catalog/rocky9.json': '153a43363e69f73aa59cc5690a0917d604861c88d9a6917c7f7bb1643d6d2ee3',
    'setup/mirrors.py': '563e98858d7cee54571a853b42d739d796e2abd865a69df7e51f0f4732fac6c7',
    'setup/setup.py': '8c6b44cfd532abbb22cc493a34cc219055039012866340e8b89174cb96b8ae1c',
    'setup/smoke.py': '8b2675e5a817dd0d8c6a6a294c5da589f81b29574f5fc07e78939b5ca9f721d3',
    'setup/toolchain-catalog/go.json': '79387796cc9bb2f484d2157d331b36d2f6115816793ce942469cb13fafe9063d',
    'setup/toolchain-catalog/java21.json': 'b8635f7ced74ea5027254b3602a0fa00dd0e78964bc755d6dc353e447c63c4a8',
    'setup/toolchain-catalog/maven3.9.json': '87a4a772b80b684d98ac5efda852d0e35612e0b6c9516a5eddfb79f0dcaf322f',
    'setup/toolchain-catalog/node24.json': 'e486a16ba8b4bb12637e176d8756f6dcc2e9a179dc686566a798681e41194d7b',
    'setup/toolchain-catalog/python3.13.json': '6e78e6dcc743f3d8ba816970429793e9db54eb336d76a206dd5a596512297a33',
    'setup/toolchain-catalog/rust.json': 'd60fc3a94f0b8f2aea4516ff00676c2589243acc342d9ebfd9f031de25cb18c1',
    'setup/toolchains.py': '8f7dfe77b12701492c20cead77eb4c4fea1628623ba9ec996b7aeb370b3ff68d',
    'tests/fake_podman.py': '4878d4ea6873ffb9260f30579738de76d3da5c2af9b36043787f5b19cc46fbde',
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
    'tests/test_agent_profile.py': '51072b5c037496f5ad057610247d508c03ebe07e6b855ab440f8b9179c0b3ea6',
    'tests/test_alignment.py': 'da89698dc26c4247533d9a4c22b722be623ee8a45bd70e70b256963391ee5730',
    'tests/test_dependency_mirror.py': '5e6eac4cd0ce67a9f961922c289fd9838eb0b79573f015a910d5c683a94cc0c4',
    'tests/test_engine.py': 'dd0d3d873a2335a7783cf075b53e6d1e0f997c4e4eba42323c0de14bc8152341',
    'tests/test_guard.py': '7fec6f27af7ad04e195ebce37f5f69c20b58fb959ee33100b7e3ce09645e002e',
    'tests/test_launcher.py': 'b3b68a3fe5c5e853290bee11cc8efe93fb8aa72191a0a0f047db8833109b71ef',
    'tests/test_mirror_profiles.py': 'ce8ae55b96b939c4583e776cbf6f97772f35b8880282f0d36d88e2292e6cd603',
    'tests/test_mux.py': '2b238c3390f9dca5ba6ab4b78f58495ca0dcf549931ab60da183801aa3fbb5e8',
    'tests/test_network_feasibility.py': '9d17c308598e4c51739f9a9b4f171b59d521acf19acd109fa2fdcab64fe0b1c7',
    'tests/test_network_policy.py': 'b020a4ea611b9ca34aef4aeb6127994d71c5df5d9e2ef2ab221fd9acbad8ca43',
    'tests/test_platform.py': 'e5e30cbb9edb3561e0a6cac67641ab27986ce9e6bd425e5be96976c39fb5fecf',
    'tests/test_qualification.py': 'e3151635040afdc9a7008d8b7c6cf80f7f936700db1471bf8f31d7d0d97ebfd2',
    'tests/test_session.py': '300b837425e7384ba85eb32861e046bd6374972bb0a5edd47be9e2d81fce9650',
    'tests/test_setup.py': '4bb011dfc1d89db887796213961ae46d247bc72e838ab2b6d880deb3775b8eb4',
    'tests/test_tls_client_hello.py': '7d8f889af0c4a8f6d40038bdbda915f3afa3adc08c47b5506a02180b595b7ccc',
    'tests/test_tls_proxy.py': '77f9dda900a8ee28ef76d018d862bd0475193f5b90840fd29005a04fe4403e83',
    'tests/test_toolchains.py': '0b440bc1aed27583283f0cacb41938bb15bf75af6df5084e3880c3dd6738bb74',
    'tests/test_windows_bootstrap.py': '2904d6057b83208f552f213226aad8ed8dbe0aaaeedab046bed7e4e2541a0ad8',
    'tests/test_windows_enter.py': 'c696a32b11e1b59ef695c71f8f8c9980a6caf8ffdec66c242a718f9b5a3ecb42',
    'tests/tls_binding_fixture.py': '062fe63ec1fc8ad399199a5f5823515070d5d1fa4ac62607f8722a61347f3331',
    'tests/windows/shim_tests.ps1': '6841e16efe90b2137c8d757fca7ff4130751b294a7e92d3ca21758a10db80a29',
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
