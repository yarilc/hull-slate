# Design

## Context

OpenCode's clean `main` pins the 106-file manifest for `sandbox-ref-38` at `8f5495a6a12b4698e106ebdf0103dafed30811a4`. Its files match that commit byte for byte. The commit exists in the reference and is an ancestor of `26137fb`. The old tag name is absent. A read-only preview resolving that label in memory selected 45 updated files, five additions, 12 removed catalogs and seven generated documents. See [the proposal](proposal.md).

## Goals / Non-Goals

- Deliver the direct pinned adoption with OpenCode's existing XDG layout, optional integrations and provider inventory.
- Cover the OpenCode-specific setup, platform, image and runtime paths through the release-batched validation perimeter.

## Decisions

### Use the verified historical commit and the shared release

Use the reference history from `sandbox-ref-58` through `26137fb` to prepare `sandbox-ref-59` once. The complete reference selection comes from `python3 -I tools/select-tests.py --tag sandbox-ref-58 26137fb`. The current map treats `network/agent_profile.py` as cross-cutting and selects all ten runner modes, unit discovery, lint and platform checks. Record session results, compare environment failures with the baseline, and tag the release documentation merge. Require the tagged shared code and specs to match the verified source.

Create the historical `sandbox-ref-38` alias at the manifest's full commit only in a disposable reference clone named `sandbox-container`. Verify with the manifest, run the tagged dry run against the absolute OpenCode checkout, then run `--apply` there once the plan is correct. Hold this planning directory outside the target for the clean-tree check and restore it on success or failure. The direct range avoids applying an intermediate adoption to a clean wrapper.

### Adopt desktop setup and preserve OpenCode state paths

Copy the reference Darwin dispatch and verify both thin entries against the tag. Map the verified desktop root's `opencode-container/config` and shared XDG-relative directories to the existing container destinations under `/opencode-home`. Keep OpenCode's read-only opt-in integrations and its provider and executable temporary-storage settings. Record the new macOS capability and integrate the shared setup, SELinux, host CA, Windows and runtime changes into OpenCode's existing specs, preserving OpenCode-specific scenarios. Use the wrapper's README notes for details retained across guide rendering.

### Pair the provider prompt with the profile pin

Set `prompt_for_provider` in the protected OpenCode profile after the new validator and setup files are pinned. Its keys are `anthropic`, `openai`, `openrouter` and `opencode-zen`. The selected key flows through setup's existing method and policy binding and is saved on successful activation. Use synthetic values to verify credential guidance and failure rollback without calling a model service.

### Migrate the first release-batched runner

Drop `--shared` and route `--wrapper` to OpenCode's wrapper tests. Replace the protected runtime fixture's hand-written file inventory with the reference `SHARED_CODE` list, move shared-only cases to reference evidence, and keep OpenCode credential, tool-use and terminal cases. Use per-run names and scoped cleanup. Place CA staging and other native-volume scratch paths where both the runner and engine can resolve the same absolute path. Prepare the OpenCode session-engine image when the tagged checklist requires it.

## Risks / Trade-offs

- The direct range removes bundled catalog files. Preserve existing library contents and document explicit recipe and profile paths for later additions and recovery.
- New desktop prompts can affect refresh workflows. Verify basic and advanced setup independently, including manual macOS replacement guidance and the read-only WSL capacity display.
- The local engine can be unavailable. Capture the precise preflight result and use the reference record and OpenCode's available host checks as evidence for their respective behavior.

## Migration Plan

Adopt into `adopt-sandbox-ref-59`, add the profile opt-in and update OpenCode's rendered and operator guides. Existing desktop installations use the verified sandbox data root through managed setup and can restore saved toolchain recipes after guest recreation. Run the wrapper checklist and record live host follow-up separately.
