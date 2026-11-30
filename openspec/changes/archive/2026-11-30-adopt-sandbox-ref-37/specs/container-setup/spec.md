# Spec Delta

## ADDED Requirements

### Requirement: Self-contained image build contexts
Every image build context shipped by a release SHALL admit through its `.containerignore` allowlist every source file copied by its `Containerfile`, and every Python module copied into the proxy or runtime image SHALL have its local module imports present in that image. Setup SHALL include `network/.containerignore` in the proxy image reuse inputs so build-context filter changes trigger a rebuild.

#### Scenario: Proxy image build context admits all mirror modules
- **WHEN** setup builds the egress proxy image from `network/Containerfile`
- **THEN** `network/.containerignore` admits `Containerfile`, `.containerignore`, and every module named in `COPY` (including `mirror.py`, `mirror_policy.py`, `mirror_cache.py`, and `mirror_metadata.py`)
- **AND** every local module imported by those proxy files is copied into `/opt/sandbox-egress/`

#### Scenario: Runtime image includes modules imported by copied egress code
- **WHEN** the runtime image is built from `Containerfile`
- **THEN** `.containerignore` admits every file copied by `Containerfile`
- **AND** `Containerfile` copies `network/revisions.py` alongside `network/relay.py` and `network/mux.py` so `/opt/sandbox-egress/mux.py` resolves its local imports inside the built image

#### Scenario: Proxy image reuse invalidates when the build-context allowlist changes
- **WHEN** `network/.containerignore` differs between the previous release and the candidate release during setup
- **THEN** setup does not reuse the previous proxy image identity and builds a fresh proxy image

## MODIFIED Requirements

### Requirement: Workflow questionnaire with explicit defaults
Setup SHALL explain and collect network mode (`offline`, `mirror`, `provider`, `unrestricted`), authentication method when relevant, state sharing, installation paths, host CA trust, permission bypass and workspace scope. First-run defaults SHALL select provider networking, `anthropic`, shared state and disabled optional authority. Saved choices SHALL be offered on rerun. Without a reachable or startable same-host launch service, setup SHALL offer only unrestricted networking.

#### Scenario: First setup choices
- **WHEN** the user reviews first-run defaults on a host where a same-host launch service is reachable or can be started
- **THEN** network options distinguish offline, mirror, provider-restricted and unrestricted use, and provider questions list the four API-key methods with their hosts
- **AND** accepting the first-run network/authentication defaults selects provider/`anthropic` without requiring the key to be set yet
- **AND** shared host credentials, isolated fresh state, worktree-parent exposure and permission bypass are explained before selection

#### Scenario: Provider selected
- **WHEN** the user chooses provider mode and the `openrouter` method without `OPENROUTER_API_KEY` set, and a same-host launch service is reachable or can be started
- **THEN** setup selects the protected `openrouter-api` profile and reports authentication as pending
- **AND** each other method selects its own separate profile

#### Scenario: Previously saved network mode
- **WHEN** setup is rerun with a saved configuration, including explicit offline or mirror mode, and a same-host launch service is reachable or can be started
- **THEN** the saved network mode remains the proposed choice instead of the first-run provider default

### Requirement: Mode-specific image and guard preparation
Setup SHALL prepare the runtime image via `opencode-container.sh --container-build` (for `build-inputs-hash`) and the session engine image plus derived seccomp profile in every mode. Restricted modes SHALL receive a validated static guard and digest manifest; mirror and provider modes SHALL also receive an immutable egress/mirror proxy image, private runtime directory, protected mirror catalog and trust configuration, and provider mode its policy. Suitable artifacts are reused unless refresh is approved.

#### Scenario: Fresh provider setup
- **WHEN** provider setup is approved with no prepared artifacts
- **THEN** setup prepares the pinned build inputs, toolchain, runtime, engine and proxy images, builds the runtime image through the wrapper's build-only operation, compiles the guard and validates its manifest and policy
- **AND** launch preferences refer to an inspected immutable proxy image rather than an unresolved local tag

#### Scenario: Offline or unrestricted setup
- **WHEN** setup prepares offline mode
- **THEN** it prepares the runtime, the guard and the engine image without requiring a provider proxy image or authentication
- **AND** unrestricted setup requires neither the restricted guard nor provider proxy components

#### Scenario: Preparation fails
- **WHEN** an image build, image inspection, guard compilation or validation fails
- **THEN** setup reports the failed stage and leaves the last working installation selected
- **AND** it does not substitute a different policy, toolchain or network mode

#### Scenario: Stale reusable image
- **WHEN** the reusable runtime image carries no `build-inputs-hash` label, or one that does not match the installed inputs
- **THEN** the smoke check stops with the stale-image message instead of declaring the sandbox ready, and a rerun with refresh rebuilds it through the wrapper

#### Scenario: Engine image and profile recorded
- **WHEN** setup prepares any mode
- **THEN** the installation records the engine image identity and the engine seccomp profile, and a later setup reuses them unless their inputs or the engine host's default profile changed

#### Scenario: Fresh mirror setup
- **WHEN** mirror setup is approved with no prepared artifacts
- **THEN** setup prepares the runtime, engine, guard and trusted mirror service and qualifies them through the selected runtime path
- **AND** setup prepares the private profile library and reports authentication as not applicable

### Requirement: Persistent non-secret managed launch preferences
Setup SHALL save versioned non-secret preferences (schema 3) and a managed launcher outside application-writable mounts, validated before use and preserving arguments, stdin, terminal and cwd. Direct invocation SHALL accept explicit modes; unset or empty effective mode selects OpenCode's provider default or setup guidance. Saved worktree scope applies only to session launches: host management commands (`--container-toolchain`, `--container-mirror`) reach the wrapper with unchanged arguments.

#### Scenario: New terminal and workspace
- **WHEN** the user invokes the managed launcher in a new terminal from a separate workspace
- **THEN** the saved network, profile, state, service, CA, workspace-scope and approval choices apply without modifying shell startup files
- **AND** the current directory determines the mounted workspace and container working directory

#### Scenario: Explicit environment overrides
- **WHEN** a supported runtime variable is explicitly present in the launch environment
- **THEN** its value, including an empty value, takes precedence over the saved default
- **AND** the effective configuration still passes existing conflict, privacy and enforcement checks

#### Scenario: Unsafe or malformed preferences
- **WHEN** managed preferences are untrusted, invalid or use an unsupported schema
- **THEN** the launcher fails before image operations or container creation without evaluating their contents as shell code

#### Scenario: Invoked dispatcher or alias is writable
- **WHEN** an invocation uses a dispatcher copy or a symlink chain with any entry inside a writable workspace or state mount
- **THEN** launch fails before application execution even if the configured command and final symlink target are protected
- **AND** relative paths and dot-dot components are interpreted with filesystem symlink semantics

#### Scenario: Legacy managed dispatcher needs migration
- **WHEN** an old managed dispatcher cannot identify its actual invocation path to the installed helper
- **THEN** normal launch fails with setup guidance while help and setup remain available
- **AND** setup atomically upgrades the recognized dispatcher without overwriting unrelated command files

#### Scenario: Saved mode supplies launch configuration
- **WHEN** a validated managed launcher supplies saved offline, mirror, provider or unrestricted mode and there is no network environment override
- **THEN** the wrapper uses that mode instead of its default
- **AND** existing mode-specific readiness and qualification checks still determine whether an application can start

#### Scenario: Empty network override is not replaced
- **WHEN** an operator explicitly sets `OPENCODE_CONTAINER_NETWORK` to an empty value for a managed launch whose saved mode is unrestricted
- **THEN** the empty value overrides the saved mode and the wrapper applies OpenCode's provider admission rule
- **AND** it does not silently restore the saved unrestricted mode

#### Scenario: Explicit direct operator workflow
- **WHEN** an operator invokes the wrapper directly with a valid nonempty network mode and its required configuration
- **THEN** it proceeds through existing runtime checks without requiring managed preferences
- **AND** mode selection alone does not authorize maintenance or restricted qualification

#### Scenario: Toolchain command with the saved worktree scope
- **WHEN** setup saved the worktree scope and the operator runs the managed launcher with `--container-toolchain list`, on Linux or through the Windows entry
- **THEN** the toolchain command lists the library and no session starts
- **AND** a session started by the same launcher still mounts the parent of the current directory

#### Scenario: Mirror command with the saved worktree scope
- **WHEN** setup saved the worktree scope and the operator invokes `--container-mirror add` through the managed launcher
- **THEN** the management command runs on the host and validates the import against the effective widened workspace and state mounts

### Requirement: Credential-preserving authentication assistance
In modes using provider authentication, setup SHALL offer the profile's API-key methods and SHALL NOT copy credentials, collect or persist API keys or tokens in setup preferences, or call a model. Authentication SHALL use the chosen installed sandbox and preserve its selected network and CA policies. Mirror and offline modes SHALL skip authentication assistance and report authentication as not applicable.

#### Scenario: API key unavailable
- **WHEN** an API-key method is selected but its variable is not set
- **THEN** sandbox preparation can complete with authentication explicitly pending and instructions for supplying the key through the existing runtime mechanism
- **AND** no paid model request is made automatically

#### Scenario: Method names the forwarded key
- **WHEN** the operator selects `anthropic`, `openai`, `openrouter` or `opencode-zen`
- **THEN** setup saves the matching protected profile and names `ANTHROPIC_API_KEY`, `OPENAI_API_KEY`, `OPENROUTER_API_KEY` or `OPENCODE_API_KEY` as the next authentication action
- **AND** it publishes no port and adds no host-network exception for a browser callback

#### Scenario: Mirror mode skips authentication assistance
- **WHEN** setup runs in mirror mode
- **THEN** it offers no authentication method, asks for no key, and reports authentication as not applicable

### Requirement: Provider residual exfiltration acknowledgement
When provider mode is selected, setup SHALL show a residual-exfiltration notice naming allowed hosts before authentication questions and require explicit unstored acknowledgement. When mirror mode is selected, setup SHALL explain that approved upstreams can observe permitted request paths and timing and require explicit unstored acknowledgement. Declining either notice SHALL return to the network-mode choice without silently substituting another mode.

#### Scenario: Operator acknowledges the notice
- **WHEN** the operator selects provider mode and acknowledges the notice
- **THEN** setup continues with the authentication question
- **AND** the setup plan and saved preferences are otherwise unchanged

#### Scenario: Operator declines the notice
- **WHEN** the operator selects provider mode and declines the acknowledgement
- **THEN** setup asks for the network mode again, with no mode silently substituted
- **AND** no installation, image or state mutation has occurred

#### Scenario: Rerun or non-provider mode
- **WHEN** setup is rerun with saved provider mode, or offline or unrestricted mode is selected
- **THEN** a provider selection asks for the acknowledgement again
- **AND** offline and unrestricted selections do not show the provider notice

#### Scenario: Operator acknowledges the mirror notice
- **WHEN** the operator selects mirror mode and acknowledges its visibility notice
- **THEN** setup continues without authentication questions and records no acknowledgement flag

#### Scenario: Operator declines the mirror notice
- **WHEN** the operator selects mirror mode and declines its acknowledgement
- **THEN** setup asks for the network mode again before mutating installation, image or state resources

### Requirement: Setup without a launch service offers only unrestricted networking
Before asking for the network mode, setup SHALL check, read-only, whether a same-host Unix launch service answers at `CONTAINER_HOST`, the saved endpoint or the default endpoint, and whether a usable systemd user manager could start one. When neither holds, setup SHALL offer only unrestricted networking, explain why and require explicit confirmation.

#### Scenario: Host without systemd user manager or service
- **WHEN** setup runs where no launch service answers and `systemctl --user` is missing or fails, as in a Podman machine distribution on WSL
- **THEN** setup states that offline, mirror and provider networking need a same-host service and that none is available or startable
- **AND** it asks for explicit confirmation of unrestricted networking and saves the local engine as the launch endpoint

#### Scenario: Local endpoint leaves CONTAINER_HOST unset
- **WHEN** the saved launch endpoint is the local engine
- **THEN** the smoke check and managed launches run Podman without `CONTAINER_HOST`, and the launcher treats an empty `CONTAINER_HOST` or `CONTAINER_CONNECTION` as unset, because Podman treats a set variable as a remote context even when it is empty

#### Scenario: Confirmation declined
- **WHEN** the user declines unrestricted networking in that situation
- **THEN** setup ends with status 1 without changes and explains how to make a service available: start a same-host Podman service, or set `CONTAINER_HOST` to its Unix endpoint, then rerun setup

#### Scenario: Saved restricted mode without a service
- **WHEN** setup is rerun with saved offline or mirror networking and no service is reachable or startable any longer
- **THEN** setup does not propose the saved restricted mode, states that it cannot be kept, and changes to unrestricted only after explicit confirmation

#### Scenario: Service reachable or startable
- **WHEN** a launch service answers at one of the checked endpoints, or a usable systemd user manager exists
- **THEN** setup offers every mode the profile allows, as before

#### Scenario: Explanation names no runtime directory
- **WHEN** setup explains how to make a service available
- **THEN** the explanation refers to the setup guide and names no socket path derived from `XDG_RUNTIME_DIR`
