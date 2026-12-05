# Spec Delta

## ADDED Requirements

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
- **WHEN** SELinux is enforcing and `--container-build`, an on-demand build, or setup's guard-toolchain build runs with host CA trust enabled
- **THEN** the build creates a private temporary stage directory, gives the empty directory the shared container label before writing the `0400` bundle copy, passes the staged copy as `id=build-ca`, and removes the stage directory afterwards
- **AND** a failure to label the stage directory stops the build before invoking `podman build` and removes the stage directory

#### Scenario: Engine without SELinux
- **WHEN** the verified engine reports SELinux disabled
- **THEN** no label check or labeling takes place, and launches still mount staged release copies and staged host CA copies

#### Scenario: Operator workspace
- **WHEN** the operator's workspace has a label that confined containers cannot use
- **THEN** the launch neither labels nor checks it, and the engine reports any denial

## MODIFIED Requirements

### Requirement: Private persistent state preflight
Before image operations the wrapper SHALL privately create missing OpenCode config/data/cache/state directories at the selected native or verified desktop paths, physically resolve each, and verify caller ownership, read/write/traverse access, and no group/other permission bits. It MUST reject insecure existing paths without chmod/chown or credential copying. Creation MUST NOT change the caller's umask.

#### Scenario: Missing directories
- **WHEN** one or more writable OpenCode XDG directories do not exist
- **THEN** they are created with private permissions under a scoped creation umask and validated before image inspection or building

#### Scenario: Existing state fails validation
- **WHEN** a resolved directory is inaccessible, belongs to another user, has group/other permissions, is a broken symlink, or is not a directory
- **THEN** startup stops before image operations with a path-specific diagnostic
- **AND** existing permissions, ownership, and credentials remain unchanged

### Requirement: Consistent effective HOME and XDG layout
Sessions SHALL use `HOME=/opencode-home` with the four XDG bases below it. Without `OPENCODE_CONTAINER_STATE_DIR`, `/opencode-home` SHALL be an ephemeral tmpfs, and the caller's validated OpenCode directories at fixed native paths or the verified desktop paths SHALL be mounted at fixed paths below it; host `XDG_*_HOME` variables SHALL NOT relocate them. Other host HOME content MUST NOT become writable or be mounted implicitly.

#### Scenario: Default layout with host state
- **WHEN** a native Linux session starts without `OPENCODE_CONTAINER_STATE_DIR`
- **THEN** `HOME` is `/opencode-home`, `XDG_CONFIG_HOME`, `XDG_DATA_HOME`, `XDG_CACHE_HOME` and `XDG_STATE_HOME` are `/opencode-home/.config`, `/opencode-home/.local/share`, `/opencode-home/.cache` and `/opencode-home/.local/state`
- **AND** the caller's fixed host OpenCode directories are mounted read/write at the `opencode` subdirectory of each base
- **AND** files written elsewhere below `/opencode-home` do not survive the session

#### Scenario: Nonstandard HOME and symlinked XDG base
- **WHEN** the native Linux HOME is nonstandard and a fixed host OpenCode directory resolves through a symlink
- **THEN** the physical validated OpenCode directories are mounted at the fixed destinations under `/opencode-home`

#### Scenario: Host XDG variables are set
- **WHEN** the native Linux host sets `XDG_CONFIG_HOME=/srv/config` and `XDG_DATA_HOME=/srv/data`
- **THEN** the session still mounts `~/.config/opencode`, `~/.local/share/opencode`, `~/.cache/opencode` and `~/.local/state/opencode` below the caller's home, and nothing below `/srv` is created or mounted

#### Scenario: Configuration directory override
- **WHEN** `OPENCODE_CONTAINER_CONFIG_DIR` names a private absolute directory
- **THEN** that directory is validated like the other state and mounted at `/opencode-home/.config/opencode`, while the data, cache and state directories keep their fixed paths
- **AND** a relative value fails before engine queries, naming the variable

#### Scenario: Session names the effective configuration directory
- **WHEN** any session starts, with or without a host `OPENCODE_CONTAINER_CONFIG_DIR`
- **THEN** the session has `OPENCODE_CONTAINER_CONFIG_DIR=/opencode-home/.config/opencode` and the host value is not forwarded

#### Scenario: Shared state under the verified desktop root
- **WHEN** a managed macOS or Windows session uses shared state and a verified host sandbox root
- **THEN** the default configuration source is `<host_root>/opencode-container/config` and the OpenCode data, cache and state directories come from their existing XDG-relative paths under `<host_root>/shared`
- **AND** the mount destinations retain the four OpenCode XDG paths under `/opencode-home`

### Requirement: Sessions have explicit resource budgets
Every OpenCode and shell container SHALL be created with a memory limit, a CPU limit and a process limit for each budget whose cgroup v2 controller (`memory`, `cpu`, `pids`) the verified rootless engine delegates. The defaults SHALL be 6 GiB memory, 4 CPUs and 1024 processes. `OPENCODE_CONTAINER_MEMORY_LIMIT`, `OPENCODE_CONTAINER_CPU_LIMIT` and `OPENCODE_CONTAINER_PIDS_LIMIT` SHALL override them. Only an unset variable SHALL select its default; no value SHALL disable a budget, and only a missing controller SHALL leave it unenforced.

#### Scenario: Accepted formats
- **WHEN** the operator sets a budget variable
- **THEN** memory accepts a positive integer with unit `k`, `m` or `g`, CPU accepts a positive decimal with at most three fractional digits up to 1024, and the process limit accepts an integer from 1 to 4194304

#### Scenario: Default budgets
- **WHEN** a session starts with none of the budget variables set on an engine delegating the `cpu`, `memory` and `pids` controllers
- **THEN** the container is created with 6 GiB memory, 4 CPUs and 1024 processes

#### Scenario: Operator overrides budgets
- **WHEN** the operator sets `OPENCODE_CONTAINER_MEMORY_LIMIT=8g`, `OPENCODE_CONTAINER_CPU_LIMIT=1.5` and `OPENCODE_CONTAINER_PIDS_LIMIT=1024` on an engine delegating all three controllers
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

### Requirement: Process budget falls back to the process rlimit
When the verified engine does not delegate the `pids` controller and the engine host counts the process rlimit per container, the agent container's first process SHALL set its soft and hard process rlimit to the selected process budget before the container's program runs. The engine SHALL apply no process rlimit for the budget: one applied at creation counts every container of the user. Otherwise the process budget SHALL stay unenforced. Memory and CPU SHALL have no fallback.

#### Scenario: Process controller missing on a per-container host
- **WHEN** a session starts with the default budgets on an engine delegating `cpu` and `memory` but not `pids`, on a host that counts the process rlimit per container
- **THEN** the container's first process sets a soft and hard process rlimit of 1024 before the application, or the guard in restricted modes, runs
- **AND** the container is created without a cgroup process limit and without a process rlimit requested from the engine
- **AND** the memory and CPU limits are applied as before

#### Scenario: Process controller delegated
- **WHEN** the engine delegates the `pids` controller
- **THEN** the process budget is enforced only by the cgroup process limit
- **AND** the wrapper sets no process rlimit

#### Scenario: Per-container counting not established
- **WHEN** the engine does not delegate `pids` and the host is not known to count the process rlimit per container
- **THEN** the wrapper requests neither a cgroup process limit nor a process rlimit for the container
- **AND** the session continues with a notice that names the unenforced process budget and why the fallback was not applied

#### Scenario: Memory controller missing
- **WHEN** the engine does not delegate the `memory` controller
- **THEN** the memory budget stays unenforced and no substitute memory limit is set

#### Scenario: The session cannot raise its process rlimit
- **WHEN** a process in a session on the fallback tries to raise its soft or hard process rlimit above the selected budget
- **THEN** the attempt fails, because the session has no capabilities and no-new-privileges is set

#### Scenario: Concurrent sessions have independent limits
- **WHEN** two sessions on the fallback run at the same time and the first holds processes up to its limit
- **THEN** the second session can still create processes up to its own limit

#### Scenario: Other containers do not consume the session's budget
- **WHEN** other containers of the same user, such as proxies, engines or their nested containers, together hold more processes than the session's budget
- **THEN** the session starts, and can create processes up to its own budget

#### Scenario: The limit cannot be set
- **WHEN** the container's first process cannot set the process rlimit to the selected budget
- **THEN** the container stops before the application or the guard runs, and the launch exits non-zero

### Requirement: Isolated persistent state option
`OPENCODE_CONTAINER_STATE_DIR` SHALL select a private host directory mounted read/write as the persistent `/opencode-home`, replacing the shared state, or with `OPENCODE_CONTAINER_READONLY_STATE` read-only below an ephemeral home. The wrapper SHALL check it lexically (absolute, no colon, CR or LF) before engine queries, then create and validate it like shared state before image operations, without repairing permissions or importing credentials. Every child the launcher uses below it, and the CA mount parent, SHALL be resolved before creation, SHALL stay inside it and SHALL be private. It SHALL NOT overlap the workspace mount and SHALL conflict with a nonempty `OPENCODE_CONTAINER_CONFIG_DIR`; an empty value selects shared state.

#### Scenario: Isolated state selected
- **WHEN** `OPENCODE_CONTAINER_STATE_DIR` names a missing absolute directory
- **THEN** the directory and its `.config/opencode`, `.local/share/opencode`, `.cache/opencode` and `.local/state/opencode` subdirectories are created privately and the directory is mounted at `/opencode-home`
- **AND** the host XDG OpenCode directories are not mounted

#### Scenario: Insecure or overlapping state directory
- **WHEN** the selected directory is relative, belongs to another user, has group or other permissions, or equals, contains or lies inside the workspace mount
- **THEN** the wrapper exits with status 1 before any image operation and changes nothing, naming the variable for a relative or overlapping value and the directory for an ownership or permission refusal
- **AND** a relative or overlapping path fails before any engine query

#### Scenario: Escaping or shared child
- **WHEN** `.config/opencode` or another child in the isolated home is a symlink leaving it, or grants group or other permissions
- **THEN** the wrapper exits with status 1 naming the path before any image operation

#### Scenario: State persists
- **WHEN** a file is written below `/opencode-home` in one session with the same state directory
- **THEN** the next session with that directory sees it

#### Scenario: Isolated state with a configuration override
- **WHEN** both `OPENCODE_CONTAINER_STATE_DIR` and a nonempty `OPENCODE_CONTAINER_CONFIG_DIR` are set
- **THEN** the wrapper exits with status 1 naming both variables, before any engine query or state creation

#### Scenario: Empty value selects shared state
- **WHEN** `OPENCODE_CONTAINER_STATE_DIR` is set to an empty value
- **THEN** the session uses the shared state layout, as with an unset variable

#### Scenario: Engine query fails
- **WHEN** a missing isolated state directory is selected and the engine query fails
- **THEN** the wrapper exits without creating the directory

#### Scenario: Default isolated state under the verified desktop root
- **WHEN** managed macOS or Windows setup selects isolated state with the default path
- **THEN** setup resolves it as `<host_root>/opencode-container/state` and the launcher applies the existing private-child and workspace-overlap checks
