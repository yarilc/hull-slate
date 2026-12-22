"""Host-side restricted-network preflight and immutable snapshot creation."""
import argparse
import hashlib
import stat
import json
import os
from pathlib import Path
import re
import struct
import sys
import ipaddress

# Isolated Python ignores PYTHONPATH and the script directory. Only import
# helpers from the installation selected by this script's physical location.
sys.path.insert(0, str(Path(__file__).resolve().parent))
from policy import PolicyError, canonical, load, overlaps, revision, selected, trusted_path
import agent_profile
import mirror_policy
from revisions import (ELF_MACHINES, GUARD_FILTERS, GUARD_REQUIRED_ABI, GUARD_REVISION, MUX_PROTOCOL,
                       TLS_ENFORCEMENT, linux_architecture)

GUARD = 'hull-egress-guard'
# Self-relocating static-PIE dynamic tags only; external loader/library tags
# (DT_NEEDED, DT_RPATH, DT_RUNPATH, DT_SONAME, DT_AUXILIARY, DT_FILTER, DT_AUDIT,
# DT_VERNEED, DT_JMPREL, etc.) remain rejected.
STATIC_PIE_DYNAMIC_TAGS = frozenset({
    4,           # DT_HASH
    5,           # DT_STRTAB
    6,           # DT_SYMTAB
    7,           # DT_RELA
    8,           # DT_RELASZ
    9,           # DT_RELAENT
    10,          # DT_STRSZ
    11,          # DT_SYMENT
    12,          # DT_INIT
    13,          # DT_FINI
    17,          # DT_REL
    18,          # DT_RELSZ
    19,          # DT_RELENT
    21,          # DT_DEBUG
    24,          # DT_BIND_NOW
    25,          # DT_INIT_ARRAY
    26,          # DT_FINI_ARRAY
    27,          # DT_INIT_ARRAYSZ
    28,          # DT_FINI_ARRAYSZ
    30,          # DT_FLAGS
    35,          # DT_RELRSZ
    36,          # DT_RELR
    37,          # DT_RELRENT
    0x6ffffef5,  # DT_GNU_HASH
    0x6ffffff9,  # DT_RELACOUNT
    0x6ffffffa,  # DT_RELCOUNT
    0x6ffffffb,  # DT_FLAGS_1
})
DF_DISALLOWED = 0x1 | 0x2 | 0x4  # DF_ORIGIN | DF_SYMBOLIC | DF_TEXTREL
DF_1_PIE = 0x08000000


def verify_guard_elf(data, arch):
    if len(data) < 64 or data[:6] != b'\x7fELF\x02\x01':
        raise PolicyError('native bootstrap must be an executable static 64-bit ELF')
    if arch not in ELF_MACHINES or struct.unpack_from('<H', data, 18)[0] != ELF_MACHINES[arch]:
        raise PolicyError('native bootstrap architecture mismatch')
    elf_type = struct.unpack_from('<H', data, 16)[0]
    offset = struct.unpack_from('<Q', data, 32)[0]
    size, count = struct.unpack_from('<HH', data, 54)
    if size != 56 or offset + size * count > len(data):
        raise PolicyError('native bootstrap ELF layout invalid')
    dynamic_segments = []
    for index in range(count):
        p_type, _, p_offset, _, _, p_filesz, _, _ = struct.unpack_from('<IIQQQQQQ', data, offset + index * size)
        if p_type == 3:
            raise PolicyError('native bootstrap must not have dynamic loading or an interpreter')
        if p_type == 2:
            dynamic_segments.append((p_offset, p_filesz))
    if not dynamic_segments:
        return
    if len(dynamic_segments) != 1 or elf_type != 3:
        raise PolicyError('native bootstrap must not have dynamic loading or an interpreter')
    dyn_offset, dyn_size = dynamic_segments[0]
    if dyn_size == 0 or dyn_size % 16 != 0 or dyn_offset + dyn_size > len(data):
        raise PolicyError('native bootstrap ELF layout invalid')
    terminated = False
    is_pie = False
    for pos in range(dyn_offset, dyn_offset + dyn_size, 16):
        tag, value = struct.unpack_from('<QQ', data, pos)
        if tag == 0:
            terminated = True
            break
        if tag not in STATIC_PIE_DYNAMIC_TAGS:
            raise PolicyError('native bootstrap must not have dynamic loading or an interpreter')
        if tag == 30 and (value & DF_DISALLOWED):
            raise PolicyError('native bootstrap must not have dynamic loading or an interpreter')
        if tag == 0x6ffffffb and (value & DF_1_PIE):
            is_pie = True
    if not terminated:
        raise PolicyError('native bootstrap ELF layout invalid')
    if not is_pie:
        raise PolicyError('native bootstrap must not have dynamic loading or an interpreter')


def fixed_qualification_input(value, command, mode, workspace):
    """Exact fixed gate input: one IPv4 fixture address, plus one IPv6 address only with host IPv6."""
    try:
        budgets = value.get('budgets') if isinstance(value, dict) else None
        return not (not isinstance(value, dict) or
                set(value) - {'mirror'} != {'schema', 'token', 'addresses', 'ipv6', 'workspace', 'provider', 'tls', 'agent', 'budgets'} or
                value['agent'] != command or not isinstance(budgets, dict) or
                set(budgets) != {'capabilities', 'no_new_privs', 'enforced', 'process', 'memory', 'nano_cpus', 'pids',
                                 'timeout'} or
                # Enforced budgets: a sorted, duplicate-free subset of the agent controllers.
                not isinstance(budgets['enforced'], list) or
                budgets['enforced'] != sorted(set(budgets['enforced'])) or
                not set(budgets['enforced']) <= {'cpu', 'memory', 'pids'} or
                # The process budget uses the pids cgroup exactly when that controller is enforced.
                budgets['process'] not in ('cgroup', 'rlimit', 'none') or
                (budgets['process'] == 'cgroup') != ('pids' in budgets['enforced']) or
                any(type(budgets[key]) is not int for key in ('memory', 'nano_cpus', 'pids', 'timeout')) or
                budgets['capabilities'] != [] or budgets['no_new_privs'] is not True or
                type(value['schema']) is not int or value['schema'] != 1 or
                not isinstance(value['token'], str) or not re.fullmatch(r'[a-f0-9]{32}', value['token']) or
                type(value['provider']) is not bool or type(value['tls']) is not bool or type(value['ipv6']) is not bool or
                value['provider'] != (mode == 'provider') or (value['tls'] and mode not in ('mirror', 'provider')) or
                type(value.get('mirror', False)) is not bool or (value.get('mirror', False) and not value['tls']) or
                value['workspace'] != workspace or not Path(workspace).is_absolute() or
                # One IPv4 fixture address, plus one IPv6 address only when the host has IPv6.
                not isinstance(value['addresses'], list) or len(value['addresses']) != (2 if value['ipv6'] else 1) or
                not all(isinstance(address, str) for address in value['addresses']) or
                [ipaddress.ip_address(address).version for address in value['addresses']] != ([4, 6] if value['ipv6'] else [4]))
    except (KeyError, TypeError, ValueError):
        return False


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('operation', choices=('preflight', 'snapshot', 'qualification-input'))
    parser.add_argument('--installation', required=True)
    parser.add_argument('--writable', action='append', default=[])
    parser.add_argument('--mount-target', action='append', default=[])
    parser.add_argument('--policy')
    parser.add_argument('--profile')
    parser.add_argument('--proxy-image')
    parser.add_argument('--runtime')
    parser.add_argument('--session')
    parser.add_argument('--input')
    parser.add_argument('--workspace')
    parser.add_argument('--mode')
    parser.add_argument('--mirror-config')
    parser.add_argument('--mirror-cache')
    parser.add_argument('--mirror-cache-readonly', action='store_true')
    parser.add_argument('--acl-config')
    parser.add_argument('--ca-bundle')
    args = parser.parse_args()
    for writable in args.writable:
        resolved = Path(writable).resolve()
        if any(resolved == Path(root) or Path(root) in resolved.parents for root in ('/proc', '/sys', '/dev')):
            raise PolicyError('host process, namespace and device trees cannot be restricted workspace/state binds')
    installation = trusted_path(args.installation, args.writable, directory=True)
    profile = agent_profile.load(installation / agent_profile.PROFILE, writable=args.writable)
    for name in (profile.wrapper, 'launcher/core.sh', 'agent/launcher.sh', 'network/control.py', 'network/policy.py', 'network/agent_profile.py', 'network/session.py',
                 'network/revisions.py', 'network/relay.py', 'network/mux.py', 'network/resolv.conf',
                 'network/mirror_policy.py', 'network/mirror.py', 'network/mirror_cache.py',
                 'network/mirror_settings.py', 'network/mirror_metadata.py', agent_profile.POLICY):
        try:
            trusted_path(installation / name, args.writable)
        except PolicyError as error:
            raise PolicyError(f'{name}: {error}') from None
    for optional in ('setup/diagnostics.py', 'setup/toolchains.py', 'setup/mirrors.py', 'setup/acl.py', 'setup/netlog.py',
                     'setup/cache.py', 'network/hull-fetch'):
        if (installation / optional).exists() or (installation / optional).is_symlink():
            trusted_path(installation / optional, args.writable)
    for target in args.mount_target:
        target = Path(target)
        if not target.is_absolute() or '..' in target.parts:
            raise PolicyError('invalid effective mount target')
        if any(overlaps(target, Path(root)) for root in ('/tmp', '/run', '/var/tmp')):
            raise PolicyError('host bind overlaps a reserved private IPC hierarchy')
    guard = trusted_path(installation / 'network/bin' / GUARD, args.writable)
    manifest = trusted_path(installation / 'network/bin' / (GUARD + '.sha256'), args.writable)
    data = guard.read_bytes()
    identity = hashlib.sha256(data).hexdigest()
    if manifest.read_text() != identity + '  ' + GUARD + '\n':
        raise PolicyError('native bootstrap digest mismatch')
    if not guard.stat().st_mode & stat.S_IXUSR:
        raise PolicyError('native bootstrap must be executable')
    arch = linux_architecture(os.uname().machine)
    verify_guard_elf(data, arch)
    guard_identity = {'sha256': identity, 'revision': GUARD_REVISION,
                      'required_abi': GUARD_REQUIRED_ABI, 'filter': GUARD_FILTERS[arch], 'protocol': MUX_PROTOCOL,
                      'tls_enforcement': TLS_ENFORCEMENT}
    for name in ('platform_check.py', 'qualify.py', 'qualification_records.py', 'qualification_probe.py',
                 'qualification_runtime.py', 'qualification_peer.py', 'qualification_proxy.py'):
        trusted_path(installation / 'network' / name, args.writable)
    if args.operation == 'qualification-input':
        from policy import unique_object
        input_path = trusted_path(args.input or '', args.writable)
        data = input_path.read_bytes()
        if len(data) > 65536:
            raise PolicyError('oversized qualification input')
        value = json.loads(data, object_pairs_hook=unique_object)
        if not fixed_qualification_input(value, profile.command, args.mode, args.workspace):
            raise PolicyError('invalid fixed qualification input')
        if value['tls']:
            trusted_path(input_path.parent / 'cert.pem', args.writable)
            trusted_path(input_path.parent / 'key.pem', args.writable)
        print(value['token'], int(value['tls']))
        return
    mode = args.mode or ('provider' if args.policy else 'offline')
    if mode not in ('provider', 'mirror'):
        if args.mirror_cache or args.mirror_cache_readonly:
            raise PolicyError('trusted mirror cache is only permitted in mirror or provider mode')
        return
    if args.mirror_cache_readonly and not args.mirror_cache:
        raise PolicyError('read-only mirror cache requires a mirror cache directory')
    trusted_path(installation / 'network/proxy_hardening.py', args.writable)
    value = None
    policy_path = None
    policy_identity = 'mirror'
    if mode == 'provider':
        policy_path = trusted_path(args.policy or '', args.writable)
        value = load(policy_path, profile.policy_rules())
        selected(value, args.profile)
        policy_identity = revision(value)
    ca_path = trusted_path(args.ca_bundle, args.writable) if args.ca_bundle else None
    if not re.fullmatch(r'(?:(?:sha256:)?[a-f0-9]{64}|[A-Za-z0-9./:_-]+@sha256:[a-f0-9]{64})', args.proxy_image or ''):
        raise PolicyError(profile.env('EGRESS_IMAGE') + ' must be an immutable image ID or digest')
    runtime = trusted_path(args.runtime or '', args.writable, directory=True)
    info = runtime.stat()
    if info.st_uid != os.getuid() or info.st_mode & 0o077:
        raise PolicyError('network runtime directory must be caller owned and mode 0700')
    mirror_cache = None
    if args.mirror_cache:
        raw_cache = Path(args.mirror_cache)
        if (not raw_cache.is_absolute() or raw_cache.is_symlink() or raw_cache.parent.is_symlink()
                or any(parent.is_symlink() and parent.lstat().st_uid != 0 for parent in raw_cache.parents)):
            raise PolicyError('trusted mirror cache directory must not be or traverse a user symbolic link')
        mirror_cache = trusted_path(args.mirror_cache, args.writable, directory=True)
        cache_info = mirror_cache.stat()
        if cache_info.st_uid != os.getuid() or cache_info.st_mode & 0o077:
            raise PolicyError('trusted mirror cache directory must be caller owned and mode 0700')
        for protected_path in (installation, runtime, *(p for p in (policy_path, ca_path) if p is not None)):
            if overlaps(mirror_cache, protected_path):
                raise PolicyError('trusted mirror cache directory must not overlap protected egress assets')
    if args.operation == 'snapshot':
        session = Path(args.session).resolve(strict=True)
        if session.parent != runtime or session.stat().st_uid != os.getuid() or session.stat().st_mode & 0o077:
            raise PolicyError('invalid private network session directory')
        for name in ('config', 'transport', 'logs'):
            (session / name).mkdir(mode=0o700)
        identity = {'policy': policy_identity, 'profile': args.profile or '', 'session': session.name}
        if value is not None:
            (session / 'config/policy.json').write_bytes(canonical(value))
            (session / 'config/policy.json').chmod(0o400)
        if args.mirror_config:
            path = trusted_path(args.mirror_config, args.writable)
            if path != session / 'mirror.json':
                raise PolicyError('invalid mirror snapshot location')
            limit = mirror_policy.MAX_PROFILE * mirror_policy.MAX_NAMES
            with path.open('rb') as handle:
                mirrors = mirror_policy.snapshot(mirror_policy.decode(handle.read(limit + 1), limit))
            content = canonical(mirrors)
            (session / 'config/mirror.json').write_bytes(content)
            (session / 'config/mirror.json').chmod(0o400)
            identity['mirror'] = hashlib.sha256(content).hexdigest()
            identity['mode'] = mode
            identity['ca'] = ''
            identity['mirror_cache'] = 'ro' if args.mirror_cache_readonly else ('rw' if mirror_cache is not None else '')
            if ca_path is not None:
                with ca_path.open('rb') as handle:
                    data = handle.read(4 * 1024 * 1024 + 1)
                if not data or len(data) > 4 * 1024 * 1024:
                    raise PolicyError('invalid CA bundle size')
                (session / 'config/ca.pem').write_bytes(data)
                (session / 'config/ca.pem').chmod(0o400)
                identity['ca'] = hashlib.sha256(data).hexdigest()
            policy_identity += ' mirror=' + identity['mirror'] + ' mode=' + mode + ' ca=' + identity['ca']
            if args.acl_config:
                # Project ACLs ride on the mirror (project-egress-acl): a
                # validated, read-only launch snapshot bound into the identity.
                # Its tunnel grants are validated by the store's own validator,
                # and the acl=<sha> binding covers them with the read ACLs.
                path = trusted_path(args.acl_config, args.writable)
                if path != session / 'acl.json':
                    raise PolicyError('invalid ACL snapshot location')
                with path.open('rb') as handle:
                    data = handle.read(mirror_policy.MAX_ACL_SNAPSHOT + 1)
                acls = mirror_policy.acl_snapshot(mirror_policy.decode(data, mirror_policy.MAX_ACL_SNAPSHOT))
                content = canonical(acls)
                (session / 'config/acl.json').write_bytes(content)
                (session / 'config/acl.json').chmod(0o400)
                identity['acl'] = hashlib.sha256(content).hexdigest()
                policy_identity += ' acl=' + identity['acl']
        elif args.acl_config:
            raise PolicyError('project ACLs require the mirror snapshot')
        elif mirror_cache is not None:
            raise PolicyError('trusted mirror cache requires the mirror snapshot')
        elif mode == 'mirror':
            raise PolicyError('missing mirror snapshot')
        (session / 'config/manifest.json').write_text(json.dumps(guard_identity | identity, sort_keys=True) + '\n')
        (session / 'config/manifest.json').chmod(0o400)
        print(policy_identity)


if __name__ == '__main__':
    try:
        main()
    except (PolicyError, OSError, ValueError) as error:
        # Paths can be operator supplied; never echo policy/request contents.
        print(agent_profile.message_prefix() + 'network policy preflight failed: ' +
              (str(error) if isinstance(error, PolicyError) else 'input inaccessible or invalid'), file=sys.stderr)
        sys.exit(1)
