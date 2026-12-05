# Proposal

## Why

The workspace change `rename-to-hull` renames the launcher family to hull, and `hull-core` released the renamed shared components as `hull-ref-1`. This wrapper, which runs OpenCode, becomes `hull-slate`. It adopts that release and renames its own identity in the same change.

## What Changes

- Adopt `hull-ref-1` from `sandbox-ref-59` through `tools/propagate.py`: the shared files, the manifest (`hull-ref-1`, sibling `hull-core`), the rendered README and guides, and the parity cells.
- **BREAKING** Rename the wrapper's own identity:
  - entry scripts `hull-slate.sh` and `hull-slate.ps1`, command `hull-slate`;
  - prefix `HULL_SLATE`, labels `io.hull-slate`;
  - images `localhost/hull-slate`, `-egress`, `-guard-toolchain` and `-engine`, and state `hull-slate-egress`;
  - session home `/hull-home`;
  - the `HULL_SLATE_*` settings, which replace `OPENCODE_CONTAINER_*`, including `HULL_SLATE_YOLO` and `HULL_SLATE_CONFIG_DIR`;
  - `identifiers` lead with `hull-slate` and `hull_slate`.
- Declare the harness (`OpenCode`, vendor `the OpenCode project`) in the profile. The README renders the product title and the non-affiliation notice from it.
- Keep the OpenCode names that working with the harness requires: the `opencode` command, the OpenCode XDG directories, `OPENCODE_*` and the provider key variables, and the policy profiles and hosts.

## Capabilities

### New Capabilities

None.

### Modified Capabilities

The renamed names in 107 requirements of these capabilities: `container-isolation`, `container-launcher`, `container-session`, `container-setup`, `dependency-mirror`, `host-ca-trust`, `macos-launcher`, `network-egress`, `runtime-image`, `session-container-engine`, `shared-launcher`, `toolchain-library`, `windows-installation`, `windows-launcher`, `workspace-mounts`.

## Impact

Profile, agent launcher part, entry scripts, `Containerfile`, docs, `AGENTS.md`, per-wrapper tests and specs. Existing installations, images and state under the old name stay untouched; the operator sets up `hull-slate` afresh.
