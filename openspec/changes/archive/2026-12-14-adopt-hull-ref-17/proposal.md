# Proposal

## Why

`hull-core` released `hull-ref-17` (commit `6d60f4a`). Since `hull-ref-16`:

- setup labels every session engine, egress proxy, and guard toolchain image it builds with `io.hull.product=<profile.name>` and requires a matching product label before reusing an image, giving different wrappers on the same Podman engine distinct immutable image IDs while preserving shared filesystem layers on disk;
- the setup, toolchain, and dependency mirror/ACL guides document that shared host stores (`hull-toolchains` and host-saved recipe snapshots, `hull-mirrors`, and `hull-acl`) are not guaranteed backward-compatible across Hull upgrades, instructing operators to remove entries before upgrading and reload them afterward.

This wrapper copies shared setup code byte-for-byte from the adopted tag and must update its wrapper-owned `docs/setup.md` and `container-setup` specification to match.

## What Changes

- Adopt `hull-ref-17` from `hull-ref-16` with `tools/propagate.py`. It copies `setup/setup.py` and `tests/test_setup.py`, updates `tests/test_reference_copy.py` and current-state references, and re-renders `README.md`, `docs/mirrors.md`, and `docs/toolchains.md`. No files are added or removed.
- **Setup guide migration (`docs/setup.md`):**
  - Replace the `"Wrappers share images."` section through the untag warning with the reference's `"Each wrapper owns its setup image IDs."` section.
  - Add the consolidated shared-store upgrade reset checklist under `## Managed installation and launch` using `hull-slate` commands.
- Synchronize `openspec/specs/container-setup/spec.md` with the deltas from `isolate-wrapper-setup-images` and `document-upgrade-shared-store-reset`, and record session verification plus the release packaging dry-run in `docs/validation.md`.

## Capabilities

### New Capabilities

None.

### Modified Capabilities

- `container-setup`:
  - Modify `Manual tag removal keeps in-use images` to reflect per-wrapper `io.hull.product` image IDs across retained releases and pre-migration shared images.
  - Add `Per-wrapper setup image identity` (from `isolate-wrapper-setup-images`).
  - Add `Upgrade documentation covers shared-store reset` (from `document-upgrade-shared-store-reset`).

## Impact

- **Changed by tag:** `setup/setup.py`, `tests/test_setup.py`, `tests/test_reference_copy.py`, rendered `README.md`, `docs/mirrors.md`, `docs/toolchains.md`, and reference mentions.
- **Changed locally:** `docs/setup.md`, `docs/network-contract.md`, `docs/validation.md`, and `openspec/specs/container-setup/spec.md`.
- Existing installations continue to run; rerunning `--hull-advanced-setup` migrates off pre-existing unlabeled shared images.
