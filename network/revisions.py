"""Single source of the enforcement revisions shared by the protected components.

``network/guard.c`` and ``network/guard_landlock.h`` keep their own
``GUARD_REVISION`` and ``GUARD_REQUIRED_ABI`` defines so that the static guard build stays self-contained; tests/test_guard.py fails if
they differ from these values.
"""
GUARD_REVISION = 'abi3-seccomp-mux-v2'
GUARD_REQUIRED_ABI = 3
MUX_PROTOCOL = 2
# Bumped whenever destination-binding behavior changes, so older proxies fail readiness.
TLS_ENFORCEMENT = 'tls-clienthello-sni-v2'

# Linux uname, Podman metadata and the OCI configuration use different names.
ARCHITECTURES = {
    'amd64': 'x86_64',
    'x86_64': 'x86_64',
    'arm64': 'aarch64',
    'aarch64': 'aarch64',
}
ELF_MACHINES = {'x86_64': 62, 'aarch64': 183}
GUARD_FILTERS = {'x86_64': 'native-x86_64-v1', 'aarch64': 'native-aarch64-v1'}


def linux_architecture(value):
    return ARCHITECTURES.get(value) if isinstance(value, str) else None
