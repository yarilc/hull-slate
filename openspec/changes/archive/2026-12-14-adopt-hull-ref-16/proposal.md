# Proposal

## Why

`hull-core` released `hull-ref-16` (commit `86ad198`). Since `hull-ref-15`:

- setup tags reused proxy and toolchain images with the candidate's `setup-<release>` tag;
- the setup guide's manual tag removal keeps every tag a release names and every image a release records by ID, across all wrappers on the engine;
- the release packager verifies the extracted archives and requires the operator smoke record;
- the PSScriptAnalyzer pin follows the `powershell` toolchain kit.

This wrapper runs the shared setup code byte for byte from the adopted tag. Its own `docs/setup.md` still carries the old removal steps, which can untag proxy and engine images that installations of any wrapper still use.

## What Changes

- Adopt `hull-ref-16` from `hull-ref-15` with `tools/propagate.py`. It copies six shared files and updates the manifest, the rendered `README.md` and `docs/toolchains.md`, and the reference mentions. No file is added or removed.
- **Setup guide migration.** In `docs/setup.md`, replace the "Tags of earlier runs" paragraph and its code block with the reference's text, from "Wrappers share images." through the untag warning. Bring over the abandoned-candidate sentence that lists the runtime, engine, proxy and toolchain tags.
- Synchronize the main specs with the delta specs of the applicable reference changes. Record the session verification in `docs/validation.md`.

## Capabilities

### New Capabilities

None.

### Modified Capabilities

- `container-setup`: release tags on reused images, and a manual tag removal that keeps in-use images (from `protect-shared-setup-images`).
- `shared-launcher`: the analyzer pin follows the `powershell` toolchain kit (from `align-toolchain-docs-and-pssa-pin`).

The plan's other reference changes have no capability here, or were adopted earlier: `align-container-sandboxing` is listed only because its archived `tasks.md` changed.

## Impact

- **Changed by tag:** `.github/scripts/package_release.py`, `.github/workflows/ci.yml`, `.github/workflows/release.yml`, `setup/setup.py`, `tests/test_release_packaging.py` and `tests/test_setup.py`.
- **Changed locally:** `docs/setup.md`, the parity row, `docs/validation.md` and the main specs.
- Existing installations keep working. Rerunning setup from the adopted checkout tags the reused images of the new release.
- Checks that need the wrapper's image stay pending after closure.
