# Proposal

## Why

`hull-core` released `hull-ref-13` (commit `48971b7ecd5998328dcd66708fbf36cf75eba4d7`) with a literal shared inventory, new ACL/netlog/fetch helpers, templated help files and a family path map. This wrapper must adopt that shared baseline unchanged while keeping its OpenCode identity and credential-free image. Two wrapper-owned migrations accompany the copy: the static agent help text moves out of the launcher hook, and the bundled OpenSpec npm package moves to the operator toolchain library.

## What Changes

- Apply `tools/propagate.py ../hull-slate hull-ref-12 hull-ref-13 --apply`: 31 modified shared files, 19 added shared files, zero removals; move the `tests/test_reference_copy.py` manifest and the current-state tag references to `hull-ref-13`; re-render README, six guides and five help files.
- Copy the reference changes that apply to this wrapper's capabilities: `add-project-egress-acls`, `expand-hull-help`, `move-openspec-to-toolchain`, `use-notmpcopyup-for-ephemeral-home` and `use-powershell-toolchain-and-fix-pssa`. The documentation-only changes `align-openspec-toolchain-docs`, `trim-wrapper-readme-notes` and `prepare-hull-ref-13` arrive through the rendered docs and the manifest; `prepare-hull-ref-13`'s `reference-propagation` and `toolchain-state` capabilities, `wrapper-help`, `persistent-state` and `egress-traffic-log` are not in this wrapper's spec set.
- **Help migration:** move the verbatim `printf` text of `agent_help()` from `agent/launcher.sh` to the LF/ASCII `agent/help.txt`, delete the hook and re-render `help/` with `tools/render_docs.py --tag hull-ref-13`. The core no longer calls an `agent_help` hook.
- **OpenSpec packaging migration:** remove `ARG OPENSPEC_VERSION`, the npm-only `NODE_EXTRA_CA_CERTS` export, the `npm install` of `@fission-ai/openspec` and the build-time version check from `Containerfile`; update `tests/test_image_pins.py`, `tests/image-smoke.sh` and `tests/test_runtime.py` to assert `openspec` is absent. Operators install the CLI through the `openspec-toolchain` kit instead.
- Keep the hand-written lists coherent: `test_reference_copy.py` exempts the shared `setup/family-paths.json` family inventory from the agent-identifier scan; `AGENTS.md` describes five hooks, static help and the image without OpenSpec. `.containerignore` still admits only the three relay modules the recipe copies; `network/hull-fetch` is a host-side helper and is not copied into the image.

## Capabilities

### New Capabilities

None.

### Modified Capabilities

- `runtime-image`: no npm package or OpenSpec CLI in the image; the pinned OpenCode archives and base digest remain.
- `shared-launcher`: static agent help text replaces the `agent_help` hook; PowerShell checks use the pinned analyzer image/toolchain.
- `container-isolation`: ephemeral home tmpfs uses `notmpcopyup` under nested state mounts.
- `dependency-mirror`: project ACL `web` routes use the same bodyless verified reads as dependency routes.
- `macos-launcher`, `windows-launcher`: help works without a machine and forwards management-command help unchanged.
- `toolchain-library`: schema 3 recipes and check-before-fetch on `add` carry the OpenSpec toolchain.

## Impact

Shared launcher, network, setup and test copies; wrapper-owned `Containerfile`, help text, `AGENTS.md`, rendered docs, wrapper tests and `docs/validation.md`. Existing installations and images are not rebuilt by this change; live runtime runner modes remain a post-closure follow-up in this session.
