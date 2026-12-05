# Spec Delta

## ADDED Requirements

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
When the verified engine reports SELinux enabled, guided setup SHALL list in its plan the wrapper's state directories and toolchain library that lack a container-accessible label. When applying the basic plan or after explicit advanced apply consent, it SHALL give them the shared container label and report each change as a persistent preparation effect. Setup SHALL also label its own disposable smoke workspace, and SHALL never label operator workspaces.

#### Scenario: Fresh setup on an SELinux host
- **WHEN** the engine reports SELinux enabled and the state directories and toolchain library are in a home where confined containers cannot write or map files
- **THEN** the setup plan lists those directories for container labeling
- **AND** during apply setup labels them before the smoke check, the smoke session can write its configuration directory, and the preparation effects list each labeled directory

#### Scenario: Directories already usable by containers
- **WHEN** a state directory or the toolchain library already has the shared container label or lies on a filesystem mounted with a fixed context
- **THEN** setup neither lists nor relabels it

#### Scenario: Engine without SELinux
- **WHEN** the engine reports SELinux disabled
- **THEN** the plan lists no labeling and setup changes no label

#### Scenario: Operator workspaces
- **WHEN** setup prepares an installation
- **THEN** no operator workspace or project directory is listed or labeled

### Requirement: Portable host wrapper preferences for machine recovery
When a host sandbox data directory is active, setup SHALL save versioned non-secret portable preferences (`schema_version: 1`: `wrapper`, `network`, `auth`, `state_mode`, `yolo`, `worktree`, budgets, `run_timeout`, `trust_ca`) atomically to `<host_root>/opencode-container/preferences.json` upon activation. On a fresh machine with no guest `setup.json`, setup SHALL validate and load `preferences.json` to seed defaults without auto-migrating guest credentials.

#### Scenario: Portable preferences saved on activation
- **WHEN** setup activates a release with a host sandbox data directory active
- **THEN** setup writes `<host_root>/opencode-container/preferences.json` atomically with `schema_version: 1`, `wrapper: "opencode-container"`, and only non-secret portable settings (omitting guest-local paths, image IDs, and credentials)

#### Scenario: Fresh Podman Machine seeds defaults from host preferences
- **WHEN** the Podman Machine was recreated so no guest `setup.json` exists, `<host_root>/opencode-container/preferences.json` exists, and the operator runs `--container-setup` or `--container-advanced-setup`
- **THEN** setup validates `preferences.json`, seeds the questionnaire defaults (including `state_mode` mapping to `<host_root>/opencode-container/config` or `<host_root>/opencode-container/state`, `worktree`, `auth`, and saved budgets/lifetime in advanced setup), and neither copies nor imports guest-local credentials

#### Scenario: Malformed or untrusted host preferences refused
- **WHEN** `<host_root>/opencode-container/preferences.json` is a symlink, has an unsupported schema version, contains unknown fields, mismatches `opencode-container`, or fails privacy validation
- **THEN** setup fails naming `preferences.json` before mutating installation state or preparing images

### Requirement: Post-setup saved toolchain restore prompt
After setup activates a release and finishes re-verification while a host sandbox data directory is active, if `<host_root>/shared/toolchains/` holds saved recipes not installed in the guest library, setup SHALL list them and offer interactively to restore them. Declining or encountering a restore failure SHALL NOT fail or roll back the activated release.

#### Scenario: Operator accepts post-setup toolchain restore
- **WHEN** setup activates a release on a fresh machine while `<host_root>/shared/toolchains/` contains saved recipes absent from the guest library and the operator answers yes
- **THEN** setup invokes `--container-toolchain restore` using the activated release so missing toolchains are installed in dependency order and verified against the new runtime image

#### Scenario: Operator declines post-setup toolchain restore
- **WHEN** saved host toolchain recipes are missing from the guest library and the operator declines the post-setup restore prompt
- **THEN** setup completes normally, keeps the activated release ready, and prints `opencode-container --container-toolchain restore` for later use

#### Scenario: Restore failure does not roll back the activated sandbox
- **WHEN** the operator accepts the post-setup restore prompt and one or more saved recipes fail to restore
- **THEN** setup reports the restore failure and retry command, keeps the activated release ready, and does not roll back the sandbox installation

#### Scenario: No prompt when all saved toolchains are already installed
- **WHEN** no host recipe directory exists or every saved recipe under `<host_root>/shared/toolchains/` is already present in the guest library
- **THEN** setup displays no toolchain restore prompt

### Requirement: Basic setup questions and defaults
Basic setup SHALL select provider networking, offer its enabled provider choice and require a verified launch service. It SHALL enable the existing OpenCode permission bypass for basic setup, prompt for memory, CPU and process budgets, and use the CA trust choice captured by the desktop entry when available.

#### Scenario: Basic setup with no saved settings
- **WHEN** a first-time user explicitly chooses `opencode-zen` and accepts the basic budget defaults on an eligible engine
- **THEN** the managed installation selects `opencode-zen`, shared state and the 6 GiB, 4 CPU and 1024 task defaults
- **AND** it preserves the credential-pending status when the selected provider's API key is absent

#### Scenario: Basic setup after an advanced run
- **WHEN** basic setup reruns with a saved non-provider mode and a valid OpenCode authentication method
- **THEN** setup selects provider networking, proposes that method as the default and applies compatible saved choices for settings omitted by the basic workflow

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

## MODIFIED Requirements

### Requirement: Dedicated interactive setup invocation
`--container-setup` SHALL run basic setup and `--container-advanced-setup` SHALL run advanced setup before ordinary runtime preflight. Each command SHALL require an interactive terminal and SHALL be used alone. Setup SHALL never implicitly start an ordinary OpenCode session. Help SHALL take precedence, describe both commands and remain side effect free.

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

### Requirement: Protected complete installation
Setup SHALL prepare all required files (including `launcher/core.sh` and `agent/launcher.sh`) in a native installation outside writable workspace, worktree-parent and state trees, validating ownership, ancestors and overlaps without repairing permissions or importing credentials. With `<host_root>` active, state mounts SHALL stay inside the allowed OpenCode and shared directories and away from sandbox control and sibling-wrapper paths, while workspaces stay outside `<host_root>`. Setup and smoke SHALL ignore `OPENCODE_CONTAINER_ENV_VARS` and `OPENCODE_CONTAINER_READONLY_STATE`.

#### Scenario: Checkout on a Windows mount
- **WHEN** setup runs from a checkout on a permission-emulating Windows filesystem and the user selects a valid native installation
- **THEN** it copies the required installation inputs to native storage and validates them there
- **AND** it does not require executing a compiled guard on the source mount

#### Scenario: Unsafe installation or state path
- **WHEN** a chosen path has unsafe ancestors, cannot enforce private permissions (and is not under a Windows host-NTFS-ACL-verified sandbox root on `drvfs`), or overlaps an application-writable mount
- **THEN** setup identifies the path and fails without modifying existing permissions or claiming completion

#### Scenario: Host sandbox control and sibling paths stay isolated from state mounts
- **WHEN** setup or a managed launch with `<host_root>` active selects a state directory that equals `<host_root>`, `<host_root>/opencode-container`, or `<host_root>/shared`, or overlaps `machine.json`, `preferences.json`, `shared/mirrors/`, `shared/toolchains/`, or another wrapper's subtree
- **THEN** validation fails before image preparation or container launch naming the conflicting path

#### Scenario: Installed launcher core
- **WHEN** setup completes an installation
- **THEN** the release contains `launcher/core.sh` and `agent/launcher.sh` as protected files, and a managed launch refuses a release where either is writable by others

### Requirement: Saved budgets govern managed launches and verification
The managed launcher SHALL supply saved budgets and lifetime through `OPENCODE_CONTAINER_MEMORY_LIMIT`, `OPENCODE_CONTAINER_CPU_LIMIT`, `OPENCODE_CONTAINER_PIDS_LIMIT` and `OPENCODE_CONTAINER_RUN_TIMEOUT` when absent from the launch environment, while explicit variables take precedence. Setup smoke and qualification SHALL use saved values for every enforceable budget through cgroup controllers or the process rlimit fallback.

#### Scenario: Managed launch uses saved budgets
- **WHEN** the user launches through the managed command with no budget variables exported
- **THEN** the OpenCode container receives the saved budgets and lifetime
- **AND** a restricted launch reuses the setup report when it matches the current identity and is reusable, or qualifies the same settings for the current host

#### Scenario: Explicit override differs from qualified values
- **WHEN** the user exports `OPENCODE_CONTAINER_MEMORY_LIMIT=16g` for a restricted managed launch qualified with `4g`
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

Advanced setup SHALL explain and require explicit selection of unrestricted networking, permission bypass, worktree-parent exposure and host CA trust. Basic setup SHALL enable the existing OpenCode permission bypass, provide its CA trust choice and require selected-mode acknowledgement. Setup SHALL NOT offer host Podman delegation. Enabling the host launch service SHALL NOT implicitly grant its socket to the application.

#### Scenario: Restricted networking and delegation conflict

- **WHEN** a rerun finds saved preferences that enable delegation, with any network mode
- **THEN** setup explains that delegation was removed and that image toolchains replace it, and saves the preferences without it
- **AND** it never silently broadens networking

#### Scenario: Launch service without delegation

- **WHEN** setup enables the API service for restricted launch
- **THEN** no saved setting grants its socket, or any other Podman socket, to the application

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
