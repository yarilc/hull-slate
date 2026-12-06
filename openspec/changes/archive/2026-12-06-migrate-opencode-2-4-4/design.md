# Design

## Context

`hull-slate` runs OpenCode inside a rootless, read-only Podman container built from `docker.io/library/node:22-bookworm-slim@sha256:4b150b48b4116e2a22f2c39cc27025fbf4f153e2078fd3b14d159fdb5c7279da`, adopting shared launcher, network, setup, and test files byte-for-byte from `hull-core` tag `hull-ref-1` (`tests/test_reference_copy.py`). See `proposal.md` for motivation and scope.

Because `hull-slate` has not been publicly released, no OpenCode 1.x backwards compatibility or `opencode.db` state migration is required.

### Pre-change live spike record (2026-12-06, 11:40–11:50 UTC)

- **Environment:** Unrestricted `hull-cobalt` session on Linux `aarch64`, Podman `6.2.0` rootless (`CONTAINER_HOST=tcp://127.0.0.1:2375`). Disposable spike image `localhost/opencode-v2-spike:2.4.4` (687 MB) built from the pinned `node:22-bookworm-slim` base and deleted after measurement; repository left clean.
- **Publish timestamps (cutoff `2026-12-03T11:40:10Z` for 72h soak):**
  - `opencode-ai` (legacy 1.x npm line): `latest` = `1.19.6`, maintainer `thdxr <d@ironbay.co>`.
  - `@opencode/cli` (official 2.x npm line): same maintainer `thdxr <d@ironbay.co>`, SLSA v1 provenance workflow `anomalyco/opencode/.github/workflows/release.yml`.
    - `2.4.3`: npm `2026-11-29T19:34:46.275Z` / GitHub `2026-11-29T19:38:33Z` (`>= 72h`).
    - `2.4.4`: npm `2026-12-03T00:36:04.233Z` / GitHub `2026-12-03T00:37:51Z` (`83.1h` at spike, `91.9h` at proposal — `>= 72h`).
    - `2.4.5`: npm `2026-12-04T23:52:25.985Z` / GitHub `2026-12-04T23:55:08Z` (`< 72h`; clears `2026-12-07T23:52:26Z`).
- **Distribution & packaging comparison:**
  - All 6 Linux `@opencode/cli-linux-*@2.4.4` npm packages omit `libc` (`libc: None`, unlike `1.19.5` where `-musl` had `libc: ["musl"]`). As a result, `npm install --global --omit=dev @opencode/cli@2.4.4` unpacked **494 MB** on `arm64` (glibc + musl) and would unpack **~1.0 GB** on `x64` (x64 + baseline + two musl packages). Its `postinstall.mjs` performs only local `optionalDependencies` version check + `fs.linkSync` (with npm fallback), and creates both `opencode` and `opencode2` pointing to `bin/opencode.exe`.
  - GitHub Release `v2.4.4` publishes standalone tarballs plus `SHA256SUMS`:
    - `opencode-linux-arm64.tar.gz` (129,267,632 B): `dabc62db332545a43a8fa176fefd99294527ddf44d882772a6a9b527430a2e9a`
    - `opencode-linux-x64.tar.gz` (131,047,963 B): `c70a43cb2fbbf9724aaba2c7fa47124f5af434f382083fab01508e08ed51c93c` (identical to `opencode-linux-x64-baseline.tar.gz`).
    - Extracted `arm64` binary SHA-256 (`e723c791a60d354708fffa446f2201548f0841fb62687dc30662bfdda44e761a`, 261,082,104 B) is byte-for-byte identical between GitHub Release and npm `@opencode/cli-linux-arm64@2.4.4`. `ldd` requires only `libc.so.6`, `libpthread.so.0`, `libdl.so.2`, and `libm.so.6` (compatible with Bookworm glibc 2.36).
- **Runtime behavior under exact `network/guard_seccomp.h` BPF filter (`socket(AF_UNIX)` -> `EPERM`, `--network=none`, `--read-only`, `--cap-drop=all`, `no-new-privileges`):**
  - `opencode --version` prints `opencode v2.4.4` and writes only `/hull-home/.local/share/opencode/log/opencode.log`.
  - Default mode spawns detached `/usr/local/bin/opencode serve --service` (~278 MB RSS) on TCP loopback `127.0.0.1:49374` (`0xC0DE`, allowed by seccomp) and writes `pid`/`url`/`password` to `/hull-home/.config/opencode/service.json` and `/hull-home/.local/state/opencode/service.json`. Subsequent invocations attach to the first daemon and inherit its environment.
  - `--standalone` runs a private in-process server, writes zero `service.json` files, leaves no daemon running, and honors each invocation's environment. `--standalone` is accepted by default TUI, `--version`, `--help`, `run`, `models`, `auth`, `debug config`, `debug agents`, and `api`, and rejected (`Unrecognized flag`) on `debug paths` and `service status`.
  - `opencode debug paths` reports all state under the existing 4 XDG directories plus `/tmp/opencode`. `opencode.db` holds 69 migrations / 27 tables (including `session_v2`). Tool execution extracts bundled `opencode-pty` (`0.6.0-7a0f3fa51d79d068`) offline into `/hull-home/.cache/opencode/bin/opencode-pty/...`.
  - OpenTUI renders and exits cleanly (`rc=0`, outputs `'Ask anything'` and `'commands'`) in a PTY under seccomp with `exec` `/tmp`, and crashes (`rc=1`) with `noexec` `/tmp`. Bun extracts `.bun-0-*.so`/`.node` into `/tmp`.
- **Static binary scan & provider measurements (loopback 403 logging proxy, `--standalone`):**
  - All 15 `HULL_SLATE_PROVIDER` env vars remain present and active (`google`: 19, `amazon-bedrock`: 167, `azure`: 82 models).
  - Five v1 variables have **0 occurrences**: `OPENCODE_PERMISSION`, `OPENCODE_SERVER_USERNAME`, `OPENCODE_DISABLE_DEFAULT_PLUGINS`, `OPENCODE_DISABLE_LSP_DOWNLOAD`, `OPENCODE_DISABLE_SHARE`.
  - Active disable switches: `OPENCODE_DISABLE_AUTOUPDATE` (2 refs), `OPENCODE_DISABLE_MODELS_FETCH` (2 refs), `OPENCODE_DISABLE_FREE_MODELS` (3 refs). New CLI config env var: `OPENCODE_CLI_CONFIG_CONTENT` (3 refs).
  - `api.opencode.ai` has **0 occurrences** in the binary.
  - Dummy-key provider runs (with `OPENCODE_DISABLE_AUTOUPDATE=1`, `OPENCODE_DISABLE_MODELS_FETCH=1`):
    - `anthropic-api` (`anthropic/claude-fable-5`, 17 models): `api.anthropic.com:443` only.
    - `openai-api` (`openai/chat-latest`, 73 models): `api.openai.com:443` only.
    - `openrouter-api` (`openrouter/~anthropic/claude-fable-latest`, 339 models): `openrouter.ai:443` only.
    - `opencode-zen` (`opencode/gpt-5`, 82 models): `opencode.ai:443` only.
  - `models --standalone`: `models.opencode.ai:443` when controls unset; `[]` when set (10 free models); `0` models with `OPENCODE_DISABLE_FREE_MODELS=1`.
  - Synthetic OpenAI-compatible `run --standalone`: `[]` (no `registry.npmjs.org` request; `1.19.5` emitted one). Tool list: `edit`, `glob`, `grep`, `question`, `read`, `shell` (renamed from `bash`), `skill`, `subagent`, `webfetch`, `websearch`, `write`, `execute`. Both v1 `provider` and v2 `providers` (`package: "aisdk:@ai-sdk/openai-compatible"`, `settings: {...}`) config schemas work.
- **Permissions / YOLO truth table (live `shell` execution against `/workspace/opencode.json`):**
  - `ask` rule: none -> blocked; `OPENCODE_PERMISSION='{"*":"allow"}'` -> blocked; `--auto` -> allowed; `OPENCODE_CONFIG_CONTENT='{"permissions":[{"action":"*","resource":"*","effect":"allow"}]}'` -> allowed.
  - `deny` rule: none -> blocked; `OPENCODE_PERMISSION='{"*":"allow"}'` -> blocked; `--auto` -> blocked; `OPENCODE_CONFIG_CONTENT` -> allowed.
  - Verified in `opencode debug agents --standalone`: `OPENCODE_CONFIG_CONTENT` appends `{"action":"*","resource":"*","effect":"allow"}` after user rules (only OpenCode's built-in `browser` and `skill:browser` `deny` rules follow). `opencode debug config` now lists config sources only.

## Goals / Non-Goals

**Goals:**
- Pin OpenCode `2.4.4` via verified official GitHub Release archives (`amd64`/`arm64`) with explicit SHA-256 verification and `build-ca` support, plus OpenSpec `2.3.0` via npm.
- Preserve single-session container isolation by injecting `--standalone` for server-backed invocations without modifying shared `launcher/core.sh`.
- Preserve `HULL_SLATE_YOLO` full override semantics (including `deny` rules) on every subcommand without relying on the removed `OPENCODE_PERMISSION`.
- Keep `agent/launcher.sh`, tests, and specs strictly aligned to OpenCode `2.4.4`'s real environment variables and tool names.

**Non-Goals:**
- Supporting OpenCode 1.x upgrades, rollback of v2 `opencode.db` to v1, or retaining removed v1 environment variables.
- Editing any file copied from `hull-core` (`launcher/`, `network/`, `setup/`, or shared test files).
- Changing `node:22-bookworm-slim` base digest or provider host allowlists.
- Changing `OPENCODE_DISABLE_FREE_MODELS` to a forced restricted setting (doing so would hide free models on `opencode-zen`).
- Fixing the preexisting `io.opencode` label prefix typo in `tests/test_runtime.py:576`.

## Decisions

### 1. Target version: OpenCode `2.4.4` + OpenSpec `2.3.0`
- **Choice:** Pin `OPENCODE_VERSION=2.4.4` and `OPENSPEC_VERSION=2.3.0`.
- **Rationale:** Matches the workspace 72-hour soak rule (`2.4.4` is 91.9h old at `2026-12-06T20:27Z`; `2.4.5` is 44.6h old and matures `2026-12-07T23:52Z`). Aligns OpenSpec CLI with the `2.3.0` workspace skills and sibling wrappers.
- **Alternative rejected:** Waiting for `2.4.5` (adds wait without blocking `2.x` migration; once `2.4.4` lands, bumping to `2.4.5` is a routine URL/SHA-256 pin bump).

### 2. Installation method: GitHub Release tarballs + `SHA256SUMS` (same pattern as `hull-cobalt`)
- **Choice:** Add `ARG`s in `Containerfile`:
  - `OPENCODE_VERSION=2.4.4`
  - `OPENCODE_URL_AMD64=https://github.com/anomalyco/opencode/releases/download/v2.4.4/opencode-linux-x64.tar.gz`
  - `OPENCODE_SHA256_AMD64=c70a43cb2fbbf9724aaba2c7fa47124f5af434f382083fab01508e08ed51c93c`
  - `OPENCODE_URL_ARM64=https://github.com/anomalyco/opencode/releases/download/v2.4.4/opencode-linux-arm64.tar.gz`
  - `OPENCODE_SHA256_ARM64=dabc62db332545a43a8fa176fefd99294527ddf44d882772a6a9b527430a2e9a`
  Install in a separate `RUN --mount=type=secret,id=build-ca,required=false` step using `/etc/ssl/certs/ca-certificates.crt` plus optional `/run/secrets/build-ca` copied to `/tmp/opencode-install/ca.pem`, `curl --fail --show-error --silent --location --cacert ...`, `sha256sum --check --strict -`, `tar -xzf ... opencode`, `install -m 0755 ... /usr/local/bin/opencode`, removing `/tmp/opencode-install`, and verifying `test "$(opencode --version)" = "opencode v${OPENCODE_VERSION}"`.
- **Rationale:** Saves ~245 MB (`arm64`) / ~780 MB (`x64`) of download and image bloat compared with `@opencode/cli` npm (`libc: None` bug), executes zero npm `postinstall` scripts, provides deterministic SHA-256 verification inside the recipe, keeps `/usr/local/bin/opencode` as a single ELF binary (no `opencode2` / `bin/opencode.exe`), and works on both AVX2 and baseline `x64` CPUs (`SHA256` identical).
- **Alternatives rejected:**
  - `npm install -g @opencode/cli@2.4.4`: downloads 2×/4× binaries (~250–520 MB compressed) because of missing `libc` metadata, even if unused directories were later deleted.
  - `COPY --from=ghcr.io/anomalyco/opencode@sha256:...`: pulls an external third-party container image prohibited by `runtime-image` single-`FROM` conventions.
  - `curl https://opencode.ai/v2/install | bash`: unpinned, unreproducible remote script installing into `$HOME/.opencode/bin`.

### 3. Daemon isolation: `--standalone` via `agent_command_args()`
- **Choice:** Implement `agent_command_args()` in `agent/launcher.sh` (called by `launcher/core.sh:1227` for non-shell, non-probe sessions). Scan the shared `args` array:
  - If any argument before `--` is `--standalone`, `--server`, or `--server=*`, emit no extra args.
  - Skip known leading global flags (value-taking: `--log-level`, `--completions`, `--prompt`, `--session`, `-s`; boolean: `--help`, `-h`, `--version`, `-v`, `--wizard`, `--print-logs`, `--auto`, `--continue`, `-c`) to identify the first positional subcommand (and second token when the first is `debug`).
  - Omit `--standalone` for local-only subcommands that reject it: `service`, `upgrade`, `update`, `uninstall`, `serve`, and `debug paths` (re-verify exact subcommand acceptance matrix during implementation on the built image).
  - Otherwise set `agent_mode_args=(--standalone)`.
- **Rationale:** Prevents concurrent `hull-slate` containers (or a host OpenCode daemon) from racing on `~/.config/opencode/service.json` and `~/.local/state/opencode/service.json`, prevents a background 278 MB `opencode serve --service` from lingering inside a session container, and mirrors `hull-jade`'s `agent_command_args()` pattern (`--no-daemon`) with zero `launcher/core.sh` changes. Applies across all network modes (`offline`, `mirror`, `provider`, `unrestricted`), because `service.json` sharing happens in every mode with shared state.
- **Alternative rejected:** Leaving the default background daemon enabled (causes `service.json` password/PID collisions across concurrent containers sharing host XDG directories).

### 4. `HULL_SLATE_YOLO` implementation: `OPENCODE_CONFIG_CONTENT`
- **Choice:** Set `agent_bypass_env=('OPENCODE_CONFIG_CONTENT={"permissions":[{"action":"*","resource":"*","effect":"allow"}]}')` in `agent_approval_bypass()`, and in `agent_validate()` reject enabling `HULL_SLATE_YOLO` (outside shell mode) when a nonempty host `OPENCODE_CONFIG_CONTENT` is set.
- **Rationale:** `OPENCODE_PERMISSION` does not exist in `2.4.4`. `OPENCODE_CONFIG_CONTENT` preserves the exact `container-launcher` spec contract (overrides both `ask` and `deny` rules in `opencode.json`), preserves sibling config keys (such as `providers`), works on every subcommand without argument-parser errors, and avoids JSON merging in Bash by refusing conflicting host `OPENCODE_CONFIG_CONTENT` (identical to the previous `OPENCODE_PERMISSION` refusal rule).
- **Alternative rejected:** Injecting `--auto` (does not override `deny` rules and returns `Unrecognized flag` on `models`/`debug`).

### 5. Clean v2-only environment surface
- **Choice:**
  - `AGENT_RESTRICTED_ENV=(OPENCODE_DISABLE_AUTOUPDATE=1 OPENCODE_DISABLE_MODELS_FETCH=1)`
  - Native allowlist (all modes): `OPENCODE_CONFIG`, `OPENCODE_CONFIG_DIR`, `OPENCODE_CONFIG_CONTENT`, `OPENCODE_CLI_CONFIG_CONTENT`, `OPENCODE_SERVER_PASSWORD`.
  - Unrestricted additions: `OPENCODE_DISABLE_AUTOUPDATE`, `OPENCODE_DISABLE_MODELS_FETCH`, `OPENCODE_DISABLE_FREE_MODELS`, plus the selected `HULL_SLATE_PROVIDER` variable set (unchanged).
  - Drop: `OPENCODE_PERMISSION`, `OPENCODE_SERVER_USERNAME`, `OPENCODE_DISABLE_DEFAULT_PLUGINS`, `OPENCODE_DISABLE_LSP_DOWNLOAD`, `OPENCODE_DISABLE_SHARE`.
- **Rationale:** All five dropped variables have zero occurrences in `2.4.4`, and `hull-slate` has no public 1.x users to maintain backwards compatibility for. `OPENCODE_CLI_CONFIG_CONTENT` matches v2's `cli.json` client config, and `OPENCODE_DISABLE_FREE_MODELS` allows operators to hide rotating free models when desired without blocking `opencode-zen` free tiers by default. `OPENCODE_PASSWORD` can still be passed via `HULL_SLATE_ENV_VARS` if ever needed.

### 6. `native.exec_tmp` & `.cache/opencode`
- **Choice:** Keep `native.exec_tmp: true` (`AGENT_EXEC_TMP=1`) and keep the four existing XDG directories (`.config/opencode`, `.local/share/opencode`, `.cache/opencode`, `.local/state/opencode`).
- **Rationale:** OpenTUI still extracts `.bun-0-*.so`/`.node` into `/tmp` and crashes under `noexec`. Note that `shell` tool runs extract `opencode-pty` into `~/.cache/opencode/bin/opencode-pty/...`; verify behavior under `HULL_SLATE_READONLY_STATE=1` during runtime tests and document if read-only state requires a pre-warmed cache for tool execution.

### 7. Test & pin-checker adaptation
- `tests/test_image_pins.py`: Follow `hull-cobalt`'s pattern — validate `OPENCODE_VERSION`, `OPENCODE_URL_AMD64`/`ARM64` (exact version HTTPS GitHub release URLs, no `latest`), `OPENCODE_SHA256_AMD64`/`ARM64` (64 lowercase hex), strict `sha256sum --check --strict`, optional `build-ca` secret appended to the temporary curl CA bundle and removed in the same `RUN` step, no unpinned `opencode.ai/v2/install` pipe, and exact `@fission-ai/openspec` npm pin (`2.3.0`).
- `tests/network_tls_fixture.py`: Switch synthetic tool call detection/invocation from `'bash'` to `'shell'`.
- `tests/test_network_runtime.py`: Update synthetic `OPENCODE_CONFIG_CONTENT` to native v2 `providers` schema (`package: "aisdk:@ai-sdk/openai-compatible"`, `settings: {...}`), pass `--standalone` when invoking `opencode run` inside `--hull-shell`, assert `opencode v2.4.4`, verify the 2 protected `OPENCODE_DISABLE_*` vars, and expect prepended `--standalone` in invocation-forwarding tests.
- `tests/test_runtime.py`: Assert `opencode v2.4.4`, replace `debug config` permission assertion with `debug agents --standalone` inspecting `build`'s `permissions` array (confirming `{"action":"*","resource":"*","effect":"allow"}` follows user `ask`/`deny` rules).
- `tests/test_wrapper.py`, `tests/image-smoke.sh`, `tests/test_setup_runtime.py`: Align constants (`BYPASS`, `NATIVE`, `SWITCHES`, `RESTRICTED`, `--standalone` arg injection and local-only exclusions, `opencode v2.4.4`, `openspec 2.3.0`).

## Risks / Trade-offs

- **[An undocumented subcommand rejects `--standalone`]** → During implementation, probe every top-level OpenCode subcommand and `debug` subcommand against the built `2.4.4` image to confirm the exact exclusion list before finalizing `agent_command_args()`.
- **[`opencode-pty` extraction under `HULL_SLATE_READONLY_STATE=1`]** → If the host `.cache/opencode` has not yet cached `opencode-pty`, `shell` tool calls in read-only state may fail; test and record behavior in `docs/validation.md` and `agent/readme-notes.md`.
- **[Upstream changes `x64` vs `x64-baseline` in a future `2.4.x` release]** → Record in the maintenance notes to compare both hashes in `SHA256SUMS` on future bumps; add a baseline selector only if they diverge.
- **[Nested `aarch64` session engine test limits]** → Preexisting architecture/nested-engine constraints (`fake_podman` advertising `amd64`, nested `bwrap` `EPERM`, `test_setup_runtime` rootless check, `test_guard` `AF_VSOCK`/x86_64 fixture) match baseline across sibling `hull-*` repos and will be classified against baseline and recorded as pending host follow-up in `docs/validation.md`.
- **[GitHub Release tarball download relies on `github.com` / `objects.githubusercontent.com` during `--hull-build`]** → Both use HTTPS verified against system CA roots plus the optional `build-ca` secret, matching `hull-cobalt`'s maintenance-mode build model.
- **[Pre-release developer state from `1.x`]** → Local pre-release checkouts that previously ran `1.19.5` can clear or isolate `~/.local/share/opencode` and `~/.config/opencode` via `HULL_SLATE_STATE_DIR` before testing `2.4.4`.

## Migration Plan

1. Apply the change, build `localhost/hull-slate:latest` with `HULL_SLATE_MAINTENANCE=1`, run credential-free, real-engine, logging-proxy, OpenTUI PTY, and static checks.
2. Operator performs a local smoke test (using fresh/isolated `HULL_SLATE_STATE_DIR` or cleared pre-release state) and runs `./hull-slate.sh --hull-setup` (Windows: `.\hull-slate.ps1 --hull-install`) on target hosts.
3. Sync delta specs and archive `migrate-opencode-2-4-4`.
4. Future bump to `2.4.5` (after `2026-12-07T23:52Z`) can follow as a small routine pin update once `2.4.4` is merged.
