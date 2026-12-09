# Spec Delta

## MODIFIED Requirements

### Requirement: Local machine selection
The macOS entry SHALL target the shared dedicated `hull` Podman Machine by default, or the local machine explicitly named by `<P>_MACOS_MACHINE`. Setup and session entry SHALL verify rootless Linux `aarch64` operation and SHALL refuse to start or modify any machine when another Podman Machine (such as `podman-machine-default`) is already running. Ordinary launches SHALL NOT initialize or recreate a missing machine, and help SHALL work without Podman or a running machine.

#### Scenario: Explicit machine
- **WHEN** the default Podman connection points elsewhere and the operator selects another local Podman Machine with `<P>_MACOS_MACHINE`
- **THEN** setup and launch stay bound to the selected machine and its non-root user

#### Scenario: Machine is unavailable or ineligible
- **WHEN** an ordinary launch targets a missing or rootful machine or an unsupported host or guest architecture
- **THEN** the entry reports the failed prerequisite (directing a missing machine to `--hull-setup`) before changing installation state, preparing images or starting a session
- **AND** it does not create, reconfigure or substitute a machine

#### Scenario: Another Podman Machine is running
- **WHEN** another Podman Machine such as `podman-machine-default` is already running during setup or launch
- **THEN** the entry exits with status 1 naming the conflicting machine and asking the operator to stop it
- **AND** it does not stop or modify the conflicting machine

#### Scenario: Help on a fresh Mac
- **WHEN** the operator invokes help without Podman, a running machine or installed release
- **THEN** the entry describes requirements, the default dedicated `hull` machine, `<P>_MACOS_MACHINE`, `<P>_MACOS_INSTALL_DIR` and both setup commands, followed by the common wrapper help of its checkout or installed copy
- **AND** it does not query, initialize or start a machine or create state

#### Scenario: Management command help on the Mac
- **WHEN** the operator runs `--hull-toolchain help`, `--hull-mirror help`, `--hull-acl help` or `--hull-netlog help`, or the same with `--help`, from the checkout or the managed Mac command
- **THEN** the entry prints that command's detailed help from its checkout or installed copy with status 0
- **AND** it does not query, initialize or start a machine or create state

### Requirement: Transparent terminal and argument transfer
The macOS entry SHALL preserve the managed launcher's arguments, stdin, stdout, stderr, terminal selection, signals and exit status across the guest transport. Only `--hull-*` options SHALL be the entry's own; every other argument, including a bare `--help`, SHALL reach the session command as on the Linux and Windows entries.

#### Scenario: Pipeline with literal arguments
- **WHEN** the operator pipes input and supplies empty arguments, quotes, whitespace, Unicode or shell metacharacters
- **THEN** the guest sees the exact arguments and stdin bytes, with separate stdout and stderr and no allocated pseudo-terminal
- **AND** the wrapper returns the session exit status

#### Scenario: Interactive setup or session
- **WHEN** stdin and stdout are terminals
- **THEN** the operator can interact with prompts and the running session and receives terminal resize and interrupt behavior

#### Scenario: Interrupted or disconnected transport
- **WHEN** the operator interrupts launch or the transport disconnects
- **THEN** owned launch resources are cleaned up under the shared lifecycle contract

#### Scenario: Bare --help reaches the session command
- **WHEN** the operator runs `<name> --help` from the macOS entry
- **THEN** the entry does not print the wrapper help and the guest request carries `--help` unchanged to the session command
- **AND** `<name> --hull-help` remains the way to print the wrapper help
