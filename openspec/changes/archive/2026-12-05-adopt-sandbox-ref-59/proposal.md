# Proposal

## Why

OpenCode still pins `sandbox-ref-38`. Adopting `sandbox-ref-59` brings supported desktop setup, the new engine sizing and an explicit choice of provider to the basic setup workflow.

## What Changes

- Adopt the validated reference in one jump from the recorded `sandbox-ref-38` commit. The preview found 45 modified and five added shared files and 12 removed catalog files.
- Enable `prompt_for_provider` in OpenCode's protected profile. Offer Anthropic, OpenAI, OpenRouter and OpenCode Zen, and reuse compatible saved choices on rerun or desktop recovery.
- Add the Apple Silicon managed entry and adopt dedicated macOS and Windows machine management, host-backed desktop data, managed qualification and SELinux fixes.
- Set default sandbox limits to 4 CPUs, 6 GiB and 1024 tasks and derive the engine limits from the effective sandbox values.
- **BREAKING** Desktop CPU or memory changes on an existing macOS machine require manual replacement. The bundled toolchain and mirror catalogs move to explicit recipes and profiles.

## Capabilities

### New Capabilities

- `macos-launcher` covers Apple Silicon entry, dedicated machine setup, sizing, host data and managed launch.

### Modified Capabilities

- `container-isolation` updates default limits, host-backed OpenCode state and SELinux launch inputs.
- `container-session` updates managed qualification and released-name recovery.
- `container-setup` covers provider choice, desktop preferences, revised budget defaults, recovery and guard preparation.
- `dependency-mirror` updates operator-managed profiles after bundled catalog removal.
- `host-ca-trust` stages trusted bundles for SELinux qualification and runtime.
- `network-egress` updates architecture-bound and enforcing SELinux qualification and readiness.
- `session-container-engine` derives and verifies engine limits and adopts engine hardening updates.
- `shared-launcher` adds the agent-neutral macOS dispatch.
- `toolchain-library` updates recipe handling, host-backed recovery and SELinux labeling.
- `windows-installation` updates the installed copy and dedicated machine setup.
- `windows-launcher` adopts machine lifecycle, host data and WSL 2 capacity reporting.

## Impact

OpenCode's wrapper entry, profile, guides, runtime and setup fixtures adopt the new shared contract. The first release-batched adoption adjusts the wrapper-owned runner so shared test results come from the reference release. OpenCode's existing XDG and credential layout remains the basis for the desktop data paths.
