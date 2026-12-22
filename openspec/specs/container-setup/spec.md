# container-setup Specification

## Purpose

Provide an interactive, repeatable host-side procedure that prepares a usable OpenCode sandbox, persists non-secret working preferences and reports remaining prerequisites, including the provider API key to supply, honestly.

## Requirements

### Requirement: Dedicated interactive setup invocation
`--hull-setup` SHALL run basic setup and `--hull-advanced-setup` SHALL run advanced setup before ordinary runtime preflight. Each command SHALL require an interactive terminal and SHALL be used alone. Setup SHALL never implicitly start an ordinary OpenCode session. Help SHALL take precedence, describe both commands and remain side effect free.

#### Scenario: Setup before runtime configuration exists
- **WHEN** a terminal user requests either setup command with no protected installation or prepared image
- **THEN** setup runs its prerequisite checks and questionnaire without requiring either
- **AND** the option is not passed to OpenCode

#### Scenario: Unattended or ambiguous invocation
- **WHEN** a setup command is combined with another argument or has no interactive terminal
- **THEN** it fails with usage guidance before mutations or image operations

#### Scenario: Help takes precedence
- **WHEN** help is requested together with either setup command and invalid configuration
- **THEN** help succeeds without loading managed preferences, prompting or requiring Podman

### Requirement: Workflow questionnaire with explicit defaults

Advanced setup SHALL explain and collect network mode, provider authentication method when relevant, state sharing, installation paths, host CA trust, permission bypass and workspace scope. First-run defaults SHALL select provider networking, the first authentication method of the profile (`anthropic` for OpenCode), shared state and disabled optional authority. Existing saved choices SHALL be offered for review on rerun. When no same-host launch service is available, the network choice SHALL follow the rule for setup without a launch service instead.

#### Scenario: First setup choices

- **WHEN** the user reviews first-run advanced defaults on a host where a same-host launch service is reachable or can be started
- **THEN** network options distinguish offline, mirror, provider-restricted and unrestricted use, and provider questions list the four API-key methods with their hosts
- **AND** accepting the first-run network/authentication defaults selects provider/`anthropic` without requiring the key to be set yet
- **AND** shared host credentials, isolated fresh state, worktree-parent exposure and permission bypass are explained before selection

#### Scenario: Provider selected

- **WHEN** the user chooses provider mode and the `openrouter` method without `OPENROUTER_API_KEY` set, and a same-host launch service is reachable or can be started
- **THEN** setup selects the protected `openrouter-api` profile and reports authentication as pending
- **AND** each other method selects its own separate profile

#### Scenario: Previously saved network mode

- **WHEN** advanced setup is rerun with a saved configuration, including explicit offline or mirror mode, and a same-host launch service is reachable or can be started
- **THEN** the saved network mode remains the proposed choice instead of the first-run provider default

#### Scenario: Operator selects mirror networking

- **WHEN** a same-host launch service is available or startable and the operator chooses mirror mode
- **THEN** setup offers the upstream request-visibility acknowledgement and skips provider policy and authentication questions

### Requirement: Optional authority requires deliberate selection

Advanced setup SHALL explain and require explicit selection of unrestricted networking, permission bypass, worktree-parent exposure and host CA trust. Basic setup SHALL enable the existing OpenCode permission bypass and provide its CA trust choice. Setup SHALL NOT offer host Podman delegation. Enabling the host launch service SHALL NOT implicitly grant its socket to the application.

#### Scenario: Restricted networking and delegation conflict

- **WHEN** a rerun finds saved preferences that enable delegation, with any network mode
- **THEN** setup explains that delegation was removed and that image toolchains replace it, and saves the preferences without it
- **AND** it never silently broadens networking

#### Scenario: Launch service without delegation

- **WHEN** setup enables the API service for restricted launch
- **THEN** no saved setting grants its socket, or any other Podman socket, to the application

### Requirement: Installed host prerequisites only
Setup SHALL check that Podman is installed and the chosen engine supports Linux rootless operation. It SHALL diagnose missing user-session, rootless, native-storage and selected-mode dependencies with actionable guidance. It SHALL NOT install host packages, invoke privilege escalation, edit subordinate ID ranges, enable lingering or modify system-wide WSL configuration.

#### Scenario: Podman missing or rootless unavailable
- **WHEN** Podman is absent or the engine cannot operate rootlessly
- **THEN** setup stops before image operations and reports the prerequisite and next action
- **AND** no package manager, sudo command or rootful fallback runs

#### Scenario: Unsupported restricted platform
- **WHEN** the selected restricted mode fails the existing platform or enforcement prerequisites
- **THEN** setup reports that mode as unavailable and does not publish a ready configuration or select unrestricted mode automatically

### Requirement: User-scoped Podman service preparation
When the selected workflow needs a same-host Unix Podman service, setup SHALL reuse a verified endpoint or offer to enable and start `podman.socket` through a working systemd user session. Service changes SHALL require confirmation. The resulting endpoint SHALL pass existing rootless verification before image operations or container creation.

#### Scenario: User socket activation accepted
- **WHEN** a service is required, the systemd user manager is usable and the user confirms enablement
- **THEN** setup enables and starts the user socket and verifies the exact selected Unix endpoint
- **AND** it reports the persistent user-service change

#### Scenario: Existing explicit service
- **WHEN** the user selects an existing same-host Unix endpoint
- **THEN** setup validates and uses that endpoint without replacing it or enabling an unrelated socket
- **AND** unsupported remote or named contexts remain rejected

#### Scenario: No working systemd user session
- **WHEN** a needed service is unavailable and user socket activation is unavailable or declined
- **THEN** setup prints the applicable foreground-service and runtime-directory instructions and reports incomplete setup until an endpoint is verified
- **AND** it does not start an unmanaged background daemon or change the host init system

### Requirement: Reviewed setup mutations and maintenance
Setup SHALL show selected settings, paths, service changes and required image acquisition/builds before applying them. It SHALL obtain explicit consent for mutations and maintenance, explaining that host pulls and build steps are outside runtime network filtering. Maintenance authorization SHALL be limited to approved setup operations and never persisted as a launch default.

#### Scenario: Review declined
- **WHEN** the user declines the proposed filesystem/image changes before preparation
- **THEN** no installation is activated and no image pull or build occurs
- **AND** any previously approved service change is reported separately

#### Scenario: Approved build
- **WHEN** the user approves preparation requiring image builds
- **THEN** only the approved maintenance operations receive exact maintenance authorization
- **AND** ordinary subsequent launches still require separate authorization for missing-image builds or refreshes

### Requirement: Protected complete installation
Setup SHALL prepare all release files (including `launcher/core.sh` and `agent/launcher.sh`) on native storage outside writable mounts, validating ownership and overlaps without repair or credential import. With `<host_root>` active, workspaces stay outside `<host_root>`, while writable state mounts stay inside `<host_root>/hull-slate/` or its shared OpenCode directories, excluding `machine.json`, `preferences.json`, `shared/{mirrors,toolchains,acl,.agents}` and siblings. Setup and smoke SHALL ignore `HULL_SLATE_ENV_VARS` and `HULL_SLATE_READONLY_STATE`.

#### Scenario: Checkout on a Windows mount
- **WHEN** setup runs from a checkout on a permission-emulating Windows filesystem and the user selects a valid native installation
- **THEN** it copies the required installation inputs to native storage and validates them there
- **AND** it does not require executing a compiled guard on the source mount

#### Scenario: Unsafe installation or state path
- **WHEN** a chosen path has unsafe ancestors, cannot enforce private permissions (and is not under a Windows host-NTFS-ACL-verified sandbox root on `drvfs`), or overlaps an application-writable mount
- **THEN** setup identifies the path and fails without modifying existing permissions or claiming completion

#### Scenario: Host sandbox control and sibling paths stay isolated from state mounts
- **WHEN** setup or a managed launch with `<host_root>` active selects a writable state directory that equals `<host_root>`, `<host_root>/hull-slate`, or `<host_root>/shared`, or overlaps `machine.json`, `preferences.json`, `shared/mirrors/`, `shared/toolchains/`, `shared/acl/`, `shared/.agents`, or another wrapper's subtree
- **THEN** validation fails before image preparation or container launch naming the conflicting path

#### Scenario: Installed launcher core
- **WHEN** setup completes an installation
- **THEN** the release contains `launcher/core.sh` and `agent/launcher.sh` as protected files, and a managed launch refuses a release where either is writable by others

### Requirement: Mode-specific image and guard preparation
Setup SHALL prepare the runtime image via `hull-slate.sh --hull-build` (for `build-inputs-hash`) and the session engine image plus derived seccomp profile in every mode. Restricted modes SHALL receive a validated static guard and digest manifest; mirror and provider modes SHALL also receive an immutable egress/mirror proxy image, private runtime directory, protected mirror catalog and trust configuration, and provider mode its policy. Suitable artifacts are reused unless refresh is approved.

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
Setup SHALL save versioned non-secret preferences outside writable mounts with a validated managed launcher preserving arguments, stdin, terminal, and cwd. Direct launches SHALL use explicit modes or OpenCode's provider default or setup guidance. Saved worktree scope SHALL apply only to sessions; host management commands (`--hull-toolchain`, `--hull-mirror`, `--hull-acl`, `--hull-netlog`, `--hull-cache`) SHALL pass through unchanged, supplying saved `runtime_dir` for netlog and cache.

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
- **WHEN** an operator explicitly sets `HULL_SLATE_NETWORK` to an empty value for a managed launch whose saved mode is unrestricted
- **THEN** the empty value overrides the saved mode and the wrapper applies OpenCode's provider admission rule
- **AND** it does not silently restore the saved unrestricted mode

#### Scenario: Explicit direct operator workflow
- **WHEN** an operator invokes the wrapper directly with a valid nonempty network mode and its required configuration
- **THEN** it proceeds through existing runtime checks without requiring managed preferences
- **AND** mode selection alone does not authorize maintenance or restricted qualification

#### Scenario: Toolchain command with the saved worktree scope
- **WHEN** setup saved the worktree scope and the operator runs the managed launcher with `--hull-toolchain list`, on Linux or through the Windows entry
- **THEN** the toolchain command lists the library and no session starts
- **AND** a session started by the same launcher still mounts the parent of the current directory

#### Scenario: Mirror command with the saved worktree scope
- **WHEN** setup saved the worktree scope and the operator invokes `--hull-mirror add` through the managed launcher
- **THEN** the management command runs on the host and validates the import against the effective widened workspace and state mounts

#### Scenario: Cache command with saved worktree scope and offline mode
- **WHEN** setup saved worktree scope and a custom `runtime_dir` (even in offline mode) and the operator invokes `--hull-cache list` through the managed launcher
- **THEN** `--hull-cache` reaches the wrapper as the first argument without prepending `--hull-git-worktree`
- **AND** the saved `runtime_dir` is supplied so retained `netlog` storage is included in inspection and pruning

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

### Requirement: Verified readiness with separate authentication status
Setup SHALL declare the selected sandbox ready only after installed-path checks, engine verification, artifact validation and a smoke launch succeed through the actual selected runtime path. Restricted candidates SHALL additionally pass the installation enforcement gate and publish its protected matching report before activation. Completion output SHALL separately report authentication as verified, pending or not applicable, provide the launch/rerun commands and identify PATH requirements.

#### Scenario: Sandbox smoke check succeeds
- **WHEN** the selected installation passes its smoke check
- **THEN** setup reports sandbox readiness and the resolved managed launch command
- **AND** a version or shell smoke check alone does not imply authenticated provider success

#### Scenario: Login or optional authentication check skipped
- **WHEN** the sandbox is usable but authentication was skipped, unavailable or failed
- **THEN** setup reports sandbox ready and authentication pending with the appropriate next command
- **AND** it does not claim a working authenticated model request

#### Scenario: Enforcement check fails
- **WHEN** the restricted gate cannot install required enforcement, fails a required control or cannot publish a protected matching report
- **THEN** setup reports incomplete setup, returns nonzero and does not activate the candidate installation

#### Scenario: Setup repeats qualification after relevant updates
- **WHEN** setup prepares changed kernel, engine/backend, security-policy state, protected enforcement code, container hardening or effective image/policy identities
- **THEN** it reruns qualification for the candidate and preserves the previous activation until successful report publication
- **AND** interruption or failed revalidation never replaces the previous report with an apparent pass

#### Scenario: Local qualification and measured acceptance differ
- **WHEN** a candidate passes locally on a combination without recorded full release acceptance
- **THEN** setup identifies it as locally qualified and not release-measured
- **AND** active SELinux/AppArmor is reported without guaranteeing compatibility or claiming authentication success

### Requirement: Repeatable setup with owned recovery
Rerunning setup SHALL review saved choices and reuse valid artifacts. Activation SHALL preserve the previous working installation until the candidate passes validation. Cancellation, interruption or failure SHALL remove only setup-owned temporary resources, preserve credentials and unrelated containers, and report persistent changes already made. Concurrent setup runs SHALL NOT overwrite each other's activation.

#### Scenario: Rerun or interrupted update
- **WHEN** setup is rerun unchanged or interrupted while preparing an update
- **THEN** unchanged suitable artifacts need no rebuild and the last activated launcher remains usable
- **AND** any created images or enabled user socket remaining after interruption are reported without deleting shared resources

#### Scenario: Abandoned candidate tags
- **WHEN** setup fails, is cancelled or is interrupted after it tagged images `setup-<release>` for its candidate release
- **THEN** it removes those tags before exiting, keeps every other tag of the same images and the tags of retained releases and other installation roots, and reports an image left without a name with the command that removes it

#### Scenario: Competing activation
- **WHEN** another setup already holds the target installation's update lock
- **THEN** setup exits with an actionable busy message without modifying that installation

#### Scenario: Unrelated launcher exists
- **WHEN** the desired command path contains a file not owned by this setup
- **THEN** setup offers a different path or stops without overwriting that file

#### Scenario: Managed command path changes
- **WHEN** a validated candidate chooses a different physical command entry
- **THEN** activation retires the previous owned command only after publishing the new command
- **AND** retirement or publication failure restores the previous activation and command
- **AND** two path spellings of the same physical entry do not cause its removal

#### Scenario: Group leader exits before timeout cleanup
- **WHEN** a setup-owned process group has surviving descendants after its leader exits or its captured pipes close
- **THEN** timeout or interruption cleanup terminates the remaining owned group within bounded teardown time
- **AND** the primary timeout/interruption remains the reported outcome

### Requirement: Protected installation qualification records
Qualification SHALL produce a versioned non-secret report outside all application-writable mounts, bound to the actual engine/host and enforcement inputs. It SHALL record required check outcomes, control evidence and environment identities. Only a complete successful result SHALL authorize the matching restricted workflow; agent-controlled settings SHALL NOT manufacture qualification.

#### Scenario: Successful atomic publication
- **WHEN** the candidate completes every mandatory gate check
- **THEN** setup publishes the protected matching report atomically before activating the candidate
- **AND** the report identifies kernel/boot, architecture, ABI, engine/backend, security policy, guard/code, images, mode/profile/policy, hardening and gate revision
- **AND** it contains no credentials, model content or authentication URLs

#### Scenario: Invalid or unsafe report
- **WHEN** a report is missing, malformed, incomplete, stale, symlink-escaped or accessible through an application-writable mount
- **THEN** it cannot establish readiness and setup reports the reason without repairing existing permissions

#### Scenario: Manual protected installation
- **WHEN** an operator prepares restricted assets without the managed setup workflow
- **THEN** an explicit qualification operation can generate the same report using only protected fixtures and disposable synthetic state
- **AND** normal application execution cannot use that operation to bypass report validation

### Requirement: Agent profile in the protected installation
Setup SHALL install the agent profile and its provider policy file together with the shared sandbox components, validate them in the native installation, and use them as qualification inputs. Rollback SHALL restore the profile matching the restored installation.

#### Scenario: Installation from a checkout
- **WHEN** setup prepares a native installation from a checkout
- **THEN** it copies and validates the profile and provider policy with the other protected inputs before candidate qualification and activation

#### Scenario: Rollback after failed activation
- **WHEN** setup restores a previous installation after a failed update
- **THEN** the restored profile, policy, code and qualification report belong to the same installation

### Requirement: Provider setup summary
When setup selects provider networking, both workflows SHALL name the effective protected profile in the setup plan without asking for or recording a provider acknowledgement.

#### Scenario: New installation or refresh
- **WHEN** setup selects a default, explicit or saved provider profile
- **THEN** the operator sees the profile used for remote inference during normal plan review
- **AND** setup proceeds without a separate provider consent question

### Requirement: Mirror upstream visibility acknowledgement
On first use of mirror mode both workflows SHALL explain upstream visibility of request paths and timing and require explicit acceptance. They SHALL share the protected record across reruns and release changes, including records that also contain a legacy provider entry.

#### Scenario: First use or legacy provider-only record
- **WHEN** mirror mode is selected without a stored mirror acceptance
- **THEN** setup asks the mirror question and records acceptance only after an explicit yes

#### Scenario: Operator declines
- **WHEN** the operator declines the first mirror acknowledgement
- **THEN** basic setup stops before preparation and advanced setup returns to network selection

#### Scenario: Existing mirror record
- **WHEN** either workflow already recorded mirror acceptance
- **THEN** setup skips the mirror question

### Requirement: Setup collects agent resource budgets and session lifetime
Both workflows SHALL validate the budget answers using the launcher's rules and reprompt after an invalid answer. Advanced setup SHALL also ask for session lifetime and offer any saved budget and lifetime values. Basic setup SHALL use the normal lifetime default for the installation without asking. The plan SHALL show all four effective settings.

#### Scenario: First setup accepts defaults
- **WHEN** a fresh installation uses the defaults in either workflow
- **THEN** it records memory `6g`, CPU `4`, processes `1024` and lifetime `0`
- **AND** it lists them in the plan

#### Scenario: Invalid answer is asked again
- **WHEN** a budget answer is invalid, such as a unitless memory value
- **THEN** setup explains the accepted format and repeats that question without saving the invalid value

#### Scenario: Rerun proposes saved values
- **WHEN** an installation has saved memory `8g` and lifetime `3600`
- **THEN** advanced setup offers both saved values
- **AND** basic setup offers memory `6g` and carries forward lifetime `3600` without a question

### Requirement: Saved budgets govern managed launches and verification
The managed launcher SHALL supply saved budgets and lifetime through `HULL_SLATE_MEMORY_LIMIT`, `HULL_SLATE_CPU_LIMIT`, `HULL_SLATE_PIDS_LIMIT` and `HULL_SLATE_RUN_TIMEOUT` when absent from the launch environment, while explicit variables take precedence. Setup smoke and qualification SHALL use saved values for every enforceable budget through cgroup controllers or the process rlimit fallback.

#### Scenario: Managed launch uses saved budgets
- **WHEN** the user launches through the managed command with no budget variables exported
- **THEN** the OpenCode container receives the saved budgets and lifetime
- **AND** a restricted launch reuses the setup report when it matches the current identity and is reusable, or qualifies the same settings for the current host

#### Scenario: Explicit override differs from qualified values
- **WHEN** the user exports `HULL_SLATE_MEMORY_LIMIT=16g` for a restricted managed launch qualified with `4g`
- **THEN** the managed bootstrap qualifies the effective 16g limit and starts OpenCode only after qualification succeeds

#### Scenario: Smoke verifies saved values
- **WHEN** setup runs its installed smoke check
- **THEN** the smoke compares the effective cgroup limits of every cgroup-enforced budget with the saved budgets, not with ambient environment values
- **AND** when the process budget uses the rlimit fallback, it compares the effective soft and hard process rlimit with the saved process budget
- **AND** it requires every budget whose controller is missing to have no cgroup limit

#### Scenario: Setup plan names unenforced budgets
- **WHEN** setup runs on an engine that does not delegate the `cpu` controller
- **THEN** the setup plan lists the CPU budget as not enforced, with the missing controller, and setup continues without an extra question

#### Scenario: Setup plan names the process rlimit fallback
- **WHEN** setup runs on an engine that does not delegate the `pids` controller, on a host that counts the process rlimit per container
- **THEN** the setup plan lists the process budget as enforced through the process rlimit, with the missing controller, and setup continues without an extra question

#### Scenario: Setup plan names a cgroup manager without limits
- **WHEN** setup runs on a rootless engine with the `cgroupfs` cgroup manager that reports every controller
- **THEN** the setup plan lists no enforced cgroup budget, names the `cgroupfs` manager as the reason for the memory and CPU budgets, and lists the process budget mechanism
- **AND** setup continues without an extra question

### Requirement: Preferences without budgets are migrated
Setup SHALL read saved preferences from earlier schema versions that lack budget and lifetime fields. It SHALL fill in the first-run defaults as proposed answers. New installations SHALL always be saved with the current schema. Unknown fields or unsupported schema versions SHALL still be rejected.

#### Scenario: Rerun from an earlier installation
- **WHEN** setup is rerun over an installation whose preferences use the previous schema
- **THEN** setup proposes the default budgets and lifetime and saves the activated release with the current schema

#### Scenario: Unsupported schema
- **WHEN** preferences declare an unknown schema version or contain an unknown field
- **THEN** setup and the launcher fail before image operations, as before

### Requirement: Host CA trust covers setup package fetches
When host CA trust is enabled, setup SHALL give the selected CA bundle to the runtime image and guard toolchain builds only as a non-persisted build secret, so their HTTPS package fetches verify on TLS-intercepting networks. Without host CA trust, setup SHALL pass no host CA to any build. The proxy build SHALL never receive it.

#### Scenario: Toolchain build on a TLS-intercepting network
- **WHEN** setup prepares the guard toolchain with host CA trust enabled and a bundle containing the interception CA
- **THEN** the toolchain package fetches verify against that bundle and the build completes
- **AND** the toolchain image contains neither the bundle nor its temporary copy

#### Scenario: Host CA trust disabled
- **WHEN** setup prepares images with host CA trust disabled
- **THEN** no build receives a host CA bundle, and the toolchain build verifies only against the base image's certificates

### Requirement: Setup without a launch service offers only unrestricted networking

Before asking for the network mode, advanced setup SHALL check, read-only, whether a same-host Unix launch service answers at `CONTAINER_HOST`, the saved endpoint or the default endpoint, and whether a usable systemd user manager could start one. When neither holds, advanced setup SHALL offer only unrestricted networking, explain why and require explicit confirmation.

#### Scenario: Host without systemd user manager or service

- **WHEN** advanced setup runs where no launch service answers and `systemctl --user` is missing or fails, as in a Podman machine distribution on WSL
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
- **THEN** setup does not propose offline, states that the saved mode cannot be kept, and changes to unrestricted only after explicit confirmation

#### Scenario: Service reachable or startable

- **WHEN** a launch service answers at one of the checked endpoints, or a usable systemd user manager exists
- **THEN** setup offers every mode the profile allows, as before

#### Scenario: Explanation names no runtime directory

- **WHEN** setup explains how to make a service available
- **THEN** the explanation refers to the setup guide and names no socket path derived from `XDG_RUNTIME_DIR`

### Requirement: Installation inputs with carriage returns are refused
Before copying installation inputs into a new release, setup SHALL refuse any input file that contains a carriage return byte. The refusal SHALL name the file, explain that release files must have LF line endings, point to the repository's `.gitattributes` and the renormalization step, and leave the last working installation selected.

#### Scenario: CRLF checkout
- **WHEN** an installation input in the checkout contains CRLF line endings
- **THEN** setup stops with status 1 naming that file and the renormalization step, before creating the release

#### Scenario: LF checkout
- **WHEN** every installation input has LF line endings
- **THEN** setup copies the inputs as before

### Requirement: Setup started by the Windows entry
When the Windows entry starts setup, setup SHALL omit the shell `PATH` guidance and the managed-command lines for launching and reviewing setup from its plan and summary, and SHALL state that the Windows entry starts sessions. Its pending authentication steps SHALL name `<name>.ps1` and PowerShell's `$env:`, not the managed command. Setup started from a Linux shell SHALL keep that guidance.

#### Scenario: Setup from the Windows entry
- **WHEN** the user runs `<name>.ps1 --hull-setup`, or `--hull-install` runs setup from the installed copy
- **THEN** the setup output contains no `export PATH=` line, no shell startup file and no distribution path of the managed command, and the entry then prints how to start sessions

#### Scenario: Login postponed from the Windows entry
- **WHEN** setup started by the Windows entry selects a method with login arguments and the user declines the login
- **THEN** the next authentication action is `<name>.ps1` followed by the login arguments, with no distribution path

#### Scenario: API key method from the Windows entry
- **WHEN** setup started by the Windows entry selects a method with a credential variable `<KEY>`
- **THEN** it says to set `$env:<KEY>` in PowerShell before running `<name>.ps1`

#### Scenario: Setup from a Linux shell
- **WHEN** setup runs from a Linux shell whose `PATH` lacks the managed command directory
- **THEN** it prints the `export PATH=` guidance and the managed-command lines as before

### Requirement: Restricted modes propose a service endpoint
When the selected workflow needs a same-host Unix service and the saved launch endpoint is the local engine, setup SHALL propose `default` as the launch endpoint instead of the saved value.

#### Scenario: From unrestricted to offline
- **WHEN** a rerun moves an installation that saved unrestricted networking and the local endpoint to offline networking, and the user accepts the proposed endpoint
- **THEN** setup saves the `default` endpoint without refusing the answer first

#### Scenario: Unrestricted rerun
- **WHEN** a rerun keeps unrestricted networking
- **THEN** setup still proposes the saved local endpoint

### Requirement: Saved delegation preferences are migrated
Setup SHALL accept saved preferences that enable delegation or name a delegation socket. It SHALL drop both settings, say what replaces them, and save preferences without them. The managed launcher SHALL refuse saved preferences that still enable delegation before any engine query, with guidance to rerun setup.

#### Scenario: Rerun with saved delegation
- **WHEN** setup runs over preferences that enable delegation in unrestricted mode
- **THEN** it keeps the other saved choices as proposals, states that delegation was removed, and the saved result has no delegation or delegation socket

#### Scenario: Launch with saved delegation
- **WHEN** a managed launch reads preferences that still enable delegation, because setup was not rerun
- **THEN** it exits nonzero before any engine query, asking to rerun setup

### Requirement: Setup re-verifies the toolchain library
After setup prepares the runtime image of a new release, it SHALL rerun the check of every installed toolchain whose verified base differs from that release's base, and record the new base for each check that passes. A failed check SHALL NOT fail setup: setup SHALL name the toolchain and its failure, and the toolchain SHALL keep its previous verified base.

#### Scenario: Base changed by an update
- **WHEN** a default toolchain was verified on the previous base and setup installs a release with a new base
- **THEN** setup reruns its check, and new sessions get its default environment without a manual `verify`

#### Scenario: Check fails after an update
- **WHEN** the rerun check of a toolchain fails on the new runtime image
- **THEN** setup completes with its usual result, names the toolchain and the failed check, and new sessions give that toolchain no default environment, with the launcher's usual warning

#### Scenario: Nothing to re-verify
- **WHEN** no toolchain is installed, or every installed toolchain was verified on the new base
- **THEN** setup runs no toolchain check

### Requirement: Self-contained image build contexts
Every image build context shipped by a release SHALL admit through its `.containerignore` allowlist every source file copied by its `Containerfile`, and every Python module copied into the proxy or runtime image SHALL have its local module imports present in that image. Setup SHALL include `network/.containerignore` in the proxy image reuse inputs so build-context filter changes trigger a rebuild.

#### Scenario: Proxy image build context admits all mirror modules
- **WHEN** setup builds the egress proxy image from `network/Containerfile`
- **THEN** `network/.containerignore` admits `Containerfile`, `.containerignore`, and every module named in `COPY` (including `mirror.py`, `mirror_policy.py`, `mirror_cache.py`, and `mirror_metadata.py`)
- **AND** every local module imported by those proxy files is copied into `/opt/hull-egress/`

#### Scenario: Runtime image includes modules imported by copied egress code
- **WHEN** the runtime image is built from `Containerfile`
- **THEN** `.containerignore` admits every file copied by `Containerfile`
- **AND** `Containerfile` copies `network/revisions.py` alongside `network/relay.py` and `network/mux.py` so `/opt/hull-egress/mux.py` resolves its local imports inside the built image

#### Scenario: Proxy image reuse invalidates when the build-context allowlist changes
- **WHEN** `network/.containerignore` differs between the previous release and the candidate release during setup
- **THEN** setup does not reuse the previous proxy image identity and builds a fresh proxy image

### Requirement: Confined guard compilation with enforcing SELinux
When restricted setup needs a new guard, the rootless compiler SHALL be able to build under enforcing SELinux. It SHALL receive only temporary copies of the guard source and required headers and a dedicated temporary writable output. Setup SHALL preserve the permissions and SELinux labels of the managed release, workspace and persistent state.

#### Scenario: Fresh restricted setup with enforcing SELinux
- **WHEN** restricted setup needs to build the guard on a rootless engine with enforcing SELinux and a prepared immutable toolchain
- **THEN** the compiler can read the staged inputs and write its result with SELinux confinement active, networking disabled and a read-only container root filesystem
- **AND** setup validates the static guard and its digest through the existing release checks before activation

#### Scenario: Compiler failure or interruption
- **WHEN** compilation fails or is interrupted before preparing a valid guard
- **THEN** setup reports failure, removes the scratch files and cleans up only its own compiler container
- **AND** the previously active release stays selected

### Requirement: Setup labels wrapper-owned directories on SELinux hosts
When the verified engine reports SELinux enabled, guided setup SHALL list and (on basic apply or explicit advanced consent) label with `container_file_t:s0` any wrapper state directories, toolchain library, existing toolchain state directories, and existing guest cache roots (`~/.cache/hull/projects` and `~/.cache/hull/mirror`) lacking a container-accessible label, reporting each change. Setup SHALL label its disposable smoke workspace and SHALL never label operator workspaces.

#### Scenario: Fresh setup on an SELinux host
- **WHEN** the engine reports SELinux enabled and the state directories and toolchain library are in a home where confined containers cannot write or map files
- **THEN** the setup plan lists those directories for container labeling
- **AND** during apply setup labels them before the smoke check, the smoke session can write its configuration directory, and the preparation effects list each labeled directory

#### Scenario: Existing toolchain state and guest project cache labeled on SELinux
- **WHEN** the engine reports SELinux enabled and existing toolchain state directories or `${XDG_CACHE_HOME:-$HOME/.cache}/hull/projects` exist without a container-accessible label
- **THEN** the setup plan lists those directories for shared container labeling
- **AND** during apply setup gives them `container_file_t:s0` and reports each labeled directory in the preparation effects

#### Scenario: Existing trusted mirror cache labeled on SELinux
- **WHEN** the engine reports SELinux enabled and `${XDG_CACHE_HOME:-$HOME/.cache}/hull/mirror` exists without a container-accessible label
- **THEN** the setup plan lists that directory for shared container labeling
- **AND** during apply setup gives it `container_file_t:s0` and reports it in the preparation effects

#### Scenario: Directories already usable by containers
- **WHEN** a state directory, toolchain library, toolchain state directory, guest project cache root, or trusted mirror cache root already has the shared container label or lies on a filesystem mounted with a fixed context
- **THEN** setup neither lists nor relabels it

#### Scenario: Engine without SELinux
- **WHEN** the engine reports SELinux disabled
- **THEN** the plan lists no labeling and setup changes no label

#### Scenario: Operator workspaces
- **WHEN** setup prepares an installation
- **THEN** no operator workspace or project directory is listed or labeled

### Requirement: Portable host wrapper preferences for machine recovery
When a host sandbox data directory is active, setup SHALL save versioned non-secret portable preferences (`schema_version: 1`: `wrapper`, `network`, `auth`, `state_mode`, `yolo`, `worktree`, budgets, `run_timeout`, `trust_ca`) atomically to `<host_root>/hull-slate/preferences.json` upon activation. On a fresh machine with no guest `setup.json`, setup SHALL validate and load `preferences.json` to seed defaults without auto-migrating guest credentials.

#### Scenario: Portable preferences saved on activation
- **WHEN** setup activates a release with a host sandbox data directory active
- **THEN** setup writes `<host_root>/hull-slate/preferences.json` atomically with `schema_version: 1`, `wrapper: "hull-slate"`, and only non-secret portable settings (omitting guest-local paths, image IDs, and credentials)

#### Scenario: Fresh Podman Machine seeds defaults from host preferences
- **WHEN** the Podman Machine was recreated so no guest `setup.json` exists, `<host_root>/hull-slate/preferences.json` exists, and the operator runs `--hull-setup` or `--hull-advanced-setup`
- **THEN** setup validates `preferences.json`, seeds the questionnaire defaults (including `state_mode` mapping to `<host_root>/hull-slate/config` or `<host_root>/hull-slate/state`, `worktree`, `auth`, and saved budgets/lifetime in advanced setup), and neither copies nor imports guest-local credentials

#### Scenario: Malformed or untrusted host preferences refused
- **WHEN** `<host_root>/hull-slate/preferences.json` is a symlink, has an unsupported schema version, contains unknown fields, mismatches `hull-slate`, or fails privacy validation
- **THEN** setup fails naming `preferences.json` before mutating installation state or preparing images

### Requirement: Post-setup saved toolchain restore prompt
After setup activates a release and finishes re-verification while a host sandbox data directory is active, if `<host_root>/shared/toolchains/` holds saved recipes not installed in the guest library, setup SHALL list them and offer interactively to restore them. Declining or encountering a restore failure SHALL NOT fail or roll back the activated release.

#### Scenario: Operator accepts post-setup toolchain restore
- **WHEN** setup activates a release on a fresh machine while `<host_root>/shared/toolchains/` contains saved recipes absent from the guest library and the operator answers yes
- **THEN** setup invokes `--hull-toolchain restore` using the activated release so missing toolchains are installed in dependency order and verified against the new runtime image

#### Scenario: Operator declines post-setup toolchain restore
- **WHEN** saved host toolchain recipes are missing from the guest library and the operator declines the post-setup restore prompt
- **THEN** setup completes normally, keeps the activated release ready, and prints `hull-slate --hull-toolchain restore` for later use

#### Scenario: Restore failure does not roll back the activated sandbox
- **WHEN** the operator accepts the post-setup restore prompt and one or more saved recipes fail to restore
- **THEN** setup reports the restore failure and retry command, keeps the activated release ready, and does not roll back the sandbox installation

#### Scenario: No prompt when all saved toolchains are already installed
- **WHEN** no host recipe directory exists or every saved recipe under `<host_root>/shared/toolchains/` is already present in the guest library
- **THEN** setup displays no toolchain restore prompt

### Requirement: Basic setup questions and defaults
Basic setup SHALL select provider networking with the single `opencode` profile (without prompting to choose among multiple providers) and require a verified launch service. It SHALL enable the existing OpenCode permission bypass for basic setup, prompt for memory, CPU, and process budgets, and use the CA trust choice captured by the desktop entry when available.

#### Scenario: Basic setup with no saved settings
- **WHEN** a first-time user runs basic setup and accepts the basic budget defaults on an eligible engine
- **THEN** the managed installation selects the `opencode` profile, shared state, and the 6 GiB, 4 CPU, and 1024 task defaults without asking a provider-selection question
- **AND** it directs the user to authenticate providers via `hull-slate auth login` (or `HULL_SLATE_ENV_VARS` / `HULL_SLATE_PROVIDER`)

#### Scenario: Basic setup after an advanced run
- **WHEN** basic setup reruns with a saved non-provider mode
- **THEN** setup selects provider networking with the `opencode` profile and applies compatible saved choices for settings omitted by the basic workflow

#### Scenario: No verified launch service
- **WHEN** basic setup cannot verify a same-host rootless service
- **THEN** it stops with guidance to resolve the service or choose unrestricted mode through advanced setup, before image preparation

### Requirement: Provider selection in basic setup

Basic setup SHALL ask for a provider method when the protected wrapper profile opts in and declares multiple methods. The choices SHALL come from that profile. Setup SHALL persist the chosen method on successful activation and use its protected policy profile. Setup SHALL request no credentials.

#### Scenario: Explicit first selection
- **WHEN** basic setup has a verified launch service, no compatible saved method, and an opted-in profile with multiple methods
- **THEN** it lists the available methods and requires a valid explicit choice before preparing images
- **AND** a blank or invalid answer does not select a method

#### Scenario: Compatible preference on rerun or desktop recovery
- **WHEN** a valid saved installation or recovered portable preference declares a compatible method
- **THEN** the question offers that method as the default and lets the operator select another supported method

#### Scenario: The selected method determines the protected provider profile
- **WHEN** basic setup activates a release after the operator chooses a provider method
- **THEN** setup records the method in the existing preferences, uses its protected policy for qualification and managed launches, and gives credential guidance for that method when applicable

#### Scenario: Cancellation at the provider question
- **WHEN** the operator cancels while choosing a method
- **THEN** setup stops before preparing images or changing the active release or saved provider preference

#### Scenario: The profile does not request a choice
- **WHEN** the profile has not opted in or declares fewer than two methods
- **THEN** basic setup uses its existing method resolution without a provider question

#### Scenario: Choices for this wrapper
- **WHEN** basic setup displays the enabled provider question
- **THEN** it lists `anthropic`, `openai`, `openrouter` and `opencode-zen` in profile order

### Requirement: Release tags on reused images
Setup SHALL tag every image that a candidate release uses with that release's `setup-<release>` tag, under the profile's image name for the image's kind, whether it built or reused the image. This covers the runtime, engine and proxy images, and the toolchain image when the candidate compiles the guard with it. Setup SHALL keep the image's other tags, and these tags SHALL belong to the candidate like the tags of the images it builds.

#### Scenario: Reused proxy image
- **WHEN** setup reuses the previous release's proxy image for a mirror or provider candidate
- **THEN** the image gains the candidate's `<proxy image>:setup-<release>` tag and keeps its earlier tags, including the tags of other wrappers
- **AND** the setup output reports the prepared proxy image tag

#### Scenario: Existing toolchain image compiles the guard
- **WHEN** setup compiles the guard of a restricted candidate with an existing toolchain image
- **THEN** the image gains the candidate's `<toolchain image>:setup-<release>` tag and keeps its earlier tags
- **AND** the setup output reports the prepared toolchain image tag

#### Scenario: Guard binary reused
- **WHEN** setup copies the previous release's guard because its sources are unchanged
- **THEN** it neither runs nor tags a toolchain image for the candidate

#### Scenario: Candidate with reused images is not activated
- **WHEN** setup fails, is cancelled or is interrupted after it tagged reused proxy or toolchain images for its candidate
- **THEN** it removes those candidate tags together with the others it created, and the images keep their earlier tags

### Requirement: Manual tag removal keeps in-use images
The setup guide SHALL describe a manual removal of earlier `setup-*` tags that keeps every tag a release names and every tag of an image a release records by ID. It SHALL consider every release of every installation root, of every wrapper that uses the same Podman engine. The guide SHALL explain that each wrapper builds its own image IDs for proxy, engine, and guard toolchain images (sharing filesystem layers on disk) while multiple releases of the same wrapper may still share an image ID.

#### Scenario: Image shared by multiple releases of a wrapper
- **WHEN** two retained releases of a wrapper record the same proxy or engine image ID
- **THEN** the guide's commands list none of that image's tags for removal

#### Scenario: Proxy image shared by two wrappers
- **WHEN** pre-migration releases of two wrappers still record the same unlabeled proxy image ID, and only tags created by earlier releases name that image
- **THEN** the guide's commands list none of that image's tags for removal

#### Scenario: Runtime tag named by a release
- **WHEN** a release's preferences name a runtime image tag
- **THEN** the guide's commands do not list that tag for removal

#### Scenario: Tag of an abandoned run
- **WHEN** a `setup-*` tag names an image that no release names or records
- **THEN** the guide's commands list that tag as removable, and removing it does not delete the image

#### Scenario: Another wrapper's tag in the container list
- **WHEN** an operator sees a pre-migration egress or engine container listed under another wrapper's tag or wants to inspect a container's immutable image ID
- **THEN** the guide explains that per-wrapper `io.hull.product` labels isolate newly built images by wrapper and shows how to read each container's image ID and repository tags directly

### Requirement: Per-wrapper setup image identity
Setup SHALL label every session engine, egress proxy, and guard toolchain image it builds with `io.hull.product=<profile.name>` so that different wrappers on the same Podman engine produce distinct immutable image IDs while sharing underlying filesystem layers. Before reusing an existing engine, proxy, or guard toolchain image, setup SHALL verify that the image carries `io.hull.product=<profile.name>`, and SHALL build a wrapper-labeled image when the label is missing or names another product.

#### Scenario: Two wrappers on the same engine get distinct image IDs
- **WHEN** two different wrappers (for example `hull-cobalt` and `hull-slate`) run setup on the same Podman engine with identical shared build inputs
- **THEN** each wrapper builds its engine, egress proxy, and guard toolchain images with `--label io.hull.product=<wrapper>`
- **AND** the resulting image IDs differ between the two wrappers so `podman ps` lists each session's engine and egress containers under its own wrapper's tags

#### Scenario: Reuse migrates off a pre-existing unlabeled shared image
- **WHEN** an existing installation recorded an engine, proxy, or guard toolchain image ID built before per-wrapper product labels existed and the operator reruns `--hull-advanced-setup` declining refresh
- **THEN** setup detects that the recorded image lacks `io.hull.product=<profile.name>` and rebuilds it with that label rather than reusing the unlabeled shared image

#### Scenario: Reuse accepts a matching labeled image
- **WHEN** an installation reruns `--hull-advanced-setup` declining refresh with unchanged inputs and the previously recorded engine, proxy, or guard toolchain image carries `io.hull.product=<profile.name>`
- **THEN** setup reuses that image ID and tags it for the new candidate release

#### Scenario: Engine capability label is preserved
- **WHEN** setup builds the session container engine image with `io.hull.product=<profile.name>`
- **THEN** the engine image retains its `io.containers.capabilities` label unchanged

### Requirement: Upgrade documentation covers shared-store reset
The setup guide (`docs/setup.md`), the toolchain guide (`docs/toolchains.md`), and the dependency mirror and ACL guide (`docs/mirrors.md`) SHALL state that shared host stores (toolchains, dependency mirror profiles, and project egress ACLs) are not guaranteed backward-compatible across Hull upgrades, and SHALL instruct operators to remove them before upgrading and reload them afterward.

#### Scenario: Setup guide documents upgrade reset procedure
- **WHEN** an operator reads the managed installation upgrade guidance in `docs/setup.md`
- **THEN** it states that backward compatibility for shared stores across Hull upgrades is not guaranteed
- **AND** it instructs the operator to remove toolchains, mirror profiles, and project ACLs before upgrading and reload them afterward, naming the `--hull-toolchain`, `--hull-mirror`, and `--hull-acl` commands

#### Scenario: Toolchain guide documents upgrade reset procedure
- **WHEN** an operator reads the rendered `docs/toolchains.md` of any Hull wrapper
- **THEN** it instructs the operator to remove installed toolchains (`--hull-toolchain remove <name>`) before a Hull version upgrade and add them again (`--hull-toolchain add <recipe.json>`) afterward

#### Scenario: Mirror and ACL guide documents upgrade reset procedure
- **WHEN** an operator reads the rendered `docs/mirrors.md` of any Hull wrapper
- **THEN** it instructs the operator to remove mirror profiles (`--hull-mirror remove <name>`) and project ACLs (`--hull-acl remove <id>`) before a Hull version upgrade and reload them with `add` afterward

### Requirement: Setup deletes an empty old-format image store
Before it prepares the images of a new release, setup SHALL read the marker of the toolchain library's image store. When the marker reads `true` and no installed toolchain lists an image, setup SHALL delete the store and continue. If a session engine still uses the store, setup SHALL stop instead, naming the sessions, and leave the store. Setup SHALL NOT act on a store without the marker or whose marker reads anything else.

#### Scenario: Old-format store without listed images
- **GIVEN** the store marker reads `true`, no installed toolchain lists an image, and no session engine runs
- **WHEN** the operator runs setup
- **THEN** setup deletes the store, reports it among its changes, and continues, and the next `--hull-toolchain add` of an image toolchain writes a store whose marker reads `false`

#### Scenario: Engine still running on an old-format store
- **GIVEN** the store marker reads `true`, no installed toolchain lists an image, and a session started before the last image toolchain was removed still runs its engine
- **WHEN** the operator runs setup
- **THEN** setup stops naming that session, and the store is unchanged

#### Scenario: Store already in the kernel overlay format
- **WHEN** the operator runs setup and the library has no store, or its store marker reads `false`
- **THEN** setup neither deletes nor refuses the store

### Requirement: Setup stops on an old-format store with image toolchains
When the store marker reads `true` and an installed toolchain lists an image, setup SHALL stop before preparing anything, keep the current release, and convert or rebuild nothing. Its message SHALL name those toolchains and the platform's rebuild steps: on macOS and Windows, remove the dedicated Podman machine, rerun setup, restore, and rebuild local images; on native Linux, remove the image toolchains, rerun setup and add them again. `docs/setup.md` SHALL describe this one-time rebuild.

#### Scenario: Machine host with image toolchains
- **GIVEN** a macOS or Windows installation whose store marker reads `true` and whose library lists an image toolchain
- **WHEN** the operator runs setup for a release with this change
- **THEN** setup stops before preparing images, names the image toolchains, the machine removal and the restore that the rerun offers, and the current release stays active

#### Scenario: Native Linux with image toolchains
- **GIVEN** a native Linux installation whose store marker reads `true` and whose library lists the image toolchains `a` and `b`
- **WHEN** the operator runs setup for a release with this change
- **THEN** setup stops before preparing images, names `a` and `b` with the remove, rerun and add steps, and the current release stays active

#### Scenario: Upgrade guide
- **WHEN** an operator reads the upgrade guidance in `docs/setup.md`
- **THEN** it states that the first release with kernel overlay storage needs the image store rebuilt once, and gives the machine-host and native Linux steps

#### Scenario: Machine host with local-image toolchains
- **GIVEN** a macOS or Windows installation whose store marker reads `true` and whose library lists `al2023-systemd` with a local image and `rocky9-systemd` with a digest-pinned image
- **WHEN** the operator runs setup
- **THEN** the message names `al2023-systemd` as a toolchain the restore cannot bring back, with the step to build its image again in the new machine and add the recipe that build writes, and does not name `rocky9-systemd` that way

### Requirement: State mode explanation names the shared directories
Before advanced setup asks for the state mode, it SHALL explain that shared state exposes the selected host configuration and each directory in the profile's `native.shared_dirs`, named in profile order. When the profile declares no shared directory, the explanation SHALL say that no other directory is shared. It SHALL also explain that isolated state starts a fresh private home and copies nothing.

#### Scenario: Profile with shared directories
- **WHEN** advanced setup reaches the state question for a profile that declares `.local/share/opencode` and `.local/state/opencode` in `native.shared_dirs`
- **THEN** the explanation names `.local/share/opencode, .local/state/opencode` as the shared directories

#### Scenario: Profile without shared directories
- **WHEN** advanced setup reaches the state question for a profile whose `native.shared_dirs` is empty
- **THEN** the explanation says that shared state exposes no other directory
- **AND** it names no directory
