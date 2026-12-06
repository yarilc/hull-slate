# container-launcher Spec Delta

## MODIFIED Requirements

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

### Requirement: Shell mode
`--hull-shell` SHALL bypass the OpenCode entrypoint and start `/bin/bash` with the remaining arguments in every network mode, without the approval bypass or prepended `--standalone`. It MUST retain the same state, mount, identity, environment, delegation, lifecycle, and preflight contracts as a normal session.

#### Scenario: Shell with agent arguments
- **WHEN** shell mode is requested with `-c "echo ok"`
- **THEN** Bash starts directly, runs `-c` and `echo ok` as two arguments, and prints `ok`
- **AND** with `HULL_SLATE_YOLO=1` the shell session has no injected `OPENCODE_CONFIG_CONTENT` permission bypass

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
