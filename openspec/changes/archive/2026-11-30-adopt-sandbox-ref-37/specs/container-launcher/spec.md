# Spec Delta

## MODIFIED Requirements

### Requirement: Transparent arguments and wrapper help
The wrapper SHALL consume only `--container-build`, `--container-shell`, `--container-git-worktree`, `--container-toolchain`, `--container-mirror`, `--container-qualify`, internal `--container-qualify-probe`, `--container-setup` and `--container-help`, forwarding all other arguments unchanged and in order to OpenCode. Help MUST succeed without Podman, state or engine side effects using the shared core layout followed by OpenCode's part; native `--help` stays an agent argument.

#### Scenario: Side-effect-free help
- **WHEN** `--container-help` is requested with Podman absent or invalid runtime settings
- **THEN** wrapper usage and contracts are printed successfully without filesystem or engine side effects
- **AND** it lists every common `OPENCODE_CONTAINER_*` variable with its default, and then OpenCode's own variables

#### Scenario: Normal argument forwarding
- **WHEN** OpenCode arguments contain spaces, empty strings, flags, or native `--help`
- **THEN** they reach OpenCode with their original boundaries and order after wrapper controls are removed

#### Scenario: Help describes the network contract
- **WHEN** `--container-help` is requested
- **THEN** the output names `OPENCODE_CONTAINER_NETWORK` with its four values (`offline`, `mirror`, `provider`, `unrestricted`) and the provider default, `OPENCODE_CONTAINER_MAINTENANCE`, `OPENCODE_CONTAINER_CONFIG_DIR`, the CA variables, `--container-mirror` and `--container-qualify`
- **AND** it states the residual exfiltration limit of provider mode with each base profile's hosts and discloses mirror request visibility

### Requirement: Leftover delegation opt-in is refused
Exact `OPENCODE_CONTAINER_PODMAN=1` SHALL stop every session launch and build-only operation before engine queries or image operations, stating that host Podman delegation was removed and pointing to image toolchains (`--container-toolchain add`). Any other value of `OPENCODE_CONTAINER_PODMAN`, and any value of `OPENCODE_CONTAINER_PODMAN_SOCKET`, SHALL be ignored.

#### Scenario: Leftover delegation opt-in in any mode
- **WHEN** an operator invokes `opencode-container.sh` with `OPENCODE_CONTAINER_PODMAN=1` in offline, mirror, provider, or unrestricted mode, or with `--container-build`
- **THEN** the launch exits nonzero before any engine call and states that host Podman delegation was removed in favor of image toolchains

#### Scenario: Non-enabling delegation values ignored
- **WHEN** `OPENCODE_CONTAINER_PODMAN` is unset, empty, `0`, `false`, or `true`, or `OPENCODE_CONTAINER_PODMAN_SOCKET` is set
- **THEN** the launcher ignores those variables and mounts no host Podman socket
