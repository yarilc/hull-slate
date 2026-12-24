# container-launcher Specification

## Purpose

Provide predictable rootless container startup, transparent CLI invocation, and a lifecycle that preserves session ownership and termination behavior.

## Requirements

### Requirement: Image name override
`<P>_IMAGE` SHALL select the image used for inspection, build and session creation. When it is unset or empty, the wrapper SHALL use the profile's agent image at `:latest`. A value containing whitespace or control characters SHALL stop with status 1 before engine queries.

#### Scenario: Default image
- **WHEN** `<P>_IMAGE` is unset
- **THEN** the wrapper inspects, builds when missing under maintenance authorization, and runs the profile's agent image at `:latest`

#### Scenario: Custom image name
- **WHEN** `<P>_IMAGE` names a valid custom image and maintenance is authorized
- **THEN** the wrapper inspects, builds and runs exactly that name

### Requirement: Verified launch engine
After ordinary launch configuration is admitted, the wrapper SHALL verify that the engine used for image operations and container launch reports Linux and rootless operation. Failed or unrecognized verification SHALL stop before image inspection, build, or container creation. Every read-only engine query (`info`, `version`, `ps`, image and container existence and inspection, the session container engine's readiness query) SHALL be bounded by a timeout; `create`, `start`, `build` and `pull` SHALL NOT be. Setup SHALL verify the engine after approved user-service preparation and before image operations or smoke container creation. Help and missing-installation refusal SHALL require no engine query.

#### Scenario: Local rootless engine without delegation
- **WHEN** local Podman reports Linux and rootless operation
- **THEN** engine verification succeeds without requiring or exposing any Podman API socket

#### Scenario: Engine cannot be verified
- **WHEN** engine verification fails or reports rootful, non-Linux, empty, or malformed results
- **THEN** the wrapper exits nonzero with an actionable engine error before image operations or launch

#### Scenario: Setup can diagnose missing prerequisites
- **WHEN** interactive setup is requested before Podman or its required user service is usable
- **THEN** it can diagnose prerequisites and offer permitted user-service preparation without normal session preflight
- **AND** no image operation or container creation occurs until the selected engine passes verification

#### Scenario: Unconfigured invocation does not need an engine
- **WHEN** an ordinary offline invocation runs from a checkout without a protected installation and Podman is missing or unavailable
- **THEN** the wrapper reports the setup-required diagnostic without querying an engine

#### Scenario: Stalled engine query
- **WHEN** a read-only engine query does not answer
- **THEN** the wrapper stops after the query timeout with the query's diagnostic and creates no container

### Requirement: Leftover delegation opt-in is refused
An exact `HULL_SLATE_PODMAN=1` in the launch environment SHALL stop every session launch and build-only operation, in every network mode, before any engine query or image operation. The diagnostic SHALL state that host Podman delegation was removed. It SHALL direct the operator to add needed images as toolchains and to unset the variable. Other values of the variable, and the former socket override, SHALL be ignored.

#### Scenario: Unrestricted launch with the old opt-in
- **WHEN** an operator starts an unrestricted session with `HULL_SLATE_PODMAN=1`
- **THEN** the wrapper exits nonzero before querying an engine, names the variable, and points to image toolchains and `docs/toolchains.md`

#### Scenario: Other values
- **WHEN** `HULL_SLATE_PODMAN` is empty or `0`, or `HULL_SLATE_PODMAN_SOCKET` is set
- **THEN** the launch proceeds as if the variables were unset, and no Podman socket is mounted

#### Scenario: Help and toolchain commands
- **WHEN** `--hull-help` or `--hull-toolchain list` runs with `HULL_SLATE_PODMAN=1`
- **THEN** the command succeeds unchanged

### Requirement: A released name is created once more
When create fails without publishing a container ID and the engine then reports the name absent, the wrapper SHALL create the same name once more within its bounded attempts. A second such failure for that name SHALL be reported with that attempt's diagnostics and status. A name the engine cannot confirm absent, because the lookup timed out or failed, SHALL NOT be retried. A name whose ownership lookup fails SHALL count as released only when a second existence lookup reports it absent.

#### Scenario: Colliding container removed before the lookup
- **WHEN** create fails because another session's container holds the name, and that container is removed before the wrapper's existence lookup
- **THEN** the wrapper creates the same name once more and starts the session, without deleting another container

#### Scenario: Failure unrelated to the name
- **WHEN** create fails for the same name twice without publishing an ID, and the name is absent after each failure
- **THEN** the wrapper has run create exactly twice and reports the second attempt's diagnostics once, with its status

#### Scenario: Name taken again before the retry
- **WHEN** the second create of a released name fails and the name now holds another session's container
- **THEN** the wrapper tries the next numeric name

#### Scenario: Existence lookup fails
- **WHEN** create fails and the existence lookup times out or exits with an engine error
- **THEN** the wrapper reports the create failure with its status after one create

#### Scenario: Name removed between the lookups
- **WHEN** create fails, the existence lookup finds the name, its ownership lookup fails, and a second existence lookup reports the name absent
- **THEN** the wrapper creates the same name once more

### Requirement: Bounded session shutdown
After a setup failure, session signal, or application exit, wrapper shutdown SHALL finish within a 20-second overall budget shared by the agent container, proxy containers, transport endpoints, configuration, and local clients. Only resources with confirmed session ownership SHALL be removed. Signal shutdown SHALL allow at most five seconds for graceful application exit before attempting forced removal. Engine control calls and local client termination/reaping SHALL be bounded within that budget. Cleanup failures SHALL be reported without replacing the primary application or signal exit status.

#### Scenario: Application ignores the forwarded signal
- **WHEN** a running application ignores TERM, INT, or HUP forwarded by the wrapper
- **THEN** the wrapper waits no longer than the graceful allowance and attempts forced removal of only its own container
- **AND** it returns 143 for TERM, 130 for INT, or 129 for HUP within the shutdown budget

#### Scenario: Engine control call stalls
- **WHEN** a shutdown signal, ownership-recovery, or removal call stalls
- **THEN** the wrapper bounds that call and any subsequent local-client wait within the overall shutdown budget
- **AND** it reports incomplete cleanup without claiming the remote container was removed

#### Scenario: Cleanup fails after application exit
- **WHEN** an application exits with status 0, a nonzero status, or 125 and cleanup fails or times out
- **THEN** the wrapper retains that exact application exit status
- **AND** stderr identifies the cleanup failure and available session/container identity

#### Scenario: Repeated signals do not extend shutdown
- **WHEN** additional TERM, INT, or HUP signals arrive after shutdown has started
- **THEN** they do not restart the deadline or recursive cleanup
- **AND** the first terminal signal determines the signal exit status

#### Scenario: Ordinary session duration is unrestricted
- **WHEN** a healthy application or image build runs longer than the shutdown budget without a shutdown event
- **THEN** the wrapper does not terminate it because of the shutdown policy

#### Scenario: Network cleanup shares the deadline
- **WHEN** setup fails or shutdown encounters stalled proxy or transport cleanup
- **THEN** ownership recovery, container removal, and local cleanup share one deadline without replacing the primary exit status
- **AND** diagnostics identify any owned resource whose removal could not be confirmed

### Requirement: Consistent restricted prerequisite decisions
Wrapper startup and interactive setup SHALL use the same protected platform eligibility rules and diagnostic categories. Malformed or unavailable engine/platform evidence SHALL fail closed. The shared rules SHALL preserve launch endpoint verification and SHALL NOT reject SELinux/AppArmor merely for being enabled.

#### Scenario: Setup and direct wrapper receive the same evidence
- **WHEN** setup and direct restricted startup inspect equivalent host and engine evidence
- **THEN** they agree on capability eligibility and identify the same failed prerequisite
- **AND** setup additionally requires candidate qualification before activation while ordinary startup requires current qualification

### Requirement: Extra variables forwarded by name
`HULL_SLATE_ENV_VARS` SHALL list host variable names, separated by whitespace, to forward into the session by name, never by value. An invalid name SHALL stop the launch before any engine or state operation. Unset or empty variables SHALL NOT be forwarded. Reserved names SHALL be skipped with one notice each.

#### Scenario: Listed variable reaches the session
- **WHEN** `HULL_SLATE_ENV_VARS="GH_TOKEN"` is set and `GH_TOKEN` has a value
- **THEN** the session receives `GH_TOKEN` by name and the value is absent from engine arguments

#### Scenario: Names reserved by mode
- **WHEN** the list names a variable the launcher or agent part sets, a proxy, CA or restricted setting in a restricted mode, or in provider mode another method's credential variable
- **THEN** that name is skipped with a notice

#### Scenario: Reserved or invalid name
- **WHEN** the list names `HOME`, or names `HTTPS_PROXY` in offline mode
- **THEN** that name is skipped with a notice and the session starts
- **AND** a name such as `1BAD` stops the launch before any engine query

### Requirement: First-user setup and migration guidance
`README.md`, wrapper help, and linked platform guides (`docs/linux.md`, `docs/macos.md`, `docs/windows.md`) SHALL identify `--hull-setup` (or `--hull-install` on Windows) as the first step, explain adding `~/.local/bin` to `PATH` and using the managed command, state the profile's default mode: offline without authentication methods and provider with them, and document explicit `unrestricted` direct checkout invocations.

#### Scenario: User follows first-run guidance
- **WHEN** a new user reads wrapper help or `README.md`
- **THEN** concise Quick Start instructions show how to prepare `PATH`, run setup, and start sessions with the managed command
- **AND** explain that an offline session has no external network and no unrestricted fallback is automatic

#### Scenario: Operator migrates an existing direct invocation
- **WHEN** an operator reads the direct-invocation guidance in `docs/linux.md` (linked from `README.md`)
- **THEN** it gives explicit `unrestricted` examples, including separately authorized maintenance, and states that a direct offline invocation needs a protected installation
- **AND** it does not imply that mode selection proves restricted readiness

### Requirement: Hardening controls are documented
Wrapper help and `docs/security.md` (linked from `README.md`) SHALL document:
- the budget variables, their defaults and accepted formats;
- the process rlimit fallback, its per-session scope, the condition under which it applies, and that memory and CPU have no fallback;
- the lifetime variable;
- the unsafe-workspace override and the refused directories;
- that capabilities are dropped in every mode.

Help SHALL remain side effect free.

#### Scenario: Operator reads wrapper help
- **WHEN** the operator runs `--hull-help`
- **THEN** the output lists `HULL_SLATE_MEMORY_LIMIT`, `HULL_SLATE_CPU_LIMIT`, `HULL_SLATE_PIDS_LIMIT`, `HULL_SLATE_RUN_TIMEOUT` and `HULL_SLATE_ALLOW_UNSAFE_WORKSPACE` with their defaults
- **AND** no engine query or state creation occurs

#### Scenario: Operator reads about the process rlimit fallback
- **WHEN** the operator reads `docs/security.md` or wrapper help
- **THEN** it states that, without the `pids` controller, the process budget is enforced through the process rlimit per session when the host counts it per container
- **AND** it states that the usable process count is slightly below the budget because of container startup tasks

### Requirement: Minimal image build context
Automatic and explicit image builds SHALL exclude repository metadata, local credentials and state, caches, and unrelated project files from the build context. The build recipe and explicitly required build inputs SHALL remain available. This filtering SHALL apply when the wrapper is invoked through a symlink or outside its repository.

#### Scenario: Sensitive and unrelated files are excluded
- **GIVEN** a synthetic build context contains Git metadata, configuration state, isolated state, environment files, caches, and an unrelated nested file
- **WHEN** the repository's build-context filtering is applied
- **THEN** those files are unavailable to build instructions consuming the context
- **AND** the Containerfile remains available

#### Scenario: Both wrapper build paths use the filter
- **WHEN** an absent image triggers an automatic build or `--hull-build` requests a refresh from another working directory
- **THEN** both builds use the filtered context beside the resolved wrapper script
- **AND** build failures retain their existing status and prevent launch

### Requirement: Missing offline installation directs to setup
When an ordinary launch in offline mode or in the profile's default mode runs from a location without a protected installation, the wrapper SHALL exit with status 1 and an English stderr message naming `--hull-setup` and the explicit `unrestricted` alternative. This refusal SHALL precede engine queries, state creation and image/resource operations, and SHALL NOT prompt or run setup.

#### Scenario: First invocation from a checkout
- **WHEN** the wrapper is invoked from its repository checkout without a network mode, interactively or with redirected input
- **THEN** it returns status 1 with the setup-required stderr message and no stdout
- **AND** it creates no state or runtime resources and performs no engine or image operation

#### Scenario: Build and shell options cannot bypass setup
- **WHEN** such an invocation uses shell, build or worktree options, including combinations with `HULL_SLATE_MAINTENANCE=1`
- **THEN** it receives the same setup-required refusal before state creation or engine operations
- **AND** maintenance consent does not select a runtime mode

#### Scenario: Dedicated entry points remain reachable
- **WHEN** help, interactive setup or the standalone qualification operation is requested without a network mode
- **THEN** that entry point retains its own argument, terminal, prerequisite and enforcement checks
- **AND** help still takes precedence and qualification still cannot execute a supplied command

### Requirement: Old option names have no special meaning

The launcher SHALL treat only `--hull-` options as its own. An argument that starts with `--container-` SHALL reach the session command unchanged, like any other argument, and SHALL NOT start setup, help, build or another launcher action.

#### Scenario: Old setup option

- **WHEN** an operator runs `hull-slate --container-setup`
- **THEN** no setup runs, and the session receives `--container-setup` as its argument

### Requirement: Optional session lifetime limit
`HULL_SLATE_RUN_TIMEOUT` SHALL set the native engine lifetime of the agent container in whole seconds. When it is unset, empty or `0`, no lifetime limit SHALL apply. Any other value that is not a positive decimal integer SHALL fail with status 1 before engine queries. The limit SHALL be independent of the 20-second shutdown budget.

#### Scenario: Lifetime disabled by default
- **WHEN** `HULL_SLATE_RUN_TIMEOUT` is unset
- **THEN** the agent container is created without a lifetime limit

#### Scenario: Lifetime expires
- **WHEN** `HULL_SLATE_RUN_TIMEOUT=60` is set and the application is still running after 60 seconds
- **THEN** the engine stops the agent container
- **AND** the wrapper prints a stderr notice that the session lifetime limit was reached
- **AND** the wrapper exits with the engine client's status (255 on the measured Podman 4.9.3 server), then cleans up owned resources within the shutdown budget

#### Scenario: Session ends before the limit
- **WHEN** the application exits before the limit
- **THEN** the wrapper propagates its exit status unchanged and prints no lifetime notice

#### Scenario: Invalid lifetime value
- **WHEN** `HULL_SLATE_RUN_TIMEOUT` is negative, fractional or non-numeric
- **THEN** the wrapper exits with status 1 and names the variable before any engine query or state creation

### Requirement: Owned container lifecycle
Concurrent sessions SHALL reserve distinct workspace-index names without removing another session's container. The wrapper SHALL clean up only its own container, propagate its process exit code, and forward INT, TERM, and HUP. Naming collisions SHALL be retried within a bounded limit; unrelated creation failures SHALL retain their diagnostics and status. A failed create whose name holds this session's own container SHALL never count as a collision: that container SHALL be removed, or reported as unresolved. Interruption during creation SHALL retain recoverable evidence of session ownership. Each create attempt SHALL set `CONTAINER_NAME` to the reserved name and run with stdin from `/dev/null`; unrestricted sessions SHALL run with `--init`.

#### Scenario: Name collision
- **WHEN** another session reserves the candidate name between enumeration and creation
- **THEN** the wrapper retries a different numeric name without deleting the other container

#### Scenario: Application exits with an engine-like status
- **WHEN** the started application exits with status 125
- **THEN** the wrapper returns 125 and cleans up its own container without treating the application exit as a name collision

#### Scenario: Interrupted session
- **GIVEN** the engine remains reachable for signal delivery and removal
- **WHEN** the wrapper receives INT, TERM, or HUP while attached
- **THEN** it forwards the signal, terminates with the corresponding signal status, and cleans up its owned container
- **AND** shutdown follows the bounded-shutdown contract

#### Scenario: Unrelated creation failure
- **WHEN** container creation fails without a name collision
- **THEN** the wrapper reports the original failure and removes no unrelated containers

#### Scenario: Interrupted creation has recoverable ownership
- **GIVEN** the engine creates a container for this session before the create client returns its ID
- **WHEN** the wrapper receives INT, TERM, or HUP during creation
- **THEN** it attempts bounded recovery and removal using evidence identifying that session's container
- **AND** it does not start the application after the interruption or remove an unrelated container by workspace name

#### Scenario: Own container behind a failed create
- **WHEN** create fails without publishing an ID and the engine reports this session's ownership label for the name
- **THEN** the wrapper returns the create status without retrying and removes that container

#### Scenario: Session name inside the container
- **WHEN** an unrestricted session starts as `<prefix>-3`
- **THEN** it runs with `--init` and `CONTAINER_NAME=<prefix>-3`

### Requirement: Predictable image operations
The wrapper SHALL build an absent image and refresh it on `--hull-build` only with explicit `HULL_SLATE_MAINTENANCE=1`, using the Containerfile beside the resolved wrapper script. Without that exact authorization, a required build SHALL fail with maintenance guidance before image acquisition or build. Runtime network mode SHALL NOT grant maintenance authority or imply filtering of host image pulls or build RUN steps. An image-inspection error other than absence SHALL fail without starting a build or container. Build failures SHALL stop launch and preserve the failure status. A build SHALL first pull any missing exact `FROM` base, then run `podman build --pull=never --format docker` without a timeout and with stdin from `/dev/null`, passing a trusted host CA bundle only as the `build-ca` build secret. Every image SHALL carry a `build-inputs-hash` label over its build inputs; a launch SHALL refuse an image whose label does not match the current inputs, with rebuild guidance. `--hull-build` with no application argument SHALL validate every launch setting, build, and exit without a session; `--hull-git-worktree` and `--hull-shell` do not count as application arguments. An image name with whitespace or control characters SHALL be refused before any engine operation.

#### Scenario: Image absent from an external workspace
- **WHEN** the wrapper is invoked through a symlink outside its repository with explicit unrestricted mode, the image is absent, and maintenance is explicitly authorized
- **THEN** it builds using the Containerfile beside the physical wrapper script

#### Scenario: Inspection failure
- **WHEN** image inspection reports an engine error rather than absence
- **THEN** the wrapper exits nonzero without attempting a build or launch

#### Scenario: Explicit build fails
- **WHEN** `--hull-build` is requested with explicit maintenance authorization and the build fails
- **THEN** the wrapper returns the build failure status without creating a session container

#### Scenario: Build requires separate authorization
- **WHEN** an image is absent or `--hull-build` is requested without exact maintenance authorization
- **THEN** the wrapper exits before any pull or build with guidance for an operator maintenance invocation
- **AND** unrestricted runtime mode does not implicitly authorize that build

#### Scenario: Restricted setup gates build
- **WHEN** an offline invocation, including the default mode, lacks a protected installation or carries a leftover exact `HULL_SLATE_PODMAN=1`
- **THEN** startup fails before image build even with maintenance authorization

#### Scenario: Build-only operation
- **WHEN** `--hull-build` is given with maintenance authorization and no application argument, also together with `--hull-git-worktree`
- **THEN** the wrapper validates its settings, builds the image and exits with the build status without creating a container
- **AND** an invalid setting, such as a leftover delegation opt-in, stops it before the build

#### Scenario: Stale image
- **WHEN** the Containerfile or another build input changed after the image was built
- **THEN** a launch without `--hull-build` stops before creation and names the rebuild command

### Requirement: Qualification binds agent hardening settings
The qualification identity of a restricted installation SHALL include:
- the agent capability and no-new-privileges settings.
- the selected memory, CPU and process budgets.
- the set of agent and proxy budgets actually enforced, as determined by the controllers the engine delegates.
- the mechanism enforcing each agent and proxy process budget: cgroup controller, process rlimit, or none.
- the session lifetime setting.

Different effective settings SHALL require new qualification evidence before application execution.

#### Scenario: Budget changed after qualification
- **WHEN** a restricted installation was qualified with default budgets and the operator launches with `HULL_SLATE_PIDS_LIMIT=1024`
- **THEN** the managed bootstrap qualifies the effective 1024-process budget before the session starts

#### Scenario: Qualification with matching settings
- **WHEN** the operator qualifies and launches with the same budgets and lifetime
- **THEN** the qualification check accepts the report

#### Scenario: Controller delegation changed after qualification
- **WHEN** an installation was qualified while `cpu` was not delegated and the engine later delegates `cpu`
- **THEN** the previous report does not qualify the new enforcement configuration and startup requires a new successful gate

#### Scenario: Process budget mechanism changed after qualification
- **WHEN** an installation was qualified with the agent process budget on the process rlimit fallback and the engine later delegates `pids`
- **THEN** the previous report does not qualify the new enforcement configuration and startup requires a new successful gate

### Requirement: Restricted launches require current local qualification
Before offline, mirror or provider application execution, the wrapper SHALL validate a protected successful report matching the effective launch inputs and current Linux boot. A protected managed launch SHALL run the fixed qualification gate if matching evidence is absent. Outside managed bootstrap, absent evidence SHALL require setup or explicit qualification as applicable. Per-launch enforcement checks remain mandatory.

#### Scenario: Changed environment or artifacts
- **WHEN** a managed restricted launch has a different eligible boot, engine, code, image, mode, policy or hardening identity
- **THEN** the bootstrap runs the credential-free gate using the effective identity and starts the application only after it succeeds
- **AND** the current report identifies what actually passed

#### Scenario: No matching report for a direct manual launch
- **WHEN** an operator starts a manually prepared restricted installation with no current report outside the managed bootstrap
- **THEN** startup stops with qualification guidance before application execution

#### Scenario: Missing prerequisites or unsafe evidence
- **WHEN** required prepared assets are missing or ineligible, the qualification report path is unsafe, or an existing report for the current identity is invalid
- **THEN** startup fails before application execution with a diagnostic and no unrestricted fallback
- **AND** bootstrap does not repair permissions or replace unsafe evidence

#### Scenario: Gate fails during bootstrap
- **WHEN** a managed restricted launch cannot complete all mandatory gate checks for its effective identity
- **THEN** startup reports the failed qualification, cleans up owned gate resources, and never starts the application

#### Scenario: No restricted session is requested
- **WHEN** the operator invokes help, a host management command that starts no session, or an unrestricted session
- **THEN** startup does not run restricted qualification

#### Scenario: Concurrent launches require the same evidence
- **WHEN** two managed launches need new reusable evidence for the same identity in the same release
- **THEN** one runs the gate at a time and the other checks for its successful report before running a gate of its own

#### Scenario: Matching evidence
- **WHEN** a trusted complete report matches the effective restricted workflow and all per-launch enforcement checks pass
- **THEN** the requested application can start with its existing argument, stdin, terminal and exit-status semantics
- **AND** a locally qualified combination without recorded full acceptance is visibly identified as not release-measured

#### Scenario: Explicit qualification operation
- **WHEN** the operator invokes the dedicated qualification operation without a current report
- **THEN** only the protected gate fixtures run through normal confinement and resource preparation
- **AND** no supplied application command or writable fixture can execute through the report-check exception

#### Scenario: Default mode reaches the qualification check
- **WHEN** a launch leaves `<P>_NETWORK` unset
- **THEN** the qualification check and every Python helper use the mode the launcher resolved from the profile

### Requirement: Safe temporary staging directories
Temporary staging directories created by the launcher or setup (`session_dir`, `build_ca_stage`) SHALL NOT contain option-delimiter characters (`:`, `,`, CR, LF) and SHALL NOT overlap the workspace mount or agent-writable state directories. An unsafe `TMPDIR` SHALL fail before staging files or creating containers.

#### Scenario: TMPDIR overlaps workspace
- **WHEN** `TMPDIR` resolves inside the workspace mount or an agent-writable state directory
- **THEN** the launcher refuses the launch before writing `agent.args`, `engine.args`, or CA staging files

#### Scenario: TMPDIR contains volume or secret delimiters
- **WHEN** `TMPDIR` contains `:` or `,`
- **THEN** the launcher or setup refuses the operation before invoking `podman create`, `podman run`, or `podman build --secret`

### Requirement: Shutdown prerequisite and user guidance
The wrapper SHALL check for GNU coreutils `timeout` before session creation and fail with an actionable prerequisite diagnostic when it is unavailable. Wrapper help and documentation SHALL describe the bounded shutdown deadlines, signal statuses, owned-only cleanup and manual recovery when the engine is unavailable. Help SHALL remain available without Podman, timeout or state creation.

#### Scenario: Timeout unavailable
- **WHEN** a session would start but coreutils `timeout` is unavailable
- **THEN** the wrapper fails before container creation with an actionable prerequisite diagnostic

#### Scenario: Help without lifecycle tools
- **WHEN** wrapper help is requested without Podman or timeout
- **THEN** help succeeds without state or engine side effects and describes shutdown behavior

### Requirement: Side effect free wrapper help
`--hull-help` SHALL display wrapper options and environment controls successfully without requiring Podman, creating state, or performing engine or image operations.

#### Scenario: Help without prerequisites
- **WHEN** wrapper help is requested with Podman unavailable and invalid runtime configuration
- **THEN** help succeeds without creating directories or contacting an engine

### Requirement: Signals reach the session once
The attached engine client SHALL NOT proxy signals to the container. The wrapper's own shutdown SHALL be the only path that forwards INT, TERM and HUP, so the application receives one signal per event, and the bounded-shutdown contract applies.

#### Scenario: Process-group signal without a terminal
- **WHEN** a TERM is sent to the wrapper's process group during a session without a TTY
- **THEN** the application receives TERM once, and the wrapper returns 143 after cleanup

#### Scenario: Attach options
- **WHEN** the wrapper starts and attaches to its container
- **THEN** the attach command disables signal proxying

### Requirement: Single-record launch verification response
Launch-engine verification SHALL accept exactly one valid response record, with no terminator or one final LF. Additional records, including empty records or extra trailing LF characters, and any CR character SHALL fail before image operations or container creation. Capture SHALL preserve record boundaries and command failure status; successful-looking output from a failed query SHALL NOT verify the engine. The same capture SHALL serve every read-only engine query.

#### Scenario: Normal response terminator
- **WHEN** a successful engine query emits one valid response with no final LF or exactly one final LF
- **THEN** launch-engine verification accepts the response

#### Scenario: Additional blank or nonblank records
- **WHEN** the engine query emits a valid first record followed by a blank record, additional nonblank record, or multiple trailing LF characters
- **THEN** startup fails with an invalid-engine-response diagnostic before image inspection, build, or creation

#### Scenario: Query fails after emitting valid data
- **WHEN** the engine query emits valid-looking output but exits nonzero
- **THEN** startup fails with the engine-query diagnostic and performs no image operation or launch

#### Scenario: Carriage return in a response
- **WHEN** an engine query response contains a CR character
- **THEN** startup fails with the invalid-response diagnostic

### Requirement: Supported launch contexts
The wrapper SHALL support local Podman and an explicit same-host absolute Unix `CONTAINER_HOST` with a socket pathname beyond `/`. It SHALL reject named connections, TCP/SSH endpoints, implicit remote contexts, and pathless Unix endpoints; malformed explicit endpoints SHALL fail before any engine query. Documentation SHALL require bind sources and build paths to exist at their original absolute host paths.

#### Scenario: Explicit same-host Unix service
- **WHEN** the wrapper runs inside a container using an explicit Unix service endpoint on the same host
- **THEN** it supports launch after engine verification and preserves absolute bind paths

#### Scenario: Unsupported context
- **WHEN** `CONTAINER_CONNECTION` is nonempty, `CONTAINER_HOST` uses TCP/SSH, or the engine reports remote operation without an explicit Unix endpoint
- **THEN** startup fails before image operations with supported-context guidance

#### Scenario: Unix endpoint lacks a socket pathname
- **WHEN** `CONTAINER_HOST` is `unix://`, `unix:///`, or names only slash characters after the scheme
- **THEN** startup fails with an absolute socket-path diagnostic before querying Podman or performing image operations
- **AND** the rejection applies whether or not the session would get a container engine

#### Scenario: Relative Unix endpoint
- **WHEN** `CONTAINER_HOST` is a Unix endpoint with a relative path
- **THEN** startup fails before querying Podman with guidance to use an absolute socket pathname

#### Scenario: Help ignores invalid launch configuration
- **WHEN** `--hull-help` is requested with a pathless Unix endpoint
- **THEN** help succeeds without contacting an engine or creating state

### Requirement: Transparent invocation and terminal handling
The wrapper SHALL start the session's application with the selected mounts and identity, forward its arguments preserving order, spaces and empty values, and enter the protected bootstrap in restricted modes before untrusted initialization. `--hull-shell` SHALL start Bash with the remaining arguments in every mode. It SHALL preserve stdin and allocate a TTY only when stdin and stdout are terminals. The session SHALL receive `USER`, `EDITOR=nano`, `VISUAL=nano` and the scenarios' variables.

#### Scenario: Pipeline invocation
- **WHEN** the wrapper is invoked with redirected stdin and session arguments containing spaces or empty values
- **THEN** stdin and arguments reach the session application unchanged without mandatory TTY allocation

#### Scenario: Interactive session
- **WHEN** stdin and stdout are terminals
- **THEN** the wrapper allocates a TTY and forwards an existing `TERM` by name

#### Scenario: Shell invocation
- **WHEN** the wrapper is invoked with `--hull-shell`, arguments and input
- **THEN** Bash receives the remaining arguments and input unchanged, and the wrapper returns Bash's exit status

#### Scenario: Bootstrap rejects preparation
- **WHEN** restricted-mode bootstrap validation or confinement fails
- **THEN** it exits nonzero without executing the application or a session-controlled initialization hook
- **AND** the wrapper preserves that failure, reports the enforcement stage on stderr, and removes owned setup resources

#### Scenario: Target WSL enforcement
- **WHEN** the session runs on the measured WSL x86_64 target or a locally qualified native Linux/WSL2 x86_64 installation with usable Landlock ABI >= 3 and standard OCI policy
- **THEN** bootstrap preparation supports that ABI without requiring a kernel upgrade or ABI-9 features
- **AND** both required enforcement layers must install before application initialization

#### Scenario: Guarded pipeline and terminal
- **WHEN** a supported restricted session receives piped input or an interactive terminal
- **THEN** the bootstrap preserves empty/spaced arguments, input/terminal behavior, signals and exit status
- **AND** bootstrap diagnostics do not contaminate session stdout

#### Scenario: Locale and proxy forwarding
- **WHEN** the host sets `LANG`, `HTTPS_PROXY` and `EDITOR=vim`
- **THEN** an unrestricted session receives `LANG` and `HTTPS_PROXY` by name and `EDITOR=nano`
- **AND** an offline session receives `LANG` but not `HTTPS_PROXY`

#### Scenario: Environment forwarded by name
- **WHEN** the host sets `TERM`, `COLORTERM`, `LANG`, `LC_ALL`, and in unrestricted mode the proxy variables, or `HULL_SLATE_ENV_VARS` lists a credential variable in unrestricted mode
- **THEN** the session receives those nonempty values by name, restricted modes never forward host proxy or CA variables, and offline and unrestricted sessions forward no credential variable unless `HULL_SLATE_ENV_VARS` lists it in unrestricted mode
- **AND** the session receives `USER`, `EDITOR=nano` and `VISUAL=nano`

### Requirement: Unenforced budgets are announced
Each launch, setup plan and setup smoke SHALL print one notice per unenforced budget, naming the budget, its container (agent or proxy) and the reason: the missing cgroup controller, or a cgroup manager that applies no cgroup limits. A process budget enforced through the process rlimit fallback SHALL get one notice naming the budget, its container and the rlimit mechanism instead. They SHALL NOT ask for confirmation. When every budget is enforced by its cgroup controller, no notice SHALL be printed.

#### Scenario: CPU controller missing
- **WHEN** a session starts on an engine delegating only `memory` and `pids`
- **THEN** stderr shows a notice that the agent CPU budget is not enforced because the `cpu` controller is not delegated to the rootless engine
- **AND** the session starts without waiting for input

#### Scenario: All controllers delegated
- **WHEN** the engine delegates `cpu`, `memory` and `pids`
- **THEN** no budget notice is printed

#### Scenario: Engine with the cgroupfs manager
- **WHEN** a session starts on a rootless engine with the `cgroupfs` cgroup manager that reports `cpu`, `memory` and `pids`
- **THEN** stderr shows notices that the agent memory and CPU budgets are not enforced because the rootless engine uses the `cgroupfs` cgroup manager, which applies no cgroup limits
- **AND** the process budget notice names the process rlimit fallback, or the reason it was not applied

#### Scenario: Process budget on the rlimit fallback
- **WHEN** a session starts on an engine delegating `cpu` and `memory` but not `pids`, on a host that counts the process rlimit per container
- **THEN** stderr shows a notice that the agent process budget is enforced through the process rlimit because the `pids` controller is not delegated
- **AND** the notice states that the limit counts the session user's tasks, threads included
- **AND** no notice reports the agent process budget as unenforced

#### Scenario: Process rlimit fallback not applied
- **WHEN** a session starts without the `pids` controller on a host where per-container counting is not established
- **THEN** stderr shows a notice that the agent process budget is not enforced, naming the missing `pids` controller and why the rlimit fallback was not applied

### Requirement: Approval bypass preference validation
A profile's approval-bypass variable SHALL accept `0`, `1`, `true`, `false`, `yes`, `no` and empty, case-insensitively; other values SHALL fail first. Enabled SHALL affect only application approvals, never shell mode or qualification probes, and change no mounts, forwarding, delegation or hardening. Help documents it.

#### Scenario: Invalid value
- **WHEN** it has another value
- **THEN** launch fails before engine or state operations

### Requirement: Launch verification boundaries are documented
Wrapper help SHALL explain the absolute Unix `CONTAINER_HOST` path beyond `/`, one-record launch verification with no terminator or one final LF, and that extra records stop startup; `docs/linux.md` SHALL state the endpoint rule.

#### Scenario: Launch guidance
- **WHEN** help or `docs/linux.md` is read
- **THEN** the endpoint and response boundaries are stated

### Requirement: Workspace-index container names
The wrapper SHALL derive the name prefix from the physical launch directory with sanitization and fallback, list running and stopped containers, and start above the highest one-to-nine-digit decimal suffix; other suffixes SHALL be ignored, and a listing failure SHALL stop startup.

#### Scenario: Existing suffixes
- **WHEN** names include `project-08` and `project-2`
- **THEN** the first candidate is `project-9` and invalid suffixes are ignored

### Requirement: Owned container identity evidence
The wrapper SHALL track its container in a private creation record with one full 64-character hexadecimal ID and at most one final LF; malformed, empty or extra records SHALL NOT authorize removal. Removal SHALL target only a verified owned ID, never a name; create diagnostics SHALL stay separate from the ID.

#### Scenario: Failed create
- **WHEN** create fails after a valid record
- **THEN** only that ID is removed, preserving status

### Requirement: Interrupted creation reconciliation
A handled signal during creation SHALL cancel the client within the shutdown budget and recover a container from the validated record, create output, then ownership label. It SHALL remove only that verified container, never start or retry the application, report unresolved creation, and claim no engine cancellation.

#### Scenario: Stalled create
- **WHEN** a signal arrives during creation
- **THEN** it exits with that status after cleanup

### Requirement: Session containers carry one ownership label
Each session container SHALL carry `io.hull-slate.session=<private session token>` and no other `io.hull-slate.*` label. The wrapper SHALL treat a container as its own only when it carries that label with the session's token, so a container without it, such as one labeled under a pre-rename prefix, is never removed or adopted.

#### Scenario: Container under a pre-rename prefix
- **WHEN** a container named `<prefix>-0` carries only pre-rename labels and a session starts in that workspace
- **THEN** the session reserves `<prefix>-1` and leaves that container untouched
