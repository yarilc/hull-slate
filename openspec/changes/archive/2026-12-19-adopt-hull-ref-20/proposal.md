# Proposal

## Why

`hull-core` released `hull-ref-20` (merge commit `1c28598`). Since `hull-ref-19`, the shared inventory gained the guard compiler on Alpine 3.25.1 with the static-PIE check in `network/control.py`, the proxy base with the glibc fix of Debian DLA-4975-1, Podman `v6.2.1-immutable` in the session engine, the privacy gate `.github/scripts/privacy.py` with the profile path fixed in `tests/test_launcher.py`, and the shared workflows on `node24` Actions. `fix-non-dumpable-guard-tests` rewrote the two guard tests to read the non-dumpable guard's descriptors through an observer, and states in `network-egress` that the waiting guard is non-dumpable.

This wrapper copies the shared code byte for byte from the tag, so its specification must follow.

## What Changes

- Adopt `hull-ref-20` from `hull-ref-19` with `tools/propagate.py`. It copies 14 shared files (`.github/scripts/package_release.py`, `.github/workflows/ci.yml`, `.github/workflows/release.yml`, `launcher/engine/Containerfile`, `network/Containerfile`, `network/README.md`, `network/control.py`, `network/guard-build.Containerfile`, `tests/test_alignment.py`, `tests/test_guard.py`, `tests/test_launcher.py`, `tests/test_platform.py`, `tests/test_release_packaging.py` and `tests/test_setup.py`), adds `.github/scripts/privacy.py`, updates `tests/test_reference_copy.py`, renders `README.md` again, and moves the tag references in `AGENTS.md`, `docs/setup.md` and `docs/network-contract.md`.
- Sync `network-egress` with `fix-non-dumpable-guard-tests`: the waiting guard is non-dumpable, and the application cannot list its descriptors or open its memory.
- No other wrapper edit. The two `AGENTS.md` lines that name `.github/scripts/privacy.py` belong to the family block and are correct once the file exists. `tools/propagate.py` reports no migration note.

## Capabilities

### New Capabilities

None.

### Modified Capabilities

- `network-egress`: `Restricted sessions run the application under a confined init` follows the reference.

## Impact

- The shared files, `.github/scripts/privacy.py`, the manifest, the rendered `README.md` and the documents above.
- `docs/validation.md` and `openspec/specs/network-egress/spec.md`.
- Operators rerun `--hull-setup` for this OpenCode wrapper after the push, because the proxy, engine and guard images change. `hull-core` pushes `hull-ref-20`, and this adoption, only after the recheck of the proxy base's emergency admission.
