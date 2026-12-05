# Spec Delta

## MODIFIED Requirements

### Requirement: Consistent effective HOME and XDG layout
Sessions SHALL use `HOME=/hull-home` with the four XDG bases below it. Without `HULL_SLATE_STATE_DIR`, `/hull-home` SHALL be an ephemeral tmpfs, and the caller's validated OpenCode directories at fixed native paths or the verified desktop paths SHALL be mounted at fixed paths below it; host `XDG_*_HOME` variables SHALL NOT relocate them. Other host HOME content MUST NOT become writable or be mounted implicitly.

#### Scenario: Default layout with host state
- **WHEN** a native Linux session starts without `HULL_SLATE_STATE_DIR`
- **THEN** `HOME` is `/hull-home`, `XDG_CONFIG_HOME`, `XDG_DATA_HOME`, `XDG_CACHE_HOME` and `XDG_STATE_HOME` are `/hull-home/.config`, `/hull-home/.local/share`, `/hull-home/.cache` and `/hull-home/.local/state`
- **AND** the caller's fixed host OpenCode directories are mounted read/write at the `opencode` subdirectory of each base
- **AND** files written elsewhere below `/hull-home` do not survive the session

#### Scenario: Nonstandard HOME and symlinked XDG base
- **WHEN** the native Linux HOME is nonstandard and a fixed host OpenCode directory resolves through a symlink
- **THEN** the physical validated OpenCode directories are mounted at the fixed destinations under `/hull-home`

#### Scenario: Host XDG variables are set
- **WHEN** the native Linux host sets `XDG_CONFIG_HOME=/srv/config` and `XDG_DATA_HOME=/srv/data`
- **THEN** the session still mounts `~/.config/opencode`, `~/.local/share/opencode`, `~/.cache/opencode` and `~/.local/state/opencode` below the caller's home, and nothing below `/srv` is created or mounted

#### Scenario: Configuration directory override
- **WHEN** `HULL_SLATE_CONFIG_DIR` names a private absolute directory
- **THEN** that directory is validated like the other state and mounted at `/hull-home/.config/opencode`, while the data, cache and state directories keep their fixed paths
- **AND** a relative value fails before engine queries, naming the variable

#### Scenario: Session names the effective configuration directory
- **WHEN** any session starts, with or without a host `HULL_SLATE_CONFIG_DIR`
- **THEN** the session has `HULL_SLATE_CONFIG_DIR=/hull-home/.config/opencode` and the host value is not forwarded

#### Scenario: Shared state under the verified desktop root
- **WHEN** a managed macOS or Windows session uses shared state and a verified host sandbox root
- **THEN** the default configuration source is `<host_root>/hull-slate/config` and the OpenCode data, cache and state directories come from their existing XDG-relative paths under `<host_root>/shared`
- **AND** the mount destinations retain the four OpenCode XDG paths under `/hull-home`

### Requirement: Explicit ephemeral storage
The root filesystem SHALL remain read-only. Automatic read-only tmpfs provisioning SHALL add no writable path beyond the explicit temporary and device mounts. `/tmp`, `/var/tmp`, `/run` and, in shared-state mode, the home MUST have explicit ephemeral tmpfs mounts with capacity limits and nosuid/nodev. `/tmp`, `/var/tmp` and the home SHALL have mode 1777; `/run` SHALL NOT be writable by the session user. `/tmp` and the home MUST remain executable for OpenTUI, because the profile declares executable temporary storage.

#### Scenario: Effective mount flags
- **WHEN** a real session inspects its mounts
- **THEN** `/tmp` is executable, nosuid/nodev, mode 1777, and limited to 512 MiB
- **AND** `/var/tmp` is noexec, nosuid/nodev, mode 1777, and limited to 512 MiB
- **AND** `/run` is noexec, nosuid/nodev, limited to 32 MiB and not writable by the session user
- **AND** in shared-state mode `/hull-home` is executable, nosuid/nodev, mode 1777, and limited to 512 MiB

#### Scenario: Temporary lifetime and renderer startup
- **WHEN** files are written to temporary mounts and the session ends
- **THEN** a subsequent session does not retain those files
- **AND** interactive OpenTUI startup can extract and load its shared library from `/tmp`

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
`$HOME/.agents` SHALL be mounted read-only at `/hull-home/.agents` only when `HULL_SLATE_AGENTS_DIR` is exactly `1`. `/etc/opencode` SHALL be mounted read-only at `/etc/opencode` only when `HULL_SLATE_SYSTEM_CONFIG` is exactly `1`. Any other value, including empty, `true` or `yes`, SHALL leave the directory unmounted. An opt-in whose directory does not exist SHALL stop with status 1 and name the variable and the path, before any engine query or state creation.

#### Scenario: Integration directories exist without opt-in
- **WHEN** `$HOME/.agents` and `/etc/opencode` exist and neither variable is set
- **THEN** neither directory is mounted

#### Scenario: Exact opt-in
- **WHEN** `HULL_SLATE_AGENTS_DIR=1` and `HULL_SLATE_SYSTEM_CONFIG=1` are set and both directories exist
- **THEN** both are mounted read-only from their physical sources, at `/hull-home/.agents` and `/etc/opencode`
- **AND** a write attempt inside the session fails

#### Scenario: Non-exact opt-in value
- **WHEN** either variable is set to a value other than `1`
- **THEN** the corresponding directory is not mounted and startup continues

#### Scenario: Opt-in for a missing directory
- **WHEN** `HULL_SLATE_AGENTS_DIR=1` is set and `$HOME/.agents` does not exist
- **THEN** the wrapper exits with status 1 naming the variable and the path
- **AND** no engine query, state directory or image operation occurs

### Requirement: Provider credentials follow the selected provider
`HULL_SLATE_PROVIDER` SHALL select the single provider profile whose variables an unrestricted session forwards; accepted values are `anthropic`, `openai`, `google`, `openrouter`, `amazon-bedrock`, `azure`, `opencode` and `none`, the default when unset. Other profiles' variables, `GH_TOKEN` and `GITHUB_TOKEN` SHALL NOT be forwarded unless listed explicitly. Offline mode SHALL forward no provider variable; provider mode SHALL forward only the network profile's credential, and `HULL_SLATE_ENV_VARS` SHALL NOT forward another policy profile's credential there.

#### Scenario: Profile variable sets
- **WHEN** a provider value is selected
- **THEN** the nonempty variables of exactly its set are forwarded by name:
  - `anthropic`: `ANTHROPIC_API_KEY`
  - `openai`: `OPENAI_API_KEY`, `OPENAI_BASE_URL`
  - `google`: `GOOGLE_API_KEY`, `GOOGLE_GENERATIVE_AI_API_KEY`, `GEMINI_API_KEY`
  - `openrouter`: `OPENROUTER_API_KEY`
  - `amazon-bedrock`: `AWS_ACCESS_KEY_ID`, `AWS_SECRET_ACCESS_KEY`, `AWS_SESSION_TOKEN`, `AWS_REGION`, `AWS_BEARER_TOKEN_BEDROCK`
  - `azure`: `AZURE_RESOURCE_NAME`, `AZURE_API_KEY`
  - `opencode`: `OPENCODE_API_KEY`
  - `none`: no variable

#### Scenario: Selected provider
- **WHEN** `HULL_SLATE_PROVIDER=anthropic` is set and `ANTHROPIC_API_KEY`, `OPENAI_API_KEY` and `GH_TOKEN` are set on the host
- **THEN** only `ANTHROPIC_API_KEY` among them reaches the session, by name

#### Scenario: Profile with several variables
- **WHEN** `HULL_SLATE_PROVIDER=amazon-bedrock` is set and some of its variables are set on the host
- **THEN** each nonempty variable of that profile reaches the session by name and unset ones are omitted

#### Scenario: No provider selected
- **WHEN** `HULL_SLATE_PROVIDER` is unset or `none`
- **THEN** no provider variable, `GH_TOKEN` or `GITHUB_TOKEN` reaches the session, and no notice is printed
- **AND** credentials stored by `opencode auth login` in the mounted OpenCode data directory remain usable

#### Scenario: Unsupported provider value
- **WHEN** `HULL_SLATE_PROVIDER` is empty, differs in case, or names an unsupported provider
- **THEN** the wrapper exits with status 1 naming the variable and listing the accepted values, before any engine query or state creation

#### Scenario: Restricted modes select the credential from the network profile
- **WHEN** provider mode uses profile `openrouter-api` with `HULL_SLATE_PROVIDER` unset, and `OPENROUTER_API_KEY` and `OPENAI_API_KEY` are set
- **THEN** only `OPENROUTER_API_KEY` reaches the session, by name
- **AND** `OPENAI_BASE_URL` is not forwarded in restricted modes
- **AND** the same launch with `HULL_SLATE_PROVIDER=openai` fails before engine queries, naming both settings
- **AND** with `HULL_SLATE_ENV_VARS=OPENAI_API_KEY` the name is skipped with a notice

### Requirement: Operator-listed extra variables
`HULL_SLATE_ENV_VARS` SHALL accept whitespace-separated valid variable names (`[A-Za-z_][A-Za-z0-9_]*`), forwarding each nonempty value by name and failing with status 1 on invalid tokens before engine queries or state creation. Launcher-set names SHALL be skipped with one stderr notice each. Restricted modes (`offline`, `mirror`, `provider`) SHALL also reserve proxy, CA and protected optional-traffic names, and `provider` mode every other policy profile's credential.

#### Scenario: Extra names forwarded
- **WHEN** `HULL_SLATE_ENV_VARS="GH_TOKEN DATABASE_URL"` is set and both variables are nonempty
- **THEN** both reach the session by name and their values are absent from engine arguments

#### Scenario: Invalid name
- **WHEN** the list contains `BAD-NAME` or `X=1`
- **THEN** the wrapper exits with status 1 naming the token before any engine query

#### Scenario: Reserved name
- **WHEN** the list contains `HOME`, `USER`, `TERM`, `EDITOR`, `XDG_CONFIG_HOME`, `XDG_DATA_HOME`, `XDG_CACHE_HOME`, `XDG_STATE_HOME`, `CONTAINER_HOST` or `CONTAINER_CONNECTION`
- **THEN** the wrapper warns that the name is skipped and the corresponding session setting is unchanged
- **AND** with delegation disabled the session still has `CONTAINER_HOST` unset

#### Scenario: Restricted mode reserves network variables
- **WHEN** offline, mirror or provider mode runs with `HULL_SLATE_ENV_VARS="HTTPS_PROXY SSL_CERT_FILE OPENCODE_DISABLE_AUTOUPDATE"`
- **THEN** the wrapper warns that each name is skipped, and the session keeps the helper, CA and protected values

#### Scenario: Native variables from the Windows entry
- **WHEN** a session starts from `hull-slate.ps1` with `$env:OPENCODE_CONFIG_CONTENT` set in PowerShell
- **THEN** the session has no `OPENCODE_CONFIG_CONTENT` while `HULL_SLATE_ENV_VARS` does not list it
- **AND** with `$env:HULL_SLATE_ENV_VARS = 'OPENCODE_CONFIG_CONTENT'` the session receives it by name, as on Linux

### Requirement: Exposure controls are documented
Wrapper help and the README SHALL list `HULL_SLATE_PROVIDER` with its accepted values, `HULL_SLATE_ENV_VARS`, `HULL_SLATE_AGENTS_DIR` and `HULL_SLATE_SYSTEM_CONFIG`. The README SHALL give the provider-to-variable table, state that `~/.claude` is never mounted, state that from the Windows entry OpenCode's native variables and the variables of `HULL_SLATE_PROVIDER` reach a session only when `HULL_SLATE_ENV_VARS` lists them, and describe the migration for users who relied on the earlier mounts and forwarding. Help SHALL remain free of engine queries and state creation.

#### Scenario: Operator reads wrapper help
- **WHEN** the operator runs `--hull-help`
- **THEN** the output names the four variables and the accepted provider values
- **AND** no engine query or state creation occurs

#### Scenario: Operator reads about variables from Windows
- **WHEN** the operator reads the README's Windows section
- **THEN** it states that `OPENCODE_CONFIG`, `OPENCODE_CONFIG_DIR`, `OPENCODE_CONFIG_CONTENT`, `OPENCODE_PERMISSION`, `OPENCODE_SERVER_USERNAME`, `OPENCODE_SERVER_PASSWORD`, the `OPENCODE_DISABLE_*` controls and the provider variables need `HULL_SLATE_ENV_VARS` there, and that path values must be distribution paths

### Requirement: Sessions have explicit resource budgets
Every OpenCode and shell container SHALL be created with a memory limit, a CPU limit and a process limit for each budget whose cgroup v2 controller (`memory`, `cpu`, `pids`) the verified rootless engine delegates. The defaults SHALL be 6 GiB memory, 4 CPUs and 1024 processes. `HULL_SLATE_MEMORY_LIMIT`, `HULL_SLATE_CPU_LIMIT` and `HULL_SLATE_PIDS_LIMIT` SHALL override them. Only an unset variable SHALL select its default; no value SHALL disable a budget, and only a missing controller SHALL leave it unenforced.

#### Scenario: Accepted formats
- **WHEN** the operator sets a budget variable
- **THEN** memory accepts a positive integer with unit `k`, `m` or `g`, CPU accepts a positive decimal with at most three fractional digits up to 1024, and the process limit accepts an integer from 1 to 4194304

#### Scenario: Default budgets
- **WHEN** a session starts with none of the budget variables set on an engine delegating the `cpu`, `memory` and `pids` controllers
- **THEN** the container is created with 6 GiB memory, 4 CPUs and 1024 processes

#### Scenario: Operator overrides budgets
- **WHEN** the operator sets `HULL_SLATE_MEMORY_LIMIT=8g`, `HULL_SLATE_CPU_LIMIT=1.5` and `HULL_SLATE_PIDS_LIMIT=1024` on an engine delegating all three controllers
- **THEN** the container is created with exactly those limits

#### Scenario: Invalid or unbounded budget value
- **WHEN** a budget variable is set but empty or whitespace, zero, negative, `-1`, `max`, non-numeric, out of range, or has an unsupported unit
- **THEN** the wrapper exits with status 1 and names the variable before any engine query, state creation or image operation

#### Scenario: Controller not delegated
- **WHEN** the verified engine does not delegate the `cpu` controller
- **THEN** the container is created without a CPU limit, while the memory and process limits are still applied when their controllers are delegated
- **AND** the session continues and prints a notice naming the unenforced CPU budget and why it is unenforced

#### Scenario: Process controller not delegated
- **WHEN** the verified engine does not delegate the `pids` controller
- **THEN** the container is created with an explicitly unlimited cgroup process setting, so no engine default requests the missing controller
- **AND** the process budget follows the process rlimit fallback

### Requirement: Isolated persistent state option
`HULL_SLATE_STATE_DIR` SHALL select a private host directory mounted read/write as the persistent `/hull-home`, replacing the shared state, or with `HULL_SLATE_READONLY_STATE` read-only below an ephemeral home. The wrapper SHALL check it lexically (absolute, no colon, CR or LF) before engine queries, then create and validate it like shared state before image operations, without repairing permissions or importing credentials. Every child the launcher uses below it, and the CA mount parent, SHALL be resolved before creation, SHALL stay inside it and SHALL be private. It SHALL NOT overlap the workspace mount and SHALL conflict with a nonempty `HULL_SLATE_CONFIG_DIR`; an empty value selects shared state.

#### Scenario: Isolated state selected
- **WHEN** `HULL_SLATE_STATE_DIR` names a missing absolute directory
- **THEN** the directory and its `.config/opencode`, `.local/share/opencode`, `.cache/opencode` and `.local/state/opencode` subdirectories are created privately and the directory is mounted at `/hull-home`
- **AND** the host XDG OpenCode directories are not mounted

#### Scenario: Insecure or overlapping state directory
- **WHEN** the selected directory is relative, belongs to another user, has group or other permissions, or equals, contains or lies inside the workspace mount
- **THEN** the wrapper exits with status 1 before any image operation and changes nothing, naming the variable for a relative or overlapping value and the directory for an ownership or permission refusal
- **AND** a relative or overlapping path fails before any engine query

#### Scenario: Escaping or shared child
- **WHEN** `.config/opencode` or another child in the isolated home is a symlink leaving it, or grants group or other permissions
- **THEN** the wrapper exits with status 1 naming the path before any image operation

#### Scenario: State persists
- **WHEN** a file is written below `/hull-home` in one session with the same state directory
- **THEN** the next session with that directory sees it

#### Scenario: Isolated state with a configuration override
- **WHEN** both `HULL_SLATE_STATE_DIR` and a nonempty `HULL_SLATE_CONFIG_DIR` are set
- **THEN** the wrapper exits with status 1 naming both variables, before any engine query or state creation

#### Scenario: Empty value selects shared state
- **WHEN** `HULL_SLATE_STATE_DIR` is set to an empty value
- **THEN** the session uses the shared state layout, as with an unset variable

#### Scenario: Engine query fails
- **WHEN** a missing isolated state directory is selected and the engine query fails
- **THEN** the wrapper exits without creating the directory

#### Scenario: Default isolated state under the verified desktop root
- **WHEN** managed macOS or Windows setup selects isolated state with the default path
- **THEN** setup resolves it as `<host_root>/hull-slate/state` and the launcher applies the existing private-child and workspace-overlap checks

### Requirement: Hardening controls are documented
Wrapper help and the README SHALL document the budget variables with defaults and accepted formats, the lifetime variable, the state directory option, the unsafe-workspace override with the refused directories, and that capabilities are dropped in every mode. They SHALL document the process rlimit fallback, its per-session scope, the condition under which it applies, and that memory and CPU have no fallback. They SHALL state that budgets and tmpfs sizes do not bound workspace or state storage growth. Help SHALL remain free of engine queries and state creation.

#### Scenario: Operator reads wrapper help
- **WHEN** the operator runs `--hull-help`
- **THEN** the output lists `HULL_SLATE_MEMORY_LIMIT`, `HULL_SLATE_CPU_LIMIT`, `HULL_SLATE_PIDS_LIMIT`, `HULL_SLATE_RUN_TIMEOUT`, `HULL_SLATE_STATE_DIR` and `HULL_SLATE_ALLOW_UNSAFE_WORKSPACE` with their defaults
- **AND** it states that capabilities are dropped and budgets do not limit persistent storage
- **AND** no engine query or state creation occurs

#### Scenario: Operator reads about the process rlimit fallback
- **WHEN** the operator reads the README or wrapper help
- **THEN** it states that, without the `pids` controller, the process budget is enforced through the process rlimit per session when the host counts it per container
- **AND** it states that the usable process count is slightly below the budget because of container startup tasks

### Requirement: Read-only persistent state
With `HULL_SLATE_READONLY_STATE` enabled (`1`, `true` or `yes`, any case), the configuration directory and the three shared OpenCode directories, shared or from the isolated home, SHALL be mounted read-only below the ephemeral home after physical-path, read and traverse checks. This mode SHALL NOT create state, require write permission or copy credentials. The isolated home itself SHALL NOT be mounted, and the read-only directories SHALL NOT be writable inputs of restricted preparation.

#### Scenario: Readable state without write access
- **WHEN** read-only state is enabled and every state source is readable and traversable
- **THEN** startup accepts them without writable-state ownership or privacy requirements, and session writes to each mount fail

#### Scenario: Missing read-only state
- **WHEN** read-only state is enabled but a state source is absent or unreadable
- **THEN** startup fails before image operations and does not create or modify the source

#### Scenario: Invalid switch value
- **WHEN** `HULL_SLATE_READONLY_STATE` is set to a value such as `2`
- **THEN** the wrapper exits with status 1 naming the variable before engine queries

### Requirement: Launch inputs on SELinux hosts
On an enforcing SELinux engine the wrapper SHALL verify labels on workspace and writable state inputs before creating a session. It SHALL preserve operator workspace labels and use verified private read-only mounts or wrapper-owned labeled paths as appropriate.

#### Scenario: Guard from a release that containers cannot map
- **WHEN** SELinux is enforcing and the release lives where confined containers cannot map or read its files
- **THEN** the session runs a staged copy of the guard whose digest matches the verified guard, with staged copies of the resolver configuration and, in mirror and provider modes, of the relay modules
- **AND** the release files keep their labels and the copies are removed with the session

#### Scenario: Existing directory without a container label
- **WHEN** SELinux is enabled and an existing state directory or toolchain library that the launch mounts has neither the shared container label nor a fixed filesystem context
- **THEN** the launch stops before creating the container, names the directory and directs the operator to rerun setup or to label that directory
- **AND** the launch does not relabel the directory

#### Scenario: Directory created by the launch
- **WHEN** SELinux is enabled and the launch creates a new state directory or toolchain library
- **THEN** it gives that new empty directory the shared container label before mounting it

#### Scenario: Session directory on an SELinux engine
- **WHEN** SELinux is enforcing and a launch creates its private session directory, in the egress runtime directory or the temporary directory
- **THEN** the new empty directory gets the shared container label before any session file is created in it
- **AND** the egress proxy can read its configuration and write its transport and logs, and the agent and the session container engine can read the session files mounted into them
- **AND** a failure to label it stops the launch before any container is created

#### Scenario: Host CA bundle on an SELinux engine
- **WHEN** SELinux is enforcing and a launch runs with host CA trust enabled for a custom bundle file in the operator's home directory
- **THEN** the launch writes a private `0400` copy of the bundle into the labeled session directory and mounts that copy read-only into the agent container (and into the session container engine when active)
- **AND** confined containers read the staged bundle without relabeling the operator's original file, and the staged copy is removed at shutdown

#### Scenario: Image build with host CA bundle on an SELinux engine
- **WHEN** SELinux is enforcing and `--hull-build`, an on-demand build, or setup's guard-toolchain build runs with host CA trust enabled
- **THEN** the build creates a private temporary stage directory, gives the empty directory the shared container label before writing the `0400` bundle copy, passes the staged copy as `id=build-ca`, and removes the stage directory afterwards
- **AND** a failure to label the stage directory stops the build before invoking `podman build` and removes the stage directory

#### Scenario: Engine without SELinux
- **WHEN** the verified engine reports SELinux disabled
- **THEN** no label check or labeling takes place, and launches still mount staged release copies and staged host CA copies

#### Scenario: Operator workspace
- **WHEN** the operator's workspace has a label that confined containers cannot use
- **THEN** the launch neither labels nor checks it, and the engine reports any denial
