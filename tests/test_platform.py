"""Eligibility covers capabilities and stable releases, never a distribution matrix."""
import copy
import importlib.util
import struct
import unittest
from unittest.mock import patch

from sandbox_profile import ROOT

spec = importlib.util.spec_from_file_location('sandbox_platform', ROOT / 'network/platform_check.py')
platform = importlib.util.module_from_spec(spec)
spec.loader.exec_module(platform)
from control import verify_guard_elf
from policy import PolicyError


class PlatformTests(unittest.TestCase):
    def test_usable_abi_is_required_independently_of_kernel_release(self):
        for abi in (3, 4, 9, 99):
            self.assertEqual(platform.validate_abi(abi), abi)
        for abi in (None, True, '3', -1, 0, 1, 2):
            with self.assertRaises(platform.PlatformError):
                platform.validate_abi(abi)

    def test_stable_server_versions_and_package_suffixes(self):
        for value in ('4.9', '4.9.0', '4.9.3', '4.9.3-1ubuntu0.1', '4.9.3+ds1', '5.0.0', '6.2.1+1.fc99', '99.0.0'):
            with self.subTest(version=value):
                self.assertGreaterEqual(platform.server_version(value), (4, 9, 0))
        for value in ('', '4.8.99', '4.9.0-rc1', '5.0.0-beta.1', '5.0.0-dev',
                      '5.0.0-vendor', 'v5.0.0', '5', '5.0.0\n', None, True):
            with self.subTest(version=value), self.assertRaises(platform.PlatformError):
                platform.server_version(value)

    def host(self):
        return dict(kernel='6.6.87.2-microsoft-standard-WSL2', arch='amd64',
                    security=dict(seccompEnabled=True, selinuxEnabled=False, apparmorEnabled=False))

    def validate(self, host, **changes):
        native = changes.pop('native', 'x86_64')
        values = dict(version='4.9.3', backend='netavark', endpoint='unix:///run/podman/podman.sock',
                      engine='true linux true') | changes
        with patch.object(platform.os, 'uname') as uname:
            uname.return_value.machine = native
            return platform.validate(host, **values)

    def test_native_architecture_aliases_and_cross_architecture_refusal(self):
        for native, engine, expected in (('aarch64', 'arm64', 'aarch64'), ('arm64', 'aarch64', 'aarch64'),
                                         ('x86_64', 'amd64', 'x86_64'), ('amd64', 'x86_64', 'x86_64')):
            with self.subTest(native=native, engine=engine):
                self.assertEqual(self.validate(self.host() | {'arch': engine}, native=native)['arch'], expected)
        with self.assertRaises(platform.PlatformError):
            self.validate(self.host(), native='aarch64')

    def test_native_elf_identity_and_dynamic_segments(self):
        image = bytearray(120)
        image[:6] = bytes.fromhex('7f454c460201')
        struct.pack_into('<Q', image, 32, 64)
        struct.pack_into('<HH', image, 54, 56, 1)
        for arch, machine, wrong_arch in (('aarch64', 183, 'x86_64'), ('x86_64', 62, 'aarch64')):
            with self.subTest(arch=arch):
                struct.pack_into('<H', image, 18, machine)
                struct.pack_into('<I', image, 64, 1)
                verify_guard_elf(image, arch)
                with self.assertRaisesRegex(PolicyError, 'architecture mismatch'):
                    verify_guard_elf(image, wrong_arch)
                struct.pack_into('<I', image, 64, 3)
                with self.assertRaisesRegex(PolicyError, 'dynamic loading or an interpreter'):
                    verify_guard_elf(image, arch)

    def test_static_pie_dynamic_segment_validation(self):
        def make_elf(elf_type, phdrs, dyn_entries=()):
            phoff = 64
            dyn_offset = phoff + 56 * len(phdrs)
            dyn_bytes = b''.join(struct.pack('<QQ', tag, value) for tag, value in dyn_entries)
            buf = bytearray(dyn_offset + len(dyn_bytes))
            buf[:6] = bytes.fromhex('7f454c460201')
            struct.pack_into('<HH', buf, 16, elf_type, 183)
            struct.pack_into('<Q', buf, 32, phoff)
            struct.pack_into('<HH', buf, 54, 56, len(phdrs))
            for idx, (p_type, p_off, p_filesz) in enumerate(phdrs):
                struct.pack_into('<IIQQQQQQ', buf, phoff + idx * 56,
                                 p_type, 0, dyn_offset if p_off is None else p_off, 0, 0,
                                 len(dyn_bytes) if p_filesz is None else p_filesz, 0, 8)
            buf[dyn_offset:] = dyn_bytes
            return buf

        valid_dyn = ((7, 0x200), (30, 0x8), (0x6ffffffb, 0x08000001), (0, 0))
        verify_guard_elf(make_elf(3, [(1, 0, 64), (2, None, None)], valid_dyn), 'aarch64')
        for label, elf, expected in (
            ('non-ET_DYN with PT_DYNAMIC', make_elf(2, [(2, None, None)], valid_dyn), 'dynamic loading or an interpreter'),
            ('PT_DYNAMIC with PT_INTERP', make_elf(3, [(2, None, None), (3, 0, 16)], valid_dyn), 'dynamic loading or an interpreter'),
            ('duplicate PT_DYNAMIC', make_elf(3, [(2, None, None), (2, None, None)], valid_dyn), 'dynamic loading or an interpreter'),
            ('DT_NEEDED rejected', make_elf(3, [(2, None, None)], ((1, 0), *valid_dyn)), 'dynamic loading or an interpreter'),
            ('DT_RUNPATH rejected', make_elf(3, [(2, None, None)], ((29, 0), *valid_dyn)), 'dynamic loading or an interpreter'),
            ('DT_FLAGS DF_ORIGIN rejected', make_elf(3, [(2, None, None)], ((30, 0x1), (0x6ffffffb, 0x08000000), (0, 0))), 'dynamic loading or an interpreter'),
            ('shared library lacking DF_1_PIE', make_elf(3, [(2, None, None)], ((30, 0x8), (0x6ffffffb, 0x1), (0, 0))), 'dynamic loading or an interpreter'),
            ('unterminated PT_DYNAMIC', make_elf(3, [(2, None, None)], ((0x6ffffffb, 0x08000001),)), 'ELF layout invalid'),
            ('out-of-bounds PT_DYNAMIC', make_elf(3, [(2, 4096, 32)], valid_dyn), 'ELF layout invalid'),
            ('unaligned PT_DYNAMIC', make_elf(3, [(2, None, 24)], valid_dyn), 'ELF layout invalid'),
        ):
            with self.subTest(case=label):
                with self.assertRaisesRegex(PolicyError, expected):
                    verify_guard_elf(elf, 'aarch64')

    def test_native_and_wsl_with_active_security_modules_are_eligible(self):
        for kernel in ('6.6.87.2-microsoft-standard-WSL2', '6.8.0-ubuntu', '6.12.1-fedora', '7.0.0'):
            for selinux, apparmor in ((False, False), (True, False), (False, True), (True, True)):
                host = self.host()
                host['kernel'] = kernel
                host['security'].update(selinuxEnabled=selinux, apparmorEnabled=apparmor)
                result = self.validate(host, version='5.4.0')
                self.assertEqual(result['kernel'], kernel)
                self.assertEqual((result['selinux'], result['apparmor']), (selinux, apparmor))

    def test_unsupported_and_unverifiable_evidence_is_rejected(self):
        for change in (dict(engine='false linux true'), dict(engine='true linux false'),
                       dict(engine='true windows true'), dict(backend='cni'), dict(endpoint='ssh://host'),
                       dict(endpoint='unix:///'), dict(endpoint='unix://relative'), dict(version='4.8.0')):
            with self.subTest(change=change), self.assertRaises(platform.PlatformError):
                self.validate(self.host(), **change)
        for mutate in (lambda h: h.update(arch='arm64'), lambda h: h.update(arch='ppc64le'), lambda h: h.pop('kernel'),
                       lambda h: h.update(kernel='\n'), lambda h: h.update(security=None),
                       lambda h: h['security'].update(seccompEnabled=False),
                       lambda h: h['security'].update(rootless=False),
                       lambda h: h['security'].pop('apparmorEnabled'),
                       lambda h: h['security'].update(selinuxEnabled='false')):
            host = copy.deepcopy(self.host()); mutate(host)
            with self.subTest(host=host), self.assertRaises(platform.PlatformError):
                self.validate(host)

    def test_lsm_mode_observes_sysfs_files(self):
        from pathlib import Path
        import tempfile
        with tempfile.TemporaryDirectory() as tmp:
            p = Path(tmp)
            se = p / 'enforce'
            aa = p / 'enabled'
            se.write_text('1\n')
            aa.write_text('Y\n')
            self.assertEqual(platform.lsm_mode(se, aa), {'selinux': 'enforcing', 'apparmor': 'enabled'})
            se.write_text('0\n')
            aa.write_text('N\n')
            self.assertEqual(platform.lsm_mode(se, aa), {'selinux': 'permissive', 'apparmor': 'disabled'})
            self.assertEqual(platform.lsm_mode(p / 'missing-se', p / 'missing-aa'),
                             {'selinux': 'disabled', 'apparmor': 'disabled'})
