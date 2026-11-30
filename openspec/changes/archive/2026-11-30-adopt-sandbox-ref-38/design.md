# Design

## Context

The OpenCode manifest pins `sandbox-ref-37` at `be3756828e78aef03770ad8ad9d273051bfe2311`. A dry run on the clean OpenCode checkout found 13 shared updates and four additions from `sandbox-ref-38` at `8f5495a6a12b4698e106ebdf0103dafed30811a4`, with zero removals or wrapper review lines. The changed proxy files already enter the proxy build context. The protected release manifest includes the new catalogs, and the OpenCode network runtime fixture copies the catalog directory recursively.

## Goals / Non-Goals

The reference owns shared code, catalogs and validator scripts. OpenCode owns its manifest, operator guidance, validation evidence and the deltas against its current specs. The adoption preserves OpenCode's provider default, its four provider profiles, the pinned runtime inputs and the existing OpenTUI runtime contract.

## Decisions

1. **Use the reference propagation tool.** Preserve the planning files while preparing the clean checkout required by `tools/propagate.py`. Let it create the adoption branch and update the shared files, manifest and current-state tag references. Restore the planning directory there and compare every adopted file to the tag. Keep OpenCode's complete existing requirement blocks, including the Windows installed-copy scenario for the toolchain catalog.
2. **Use the approved Go origins independently.** The existing module proxy serves approved module reads. An optional `sumdb` origin has its own HTTPS prefix and address scope. Local responses distinguish support for the configured checksum database and strict-ancestor discovery. Module artifacts and checksum lookups continue to use exact segment-based prefix checks. Host verification covers both origins, including the UTF-8 checksum tree head, using the tagged Python 3.9-compatible path.
3. **Keep language profiles opt-in.** The four public profiles are available in the catalog, with split artifact origins for PyPI and crates.io and a small npm probe path. Go uses an operator profile with narrow prefixes. OpenCode's operator documentation will show how to enable these profiles and re-add a catalog toolchain to refresh stored metadata. The generated guide and command output expose the associated client settings and names.
4. **Use the existing OpenCode validation entry points.** Run the selected shared, setup, setup-runtime and qualification paths supported by the working session. The current Podman Machine connection is TCP and the usual runner needs a same-host Unix endpoint. The OpenCode runtime and guard-toolchain images were absent during planning. Use host Python for the Git-aware checks and available private executable container storage for synthetic tests when necessary. Exercise host mirror verification on Python 3.9 and the transport tests on Python 3.11+. Record the working-session results separately from the existing reference Windows live Go evidence.

## Risks / Trade-offs

- **Mixed installed releases may reject new profiles.** The wrappers share one profile library, and a ref-37 reader rejects `sumdb`. Refresh wrappers that need that library before adding a profile with the new field.
- **Stored toolchains have their original notes and suggestions.** Re-add selected catalog recipes by name to refresh their installed metadata.
- **Stale qualification or proxy image identity can block startup.** The changed mirror modules are proxy build inputs and part of the protected qualification identity. Refresh and qualify the setup candidate as one operation.

## Migration Plan

After the adoption, refresh the installation through `opencode-container --container-setup` on Linux or WSL. On Windows use `opencode-container.ps1 --container-setup` or the checkout's `--container-install` for a managed command installation, with image refresh approved. Setup qualifies the candidate before activation. A rollback restores the previous compatible release and matching proxy and qualification. Remove a newly added `sumdb` profile through a compatible installation before returning to an older reader that shares its library.
