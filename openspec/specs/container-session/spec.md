# container-session Specification

## Purpose

Provide predictable concurrent sandbox sessions, preserve application input and results, and bound cleanup without touching unrelated containers.

## Requirements

### Requirement: Checked bounded name reservation
The wrapper SHALL enumerate running and stopped names through a checked command and atomically reserve `<sanitized-workspace-basename>-N` using create. N MUST start above the highest existing valid suffix, with bounded base-ten parsing of one to nine digits including `08`. Reservation MUST stop after at most 20 confirmed collisions and never replace existing containers.

#### Scenario: Existing suffixes and concurrency
- **WHEN** names include `project-08`, stopped `project-12`, malformed suffixes, and oversized numeric suffixes
- **THEN** the first candidate is `project-13`, invalid suffixes are ignored safely, and concurrent collisions advance through atomic create attempts

#### Scenario: Listing or collision check fails
- **WHEN** enumeration fails or a failed create cannot be confirmed as a naming collision
- **THEN** the wrapper stops with a diagnostic instead of treating the error as an empty list or retrying indefinitely

### Requirement: Owned identity and creation diagnostics
The wrapper MUST track the full 64-character owned container ID using private creation records and keep create stdout separate from stderr diagnostics. It SHALL preserve actual creation failures, including 125, and clean up only IDs verified as belonging to the invocation; names alone MUST NOT authorize removal.

#### Scenario: Warning on successful create
- **WHEN** create emits a valid owned ID and a warning on stderr
- **THEN** the warning does not corrupt the identity and attachment selects that owned ID

#### Scenario: Create fails without ownership
- **WHEN** create exits 125 without a verified owned ID and no collision is confirmed
- **THEN** the wrapper exits 125, reports creation diagnostics, and removes no unrelated container

### Requirement: Input and terminal attachment
The wrapper SHALL keep container stdin open independently of TTY allocation, allocate a TTY only when both stdin and stdout are terminals, and preserve attached stdin and EOF even when tracking background clients.

#### Scenario: Redirected stdin
- **WHEN** stdin comes from a pipe or file
- **THEN** the attached process receives the complete input and EOF without a TTY

#### Scenario: Terminal session
- **WHEN** both stdin and stdout are terminals
- **THEN** interactive stdin and a TTY are available for OpenTUI

### Requirement: Application and interruption statuses
The wrapper SHALL preserve application exit codes including 125 and explicitly forward TERM, INT, and HUP to its owned running session. Interruption statuses MUST be 143, 130, and 129 respectively. Cleanup errors and repeated signals MUST NOT replace the first interruption status or extend shutdown deadlines.

#### Scenario: Application exits 125
- **WHEN** an attached application exits 125
- **THEN** cleanup runs for the owned container and the wrapper returns 125 without retrying creation

#### Scenario: Repeated signals
- **WHEN** TERM is followed by INT or HUP during shutdown
- **THEN** TERM is forwarded to the owned session, the wrapper returns 143, and the original shutdown deadline remains in effect

### Requirement: Bounded owned shutdown and reconciliation
Shutdown MUST finish within 20 seconds, including at most five seconds of application grace, bounded engine control calls, create reconciliation, and create/attach client termination. The wrapper SHALL recover delayed owned IDs within that budget, report unresolved creation/removal outcomes, and never infer that cancelling a local client cancelled the engine request.

#### Scenario: Stalled create and control calls
- **WHEN** interruption arrives during a stalled create or kill/remove control call
- **THEN** reconciliation and client cancellation finish within the shutdown budget
- **AND** any recovered verified owned container is removed within that budget or its unresolved outcome is reported

#### Scenario: Unrelated session survives
- **WHEN** one session shuts down normally, receives a signal, or cannot reconcile its creation
- **THEN** existing containers and other sessions remain untouched
- **AND** diagnostics identify unresolved owned IDs or the session marker for manual engine inspection

### Requirement: Common label namespace
Session containers SHALL carry the ownership label `io.hull-slate.session=<private session token>`, and ownership recovery and removal SHALL use only that label. They SHALL carry no other `io.hull-slate.*` label. Containers labeled under the earlier `io.opencode.` prefix SHALL never be removed or adopted by the wrapper.

#### Scenario: Label set
- **WHEN** a session container is created
- **THEN** it carries `io.hull-slate.session=<private session token>`
- **AND** it carries none of `io.hull-slate.managed`, `io.hull-slate.workspace`, `io.hull-slate.workspace-name` and `io.hull-slate.instance`

#### Scenario: Labels on a new session
- **WHEN** a session is created
- **THEN** its container carries the `io.hull-slate.session` label and no `io.opencode.*` label

#### Scenario: Pre-existing session with old labels
- **WHEN** a container labeled `io.opencode.managed=true` named `project-0` exists and a new session starts in `project`
- **THEN** the new session reserves `project-1` and leaves the old container untouched

### Requirement: Explicit network mode admission
Direct invocations of `hull-slate.sh` without a network mode SHALL apply OpenCode's provider default only when provider settings are present; otherwise they SHALL exit with status 1 and setup guidance before any engine call, state creation, or image operation. Explicit `mirror` launches without private egress runtime and immutable proxy image settings SHALL likewise stop with setup guidance. Only `--hull-help`, `--hull-setup`, `--hull-toolchain` and `--hull-mirror` SHALL bypass this gate.

#### Scenario: Existing invocation without a mode
- **WHEN** a user runs `hull-slate.sh` with no `HULL_SLATE_NETWORK` and no provider settings, interactively or with redirected input
- **THEN** it exits with status 1 and the setup-required message before any engine call, without application output, state or runtime resources
- **AND** the message names `bash <wrapper> --hull-setup` and states that an operator can set `HULL_SLATE_NETWORK` explicitly

#### Scenario: Empty mode with provider settings
- **WHEN** `HULL_SLATE_NETWORK` is empty and the provider settings select a protected installation
- **THEN** the launch runs in provider mode

#### Scenario: Help without a mode
- **WHEN** `--hull-help` runs with no mode
- **THEN** help succeeds without engine calls or state side effects

#### Scenario: Options and other settings do not imply setup
- **WHEN** an unconfigured launch uses shell, build, worktree or YOLO, `HULL_SLATE_MAINTENANCE=1`, or state, image, endpoint or policy settings
- **THEN** it receives the same setup-required refusal
- **AND** files in the current directory never admit the launch

#### Scenario: Mirror command without a mode
- **WHEN** `--hull-mirror list` runs with no `HULL_SLATE_NETWORK` and no provider settings
- **THEN** the host mirror library command runs without engine queries or session startup

### Requirement: Name collisions are confirmed by ownership
When container creation fails without returning an ID and a container with the candidate name exists, the wrapper SHALL treat it as another session's container only when its session ownership label differs from this session's token. A container carrying this session's label SHALL be reconciled and removed as this session's own, never skipped.

#### Scenario: Another session holds the name
- **WHEN** creation fails, no ID was returned, and the existing container with that name carries another session's label
- **THEN** the wrapper retries the next numeric name without touching that container

#### Scenario: The engine created this session's container
- **WHEN** creation fails without returning an ID, and the container with that name carries this session's label
- **THEN** the wrapper reports the original creation failure, does not retry, and removes that container during bounded cleanup

### Requirement: Session name and init process
Each create attempt SHALL set `CONTAINER_NAME` to the reserved container name and run with stdin from `/dev/null`. Unrestricted sessions SHALL run with `--init`. A failed create whose name holds this session's own container SHALL never count as a collision: that container SHALL be removed, or reported as unresolved.

#### Scenario: Session name inside the container
- **WHEN** an unrestricted session starts as `<prefix>-3`
- **THEN** it runs with `--init` and `CONTAINER_NAME=<prefix>-3`

#### Scenario: Own container behind a failed create
- **WHEN** create fails without publishing an ID and the engine reports this session's ownership label for the name
- **THEN** the wrapper returns the create status without retrying and removes that container

### Requirement: Read-only engine queries are bounded
Every read-only engine query (`info`, `version`, `ps`, image and container existence and inspection) SHALL be bounded by a timeout. A response with a carriage return or extra records SHALL be refused. `create`, `start`, `build` and `pull` SHALL NOT be bounded.

#### Scenario: Stalled engine query
- **WHEN** a read-only engine query does not answer
- **THEN** the wrapper stops after the query timeout with the query's diagnostic and creates no container

### Requirement: First-user setup guidance

README, wrapper help and setup guidance SHALL name `--hull-setup` as the first step for new users, `--hull-install` as the Windows installation entry, and `--hull-advanced-setup` for explicit mode and identity choices. They SHALL explain the managed launcher and the explicit operator alternative. They SHALL state that provider is the default mode, and that offline and mirror sessions cannot reach any model provider.

#### Scenario: User follows first-run guidance

- **WHEN** a new user reads the help or the README
- **THEN** they find how to run setup and then use its managed launcher
- **AND** they learn that offline has no external access, mirror mode serves approved dependency reads, and neither falls back to unrestricted

#### Scenario: Operator chooses a mode explicitly

- **WHEN** an operator reads the guidance
- **THEN** it explains that `HULL_SLATE_NETWORK` selects offline, mirror, provider or unrestricted, that builds need `HULL_SLATE_MAINTENANCE=1`, and that selecting a mode does not prove restricted readiness

### Requirement: Consistent effective HOME and XDG layout
Sessions SHALL use `HOME=/hull-home` with the four XDG bases below it. Without `HULL_SLATE_STATE_DIR`, `/hull-home` SHALL be per-session guest scratch with the caller's validated OpenCode config, data and state directories (native or verified desktop paths) mounted at fixed paths; host `XDG_*_HOME` SHALL NOT relocate them. `.cache/opencode` SHALL use guest cache and `.local/share/opencode/log` guest scratch. Other host HOME content MUST NOT become writable or be mounted implicitly.

#### Scenario: Default layout with host state
- **WHEN** a native Linux session starts without `HULL_SLATE_STATE_DIR`
- **THEN** `HOME` is `/hull-home`, `XDG_CONFIG_HOME`, `XDG_DATA_HOME`, `XDG_CACHE_HOME` and `XDG_STATE_HOME` are `/hull-home/.config`, `/hull-home/.local/share`, `/hull-home/.cache` and `/hull-home/.local/state`
- **AND** the caller's fixed host OpenCode directories are mounted read/write at the `opencode` subdirectory of the configuration, data and state bases
- **AND** `/hull-home/.cache/opencode` is an executable bind from the project's guest cache that persists across the project's sessions, and `/hull-home/.local/share/opencode/log` is per-session guest scratch
- **AND** files written elsewhere below `/hull-home` do not survive the session

#### Scenario: Nonstandard HOME and symlinked XDG base
- **WHEN** the native Linux HOME is nonstandard and a fixed host OpenCode directory resolves through a symlink
- **THEN** the physical validated OpenCode directories are mounted at the fixed destinations under `/hull-home`

#### Scenario: Host XDG variables are set
- **WHEN** the native Linux host sets `XDG_CONFIG_HOME=/srv/config` and `XDG_DATA_HOME=/srv/data`
- **THEN** the session still mounts `~/.config/opencode`, `~/.local/share/opencode` and `~/.local/state/opencode` below the caller's home, and nothing below `/srv` is created or mounted

#### Scenario: Configuration directory override
- **WHEN** `HULL_SLATE_CONFIG_DIR` names a private absolute directory
- **THEN** that directory is validated like the other state and mounted at `/hull-home/.config/opencode`, while the data and state directories keep their fixed paths
- **AND** a relative value fails before engine queries, naming the variable

#### Scenario: Session names the effective configuration directory
- **WHEN** any session starts, with or without a host `HULL_SLATE_CONFIG_DIR`
- **THEN** the session has `HULL_SLATE_CONFIG_DIR=/hull-home/.config/opencode` and the host value is not forwarded

#### Scenario: Shared state under the verified desktop root
- **WHEN** a managed macOS or Windows session uses shared state and a verified host sandbox root
- **THEN** the default configuration source is `<host_root>/hull-slate/config` and the OpenCode data and state directories come from their existing XDG-relative paths under `<host_root>/shared`
- **AND** the mount destinations retain the OpenCode XDG paths under `/hull-home`, and `.cache/opencode` comes from guest cache inside the machine, never from `<host_root>`

### Requirement: Physical bind paths and integration boundaries
The wrapper SHALL preserve physical absolute workspace and state bind sources, support spaces and commas without argument splitting, and start in the original physical working directory. Only the workspace, the three host OpenCode directories (configuration, data and state), and explicitly enabled service socket SHALL be host-writable. Opted-in `.agents` and `/etc/opencode` mounts MUST be read-only.

#### Scenario: Paths contain delimiters
- **WHEN** workspace, XDG, opted-in integration, or reported socket paths contain spaces or commas
- **THEN** the intended complete paths are mounted with the specified access mode

#### Scenario: Optional integrations
- **WHEN** integration directories are opted in and exist
- **THEN** they are mounted read-only at their intended destinations
- **AND** the host home, `.claude`, SSH/AWS/Docker directories, global Git configuration, and Podman configuration are not implicitly mounted

### Requirement: Explicit environment allowlist without credential arguments
The wrapper MUST forward only nonempty inherited values of `TERM`, `COLORTERM`, `LANG`, `LC_ALL`, in unrestricted mode the proxy variables (`ALL_PROXY` included), OpenCode native variables, the mode's allowed credential and `HULL_SLATE_ENV_VARS`, by name and out of engine arguments. Sessions SHALL set `USER`, `EDITOR=nano`, `VISUAL=nano` explicitly and never override disabled delegation. Restricted modes (`offline`, `mirror`, `provider`) SHALL forward no inherited proxy or CA variable.

#### Scenario: Credential forwarding
- **WHEN** a key of the selected provider, `OPENCODE_SERVER_PASSWORD`, a key of another provider and an unlisted variable are set
- **THEN** the selected key and the password reach the session through `--env VARIABLE` and are absent from wrapper-generated Podman arguments
- **AND** the other provider's key and the unlisted value are not forwarded
- **AND** documentation states that container processes and engine inspection can still observe forwarded credentials

#### Scenario: Host proxy settings in a restricted mode
- **WHEN** the host sets `HTTPS_PROXY`, `no_proxy` and `NODE_EXTRA_CA_CERTS`, and the mode is offline, mirror or provider
- **THEN** none of these host values reaches the session, and provider sessions see only the relay values and `NO_PROXY=localhost,127.0.0.1,::1`
- **AND** in unrestricted mode `HTTP_PROXY`, `HTTPS_PROXY`, `ALL_PROXY`, `NO_PROXY` and their lowercase forms are forwarded by name

#### Scenario: Fixed identity and editor
- **WHEN** the host sets `EDITOR=vim` and `VISUAL=code`
- **THEN** the session has `USER` with the caller's name, `EDITOR=nano` and `VISUAL=nano`

### Requirement: Optional integrations require exact opt-in
The shared core SHALL mount `$HOME/.agents` (or `<host_root>/shared/.agents`) at `/hull-home/.agents` with `ro,nosuid,nodev` only for exact `HULL_SLATE_AGENTS_DIR=1`; the agent part SHALL mount `/etc/opencode` read-only only for exact `HULL_SLATE_SYSTEM_CONFIG=1`. Any other value, including empty, `true` or `yes`, SHALL leave the directory unmounted. An opt-in whose directory does not exist SHALL stop with status 1 and name the variable and the path, before any engine query or state creation.

#### Scenario: Integration directories exist without opt-in
- **WHEN** `$HOME/.agents` and `/etc/opencode` exist and neither variable is set
- **THEN** neither directory is mounted

#### Scenario: Exact opt-in
- **WHEN** `HULL_SLATE_AGENTS_DIR=1` and `HULL_SLATE_SYSTEM_CONFIG=1` are set and both directories exist
- **THEN** both are mounted read-only from their physical sources, at `/hull-home/.agents` (`ro,nosuid,nodev`) and `/etc/opencode`
- **AND** a write attempt inside the session fails

#### Scenario: Non-exact opt-in value
- **WHEN** either variable is set to a value other than `1`
- **THEN** the corresponding directory is not mounted and startup continues

#### Scenario: Opt-in for a missing directory
- **WHEN** `HULL_SLATE_AGENTS_DIR=1` is set and `$HOME/.agents` does not exist
- **THEN** the wrapper exits with status 1, printing `HULL_SLATE_AGENTS_DIR=1 requires an existing directory:` followed by the path
- **AND** no engine query, state directory or image operation occurs

### Requirement: Provider credentials follow the selected provider
`HULL_SLATE_PROVIDER` SHALL optionally select one provider whose API-key variables a `provider` or `unrestricted` session forwards by name; accepted values SHALL include the supported fixed-host providers, `amazon-bedrock`, `azure`, and `none` (the default when unset). Unselected provider variables, `GH_TOKEN`, and `GITHUB_TOKEN` SHALL NOT be forwarded unless listed in `HULL_SLATE_ENV_VARS`. Offline and mirror modes SHALL forward no provider variable.

#### Scenario: Profile variable sets
- **WHEN** a supported `HULL_SLATE_PROVIDER` value is selected in `provider` or `unrestricted` mode
- **THEN** the nonempty variables of that provider's documented set (as listed in `docs/providers.md`) are forwarded by name, with `OPENAI_BASE_URL` forwarded only in `unrestricted` mode and `none` forwarding no variable

#### Scenario: Selected provider
- **WHEN** `HULL_SLATE_PROVIDER=anthropic` is set in `provider` or `unrestricted` mode and `ANTHROPIC_API_KEY`, `OPENAI_API_KEY`, and `GH_TOKEN` are set on the host
- **THEN** only `ANTHROPIC_API_KEY` among them reaches the session, by name

#### Scenario: Profile with several variables
- **WHEN** `HULL_SLATE_PROVIDER=amazon-bedrock` is set in `unrestricted` mode and some of its variables are set on the host
- **THEN** each nonempty variable of that profile reaches the session by name and unset ones are omitted

#### Scenario: No provider selected
- **WHEN** `HULL_SLATE_PROVIDER` is unset or `none`
- **THEN** no provider variable, `GH_TOKEN`, or `GITHUB_TOKEN` reaches the session, and no notice is printed
- **AND** credentials stored by `opencode auth login` in the mounted OpenCode data directory remain usable

#### Scenario: Unsupported provider value
- **WHEN** `HULL_SLATE_PROVIDER` is empty, differs in case, or names an unsupported provider
- **THEN** the wrapper exits with status 1 naming the variable and listing the accepted values, before any engine query or state creation

#### Scenario: Restricted modes select the credential from the network profile
- **WHEN** `offline` or `mirror` mode runs with `HULL_SLATE_PROVIDER=openai` and `OPENAI_API_KEY` set on the host, or `provider` mode runs with `HULL_SLATE_PROVIDER=openai` and both `OPENAI_API_KEY` and `OPENAI_BASE_URL` set on the host
- **THEN** `offline` and `mirror` modes forward no provider variable, and `provider` mode forwards `OPENAI_API_KEY` by name while omitting `OPENAI_BASE_URL`

### Requirement: Exposure controls are documented
Wrapper help, the README, and `docs/providers.md` SHALL document `HULL_SLATE_PROVIDER`, `HULL_SLATE_ENV_VARS`, `HULL_SLATE_AGENTS_DIR`, `HULL_SLATE_SYSTEM_CONFIG`, and the 32 supported providers with their enabled hosts. The documentation SHALL state that `~/.claude` is never mounted, and that from the Windows entry OpenCode's native variables and provider variables require `HULL_SLATE_ENV_VARS`. Help SHALL remain free of engine queries and state creation.

#### Scenario: Operator reads wrapper help
- **WHEN** the operator runs `--hull-help`
- **THEN** the output names the four variables, the accepted `HULL_SLATE_PROVIDER` values, and `docs/providers.md`
- **AND** no engine query or state creation occurs

#### Scenario: Operator reads the provider catalog
- **WHEN** the operator opens `docs/providers.md`
- **THEN** it lists every provider included in the `opencode` profile with its enabled HTTPS:443 host and credential variable, and documents why excluded providers (dynamic-host cloud, browser-callback OAuth, local servers) are outside the base profile

#### Scenario: Operator reads about variables from Windows
- **WHEN** the operator reads the README's Windows section or session notes
- **THEN** it states that `OPENCODE_CONFIG`, `OPENCODE_CONFIG_DIR`, `OPENCODE_CONFIG_CONTENT`, `OPENCODE_CLI_CONFIG_CONTENT`, `OPENCODE_SERVER_PASSWORD`, the active `OPENCODE_DISABLE_*` controls, and provider variables need `HULL_SLATE_ENV_VARS` there, and that path values must be distribution paths

### Requirement: YOLO switch
`HULL_SLATE_YOLO` SHALL accept `1`, `true`, `yes` to enable and unset, empty, `0`, `false`, `no` to disable (case-insensitive), rejecting other values with status 1 before engine queries. Enabled, an OpenCode session SHALL receive `OPENCODE_CONFIG_CONTENT={"permissions":[{"action":"*","resource":"*","effect":"allow"}]}`; shell mode and the qualification probe SHALL ignore it. The switch SHALL NOT change mounts, environment forwarding, delegation, or hardening.

#### Scenario: Bypass scope
- **WHEN** YOLO is enabled and the OpenCode configuration contains `ask` or `deny` rules for user tools (such as `read` or `shell`)
- **THEN** OpenCode auto-approves those permission requests across every subcommand, including configured `deny` rules, leaving only OpenCode's built-in trailing rules untouched

#### Scenario: YOLO enabled
- **WHEN** `HULL_SLATE_YOLO=TRUE` is set
- **THEN** `opencode debug agents --standalone` reports `{"action":"*","resource":"*","effect":"allow"}` after user-configured permission rules on the `build` agent
- **AND** the mounts, forwarded names, and delegation settings equal those of the same launch without YOLO

#### Scenario: YOLO disabled
- **WHEN** `HULL_SLATE_YOLO` is unset, empty, `0`, `false`, or `no`
- **THEN** the wrapper adds no `OPENCODE_CONFIG_CONTENT` setting, and configured OpenCode permissions apply unchanged

#### Scenario: Invalid value
- **WHEN** `HULL_SLATE_YOLO=maybe` is set
- **THEN** the wrapper exits with status 1 naming the variable before any engine query

#### Scenario: Conflicting permission input
- **WHEN** YOLO is enabled for an OpenCode session and a nonempty `OPENCODE_CONFIG_CONTENT` is set on the host
- **THEN** the wrapper exits with status 1 explaining that the two cannot be combined, before any engine query

### Requirement: OpenCode local services and tools under the outer boundary
OpenTUI, the local OpenCode server, LSP servers, formatters, plugins, and local MCP servers SHALL run under the guard in offline, mirror, and provider modes, limited to own-loopback TCP, pipes, and connected socket pairs. A component needing a named Unix socket, host service, or unapproved endpoint SHALL fail with documented guidance. OpenCode permissions and YOLO SHALL NOT broaden or weaken the guard.

#### Scenario: Interactive session in a restricted mode
- **WHEN** OpenTUI starts in a PTY in offline, mirror, or provider mode, connects to its local server, and quits
- **THEN** the interface renders and exits cleanly, with the server reached over loopback without the relay

#### Scenario: Component needs an unavailable transport
- **WHEN** an LSP server, plugin, or local MCP server requires a named Unix socket, a host service, or an unapproved remote host
- **THEN** that component fails while the session and its outer restrictions stay unchanged
- **AND** the README and the validation record name the component and the failure

#### Scenario: Permission bypass enabled
- **WHEN** `HULL_SLATE_YOLO` or `OPENCODE_CONFIG_CONTENT` allows every tool
- **THEN** the outer guard, network, and proxy restrictions remain unchanged

### Requirement: Separate OpenCode provider profiles
Provider mode SHALL provide a single base protected profile named `opencode` covering the 32 fixed-host HTTPS:443 inference providers compatible with `hull-slate` (measured against the pinned OpenCode release). Wildcards SHALL NOT be used. The complete list of supported providers and enabled hosts SHALL be documented in `docs/providers.md`.

#### Scenario: API profile
- **WHEN** the `opencode` provider profile is selected
- **THEN** only the 32 approved fixed HTTPS:443 provider hosts recorded in `agent/policies/default.json` are reachable
- **AND** unrelated feature hosts (such as `models.opencode.ai`), unapproved domains, and private or loopback addresses remain denied

#### Scenario: Gateway profile inventory
- **WHEN** `agent/policies/default.json` is validated
- **THEN** its `opencode` profile lists the exact measured HTTPS:443 host inventory, records the pinned OpenCode version and source date, and matches `agent/profile.json` and `docs/providers.md`

#### Scenario: Credential follows the profile
- **WHEN** a provider session runs with the `opencode` profile
- **THEN** credentials stored by `opencode auth login`, operator-listed variables in `HULL_SLATE_ENV_VARS`, and the variable set selected by `HULL_SLATE_PROVIDER` (when set) reach the container by name without exposing values in engine arguments
- **AND** offline sessions receive no provider credential from the wrapper

### Requirement: Other upstreams need named profiles
Cloud providers, custom `baseURL` values, other gateways, local model servers and account logins SHALL need separately named, operator-approved profiles. Writable OpenCode configuration, plugins and model metadata SHALL NOT add hosts.

#### Scenario: Configuration names another upstream
- **WHEN** `opencode.json`, `OPENCODE_CONFIG_CONTENT` or a plugin configures a provider or `baseURL` outside the selected profile
- **THEN** requests to it are denied and no host is added to the session policy

#### Scenario: Browser-callback login remains unsupported
- **WHEN** a user starts an `opencode auth login` method that needs a host browser to reach a callback port in the container
- **THEN** no port is published and no host-network exception is added
- **AND** documentation names API keys, from the environment or stored by `opencode auth login`, as the supported method

### Requirement: Generic image with the common toolset
The image SHALL be built on `docker.io/library/node:24-bookworm-slim` referenced by digest and SHALL provide OpenCode and the common toolset shared with the other wrappers. It SHALL NOT contain a user name, UID, GID or home derived from the caller, and its entrypoint SHALL run OpenCode directly.

#### Scenario: Common toolset
- **WHEN** the recipe is inspected
- **THEN** it installs `bash`, `bubblewrap`, `bzip2`, `ca-certificates`, `coreutils`, `curl`, `diffutils`, `file`, `findutils`, `gawk`, `git`, `grep`, `jq`, `less`, `nano`, `patch`, `podman`, `procps`, `python3`, `ripgrep`, `sed`, `tar`, `unzip`, `util-linux`, `xz-utils` and `zip`

#### Scenario: Tool inventory
- **WHEN** image verification runs in a session as the mapped non-root user with the operator toolchain library disabled
- **THEN** each listed tool and `opencode` are available, `openspec` is absent, and the image metadata defines no user-specific build argument

#### Scenario: Interactive interface on glibc
- **WHEN** OpenTUI starts in a PTY on the generic image with the executable `/tmp`
- **THEN** the interface renders and quits cleanly

### Requirement: OpenCode XDG bases from the agent part
Every session SHALL receive `XDG_CONFIG_HOME`, `XDG_DATA_HOME`, `XDG_CACHE_HOME` and `XDG_STATE_HOME` at `/hull-home/.config`, `/hull-home/.local/share`, `/hull-home/.cache` and `/hull-home/.local/state`. These names SHALL be reserved for `HULL_SLATE_ENV_VARS`.

#### Scenario: Fixed XDG bases
- **WHEN** a session starts with `XDG_CONFIG_HOME=/srv/config` on the host, or with `XDG_DATA_HOME` listed in `HULL_SLATE_ENV_VARS`
- **THEN** the session has the four XDG bases below `/hull-home`
- **AND** the forwarding list skips `XDG_DATA_HOME` with a notice

### Requirement: OpenCode restricted settings from the agent part
Offline, mirror, and provider sessions SHALL receive `OPENCODE_DISABLE_AUTOUPDATE=1` and `OPENCODE_DISABLE_MODELS_FETCH=1` after toolchain and forwarded variables. Removed OpenCode v1 switches (`OPENCODE_DISABLE_DEFAULT_PLUGINS`, `OPENCODE_DISABLE_LSP_DOWNLOAD`, and `OPENCODE_DISABLE_SHARE`) SHALL NOT be set by the launcher.

#### Scenario: Restricted settings win
- **WHEN** a toolchain sets `OPENCODE_DISABLE_AUTOUPDATE=0` or `HULL_SLATE_ENV_VARS` lists `OPENCODE_DISABLE_MODELS_FETCH` in an offline, mirror, or provider session
- **THEN** the session has `OPENCODE_DISABLE_AUTOUPDATE=1` and `OPENCODE_DISABLE_MODELS_FETCH=1`
- **AND** the forwarding list skips `OPENCODE_DISABLE_MODELS_FETCH` with a notice

### Requirement: OpenCode native variables from the agent part
Every session SHALL forward, by name when set, `OPENCODE_CONFIG`, `OPENCODE_CONFIG_DIR`, `OPENCODE_CONFIG_CONTENT`, `OPENCODE_CLI_CONFIG_CONTENT`, and `OPENCODE_SERVER_PASSWORD`. Unrestricted sessions SHALL also forward `OPENCODE_DISABLE_AUTOUPDATE`, `OPENCODE_DISABLE_MODELS_FETCH`, and `OPENCODE_DISABLE_FREE_MODELS`. Removed v1 names (`OPENCODE_PERMISSION`, `OPENCODE_SERVER_USERNAME`) SHALL be omitted. No value SHALL appear in engine arguments.

#### Scenario: Native variables by name
- **WHEN** an unrestricted session starts with `OPENCODE_CONFIG_CONTENT`, `OPENCODE_CLI_CONFIG_CONTENT`, `OPENCODE_DISABLE_MODELS_FETCH`, and `OPENCODE_DISABLE_FREE_MODELS` set on the host
- **THEN** each reaches the session by name and its value is absent from engine arguments
- **AND** in offline, mirror, or provider mode `OPENCODE_DISABLE_MODELS_FETCH` has the protected value `1`

### Requirement: OpenCode standalone server mode from the agent part
`agent_command_args` SHALL prepend `--standalone` for server-backed OpenCode launches so containers never spawn detached daemons or write shared `service.json` files. It SHALL omit `--standalone` when `--standalone` or `--server` is already supplied, or on subcommands that reject or disallow it.

#### Scenario: Server-backed launch receives standalone
- **WHEN** an OpenCode session launches the default TUI or a server-backed subcommand (such as `run`, `models`, `auth`, `session`, `debug agents`, `debug config`, `mcp list`, or `plugin list`) without `--standalone` or `--server`
- **THEN** the launcher prepends `--standalone` before the forwarded caller arguments in every network mode

#### Scenario: Explicit server or standalone flag preserved
- **WHEN** the caller passes `--standalone`, `--server <url>`, or `--server=<url>`
- **THEN** the launcher does not inject a second `--standalone`

#### Scenario: Local-only subcommand omits standalone
- **WHEN** the caller invokes `service`, `upgrade`, `update`, `uninstall`, `acp`, `pair`, `serve`, `machine`, bare `debug`/`mcp`/`plugin`, `debug paths`, `debug heap-dump`, `mcp add`, `plugin add`, or `plugin remove`
- **THEN** the launcher omits `--standalone` so OpenCode does not reject it
