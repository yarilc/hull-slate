# Network policy contract

## Remote inference and data confidentiality

Remote inference sends prompts and selected context, which may include workspace data,
to the chosen provider. Hull limits provider connections to the hosts in the selected
profile. The request content and the provider account used within the end-to-end TLS
connection are outside that filter's scope.

Offline and mirror modes cannot reach a hosted model. Keeping inference inputs on
the machine requires a compatible harness and a locally available model.

Status: ported by the `add-network-egress` and `add-container-setup` changes.
- Restricted modes, guided setup and the managed launcher are implemented and verified with synthetic and real rootless runtime suites; setup is described in [docs/setup.md](setup.md).
- The authenticated provider checks are operator-run and recorded separately in [the validation record](validation.md).

The durable contract is [network-egress](../openspec/specs/network-egress/spec.md),
with [host-ca-trust](../openspec/specs/host-ca-trust/spec.md) and the session,
isolation, session container engine, launcher and image specifications in
`openspec/specs/`.

## Reference and intentional differences

The shared components are copied unchanged from `hull-core` at tag
`hull-ref-59` (commit `26137fb38e8e99de41dfb42f42dbd65601340ac6`):

- `launcher/` (the shared launcher core, macOS and Windows entry helpers, and session engine recipe);
- `network/` (except the build output `network/bin/`);
- `setup/` (including `setup/engine.py`, `setup/toolchains.py` and `setup/mirrors.py`);
- the shared tests listed in that tag's `tests/test_alignment.py`.

`hull-ref-5` is `hull-ref-2` plus three shared-test fixes that this port
found:
- the guarded production test mounts a writable profile home (`hull-ref-3`),
  because OpenCode writes there even for `--version`;
- the setup test supports API-key-only profiles (`hull-ref-4`);
- the setup test supports a nested configuration home such as
  `.config/opencode` (`hull-ref-5`).

`tests/test_reference_copy.py` holds the SHA-256 of every copied file. It fails
on a changed, missing or extra file; the unchanged `tests/test_alignment.py`
fails on a profile identifier (`opencode`, `anthropic`, `openai`,
`openrouter`) in a shared file and checks the wrapper against the profile. A defect in a shared
file is fixed in `hull-core` first and then copied; this repository
never carries a fork. [network/README.md](../network/README.md) is part of the
copy and describes the shared mechanism in agent-neutral terms.

Intentional differences are limited to per-agent files:

| File | OpenCode value or behavior |
| --- | --- |
| `agent/profile.json` | Identity: `hull-slate`, prefix `HULL_SLATE`, labels `io.hull-slate.*`. Images: `localhost/hull-slate` (engine image derived as `localhost/hull-slate-engine`), `localhost/hull-slate-egress`, `localhost/hull-slate-guard-toolchain`. Runtime: home `/hull-home`, command `opencode`. State: configuration `.config/opencode` with override `HULL_SLATE_CONFIG_DIR`, plus shared `.local/share/opencode`, `.cache/opencode` and `.local/state/opencode`. Approval: `HULL_SLATE_YOLO`. Executable temporary storage (`native.exec_tmp`). Four API-key methods, offered in basic setup |
| `agent/policies/default.json` | `anthropic-api`, `openai-api`, `openrouter-api` and `opencode-zen`, revision `opencode-2026-11-10-v1` |
| `hull-slate.sh`, `hull-slate.ps1` | Thin macOS, Linux and Windows dispatch entries with the same bytes as the reference |
| `agent/launcher.sh` | OpenCode's data for the shared core: `AGENT_EXEC=/usr/local/bin/opencode`, executable temporary storage, one credential per policy profile, the fixed XDG bases, protected `OPENCODE_DISABLE_*=1` values in restricted sessions; hooks for `HULL_SLATE_PROVIDER`, the native variables, the read-only integrations, the YOLO permission and the help |
| `Containerfile`, `.containerignore` | OpenCode image; copies `network/relay.py`, `network/mux.py` and `network/revisions.py` |
| `tests/test_wrapper.py`, `test_setup_wrapper.py`, `test_setup_runtime.py`, `test_runtime.py`, `image-smoke.sh`, `test_network_runtime.py`, `network_tls_fixture.py`, `run-runtime.sh`, `test_image_pins.py`, `test_reference_copy.py` | OpenCode names, synthetic OpenAI-compatible Chat Completions fixture, provider host inventories |

## Modes

| Mode | Agent access | Session container engine |
| --- | --- | --- |
| unset or empty | `provider`; without the provider settings the launch stops with setup guidance before engine calls and state creation | As `provider` when configured; host delegation (`HULL_SLATE_PODMAN=1`) rejected |
| `offline` | Own loopback, pipes and connected socket pairs only | Private rootless engine when library holds images, sharing offline network namespace; host delegation rejected |
| `mirror` | As offline, plus one preconnected channel (`MUX_PROTOCOL=2`) to the read-only dependency mirror (`http://127.0.0.1:18081/mirror/`); no provider CONNECT | Private rootless engine when library holds images, sharing mirror network boundary; host delegation rejected |
| `provider` | As offline, plus one preconnected channel (`MUX_PROTOCOL=2`) to the exact-destination CONNECT proxy and active read-only dependency mirrors | Private rootless engine when library holds images, sharing provider network boundary; host delegation rejected |
| `unrestricted` (explicit only) | Ordinary runtime networking | Private rootless engine when library holds images, sharing session network; host delegation (`HULL_SLATE_PODMAN=1`) rejected |

Unknown modes fail before image operations. Restricted failures never retry
with unrestricted networking. None of the following can broaden the outer
policy:
- workspace and application settings, including `opencode.json` and `OPENCODE_CONFIG*`;
- plugins and permission settings;
- YOLO and shell mode.

Restricted agents have no direct route, external resolver, UDP/QUIC,
host/LAN/metadata access or proxy administration access. Every agent
container, in every mode, drops all capabilities, enables no-new-privileges
and has verified memory, CPU and process budgets.

The relay sets `NO_PROXY=localhost,127.0.0.1,::1`. OpenTUI and `opencode run
--attach` reach the local OpenCode server over loopback without the relay;
with an empty `NO_PROXY` that connection fails. Named Unix sockets and host
services are unavailable. The OpenCode 1.19.5 TUI starts and renders under
these constraints. The image provides `bwrap` as a general tool.

Restricted launches follow the Claude wrapper order:
1. arguments;
2. mode and legacy delegation refusal;
3. budgets and lifetime;
4. engine verification;
5. restricted platform queries;
6. state;
7. CA;
8. `network/session.py prepare`;
9. image operations under the maintenance gate;
10. the immutable image ID;
11. `network/qualify.py check`;
12. `session.py start` and `agent-args`;
13. owned create and start;
14. `session.py stop` within the remaining shutdown budget.

## Provider profiles

| Profile | Destinations | Credential | Status |
| --- | --- | --- | --- |
| `anthropic-api` | `api.anthropic.com:443` | `ANTHROPIC_API_KEY` | Measured on 1.19.5 with a dummy key |
| `openai-api` | `api.openai.com:443` | `OPENAI_API_KEY` | Measured on 1.19.5 with a dummy key |
| `openrouter-api` | `openrouter.ai:443` | `OPENROUTER_API_KEY` | Measured on 1.19.5 with a dummy key |
| `opencode-zen` | `opencode.ai:443` (Zen `https://opencode.ai/zen/v1`) | `OPENCODE_API_KEY` | Measured on 1.19.5 with a dummy key |

In provider mode the profile selects the only forwarded credential.
`HULL_SLATE_PROVIDER` must be unset, `none` or the matching provider,
and `OPENAI_BASE_URL` is never forwarded. Offline and mirror sessions forward no provider
variable. A key stored by `opencode auth login` also works, because the profile
restricts hosts, not credential sources. Cloud providers, custom `baseURL`
values, other gateways, local model servers and OAuth or browser-callback logins
have no profile and are unsupported in restricted modes.

## Dependency mirror

`mirror` and `provider` sessions can read operator-approved dependency
repositories (RPM/DNF, Maven, PyPI, npm, Cargo, Go) through a confined loopback
HTTP endpoint (`http://127.0.0.1:18081/mirror/`) multiplexed over the session's
sole preconnected channel (`MUX_PROTOCOL=2`, guard revision
`abi3-seccomp-mux-v2`) to the trusted egress proxy, which connects over verified
HTTPS to each approved upstream. Only bodyless `GET` and `HEAD` requests on
approved protocol routes are permitted; client credentials are stripped, cache
reuse is bounded, and nested containers reach the loopback mirror only with
`--network=host` (never `--network=none`). `offline` sessions never activate
mirror profiles even when `.hull-mirrors.json` or default toolchains name
them. Manage profiles on the host with `--hull-mirror` (see
[docs/setup.md](setup.md#dependency-mirror-profiles)).

Go mirroring keeps checksum verification enabled. An upstream can declare a
separate verified HTTPS checksum database origin under `sumdb`. When it does,
the mirror answers the Go support probe locally and forwards only approved
checksum routes. On strict path-segment ancestors, the local HTTP `404`
response applies to discovery probes alone. Module downloads and checksum
lookups still require an approved module prefix. Unknown workspace selections
warn. Missing profiles suggested only by default toolchains are omitted silently.

Restricted sessions set `OPENCODE_DISABLE_AUTOUPDATE`, `..._DEFAULT_PLUGINS`,
`..._LSP_DOWNLOAD`, `..._MODELS_FETCH` and `..._SHARE` to `1` after
forwarding and after the toolchain variables. A toolchain cannot set any
`OPENCODE_` or provider variable: the launcher leaves it out with a warning.
In 1.19.5, `OPENCODE_DISABLE_MODELS_FETCH` suppresses requests to
`models.opencode.ai` and leaves the bundled catalog available.
`OPENCODE_DISABLE_AUTOUPDATE` suppresses the startup update check even with
`autoupdate: true`. Starting with 1.19.0, installation of updates requires
an explicit action.
`OPENCODE_DISABLE_DEFAULT_PLUGINS` skips built-in plugins and
`OPENCODE_DISABLE_LSP_DOWNLOAD` blocks automatic LSP downloads.

Session sharing was discontinued in 1.19.1. The wrapper still sets
`OPENCODE_DISABLE_SHARE` for older releases. A background configuration
dependency install and explicit `opencode upgrade` still contact
`registry.npmjs.org`. The proxy denies both requests.

## Limits

- The proxy binds the initial and retried TLS ClientHello server name
  (`tls-clienthello-sni-v2`) to the CONNECT host; TLS 1.2 renegotiation is
  encrypted and not inspected.
- It does not prove exclusive communication with the operator's provider
  account: the HTTP `Host`, shared-service routing and provider-side forwarding
  stay opaque. `opencode.ai` also serves other OpenCode web content.
- Mirror request visibility: in `mirror` and `provider` sessions, clients use
  HTTP on the confined loopback mirror (`127.0.0.1:18081`) while the trusted
  mirror connects over verified HTTPS to approved upstreams; those upstreams
  can observe allowed request paths and timing. Only `offline` removes all
  external channels.
- Provider-hosted tools such as web search run outside the local boundary.
- LSP servers are not preinstalled and cannot be downloaded in restricted
  modes; plugins named in configuration cannot be installed from npm.
- Image pulls and build `RUN` steps happen outside runtime filtering and need
  separate maintenance authorization.
- Qualification reports are local (`locally-qualified`); the release
  acceptance inventory is empty.

## Five-wrapper parity

The same OpenCode row appears in `hull-core`, `hull-amber`, `hull-jade`, `hull-cobalt` and `hull-quartz`.

| Wrapper | Contract adoption | Implementation | Real enforcement | Auth compatibility |
| --- | --- | --- | --- | --- |
| Hull core (reference) | Reference (`hull-ref-2`, shared launcher core) | Guard, qualification, read-only dependency mirror (`mirror` mode) and guided setup integrated; session container engine for image toolchains, with systemd in nested containers, host Podman delegation removed; Windows entry on a Podman machine (WSL provider) with installer, offline, mirror and unrestricted modes; no provider mode (no authentication method); provider mechanics and the shared provider lifecycle covered by the fixture profile, with provider sessions through the fixture agent's own launcher and gate. macOS entry for rootless Podman Machine on Apple Silicon with a native aarch64 guard; bundled toolchain and mirror catalogs removed in favor of standalone toolchain repositories; templated concise README and six focused user guides rendered from `docs/templates/` Agent profiles can opt into choosing the provider during basic setup. | WSL ABI 3: all runner modes passed (2026-11-22); `sandbox-ref-29` to `sandbox-ref-31` runner modes in a nested `cgroupfs` engine passed except the recorded budget and explicit-limit tests, `sandbox-ref-32` and `sandbox-ref-33` modes from a session passed except the nested-engine cases, `sandbox-ref-34` all modes from a session passed except the nested-engine cases and the tests that need cgroup limits, and its engine case passed on the machine's engine (2026-11-24), `sandbox-ref-35` all modes passed natively, the terminal tests included (2026-11-25), `sandbox-ref-36` the unit discovery, default, network, qualification, setup and setup runtime modes passed natively, the terminal tests included, and the engine started without a capability error (2026-11-26), `sandbox-ref-37` working-session unit discovery, host unit suites and Python 3.9.25 host-module sweep passed with runner modes unavailable in the session (2026-11-29, native WSL follow-up pending), `sandbox-ref-38` working-session unit discovery, host unit suites and Python 3.9.25 19-module sweep passed with runner modes unavailable in the session (2026-11-30, native WSL follow-up pending); Podman machine on Windows: validation script passed on both PowerShell editions (2026-11-21) and on 5.1 with the session engine (2026-11-24), nested systemd: runtime and qualification modes passed on the machine's engine (2026-11-26), `sandbox-ref-37` pre-fix (`3d6f264`) mirror setup/verify/live/nested-systemd/DNF/offline checks and PowerShell 7 validation script passed (2026-11-28, PowerShell 5.1 follow-up pending), `sandbox-ref-38` (`c140b41`) `--container-install` refresh in `mirror` mode, `go-public` (`sumdb` `https://sum.golang.org/`, narrow `module_prefixes`) `--container-mirror add`/`verify`, live `go get github.com/google/uuid` (`v1.6.0`) with `GOSUMDB=sum.golang.org` intact and unapproved `go get github.com/pkg/errors` (`403 Forbidden`) passed (2026-11-30, `tools/mirror-validate.ps1` on PowerShell 5.1 and 7 follow-up pending); native Linux (Rocky 9, Podman 5.8.0, `systemd` with `memory` and `pids`, no IPv6): `sandbox-ref-34` engine budgets and offline engine sessions verified, `sandbox-ref-35` every mode passed with the guarded terminal tests unavailable, and a terminal attached in an interactive session (2026-11-25), `sandbox-ref-36` the same modes as on WSL passed with the guarded terminal tests unavailable, and an unrestricted session started its engine without a capability error (2026-11-26), `sandbox-ref-37` pre-fix (`3d6f264`) mirror setup/live/nested-systemd/DNF/offline checks, `--qualification`, `--network`, `--setup-runtime`, `--guard`, default runtime, `shellcheck.sh` and `powershell.sh` passed and post-tag (`be37568`) `shellcheck.sh`, `powershell.sh` and `mirror-validate.sh` (`22/0/0`) passed (2026-11-29 to 2026-11-30, `sandbox-ref-38` runner and validator rerun pending). For `sandbox-ref-39`, working-session launcher, setup, network and toolchain suites passed. For `sandbox-ref-41`, working-session qualification, session, launcher, setup and alignment suites passed with SELinux disabled, and on Apple Silicon with SELinux `Enforcing` offline setup passed peer readiness and the TCP/UDP controls but failed the Unix positive controls (2026-12-01). For `sandbox-ref-42`, working-session qualification, session, launcher, setup and alignment suites and a real Podman Unix fixture smoke passed with SELinux disabled, and on Apple Silicon with SELinux `Enforcing` offline setup passed the Unix positive controls but the guarded probe failed on an x86_64 syscall number (2026-12-01). For `sandbox-ref-43`, working-session qualification, session, launcher, setup and alignment suites passed with SELinux disabled, and on Apple Silicon with SELinux `Enforcing` offline setup passed qualification but the smoke session crashed on a `map` denial for the installed guard (2026-12-01). For `sandbox-ref-44`, working-session qualification, session, launcher, setup, toolchain and alignment suites, ShellCheck and a real Podman smoke with staged `ro,Z` copies passed with SELinux disabled, and on Apple Silicon with SELinux `Enforcing` offline setup with labels, a session writing its configuration and an added `node24` toolchain passed, while the refusal after `restorecon -F` named the guest release path as its setup step (2026-12-01). For `sandbox-ref-45`, working-session launcher, wrapper, macOS launcher and alignment suites and ShellCheck passed, and on Apple Silicon with SELinux `Enforcing` the refusal after `restorecon -F` named the Mac setup step, while mirror setup failed on a proxy `read` denial in the unlabeled session directory (2026-12-01). For `sandbox-ref-46`, working-session launcher, wrapper, macOS launcher, qualification, setup, session, toolchain and alignment suites and ShellCheck passed, and on Apple Silicon with SELinux `Enforcing` mirror setup, an approved npm mirror read with `403` controls and a blocked direct request, and a session with an image toolchain and its container engine passed (2026-12-01). For `sandbox-ref-47`, working-session macOS launcher, setup, launcher, wrapper and alignment suites and ShellCheck passed, and on Apple Silicon with SELinux `Enforcing` the managed macOS command installation, session launch from a moved checkout, refusal of an unrelated command file, and `current` update passed (2026-12-01). For `sandbox-ref-48`, working-session toolchain, launcher, wrapper, setup, engine, session, qualification, macOS launcher, mirror, propagation, image-pin and alignment suites, Rocky 9 Python 3.9.25 checks and ShellCheck passed with SELinux disabled (2026-12-01). For `sandbox-ref-49`, working-session toolchain, mirror, launcher, wrapper, setup, validator, propagation, alignment and full Docgen Python 3.12 / host Python 3.11.2 (with real npm and Git) / Rocky 9 Python 3.9.25 suites and ShellCheck 0.11.0 passed with bundled catalogs removed (2026-12-02). For `sandbox-ref-50`, working-session `test_render_docs` (7/7), `test_propagate` + `test_adoption_run` (40/40), host `test_alignment`/`test_image_pins`/`test_agent_profile` (55 passed, 3 skipped), Docgen Python 3.12 suite (359 passed, 1 skipped), Rocky 9 Python 3.9.25 suite (228/228), and ShellCheck 0.11.0 passed with templated user docs rendered across reference and sibling previews (2026-12-02); `tools/powershell.sh`, native WSL/Linux runner modes, `tools/mirror-validate.{sh,ps1}`, Windows PowerShell 5.1/7 validation and Apple Silicon `libkrun` SELinux `Enforcing` follow-up are pending. For `sandbox-ref-52`, the working-session unit discovery, serially and through the new parallel runner, and the launcher, wrapper, setup and runner suites on Docgen Python 3.12 and Rocky 9 Python 3.9.25 passed with test code changes only, the serial launcher tests taking 374 s instead of 763 s (2026-12-02); native WSL/Linux `--wrapper` and `--setup` follow-up pending. For `sandbox-ref-53`, the working-session `--network` mode, with provider sessions through the fixture agent's launcher and gate and the shared lifecycle cases, passed except the `cgroupfs` budget and resource-exhaustion cases, and `--qualification` passed after the runtime installations gained `launcher/macos/guest.py` (2026-12-02); native WSL/Linux serial runs pending For `sandbox-ref-56`, operator smoke passed on Apple Silicon and Windows 11. For `sandbox-ref-57`, the Apple Silicon operator smoke passed with host CA import enabled, and all three new CA staging regression cases passed in the working session. For `sandbox-ref-58`, the Apple Silicon operator measured an engine limit of 2 CPUs, 4 GiB and 921 tasks. Native Linux and WSL release runs are pending. See [validation](https://github.com/yarilc/sandbox-container/blob/main/docs/validation.md#release-sandbox-ref-58-2026-12-05). For `sandbox-ref-59`, the full working-session unit discovery matched the previous tag on every common test method, and six new provider tests passed. Image-dependent runner modes are pending. See [validation](validation.md#release-sandbox-ref-59-2026-12-05). `hull-ref-1` (2026-12-05, the family rename): the unit suite matched `main` apart from two updated checklist expectations, and Python 3.9 compilation and the static checks passed in the working session. ShellCheck, PowerShell and every runner mode were unavailable there and are pending on WSL and the native Linux host. See the [validation record](https://github.com/yarilc/hull-core/blob/main/docs/validation.md#release-hull-ref-1-2026-12-05). | Not applicable |
| Claude | Adopted `hull-ref-1`: shared launcher core | Shared launcher core, mandatory bootstrap, multiplexed proxy (v2), read-only dependency mirror (`mirror` mode and `/mirror/` in `provider` mode) and guided setup integrated; session container engine for image toolchains, with systemd in nested containers, host Podman delegation removed; Windows entry on a Podman machine (WSL provider) with installer and every network mode | WSL ABI 3: all runner modes passed on `sandbox-ref-28` (2026-11-22); `sandbox-ref-34` modes from a Claude session with its engine passed except the nested-engine cases and the tests that need cgroup limits, and the engine and setup runtime cases passed on the machine's engine (2026-11-25), `sandbox-ref-35` unit discovery, guard, network, feasibility and setup runtime modes passed natively, the terminal tests included, with the interrupted-creation case passing alone after timeouts in the full network run (2026-11-25), and `sandbox-ref-36` unit tests of the changed files, setup, setup runtime, qualification and wrapper modes and the engine cases of the runtime and network suites passed natively, the other modes not rerun (2026-11-26); Podman machine on Windows: setup, account login, a Claude session and the validation script on both PowerShell editions passed (2026-11-22), the validation script on 5.1 with the session engine (2026-11-24), and `sandbox-ref-37` (`ec80d88`) targeted PowerShell 7 validation passed including `tools/mirror-validate.ps1` (`24/0/1` with `provider` + `/mirror/` coexistence and nested Rocky 9/AL2023 DNF `gpgcheck=1`) and Claude CONNECT+`/mirror/` and `mirror` env isolation checks (2026-11-30); native Linux (Rocky 9, Podman 5.8.0, `systemd` with `memory` and `pids`, no IPv6): `sandbox-ref-35` unit discovery, guard, network, feasibility and setup runtime modes passed with the guarded terminal tests unavailable, and a terminal attached in an interactive session (2026-11-25); `sandbox-ref-37` working-session suites passed (2026-11-29); `sandbox-ref-38` shared manifest, alignment, build-context checks, host unit suites, full Python 3.12 unit discovery and Python 3.9.25 14-module sweep passed in the working session (2026-11-30), production WSL/Rocky 9 and Windows checks scheduled after closure; `sandbox-ref-54` adoption from a Claude session (2026-12-03): `--wrapper`, `--qualification`, the default mode and `--network` (with Claude Code 2.1.325 against the synthetic Messages API) passed, load failures passing alone; the engine-image cases and setup with the engine qualification unavailable there (no nested engine). For `sandbox-ref-57`, 48 host checks and simulated account and API qualification identities passed. The operator macOS smoke passed. The working-session qualification runner was unavailable because the runtime image was absent. See the [adoption record](validation.md#adoption-of-sandbox-ref-57-2026-12-04). For `sandbox-ref-58`, 47 manifest, alignment and profile tests passed. 11 setup tests passed. The native-architecture synthetic wrapper results matched main. Live runner modes were unavailable in this session. The operator confirmed successful testing. See [validation](https://github.com/yarilc/claude-container/blob/main/docs/validation.md#adoption-of-sandbox-ref-58-2026-12-05). For `hull-ref-1` (2026-12-05, renamed to `hull-amber`), the shared manifest, alignment and profile checks passed and the per-wrapper synthetic suites matched `main` with only the two provider platform failures, also on Rocky Linux 9; live runtime checks were unavailable. See the [validation record](https://github.com/yarilc/hull-amber/blob/main/docs/validation.md#adoption-of-hull-ref-1-2026-12-05). | Account login, reuse and refresh passed; operator session with tool use passed (2026-11-11, `anthropic-account`); real-key API unavailable; Apple Silicon Mac mini (Podman Machine, aarch64 guard): account login and a chat with Opus 5.5 in provider mode passed (2026-12-03, `sandbox-ref-54`); native Rocky 9 (x86_64 guard): a provider session with the account method answered through the proxy (2026-12-03, `sandbox-ref-54`) |
| Codex | Adopted `hull-ref-1`: shared launcher core | Shared launcher core, guard, multiplexed proxy, qualification, read-only dependency mirror (`mirror` mode, `/mirror/` in provider mode) and guided setup integrated; session container engine for image toolchains, with systemd in nested containers, host Podman delegation removed; Windows entry on a Podman machine (WSL provider) with installer and every network mode | WSL ABI 3: all runner modes passed on `sandbox-ref-28` (2026-11-22), and on `sandbox-ref-36` natively, the terminal tests and the engine cases included, with the shared and wrapper modes passing on a rerun after timing failures under load (2026-11-26); Podman machine on Windows: setup, device-code login, a Codex session, Codex's own sandbox in `unrestricted` and the validation script on both PowerShell editions passed (2026-11-22), the `sandbox-ref-36` smoke test pending (release risk); `sandbox-ref-37` (2026-11-30): unit and static checks in the working session passed; `sandbox-ref-38` (2026-11-30): shared manifest, alignment, build-context checks, host unit suites, full Python 3.12 unit discovery and Python 3.9.25 15-module sweep passed in the working session, runner modes, `tools/mirror-validate` and Windows checks pending after closure; `sandbox-ref-54` adoption from a Codex session (2026-12-03): `--wrapper`, `--qualification`, the default mode and `--network` (with Codex 0.169.0 against the synthetic Responses API) passed, load failures passing alone; the engine-image cases and setup with the engine qualification unavailable there (no nested engine); `sandbox-ref-55` adoption in a restricted `aarch64` session (2026-12-03): shared manifest/alignment/profile host unit checklist, Codex `test_setup_wrapper` (11/11), `docgen:1.0.0` Python 3.12.3 and Rocky Linux 9 Python 3.9.25 non-root unit runs (62 ran, 60 ok, 2 runtime skipped), Python 3.9 `py_compile`, render check and strict OpenSpec validation passed; runner modes, `shellcheck.sh` and `powershell.sh` unavailable offline without prepared images (WSL/Rocky 9 `adoption-run.sh`, Apple Silicon and Windows PowerShell 5.1 follow-ups pending); `sandbox-ref-57` adoption (2026-12-04): 48 host manifest/alignment/profile/installation checks, 12 setup wrapper checks, simulated account/API CA qualification, and Python 3.9 compilation passed. Live runner modes and lints were unavailable in the session. Native Linux, macOS and Windows checks are pending. See [validation](validation.md#adoption-of-sandbox-ref-57-2026-12-04). For `sandbox-ref-58`, 47 manifest, alignment and profile tests passed. 12 setup tests passed. The native-architecture synthetic wrapper results matched main. Live runner modes were unavailable in this session. The operator confirmed successful testing. See [validation](https://github.com/yarilc/codex-container/blob/main/docs/validation.md#adoption-of-sandbox-ref-58-2026-12-05). For `hull-ref-1` (2026-12-05, renamed to `hull-jade`), the shared manifest, alignment and profile checks passed and the per-wrapper synthetic suites matched `main` with the 13 restricted platform failures, also on Rocky Linux 9; live runtime checks were unavailable. See the [validation record](https://github.com/yarilc/hull-jade/blob/main/docs/validation.md#adoption-of-hull-ref-1-2026-12-05). | Operator session with tool use passed (2026-11-11, `openai-account`; 2026-11-22 on Windows); refresh and real-key API checks pending; synthetic Responses API streaming and tool call passed |
| Antigravity | Adopted `hull-ref-1`: shared launcher core | Shared launcher core, native x86_64 and aarch64 guard, qualification, mux v2, operator-managed dependency mirrors alongside provider CONNECT, basic and advanced guided setup, a private engine for image toolchains with nested systemd, and Windows entry. The Apple Silicon entry runs in a Linux Podman Machine guest and requires usable Landlock. The desktop entries manage the dedicated Podman Machine and use host-backed state. Managed restricted launches qualify the current boot when needed. | WSL ABI 3: all runner modes passed on `sandbox-ref-28` (2026-11-23); Podman machine on Windows: setup, Google sign-in, an `agy` session with tool use, token reuse, the Gemini API key method with a dummy key and the validation script on both PowerShell editions passed (2026-11-23); `sandbox-ref-36` shared manifest, migration preflight and local synthetic suites recorded in the validation log, production checks scheduled after closure. `sandbox-ref-37` passed the shared manifest, a real Podman build-context fixture, credential-free wrapper tests and the Python 3.12 and Rocky 9 host-side suites in the working session (2026-11-30). `sandbox-ref-38` passed the shared manifest, alignment and pin suites (36), `test_dependency_mirror` with real npm (27), Python 3.12 unit discovery (644 ran, 551 passed, 91 skipped, 2 git-absent errors) and Rocky 9 Python 3.9.25 host-side suites (365 ran, 357 passed, 8 skipped) in the working session (2026-11-30). Prepared Antigravity runtime and host mirror checks are pending after closure. On `sandbox-ref-54` (2026-12-03), the manifest, alignment, profile, synthetic wrapper, setup wrapper, image pins and fixture inventory passed in the working session. Production runtime and qualification were unavailable because the pinned images could not be prepared. Native WSL/Linux, Windows and Apple Silicon checks are pending. On `sandbox-ref-55` (2026-12-03), the manifest, alignment and profile suites, the Antigravity setup wrapper suite with basic and advanced setup, the adopted setup and macOS launcher suites and the static checks passed in the working session, except checks that fail identically on `main` in that `aarch64` session, where the fake engines report `amd64`. Runner modes, ShellCheck and PSScriptAnalyzer were unavailable. Native WSL/Linux, Windows and Apple Silicon checks, and Google sign-in after basic setup, are pending. On `sandbox-ref-56` (2026-12-04), 62 host checks passed and the existing mirror fixture hit the same Unix socket error on main. Runtime runner modes were unavailable because the images were missing. The macOS operator smoke passed with standard CA trust. Importing the host CAs failed during qualification at `/qualification-ca`. See the [validation report](validation.md#adoption-of-sandbox-ref-56-2026-12-04). On `sandbox-ref-57` (2026-12-04), 48 host checks and four probe tests passed, along with simulated qualification for both provider profiles. The live qualification runner was unavailable in the session. The macOS rerun with imported host CAs and the native Linux and WSL checks are pending. See [validation](validation.md#adoption-of-sandbox-ref-57-2026-12-04). For `sandbox-ref-58`, 47 manifest, alignment and profile tests passed. 14 setup tests passed and the mirror case reproduced the Unix socket restriction seen on main. The native-architecture synthetic wrapper results matched main. Live runner modes were unavailable in this session. The operator confirmed successful testing. See [validation](https://github.com/yarilc/antigravity-container/blob/main/docs/validation.md#adoption-of-sandbox-ref-58-2026-12-05). For `hull-ref-1` (2026-12-05, renamed to `hull-cobalt`), the shared manifest, alignment and profile checks passed and the per-wrapper synthetic suites matched `main` with the 15 restricted platform failures and one socket error; on Rocky Linux 9 the setup cases passed apart from the fixture whose fake engine reports `amd64`; live runtime checks were unavailable. See the [validation record](https://github.com/yarilc/hull-cobalt/blob/main/docs/validation.md#adoption-of-hull-ref-1-2026-12-05). | Operator session with tool use passed (2026-11-11, `google-account`, policy `antigravity-2026-11-11-v2`; 2026-11-23 on Windows); refresh and real-key Gemini API checks pending; synthetic Gemini streaming and tool call passed |
| OpenCode | Adopted `hull-ref-2`: shared launcher core | Shared launcher core, guard, qualification, read-only dependency mirrors from explicit profile files, provider CONNECT, basic and advanced setup, and a private session engine with sandbox-derived budgets. The macOS and Windows entries manage the dedicated Podman Machine with host-backed data. | WSL ABI 3: all runner modes passed on `sandbox-ref-28` (2026-11-23); Podman machine on Windows: setup, an OpenCode session with tool use (`openrouter-api`), native variables through `OPENCODE_CONTAINER_ENV_VARS` and the validation script on both PowerShell editions passed (2026-11-23); `sandbox-ref-37` shared manifest, alignment, static checks, build-context checks, host/docgen/Rocky 9 Python 3.9–3.12 synthetic suites passed in the working session (2026-11-30); `sandbox-ref-38` shared manifest, alignment, image pins, real-npm dependency mirror, mirror profiles and toolchains, Rocky 9 Python 3.9.25 mirror probes, proxy build-context probe, launcher, setup and unit discovery suites passed in the working session (2026-11-30), production WSL/Rocky Linux 9 and Windows checks scheduled after closure For `sandbox-ref-59`, tagged manifest and provider setup checks passed in the working session. Restricted fixture socket errors matched the previous wrapper baseline. Live runtime checks were unavailable. See the [validation record](https://github.com/yarilc/opencode-container/blob/main/docs/validation.md#adoption-of-sandbox-ref-59-2026-12-05). For `hull-ref-1` (2026-12-05, renamed to `hull-slate`), the shared manifest, alignment and profile checks passed and the per-wrapper synthetic suites matched `main`, and the restricted wrapper and setup cases passed on Rocky Linux 9; live runtime checks were unavailable. See the [validation record](https://github.com/yarilc/hull-slate/blob/main/docs/validation.md#adoption-of-hull-ref-1-2026-12-05). | Operator session with tool use passed (2026-11-11, `anthropic-api`; 2026-11-23 on Windows, `openrouter-api`); the `openai-api` and `opencode-zen` profiles pending; synthetic Chat Completions streaming and tool call passed |
| Pi | Adopted `hull-ref-1`: shared launcher core | Shared launcher core with dedicated macOS and Windows machine management, host-backed desktop state, guided setup and managed qualification. Private session container engine for image toolchains, read-only dependency mirrors from explicit profiles, and four Pi provider profiles. Basic setup offers the four API-key methods. The engine derives its budgets from the sandbox limits. | WSL ABI 3: all runner modes passed on `sandbox-ref-28` (2026-11-23); Podman machine on Windows: setup, a Pi session with tool use (`openrouter-api`), `PI_NPM_CACHE_SIZE` through `PI_CONTAINER_ENV_VARS` and the validation script on both PowerShell editions passed (2026-11-23); `sandbox-ref-36` shared manifest, alignment, static checks, OpenSpec merge preview and full non-runtime synthetic suites passed in the working session (2026-11-27), production WSL/Linux and Windows checks scheduled after closure. For `sandbox-ref-37`, reference-copy and alignment, synthetic wrapper and setup, mirror fixtures, and real Podman build-context probes passed in the working session (2026-11-30). Prepared runtime, live mirror and nested systemd/DNF checks are scheduled after closure. `sandbox-ref-38` passed the shared manifest, the mirror suite with a real npm client, the protected-release mirror catalog check, the Python 3.12 unit discovery (except two cases that need `git`, which passed on the host) and the Rocky 9 host-side suites in the working session (2026-11-30); its runner modes, host mirror validation with live `go get` and Windows checks are pending after closure For `sandbox-ref-57` (2026-12-04), 57 host checks passed and simulated qualification covered all four Pi profiles and CA staging. Live runner modes were unavailable in the session. See [validation](https://github.com/yarilc/pi-container/blob/main/docs/validation.md#adoption-of-sandbox-ref-57-2026-12-04). For `sandbox-ref-59`, tagged manifest and provider setup checks passed in the working session, including the provider methods aligned with OpenCode (`opencode-zen` replaces `gemini-api`); the restricted wrapper and setup cases passed on Rocky Linux 9. Restricted fixture socket errors on the host matched the previous wrapper baseline. Live runtime checks and the OpenCode Zen traffic measurement were unavailable. See the [validation record](https://github.com/yarilc/pi-container/blob/main/docs/validation.md#adoption-of-sandbox-ref-59-2026-12-05). For `hull-ref-1` (2026-12-05, renamed to `hull-quartz`), the shared manifest, alignment and profile checks passed and the per-wrapper synthetic suites matched `main`, and the restricted wrapper and setup cases passed on Rocky Linux 9; live runtime checks were unavailable. See the [validation record](https://github.com/yarilc/hull-quartz/blob/main/docs/validation.md#adoption-of-hull-ref-1-2026-12-05). | Operator session with tool use passed (2026-11-11, `anthropic-api`; 2026-11-23 on Windows, `openrouter-api`); the `openai-api` and `opencode-zen` profiles pending; synthetic Chat Completions streaming and tool call passed |

## Port status

| Item | Status |
| --- | --- |
| Shared copy and identifier scan | Done (`tests/test_reference_copy.py`) |
| Shared suites, guard, mux, policy, feasibility, qualification | Passed in the runner; see [validation](validation.md) |
| Wrapper integration and restricted runtime acceptance | Passed; see [validation](validation.md) |
| Shared setup suite and alignment | Passed (`tests/test_setup.py`, `tests/test_alignment.py`) |
| Guided setup acceptance | Passed; see [validation](validation.md) |
| Authenticated provider checks | Operator-run, pending |
