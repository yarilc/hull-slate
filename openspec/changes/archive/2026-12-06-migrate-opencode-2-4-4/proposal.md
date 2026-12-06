# Proposal

## Why

`hull-slate` still pins OpenCode `1.19.5` (from the legacy `opencode-ai` npm package) and OpenSpec `2.0.0`, while the workspace root skills and sibling wrappers (`hull-amber`, `hull-jade`, `hull-cobalt`) are already on OpenSpec `2.3.0` and upstream OpenCode has moved to the `2.x` architecture (`2.4.4`, published `2026-12-03T00:36:04Z` / `00:37:51Z`, exceeding the 72-hour soak threshold). Because `hull-slate` has not been publicly released yet, migrating directly to a clean OpenCode `2.4.4` + OpenSpec `2.3.0` baseline removes legacy v1 compatibility baggage and resolves the OpenSpec skill/CLI version mismatch without carrying v1 state migration obligations.

## What Changes

- **Runtime image & installation model (`Containerfile`) — BREAKING:**
  - Replace the legacy `opencode-ai@1.19.5` npm install with pinned official `anomalyco/opencode` `v2.4.4` GitHub Release Linux tarballs (`opencode-linux-x64.tar.gz` and `opencode-linux-arm64.tar.gz`) verified with `sha256sum --check --strict` against `SHA256SUMS` over HTTPS using system roots plus the optional `build-ca` secret, matching `hull-cobalt`'s verified-artifact pattern. This avoids `@opencode/cli@2.4.4`'s npm `libc: None` defect (which unpacks 494 MB on `arm64` and ~1.0 GB on `x64`), avoids npm `postinstall` script execution, and ships a single `/usr/local/bin/opencode` binary (`opencode-linux-x64.tar.gz` and `opencode-linux-x64-baseline.tar.gz` have identical SHA-256).
  - Bump `OPENSPEC_VERSION` from `2.0.0` to `2.3.0` (installed from `@fission-ai/openspec@2.3.0` on npm).
  - Update the build-time version check for OpenCode v2's `opencode v2.4.4` output format.
  - Keep `docker.io/library/node:22-bookworm-slim@sha256:4b150b48b4116e2a22f2c39cc27025fbf4f153e2078fd3b14d159fdb5c7279da`, the common apt toolset, and all shared `hull-core` files unchanged.
- **Standalone server mode (`agent/launcher.sh`) — BREAKING:**
  - Add the `agent_command_args` hook to inject `--standalone` on server-backed invocations (default TUI and server-backed subcommands), avoiding OpenCode v2's detached background daemon (`opencode serve --service` on `127.0.0.1:49374`), shared `service.json` PID/password races across concurrent containers and host daemons, and stale-environment attachment across invocations. Skip `--standalone` on local-only subcommands that reject it (such as `debug paths`, `service`, `upgrade`/`update`, `uninstall`, and `serve`).
- **YOLO permission bypass (`agent/launcher.sh`) — BREAKING:**
  - Replace the removed `OPENCODE_PERMISSION={"*":"allow"}` environment variable (0 occurrences in `2.4.4`, completely ignored for both `ask` and `deny`) with `OPENCODE_CONFIG_CONTENT='{"permissions":[{"action":"*","resource":"*","effect":"allow"}]}'`, preserving full override semantics over both `ask` and `deny` rules in `opencode.json` across every subcommand.
  - Refuse combining `HULL_SLATE_YOLO` with a nonempty host `OPENCODE_CONFIG_CONTENT` before engine queries (replacing the old `OPENCODE_PERMISSION` conflict check).
- **Clean v2-only environment surface (`agent/launcher.sh`) — BREAKING:**
  - Drop five removed v1 environment variables (all confirmed 0 occurrences in `2.4.4`): `OPENCODE_PERMISSION`, `OPENCODE_SERVER_USERNAME`, `OPENCODE_DISABLE_DEFAULT_PLUGINS`, `OPENCODE_DISABLE_LSP_DOWNLOAD`, and `OPENCODE_DISABLE_SHARE`.
  - Keep `OPENCODE_DISABLE_AUTOUPDATE=1` and `OPENCODE_DISABLE_MODELS_FETCH=1` as protected restricted-mode variables (`AGENT_RESTRICTED_ENV`).
  - Forward v2 native variables by name when set: `OPENCODE_CONFIG`, `OPENCODE_CONFIG_DIR`, `OPENCODE_CONFIG_CONTENT`, `OPENCODE_CLI_CONFIG_CONTENT`, and `OPENCODE_SERVER_PASSWORD`. In `unrestricted` mode, also forward `OPENCODE_DISABLE_AUTOUPDATE`, `OPENCODE_DISABLE_MODELS_FETCH`, and `OPENCODE_DISABLE_FREE_MODELS`, plus the selected `HULL_SLATE_PROVIDER` variable set (all 15 provider variables remain active in `2.4.4`).
- **Network policy metadata (`agent/policies/default.json`):**
  - Record a new revision (`opencode-2026-12-06-v1`), `source_date`, and `tested.cli` (`2.4.4 ...`). All four restricted profile host lists remain unchanged (`api.anthropic.com`, `api.openai.com`, `openrouter.ai`, `opencode.ai`).
- **Per-agent tests & documentation:**
  - Update `tests/test_image_pins.py` (pinned per-arch GitHub Release URLs + SHA-256 checks + `@fission-ai/openspec@2.3.0`), `tests/image-smoke.sh`, `tests/test_wrapper.py`, `tests/test_runtime.py` (`opencode v2.4.4`, `opencode debug agents --standalone` permission checks), `tests/test_network_runtime.py` (native v2 `providers` config schema, `opencode v2.4.4`, `--standalone` calls, two restricted disable vars), `tests/network_tls_fixture.py` (tool rename `bash` -> `shell`), and `tests/test_setup_runtime.py`.
  - Update `AGENTS.md`, `agent/readme-notes.md`, `README.md` (session notes section), `docs/network-contract.md` (including refreshing the stale revision note at line 43), and `docs/validation.md`.
- **Non-goals:**
  - No v1-to-v2 `opencode.db` migration or backwards compatibility with OpenCode `1.x` (`hull-slate` is unreleased).
  - No edits to shared `hull-core` files (`launcher/`, `network/`, `setup/`, or shared tests listed in `tests/test_reference_copy.py`).
  - No base-image digest bump (`node:22-bookworm-slim` stays unchanged).
  - Preexisting label-prefix typo in `tests/test_runtime.py:576` (`io.opencode`) remains out of scope.

## Capabilities

### New Capabilities

None.

### Modified Capabilities

- `runtime-image`: Install OpenCode from pinned per-architecture official GitHub Release tarballs verified by SHA-256 (with optional `build-ca` secret TLS trust) instead of the `opencode-ai` npm package, while keeping `@fission-ai/openspec` pinned on npm and recognizing OpenCode v2's `opencode v<version>` output format.
- `container-launcher`: Drive `HULL_SLATE_YOLO` through `OPENCODE_CONFIG_CONTENT='{"permissions":[{"action":"*","resource":"*","effect":"allow"}]}'` instead of the removed `OPENCODE_PERMISSION`, refuse conflicts with a nonempty host `OPENCODE_CONFIG_CONTENT`, and account for `--standalone` injected by the agent part on server-backed invocations.
- `shared-launcher`: Add `agent_command_args` to OpenCode's declared hooks for `--standalone`, trim removed v1 variables from restricted and native forwarding lists, and add v2's `OPENCODE_CLI_CONFIG_CONTENT` and unrestricted `OPENCODE_DISABLE_FREE_MODELS`.
- `container-isolation`: Align the Windows variable-forwarding documentation scenario with the v2 native and optional-traffic variable lists (removing `OPENCODE_PERMISSION` and `OPENCODE_SERVER_USERNAME`, adding `OPENCODE_CLI_CONFIG_CONTENT`).
- `network-egress`: Replace the stale `OPENCODE_PERMISSION` reference in the local-services permission-bypass scenario with `OPENCODE_CONFIG_CONTENT`; update the optional-traffic requirement to name OpenCode v2's supported disable switches (`OPENCODE_DISABLE_AUTOUPDATE` and `OPENCODE_DISABLE_MODELS_FETCH`). No allowed provider host changes.

## Impact

- **Per-agent files:** `Containerfile`, `agent/launcher.sh`, `agent/policies/default.json`, `agent/readme-notes.md`, `README.md`, `AGENTS.md`, `docs/network-contract.md`, `docs/validation.md`.
- **Per-agent tests:** `tests/test_image_pins.py`, `tests/image-smoke.sh`, `tests/test_wrapper.py`, `tests/test_runtime.py`, `tests/test_network_runtime.py`, `tests/network_tls_fixture.py`, `tests/test_setup_runtime.py`.
- **Shared files:** None (`tests/test_reference_copy.py` remains unchanged on tag `hull-ref-1`).
- **Build & runtime footprint:** Runtime image drops unused platform/musl OpenCode copies compared with `@opencode/cli` npm (~129–131 MB download, 261 MB single binary, ~687 MB spike image). `native.exec_tmp: true` remains required for OpenTUI. Pre-release local developer state created under `1.x` should be recreated or isolated before launching `2.4.4`.
