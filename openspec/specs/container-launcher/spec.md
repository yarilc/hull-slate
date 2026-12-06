# container-launcher Specification

## Purpose

Expose consistent wrapper controls while preserving OpenCode arguments and predictable, restricted per-user image creation.

## Requirements

### Requirement: Transparent arguments and wrapper help
The wrapper SHALL consume only `--hull-build`, `--hull-shell`, `--hull-git-worktree`, `--hull-toolchain`, `--hull-mirror`, `--hull-qualify`, internal `--hull-qualify-probe`, `--hull-setup`, and `--hull-help`, forwarding all other arguments unchanged and in order after any agent-part standalone flag. Help MUST succeed without Podman, state, or engine side effects using the shared core layout followed by OpenCode's part; native `--help` stays an agent argument.

#### Scenario: Side-effect-free help
- **WHEN** `--hull-help` is requested with Podman absent or invalid runtime settings
- **THEN** wrapper usage and contracts are printed successfully without filesystem or engine side effects
- **AND** it lists every common `HULL_SLATE_*` variable with its default, and then OpenCode's own variables

#### Scenario: Normal argument forwarding
- **WHEN** OpenCode arguments contain spaces, empty strings, flags, or native `--help`
- **THEN** they reach OpenCode with their original boundaries and order after wrapper controls are removed and after any prepended `--standalone`

#### Scenario: Help describes the network contract
- **WHEN** `--hull-help` is requested
- **THEN** the output names `HULL_SLATE_NETWORK` with its four values (`offline`, `mirror`, `provider`, `unrestricted`) and the provider default, `HULL_SLATE_MAINTENANCE`, `HULL_SLATE_CONFIG_DIR`, the CA variables, `--hull-mirror`, and `--hull-qualify`
- **AND** it explains remote inference through each base profile's hosts and discloses mirror request visibility

### Requirement: Explicit image refresh and error handling
`--hull-build` with OpenCode arguments SHALL rebuild the selected image, using the layer cache, before starting the selected session. Without OpenCode arguments (`--hull-shell` and `--hull-git-worktree` do not count) it SHALL validate every launch setting, build the image and exit without creating a container. Ordinary startup SHALL build only when image inspection returns missing-image status 1 and MUST stop on every other inspection error. Every image SHALL carry a `build-inputs-hash` label over its build inputs; ordinary startup SHALL refuse an image whose label differs, naming the rebuild command. Every build SHALL require exact `HULL_SLATE_MAINTENANCE=1`, or stop before any build or pull, and SHALL pull the exact base first, then run with `--pull=never` and the docker format, without a timeout. All modes except help MUST apply engine, delegation, restricted and state preflights before image operations.

#### Scenario: Unexpected inspection failure
- **WHEN** image inspection fails with an engine/storage status other than 1
- **THEN** no automatic build or container creation occurs and the failure is reported

#### Scenario: Missing image and explicit refresh
- **WHEN** the image is missing, or `--hull-build` is requested with OpenCode arguments, with `HULL_SLATE_MAINTENANCE=1`
- **THEN** a successful preflight is followed by a build from the wrapper's physical recipe directory and then the requested OpenCode or shell session
- **AND** build failure prevents session creation

#### Scenario: Build without maintenance authorization
- **WHEN** the image is missing or `--hull-build` is requested and `HULL_SLATE_MAINTENANCE` is unset or differs from exactly `1`
- **THEN** the wrapper exits nonzero naming the variable, without building, pulling or creating a container

#### Scenario: Build-only refresh
- **WHEN** `HULL_SLATE_NETWORK=unrestricted HULL_SLATE_MAINTENANCE=1 HULL_SLATE_IMAGE=localhost/hull-slate:setup-x hull-slate.sh --hull-build` runs
- **THEN** the image is built with a matching `build-inputs-hash` label and the wrapper exits 0 without creating a container
- **AND** an invalid budget or a relative `HULL_SLATE_STATE_DIR` fails before any image operation, naming the setting

#### Scenario: Stale image
- **WHEN** the image exists without a `build-inputs-hash` label, or with one that differs from the current inputs
- **THEN** ordinary startup stops before container creation, naming `--hull-build` and `HULL_SLATE_MAINTENANCE=1`

### Requirement: Shell mode
`--hull-shell` SHALL bypass the OpenCode entrypoint and start `/bin/bash` with the remaining arguments in every network mode, without the approval bypass or prepended `--standalone`. It MUST retain the same state, mount, identity, environment, delegation, lifecycle, and preflight contracts as a normal session.

#### Scenario: Shell with agent arguments
- **WHEN** shell mode is requested with `-c "echo ok"`
- **THEN** Bash starts directly, runs `-c` and `echo ok` as two arguments, and prints `ok`
- **AND** with `HULL_SLATE_YOLO=1` the shell session has no injected `OPENCODE_CONFIG_CONTENT` permission bypass

### Requirement: Explicit parent workspace exposure
`--hull-git-worktree` SHALL mount the immediate parent of the original physical working directory read/write at the same absolute path while preserving that original directory as workdir. Ordinary sessions MUST expose only the current workspace. Wrapper help and documentation MUST describe the broader parent access.

#### Scenario: Worktree via symlink
- **WHEN** worktree mode is requested from a symlinked working directory
- **THEN** the physical directory's immediate parent is mounted and the session starts in the original physical directory
- **AND** workspace naming continues to use that original directory's basename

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

### Requirement: Image name override
`HULL_SLATE_IMAGE` SHALL select the image used for inspection, build and session creation. When it is unset or empty, the wrapper SHALL use `localhost/hull-slate:latest`. A value containing whitespace or control characters SHALL stop with status 1 before engine queries.

#### Scenario: Default image
- **WHEN** `HULL_SLATE_IMAGE` is unset
- **THEN** the wrapper inspects, builds when missing under maintenance authorization, and runs `localhost/hull-slate:latest`, passing no user identity build arguments

#### Scenario: Custom image name
- **WHEN** `HULL_SLATE_IMAGE=localhost/opencode-custom:test` is set, the image is missing and maintenance is authorized
- **THEN** the wrapper inspects, builds and runs exactly that name

### Requirement: Common entry point
The wrapper SHALL be `hull-slate.sh` at the repository root, and wrapper diagnostics SHALL use the `hull-slate:` prefix. There SHALL be no other entry point: the earlier `opencode-wrapper` shim is removed, and the earlier `HULL_SLATE_VERSION` and `OPENCODE_VERSION` variables SHALL have no effect and produce no notice.

#### Scenario: Earlier names
- **WHEN** `OPENCODE_VERSION=1.17.0` or `HULL_SLATE_VERSION=1.17.0` is set
- **THEN** the launch behaves as if the variable were unset, with no notice, and the build passes no version argument

#### Scenario: Help through the entry point
- **WHEN** the operator runs `hull-slate.sh --hull-help`
- **THEN** help is printed without engine queries or state creation

### Requirement: Verified launch engine
The wrapper SHALL require a Linux rootless Podman launch engine before image inspection, building, or container creation. It MUST reject named connections, TCP/SSH endpoints, implicit remote services, and Unix endpoints without an absolute pathname beyond slash characters.

#### Scenario: Explicit same-host Unix launch
- **WHEN** an explicit same-host absolute Unix endpoint reports rootless `true`, OS `linux`, and ServiceIsRemote `true` or `false`
- **THEN** launch validation succeeds

#### Scenario: Invalid context or engine
- **WHEN** a named connection, TCP/SSH endpoint, slash-only Unix endpoint, rootful engine, non-Linux engine, invalid remote boolean, or remote engine without explicit Unix endpoint is selected
- **THEN** startup fails before image operations or container creation

### Requirement: Complete launch verification responses
The wrapper MUST retain query failure status and complete output including trailing records. It SHALL accept only the required fields and records, with at most one final LF, rejecting CR characters, missing fields, invalid booleans, and extra blank or nonblank records.

#### Scenario: Launch response validation
- **WHEN** the launch query fails or returns anything other than one complete rootless/OS/remote record
- **THEN** no image operation or container creation occurs

### Requirement: Leftover delegation opt-in is refused
Exact `HULL_SLATE_PODMAN=1` SHALL stop every session launch and build-only operation before engine queries or image operations, stating that host Podman delegation was removed and pointing to image toolchains (`--hull-toolchain add`). Any other value of `HULL_SLATE_PODMAN`, and any value of `HULL_SLATE_PODMAN_SOCKET`, SHALL be ignored.

#### Scenario: Leftover delegation opt-in in any mode
- **WHEN** an operator invokes `hull-slate.sh` with `HULL_SLATE_PODMAN=1` in offline, mirror, provider, or unrestricted mode, or with `--hull-build`
- **THEN** the launch exits nonzero before any engine call and states that host Podman delegation was removed in favor of image toolchains

#### Scenario: Non-enabling delegation values ignored
- **WHEN** `HULL_SLATE_PODMAN` is unset, empty, `0`, `false`, or `true`, or `HULL_SLATE_PODMAN_SOCKET` is set
- **THEN** the launcher ignores those variables and mounts no host Podman socket
