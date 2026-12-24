# container-session Specification

## Purpose

Provide predictable concurrent sandbox sessions, preserve application input and results, and bound cleanup without touching unrelated containers.

## Requirements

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

### Requirement: Consistent effective HOME and XDG layout
Sessions SHALL mount the caller's validated OpenCode configuration, data and state directories read/write at `/hull-home/.config/opencode`, `/hull-home/.local/share/opencode` and `/hull-home/.local/state/opencode`; host `XDG_*_HOME` SHALL NOT relocate them, and physical symlinked directories SHALL be resolved. `.cache/opencode` SHALL use the project guest cache and `.local/share/opencode/log` guest scratch. A private absolute `HULL_SLATE_CONFIG_DIR` SHALL replace the configuration mount at `/hull-home/.config/opencode`; a relative value SHALL fail before engine queries. On a verified desktop host sandbox root, defaults SHALL be `<host_root>/hull-slate/config` for configuration and `<host_root>/shared/...` for data and state.

#### Scenario: Default OpenCode directories
- **WHEN** a native Linux session starts without `HULL_SLATE_STATE_DIR`
- **THEN** the caller's fixed host OpenCode directories mount below `/hull-home` at the OpenCode paths, `/hull-home/.cache/opencode` is the executable project guest cache, and `/hull-home/.local/share/opencode/log` is per-session guest scratch

#### Scenario: Nonstandard HOME, host XDG variables and symlinks
- **WHEN** the host sets `XDG_CONFIG_HOME` and `XDG_DATA_HOME`, or an OpenCode directory resolves through a symlink
- **THEN** the physical fixed host directories below the caller's home are mounted and host XDG values do not relocate them

#### Scenario: Configuration directory override
- **WHEN** `HULL_SLATE_CONFIG_DIR` names a private absolute directory
- **THEN** that directory is mounted at `/hull-home/.config/opencode` and the session names it in `HULL_SLATE_CONFIG_DIR`; a relative value fails before engine queries

#### Scenario: Shared state under verified desktop root
- **WHEN** a managed macOS or Windows session uses shared state and a verified host sandbox root
- **THEN** configuration comes from `<host_root>/hull-slate/config` and OpenCode data and state come from their XDG-relative paths under `<host_root>/shared`, while `.cache/opencode` comes from guest cache inside the machine

### Requirement: Physical bind paths and integration boundaries
Only the workspace, the three host OpenCode directories (configuration, data and state), and an explicitly enabled service socket SHALL be host-writable. Opted-in `.agents` and `/etc/opencode` mounts SHALL be read-only. Host home, `.claude`, SSH/AWS/Docker directories, global Git configuration and Podman configuration SHALL NOT be implicitly mounted.

#### Scenario: Optional integrations
- **WHEN** integration directories are opted in and exist
- **THEN** they are mounted read-only at their intended destinations
- **AND** host home, `.claude`, SSH/AWS/Docker directories, global Git configuration and Podman configuration are not implicitly mounted

### Requirement: Explicit environment allowlist without credential arguments
The wrapper SHALL forward by name only the OpenCode native variables allowed for the mode, the selected provider's credential, and names in `HULL_SLATE_ENV_VARS`. No credential value SHALL appear in wrapper-generated Podman arguments. Documentation SHALL state that container processes and engine inspection can still observe forwarded credentials.

#### Scenario: Credential forwarding
- **WHEN** a key of the selected provider, `OPENCODE_SERVER_PASSWORD`, a key of another provider and an unlisted variable are set
- **THEN** the selected key and the password reach the session by name and are absent from wrapper-generated Podman arguments
- **AND** the other provider's key and the unlisted value are not forwarded
- **AND** documentation states that container processes and engine inspection can still observe forwarded credentials

### Requirement: Optional integrations require exact opt-in
The agent part SHALL mount `/etc/opencode` read-only only for exact `HULL_SLATE_SYSTEM_CONFIG=1`; any other value, including empty, `true` or `yes`, SHALL leave the directory unmounted. An opt-in whose directory does not exist SHALL stop with status 1 and name the variable and the path.

#### Scenario: System config opt-in
- **WHEN** `HULL_SLATE_SYSTEM_CONFIG=1` is set and `/etc/opencode` exists
- **THEN** `/etc/opencode` is mounted read-only
- **AND** a write attempt inside the session fails

#### Scenario: Non-exact system config opt-in value
- **WHEN** `HULL_SLATE_SYSTEM_CONFIG` is set to a value other than `1`
- **THEN** `/etc/opencode` is not mounted and startup continues

#### Scenario: Missing system config directory
- **WHEN** `HULL_SLATE_SYSTEM_CONFIG=1` is set and `/etc/opencode` does not exist
- **THEN** the wrapper exits with status 1 naming `HULL_SLATE_SYSTEM_CONFIG` and the path, without engine query, state creation or image operation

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
Wrapper help, the README and `docs/providers.md` SHALL document `HULL_SLATE_PROVIDER`, `HULL_SLATE_ENV_VARS`, `HULL_SLATE_AGENTS_DIR`, `HULL_SLATE_SYSTEM_CONFIG`, and the 32 supported providers with their enabled hosts. The documentation SHALL state that `~/.claude` is never mounted, and that from the Windows entry OpenCode's native variables and provider variables require `HULL_SLATE_ENV_VARS`.

#### Scenario: Operator reads wrapper help
- **WHEN** the operator runs `--hull-help`
- **THEN** the output names the four variables, the accepted `HULL_SLATE_PROVIDER` values, and `docs/providers.md`

#### Scenario: Operator reads the provider catalog
- **WHEN** the operator opens `docs/providers.md`
- **THEN** it lists every provider included in the `opencode` profile with its enabled HTTPS:443 host and credential variable, and documents why excluded providers (dynamic-host cloud, browser-callback OAuth, local servers) are outside the base profile

#### Scenario: Operator reads about variables from Windows
- **WHEN** the operator reads the README's Windows section or session notes
- **THEN** it states that `OPENCODE_CONFIG`, `OPENCODE_CONFIG_DIR`, `OPENCODE_CONFIG_CONTENT`, `OPENCODE_CLI_CONFIG_CONTENT`, `OPENCODE_SERVER_PASSWORD`, the active `OPENCODE_DISABLE_*` controls, and provider variables need `HULL_SLATE_ENV_VARS` there, and that path values must be distribution paths

### Requirement: YOLO switch
When `HULL_SLATE_YOLO` is enabled, an OpenCode session SHALL receive `OPENCODE_CONFIG_CONTENT={"permissions":[{"action":"*","resource":"*","effect":"allow"}]}`. A nonempty host `OPENCODE_CONFIG_CONTENT` SHALL conflict and stop with status 1 explaining that the two cannot be combined.

#### Scenario: Bypass scope
- **WHEN** YOLO is enabled and the OpenCode configuration contains `ask` or `deny` rules for user tools (such as `read` or `shell`)
- **THEN** OpenCode auto-approves those permission requests across every subcommand, including configured `deny` rules, leaving only OpenCode's built-in trailing rules untouched

#### Scenario: YOLO enabled
- **WHEN** `HULL_SLATE_YOLO=TRUE` is set
- **THEN** `opencode debug agents --standalone` reports `{"action":"*","resource":"*","effect":"allow"}` after user-configured permission rules on the `build` agent
- **AND** the mounts, forwarded names, and delegation settings equal those of the same launch without YOLO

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
Offline, mirror and provider sessions SHALL receive `OPENCODE_DISABLE_AUTOUPDATE=1` and `OPENCODE_DISABLE_MODELS_FETCH=1`. Removed OpenCode v1 switches (`OPENCODE_DISABLE_DEFAULT_PLUGINS`, `OPENCODE_DISABLE_LSP_DOWNLOAD`, and `OPENCODE_DISABLE_SHARE`) SHALL NOT be set by the launcher.

#### Scenario: Restricted settings
- **WHEN** an offline, mirror or provider OpenCode session starts
- **THEN** it has `OPENCODE_DISABLE_AUTOUPDATE=1` and `OPENCODE_DISABLE_MODELS_FETCH=1`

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

### Requirement: Runtime image entrypoint and home
The runtime image SHALL use `opencode` as its entrypoint with `HOME=/hull-home` and `HULL_SLATE_CONFIG_DIR=/hull-home/.config/opencode`, and `/workspace` as the working directory. Its home SHALL be created in a layer and contain no baked-in credentials.

#### Scenario: Image entrypoint and home
- **WHEN** a container starts from the runtime image
- **THEN** its entrypoint is `opencode`, `HOME` is `/hull-home`, and `HULL_SLATE_CONFIG_DIR` is `/hull-home/.config/opencode`
