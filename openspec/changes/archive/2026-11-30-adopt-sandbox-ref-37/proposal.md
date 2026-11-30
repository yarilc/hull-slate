# Proposal

## Why

`sandbox-container` tag `sandbox-ref-37` (commit `be3756828e78aef03770ad8ad9d273051bfe2311`) introduces the read-only dependency mirror capability (`mirror` mode, `--container-mirror`, catalog profiles for Rocky Linux 9 and Amazon Linux 2023, protocol-enforced RPM/Maven/PyPI/npm/Cargo/Go routes, multiplexed protocol v2 with `abi3-seccomp-mux-v2`), plus self-contained image build-context fixes, Windows drive operator profile import support, and Python 3.9/timeout hardening for `--container-mirror verify`. Adopting `sandbox-ref-37` in `opencode-container` keeps the shared `launcher/`, `network/`, `setup/`, and test corpus byte-identical with the reference and brings read-only dependency mirroring to OpenCode's restricted sessions without weakening provider or offline boundaries.

## What Changes

- Propagate the 43 shared files from `sandbox-container` tag `sandbox-ref-37` (`be3756828e78aef03770ad8ad9d273051bfe2311`) via `tools/propagate.py --apply`:
  - 33 modified shared files across `launcher/`, `network/`, `setup/`, and shared `tests/` (including `tests/windows/shim_tests.ps1`).
  - 10 added shared files: `network/mirror.py`, `network/mirror_cache.py`, `network/mirror_metadata.py`, `network/mirror_policy.py`, `network/mirror_settings.py`, `setup/mirrors.py`, `setup/mirror-catalog/al2023.json`, `setup/mirror-catalog/rocky9.json`, `tests/test_dependency_mirror.py`, and `tests/test_mirror_profiles.py`.
  - Update the SHA-256 manifest in `tests/test_reference_copy.py` to `sandbox-ref-37`.
- **BREAKING** (for unrefreshed images/releases): Bump the restricted egress transport protocol to `MUX_PROTOCOL = 2` and guard revision to `abi3-seccomp-mux-v2`. Existing installations must rerun `--container-setup` (or rebuild runtime/proxy images, recompile the guard, and requalify) so the runtime image, egress proxy image, guard, and release code agree on the v2 revision.
- Update OpenCode's runtime image build context so `/opt/sandbox-egress/mux.py` resolves its local import inside the built image:
  - Add `network/revisions.py` to the `COPY` line in `Containerfile`.
  - Add `!/network/revisions.py` to `.containerignore`.
- Update OpenCode's agent launcher text and per-agent test suite for `sandbox-ref-37`:
  - Update `agent/launcher.sh` comment and help text to describe `Offline, mirror and provider sessions`.
  - Add `test_dependency_mirror` and `test_mirror_profiles` to the `shared=(...)` array in `tests/run-runtime.sh`.
  - Port `BuildContextTests` into `tests/test_image_pins.py` (using OpenCode's leading-slash `.containerignore` syntax).
  - Update `tests/test_runtime.py` (`test_build_context`) to include `network/revisions.py` and assert 5 context files instead of 4.
  - Update `tests/test_wrapper.py` to strip `--mirror-only` / `--mirror-with-provider` after `RELAY` in `RestrictedTests.tail()`, add `run_mirror` coverage for OpenCode's restricted switches/XDG/no-provider-key/YOLO rules, and verify `--container-mirror` help output.
  - Update `tests/test_setup_wrapper.py` (`answers()` and `test_managed_real_wrapper_admits_saved_modes_and_preserves_network_overrides`) for `mirror` mode and the four-mode diagnostic string.
  - Update `tests/test_network_runtime.py` (`setUp` copying `setup/mirrors.py` and `setup/mirror-catalog`, and readiness protocol mismatch mutation `mux=2` -> `mux=1`).
  - Update `tests/test_setup_runtime.py` (`answers()` for `mirror`, guard revision `abi3-seccomp-mux-v2`, and `proxy.py` readiness mutation).
- Update documentation (`README.md`, `docs/setup.md`, `AGENTS.md`, `docs/network-contract.md`, `docs/validation.md`) to reflect `sandbox-ref-37`, `mirror` mode, `--container-mirror`, the five-file build context, and the working-session vs follow-up validation record.
- Preserve all OpenCode-specific profile and policy contracts unchanged: `OPENCODE_VERSION=1.19.5`, `OPENSPEC_VERSION=2.0.0`, `agent/profile.json`, `agent/policies/default.json` (`anthropic-api`, `openai-api`, `openrouter-api`, `opencode-zen`), `native.exec_tmp: true`, `native.private_shared_dirs: true`, `OPENCODE_CONTAINER_YOLO`, `OPENCODE_CONTAINER_PROVIDER`, and read-only integrations.

## Capabilities

### New Capabilities

- `dependency-mirror`: Operator-managed read-only dependency mirror library (`--container-mirror`), launch-time profile selection and snapshots, protocol-enforced GET/HEAD routes with verified HTTPS and LAN-scoped upstreams, bounded cache, and client settings for RPM (Rocky Linux 9 and Amazon Linux 2023), Maven, PyPI, npm, Cargo, and Go.

### Modified Capabilities

- `container-isolation`: Extend restricted environment allowlist and reserved-variable rules to cover `mirror` alongside `offline` and `provider`.
- `container-launcher`: Document `--container-mirror`, four network modes (`offline`, `mirror`, `provider`, `unrestricted`), and mirror visibility disclosure in wrapper help; include `mirror` in leftover delegation refusal.
- `container-session`: Admit `--container-mirror` without missing-setup gating, cover `mirror` in explicit mode admission, qualification enforcement, and first-user guidance.
- `container-setup`: Add `mirror` mode questionnaire/acknowledgement/preparation/managed-preference rules and `Self-contained image build contexts` validation and proxy reuse invalidation on `network/.containerignore`.
- `network-egress`: Add `Mirror request visibility disclosure` and extend mode admission, transport multiplexing (`MUX_PROTOCOL=2`), guard/bootstrap/proxy lifecycle, qualification, diagnostics, and OpenCode optional-traffic/TUI rules to `mirror` mode.
- `runtime-image`: Expand the default-deny build context allowlist to include `network/revisions.py` (5 allowed files, 3 copied to `/opt/sandbox-egress/`) and apply immutable runtime/proxy image rules to `mirror` mode.
- `session-container-engine`: Extend the session network boundary requirement to cover `mirror` mode and nested-container mirror downloads via `--network=host`.
- `shared-launcher`: Extend OpenCode restricted-switch and native-variable requirements to `mirror` mode and reference `sandbox-ref-37` in launcher test alignment.
- `toolchain-library`: Allow schema 2 recipes to declare optional bounded `registries` mirror profile names without defining upstreams or selecting network modes.
- `windows-launcher`: Pass `mirror` mode and `--container-mirror` through the Windows entry and accept saved `mirror` preferences in the bootstrap.

## Impact

- Shared files in `launcher/`, `network/`, `setup/`, and shared `tests/` (43 files via `tools/propagate.py --apply`).
- Per-agent files: `Containerfile`, `.containerignore`, `agent/launcher.sh`, `tests/run-runtime.sh`, `tests/test_reference_copy.py`, `tests/test_image_pins.py`, `tests/test_runtime.py`, `tests/test_wrapper.py`, `tests/test_setup_wrapper.py`, `tests/test_network_runtime.py`, `tests/test_setup_runtime.py`.
- Documentation and specs: `README.md`, `AGENTS.md`, `docs/setup.md`, `docs/network-contract.md`, `docs/validation.md`, and 11 capabilities under `openspec/specs/` (1 added, 10 modified).
- No changes to `opencode-container.sh`, `opencode-container.ps1`, `.gitattributes`, `agent/profile.json`, or `agent/policies/default.json` (Windows entry and `.gitattributes` are already byte-identical to `sandbox-ref-37`).
