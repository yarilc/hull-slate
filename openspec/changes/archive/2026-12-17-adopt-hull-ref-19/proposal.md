# Proposal

## Why

`hull-core` released `hull-ref-19` (merge commit `7d06d4e`). Since `hull-ref-18`, two changes modified the shared inventory:

- `use-native-overlay-in-session-engine`: the session engine and the toolchain store helper run nested containers and image builds on the kernel's overlay file system, without the FUSE device. An image store written by an earlier release is refused until it is rebuilt once. Setup deletes an empty one, and otherwise stops with the steps for the host.
- `rebuild-local-images-after-machine-recreation`: on macOS and Windows, that guidance names the toolchains with local images, which a machine recreation loses, and `--hull-toolchain restore` reports them before it fetches anything.

This wrapper copies the shared code byte for byte from the tag, so its own setup guide and specifications must follow.

## What Changes

- Adopt `hull-ref-19` from `hull-ref-18` with `tools/propagate.py`. It copies 10 shared files (`launcher/engine/Containerfile`, `launcher/engine/storage.conf`, `network/qualify.py`, `setup/engine.py`, `setup/setup.py`, `setup/toolchains.py`, `tests/test_engine.py`, `tests/test_qualification.py`, `tests/test_setup.py`, `tests/test_toolchains.py`), updates `tests/test_reference_copy.py`, renders `README.md` and `docs/toolchains.md` again, and moves the tag references in `AGENTS.md`, `docs/setup.md`, `docs/network-contract.md`.
- **BREAKING (operators with image toolchains):** after setup installs this release, an image store written by an earlier release must be rebuilt once.
- `docs/setup.md`: under "Managed installation and launch", insert the reference's one-time image store rebuild steps, with the local-image rebuild on macOS and Windows.
- Sync the specifications with the reference.

## Capabilities

### New Capabilities

None.

### Modified Capabilities

- `session-container-engine`: adds `Engine storage on kernel overlay`; `Engine for sessions with library images`, `Fixed engine hardening exceptions` and `Engine documentation` follow the reference.
- `toolchain-library`: adds `Old-format image store is refused`, `Restore reports local images lost with the machine` and, in the reference's final text, `Local images on machine hosts are documented`, which this wrapper never synced from `document-machine-lease-contract`; `Read-only image store in the library` follows the reference.
- `container-setup`: adds `Setup deletes an empty old-format image store` and `Setup stops on an old-format store with image toolchains`.

## Impact

- The shared files, the manifest, the rendered `README.md` and `docs/toolchains.md`, and the documents above.
- `docs/validation.md` and `openspec/specs/{container-setup,session-container-engine,toolchain-library}/spec.md`.
- Operators rerun `--hull-setup`. Until every installed wrapper runs an adopted release, they run `--hull-toolchain add`, `restore` and `remove` only from `hull-core` or from an adopted wrapper.
